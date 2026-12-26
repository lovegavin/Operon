"""Read CSV into a Form grouped by English UN M49 names (docs/protocol/operator.md)."""

import csv
from decimal import Context, Decimal, DecimalException, Inexact, InvalidOperation, Overflow
import io
import math
from sys import float_info


def _result(numerator, denominator, field):
    # Round the sum and mean independently from the exact decimal subtotal.
    if abs(numerator) > int(float_info.max) * denominator:
        raise ValueError(f'Group {field} exceeds the finite number range')
    value = numerator / denominator
    if not value and numerator:
        raise ValueError(f'Nonzero group {field} underflows the finite number range')
    if abs(value) >= 2**53 and numerator % denominator == 0:
        return numerator // denominator
    return value


def run(inputs, params) -> dict:
    # UN Statistics Division, https://unstats.un.org/unsd/methodology/m49/overview/
    # Distinct nonempty Region Code and Region Name pairs, ordered by code.
    with open('m49-regions.csv', encoding='utf-8', newline='') as stream:
        regions = {item['code']: item['region'] for item in csv.DictReader(stream)}
    rows = csv.reader(io.StringIO(inputs['csv'].removeprefix('\ufeff'), newline=''), strict=True)
    # Bound decimal digits by the source length plus the span of finite exponents.
    arithmetic = Context(prec=len(inputs['csv']) + 640, traps=[Inexact, InvalidOperation, Overflow])
    buckets = {}
    try:
        header = [field.strip() for field in next(rows, [])]
        if not header or not all(header) or len(set(header)) != len(header):
            raise ValueError('CSV requires non-empty, unique column names')
        column, value = params['column'].strip(), params['value'].strip()
        if column not in header:
            raise ValueError('Select an M49 region column from the CSV header')
        if value not in header or column == value:
            raise ValueError('Select distinct region and value columns from the CSV header')
        code_index, value_index = header.index(column), header.index(value)
        for row in rows:
            if not row:
                continue
            if len(row) != len(header):
                raise ValueError(f'CSV line {rows.line_num}: unexpected number of fields')
            code, text = row[code_index].strip(), row[value_index].strip()
            if code not in regions:
                raise ValueError(f'CSV line {rows.line_num}: expected a three-digit M49 region code')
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
            region = regions[code]
            count, subtotal = buckets.get(region, (0, Decimal(0)))
            try:
                buckets[region] = count + 1, arithmetic.add(subtotal, number) if number else subtotal
            except DecimalException:
                raise ValueError(f'CSV line {rows.line_num}: cannot sum measurements exactly') from None
    except csv.Error as exc:
        raise ValueError(f'CSV line {rows.line_num}: {exc}') from exc

    if not buckets:
        raise ValueError('CSV contains no non-blank measurements')
    groups, samples, data = [], {}, []
    for region, (count, subtotal) in sorted(buckets.items()):
        n, d = subtotal.as_integer_ratio()
        total = _result(n, d, 'sum')
        mean = _result(n, d * count, 'mean')
        samples[region] = len(data)
        data.append([count, total, mean])
        groups.append({'group': region, 'count': count, 'sum': total, 'mean': mean})
    form = {'dims': ['sample', 'feature'], 'data': data,
            'labels': {'sample': samples, 'feature': {'count': 0, 'sum': 1, 'mean': 2}},
            'info': {'missing_code': None}, 'axis_info': {}}
    return {'form': form, 'groups': groups}
