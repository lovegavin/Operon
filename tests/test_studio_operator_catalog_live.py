"""Live selectable catalog for docs/protocol/{operator,operator-library}.md."""

import json
import os
from pathlib import Path
import shutil

import pytest

from operon import analysis
from operon.assets.inspection import saved_inventory
from test_analysis_queue import stored
from operon.libraries import install_library
from library_fixtures import legacy_wheel
from test_fixed_library_package import make_package
from test_studio_analysis_live import live_studio, studio_chrome


@pytest.fixture
def tables(tmp_path, monkeypatch):
    directory = tmp_path / '独立 安装/library/tables'
    shutil.copytree(analysis.TABLES, directory)
    monkeypatch.setattr(analysis, 'TABLES', directory)
    return directory


def _binding(name):
    return dict(library_id='tables', library_version='1.4.1', operator_id=name)


def _add_group(tmp_path):
    folder, manifest = make_package(tmp_path, library='alternate', version='1.4.1')
    manifest['operators'][0].update(id='table.group', title='Alternate grouping')
    (folder / 'library.json').write_text(json.dumps(manifest), encoding='utf-8')
    install_library(tmp_path / 'data', legacy_wheel(folder))


DRIVER = r"""
  const win = doc.defaultView, q = selector => doc.querySelector(selector);
  const el = name => q('#operator-' + name);
  const rows = () => [...el('list').querySelectorAll('li[data-operator]')];
  const names = () => rows().map(item => item.dataset.operator);
  const row = name => rows().find(item => item.dataset.operator === name);
  const detail = el('detail'), search = el('search'), versions = el('version'), health = el('install');
  const change = (target, value) => {
    target.value = value;
    check(target.value === value, 'available control value');
    target.dispatchEvent(new win.Event(target === search ? 'input' : 'change', {bubbles:true}));
  };
  const language = locale => change(q('#lang'), locale);
  const refresh = () => q('#refresh-operators').click();
  const clear = () => detail.hidden && !detail.textContent;
  const raw = () => detail.querySelector('.operator-raw-json');
  const calls = [], send = win.fetch;
  let hold, release, truncate;
  win.fetch = async (url, init) => {
    const reply = await send.call(win, url, init);
    if (url !== '/api/execute') return reply;
    const {command, args} = JSON.parse(init.body);
    calls.push({command, args});
    if (command === 'analysis.discover') {
      if (hold) {
        await reply.clone().arrayBuffer();
        hold = false;
        await new Promise(done => { release = done; });
      }
      if (truncate) {
        truncate = false;
        return new win.Response((await reply.text()).slice(0, 6));
      }
    }
    return reply;
  };
  const inspect = async name => {
    row(name).click();
    await wait('detail for ' + name, () => !detail.hidden && raw() && JSON.parse(raw().textContent).operator_id === name);
    return JSON.parse(raw().textContent);
  };
  q('#nav a[href="#/operators"]').click();
  await wait('catalog from installed tables', () => !q('#page-operators').hidden && rows().length === 4);
"""


DETAILS = DRIVER + r"""
  check(Array.from(versions.options, o => o.value).sort().join() === ',tables@1.4.1' && versions.value === '' &&
    el('prev').disabled && el('next').disabled && health.hidden, 'installed version and pagination');
  const catalog = {};
  for (const name of names()) {
    const item = row(name);
    check(item.dataset.library === 'tables' && item.dataset.version === '1.4.1' &&
          item.innerText.includes('tables@1.4.1'), 'exact library release');
    const metadata = await inspect(name);
    const zh = detail.innerText, zhRow = row(name).innerText;
    language('en');
    check(versions.value === '' && raw() && detail.innerText !== zh, 'translate loaded detail');
    catalog[name] = {metadata, zh, zhRow, en:detail.innerText, enRow:row(name).innerText};
    language('zh');
    check(detail.innerText === zh, 'translate back');
  }
  const reads = calls.length;
  change(versions, 'tables@1.4.1');
  check(names().length === 4, 'all operators belong to one library release');
  change(search, '有效值数量  CSV 1.4.1');
  check(names().join() === 'table.group' && clear(), 'Chinese query hides unrelated selection');
  language('en');
  check(names().join() === 'table.group' && search.value.includes('有效值数量'), 'search survives language change');
  check(versions.value === 'tables@1.4.1', 'version survives language change');
  change(versions, '');
  change(search, '  BAR   svg ');
  check(names().join() === 'chart.bar', 'case-insensitive English search');
  change(search, 'm49_regions 地区代码');
  check(names().join() === 'table.m49_region', 'environment and second language');
  change(search, 'table.group 9.9.9');
  check(!rows().length && el('list').innerText.includes('No matching') && clear(), 'no matching version');
  change(versions, '');
  change(search, '');
  check(rows().length === 4 && calls.length === reads, 'local filters do not fetch again');
  await observe({catalog, calls});
"""


def _requests(seen, record_property):
    calls = seen['calls']
    assert calls and all(item['command'] == 'analysis.discover' for item in calls), calls
    args = [call['args'] for call in calls]
    record_property('operator_lookups', json.dumps(args))
    return args


@pytest.mark.parametrize('live_studio', [DETAILS], indirect=True, ids=['both-languages'])
def test_versioned_operator_details_and_local_search(tables, live_studio, record_property):
    seen = live_studio[0].get(timeout=35)
    assert 'catalog' in seen, seen
    catalog = analysis.discover()
    expected = {op['operator_id']: op for op in catalog['operators']}
    assert seen['catalog'].keys() == expected.keys()
    assert _requests(seen, record_property) == [{}] + [_binding(name) for name in expected]
    descriptions = {row['operator_id']: row for row in catalog['operator_descriptions']}
    for name, item in seen['catalog'].items():
        op = expected[name]
        assert item['metadata'] == op
        for lang in ('zh', 'en'):
            text = item[lang]
            summary = descriptions[name][lang]
            assert summary in text and summary in item[lang + 'Row']
            assert name in text and 'tables@1.4.1' in text
            for port, kind in (op['inputs'] | op['outputs']).items():
                assert port in text and kind in text
            for param, spec in op['parameters'].items():
                assert param in text and spec['type'] in text
                assert ('必填' if lang == 'zh' else 'Required') in text
            assert ('Python 运行时' if lang == 'zh' else 'Python runtime') in text
            assert op['python_runtime']['version'] in text
            assert ('第三方依赖' if lang == 'zh' else 'Third-party packages') in text
            assert ('外部资源' if lang == 'zh' else 'External resources') in text
            for requirement in op['environment']:
                assert requirement in text
            for asset in op['assets']:
                assert asset['mount'] in text and asset['selector']['sha256'] in text


@pytest.fixture
def spatial_library(tmp_path):
    from scripts import build_spatial_library as spatial

    install_library(tmp_path / 'data', spatial.build(tmp_path / 'releases'))


SMOOTH_RUNTIME = r"""/* canvas */
  const q = selector => doc.querySelector(selector);
  const smooth = '[data-library="operon-spatial"][data-version="1.4.1"][data-operator="spatial.smooth"]';
  const item = () => q('#canvas-palette ' + smooth);
  await wait('installed smooth operator', () => item()?.draggable && !item().disabled);
  item().click();
  const runtime = () => q('#canvas-inspector [data-runtime]');
  await wait('visible canvas runtime', () => runtime()?.getClientRects().length);
  const canvas = runtime().innerText;
  await workspacePage('operators');
  await wait('smooth in catalog', () => q('#operator-list ' + smooth));
  q('#operator-list ' + smooth).click();
  const detail = q('#operator-detail');
  const raw = () => detail.querySelector('.operator-raw-json');
  await wait('loaded smooth details', () => !detail.hidden && raw() &&
    JSON.parse(raw().textContent).operator_id === 'spatial.smooth');
  const fields = () => Object.fromEntries([...detail.querySelectorAll('dl dt')].filter(el =>
    el.getClientRects().length).map(el => [el.innerText, el.nextElementSibling.innerText]));
  const zh = fields(), metadata = JSON.parse(raw().textContent);
  q('#lang').value = 'en';
  q('#lang').dispatchEvent(new doc.defaultView.Event('change', {bubbles:true}));
  await wait('translated runtime', () => fields()['Python runtime']);
  await observe({canvas, metadata, zh, en:fields()});
"""


@pytest.mark.parametrize('live_studio', [SMOOTH_RUNTIME], indirect=True, ids=['spatial.smooth'])
def test_smooth_has_explicit_runtime_without_packages_or_resources(spatial_library, live_studio, record_property):
    from scripts.build_operator_runtime import runtime_declaration

    seen = live_studio[0].get(timeout=45)
    assert 'metadata' in seen, seen
    op = seen['metadata']
    assert (op['library_id'], op['library_version'], op['operator_id']) == ('operon-spatial', '1.4.1', 'spatial.smooth')
    expected = runtime_declaration()
    assert {name: op[name] for name in expected} == expected
    runtime = '{version} · {asset}'.format(**expected['python_runtime'])
    assert seen['canvas'] == 'Python ' + runtime
    assert seen['zh']['Python 运行时'] == seen['en']['Python runtime'] == runtime
    assert seen['zh']['第三方依赖'] == seen['zh']['外部资源'] == '无'
    assert seen['en']['Third-party packages'] == seen['en']['External resources'] == 'None'
    asset, = op['assets']
    for lang in ('zh', 'en'):
        assert asset['mount'] in seen[lang][asset['id']]
        assert asset['selector']['sha256'] in seen[lang][asset['id']]
    record_property('smooth_runtime', json.dumps(seen, ensure_ascii=False))


CHANGES = DRIVER + r"""
  await inspect('chart.bar');
  await observe({lease:'damage'});
  row('table.m49_region').click();
  await wait('catalog changed after selection', () => !health.hidden && health.innerText.includes('未通过核验') &&
    names().join() === 'table.group,report.summary');
  check(clear() && health.innerText.includes('chart.bar') && health.innerText.includes('table.m49_region'),
    'hide stale operator and report missing files');
  language('en');
  check(health.innerText.includes('Invalid table.m49_region') && health.innerText.includes('Missing chart.bar'),
    'translated health');
  await inspect('table.group');
  await observe({lease:'incomplete'});
  refresh();
  await wait('partially restored', () => names().length === 3 && health.innerText.includes('files missing'));
  check(!row('chart.bar') && row('table.m49_region') && clear(), 'only verified operators');
  await observe({lease:'absent'});
  refresh();
  await wait('uninstalled', () => !rows().length && health.innerText.includes('not installed'));
  check(versions.disabled && el('prev').disabled && el('next').disabled && clear(), 'no selectable version');
  await observe({lease:'restore'});
  refresh();
  await wait('recovered', () => rows().length === 4 && health.hidden && !versions.disabled);
  await inspect('table.m49_region');
  truncate = true;
  refresh();
  await wait('incomplete reply', () => !rows().length && el('status').innerText.includes('Could not'));
  check(clear() && health.hidden && versions.disabled, 'do not show a stale or missing catalog on error');
  refresh();
  await wait('retry after transport failure', () => rows().length === 4);
  await observe({calls});
"""


@pytest.mark.parametrize('live_studio', [CHANGES], indirect=True, ids=['hot-repair'])
def test_operator_catalog_tracks_broken_missing_and_restored_files_without_restart(tables, live_studio, record_property):
    observations, resume, _, _ = live_studio
    assert observations.get(timeout=35) == {'lease': 'damage'}
    chart = tables / 'chart.bar/operator.json'
    m49 = tables / 'table.m49_region/operator.py'
    meta, source = chart.read_bytes(), m49.read_bytes()
    chart.unlink()
    m49.write_bytes(source + b'\n')
    resume.set()
    assert observations.get(timeout=35) == {'lease': 'incomplete'}
    m49.write_bytes(source)
    resume.set()
    assert observations.get(timeout=35) == {'lease': 'absent'}
    moved = tables.with_name('removed')
    tables.rename(moved)
    resume.set()
    assert observations.get(timeout=35) == {'lease': 'restore'}
    moved.rename(tables)
    chart.write_bytes(meta)
    resume.set()
    seen = observations.get(timeout=35)
    assert 'calls' in seen, seen
    args = _requests(seen, record_property)
    assert args.count(_binding('table.m49_region')) == 2


LATE = DRIVER + r"""
  change(search, 'M49');
  change(versions, 'tables@1.4.1');
  hold = true;
  if (pending === 'list') refresh();
  else row('table.m49_region').click();
  await wait('hold successful request', () => release);
  await logout();
  check(!rows().length && !search.value && !versions.value && clear() && health.hidden &&
    !el('status').textContent && !el('page-info').textContent, 'discard account view');
  await observe({lease:'change'});
  q('#login-account').value = 'bob';
  q('#login-password').value = 'Bob-Test-12345';
  q('#login-form').requestSubmit();
  await wait('new account catalog', () => q('#whoami').textContent === 'bob' && rows().length === 3 &&
    !health.hidden && !row('table.m49_region'));
  await inspect('table.group');
  release();
  await new Promise(done => setTimeout(done, 0));
  language('en');
  check(rows().length === 3 && !row('table.m49_region') && health.innerText.includes('files missing') &&
    JSON.parse(raw().textContent).operator_id === 'table.group' && !search.value && !versions.value,
    'old reply cannot change the new account');
  await observe({calls});
"""


@pytest.mark.parametrize('live_studio', ["const pending = '" + target + "';\n" + LATE for target in ('list', 'detail')],
                         indirect=True, ids=['late-list', 'late-detail'])
def test_operator_catalog_rejects_previous_session_replies(tables, live_studio, record_property):
    observations, resume, _, _ = live_studio
    assert observations.get(timeout=35) == {'lease': 'change'}
    (tables / 'table.m49_region/operator.json').unlink()
    resume.set()
    seen = observations.get(timeout=35)
    assert 'calls' in seen, seen
    assert _requests(seen, record_property)[-1] == _binding('table.group')


RACE = DRIVER + r"""
  hold = true;
  row('table.m49_region').click();
  await wait('first detail in flight', () => release);
  await inspect('chart.bar');
  release();
  await new Promise(done => setTimeout(done, 0));
  check(JSON.parse(raw().textContent).operator_id === 'chart.bar', 'last click wins');

  await observe({lease:'remove'});
  await inspect('table.group');
  check(!health.hidden && rows().length === 3 && !row('table.m49_region'),
    'refresh changed inventory while reading another operator');
  hold = true;
  release = null;
  refresh();
  await wait('list in flight', () => release);
  await observe({lease:'repair'});
  refresh();
  await wait('newer catalog', () => rows().length === 4 && health.hidden);
  await inspect('table.m49_region');
  release();
  await new Promise(done => setTimeout(done, 0));
  check(rows().length === 4 && health.hidden && JSON.parse(raw().textContent).operator_id === 'table.m49_region',
    'late refresh cannot replace current detail');
  await observe({calls});
"""


@pytest.mark.parametrize('live_studio', [RACE], indirect=True, ids=['late-reads'])
def test_stale_detail_and_inventory_do_not_undo_later_selections(tables, live_studio, record_property):
    observations, resume, _, _ = live_studio
    assert observations.get(timeout=35) == {'lease': 'remove'}
    source = tables / 'table.m49_region/operator.py'
    original = source.read_bytes()
    source.unlink()
    resume.set()
    assert observations.get(timeout=35) == {'lease': 'repair'}
    source.write_bytes(original)
    resume.set()
    seen = observations.get(timeout=35)
    assert 'calls' in seen, seen
    _requests(seen, record_property)


PAGER = DRIVER + r"""
  // The real library has four operators. Extend only the browser's response to exercise
  // the page boundary and two implementations under the same name.
  const originalFetch = win.fetch;
  win.fetch = async (url, init) => {
    const response = await originalFetch(url, init);
    if (url !== '/api/execute' || JSON.parse(init.body).command !== 'analysis.discover') return response;
    const {args} = JSON.parse(init.body);
    const document = await response.json(), data = document.result;
    if (!args.operator_id) {
      const group = data.operators.find(op => op.operator_id === 'table.group');
      for (let i = 0; i < 37; ++i) data.operators.push({...group, operator_id:'demo.g' + i});
      data.operators.push({...group, library_version:'2.1.0'});
      data.operators.push({...group, library_id:'alternate'});
    }
    return win.Response.json(document);
  };
  refresh();
  await wait('first 40', () => rows().length === 40 && !el('next').disabled);
  check(el('prev').disabled && versions.options.length === 4, 'first page');
  await inspect('table.group');
  el('next').click();
  language('en');
  check(rows().length === 3 && clear() && el('page-info').innerText === 'Page 2 of 2' &&
    el('next').disabled && !el('prev').disabled, 'second page clears selection');
  el('prev').click();
  check(rows().length === 40 && el('prev').disabled, 'back to first page');
  change(versions, 'tables@2.1.0');
  check(rows().length === 1 && row('table.group').dataset.version === '2.1.0' && el('next').disabled,
    'filter by release');
  change(versions, 'alternate@1.4.1');
  check(rows().length === 1 && row('table.group').dataset.library === 'alternate', 'filter by library');
  change(versions, 'tables@1.4.1');
  change(search, 'table.group');
  check(rows().length === 1 && row('table.group').dataset.version === '1.4.1' && row('table.group').dataset.library === 'tables', 'narrow by name and version');
  win.fetch = originalFetch;
  row('table.group').dispatchEvent(new win.KeyboardEvent('keydown', {bubbles:true,key:'Enter'}));
  await wait('keyboard detail', () => raw());
  await observe({calls});
"""


@pytest.mark.parametrize('live_studio', [PAGER], indirect=True, ids=['extended-browser-response'])
def test_operator_pager_and_exact_version_with_extended_browser_response(tables, live_studio, record_property):
    seen = live_studio[0].get(timeout=35)
    assert 'calls' in seen, seen
    assert _requests(seen, record_property)[-1] == _binding('table.group')


@pytest.fixture
def stale_example(tables, monkeypatch, tmp_path):
    from runtime_assets import install

    install(tmp_path / 'data')
    discover = analysis.discover

    def earlier_template(*args, **kwargs):
        catalog = discover(*args, **kwargs)
        if catalog['example']:
            catalog['example']['graph']['name'] = 'Previous CSV template'
        return catalog

    monkeypatch.setattr(analysis, 'discover', earlier_template)


SWAP = r"""
  const graph = () => JSON.parse(field('graph').textContent);
  const version = () => graph().nodes.find(n => n.operator.operator_id === 'table.group' &&
    n.operator.library_id === 'tables').operator.library_version;
  check(version() === '1.4.1' && graph().name === 'Previous CSV template', 'stale template');
  await observe({lease:'replace'});
  const win = doc.defaultView, send = win.fetch, calls = [];
  win.fetch = async (url, init) => {
    const reply = await send.call(win, url, init);
    if (url !== '/api/execute') return reply;
    const {command} = JSON.parse(init.body);
    calls.push(command);
    if (command === 'analysis.show' && damage) {
      const data = await reply.json();
      data.result.graph.nodes[0].operator.library_version = '2.0.0';
      return win.Response.json(data);
    }
    return reply;
  };
  input('csv', 'group,value,other\nF,bad,3\n');
  await click('quick');
  const failed = {run:field('run-id').value, capsule:field('capsule').value, rev:field('revision').textContent,
    shown:graph(), status:field('status').textContent};
  check(failed.run && failed.capsule && failed.status.includes('CSV line 2'), 'keep failed node');
  input('csv', 'group,value,other\nF,9007199254740993,3\nF,-9007199254740992,4\n');
  await click('quick');
  const id = field('run-id').value, capsule = field('capsule').value;
  const rev = field('revision').textContent, shown = graph(), status = field('status').textContent;
  if (damage) {
    check(failed.rev === '—' && failed.status.includes('无法核对') && status.includes('无法核对') &&
      rev === '—' && id && capsule && field('recovery').hidden && field('build').disabled &&
      field('result').hidden, 'unverified revision, no retry');
    await click('lookup');
    check(field('run-id').value === id && field('capsule').value === capsule, 'same IDs');
  } else {
    check(version() === '1.4.1' && failed.rev === rev && field('result-revision').textContent === rev,
      'actual grouping version');
  }
  const out = await result();
  let edit = null;
  if (!damage) {
    input('value', 'other');
    const edited = await save();
    check(edited !== rev && version() === '1.4.1', 'retain the executed binding on edit');
    edit = {rev:edited, saved:graph()};
  }
  await observe({failed, out, shown, rev, status, edit, calls, damage});
"""


@pytest.mark.parametrize('live_studio', ['const damage = ' + case + ';\n' + SWAP for case in ('false', 'true')],
                         indirect=True, ids=['changed', 'wrong-graph'])
def test_quick_uses_the_executed_revision_after_library_change(stale_example, live_studio, tmp_path, record_property):
    observations, resume, accounts, _ = live_studio
    assert observations.get(timeout=35) == {'lease': 'replace'}
    _add_group(tmp_path)
    resume.set()
    seen = observations.get(timeout=40)
    assert 'out' in seen, seen
    ws = analysis.Workspace(tmp_path / 'data', accounts.list(only='alice')[0])
    failed, out = seen['failed'], seen['out']
    first, second = (stored(ws, row['capsule'], row['run']) for row in (failed, out))
    assert first['status'] == 'failed' and second['status'] == 'succeeded'
    assert first['steps'][-1]['id'] == 'grouped' and '失败节点 · grouped' in failed['status']
    assert 'analysis.run' not in seen['calls'] and 'analysis.submit' not in seen['calls']
    assert len(list(ws.capsules.glob('*/runs/*.json'))) == 2
    assert first['revision'] == second['revision'] and first['run_id'] != second['run_id']
    assert seen['calls'].count('analysis.group') == seen['calls'].count('analysis.show') == 2
    assert out['rows'] == [['F', '2', '1', '0.5']]
    assert out['chart'] == second['result']['chart'] and out['report'] == second['result']['report']
    if not seen['damage']:
        assert seen['rev'] == second['revision']
        assert failed['shown'] == seen['shown'] == ws.show(seen['rev'])['graph']
        assert seen['edit']['saved'] == ws.show(seen['edit']['rev'])['graph']
    record_property('studio_quick', json.dumps(dict(view=seen, failed=first, run=second, acceptance=False)))


MIXED_TABLES = r"""
  const q = selector => doc.querySelector(selector);
  const boxes = () => [...doc.querySelectorAll('#asset-operators input[data-asset-operator]')];
  await observe({lease:'install'});
  q('#nav a[href="#/assets"]').click();
  await wait('independent tables', () => q('#asset-plan-library').value === 'tables' && boxes().length);
  const labels = boxes().map(el => [el.value, el.closest('label').textContent]);
  check(labels.length === 4 && new Set(labels.map(row => row[0])).size === 4, 'unique tables');
  for (const name of ['table.group','table.m49_region']) {
    const el = boxes().find(item => item.value === name);
    check(el && el.closest('label').textContent.includes('tables@1.4.1'), 'standalone version ' + name);
    el.click();
  }
  const button = q('#asset-resolve-library'), editor = q('#asset-plan-editor');
  const status = () => q('#asset-status').textContent;
  await observe({lease:'switch'});
  button.click();
  await wait('missing operator', () => !button.disabled && status().includes('operator_not_found'));
  check(editor.hidden, 'missing operator blocks saving');
  await observe({lease:'restore'});
  const win = doc.defaultView, send = win.fetch.bind(win);
  win.fetch = async (url, init) => {
    const reply = await send(url, init);
    if (url !== '/api/execute' || JSON.parse(init.body).command !== 'asset.resolve') return reply;
    const data = await reply.json();
    data.result.plan.source.implementations['tables@1.4.1:table.group'].library_id = 'alternate';
    return win.Response.json(data);
  };
  button.click();
  await wait('selection changed', () => !button.disabled && status().includes('operator_selection_changed'));
  check(editor.hidden && status().includes('重新选择'), 'no editor for mismatched plan');
  const refused = status();
  win.fetch = send;
  button.click();
  await wait('saved selection', () => !button.disabled && !editor.hidden);
  await observe({labels, refused, status:status()});
"""


@pytest.mark.parametrize('live_studio', [MIXED_TABLES], indirect=True, ids=['mixed'])
def test_table_plan_tracks_the_standalone_versions_only(tables, live_studio, tmp_path, record_property):
    observations, resume, _, _ = live_studio
    data = tmp_path / 'data'
    assert observations.get(timeout=35) == {'lease': 'install'}
    _add_group(tmp_path)
    resume.set()
    assert observations.get(timeout=35) == {'lease': 'switch'}
    current = tables / 'table.group'
    original = current.rename(tmp_path / 'current')
    resume.set()
    assert observations.get(timeout=35) == {'lease': 'restore'}
    assert saved_inventory(data) == ([], False)
    original.rename(current)
    resume.set()
    seen = observations.get(timeout=35)
    assert 'labels' in seen, seen
    plans, incomplete = saved_inventory(data)
    assert not incomplete and len(plans) == 1
    saved = plans[0]
    assert saved['plan_id'] in seen['status']
    assert saved['source']['implementations'] == {
        'tables@1.4.1:' + name: _binding(name) for name in ('table.group', 'table.m49_region')}
    assert [row['id'] for row in saved['entries']] == ['cpython_3_12_16_x86_64', 'm49_regions']
    record_property('studio_table_plan', json.dumps(dict(view=seen, plan=saved, acceptance=False)))


COMBINED = r"""
  const q = s => doc.querySelector(s), picker = q('#asset-plan-library');
  const boxes = () => [...doc.querySelectorAll('#asset-operators [data-asset-operator]')];
  const ids = () => boxes().map(item => item.value).sort().join();
  const select = version => {
    const options = [...picker.options].filter(item => item.textContent === 'tables · ' + version);
    check(options.length === 1, 'one entry per table release ' + version);
    picker.value = options[0].value;
    picker.dispatchEvent(new Event('change', {bubbles:true}));
  };
  q('#nav a[href="#/assets"]').click();
  await wait('both releases', () => picker.options.length === 2 && boxes().length === 5);
  select('7.0.0');
  await wait('other table release', () => ids() === 'table.copies,table.m49_region');
  check(boxes().every(box => box.closest('label').innerText.includes('tables@7.0.0')), 'exact release');
  select('1.4.1');
  await wait('combined table release', () => ids() === 'chart.bar,report.summary,table.copies,table.group,table.m49_region');
  for (const box of boxes()) if (['table.group','table.m49_region'].includes(box.value)) box.click();
  const button = q('#asset-resolve-library');
  button.click();
  await wait('confirmed mixed selection', () => !button.disabled);
  check(!q('#asset-plan-editor').hidden, 'saved selection: ' + q('#asset-status').textContent);
  const rows = [...doc.querySelectorAll('#asset-deps-list .asset-dep-row')];
  check(rows.length === 2 && rows.every(r => r.innerText.includes('tables@1.4.1')), 'same release');
  await observe({names: rows.map(r => r.querySelector('.asset-dep-id').textContent).sort()});
"""


@pytest.fixture
def combined_tables(tmp_path, tables):
    from test_library_supply_journey import _package

    data = tmp_path / 'data'
    for version in ('1.4.1', '7.0.0'):
        install_library(data, _package(tmp_path, 'https://mirror.invalid', name='tables', version=version))
    (tables / 'table.m49_region').rename(tmp_path / 'missing-m49')
    return data


@pytest.mark.parametrize('live_studio', [COMBINED], indirect=True, ids=['combined-table-sources'])
def test_combined_table_sources_in_one_release(combined_tables, live_studio, record_property):
    observed = live_studio[0].get(timeout=45)
    names = ['table.group', 'table.m49_region']
    assert observed.get('names') == names, observed
    plans, incomplete = saved_inventory(combined_tables)
    assert not incomplete and len(plans) == 1
    plan, = plans
    assert plan['source']['implementations'] == {'tables@1.4.1:' + name: _binding(name) for name in names}
    runtime, entry = plan['entries']
    assert runtime['id'] == 'cpython_3_12_16_x86_64'
    assert entry['id'] == 'm49_regions' and {'kind': 'https', 'url': 'https://mirror.invalid/codes.csv'} in entry['sources']
    record_property('studio_combined_table_plan', json.dumps(plan))


OFFICIAL_INDEX = r"""/* canvas */
  const win = doc.defaultView, q = selector => doc.querySelector(selector);
  const version = 'SEED_VERSION';
  const change = (el, value) => {
    el.value = value;
    check(el.value === value, 'select ' + value);
    el.dispatchEvent(new win.Event(el.matches('select') ? 'change' : 'input', {bubbles:true}));
  };
  const observations = {};
  for (const prefix of ['canvas', 'operator']) {
    if (prefix === 'operator') await workspacePage('operators');
    const element = key => q('#' + prefix + '-' + key);
    const sources = element('sources');
    const tab = key => sources.querySelector('[data-source="' + key + '"]');
    const list = element(prefix === 'canvas' ? 'palette' : 'list');
    const ids = () => [...list.querySelectorAll('[data-reference]')].map(el => el.dataset.reference);
    const query = value => change(element('search'), value);
    await wait('official library on ' + prefix, () => tab('operators') && tab('writer'));
    const counts = {};
    const measure = source => counts[source] = Number(tab(source).querySelector('strong').innerText);
    check(!tab('readers') && !sources.innerText.includes('可编排') && sources.innerText.includes('只读'),
      'originals are clearly separate from installed roles');
    for (const [source,id] of [['reader','operon-seed.read_table'], ['writer','operon-seed.to_csv'],
                               ['compute','operon-seed.scale_features']]) {
      measure(source);
      tab(source).click();
      const label = {reader:'搜索读取器',writer:'搜索写出器',compute:'搜索算子'}[source];
      check(element('search').getAttribute('aria-label') === label &&
        (prefix === 'canvas' ? element('search').placeholder : element('search-label').innerText) === label,
        'search scope follows ' + source);
      const rows = [...list.querySelectorAll('[data-operator]')];
      check(tab(source).getAttribute('aria-pressed') === 'true' &&
        rows.some(row => row.dataset.operator === id && row.dataset.version === version) &&
        rows.length === counts[source] && !ids().length, 'installed ' + source);
      if (source === 'writer') {
        const writer = rows.find(row => row.dataset.operator === id);
        check(writer.dataset.library === 'operon-seed' &&
          (prefix === 'canvas' ? writer.draggable && writer.title.includes('写出器') :
            writer.innerText.includes('写出器')), 'writer visible with exact identity');
      }
    }
    tab('installed').click();
    for (const [terms, id] of [['operon-seed@' + version + ' 无表头 CSV_NO_HEADER','operon-seed.read_table'],
                              ['中位数 MEDIAN min_scale','operon-seed.impute'],
                              ['min_max_scale dim','operon-seed.min_max_scale'],
                              ['SOFTMAX feature_dim','operon-seed.softmax'],
                              ['读取器 operon-seed','operon-seed.read_table'], ['writer operon-seed','operon-seed.to_csv'],
                              ['写出器 operon-seed','operon-seed.to_csv'],
                              ['  TABLE.group  ', 'table.group'],
                              ['positive integer 1.0 table.group', 'report.summary'],
                              ['tables@1.4.1 m49-regions.csv C6DDCD90','table.m49_region']]) {
      query(terms);
      const results = list.querySelectorAll('[data-operator]');
      check(results.length === 1 && results[0].dataset.operator === id, 'only matching operator for ' + terms);
    }
    query('');
    const allowed = list.querySelector('[data-operator="operon-seed.describe"]');
    check(tab('installed').getAttribute('aria-pressed') === 'true' && !ids().length && allowed &&
      allowed.title.includes('operon-seed.describe') && allowed.title.includes('operon-seed@' + version),
      'available operators first; exact current release on hover');
    if (prefix === 'canvas') {
      check(allowed.draggable && allowed.querySelector('.palette-name').innerText === 'describe',
        'compact draggable label');
      allowed.click();
      check(q('#canvas-nodes .workflow-node strong').title.includes('operon-seed.describe'), 'exact graph identity');
    }
    const heading = sources.innerText;
    tab('operators').click();
    measure('operators');
    measure('readers');
    const page1 = ids();
    check(page1.length && page1.length <= 40 && page1.length < counts.operators &&
      !list.querySelector('[data-operator], [draggable=true], [data-add-input]') &&
      sources.innerText.includes('只读'), 'read-only paged original catalog');
    (prefix === 'canvas' ? element('pages').querySelector('[data-page="1"]') : element('next')).click();
    check(ids().length && ids().every(id => !page1.includes(id)), 'non-overlapping second page');
    query('operon-seed.zscore scaling');
    check(ids().join() === 'operon-seed.zscore' && list.querySelector('[data-reference]').title.includes('operon-seed@1.0.0'),
      'search outside visible page');
    list.querySelector('[data-reference]').click();
    if (prefix === 'canvas') check(q('#canvas-nodes').children.length === 1, 'original index never adds a node');
    else check(element('detail').hidden && element('version').disabled, 'no stale metadata or version selector');
    change(element('category'), 'Statistics');
    check(!ids().length, 'category and text combined');
    query('autocorrelation function');
    check(ids().includes('operon-seed.acf'), 'search title');
    change(q('#lang'), 'en');
    check(sources.innerText.includes('Read only') && element('category').value === 'Statistics' &&
      ids().includes('operon-seed.acf'), 'language switch preserves catalog and filters');
    query('');
    tab('readers').click();
    check(element('category').value === '' && ids().length && ids().length <= 40, 'readers separate');
    query('ZarrReader');
    check(ids().join() === 'ZarrReader' && !list.querySelector('[draggable=true], [data-operator]'),
      'full reader index, not graph bindings');
    const reader = list.querySelector('[data-reference]').title;
    query('');
    tab('installed').click();
    change(q('#lang'), 'zh');
    check(!ids().length && list.querySelector('[data-operator="operon-seed.describe"]') &&
      element('category').hidden, 'back to installed');
    if (prefix === 'operator') {
      query('operon-seed@' + version + ' 中位数 MEDIAN');
      list.querySelector('[data-operator="operon-seed.impute"]').click();
      await wait('parameter descriptions', () => q('#operator-detail .operator-param-table'));
      check(q('#operator-detail').innerText.includes('一整列或一整行均缺失'), 'Chinese parameter help');
      change(q('#lang'), 'en');
      check(q('#operator-detail').innerText.includes('entirely missing group'), 'English parameter help');
      change(q('#lang'), 'zh');
    }
    observations[prefix] = {counts, heading, page_size:page1.length, reader};
  }
  await observe(observations);
"""


@pytest.fixture
def official_library(tmp_path, tables):
    from scripts.build_official_library import LIBRARY, build, inspect_wheel

    supplied = os.getenv('OPERON_TEST_OFFICIAL_WHEEL')
    wheel = Path(supplied) if supplied else build(tmp_path / 'dist')
    data = tmp_path / 'data'
    proof = inspect_wheel(wheel)
    installed = install_library(data, wheel, expected_sha256=proof['sha256'])
    version = installed['version']
    assert installed['name'] == 'operon-seed'
    previous = {
        '2.2.0': 'f8f1df8b13fdb2836a30b3fdcf408be8a0642f041b919436dbbcbb489d25760d',
        '2.3.0': '0a3bf2d600a77eac9f9f227cb34b283da200aaa1944a80120ee515edb0720907',
        '2.3.1': '6d91925fa434ceb3b8f12223948e14227d1096bc5bf61dc19aae851262ca4c6b',
        '2.3.2': '205f25b28676d404061f23770e0f693ac3e57f9536997a4aa25138877e6ef039',
        '2.3.3': '31e80707455165fa4bf8e5182472b9b4c9e03336377ff1c2c8130011c8ace066',
        '2.4.0': '0d036f617ac205a832d3134c8eae5821faded3778f0117f290fadfe3c11c9f13',
    }
    if supplied and version in previous:
        assert proof['sha256'] == previous[version]
    else:
        assert version == LIBRARY['version']
        if supplied:
            assert proof['sha256'] == inspect_wheel(build(tmp_path / 'dist'))['sha256']
    return analysis.discover(data=data), dict(proof, version=version)


def _official_index(request):
    _, wheel = request.getfixturevalue('official_library')
    return OFFICIAL_INDEX.replace('SEED_VERSION', wheel['version'])


@pytest.mark.parametrize('live_studio', [_official_index], indirect=True, ids=['official-index'])
def test_official_catalog_keeps_original_index_read_only(official_library, live_studio, record_property):
    listing, wheel = official_library
    original = listing['official_catalog']
    seen = live_studio[0].get(timeout=45)
    assert seen.keys() == {'canvas', 'operator'}, seen
    counts = dict(reader=3, compute=len(listing['operators']) - 6, writer=3, operators=len(original['operators']),
                  readers=len(original['readers']))
    for view in seen.values():
        assert view['counts'] == counts and 'ZarrReader' in view['reader']
        assert '全部已安装' in view['heading'] and '仅打包' not in view['heading']
    record_property('official_catalog', json.dumps(dict(
        wheel=wheel['sha256'], index=wheel['index_sha256'], views=seen,
        discovery_bytes=len(json.dumps(listing, ensure_ascii=False).encode()), acceptance=False)))


OFFICIAL_DOWNLOADS = r"""
  const win = doc.defaultView, q = selector => doc.querySelector(selector);
  const resources = () => q('#asset-resources-list');
  const edit = () => q('[data-asset-resource-edit="0"]').click();
  const apply = () => q('[data-asset-resource-apply="0"]').click();
  const urls = () => [...resources().querySelectorAll('.asset-download-sources code')].map(n => n.textContent);
  const language = value => {
    q('#lang').value = value;
    q('#lang').dispatchEvent(new win.Event('change', {bubbles:true}));
  };
  const saveChoice = async () => {
    const button = q('#asset-plan-save');
    button.click();
    await wait('saved workspace choice', () => !button.disabled &&
      q('#asset-plan-edit-status').textContent.includes('Plan saved'));
  };
  q('#nav a[href="#/assets"]').click();
  const choice = () => q('#asset-operators [value="table.m49_region"]');
  await wait('M49 available', choice);
  choice().click();
  q('#asset-resolve-library').click();
  await wait('full plan', () => !q('#asset-plan-editor').hidden && urls().length === 4);
  const first = urls();
  check(resources().innerText.includes('下载来源') && !resources().querySelector('.asset-tag-link'), 'no built-in link');
  language('en');
  check(resources().innerText.includes('Download sources'), 'translated downloads');
  edit();
  const pathBox = () => q('#asset-rs-path');
  check(!pathBox().value && !q('#asset-rs-urls'), 'empty workspace choice and read-only downloads');
  pathBox().value = '../bad.zip';
  apply();
  check(pathBox() && !q('#asset-plan-edit-status').hidden, 'reject traversal');
  pathBox().value = '专用/我的解释器.zip';
  apply();
  await saveChoice();
  check(resources().innerText.includes('Local override') && resources().innerText.includes('Downloads disabled'),
    'show the override priority');
  await observe({lease:'edited', first, edited:urls()});
  q('#asset-editor-close').click();
  q('[data-asset-plan-action="edit"]').click();
  await wait('reopen saved selection', () => !q('#asset-plan-editor').hidden && urls().length === 4);
  edit();
  check(pathBox().value === '专用/我的解释器.zip', 'reload own path');
  pathBox().value = '';
  apply();
  await saveChoice();
  check(!resources().querySelector('.asset-tag-link') && !resources().innerText.includes('我的解释器'),
    'clear local choice');
  await observe({restored:urls()});
"""


@pytest.mark.parametrize('live_studio', [OFFICIAL_DOWNLOADS], indirect=True, ids=['public-and-private'])
def test_official_urls_are_read_only_and_workspace_choice_is_optional(tables, live_studio, tmp_path, record_property):
    observations, resume, _, _ = live_studio
    path = tables / 'table.m49_region/asset-plan.json'
    original = path.read_bytes()
    entries = json.loads(original)['entries']
    urls = [source['url'] for entry in entries for source in entry['sources']]
    edited = observations.get(timeout=40)
    assert edited == dict(lease='edited', first=urls, edited=urls), edited
    plans, incomplete = saved_inventory(tmp_path / 'data')
    assert not incomplete and len(plans) == 1
    item, region = plans[0]['entries']
    assert item['sources'] == [dict(kind='local', mode='hardlink', path='专用/我的解释器.zip'),
                               *entries[0]['sources']]
    assert region == entries[1] and path.read_bytes() == original
    resume.set()
    restored = observations.get(timeout=40)
    assert restored == dict(restored=urls), restored
    again, incomplete = saved_inventory(tmp_path / 'data')
    assert not incomplete and len(again) == 1 and again[0]['entries'] == entries
    assert again[0]['plan_id'] == plans[0]['plan_id'] and path.read_bytes() == original
    assert not (tmp_path / 'data/assets/blobs').exists()
    record_property('workspace_choice', json.dumps(dict(edited=edited, restored=restored)))
