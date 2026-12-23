"""Live selectable catalog for docs/protocol/{operator,operator-library}.md."""

import json
import shutil

import pytest

from operon import analysis
from test_studio_analysis_live import live_studio, studio_chrome


@pytest.fixture
def tables(tmp_path, monkeypatch):
    directory = tmp_path / '独立 安装/library/tables'
    shutil.copytree(analysis.TABLES, directory)
    monkeypatch.setattr(analysis, 'TABLES', directory)
    return directory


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
    await wait('detail for ' + name, () => !detail.hidden && raw() && JSON.parse(raw().textContent).name === name);
    return JSON.parse(raw().textContent);
  };
  q('#nav a[href="#/operators"]').click();
  await wait('catalog from installed tables', () => !q('#page-operators').hidden && rows().length === 4);
"""


DETAILS = DRIVER + r"""
  check(versions.options.length === 2 && versions.options[1].value === '1.0.0' && versions.value === '' &&
    el('prev').disabled && el('next').disabled && health.hidden, 'installed version and pagination');
  const catalog = {};
  change(versions, '1.0.0');
  for (const name of names()) {
    const item = row(name);
    check(item.dataset.version === '1.0.0' && item.innerText.includes('1.0.0'), 'implementation version');
    const metadata = await inspect(name);
    const zh = detail.innerText, zhRow = row(name).innerText;
    language('en');
    check(versions.value === '1.0.0' && raw() && detail.innerText !== zh, 'translate loaded detail');
    catalog[name] = {metadata, zh, zhRow, en:detail.innerText, enRow:row(name).innerText};
    language('zh');
    check(detail.innerText === zh, 'translate back');
  }
  const reads = calls.length;
  change(search, '非空数值  CSV 1.0.0');
  check(names().join() === 'table.group' && clear(), 'Chinese query hides unrelated selection');
  language('en');
  check(names().join() === 'table.group' && search.value.includes('非空数值'), 'search survives language change');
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
    expected = {op['name']: op for op in catalog['operators']}
    assert seen['catalog'].keys() == expected.keys()
    assert _requests(seen, record_property) == [{}] + [{'name': name, 'version': op['version']}
                                                     for name, op in expected.items()]
    for name, item in seen['catalog'].items():
        op = expected[name]
        assert item['metadata'] == op
        for lang in ('zh', 'en'):
            text = item[lang]
            summary = catalog['descriptions'][name][lang]
            assert summary in text and summary in item[lang + 'Row']
            assert name in text and op['version'] in text
            for port, kind in (op['inputs'] | op['outputs']).items():
                assert port in text and kind in text
            for param, spec in op['parameters'].items():
                assert param in text and spec['type'] in text
                assert ('必填' if lang == 'zh' else 'Required') in text
            for requirement in op['environment']:
                assert requirement in text
            for asset in op['assets']:
                assert asset['mount'] in text and asset['selector']['sha256'] in text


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
    assert args.count({'name': 'table.m49_region', 'version': '1.0.0'}) == 2


LATE = DRIVER + r"""
  change(search, 'M49');
  change(versions, '1.0.0');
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
    JSON.parse(raw().textContent).name === 'table.group' && !search.value && !versions.value,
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
    assert _requests(seen, record_property)[-1] == {'name': 'table.group', 'version': '1.0.0'}


RACE = DRIVER + r"""
  hold = true;
  row('table.m49_region').click();
  await wait('first detail in flight', () => release);
  await inspect('chart.bar');
  release();
  await new Promise(done => setTimeout(done, 0));
  check(JSON.parse(raw().textContent).name === 'chart.bar', 'last click wins');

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
  check(rows().length === 4 && health.hidden && JSON.parse(raw().textContent).name === 'table.m49_region',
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
    if (!args.name) {
      const group = data.operators.find(op => op.name === 'table.group');
      for (let i = 0; i < 37; ++i) data.operators.push({...group, name:'demo.g' + i});
      data.operators.push({...group, version:'2.1.0'});
    }
    return win.Response.json(document);
  };
  refresh();
  await wait('first 40', () => rows().length === 40 && !el('next').disabled);
  check(el('prev').disabled && versions.options.length === 3, 'first page');
  await inspect('table.group');
  el('next').click();
  language('en');
  check(rows().length === 2 && clear() && el('page-info').innerText === 'Page 2 of 2' &&
    el('next').disabled && !el('prev').disabled, 'second page clears selection');
  el('prev').click();
  check(rows().length === 40 && el('prev').disabled, 'back to first page');
  change(versions, '2.1.0');
  check(rows().length === 1 && row('table.group').dataset.version === '2.1.0' && el('next').disabled,
    'filter by implementation version');
  change(versions, '1.0.0');
  change(search, 'table.group');
  check(rows().length === 1 && row('table.group').dataset.version === '1.0.0', 'narrow by name and version');
  win.fetch = originalFetch;
  row('table.group').dispatchEvent(new win.KeyboardEvent('keydown', {bubbles:true,key:'Enter'}));
  await wait('keyboard detail', () => raw());
  await observe({calls});
"""


@pytest.mark.parametrize('live_studio', [PAGER], indirect=True, ids=['extended-browser-response'])
def test_operator_pager_and_exact_version_with_extended_browser_response(tables, live_studio, record_property):
    seen = live_studio[0].get(timeout=35)
    assert 'calls' in seen, seen
    assert _requests(seen, record_property)[-1] == {'name': 'table.group', 'version': '1.0.0'}
