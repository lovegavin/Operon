"""Render a standalone, zero-based horizontal bar chart of group means."""

import math
from xml.etree import ElementTree as ET


def run(inputs, params) -> dict:
    groups = inputs['groups']
    if not isinstance(groups, list) or not groups:
        raise ValueError('Expected a non-empty list of groups')
    means = {}
    for item in groups:
        if not isinstance(item, dict):
            raise ValueError('Expected a group record')
        label, mean = item.get('group'), item.get('mean')
        if not isinstance(label, str) or not label.strip() or not label.isprintable() or label in means:
            raise ValueError('Expected a unique, printable group name')
        if type(mean) not in (float, int) or not math.isfinite(mean):
            raise ValueError('Expected a finite group mean')
        means[label] = mean

    # Normalize before computing the span: max - min can overflow for finite inputs.
    scale = max(map(abs, means.values())) or 1
    low = min(0, min(means.values())) / scale
    high = max(0, max(means.values())) / scale
    pixels = 460 / (high - low or 1)
    zero = 208 - low * pixels
    height = 88 + len(means) * 40
    svg = ET.Element('svg', xmlns='http://www.w3.org/2000/svg', width='850', height=str(height),
                     viewBox=f'0 0 850 {height}', role='img', fill='#19354a',
                     **{'font-family': 'sans-serif', 'font-size': '14'})
    ET.SubElement(svg, 'title').text = '各组均值'
    ET.SubElement(svg, 'rect', width='850', height=str(height), fill='white')
    ET.SubElement(svg, 'text', x='20', y='30', **{'font-size': '20'}).text = '各组均值'
    for i, (label, mean) in enumerate(sorted(means.items())):
        y = 64 + i * 40
        end = zero + (mean / scale) * pixels
        row = ET.SubElement(svg, 'g')
        ET.SubElement(row, 'title').text = f'{label}: {mean:.12g}'
        name = ET.SubElement(row, 'text', x='20', y=str(y + 5))
        name.text = label if len(label) <= 11 else label[:10] + '…'
        ET.SubElement(row, 'rect', x=f'{min(zero, end):.3f}', y=str(y - 11),
                      width=f'{abs(end - zero):.3f}', height='22', rx='3',
                      fill='#177876' if mean >= 0 else '#b44928')
        ET.SubElement(row, 'text', x='690', y=str(y + 5)).text = f'{mean:.12g}'
    ET.SubElement(svg, 'line', x1=f'{zero:.3f}', x2=f'{zero:.3f}', y1='42',
                  y2=str(height - 32), stroke='#527082')
    ET.SubElement(svg, 'text', x=f'{zero:.3f}', y=str(height - 12), **{'text-anchor': 'middle'}).text = '0'
    return {'svg': ET.tostring(svg, encoding='unicode')}
