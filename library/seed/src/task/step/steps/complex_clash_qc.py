"""complex_clash_qc: steric-clash and interface-contact QC for a protein complex."""

from __future__ import annotations

import numpy as np

from src.core import Form, StepError
from src.task.context import Context
from src.task.step.base import Step

from .structure_convert_format import _labels, decoded_columns, residue_numbers

_STATISTICS = [
    'n_binder_atoms', 'n_receptor_atoms', 'n_clashes', 'min_distance',
    'n_contacts', 'n_binder_interface_residues', 'n_receptor_interface_residues', 'pass',
]


def _columns(form, field_dim, labels, count):
    def decode(key, fallback):
        values = decoded_columns(form, field_dim, labels, key)
        return [str(v) for v in values] if values is not None else fallback
    chains = decode('chain', ['A'] * count)
    numbers = residue_numbers(decoded_columns(form, field_dim, labels, 'residue_number') or range(1, count + 1))
    names = decode('atom_name', ['C'] * count)
    elements = decode('element', [''] * count)
    heavy = np.array([not (name.strip().upper().startswith('H') or element.strip().upper() == 'H')
                      for name, element in zip(names, elements)])
    return chains, numbers, heavy


class ComplexClashQcStep(Step):
    provider = 'operonsi-core'
    parameters_file = 'complex_clash_qc.ComplexClashQcStep.parameters.json'
    definition = {
        'protocol_revision': '1.0',
        'required_assets': [],
        'data_formats': {
            'inputs': [{'logical_type': 'form', 'representations': ['form'], 'metadata': {}}],
            'outputs': [{'logical_type': 'form', 'representations': ['form'], 'metadata': {}}],
        },
        'protocol_version': 1,
        'id': 'complex_clash_qc',
        'version': '1.0.0',
        'kind': 'operator',
        'title': 'Complex clash and interface QC',
        'description': 'Count heavy-atom steric clashes and residue contacts between binder and receptor chains of one complex.',
        'category': 'Structure',
        'icon': 'TriangleAlert',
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
        'resources': {'memory_modes': ['full'], 'supports_cuda': False, 'estimate': 'estimate_memory'},
        'dependencies': ['numpy>=1.24'],
        'dependency_imports': ['numpy'],
        'inputs_arity': 1,
        'outputs': [],
        'output_parameter': 'output',
    }

    def run(self, ctx: Context, inputs) -> None:
        params = ctx.step_params
        atom_dim = params.get('atom_dim', 'atom')
        field_dim = params.get('field_dim', 'field')
        sample_dim = params.get('sample_dim', 'complex')
        statistic_dim = params.get('statistic_dim', 'statistic')
        binder = str(params.get('binder_chains') or '').replace(',', ' ').split()
        receptor = str(params.get('receptor_chains') or '').replace(',', ' ').split()
        clash_cutoff = float(params.get('clash_cutoff', 2.0))
        contact_cutoff = float(params.get('contact_cutoff', 5.0))
        min_contacts = int(params.get('min_contacts', 10))
        out_name = params.get('output', self.name)
        form = inputs[0]
        if list(form.dims) != [atom_dim, field_dim]:
            raise StepError(f'complex_clash_qc: expected dims [{atom_dim}, {field_dim}], got {list(form.dims)}')
        labels = _labels(form, field_dim)
        count = int(form.data.shape[0])
        chains, numbers, heavy = _columns(form, field_dim, labels, count)
        if not binder:
            raise StepError('complex_clash_qc: binder_chains is required, for example B')
        binder_set = set(binder)
        receptor_set = set(receptor) if receptor else set(chains) - binder_set
        if binder_set & receptor_set:
            raise StepError('complex_clash_qc: binder and receptor chains overlap')
        coords = np.column_stack([
            np.asarray(form.data[:, form.labels[field_dim][axis]], dtype=np.float64)
            if axis in form.labels[field_dim] else np.asarray(form.data[:, form.labels[field_dim]['cartn_' + axis]], dtype=np.float64)
            for axis in ('x', 'y', 'z')
        ])
        residues = [(chain, number) for chain, number in zip(chains, numbers)]
        binder_idx = np.array([i for i in range(count) if chains[i] in binder_set and heavy[i]], dtype=int)
        receptor_idx = np.array([i for i in range(count) if chains[i] in receptor_set and heavy[i]], dtype=int)
        if not len(binder_idx) or not len(receptor_idx):
            raise StepError('complex_clash_qc: one side has no heavy atoms; check chain IDs')
        a, b = coords[binder_idx], coords[receptor_idx]
        min_distance = float('inf')
        clash_pairs = 0
        contact_pairs = set()
        for start in range(0, len(a), 256):
            block = a[start:start + 256]
            distances = np.linalg.norm(block[:, None, :] - b[None, :, :], axis=-1)
            min_distance = min(min_distance, float(distances.min()))
            hits = np.argwhere(distances < contact_cutoff)
            clash_pairs += int((distances < clash_cutoff).sum())
            for row, col in hits:
                contact_pairs.add((residues[binder_idx[start + row]], residues[receptor_idx[col]]))
        binder_residues = {pair[0] for pair in contact_pairs}
        receptor_residues = {pair[1] for pair in contact_pairs}
        passed = 1.0 if (clash_pairs == 0 and len(contact_pairs) >= min_contacts) else 0.0
        values = [len(binder_idx), len(receptor_idx), clash_pairs, min_distance,
                  len(contact_pairs), len(binder_residues), len(receptor_residues), passed]
        label = str(form.info.get('sample') or 'complex_1')
        out = Form(
            data=np.asarray([values], dtype=np.float64),
            dims=[sample_dim, statistic_dim],
            labels={sample_dim: {label: 0}, statistic_dim: {name: i for i, name in enumerate(_STATISTICS)}},
            info={'binder_chains': sorted(binder_set), 'receptor_chains': sorted(receptor_set)},
        )
        out.validate()
        ctx[out_name] = out
        self._export_data = {
            'binder_chains': sorted(binder_set), 'receptor_chains': sorted(receptor_set),
            'n_clashes': clash_pairs, 'min_distance': min_distance,
            'n_contacts': len(contact_pairs),
            'clash_cutoff': clash_cutoff, 'contact_cutoff': contact_cutoff, 'pass': bool(passed),
        }
        print(f'[complex_clash_qc] clashes={clash_pairs} min={min_distance:.2f} contacts={len(contact_pairs)} pass={bool(passed)}')

    @classmethod
    def estimate_memory(cls, inputs, params, profiles):
        return (8 * 1024 * 1024, 2 * 1024 * 1024)

    def export(self, ctx) -> dict:
        return getattr(self, '_export_data', {})
