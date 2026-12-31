"""construct_sequence_qc: hard sequence gates for designed binders and VHH domains.

Checks the properties that decide whether a designed sequence is a usable
molecule at all: length window, standard-residue alphabet, cysteine count,
signal-peptide and purification-tag motifs, and (for VHH) the immunoglobulin
framework anchors together with CDR lengths and framework identity against the
scaffold the design started from.
"""

from __future__ import annotations

import numpy as np

from src.core import Form, StepError
from src.task.context import Context
from src.task.step.base import Step

from ._protein_qc_utils import raw_sequences

_KD = {
    'A': 1.8, 'R': -4.5, 'N': -3.5, 'D': -3.5, 'C': 2.5, 'Q': -3.5, 'E': -3.5,
    'G': -0.4, 'H': -3.2, 'I': 4.5, 'L': 3.8, 'K': -3.9, 'M': 1.9, 'F': 2.8,
    'P': -1.6, 'S': -0.8, 'T': -0.7, 'W': -0.9, 'Y': -1.3, 'V': 4.2,
}
_HYDROPHOBIC = set('AVILMFWY')
_TAGS = {
    'his6': 'HHHHHH', 'flag': 'DYKDDDDK', 'myc': 'EQKLISEEDL', 'strep': 'WSHPQFEK',
    'ha': 'YPYDVPDYA', 'tev': 'ENLYFQG', 'thrombin': 'LVPRGS', 'sumo': 'GGGGSDSEVNQEAKPEVKPEV',
}
_STATISTICS = [
    'length', 'n_nonstandard', 'n_cysteine', 'has_signal_peptide', 'has_tag',
    'gravy', 'net_charge', 'cdr1_length', 'cdr2_length', 'cdr3_length',
    'framework_identity', 'n_failed_gates', 'pass',
]


def _decode(form, sequence_dim, position_dim, operator):
    values = raw_sequences(form, sequence_dim)
    if values is not None:
        return list(values)
    from ._sequence_common import decode_sequences
    return decode_sequences(form, sequence_dim, position_dim)


def _signal_peptide(sequence, window):
    """Heuristic: hydrophobic N-terminal h-region followed by a small-residue cleavage site."""
    head = sequence[:max(int(window), 10)]
    if not head.startswith('M') or len(head) < 12:
        return 0.0
    hydrophobic = sum(1 for aa in head[:20] if aa in _HYDROPHOBIC) / min(len(head), 20)
    cleavage = any(sequence[start] in 'AGSTC' and sequence[start + 1] in 'AQGST'
                   for start in range(15, min(len(sequence) - 2, 30)))
    return 1.0 if hydrophobic >= 0.5 and cleavage else 0.0


def _net_charge(sequence):
    positive = sequence.count('K') + sequence.count('R') + 0.1 * sequence.count('H')
    negative = sequence.count('D') + sequence.count('E')
    return float(positive - negative)


def _anchors(sequence):
    """Approximate Kabat anchors: FR1 start, CDR1, FR2, CDR2, FR3, CDR3, FR4."""
    import re
    fr1 = re.match(r'^[QEAD][VLI][QLK][LV]', sequence)
    wvrq = re.search(r'W[VI]RQ', sequence)
    lewv = re.search(r'LEW[VI]', sequence)
    fr3 = re.search(r'RFT[IS]', sequence)
    fr4 = re.search(r'WGQG', sequence)
    first_cys = sequence.find('C', 15)
    if not (fr1 and wvrq and lewv and fr3 and fr4 and first_cys >= 0):
        return None
    cdr1_start, cdr1_end = first_cys + 1, wvrq.start() - 1
    cdr2_start, cdr2_end = lewv.end(), fr3.start() - 1
    cys_before_cdr3 = sequence.rfind('C', 85, fr4.start())
    if cys_before_cdr3 < 0:
        cys_before_cdr3 = sequence.rfind('C', 60, fr4.start())
    cdr3_start = (cys_before_cdr3 + 1) if cys_before_cdr3 >= 0 else fr4.start()
    return {
        'cdr1': (cdr1_start, cdr1_end), 'cdr2': (cdr2_start, cdr2_end),
        'cdr3': (cdr3_start, fr4.start() - 1), 'fr4_start': fr4.start(),
        'fr1_ok': 1.0, 'fr4_ok': 1.0,
    }


def _framework_identity(sequence, template, anchors):
    if not template or len(template) != len(sequence) or anchors is None:
        return float('nan')
    spans = [anchors['cdr1'], anchors['cdr2'], anchors['cdr3']]
    inside = set()
    for start, end in spans:
        inside.update(range(start, end + 1))
    positions = [i for i in range(len(sequence)) if i not in inside]
    if not positions:
        return float('nan')
    same = sum(1 for i in positions if sequence[i] == template[i])
    return same / len(positions)


class ConstructSequenceQcStep(Step):
    provider = 'operonsi-core'
    parameters_file = 'construct_sequence_qc.ConstructSequenceQcStep.parameters.json'
    definition = {
        'protocol_revision': '1.0',
        'required_assets': [],
        'data_formats': {
            'inputs': [{'logical_type': 'form', 'representations': ['form'], 'metadata': {}}],
            'outputs': [{'logical_type': 'form', 'representations': ['form'], 'metadata': {}}],
        },
        'protocol_version': 1,
        'id': 'construct_sequence_qc',
        'version': '1.0.0',
        'kind': 'operator',
        'title': 'Construct sequence QC',
        'description': 'Hard sequence gates for minibinders and VHH domains: length, alphabet, cysteines, signal peptide, tags, CDR lengths, framework identity.',
        'category': 'Proteomics',
        'icon': 'ShieldCheck',
        'contracts': {
            'version': 1,
            'inputs': [{
                'version': 1, 'ndim': 2, 'numeric': True,
                'info': {'representation': {'type': 'string', 'const': 'sequence_codes'},
                         'alphabet': {'type': 'string', 'const': 'protein'},
                         'missing_code': {'type': ['number', 'null']}},
                'dims': [{'param': 'sequence_dim', 'default': 'sequence'},
                         {'param': 'position_dim', 'default': 'position'}],
                'labels': [], 'parallel': [],
            }],
            'output': {'mode': 'declare', 'schema': {'ndim': 2, 'numeric': True, 'info_open': True, 'axis_info_open': True}},
        },
        'resources': {'memory_modes': ['full'], 'supports_cuda': False, 'estimate': 'estimate_memory'},
        'inputs_arity': 1,
        'outputs': [],
        'output_parameter': 'output',
    }

    def run(self, ctx: Context, inputs) -> None:
        params = ctx.step_params
        sequence_dim = params.get('sequence_dim', 'sequence')
        position_dim = params.get('position_dim', 'position')
        construct = str(params.get('construct_type') or 'minibinder')
        min_length = int(params.get('min_length', 40))
        max_length = int(params.get('max_length', 150))
        min_cys = int(params.get('min_cysteine', 0))
        max_cys = int(params.get('max_cysteine', 4))
        cdr3_min = int(params.get('cdr3_min_length', 5))
        cdr3_max = int(params.get('cdr3_max_length', 25))
        template = str(params.get('template_sequence') or '').strip().upper()
        window = int(params.get('signal_peptide_window', 25))
        statistic_dim = params.get('statistic_dim', 'statistic')
        out_name = params.get('output', self.name)
        if construct not in ('minibinder', 'vhh'):
            raise StepError("construct_sequence_qc: construct_type must be 'minibinder' or 'vhh'")
        form = inputs[0]
        names = list(form.labels[sequence_dim])
        sequences = _decode(form, sequence_dim, position_dim, 'construct_sequence_qc')
        rows, kept_names, failures = [], [], []
        for name, raw in zip(names, sequences):
            sequence = str(raw).upper().strip()
            failures_here = []
            n_nonstandard = sum(1 for aa in sequence if aa not in _KD)
            if not sequence or n_nonstandard:
                failures_here.append('nonstandard_residues' if sequence else 'empty_sequence')
            if len(sequence) < min_length:
                failures_here.append(f'length<{min_length}')
            if len(sequence) > max_length:
                failures_here.append(f'length>{max_length}')
            n_cys = sequence.count('C')
            if n_cys < min_cys or n_cys > max_cys:
                failures_here.append(f'cysteine_count={n_cys}')
            signal = _signal_peptide(sequence, window)
            if signal:
                failures_here.append('signal_peptide_motif')
            tag = next((label for label, motif in _TAGS.items() if motif in sequence), '')
            if tag:
                failures_here.append('tag:' + tag)
            gravy = float(np.mean([_KD.get(aa, 0.0) for aa in sequence])) if sequence else float('nan')
            anchors = _anchors(sequence) if construct == 'vhh' else None
            cdr1 = cdr2 = cdr3 = 0
            identity = float('nan')
            if construct == 'vhh':
                if anchors is None:
                    failures_here.append('framework_anchors_missing')
                else:
                    cdr1 = anchors['cdr1'][1] - anchors['cdr1'][0] + 1
                    cdr2 = anchors['cdr2'][1] - anchors['cdr2'][0] + 1
                    cdr3 = anchors['cdr3'][1] - anchors['cdr3'][0] + 1
                    if not (cdr3_min <= cdr3 <= cdr3_max):
                        failures_here.append(f'cdr3_length={cdr3}')
                    identity = _framework_identity(sequence, template, anchors)
                    if template and not np.isnan(identity) and identity < 0.98:
                        failures_here.append(f'framework_identity={identity:.3f}')
            rows.append([len(sequence), n_nonstandard, n_cys, signal, 1.0 if tag else 0.0,
                         gravy, _net_charge(sequence), cdr1, cdr2, cdr3, identity,
                         float(len(failures_here)), 0.0 if failures_here else 1.0])
            kept_names.append(name)
            if failures_here:
                failures.append({'name': name, 'reasons': failures_here})
        data = np.asarray(rows, dtype=np.float32)
        out = Form(
            data=data, dims=[sequence_dim, statistic_dim],
            labels={sequence_dim: {name: index for index, name in enumerate(kept_names)},
                    statistic_dim: {stat: index for index, stat in enumerate(_STATISTICS)}},
            info={'missing_code': np.nan, 'construct_type': construct},
        )
        out.validate()
        ctx[out_name] = out
        self._export_data = {
            'construct_type': construct, 'n_sequences': len(kept_names),
            'n_pass': int(data[:, -1].sum()) if len(data) else 0,
            'failures': failures,
        }

    @classmethod
    def estimate_memory(cls, inputs, params, profiles):
        return (2 * 1024 * 1024, 512 * 1024)

    def export(self, ctx) -> dict:
        return getattr(self, '_export_data', {})
