"""Live Studio input selection and freezing under docs/protocol/{graph,capsule}.md."""

import hashlib
import json

import httpx
import pytest

from test_analysis_named_outputs import COSTS, INPUTS, SALES, _graph, _json
from test_studio_analysis_live import live_studio, studio_chrome


@pytest.fixture
def revisions(live_studio):
    observations, resume, _, url = live_studio
    assert observations.get(timeout=35) == {'lease': 'prepare'}
    with httpx.Client(base_url=url, timeout=20, trust_env=False) as web:
        login = web.post('/api/auth/login', json={'account': 'alice', 'password': 'Alice-Test-12345'})
        web.headers['Authorization'] = 'Bearer ' + login.raise_for_status().json()['token']

        def api(verb, **args):
            reply = web.post('/api/execute', json={'command': 'analysis.' + verb, 'args': args})
            data = reply.raise_for_status().json()
            assert data['ok'], data
            return data['result']

        graph = _graph()
        graph['name'] = '门店收支 · 旧口径'
        old = api('save', graph=_json(graph), create_only=True)
        graph['name'] = '门店收支 · 新口径'
        graph['inputs']['sales']['file'] = '新报表.csv'
        graph['outputs']['extra'] = graph['outputs'].pop('cost_summary')
        current = api('save', graph=_json(graph), base_revision=old['revision'])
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
    assert set(seen['commands']) <= {'analysis.discover', 'analysis.show', 'analysis.list', 'analysis.build', 'analysis.preview'}
    record_property('capsule_requests', json.dumps(seen['commands']))
    capsule = seen['capsule']
    history = api('list')
    assert history['capsules'] == [{'revision': old['revision'], 'capsule_id': capsule, 'runs': []}]
    assert [row['revision'] for row in history['graphs'] if row['current']] == [current['revision']]
    path, = (tmp_path / 'data/analysis').glob('*/capsules/*/plan.json')
    plan = json.loads(path.read_bytes())
    files = plan['files']
    assert len(files) == 20 and sum(p.endswith("/validation.json") for p in files) == 4 and files['graph.json'] == _json(old['graph'])
    assert sum(name.endswith('/operator.md') for name in files) == 4
    assert json.loads(files['asset-plan.json'])['schema'] == 'asset-plan'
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
  const area = key => c('inputs').querySelector('[data-capsule-input="' + key + '"]');
  const picker = key => c('inputs').querySelector('[data-capsule-file="' + key + '"]');
  const fileName = key => picker(key).closest('label').querySelector('.canvas-file-status').innerText;
  const error = key => area(key).closest('.field').querySelector('[role=status]').textContent;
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
  win.fetch = async (url, init) => {
    const body = String(init?.body || '');
    const path = new URL(url, win.location.href).pathname;
    const {command, args} = path === '/api/execute' ? JSON.parse(body) : {};
    if (command?.startsWith('analysis.')) commands.push(command);
    if (command === 'analysis.build') builds.push(args.revision);
    else leak ||= ['002,3', '北,4', '未提交', '旧数据'].some(marker => body.includes(marker));
    leak ||= body.includes('私人账本') || path.includes('upload') || init?.body instanceof win.FormData;
    const reply = await send.call(win, url, init);
    if (hold && command === hold) {
      hold = null;
      for (const method of ['json', 'text']) {
        const read = reply[method].bind(reply);
        reply[method] = async () => {
          const data = await read();
          if (command === 'analysis.build') {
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
  function upload(key, data, changeFile, name = '私人账本 2026.csv') {
    const transfer = new win.DataTransfer();
    const file = new win.File([data], name, {type:'text/csv'});
    if (changeFile) changeFile(file);
    transfer.items.add(file);
    picker(key).files = transfer.files;
    picker(key).dispatchEvent(new win.Event('change', {bubbles:true}));
  }
  function stall(key) {
    let resumeRead;
    upload(key, '旧数据', file => {
      file.arrayBuffer = () => new Promise(done => { resumeRead = done; });
    });
    check(resumeRead && build.disabled && !area(key).value, 'clear while reading');
    return async () => {
      resumeRead(new TextEncoder().encode('旧数据').buffer);
      await tick();
    };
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
  q('#nav a[href="#/capsules"]').click();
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
  check(c('inputs').innerText.includes('收入.csv') && c('inputs').innerText.includes('成本.csv'),
    'original graph filenames');
  check(fileName('sales') === '未选择文件', 'no local file yet');
  upload('sales', sales);
  await wait('UTF-8 file', () => area('sales').value === sales.replaceAll('\r\n','\n'));
  check(build.disabled, 'both inputs required');
  edit(area('costs'), costs);
  c('graph-clear').click();
  const reads = commands.filter(cmd => cmd === 'analysis.show').length;
  await select(old);
  check(area('costs').value === costs && picker('sales').files.length === 1 && !build.disabled &&
    commands.filter(cmd => cmd === 'analysis.show').length === reads, 'reselection keeps both drafts');
  const lists = commands.filter(cmd => cmd === 'analysis.list').length;
  const pasted = area('costs'), uploaded = picker('sales');
  q('#refresh-capsules').click();
  await wait('refresh history', () => commands.filter(cmd => cmd === 'analysis.list').length > lists && !build.disabled);
  language('en');
  check(c('graph').value === old && area('costs') === pasted && picker('sales') === uploaded &&
    area('costs').value === costs && picker('sales').files.length === 1,
    'translate without resetting input controls');
  check(c('graph-source-note').innerText.includes('1 MiB'), 'translate input size limits');
  check(c('inputs').innerText.includes('Choose a UTF-8 file') && c('inputs').innerText.includes('Input text'),
    'input labels ' + c('inputs').innerText);
  check(fileName('sales') === '私人账本 2026.csv' && fileName('costs') === 'No file selected' &&
    uploaded.closest('.canvas-file-action').innerText.trim() === 'Choose file', 'local filenames and translated actions');
  await finish();
"""


@pytest.mark.parametrize('live_studio', [HISTORY], indirect=True, ids=['mixed-history'])
def test_capsule_historic_revision_keeps_local_file_and_paste_through_refresh(revisions, tmp_path, record_property):
    _verify_build(tmp_path, revisions, INPUTS, record_property)


LIMITS = DRIVER + r"""
  await select(old);
  edit(area('costs'), costs);
  for (const bad of ['', ' \n', new Uint8Array([255]), 'a\0b', 'x'.repeat(1048577)]) {
    edit(area('sales'), sales);
    upload('sales', bad);
    await wait('invalid file', () => error('sales').includes('UTF-8'));
    check(!area('sales').value && build.disabled && area('costs').value === costs,
      'reject without retaining earlier file or clearing sibling');
  }
  upload('sales', sales, file => { file.arrayBuffer = async () => { throw Error('私人账本'); }; });
  await wait('read failure', () => error('sales').includes('UTF-8'));
  check(!error('sales').includes('私人账本') && build.disabled, 'no local error text');
  language('en');
  check(error('sales').includes('Choose a nonempty UTF-8 file'), 'translate failed file hint');
  language('zh');
  for (const bad of [' ', 'a\0b']) {
    edit(area('sales'), bad);
    check(build.disabled && !picker('sales').value, 'invalid pasted text');
    check(fileName('sales') === '未选择文件', 'editing clears the local filename');
  }
  upload('sales', sales, null, 'Choose file');
  await wait('valid file', () => !build.disabled && !error('sales'));
  const label = picker('sales').closest('label').querySelector('.canvas-file-status');
  check(label.innerText === 'Choose file' && label.title === 'Choose file' && !label.hasAttribute('data-original-title'),
    'do not translate or cache a filename matching UI text');
  const size = new TextEncoder().encode(JSON.stringify({sales, costs})).length;
  const exact = costs + 'x'.repeat(1048576 - size);
  edit(area('costs'), exact + 'x');
  build.click();
  await wait('reject over limit', () => !c('inputs').disabled && resultBox.innerText.includes('1 MiB'));
  check(!builds.length && area('costs').value === exact + 'x' && picker('sales').files.length === 1,
    'combined size checked locally, keep draft');
  edit(area('costs'), exact);
  await finish();
"""


@pytest.mark.parametrize('live_studio', [LIMITS], indirect=True, ids=['combined-byte-limit'])
def test_capsule_reject_bad_files_and_accept_exact_combined_json_limit(revisions, tmp_path, record_property):
    exact = {**INPUTS, 'costs': COSTS + 'x' * (1048576 - len(_json(INPUTS).encode()))}
    _verify_build(tmp_path, revisions, exact, record_property)


SWITCH = DRIVER + r"""
  hold = 'analysis.show';
  choice(current).click();
  await wait('pending newer graph', () => release);
  await select(old);
  edit(area('costs'), '未提交');
  release();
  await tick();
  check(c('inputs').innerText.includes('收入.csv') && area('costs').value === '未提交',
    'late graph response does not change selected revision');
  const oldFile = stall('sales');
  language('en');
  check(error('sales').includes('Reading'), 'translate active file hint');
  language('zh');
  await select(current);
  check(c('inputs').innerText.includes('新报表.csv') && !area('sales').value && !area('costs').value &&
    !picker('sales').value && build.disabled, 'switching clears previous inputs');
  edit(area('costs'), '未提交');
  await oldFile();
  check(!area('sales').value && area('costs').value === '未提交' && build.disabled, 'ignore old file by revision');
  await select(old);
  check(!area('costs').value && !area('sales').value && !picker('sales').value && build.disabled,
    'returning to a revision also starts clean');
  const late = stall('sales');
  upload('sales', sales);
  await wait('second file', () => area('sales').value.includes('002,3'));
  await late();
  check(area('sales').value === sales.replaceAll('\r\n','\n'), 'second selection wins');
  const overwritten = stall('costs');
  edit(area('costs'), costs);
  await overwritten();
  check(!picker('costs').value && !error('costs') && area('costs').value === costs && !build.disabled,
    'typing beats a pending local read');
  await finish();
"""


@pytest.mark.parametrize('live_studio', [SWITCH], indirect=True, ids=['revision-and-file-races'])
def test_capsule_late_graph_or_input_does_not_replace_a_newer_selection(revisions, tmp_path, record_property):
    _verify_build(tmp_path, revisions, INPUTS, record_property)


LOGOUT = DRIVER + r"""
  await select(old);
  edit(area('costs'), costs);
  let file;
  if (pending === 'build') {
    upload('sales', sales);
    await wait('mixed inputs ready', () => !build.disabled);
  } else {
    file = stall('sales');
  }
  edit(c('graph-search'), '旧口径');
  hold = 'analysis.' + pending;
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
  await wait('Bob capsule page', () => q('#whoami').textContent === 'bob' && !q('#page-capsules').hidden &&
    commands.filter(cmd => cmd === 'analysis.list').length > count &&
    c('graph-candidates').textContent.includes('请先在画布保存图'));
  const before = commands.length;
  release();
  if (file) await file();
  else await tick();
  check(commands.length === before, 'no follow-up request for previous account');
  clean();
  language('en');
  clean();
  check(c('graph-candidates').textContent.includes('Save a graph'), 'empty current account');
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
