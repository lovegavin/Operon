"""Live, localized selector geometry for docs/protocol/operator-library.md."""

import hashlib
import json
import os

import httpx
import pytest

from test_studio_analysis_live import live_studio, studio_chrome
from test_studio_operator_catalog_live import official_library, tables


GEOMETRY = r"""/* canvas */
  const frame = document.querySelector('iframe'), win = doc.defaultView;
  const buttons = () => [...doc.querySelectorAll('#canvas-sources .catalog-choices [data-source]')];
  const lang = doc.querySelector('#lang'), samples = [];
  await wait('official catalog', () => buttons().length === 3);

  function measure(button, zoom) {
    const count = button.querySelector('strong');
    const box = button.getBoundingClientRect(), number = count.getBoundingClientRect();
    const title = doc.createRange();
    title.selectNodeContents(button);
    title.setEndBefore(count);
    const label = title.getBoundingClientRect();
    return {
      source:button.dataset.source, label:title.toString().trim(), count:Number(count.textContent),
      shown:count.checkVisibility() && label.width > 0 && number.width > 0,
      top:(label.top - box.top) / zoom, bottom:(box.bottom - number.bottom) / zoom,
      gap:(number.top - label.bottom) / zoom, baseline:number.bottom / zoom,
      side:Math.min(label.left - box.left, box.right - label.right,
                    number.left - box.left, box.right - number.right) / zoom,
      overflow:Math.max(button.scrollHeight - button.clientHeight, button.scrollWidth - button.clientWidth)
    };
  }

  for (const locale of ['zh', 'en']) {
    lang.value = locale;
    lang.dispatchEvent(new win.Event('change', {bubbles:true}));
    await wait('translated catalog', () => doc.documentElement.lang.startsWith(locale) && buttons().length === 3);
    for (const [width, height, zoom] of [[1536,960,1.25], [1440,900,1], [1280,800,1.5],
                                         [1024,768,1], [981,720,1.25], [768,1024,.8],
                                         [661,800,1.25], [390,844,1]]) {
      frame.width = width;
      frame.height = height;
      doc.documentElement.style.zoom = zoom;
      for (const source of ['reader', 'compute', 'writer', 'operators', 'readers', 'installed']) {
        doc.querySelector('#canvas-sources [data-source="' + source + '"]').click();
        await doc.fonts.ready;
        await new Promise(resolve => win.requestAnimationFrame(resolve));
        const active = doc.querySelector('#canvas-sources [aria-pressed="true"]');
        check(active?.dataset.source === source && win.innerWidth === width, 'rendered source and viewport');
        samples.push({locale, width, zoom, source, tabs:buttons().map(button => measure(button, zoom))});
      }
    }
  }
  await observe({samples});
"""


@pytest.mark.parametrize('live_studio', [GEOMETRY], indirect=True, ids=['bilingual'])
def test_canvas_catalog_titles_and_counts_fit(official_library, live_studio, record_property):
    listing, _ = official_library
    index = listing['official_catalog']
    totals = [1, len(listing['operators']) - 2, 1]
    reference = [len(index['operators']), len(index['readers'])]
    labels = {'zh': ['读取器', '算子', '写出器'], 'en': ['Readers', 'Operators', 'Writers']}
    original = {'zh': ['原库算子', '原库读取器'], 'en': ['Operators', 'Readers']}
    seen = live_studio[0].get(timeout=45)
    assert 'samples' in seen, seen
    record_property('canvas_catalog_geometry', json.dumps(seen, ensure_ascii=False))
    assert len(seen['samples']) == 2 * 8 * 6
    for sample in seen['samples']:
        tabs = sample['tabs']
        browsing = sample['source'] in ('operators', 'readers')
        expected = ['operators', 'readers'] if browsing else ['reader', 'compute', 'writer']
        assert [tab['source'] for tab in tabs] == expected
        assert [tab['label'] for tab in tabs] == (original if browsing else labels)[sample['locale']]
        assert [tab['count'] for tab in tabs] == (reference if browsing else totals)
        bottoms = [tab['baseline'] for tab in tabs]
        assert max(bottoms) - min(bottoms) <= 1, sample
        for tab in tabs:
            assert tab['shown'] and tab['overflow'] <= 1, sample
            assert min(tab['top'], tab['bottom']) >= 3, sample
            assert tab['gap'] >= 0 and tab['side'] >= -0.5, sample


PARAMETERS = r"""/* canvas */
  const frame = document.querySelector('iframe'), win = doc.defaultView, q = s => doc.querySelector(s);
  const names = ['read_table', 'impute', 'min_max_scale', 'softmax', 'rank_transform', 'describe'];
  const controls = [], details = [];
  const change = (el, value, type) => {
    el.value = value;
    el.dispatchEvent(new win.Event(type, {bubbles:true}));
  };
  const languages = ['zh', 'en', 'zh'];
  const language = locale => change(q('#lang'), locale, 'change');
  const open = async (page, name) => {
    const id = 'operon-seed.' + name;
    const selector = (page === 'canvas' ? '#canvas-palette' : '#operator-list') + ' [data-operator="' + id + '"]';
    await wait('installed ' + page, () => q('#' + page + '-sources [data-source="installed"]'));
    change(q('#' + page + '-search'), id, 'input');
    await wait('find ' + id, () => q(selector));
    q(selector).click();
    return q(selector).dataset.version;
  };
  frame.width = 1280;
  frame.height = 800;
  for (const name of names.slice(0, -1)) {
    const version = await open('canvas', name);
    for (const locale of languages) {
      language(locale);
      const fields = {};
      for (const el of doc.querySelectorAll('#canvas-inspector [data-param]')) {
        const key = el.dataset.param;
        const choices = [...el.options || []].filter(o => !o.disabled).map(o => [o.value, o.label]);
        const initial = el.value;
        const written = choices.map(([value]) => {
          change(el, value, 'input');
          return JSON.parse(q('#canvas-inspector [data-params-json]').value)[key];
        });
        fields[key] = {choices, initial, written, visible:el.checkVisibility(),
          help:el.closest('label').querySelector('small.muted')?.innerText || ''};
      }
      controls.push({name, version, locale, fields});
    }
  }
  await workspacePage('operators');
  const detail = q('#operator-detail'), root = doc.documentElement;
  for (const name of names) {
    const version = await open('operator', name);
    await wait('detail ' + name, () => {
      const raw = detail.querySelector('.operator-raw-json');
      return raw && JSON.parse(raw.textContent).operator_id === 'operon-seed.' + name;
    });
    for (const locale of languages) {
      language(locale);
      const table = detail.querySelector('.operator-param-table');
      const rows = [...table?.tBodies[0].rows || []].map(row => {
        const [key, type, required, description] = row.cells;
        const choices = [...description.querySelectorAll('li')].map(item =>
          [item.querySelector('code')?.innerText, item.querySelector('span')?.innerText]);
        return {key:key.innerText, type:type.innerText, required:required.innerText,
          help:description.innerText, choices};
      });
      const sizes = [];
      for (const [width,zoom] of [[1280,1], [1024,1.5], [768,1], [768,1.25], [390,1], [320,1]]) {
        frame.width = width;
        root.style.zoom = zoom;
        await doc.fonts.ready;
        await new Promise(resolve => win.requestAnimationFrame(resolve));
        const cells = [...detail.querySelectorAll('td, td li, td li code, td li span')];
        const over = el => el.scrollWidth - el.clientWidth;
        sizes.push({width:win.innerWidth, zoom, page:over(root), detail:over(detail),
          cells:Math.max(0, ...cells.map(over)),
          visible:detail.checkVisibility() && cells.every(el => el.checkVisibility() && el.offsetWidth > 0)});
      }
      details.push({name, version, locale, rows, sizes, empty:table ? '' : detail.innerText});
      frame.width = 1280;
    }
  }
  await observe({controls, details});
"""


@pytest.mark.parametrize('live_studio', [PARAMETERS], indirect=True, ids=['bilingual-parameters'])
def test_installed_parameters_match_canvas_choices_and_fit(official_library, live_studio, record_property):
    listing, wheel = official_library
    observations, _, _, url = live_studio
    with httpx.Client(base_url=url, trust_env=False) as client:
        build = client.get('/api/status').raise_for_status().json()['product']['build']
        sources = {name: hashlib.sha256(client.get('/' + name).raise_for_status().content).hexdigest()
                   for name in ('app.js', 'style.css')}
    seen = observations.get(timeout=60)
    record_property('studio_parameters', json.dumps(dict(build=build, static=sources, wheel=wheel['sha256'],
                                                        **seen, acceptance=False), ensure_ascii=False))
    if os.getenv('OPERON_TEST_CANVAS_BUILD'):
        assert build == int(os.environ['OPERON_TEST_CANVAS_BUILD'])
    assert 'details' in seen, seen
    values = {'read_table': {'format': ['csv_header', 'csv_no_header', 'tsv_header', 'tsv_no_header', 'json']},
              'impute': {'method': ['median', 'mean', 'min']}}
    assert len(seen['details']) == 18 and len(seen['controls']) == 15
    missing, overflow = [], []
    for view in ('controls', 'details'):
        for i, sample in enumerate(seen[view]):
            name, locale = sample['name'], sample['locale']
            assert locale == ('zh', 'en', 'zh')[i % 3]
            assert sample['version'] == wheel['version']
            identity = dict(library_id='operon-seed', library_version=wheel['version'],
                            operator_id='operon-seed.' + name)
            spec, = [o for o in listing['operators'] if identity.items() <= o.items()]
            desc, = [d for d in listing['operator_descriptions'] if identity.items() <= d.items()]
            hints, params = desc.get('parameter_help', {}), spec['parameters']
            if name in ('read_table', 'impute', 'min_max_scale', 'softmax'):
                assert hints.keys() == params.keys()
            if view == 'controls':
                fields = sample['fields']
            else:
                fields = {row['key']: row for row in sample['rows']}
                if not params:
                    assert ('此算子没有声明参数。' if locale == 'zh' else
                            'This operator declares no parameters.') in sample['empty']
                assert [s['width'] for s in sample['sizes']] == [1280, 1024, 768, 768, 390, 320]
                for size in sample['sizes']:
                    if not size['visible'] or max(size['page'], size['detail'], size['cells']) > 1:
                        overflow.append((name, locale, size))
            assert fields.keys() == params.keys(), sample
            if name == 'read_table':
                assert '001' in fields['info_columns']['help'] and 'id,batch' in fields['info_columns']['help']
                exact = '大整数' if locale == 'zh' else 'large integers'
                assert (exact in fields['columns']['help']) == (wheel['version'] in ('2.3.0', '2.3.1', '2.3.2'))
            elif name == 'impute':
                assert ('一整列或一整行均缺失' if locale == 'zh' else
                        'entirely missing group') in fields['method']['help']
            elif name in ('min_max_scale', 'softmax'):
                terms = ('默认 feature 按行', 'sample 可按列') if locale == 'zh' else (
                    'feature (default) works row by row', 'sample works column by column')
                assert all(term in fields['dim']['help'] for term in terms)
            elif name == 'rank_transform':
                assert not hints and 'method' in fields
            for key, field in fields.items():
                hint = hints.get(key, {})
                choices = [[c['value'], c[locale]] for c in hint.get('choices', [])]
                expected = values.get(name, {}).get(key, [])
                assert [c[0] for c in choices] == expected
                if view == 'controls':
                    assert field['visible'] and field['help'] == hint.get(locale, ''), sample
                    assert field['choices'] == choices and field['written'] == expected, sample
                    if expected:
                        assert field['initial'] == (expected[-1] if i % 3 else '')
                else:
                    assert field['type'] == params[key]['type']
                    labels = ('可选', '必填') if locale == 'zh' else ('Optional', 'Required')
                    assert field['required'] == labels[params[key]['required']]
                    text = hint.get(locale, '无' if locale == 'zh' else 'None')
                    assert field['help'].startswith(text), field
                    if field['choices'] != choices:
                        missing.append((name, locale, key, field['choices'], choices))
    assert not missing and not overflow, dict(choices=missing, geometry=overflow)
