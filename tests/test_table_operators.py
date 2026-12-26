import json
import runpy
import unittest
from pathlib import Path
from xml.etree import ElementTree as ET


LIBRARY = Path(__file__).resolve().parents[1] / 'library' / 'tables'
SVG = '{http://www.w3.org/2000/svg}'
PARAMS = {'group': 'group', 'value': 'value'}
SAMPLE = 'id,group,value\n01,A,2\n02,A,4\n03,B,10\n04,B,\n05,B,14\n06,A,9\n'


def invoke(name, inputs, params=None):
    source = LIBRARY / name / 'operator.py'
    run = runpy.run_path(str(source))['run']
    result = run(inputs, {} if params is None else params)
    return json.loads(json.dumps(result, allow_nan=False))


class TableOperatorTests(unittest.TestCase):
    def test_standalone_layout_and_declarations(self):
        specs = {
            'table.group': ({'csv': 'text'}, {'form': 'form', 'groups': 'json'},
                            {k: {'type': 'string', 'required': True} for k in PARAMS}),
            'chart.bar': ({'groups': 'form'}, {'svg': 'text'}, {}),
            'report.summary': ({'groups': 'form'}, {'report': 'text'}, {}),
            'table.m49_region': ({'csv': 'text'}, {'form': 'form', 'groups': 'json'},
                                 {k: {'type': 'string', 'required': True} for k in ('column', 'value')}),
        }
        self.assertEqual({p.name for p in LIBRARY.iterdir()}, set(specs) | {'pyproject.toml', 'setup.py'})
        self.assertTrue((LIBRARY / 'pyproject.toml').is_file())
        for name, (inputs, outputs, parameters) in specs.items():
            directory = LIBRARY / name
            self.assertEqual({p.name for p in directory.iterdir()},
                             {'operator.json', 'operator.py', 'asset-plan.json', 'validation.json'})
            expected = {'library_id': 'tables', 'library_version': '1.3.0', 'operator_id': name,
                        'inputs': inputs, 'outputs': outputs,
                        'parameters': parameters, 'environment': [], 'assets': []}
            if name == 'table.m49_region':
                expected['environment'] = ['m49_regions']
                expected['assets'] = [{
                    'id': 'm49_regions', 'kind': 'file', 'mount': 'm49-regions.csv', 'required': True,
                    'selector': {
                        'sha256': 'c6ddcd90c728bc0c7a4996df9c3d4ff21242b8666c772f878db39fbe2f624fc1',
                        'min_bytes': 68, 'max_bytes': 68,
                    },
                }]
            self.assertEqual(json.loads((directory / 'operator.json').read_text(encoding='utf-8')), expected)
            plan = json.loads((directory / 'asset-plan.json').read_bytes())
            self.assertEqual(plan['source'], {'type': 'operator', 'operator': name})
            self.assertEqual([entry['id'] for entry in plan['entries']], expected['environment'])
            evidence = json.loads((directory / 'validation.json').read_bytes())
            self.assertEqual(evidence['operator'], {k: expected[k] for k in
                                                    ('library_id', 'library_version', 'operator_id')})
            self.assertTrue(evidence['cases'])

    def test_group_and_fan_out_with_form_only(self):
        result = invoke('table.group', {'csv': SAMPLE}, PARAMS)
        form = result['form']
        self.assertEqual(form['data'], [[3, 15, 5], [2, 24, 12]])
        self.assertEqual(form['labels']['sample'], {'A': 0, 'B': 1})
        self.assertEqual(result['groups'], [
            {'group': 'A', 'count': 3, 'sum': 15, 'mean': 5},
            {'group': 'B', 'count': 2, 'sum': 24, 'mean': 12},
        ])
        for name, output in [('chart.bar', 'svg'), ('report.summary', 'report')]:
            first = invoke(name, {'groups': form})
            self.assertEqual(set(first), {output})
            self.assertIsInstance(first[output], str)
            self.assertEqual(first, invoke(name, {'groups': json.loads(json.dumps(form, sort_keys=True))}))
        report = invoke('report.summary', {'groups': form})['report']
        self.assertIn('2 组，5 个有效值', report)
        self.assertIn('合计 24，均值 12', report)
        self.assertNotIn('%', report)

    def test_bom_quotes_whitespace_and_numerical_cancellation(self):
        text = '\ufeff measure , team \r\n 1e16 ,"X,Y"\r\n\r\n1,"X,Y"\r\n-1e16,"X,Y"\r\n ,N\r\n'
        result = invoke('table.group', {'csv': text}, {'group': 'team', 'value': 'measure'})
        self.assertEqual(result['groups'], [{'group': 'X,Y', 'count': 3, 'sum': 1, 'mean': 1 / 3}])

    def test_invalid_csv_data_is_not_silently_dropped(self):
        for csv in ['', 'group,value\n', 'group,other\nA,2', 'group, value ,value\nA,2,3',
                    'group,value\nA, ', 'group,value\n,1', 'group,value\nA',
                    'group,value\nA,1,2', 'group,value\n"unterminated,2',
                    'group,value\nA,1e308\nA,1e308', 'group,value\nA\x00B,1']:
            with self.subTest(csv=csv), self.assertRaises(ValueError):
                invoke('table.group', {'csv': csv}, PARAMS)
        for value in ['n/a', 'NaN', 'Infinity', '-inf', '1e999']:
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, 'line 3'):
                invoke('table.group', {'csv': f'group,value\nA,1\nB,{value}'}, PARAMS)

    def test_label_cannot_inject_svg_or_break_plain_text_quoting(self):
        label = '<script>"&</script>'
        groups = invoke('table.group', {'csv': 'group,value\n"<script>""&</script>",2'}, PARAMS)
        svg = invoke('chart.bar', {'groups': groups['form']})['svg']
        doc = ET.fromstring(svg)
        self.assertEqual(doc.tag, SVG + 'svg')
        self.assertNotIn('<script>', svg)
        self.assertIn(label, ''.join(doc.itertext()))
        self.assertIn(json.dumps(label), invoke('report.summary', {'groups': groups['form']})['report'])

    def test_negative_zero_positive_and_extreme_means_use_one_zero_axis(self):
        for values in [(-1e308, 0, 1e308), (-4, -1), (0, 0), (1, 4)]:
            raw = 'group,value\n' + ''.join(f'{i},{n}\n' for i, n in enumerate(values))
            groups = invoke('table.group', {'csv': raw}, PARAMS)['form']
            doc = ET.fromstring(invoke('chart.bar', {'groups': groups})['svg'])
            zero = float(doc.find(SVG + 'line').get('x1'))
            bars = doc.findall(f'{SVG}g/{SVG}rect')
            self.assertEqual(len(bars), len(values))
            for bar, value in zip(bars, values):
                x, width = float(bar.get('x')), float(bar.get('width'))
                self.assertGreaterEqual(width, 0)
                self.assertEqual(width == 0, value == 0)
                self.assertAlmostEqual(x + width if value < 0 else x, zero, delta=0.001)

    def test_bad_json_inputs_fail_before_rendering(self):
        row = {'group': 'A', 'count': 1, 'sum': 2, 'mean': 2}
        for name in ('chart.bar', 'report.summary'):
            for groups in [None, [], {}, [1], [row, row], [dict(row, group='\x00')],
                           [dict(row, mean=True)], [dict(row, mean=float('inf'))]]:
                with self.subTest(name=name, groups=groups), self.assertRaises(ValueError):
                    invoke(name, {'groups': groups})
        for fields in [{'count': 0}, {'count': True}, {'sum': float('nan')}]:
            with self.assertRaises(ValueError):
                invoke('report.summary', {'groups': [{**row, **fields}]})


if __name__ == '__main__':
    unittest.main()
