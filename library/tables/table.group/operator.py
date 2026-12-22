"""Group CSV values. Blank measurements are missing, never zero."""

import csv
import io
import math


def run(inputs, params) -> dict:
    rows = csv.reader(io.StringIO(inputs['csv'].removeprefix('\ufeff'), newline=''), strict=True)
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
            key, text = row[key_index].strip(), row[number_index].strip()
            if not key or not key.isprintable():
                raise ValueError(f'CSV line {rows.line_num}: expected a printable group name')
            if not text:
                continue
            try:
                number = float(text)
            except ValueError:
                raise ValueError(f'CSV line {rows.line_num}: expected a number in {value!r}') from None
            if not math.isfinite(number):
                raise ValueError(f'CSV line {rows.line_num}: expected a finite number in {value!r}')
            buckets.setdefault(key, []).append(number)
    except csv.Error as exc:
        raise ValueError(f'CSV line {rows.line_num}: {exc}') from exc

    if not buckets:
        raise ValueError('CSV contains no non-blank measurements')
    groups = []
    for key, numbers in sorted(buckets.items()):
        try:
            total = math.fsum(numbers)
        except OverflowError:
            raise ValueError('Group sum exceeds the finite number range') from None
        count = len(numbers)
        groups.append({'group': key, 'count': count, 'sum': total, 'mean': total / count})
    return {'groups': groups}
