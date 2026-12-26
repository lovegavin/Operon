"""Write a Form's sample means to SVG (docs/protocol/operator.md)."""

from sys import float_info
from xml.etree import ElementTree as ET


def _display(value):
    if type(value) is int or value.is_integer():
        return str(int(value))
    return str(value) if abs(value) >= 10**11 else format(value, '.12g')


def _label(name):
    # SVG text collapses whitespace. The title still contains the original key.
    if name != name.strip() or '  ' in name:
        marked = name.replace(' ', '␠')
        return marked if len(marked) <= 22 else marked[:10] + '…' + marked[-10:]
    if name.isdecimal() and len(name) <= 22:
        return name
    return name if len(name) <= 11 else name[:10] + '…'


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
    if len(samples) != len(data) or 'mean' not in features:
        raise ValueError('Expected one mean per labeled group')
    means = {}
    for label, position in samples.items():
        if not label.strip() or not label.isprintable():
            raise ValueError('Expected a printable group name')
        row = data[position]
        if not isinstance(row, list) or len(row) != len(features):
            raise ValueError('Expected rectangular group data')
        mean = row[features['mean']]
        if type(mean) not in (float, int) or not -float_info.max <= mean <= float_info.max:
            raise ValueError('Expected a finite group mean')
        means[label] = mean

    # Normalize before computing the span: max - min can overflow for finite inputs.
    scale = max(map(abs, means.values())) or 1
    low = min(0, min(means.values())) / scale
    high = max(0, max(means.values())) / scale
    pixels = 460 / (high - low or 1)
    labels = {key: _label(key) for key in sorted(means)}
    if len(set(labels.values())) != len(labels):
        labels = {key: f'{i}. {text}' for i, (key, text) in enumerate(labels.items(), 1)}
    captions = {key: _display(value) for key, value in means.items()}
    left = max(208, 40 + 15 * max(map(len, labels.values())))
    width = left + 482 + max(160, 10 + 10 * max(map(len, captions.values())))
    zero = left - low * pixels
    height = 88 + len(means) * 40
    svg = ET.Element('svg', xmlns='http://www.w3.org/2000/svg', width=str(width), height=str(height),
                     viewBox=f'0 0 {width} {height}', role='img', fill='#19354a',
                     **{'font-family': 'sans-serif', 'font-size': '14'})
    ET.SubElement(svg, 'title').text = '各组均值'
    ET.SubElement(svg, 'rect', width=str(width), height=str(height), fill='white')
    ET.SubElement(svg, 'text', x='20', y='30', **{'font-size': '20'}).text = '各组均值'
    for i, (label, text) in enumerate(labels.items()):
        mean = means[label]
        y = 64 + i * 40
        end = zero + (mean / scale) * pixels
        row = ET.SubElement(svg, 'g')
        exact = captions[label]
        ET.SubElement(row, 'title').text = f'{label}: {exact}'
        name = ET.SubElement(row, 'text', x='20', y=str(y + 5))
        name.text = text
        ET.SubElement(row, 'rect', x=f'{min(zero, end):.3f}', y=str(y - 11),
                      width=f'{abs(end - zero):.3f}', height='22', rx='3',
                      fill='#177876' if mean >= 0 else '#b44928')
        ET.SubElement(row, 'text', x=str(left + 482), y=str(y + 5)).text = exact
    ET.SubElement(svg, 'line', x1=f'{zero:.3f}', x2=f'{zero:.3f}', y1='42',
                  y2=str(height - 32), stroke='#527082')
    ET.SubElement(svg, 'text', x=f'{zero:.3f}', y=str(height - 12), **{'text-anchor': 'middle'}).text = '0'
    return {'svg': ET.tostring(svg, encoding='unicode')}
