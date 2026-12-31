"""structure_relax_openmm: energy-minimise a structure with OpenMM in a child interpreter."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import numpy as np

from src.core.errors import StepError
from src.core.forms.form import Form
from src.reader import read_source
from src.task.context.base import Context
from src.task.step.base import Step
from src.task.step.steps._native_results import output_directory, remember_native, result_file
from src.task.step.steps._protein_common import column_index
from src.task.step.steps.structure_convert_format import (
    _element,
    _fmt_atom,
    _labels,
    _text,
    decoded_columns,
    hetero_rows,
    residue_numbers,
)
from operonsi.bytecode import io_path

HELPER = r'''
import json
import sys

import numpy as np
import openmm
from openmm import app, unit
from pdbfixer import PDBFixer

src, dst, report, steps, platform_name, device, forcefield_xml = sys.argv[1:8]
steps = int(steps)
fixer = PDBFixer(filename=src)
fixer.findMissingResidues()
fixer.findNonstandardResidues()
fixer.replaceNonstandardResidues()
fixer.removeHeterogens(keepWater=False)
fixer.findMissingAtoms()
fixer.addMissingAtoms()
fixer.addMissingHydrogens(7.0)
forcefield = app.ForceField(forcefield_xml)
topology = fixer.topology
system = forcefield.createSystem(topology, nonbondedMethod=app.NoCutoff, constraints=None)
integrator = openmm.LangevinIntegrator(300.0 * unit.kelvin, 1.0 / unit.picosecond, 0.001 * unit.picoseconds)
properties = {}
platform = None
try:
    platform = openmm.Platform.getPlatformByName(platform_name)
    if platform_name in ('CUDA', 'OpenCL'):
        properties['DeviceIndex'] = str(device)
except Exception:
    platform = openmm.Platform.getPlatformByName('Reference')
simulation = openmm.app.Simulation(topology, system, integrator, platform, properties)
simulation.context.setPositions(fixer.positions)
initial = simulation.context.getState(getEnergy=True).getPotentialEnergy().value_in_unit(unit.kilojoule_per_mole)
simulation.minimizeEnergy(maxIterations=steps)
state = simulation.context.getState(getPositions=True, getEnergy=True)
final = state.getPotentialEnergy().value_in_unit(unit.kilojoule_per_mole)
positions = np.asarray(state.getPositions().value_in_unit(unit.nanometer))
coords = positions * 10.0
with open(dst, 'w', encoding='ascii') as handle:
    serial = 0
    for index, atom in enumerate(topology.atoms()):
        residue = atom.residue
        chain = residue.chain.id if residue.chain is not None else 'A'
        if atom.element is None:
            element = atom.name[0]
        else:
            element = atom.element.symbol
        serial += 1
        x, y, z = coords[index]
        handle.write('ATOM  %5d %-4s %-3s %1s%4d    %8.3f%8.3f%8.3f%6.2f%6.2f          %2s\n' % (
            serial, atom.name, residue.name, (chain or 'A')[:1], int(residue.id) + 1, x, y, z, 1.0, 0.0, element.rjust(2)))
    handle.write('END\n')
with open(report, 'w', encoding='utf-8') as handle:
    json.dump({'initial_kj': float(initial), 'final_kj': float(final),
               'steps': steps, 'platform': platform.getName()}, handle)
print('relax_done', initial, final, platform.getName())
'''


class StructureRelaxOpenmmStep(Step):
    provider = 'operonsi-core'
    parameters_file = 'structure_relax_openmm.StructureRelaxOpenmmStep.parameters.json'
    definition = {
        'protocol_revision': '1.0',
        'required_assets': [],
        'data_formats': {
            'inputs': [{'logical_type': 'form', 'representations': ['form'], 'metadata': {}}],
            'outputs': [{'logical_type': 'form', 'representations': ['form'], 'metadata': {}}],
        },
        'protocol_version': 1,
        'id': 'structure_relax_openmm',
        'version': '1.0.0',
        'kind': 'operator',
        'title': 'OpenMM Structure Relaxation',
        'description': 'Energy-minimise a structure with OpenMM (vacuum, no cutoffs) and return the relaxed coordinates.',
        'category': 'Structure',
        'icon': 'Activity',
        'contracts': {
            'version': 1,
            'inputs': [{
                'version': 1, 'ndim': 2, 'numeric': True,
                'dims': [{'param': 'atom_dim', 'default': 'atom'}, {'param': 'field_dim', 'default': 'field'}],
                'labels': [], 'parallel': [],
                'info': {'encoders': {'type': 'object', 'optional': True}},
            }],
            'output': {'mode': 'declare', 'schema': {'ndim': 2, 'numeric': True, 'info_open': True, 'axis_info_open': True}},
        },
        'resources': {'memory_modes': ['full'], 'estimate': 'estimate_memory'},
        'dependencies': ['numpy>=1.24'],
        'dependency_imports': ['numpy'],
        'inputs_arity': 1,
        'outputs': [],
        'output_parameter': 'output',
    }

    def run(self, ctx: Context, inputs: list[Form]) -> None:
        params = ctx.step_params
        atom_dim = str(params.get('atom_dim') or 'atom')
        field_dim = str(params.get('field_dim') or 'field')
        output = str(params.get('output') or 'relaxed')
        filename = str(params.get('filename') or 'relaxed.pdb')
        if not filename.endswith('.pdb') or '/' in filename or '\\' in filename:
            raise StepError('structure_relax_openmm: filename must be a plain .pdb name')
        form = inputs[0] if inputs else None
        if form is None or list(form.dims) != [atom_dim, field_dim]:
            raise StepError(f'structure_relax_openmm: a structure form with dims [{atom_dim}, {field_dim}] is required')
        labels = _labels(form, field_dim)
        for axis in ('x', 'y', 'z'):
            if axis not in labels and f'cartn_{axis}' not in labels:
                raise StepError(f"structure_relax_openmm: the input has no '{axis}' or 'Cartn_{axis}' column")
        python_executable = str(params.get('python_executable') or sys.executable)
        steps = int(params.get('max_iterations') or 2000)
        platform_name = str(params.get('platform') or 'CUDA')
        device = str(params.get('device') or '0')
        forcefield_xml = str(params.get('forcefield') or 'amber14-all.xml')
        timeout = float(params.get('timeout_seconds') or 900)

        directory = Path(output_directory(ctx, 'structure_relax_openmm'))
        input_path = directory / 'input.pdb'
        relaxed_path = directory / filename
        report_path = directory / 'relax.json'
        helper_path = directory / 'minimize_openmm.py'

        def _column(name, fallback):
            value = decoded_columns(form, field_dim, labels, name)
            return fallback if value is None else value

        chains = [str(v) for v in _column('chain', ['A'] * len(form.data))]
        numbers = residue_numbers(_column('residue_number', range(1, len(chains) + 1)))
        resnames = [str(v) for v in _column('resname', ['UNK'] * len(chains))]
        names = [str(v) for v in _column('atom_name', ['C'] * len(chains))]
        elements = [str(v) for v in _column('element', [''] * len(chains))]
        altlocs = [str(v) for v in _column('altloc', [''] * len(chains))]
        codes = [str(v) for v in _column('insertion_code', [''] * len(chains))]
        hetero = hetero_rows(form, field_dim, labels, len(chains))
        coords = np.column_stack([
            np.asarray(form.data[:, column_index(form, field_dim, axis)], dtype=np.float64)
            for axis in ('x', 'y', 'z')
        ])
        if not np.isfinite(coords).all():
            raise StepError('structure_relax_openmm: input coordinates contain NaN/inf')
        lines, serial, previous = [], 0, None
        for index in range(len(chains)):
            if bool(np.asarray(hetero[index]).item()):
                continue
            chain = _text(chains[index]) or 'A'
            if previous is not None and chain != previous:
                lines.append('TER\n')
            previous = chain
            serial += 1
            lines.append(_fmt_atom(names[index], _text(resnames[index]) or 'UNK', chain, numbers[index],
                                   *coords[index], 1.0, 0.0, _element(names[index], elements[index]),
                                   altlocs[index], codes[index], serial,
                                   bool(np.asarray(hetero[index]).item())))
        lines.append('END\n')
        io_path(helper_path).write_text(HELPER, encoding='utf-8')
        io_path(input_path).write_text(''.join(lines), encoding='ascii', errors='replace')
        command = [python_executable, str(helper_path), str(input_path), str(relaxed_path), str(report_path),
                   str(steps), platform_name, device, forcefield_xml]
        try:
            completed = subprocess.run(command, capture_output=True, text=True, timeout=timeout)
        except subprocess.TimeoutExpired as exc:
            raise StepError(f'structure_relax_openmm: OpenMM minimization timed out after {timeout:.0f}s') from exc
        if completed.returncode != 0 or not relaxed_path.exists():
            tail = (completed.stderr or completed.stdout or '').strip().splitlines()[-6:]
            raise StepError('structure_relax_openmm: OpenMM failed: ' + ' | '.join(tail))
        relaxed = read_source(relaxed_path, ['atom', 'field'], {'atom': 'auto', 'field': 'builtin'})
        report = {}
        if report_path.exists():
            try:
                report = json.loads(io_path(report_path).read_text(encoding='utf-8'))
            except Exception:
                report = {}
        relaxed.info.update({
            'path': str(relaxed_path), 'n_atoms': int(len(relaxed.data)),
            'initial_energy_kj': report.get('initial_kj'), 'final_energy_kj': report.get('final_kj'),
            'steps': steps, 'platform': report.get('platform'), 'source_path': str(input_path),
        })
        files = [result_file('structure', relaxed_path, 'pdb', f'Relaxed structure ({steps} steps)')]
        remember_native(ctx, output, files)
        self._files = files
        ctx[output] = relaxed
        print(f"[structure_relax_openmm] {len(relaxed.data)} atoms, E {report.get('initial_kj')} -> {report.get('final_kj')} kJ/mol")

    @classmethod
    def estimate_memory(cls, inputs, params, profiles):
        return (2 * 1024 * 1024, 512 * 1024)

    def export(self, ctx) -> dict:
        return {'result_files': getattr(self, '_files', [])}
