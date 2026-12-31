"""structure_trim: keep residue ranges of named chains from a structure Form."""

from __future__ import annotations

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


def parse_segments(text, operator='structure_trim'):
    """Parse ``B:21-213,D:1-126`` into ``[(chain, start, end), ...]``."""
    segments = []
    for item in str(text or '').split(','):
        item = item.strip()
        if not item:
            continue
        chain, _, span = item.partition(':')
        chain = chain.strip() or '*'
        if not span:
            segments.append((chain, None, None))
            continue
        start_text, _, end_text = span.partition('-')
        try:
            start = int(start_text) if start_text.strip() else None
            end = int(end_text) if end_text.strip() else None
        except ValueError as exc:
            raise StepError(f"{operator}: segment '{item}' is not CHAIN[:START-END]") from exc
        if start is not None and end is not None and start > end:
            raise StepError(f"{operator}: segment '{item}' has start > end")
        segments.append((chain, start, end))
    if not segments:
        raise StepError(f'{operator}: segments must name at least one CHAIN[:START-END]')
    return segments


def keep_rows(chains, numbers, segments):
    kept = []
    for index, (chain, number) in enumerate(zip(chains, numbers)):
        for wanted, start, end in segments:
            if wanted != '*' and chain != wanted:
                continue
            if start is not None and number < start:
                continue
            if end is not None and number > end:
                continue
            kept.append(index)
            break
    return kept


class StructureTrimStep(Step):
    provider = 'operonsi-core'
    parameters_file = 'structure_trim.StructureTrimStep.parameters.json'
    definition = {
        'protocol_revision': '1.0',
        'required_assets': [],
        'data_formats': {
            'inputs': [{'logical_type': 'form', 'representations': ['form'], 'metadata': {}}],
            'outputs': [{'logical_type': 'form', 'representations': ['form'], 'metadata': {}}],
        },
        'protocol_version': 1,
        'id': 'structure_trim',
        'version': '1.0.2',
        'kind': 'operator',
        'title': 'Structure Residue Trim',
        'description': 'Keep residue ranges of named chains (for example B:21-213) and write a native PDB.',
        'category': 'Structure',
        'icon': 'Scissors',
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
        output = str(params.get('output') or 'output')
        filename = str(params.get('filename') or 'trimmed.pdb')
        if not filename.endswith('.pdb') or '/' in filename or '\\' in filename:
            raise StepError('structure_trim: filename must be a plain .pdb name')
        segments = parse_segments(params.get('segments'))
        form = inputs[0] if inputs else None
        if form is None or list(form.dims) != [atom_dim, field_dim]:
            raise StepError(f'structure_trim: a structure form with dims [{atom_dim}, {field_dim}] is required')
        labels = _labels(form, field_dim)
        for axis in ('x', 'y', 'z'):
            if axis not in labels and f'cartn_{axis}' not in labels:
                raise StepError(f"structure_trim: the input has no '{axis}' or 'Cartn_{axis}' column")
        chain_values = decoded_columns(form, field_dim, labels, 'chain')
        if chain_values is None:
            raise StepError('structure_trim: the input has no chain column; load it with the PDB or mmCIF reader')
        chains = [str(value) for value in chain_values]
        raw_numbers = decoded_columns(form, field_dim, labels, 'residue_number')
        numbers = residue_numbers(
            raw_numbers if raw_numbers is not None else range(1, len(chains) + 1)
        )
        keep = keep_rows(chains, numbers, segments)
        if not keep:
            spans = ', '.join(f'{c}:{s}-{e}' for c, s, e in segments)
            raise StepError(f'structure_trim: no atoms fall inside {spans}')
        def column(key, fallback):
            values = decoded_columns(form, field_dim, labels, key)
            return [str(v) for v in values] if values is not None else fallback

        resnames = column('resname', ['UNK'] * len(chains))
        names = column('atom_name', ['C'] * len(chains))
        elements = column('element', [''] * len(chains))
        altlocs = column('altloc', [''] * len(chains))
        codes = column('insertion_code', [''] * len(chains))
        hetero = hetero_rows(form, field_dim, labels, len(chains))
        include_hetatm = bool(params.get('include_hetatm', False))
        if not include_hetatm:
            keep = [index for index in keep if not bool(hetero[index])]
        coords = np.column_stack([
            np.asarray(form.data[:, column_index(form, field_dim, axis)], dtype=np.float64)
            for axis in ('x', 'y', 'z')
        ])
        if not np.isfinite(coords[keep]).all():
            raise StepError('structure_trim: selected coordinates contain NaN/inf')
        lines, serial, previous = [], 0, None
        for index in keep:
            chain = _text(chains[index]) or 'A'
            if previous is not None and chain != previous:
                lines.append('TER\n')
            previous = chain
            serial += 1
            lines.append(_fmt_atom(names[index], _text(resnames[index]) or 'UNK', chain, numbers[index],
                                   *coords[index], 1.0, 0.0, _element(names[index], elements[index]),
                                   altlocs[index], codes[index], serial, bool(hetero[index])))
        lines.append('END\n')
        directory = output_directory(ctx, 'structure_trim')
        path = Path(directory) / filename
        io_path(path).write_text(''.join(lines), encoding='ascii', errors='replace')
        trimmed = read_source(path, ['atom', 'field'], {'atom': 'auto', 'field': 'builtin'})
        kept_residues = sorted({(chains[i], numbers[i]) for i in keep})
        trimmed.info.update({
            'path': str(path), 'segments': [f'{c}:{s}-{e}' for c, s, e in segments],
            'n_atoms': len(keep), 'n_residues': len(kept_residues),
            'chains': sorted({chain for chain, _ in kept_residues}),
        })
        files = [result_file('structure', path, 'pdb', 'Trimmed ' + ','.join(f'{c}:{s}-{e}' for c, s, e in segments))]
        remember_native(ctx, output, files)
        self._files = files
        ctx[output] = trimmed
        print(f'[structure_trim] {len(keep)} atoms / {len(kept_residues)} residues -> {path}')

    @classmethod
    def estimate_memory(cls, inputs, params, profiles):
        return (2 * 1024 * 1024, 512 * 1024)

    def export(self, ctx) -> dict:
        return {'result_files': getattr(self, '_files', [])}
