"""Summarize the supplied groups as plain text, without inferring units."""

import json
import math


def _display(value):
    if type(value) is int or value.is_integer():
        return str(int(value))
    return str(value) if abs(value) >= 10**11 else format(value, '.12g')


def run(inputs, params) -> dict:
    groups = inputs['groups']
    if not isinstance(groups, list) or not groups:
        raise ValueError('Expected a non-empty list of groups')
    lines = {}
    observations = 0
    for item in groups:
        if not isinstance(item, dict):
            raise ValueError('Expected a group record')
        label, count = item.get('group'), item.get('count')
        total, mean = item.get('sum'), item.get('mean')
        if not isinstance(label, str) or not label.strip() or not label.isprintable() or label in lines:
            raise ValueError('Expected a unique, printable group name')
        if type(count) is not int or count <= 0:
            raise ValueError('Expected a positive integer count')
        if not all(type(n) in (int, float) and math.isfinite(n) for n in (total, mean)):
            raise ValueError('Expected finite numbers for sum and mean')
        observations += count
        name = json.dumps(label, ensure_ascii=False)
        lines[label] = f'{name}：有效值 {count} 个，合计 {_display(total)}，均值 {_display(mean)}。'

    heading = f'分组汇总：共 {len(lines)} 组，{observations} 个有效值。'
    return {'report': '\n'.join([heading, '', *[lines[key] for key in sorted(lines)]]) + '\n'}
