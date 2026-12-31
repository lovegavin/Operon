"""Live, localized selector geometry for docs/protocol/operator-library.md."""

import hashlib
import json
import os
from pathlib import Path

import httpx
import pytest

from test_studio_analysis_live import _studio_ca, live_studio, studio_chrome
from test_studio_operator_catalog_live import official_library, tables


GEOMETRY = r"""/* canvas */
  const frame = document.querySelector('iframe'), win = doc.defaultView;
  const buttons = () => [...doc.querySelectorAll('#canvas-sources .catalog-choices [data-source]')];
  const lang = doc.querySelector('#lang'), samples = [];
  await wait('official catalog', () => buttons().length === 3);

  check(!doc.querySelector('#canvas-sources .catalog-actions, #canvas-category, #canvas-palette [data-reference]'),
        'no additional source shortcuts');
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
      for (const source of ['reader', 'compute', 'writer', 'installed']) {
        const key = source === 'installed' ? 'writer' : source;
        doc.querySelector('#canvas-sources [data-source="' + key + '"]').click();
        await doc.fonts.ready;
        await new Promise(resolve => win.requestAnimationFrame(resolve));
        const active = doc.querySelector('#canvas-sources [aria-pressed="true"]');
        check((source === 'installed' ? !active : active?.dataset.source === source) && win.innerWidth === width,
          'rendered source and viewport');
        check(!doc.querySelector('#canvas-sources .catalog-actions') && buttons().length === 3,
          'only three role filters after redraw');
        samples.push({locale, width, zoom, source, tabs:buttons().map(button => measure(button, zoom))});
      }
    }
  }
  await observe({samples});
"""


@pytest.mark.parametrize('live_studio', [GEOMETRY], indirect=True, ids=['bilingual'])
def test_canvas_catalog_titles_and_counts_fit(official_library, live_studio, record_property):
    listing, _ = official_library
    assert listing['official_catalog']['readers']
    totals = [1, len(listing['operators']) - 6, 3]
    assert sum(totals) + 2 == len(listing['operators'])
    labels = {'zh': ['读取器', '算子', '写出器'], 'en': ['Readers', 'Operators', 'Writers']}
    seen = live_studio[0].get(timeout=45)
    assert 'samples' in seen, seen
    record_property('canvas_catalog_geometry', json.dumps(seen, ensure_ascii=False))
    assert len(seen['samples']) == 2 * 8 * 4
    for sample in seen['samples']:
        tabs = sample['tabs']
        assert [tab['source'] for tab in tabs] == ['reader', 'compute', 'writer']
        assert [tab['label'] for tab in tabs] == labels[sample['locale']]
        assert [tab['count'] for tab in tabs] == totals
        bottoms = [tab['baseline'] for tab in tabs]
        assert max(bottoms) - min(bottoms) <= 1, sample
        for tab in tabs:
            assert tab['shown'] and tab['overflow'] <= 1, sample
            assert min(tab['top'], tab['bottom']) >= 3, sample
            assert tab['gap'] >= 0 and tab['side'] >= -0.5, sample


PARAMETERS = r"""/* canvas */
  const frame = document.querySelector('iframe'), win = doc.defaultView, q = s => doc.querySelector(s);
  const names = ['read_table', 'impute', 'min_max_scale', 'softmax', 'rank_transform', 'describe'];
  const controls = [], details = [], annotations = [];
  const change = (el, value, type) => {
    el.value = value;
    el.dispatchEvent(new win.Event(type, {bubbles:true}));
  };
  const languages = ['zh', 'en', 'zh'];
  const language = locale => change(q('#lang'), locale, 'change');
  const annotationHelp = async (view, name, locale) => {
    const canvas = view === 'canvas';
    const host = q(canvas ? '#canvas-inspector' : '#operator-detail');
    const panels = host.querySelectorAll('.form-info-help');
    const tables = host.querySelectorAll('.form-info-table');
    check(panels.length === Number(name === 'read_table'), 'annotation rule only on the reader');
    check(tables.length === Number(!canvas || name === 'read_table'), 'single global table');
    if (!panels.length) return;
    const panel = panels[0], table = tables[0], summary = table.querySelector('summary');
    const owner = canvas ? panel.closest('.canvas-parameter').querySelector('[data-param]').dataset.param :
      panel.closest('tr').cells[0].innerText;
    check(owner === 'info_columns' && panel.checkVisibility() && !panel.children.length, 'plain annotation rule');
    check(!table.open && summary.checkVisibility(), 'global table starts folded');
    check(summary.innerText === (locale === 'zh' ? 'Form.info 全局关键字表' : 'Global Form.info keywords'),
      'global table title');
    summary.click();
    check(table.querySelector('thead tr').cells[1].textContent ===
      (locale === 'zh' ? '绑定位置' : 'Binding'), 'binding column');
    const definitions = [...table.querySelectorAll('tbody tr')].map(row =>
      [...row.cells].map(cell => cell.innerText));
    const sizes = [];
    for (const [width, zoom] of [[320,1], [390,1], [1024,1.5], [1280,1]]) {
      frame.width = width;
      doc.documentElement.style.zoom = zoom;
      await doc.fonts.ready;
      await new Promise(resolve => win.requestAnimationFrame(resolve));
      const parts = [host, panel, table, summary, ...table.querySelectorAll('table, tbody th, td')];
      sizes.push({width:win.innerWidth, zoom, visible:parts.every(el => el.checkVisibility() && el.offsetWidth),
        overflow:Math.max(...parts.map(el => el.scrollWidth - el.clientWidth))});
    }
    annotations.push({view, locale, definitions, title:summary.innerText, rule:panel.innerText, sizes});
    summary.click();
    if (canvas) {
      const numeric = definitions.find(row => row[1] === (locale === 'zh' ? '整份 Form' : 'Form'))[0];
      const custom = [numeric.toUpperCase(), 'id', 'batch', 'spot', 'total'].join(',');
      const field = key => host.querySelector('[data-param="' + key + '"]');
      if (annotations.length === 1) {
        change(field('columns'), numeric, 'input');
        change(field('info_columns'), custom, 'input');
      }
      const params = JSON.parse(host.querySelector('[data-params-json]').value);
      check(params.columns === numeric && params.info_columns === custom &&
        field('columns').value === numeric && field('info_columns').value === custom,
        'numeric and custom annotation names survive localization unchanged');
    }
  };
  const open = async (page, name) => {
    const id = 'operonsi-seed.' + name;
    const selector = (page === 'canvas' ? '#canvas-palette' : '#operator-list') + ' [data-operator="' + id + '"]';
    await wait('installed ' + page, () => q('#' + page + '-sources [data-source="reader"]'));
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
      await annotationHelp('canvas', name, locale);
      const fields = {};
      for (const el of doc.querySelectorAll('#canvas-inspector [data-param]')) {
        const key = el.dataset.param;
        const format = q('#canvas-inspector [data-param="format"]');
        const headerless = key === 'column_names' && format;
        const previous = format?.value;
        if (headerless) {
          check(!el.checkVisibility(), 'column names initially hidden for structured input');
          change(format, 'csv_no_header', 'input');
        }
        const choices = [...el.options || []].filter(o => !o.disabled).map(o => [o.value, o.label]);
        const initial = el.value;
        const written = choices.map(([value]) => {
          change(el, value, 'input');
          return JSON.parse(q('#canvas-inspector [data-params-json]').value)[key];
        });
        fields[key] = {choices, initial, written, visible:el.checkVisibility(),
          help:el.closest('label').querySelector('small.muted')?.innerText || ''};
        if (headerless) {
          change(format, previous, 'input');
          check(!el.checkVisibility(), 'no stale headerless field');
        }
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
      return raw && JSON.parse(raw.textContent).operator_id === 'operonsi-seed.' + name;
    });
    for (const locale of languages) {
      language(locale);
      await annotationHelp('operator', name, locale);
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
        const cells = [...table?.querySelectorAll('td, td li, td li code, td li span') || []];
        const over = el => el.scrollWidth - el.clientWidth;
        sizes.push({width:win.innerWidth, zoom, page:over(root), detail:over(detail),
          cells:Math.max(0, ...cells.map(over)),
          visible:detail.checkVisibility() && cells.every(el => el.checkVisibility() && el.offsetWidth > 0)});
      }
      details.push({name, version, locale, rows, sizes, empty:table ? '' : detail.innerText});
      frame.width = 1280;
    }
  }
  await observe({controls, details, annotations});
"""


def _studio_source(url, root):
    with httpx.Client(base_url=url, trust_env=False, verify=_studio_ca(root)) as client:
        build = client.get('/api/status').raise_for_status().json()['product']['build']
        sources = {name: hashlib.sha256(client.get('/' + name).raise_for_status().content).hexdigest()
                   for name in ('app.js', 'style.css')}
    if os.getenv('OPERONSI_TEST_CANVAS_BUILD'):
        assert build == int(os.environ['OPERONSI_TEST_CANVAS_BUILD'])
    return dict(build=build, static=sources, acceptance=False)


@pytest.mark.parametrize('live_studio', [PARAMETERS], indirect=True, ids=['bilingual-parameters'])
def test_installed_parameters_match_canvas_choices_and_fit(official_library, live_studio, tmp_path, record_property):
    listing, wheel = official_library
    observations, _, _, url = live_studio
    seen = observations.get(timeout=60)
    record_property('studio_parameters', json.dumps(dict(**_studio_source(url, tmp_path), wheel=wheel['sha256'],
                                                        **seen), ensure_ascii=False))
    assert 'details' in seen, seen
    values = {'read_table': {'format': ['csv_header', 'csv_no_header', 'tsv_header', 'tsv_no_header', 'json'],
                             'representation': ['counts']},
              'impute': {'method': ['median', 'mean', 'min']}}
    assert len(seen['details']) == 18 and len(seen['controls']) == 15
    keywords = listing['form_info']
    assert [(item['view'], item['locale']) for item in seen['annotations']] == [
        (view, locale) for view in ('canvas', 'operator') for locale in ('zh', 'en', 'zh')]
    for item in seen['annotations']:
        locale = item['locale']
        bindings = {None: '整份 Form', 'sample': '样本轴'} if locale == 'zh' else {None: 'Form', 'sample': 'Sample axis'}
        definitions = sorted([key, bindings.get(entry['axis'], entry['axis']), entry[locale]]
                             for key, entry in keywords.items())
        assert sorted(item['definitions']) == definitions
        terms = ('注释列', '整份 Form', '完全同名', '区分大小写', '数值列', '样本注释', '含义和单位') if locale == 'zh' else (
            'Annotation column', 'Form-wide', 'exactly match', 'case-sensitive', 'Numeric columns',
            'sample annotations', 'meaning and units')
        assert all(term in item['rule'] for term in terms)
        assert not any(term in item['rule'] for term in ('保留名', 'reserved'))
        assert [s['width'] for s in item['sizes']] == [320, 390, 1024, 1280]
        assert all(s['visible'] and s['overflow'] <= 1 for s in item['sizes']), item
    missing, overflow = [], []
    for view in ('controls', 'details'):
        for i, sample in enumerate(seen[view]):
            name, locale = sample['name'], sample['locale']
            assert locale == ('zh', 'en', 'zh')[i % 3]
            assert sample['version'] == wheel['version']
            identity = dict(library_id='operonsi-seed', library_version=wheel['version'],
                            operator_id='operonsi-seed.' + name)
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
                exact_reader = wheel['version'] in ('2.3.0', '2.3.1', '2.3.2', '2.3.3', '2.4.0', '2.4.1', '2.5.0', '2.6.0', '2.7.0', '2.7.1')
                assert (exact in fields['columns']['help']) == exact_reader
                assert ('representation' in fields) == (wheel['version'] in ('2.4.0', '2.4.1', '2.5.0', '2.6.0', '2.7.0', '2.7.1'))
                if 'representation' in fields:
                    assert params['representation'] == {'type': 'string', 'required': False}
                    expected_label = '确认是原始计数' if locale == 'zh' else 'Confirmed source counts'
                    assert fields['representation']['choices'] == [['counts', expected_label]]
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
                    expected_help = '' if name == 'read_table' and key == 'format' else hint.get(locale, '')
                    assert field['visible'] and field['help'] == expected_help, sample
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


READER = r"""/* canvas */
  const win = doc.defaultView, q = selector => doc.querySelector(selector);
  const edit = (el, value, event='input') => {
    el.value = value;
    check(el.value === value, 'available value ' + value);
    el.dispatchEvent(new win.Event(event, {bubbles:true}));
  };
  const paramControl = name => q('#canvas-inspector [data-param="' + name + '"]');
  const editor = () => q('#canvas-inspector [data-params-json]');
  const params = () => JSON.parse(editor().value);
  const reset = () => q('[data-unset="representation"]');
  const current = () => q('#canvas-revision').textContent;
  const store = async () => {
    q('#canvas-save').click();
    await wait('saved reader', () => current() && !q('#page-canvas').inert);
    return current();
  };
  const reader = () => q('#canvas-palette [data-operator="operonsi-seed.read_table"]');
  await wait('installed reader', reader);
  reader().click();
  check(!q('[data-reader-text],[data-input-text],[data-connection="text"]'), 'path only');
  await bindFixture('text', '001,7,3\n010,8,5\n');
  const node = q('[data-node-id]').value;
  edit(paramControl('format'), 'csv_no_header');
  edit(paramControl('column_names'), 'spot,total,gene');
  edit(paramControl('info_columns'), 'spot,total');
  check(!q('[data-final="form"]'), 'Form has no file alias');
  const picker = () => paramControl('representation');
  const observed = {ordinary:await store(), picker:!!picker()};
  if (observed.picker) {
    const unknown = () => picker().value === '' && !picker().required && reset().disabled &&
      !Object.hasOwn(params(), 'representation');
    check(unknown() && picker().selectedOptions[0].label === '未指定（未知）', 'explicit confirmation only');
    edit(q('#lang'), 'en', 'change');
    check(unknown() && picker().selectedOptions[0].label === 'Not set (unknown)', 'still unknown');
    edit(picker(), 'counts');
    observed.confirmed = await store();
    reset().click();
    check(unknown(), 'unset removes the parameter');
    observed.cleared = await store();
    const bad = JSON.stringify({...params(), representation:'scaled'});
    edit(editor(), bad);
    edit(editor(), bad, 'change');
    q('#canvas-save').click();
    await wait('invalid representation', () => !q('#page-canvas').inert && !q('#canvas-result').hidden);
    observed.rejection = q('#canvas-result').innerText;
    check(!current() && picker().selectedOptions[0].disabled, 'invalid JSON choice not saved');
    for (const revision of [observed.confirmed, observed.ordinary]) {
      q('[data-canvas-graph-load="' + revision + '"]').click();
      await wait('reopen reader', () => current() === revision && !q('#page-canvas').inert);
      q('.workflow-node[data-node="' + node + '"]').click();
      check(revision === observed.ordinary ? unknown() : picker().value === 'counts' && !reset().disabled,
        'saved representation restored');
    }
  }
  await observe(observed);
"""


@pytest.mark.parametrize('live_studio', [READER], indirect=True, ids=['source-counts'])
def test_reader_requires_explicit_counts_confirmation(official_library, live_studio, tmp_path, record_property):
    from operonsi import analysis

    _, wheel = official_library
    observations, _, _, url = live_studio
    seen = observations.get(timeout=60)
    assert 'ordinary' in seen, seen
    graphs = {p.stem: json.loads(p.read_bytes()) for p in (tmp_path / 'data/analysis').glob('*/graphs/*.json')}
    assert seen['picker'] == (wheel['version'] in ('2.4.0', '2.4.1', '2.5.0', '2.6.0', '2.7.0', '2.7.1'))
    expected = {'format': 'csv_no_header', 'column_names': 'spot,total,gene', 'info_columns': 'spot,total'}
    graph = graphs[seen['ordinary']]
    reader, = graph['nodes']
    assert reader['operator'] == dict(library_id='operonsi-seed', library_version=wheel['version'],
                                      operator_id='operonsi-seed.read_table')
    assert reader['params'] == expected and seen['ordinary'] == analysis._digest(graph)
    if seen['picker']:
        assert seen['ordinary'] == seen['cleared'] != seen['confirmed']
        assert 'representation' in seen['rejection']
        assert graphs[seen['confirmed']] == dict(graph, nodes=[dict(reader, params=dict(expected, representation='counts'))])
    assert len(graphs) == 1 + int(seen['picker'])
    record_property('reader_confirmation', json.dumps(dict(**_studio_source(url, tmp_path), wheel=wheel['sha256'],
                                                          graphs=graphs, **seen), ensure_ascii=False))


FORM_INFO = r"""/* canvas */
  const win = doc.defaultView, frame = document.querySelector('iframe'), q = selector => doc.querySelector(selector);
  const key = el => el.dataset.library + '@' + el.dataset.version + ':' + el.dataset.operator;
  const change = (el, value, type) => {
    el.value = value;
    el.dispatchEvent(new win.Event(type, {bubbles:true}));
  };
  const found = {}, details = {};
  for (const page of ['canvas', 'operator']) {
    if (page === 'operator') await workspacePage('operators');
    const list = page === 'canvas' ? '#canvas-palette' : '#operator-list';
    const rows = () => [...q(list).querySelectorAll('[data-operator]')];
    const search = text => change(q('#' + page + '-search'), text, 'input');
    await wait('installed libraries', () => q('#' + page + '-sources [data-source="reader"]'));
    search('operonsi-spatial');
    check(rows().some(row => row.dataset.library === 'operonsi-spatial'), 'spatial operators installed');
    found[page] = {};
    for (const word of ['INFO.TRANSFORM', 'info.total', '完整总计数', 'full original totals', '读取器', 'writer',
                        'info.transform=min_max_scale', 'info.transform=softmax', 'info.transform=zscore']) {
      search(word);
      found[page][word] = rows().map(key).sort();
    }
    search('');
  }
  const detail = q('#operator-detail');
  const row = k => [...q('#operator-list').querySelectorAll('[data-operator]')].find(el => key(el) === k);
  const bindings = [...q('#operator-list').querySelectorAll('[data-operator]')].map(key);
  frame.width = 320;
  for (const binding of bindings) {
    row(binding).click();
    await wait('detail ' + binding, () => {
      const raw = detail.querySelector('.operator-raw-json');
      if (!raw) return false;
      const op = JSON.parse(raw.textContent);
      return op.library_id + '@' + op.library_version + ':' + op.operator_id === binding;
    });
    details[binding] = {};
    for (const lang of ['zh','en']) {
      change(q('#lang'), lang, 'change');
      const section = detail.querySelector('.operator-form-info');
      if (!section) continue;
      check(section.querySelector('h4').innerText === 'Form.info', 'metadata title');
      await doc.fonts.ready;
      const text = section.querySelector('p');
      check(win.innerWidth === 320 && text.checkVisibility() && text.offsetWidth &&
        [detail, section, text].every(el => el.scrollWidth <= el.clientWidth + 1), 'metadata fits ' + binding);
      details[binding][lang] = text.innerText;
    }
  }
  await observe({found, details});
"""


@pytest.fixture
def form_catalog(official_library, tmp_path):
    from operonsi import analysis
    from operonsi.libraries import install_library
    from scripts.build_spatial_library import build

    supplied = os.getenv('OPERONSI_TEST_SPATIAL_WHEEL')
    wheel = Path(supplied) if supplied else build(tmp_path / 'dist')
    installed = install_library(tmp_path / 'data', wheel)
    assert installed['name'] == 'operonsi-spatial'
    return analysis.discover(data=tmp_path / 'data'), installed['digest']


@pytest.mark.parametrize('live_studio', [FORM_INFO], indirect=True, ids=['metadata'])
def test_form_info_descriptions_and_search(form_catalog, live_studio, official_library, tmp_path, record_property):
    from operonsi import analysis

    def key(row):
        return f"{row['library_id']}@{row['library_version']}:{row['operator_id']}"

    listing, spatial = form_catalog
    observations, _, _, url = live_studio
    seen = observations.get(timeout=75)
    assert 'details' in seen, seen
    record_property('studio_form_info', json.dumps(dict(
        **seen, seed=official_library[1]['sha256'], spatial=spatial, **_studio_source(url, tmp_path)), ensure_ascii=False))
    assert seen['details'] == {key(d): d.get('form_info', {}) for d in listing['operator_descriptions']}
    assert all(v for k, v in seen['details'].items() if k.startswith('operonsi-spatial@'))
    tables = [v for k, v in seen['details'].items() if k.startswith('tables@1.4.2:')]
    assert len(tables) == 4 and all(tables)
    version = official_library[1]['version']
    documented = version in ('2.3.2', '2.3.3', '2.4.0', '2.4.1', '2.5.0', '2.6.0', '2.7.0', '2.7.1')
    assert all(bool(v) == documented for k, v in seen['details'].items() if k.startswith('operonsi-seed@'))
    assert seen['found']['canvas'] == seen['found']['operator']
    for word, rows in seen['found']['operator'].items():
        matches = analysis.discover(data=tmp_path / 'data', query=word)
        assert rows == sorted(key(op) for op in matches['operators'])
        if word.startswith('info.transform='):
            op = word.split('=')[1]
            assert rows == ([f'operonsi-seed@{version}:operonsi-seed.{op}'] if version in ('2.3.3', '2.4.0', '2.4.1', '2.5.0', '2.6.0', '2.7.0', '2.7.1') else [])
        else:
            assert rows, word
