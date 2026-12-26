"""Read grouped CSV into a Form with literal sample labels (docs/protocol/operator.md)."""

import csv
from decimal import Context, Decimal, DecimalException, Inexact, InvalidOperation, Overflow
import io
import math
from sys import float_info


def _result(numerator, denominator, field):
    # Emit exact whole results outside the safe integer range. For a fractional
    # result, round only once, directly from the accumulated decimal ratio.
    # A value above the finite limit can still round down to float_info.max.
    if abs(numerator) > int(float_info.max) * denominator:
        raise ValueError(f'Group {field} exceeds the finite number range')
    value = numerator / denominator
    if not value and numerator:
        raise ValueError(f'Nonzero group {field} underflows the finite number range')
    if abs(value) >= 2**53 and numerator % denominator == 0:
        return numerator // denominator
    return value


def run(inputs, params) -> dict:
    rows = csv.reader(io.StringIO(inputs['csv'].removeprefix('\ufeff'), newline=''), strict=True)
    # The text bounds significant digits. Finite nonzero floats span powers -324 to 308.
    # Reserve room for alignment and carries, and never silently round an addition.
    arithmetic = Context(prec=len(inputs['csv']) + 640, traps=[Inexact, InvalidOperation, Overflow])
    buckets = {}
    try:
        header = [field.strip() for field in next(rows, [])]
        if not header or not all(header) or len(set(header)) != len(header):
            raise ValueError('CSV requires non-empty, unique column names')
        group, value = params['group'].strip(), params['value'].strip()
        if group not in header or value not in header or group == value:
            raise ValueError('Select distinct group and value columns from the CSV header')
        key_index, number_index = header.index(group), header.index(value)
        for row in rows:
            if not row:
                continue
            if len(row) != len(header):
                raise ValueError(f'CSV line {rows.line_num}: unexpected number of fields')
            key, text = row[key_index], row[number_index].strip()
            if not key.strip() or not key.isprintable():
                raise ValueError(f'CSV line {rows.line_num}: expected a printable group name')
            if not text:
                continue
            try:
                approximate = float(text)
                number = Decimal(text)
            except (ValueError, DecimalException):
                raise ValueError(f'CSV line {rows.line_num}: expected a number in {value!r}') from None
            if not math.isfinite(approximate):
                raise ValueError(f'CSV line {rows.line_num}: expected a finite number in {value!r}')
            if approximate == 0 and number:
                raise ValueError(f'CSV line {rows.line_num}: nonzero measurement underflows in {value!r}')
            count, subtotal = buckets.get(key, (0, Decimal(0)))
            try:
                buckets[key] = count + 1, arithmetic.add(subtotal, number) if number else subtotal
            except DecimalException:
                raise ValueError(f'CSV line {rows.line_num}: cannot sum measurements exactly') from None
    except csv.Error as exc:
        raise ValueError(f'CSV line {rows.line_num}: {exc}') from exc

    if not buckets:
        raise ValueError('CSV contains no non-blank measurements')
    groups, samples, data = [], {}, []
    for key, (count, subtotal) in sorted(buckets.items()):
        n, d = subtotal.as_integer_ratio()
        total = _result(n, d, 'sum')
        mean = _result(n, d * count, 'mean')
        samples[key] = len(data)
        data.append([count, total, mean])
        groups.append({'group': key, 'count': count, 'sum': total, 'mean': mean})
    form = {'dims': ['sample', 'feature'], 'data': data,
            'labels': {'sample': samples, 'feature': {'count': 0, 'sum': 1, 'mean': 2}},
            'info': {'missing_code': None}, 'axis_info': {}}
    return {'form': form, 'groups': groups}
