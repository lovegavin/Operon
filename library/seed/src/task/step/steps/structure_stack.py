"""structure_stack: merge N structure forms into one [design, atom, field] stack."""

from __future__ import annotations

import numpy as np

from src.core import Form, StepError
from src.task.context import Context
from src.task.step.base import Step


class StructureStackStep(Step):
    provider = 'operonsi-core'
    parameters_file = 'structure_stack.StructureStackStep.parameters.json'
    definition = {
        'protocol_revision': '1.0',
        'required_assets': [],
        'data_formats': {
            'inputs': [{'logical_type': 'form', 'representations': ['form'], 'metadata': {}}],
            'outputs': [{'logical_type': 'form', 'representations': ['form'], 'metadata': {}}],
        },
        'protocol_version': 1,
        'id': 'structure_stack',
        'version': '1.0.0',
        'kind': 'operator',
        'title': 'Stack structures',
        'description': 'Merge any number of coordinate forms that share one atom/field layout into a single [design, atom, field] table.',
        'category': 'Structure',
        'icon': 'Layers',
        'contracts': {
            'version': 1,
            'inputs': [{'version': 1, 'numeric': False, 'info': {}, 'dims': [], 'labels': [], 'parallel': []}],
            'output': {'mode': 'declare', 'schema': {'ndim': 3, 'numeric': True, 'info_open': True, 'axis_info_open': True}},
        },
        'resources': {'memory_modes': ['full'], 'supports_cuda': False, 'estimate': 'estimate_memory'},
        'dependencies': ['numpy>=1.24'],
        'dependency_imports': ['numpy'],
        'inputs_arity': '*',
        'outputs': [],
        'output_parameter': 'output',
    }

    def run(self, ctx: Context, inputs) -> None:
        params = ctx.step_params
        atom_dim = params.get('atom_dim', 'atom')
        field_dim = params.get('field_dim', 'field')
        design_dim = params.get('design_dim', 'design')
        out_name = params.get('output', self.name)
        if not inputs:
            raise StepError('structure_stack: at least one structure input is required')
        first = inputs[0]
        if list(first.dims) != [atom_dim, field_dim]:
            raise StepError(
                f'structure_stack: expected dims [{atom_dim}, {field_dim}], got {list(first.dims)}'
            )
        field_labels = dict(first.labels[field_dim])
        n_atoms = int(first.data.shape[0])
        frames = []
        design_labels = {}
        summary = []
        encoders = dict((first.info or {}).get('encoders') or {})
        for index, form in enumerate(inputs):
            if list(form.dims) != [atom_dim, field_dim]:
                raise StepError(f'structure_stack: input {index + 1} has dims {list(form.dims)}')
            if dict(form.labels[field_dim]) != field_labels:
                raise StepError(f'structure_stack: input {index + 1} carries different field columns')
            if int(form.data.shape[0]) != n_atoms:
                raise StepError(
                    f'structure_stack: input {index + 1} has {int(form.data.shape[0])} atoms, '
                    f'expected {n_atoms}; only structures with an identical atom set can be stacked'
                )
            design_labels[f'design{index + 1}'] = index
            frames.append(np.asarray(form.data, dtype=np.float32))
            summary.append({'index': index + 1, 'n_atoms': n_atoms})
        data = np.stack(frames, axis=0)
        labels = {
            design_dim: design_labels,
            atom_dim: {f'atom{position + 1}': position for position in range(n_atoms)},
            field_dim: field_labels,
        }
        out = Form(
            data=data,
            dims=[design_dim, atom_dim, field_dim],
            labels=labels,
            info={'designs': summary, 'n_atoms': n_atoms, 'encoders': encoders},
        )
        out.validate()
        ctx[out_name] = out
        self._export_data = {'n_designs': len(inputs), 'n_atoms': n_atoms}
        print(f'[structure_stack] stacked {len(inputs)} structures of {n_atoms} atoms')

    @classmethod
    def estimate_memory(cls, inputs, params, profiles):
        atoms = max((int(form.data.shape[0]) for form in inputs), default=0)
        return (len(inputs) * atoms * 64 + 4 * 1024 * 1024, 2 * 1024 * 1024)

    def export(self, ctx) -> dict:
        return getattr(self, '_export_data', {})
