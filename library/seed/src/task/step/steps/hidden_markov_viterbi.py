"""Viterbi decoding for a discrete hidden Markov model"""

from __future__ import annotations

import math

import numpy as np

from src.core.errors import StepError
from src.task.step.base import Step

from ._b82_common import data_table, table


class HiddenMarkovViterbiStep(Step):
    parameters_file = "hidden_markov_viterbi.HiddenMarkovViterbiStep.parameters.json"

    definition = {'protocol_version': 1, 'protocol_revision': '1.0', 'required_assets': [], 'id': 'hidden_markov_viterbi', 'version': '1.0.0', 'kind': 'operator', 'title': 'Viterbi decoding for a discrete hidden Markov model', 'description': 'Most probable hidden state path for a discrete-emission HMM.', 'category': 'Machine Learning', 'icon': 'ChartLine', 'inputs_arity': 3, 'output_parameter': 'output', 'outputs': [], 'contracts': {'version': 1, 'inputs': [{'version': 1, 'numeric': True, 'ndim': 2, 'dims': [{'param': 'row_dim', 'default': 'row'}, {'param': 'field_dim', 'default': 'field'}], 'labels': [], 'parallel': []}, {'version': 1, 'numeric': True, 'ndim': 2, 'dims': [{'param': 'row_dim', 'default': 'row'}, {'param': 'field_dim', 'default': 'field'}], 'labels': [], 'parallel': []}, {'version': 1, 'numeric': True, 'ndim': 2, 'dims': [{'param': 'row_dim', 'default': 'row'}, {'param': 'field_dim', 'default': 'field'}], 'labels': [], 'parallel': []}], 'output': {'mode': 'declare', 'schema': {'ndim': 2, 'numeric': True, 'info_open': True, 'axis_info_open': True}}}, 'resources': {'memory_modes': ['full'], 'supports_cuda': False, 'estimate': 'estimate_memory'}, 'dependencies': ['numpy>=1.24'], 'dependency_imports': [], 'data_formats': {'inputs': [{'logical_type': 'form', 'representations': ['form'], 'metadata': {}}, {'logical_type': 'form', 'representations': ['form'], 'metadata': {}}, {'logical_type': 'form', 'representations': ['form'], 'metadata': {}}], 'outputs': [{'logical_type': 'form', 'representations': ['form'], 'metadata': {}}]}}

    @classmethod
    def estimate_memory(cls, inputs, params, profiles):
        return (32 * 1024 * 1024, 0)

    def run(self, ctx, inputs):
        params = ctx.step_params
        observations, _, _ = data_table(inputs[0], params)
        trans, state_names, dest = data_table(inputs[1], params)
        emit, emit_names, symbols_by_column = data_table(inputs[2], params)
        states = len(state_names)
        if trans.shape[1] != states:
            raise StepError("transition table must be square")
        if emit.shape[0] != states:
            raise StepError("emission table must have one row per state")
        if set(state_names) != set(dest) or set(emit_names) != set(state_names):
            raise StepError("state labels must match")
        trans = trans[:, [dest.index(s) for s in state_names]]
        emit = emit[[emit_names.index(s) for s in state_names]]
        codes = [str(i) for i in range(emit.shape[1])]
        if set(codes) == set(symbols_by_column):
            emit = emit[:, [symbols_by_column.index(code) for code in codes]]
        symbols = observations[:, -1]
        if not np.isfinite(symbols).all() or (symbols != np.floor(symbols)).any():
            raise StepError("symbols must be integers")
        if (symbols < 0).any() or (symbols >= emit.shape[1]).any():
            raise StepError("symbol outside emission table")
        obs = symbols.astype(int)
        for name, matrix in (("transition", trans), ("emission", emit)):
            if (not np.isfinite(matrix).all() or (matrix < 0).any() or (matrix > 1).any()
                    or not np.allclose(matrix.sum(axis=1), 1, rtol=0, atol=1e-12)):
                raise StepError(f"invalid {name} probabilities")
        with np.errstate(divide="ignore"):
            log_trans = np.log(trans)
            log_emit = np.log(emit)
        log_start = np.full(states, -math.log(states))
        n = int(obs.size)
        delta = log_start + log_emit[:, obs[0]]
        back = np.zeros((n, states), dtype=int)
        for t in range(1, n):
            candidates = delta[:, None] + log_trans
            back[t] = np.argmax(candidates, axis=0)
            delta = candidates[back[t], np.arange(states)] + log_emit[:, obs[t]]
        if not np.isfinite(delta).any():
            raise StepError("no positive probability path")
        path = np.zeros(n, dtype=int)
        path[-1] = int(np.argmax(delta))
        for t in range(n - 1, 0, -1):
            path[t - 1] = back[t, path[t]]
        rows = []
        entry = []
        for t in range(n):
            entry.append("t{}".format(t))
            rows.append([float(t), float(path[t]), float(log_emit[path[t], obs[t]])])
        ctx[str(params.get("output", "output"))] = table(
            entry, rows, ["time", "state", "log_emission"]
        )
