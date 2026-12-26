"""Write a Form's labeled counts, sums and means to text (docs/protocol/operator.md)."""

import json
from sys import float_info


def _display(value):
    if type(value) is int or value.is_integer():
        return str(int(value))
    return str(value) if abs(value) >= 10**11 else format(value, '.12g')


def run(inputs, params) -> dict:
    form = inputs['groups']
    if not isinstance(form, dict) or form.get('dims') != ['sample', 'feature']:
        raise ValueError('Expected a sample by feature Form')
    data, labels, info = form.get('data'), form.get('labels'), form.get('info')
    if (not isinstance(data, list) or not data or not isinstance(labels, dict)
            or not isinstance(info, dict) or info.get('missing_code', False) is not None
            or not isinstance(form.get('axis_info'), dict)):
        raise ValueError('Invalid group matrix or metadata')
    samples, features = labels.get('sample'), labels.get('feature')
    for index in (samples, features):
        if (not isinstance(index, dict) or not all(isinstance(k, str) and type(i) is int for k, i in index.items())
                or set(index.values()) != set(range(len(index)))):
            raise ValueError('Invalid group label positions')
    if len(samples) != len(data) or not {'count', 'sum', 'mean'} <= features.keys():
        raise ValueError('Expected a count, sum and mean per labeled group')
    lines = {}
    observations = 0
    for label, position in samples.items():
        if not label.strip() or not label.isprintable():
            raise ValueError('Expected a printable group name')
        row = data[position]
        if not isinstance(row, list) or len(row) != len(features):
            raise ValueError('Expected rectangular group data')
        count, total, mean = (row[features[key]] for key in ('count', 'sum', 'mean'))
        if type(count) is not int or count <= 0:
            raise ValueError('Expected a positive integer count')
        if not all(type(n) in (int, float) and -float_info.max <= n <= float_info.max for n in (total, mean)):
            raise ValueError('Expected finite numbers for sum and mean')
        observations += count
        name = json.dumps(label, ensure_ascii=False)
        lines[label] = f'{name}：有效值 {count} 个，合计 {_display(total)}，均值 {_display(mean)}。'

    heading = f'分组汇总：共 {len(lines)} 组，{observations} 个有效值。'
    return {'report': '\n'.join([heading, '', *[lines[key] for key in sorted(lines)]]) + '\n'}
