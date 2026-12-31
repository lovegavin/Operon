"""Live Studio input selection and freezing under docs/protocol/{graph,capsule}.md."""

import hashlib
import json

import httpx
import pytest

from operonsi.analysis import Workspace
from operonsi import analysis_files
from test_analysis_files import put
from test_analysis_named_outputs import COSTS, INPUTS, SALES, _graph, _json
from test_studio_analysis_live import live_studio, studio_chrome, _studio_ca


@pytest.fixture
def revisions(live_studio, tmp_path):
    observations, resume, accounts, url = live_studio
    assert observations.get(timeout=35) == {'lease': 'prepare'}
    ws = Workspace(accounts.data_root, accounts._peer_account('alice'), root=tmp_path)
    for filename, data in (
        ('私人账本 2026.csv', SALES.encode()), ('Choose file', SALES.encode()), ('empty', b''),
        ('blank', b' \n'), ('nonutf8', b'\xff'), ('contains-nul', b'a\x00b'), ('large', b'x' * 1048577),
    ):
        put(ws, filename, data)
    with httpx.Client(base_url=url, timeout=20, trust_env=False, verify=_studio_ca(tmp_path)) as web:
        login = web.post('/api/auth/login', json={'account': 'alice', 'password': 'Alice-Test-12345'})
        web.headers['Authorization'] = 'Bearer ' + login.raise_for_status().json()['token']

        def api(verb, **args):
            reply = web.post('/api/execute', json={'command': 'analysis.' + verb, 'args': args})
            data = reply.raise_for_status().json()
            assert data['ok'], data
            return data['result']

        put(ws, 'cost.tsv', COSTS.encode())
        selections = {key: analysis_files.inspect_file(ws, name, graph_inputs=True)
                      for key, name in [('sales', '私人账本 2026.csv'), ('costs', 'cost.tsv')]}
        graph = _graph()
        graph['name'] = '门店收支 · 旧口径'
        old = api('save', graph=_json(graph), files=selections, create_only=True)
        graph['name'] = '门店收支 · 新口径'
        graph['inputs']['sales']['file'] = '新报表.csv'
        graph['outputs']['extra'] = graph['outputs'].pop('cost_summary')
        current = api('save', graph=_json(graph), files={'costs':selections['costs']}, base_revision=old['revision'],
                      base_binding=old['binding_sha256'])
        resume.set()
        yield observations, api, old, current


def _digest(text):
    return hashlib.sha256(text.encode('utf-8')).hexdigest()


def _verify_build(tmp_path, revisions, inputs, record_property):
    observations, api, old, current = revisions
    seen = observations.get(timeout=45)
    assert seen.get('old') == old['revision'] and seen.get('current') == current['revision'], seen
    assert seen['builds'] == [old['revision']] and not seen['leak']
    assert 'analysis.discover' in seen['commands']
    assert set(seen['commands']) <= {'analysis.discover', 'analysis.show', 'analysis.list', 'analysis.jobs',
                                             'analysis.preview', 'analysis.build-files', 'analysis.files', 'analysis.inspect'}
    record_property('capsule_requests', json.dumps(seen['commands']))
    capsule = seen['capsule']
    history = api('list')
    assert history['capsules'] == [{'revision': old['revision'], 'capsule_id': capsule, 'runs': []}]
    assert [row['revision'] for row in history['graphs'] if row['current']] == [current['revision']]
    path, = (tmp_path / 'data/analysis').glob('*/capsules/*/plan.json')
    plan = json.loads(path.read_bytes())
    files = plan['files']
    assert files['graph.json'] == _json(old['graph'])
    directories = {name.rsplit('/', 1)[0] for name in files if name.endswith('/operator.json')}
    assert len(directories) == 4
    operator_files = {'operator.py', 'operator.json', 'operator.md', 'validation.json', 'build.json'}
    assert set(files) == {'graph.json', 'asset-requirements.json'} | {
        'inputs/' + _digest(key) + '.txt' for key in inputs
    } | {directory + '/' + name for directory in directories for name in operator_files}
    assert not any(name.endswith('asset-plan.json') for name in files)
    assert json.loads(files['asset-requirements.json'])['schema'] == 'asset-requirements'
    assert _digest(files['graph.json']) == old['revision']
    assert {key: files['inputs/' + _digest(key) + '.txt'] for key in inputs} == inputs
    assert plan['manifest'] == {key: _digest(value) for key, value in files.items()}
    assert plan['capsule_id'] == capsule == path.parent.name == 'cap_' + _digest(_json(plan['manifest']))
    assert '私人账本' not in path.read_text(encoding='utf-8')
    preview = api('preview', capsule=capsule)
    assert preview['inputs'] == [{'id': key, 'bytes': len(value.encode())} for key, value in sorted(inputs.items())]
    assert preview['revision'] == old['revision'] and preview['sent'] is False
    assert api('list') == history
    record_property('frozen_inputs_bytes', len(_json(inputs).encode()))


DRIVER = 'const sales = ' + json.dumps(SALES) + ', costs = ' + json.dumps(COSTS) + r""";
  const win = doc.defaultView, q = selector => doc.querySelector(selector);
  const c = key => q('#capsule-' + key), build = q('#build-capsule'), resultBox = c('result');
  const candidates = () => [...c('graph-candidates').querySelectorAll('[data-capsule-graph-choice]')];
  const choice = id => candidates().find(item => item.dataset.capsuleGraphChoice === id);
  const area = key => Array.from(c('inputs').querySelectorAll('code')).find(el=>el.textContent.startsWith(key + ' ·'));
  const file = '私人账本 2026.csv';
  const edit = (element, text) => {
    check(element && !element.matches(':disabled'), 'editable input');
    element.value = text;
    element.dispatchEvent(new win.Event('input', {bubbles:true}));
  };
  const language = locale => {
    q('#lang').value = locale;
    q('#lang').dispatchEvent(new win.Event('change', {bubbles:true}));
  };
  const tick = () => new Promise(done => setTimeout(done, 0));
  const send = win.fetch, commands = [], builds = [];
  let leak = false, hold, release;
  const requests = [];
  win.fetch = async (url, init) => {
    const body = String(init?.body || '');
    const path = new URL(url, win.location.href).pathname;
    const {command, args} = path === '/api/execute' ? JSON.parse(body) : {};
    if (command?.startsWith('analysis.')) {
      commands.push(command);
      requests.push({command, args, user:q('#whoami').textContent});
    }
    if (command === 'analysis.build' || command === 'analysis.build-files') builds.push(args.revision);
    else leak ||= ['002,3', '北,4', '未提交', '旧数据'].some(marker => body.includes(marker));
    leak ||= body.includes('私人账本') || body.includes('cost.tsv');
    if (command === 'analysis.build-files') check(!Object.keys(args.files).length &&
      /^[a-f0-9]{64}$/.test(args.binding_sha256), 'build only the exact saved selection');
    leak ||= path.includes('upload') || init?.body instanceof win.FormData;
    const reply = await send.call(win, url, init);
    if (hold && command === hold) {
      hold = null;
      for (const method of ['json', 'text']) {
        const read = reply[method].bind(reply);
        reply[method] = async () => {
          const data = await read();
          if (command === 'analysis.build' || command === 'analysis.build-files') {
            const body = method === 'text' ? JSON.parse(data) : data;
            await observe({lease:'committed', capsule:body.result?.capsule_id});
          }
          await new Promise(done => { release = done; });
          return data;
        };
      }
    }
    return reply;
  };
  async function select(id) {
    choice(id).click();
    await wait('two inputs', () => c('graph').value === id && area('sales') && area('costs') &&
      choice(id).getAttribute('aria-pressed') === 'true');
    check(c('graph-count').textContent.includes(id), 'full selected revision');
  }
  async function finish() {
    check(!build.disabled && !builds.length && !leak, 'ready with local inputs');
    build.click();
    check(c('inputs').disabled && c('graph-picker').inert && build.disabled, 'lock a pending build');
    build.click();
    await wait('built', () => !c('inputs').disabled && !build.disabled && q('#run-capsule').value);
    const capsule = q('#run-capsule').value;
    check(resultBox.innerText.includes(capsule) && c('rows').innerText.includes(capsule), 'selected the new capsule');
    q('[data-capsule="' + capsule + '"]').click();
    await wait('frozen metadata', () => c('detail').innerText.includes(old) && c('detail').innerText.includes('sales'));
    check(!c('detail').innerText.includes('002,3') && !c('detail').innerText.includes('北,4') &&
      !c('detail').innerText.includes('私人账本'), 'metadata does not expose input text or local filename');
    await observe({capsule, builds, leak, commands, old, current});
  }
  await observe({lease:'prepare'});
  await workspacePage('capsules');
  await wait('revision picker', () => !q('#page-capsules').hidden && candidates().length === 2);
  const byName = text => candidates().find(item => item.innerText.includes(text)).dataset.capsuleGraphChoice;
  const old = byName('旧口径'), current = byName('新口径');
  check(choice(current).innerText.includes('最新') && !c('graph').value && !area('sales') && build.disabled,
    'no automatic revision choice');
"""


HISTORY = DRIVER + r"""
  edit(c('graph-search'), old);
  check(candidates().length === 1 && choice(old) && !choice(current), 'filter by full revision');
  await select(old);
  check(area('sales').innerText.includes(file) && area('costs').innerText.includes('cost.tsv'), 'saved server files');
  check(!c('inputs').querySelector('textarea,input,button'), 'read-only selected files');
  c('graph-clear').click();
  const reads = () => commands.filter(cmd => cmd === 'analysis.show').length;
  const count = reads();
  q('#refresh-capsules').click();
  await wait('refresh revalidates', () => reads()>count && !build.disabled);
  language('en');
  check(c('graph').value === old && area('sales').innerText.includes(file) &&
    c('graph-source-note').innerText.includes('bound files'), 'translated binding, no path changes');
  await finish();
"""


@pytest.mark.parametrize('live_studio', [HISTORY], indirect=True, ids=['mixed-history'])
def test_capsule_historic_revision_rechecks_saved_bindings_through_refresh(revisions, tmp_path, record_property):
    _verify_build(tmp_path, revisions, INPUTS, record_property)


LIMITS = DRIVER + r"""
  await select(current);
  check(build.disabled && c('local-inputs').disabled && c('inputs').textContent.includes('未绑定') &&
    !c('inputs').querySelector('button,textarea,input'), 'partial binding requires canvas');
  await select(old);
  await observe({lease:'replace'});
  build.click();
  await wait('stale rejected', () => !c('inputs').disabled && build.disabled && c('local-inputs').disabled);
  check(!q('#run-capsule').value && builds.length === 1 && !leak, 'changed file cannot be built');
  await observe({old,current,builds});
"""


@pytest.mark.parametrize('live_studio', [LIMITS], indirect=True, ids=['stale-file'])
def test_capsule_reject_partial_selection_and_stale_server_file(revisions, live_studio, tmp_path):
    observations, api, old, current = revisions
    assert observations.get(timeout=35) == {'lease': 'replace'}
    accounts = live_studio[2]
    path = accounts.workspace_directory(accounts.data_root, 'alice') / 'data/cost.tsv'
    assert path.read_bytes() == COSTS.encode()
    path.write_bytes(b'changed')
    live_studio[1].set()
    row = observations.get(timeout=35)
    assert row.get('builds') == [old['revision']], row
    assert not api('list')['capsules']


SWITCH = DRIVER + r"""
  hold = 'analysis.show';
  choice(current).click();
  await wait('pending newer graph', () => release);
  await select(old);
  release();
  await tick();
  check(area('sales').innerText.includes(file) && !build.disabled, 'late graph response ignored');
  await select(current);
  check(build.disabled && !c('inputs').textContent.includes(file), 'different revision cannot inherit files');
  await select(old);
  check(area('sales').innerText.includes(file) && !build.disabled, 'restore saved binding for revision');
  await finish();
"""


@pytest.mark.parametrize('live_studio', [SWITCH], indirect=True, ids=['revision-and-file-races'])
def test_capsule_late_graph_or_input_does_not_replace_a_newer_selection(revisions, tmp_path, record_property):
    _verify_build(tmp_path, revisions, INPUTS, record_property)


LOGOUT = DRIVER + r"""
  await select(old);
  edit(c('graph-search'), '旧口径');
  hold = pending === 'build' ? 'analysis.build-files' : 'analysis.' + pending;
  if (pending === 'list') q('#refresh-capsules').click();
  else if (pending === 'build') build.click();
  else {
    c('graph-clear').click();
    choice(current).click();
  }
  await wait('pending prior account response', () => release);
  if (pending === 'build') {
    check(c('inputs').disabled && build.disabled && !q('#run-capsule').value && !q('[data-capsule-open]'),
      'plan is committed while Studio still waits');
  }
  const clean = () => {
    const contents = q('#page-capsules').textContent;
    check(!candidates().length && !c('graph-search').value && !area('sales') && !area('costs') &&
      !c('graph').value && !contents.includes('门店收支') && !contents.includes('未提交') &&
      !contents.includes(old) && !contents.includes(current) && !contents.includes('私人账本') &&
      !q('#run-capsule').value && !q('[data-capsule-open]') && !resultBox.textContent && build.disabled &&
      !c('graph-picker').inert && !c('inputs').disabled, 'discard old account state');
  };
  await logout();
  clean();
  const count = commands.filter(cmd => cmd === 'analysis.list').length;
  q('#login-account').value = 'bob';
  q('#login-password').value = 'Bob-Test-12345';
  q('#login-form').requestSubmit();
  await wait('Bob login',()=>q('#whoami').textContent === 'bob');
  // Finish Bob's initial catalog requests before measuring the effect of Alice's delayed reply.
  await wait('Bob canvas ready', () => !q('#page-canvas').inert &&
    q('#canvas-tab-list [aria-selected="true"]'));
  await workspacePage('capsules');
  await wait('Bob capsule page', () => q('#whoami').textContent === 'bob' && !q('#page-capsules').hidden &&
    commands.filter(cmd => cmd === 'analysis.list').length > count &&
    c('graph-candidates').textContent.includes('暂无修订。可打开上方的图文件，绑定输入后保存。'));
  const before = commands.length;
  release();
  await tick();
  const after = requests.slice(before);
  check(after.every(r => r.user === 'bob' && r.command === 'analysis.jobs' &&
    r.args.expanded === true && Object.keys(r.args).length === 1),
    'no follow-up request for previous account: ' + JSON.stringify(after));
  clean();
  language('en');
  clean();
  check(c('graph-candidates').textContent.includes('No revisions yet. Open a graph above, bind inputs and save it.'), 'empty current account');
  await observe({builds, leak, commands, old, current});
"""


@pytest.mark.parametrize(('live_studio', 'pending'), [
    ("const pending = '" + key + "';\n" + LOGOUT, key) for key in ('list', 'show', 'build')
], indirect=['live_studio'], ids=['late-list', 'late-revision', 'late-build'])
def test_capsule_account_change_discards_file_reads_and_prior_responses(revisions, live_studio, tmp_path, pending):
    observations, api, old, current = revisions
    if pending == 'build':
        committed = observations.get(timeout=40)
        assert committed.get('lease') == 'committed', committed
        path, = (tmp_path / 'data/analysis').glob('*/capsules/*/plan.json')
        original = path.read_bytes()
        plan = json.loads(original)
        assert committed['capsule'] == plan['capsule_id'] == path.parent.name
        assert {k: plan['files']['inputs/' + _digest(k) + '.txt'] for k in INPUTS} == INPUTS
        history = api('list')
        assert history['capsules'] == [{'capsule_id': path.parent.name, 'revision': old['revision'], 'runs': []}]
        live_studio[1].set()
    seen = observations.get(timeout=40)
    assert seen.get('old') == old['revision'] and seen.get('current') == current['revision'], seen
    plans = list((tmp_path / 'data/analysis').glob('*/capsules/*/plan.json'))
    assert not seen['leak']
    if pending == 'build':
        assert seen['builds'] == [old['revision']]
        assert plans == [path] and path.read_bytes() == original
        assert api('list') == history
    else:
        assert not seen['builds'] and not api('list')['capsules'] and not plans
