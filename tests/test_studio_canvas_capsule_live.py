"""Single-canvas execution under docs/protocol/{graph,capsule,capsule-run}.md."""

import hashlib
import json
import threading
from xml.etree import ElementTree

import pytest

from operonsi.capsules import interpreter
from runtime_assets import install
from test_studio_analysis_live import live_studio, studio_chrome


@pytest.fixture
def runtime(tmp_path):
    install(tmp_path / 'data')


CSV = '门店,金额\n北店,7\n北店,5\n'
SETUP = '/* canvas */\nconst csv = ' + json.dumps(CSV) + r""";
  const win = doc.defaultView, q = selector => doc.querySelector(selector);
  const c = id => q('#canvas-' + id);
  const page = q('#page-canvas'), receipt = c('receipt'), dialog = c('review-dialog');
  const visible = el => el?.getClientRects().length && !el.matches(':disabled') && !el.closest('[inert]');
  const press = id => {
    check(visible(c(id)), 'available canvas button ' + id);
    c(id).click();
  };
  const edit = (el, value) => {
    check(visible(el), 'editable canvas field ' + value);
    el.value = value;
    check(el.value === value, 'available value ' + value);
    el.dispatchEvent(new win.Event(el.matches('select') ? 'change' : 'input', {bubbles:true}));
  };
  const operator = name => q('#canvas-palette [data-operator="' + name + '"]');
  const inspector = selector => c('inspector').querySelector(selector);
  const send = win.fetch, trace = [], routes = [];
  win.addEventListener('hashchange', () => routes.push(win.location.hash));
  win.fetch = async (url, init) => {
    if (url === '/api/execute') {
      const {command, args} = JSON.parse(init.body);
      const call = {command, args};
      if (command.startsWith('analysis.')) trace.push(call);
      if (['analysis.jobs','analysis.status'].includes(command)) {
        const response = await send.call(win, url, init);
        // Only successful replies carry receipts. Let Studio handle HTTP errors unchanged.
        if (!response.ok) return response;
        const {result} = await response.clone().json();
        call.receipts = (result.jobs ?? [result]).map(({run_id,capsule_id,state}) => ({run_id,capsule_id,state}));
        return response;
      }
    }
    return send.call(win, url, init);
  };
  const calls = verb => trace.filter(row => row.command === 'analysis.' + verb);
  await wait('canvas after login', () => !page.hidden && visible(operator('table.group')));
  doc.getElementById('canvas-details').click();
  edit(c('graph-id'), 'store_sales');
  doc.getElementById('canvas-details').click();
  check(!c('palette').querySelector('[data-add-input]') && !q('.workflow-node'), 'choose a reader first');
  operator('table.group').click();
  await bindFixture('csv', csv);
  check(q('.workflow-node[data-node="input.source1"]') && !inspector('[data-connection="csv"]'), 'reader port attached');
  edit(inspector('[data-param="group"]'), '门店');
  edit(inspector('[data-param="value"]'), '金额');
  check(!inspector('[data-final]'), 'reader exposes Forms and logs, no file aliases');
"""
CHART = r"""
  operator('chart.bar').click();
  edit(inspector('[data-connection="groups"]'), 'n1.form');
  edit(inspector('[data-final="svg"]'), 'chart');
"""
BUILD = r"""
  press('save');
  const revision = () => c('revision').textContent.trim();
  await wait('saved graph', () => !page.inert && /^[a-f0-9]{64}$/.test(revision()));
  const saved = revision();
  press('check');
  await wait('checked revision', () => dialog.open && dialog.dataset.view === 'check' &&
    visible(c('confirm-build')));
  check(!calls('build').length && !JSON.stringify(trace).includes('北店'), 'input stays local through check');
  press('confirm-build');
  const preview = () => dialog.open && dialog.dataset.view === 'preview' && visible(c('confirm-submit'));
  await wait('verified frozen plan', preview);
  const capsule = calls('preview')[0].args.capsule;
  check(dialog.textContent.includes(capsule) && dialog.textContent.includes(saved) &&
    !dialog.textContent.includes('北店') && !calls('submit').length, 'review before running');
"""
DRIVER = SETUP + CHART + BUILD + r"""
  win.frameElement.width = 1280;
  win.frameElement.height = 850;
  const subtitle = q('.workflow-node[data-node="n1"] .node-copy p');
  check(subtitle?.title === subtitle?.textContent && subtitle.title.includes('n1 · tables@1.4.2') &&
    subtitle.title.endsWith('参数 2') && subtitle.scrollWidth <= subtitle.clientWidth,
    'full library and parameter count fits node; hover exposes exact text');
  const sections = Array.from(dialog.querySelectorAll('pre'), el => JSON.parse(el.textContent));
  const graph = sections.find(section => section.graph_id === 'store_sales');
  const files = sections.find(section => Array.isArray(section) && section.some(file => file.path === 'graph.json'));
  await observe({lease:'frozen', saved, capsule, graph, files});
  check(!c('target') && !q('#run-target'), 'default local root');
  press('confirm-submit');
  const progress = () => c('progress');
  await wait('second operator on this root', () => visible(progress()) && progress().value === 1 &&
    progress().max === 2 && receipt.innerText.includes('chart.bar'));
  check(!visible(c('outputs')) && calls('submit').length === 1, 'no partial result or resubmission');
  const canvasHeight = () => q('#canvas').getBoundingClientRect().height;
  const before = canvasHeight();
  press('toggle-queue');
  check(c('toggle-queue').getAttribute('aria-expanded') === 'false' && !visible(receipt) &&
    visible(c('toggle-queue')) && canvasHeight() > before && /1/.test(c('job-count').textContent),
    'collapse frees canvas while tracking the running job');
  await observe({lease:'running', run:receipt.dataset.run, completed:progress().value, total:progress().max});

  async function readReceipt(previous) {
    await wait('completed run on canvas', () => receipt.dataset.state === 'succeeded' &&
      receipt.dataset.run && receipt.dataset.run !== previous && visible(c('rerun')));
    check(!page.hidden && !dialog.open && receipt.dataset.capsule === capsule &&
      progress().value === 2 && progress().max === 2, 'complete receipt for the same capsule');
    check(!q('.canvas-run-head').innerText.includes('chart.bar'), 'no stale operator at completion');
    const image = receipt.querySelector('.canvas-result-chart');
    await wait('static bar chart', () => visible(image) && image.complete && image.naturalWidth === 850);
    check(image.src.startsWith('blob:') && image.alt.includes('北店: 6'), 'chart from this verified output');
    check(image.alt.includes('金额 均值 · 按 门店 分组 · 独立刻度 0 至 6'), 'frozen metric and range');
    receipt.querySelector('[data-output="chart"]').click();
    const view = c('output-view');
    const legend = view.querySelector('.canvas-chart-legend li');
    check(view.querySelector('.canvas-metric')?.textContent === '金额 均值 · 按 门店 分组 · 独立刻度 0 至 6',
      'metric remains visible at full size');
    check(visible(legend) && legend.textContent === '北店: 6' &&
      view.querySelector('pre').textContent === JSON.parse(c('outputs').textContent).chart,
      'readable group legend leaves the original SVG untouched');
    press('close-review');
    const source = c('outputs').closest('details');
    source.querySelector('summary').click();
    check(visible(c('outputs')), 'exact export available behind chart');
    const steps = Array.from(c('steps').querySelectorAll('[data-step]'), item => ({
      id:item.dataset.step, outputs:JSON.parse(item.querySelector('pre').textContent)
    }));
    return {run:receipt.dataset.run, content:c('outputs').textContent, steps};
  }
  await wait('job completed while folded', () => receipt.dataset.state === 'succeeded' && !visible(receipt));
  check(calls('submit').length === 1 && !c('job-count').textContent.includes('待完成'), 'no duplicate, count refreshed');
  press('toggle-queue');
  check(visible(receipt) && c('toggle-queue').getAttribute('aria-expanded') === 'true', 'restore receipt');
  const first = await readReceipt();
  await observe({lease:'first', first});
  press('rerun');
  await wait('review the same frozen plan', preview);
  check(dialog.textContent.includes(capsule) && !c('target') && !q('#run-target') &&
    calls('submit').length === 1, 'explicit confirmation for rerun');
  press('confirm-submit');
  const second = await readReceipt(first.run);
  check(routes.every(route => route === '#/canvas'), 'stay on canvas');

  // The saved revision restores the wiring, never the previous tab's raw input.
  const frame = document.querySelector('iframe');
  const reopened = selector => frame.contentDocument?.querySelector(selector);
  win.location.reload();
  await wait('reload Studio', () => frame.contentDocument !== doc &&
    visible(reopened('#canvas-palette [data-operator="table.group"]')));
  reopened('#canvas-open').click();
  const load = () => reopened('[data-canvas-graph-load="' + saved + '"]');
  await wait('saved revision after reload', () => visible(load()));
  load().click();
  await wait('open exact revision', () => reopened('#canvas-revision').textContent.trim() === saved &&
    visible(reopened('#canvas-check')));
  reopened('.workflow-node[data-node="input.source1"]').click();
  check(reopened('#canvas-inspector [data-server-path]').value.endsWith('.csv') &&
    !reopened('#canvas-build').disabled && reopened('#canvas-submit').disabled, 'restore the account binding only');
  reopened('#canvas-check').click();
  await wait('input review', () => reopened('#canvas-review-dialog').open);
  check(!reopened('#canvas-confirm-build').disabled && reopened('#canvas-review-dialog').textContent.includes('source1'),
    'recheck saved file before building');
  await observe({second, trace});
"""


TWO_METRICS = SETUP.replace(json.dumps(CSV), json.dumps("门店,金额,差额\n北店,7,-5\n南店,2,3\n")) + CHART + r"""
  operator('table.group').click();
  dragInput('input.source1', 'n3', 'csv');
  edit(inspector('[data-param="group"]'), '门店');
  edit(inspector('[data-param="value"]'), '差额');
  operator('chart.bar').click();
  edit(inspector('[data-connection="groups"]'), 'n3.form');
  edit(inspector('[data-final="svg"]'), 'second');
""" + BUILD + r"""
  press('confirm-submit');
  await wait('two charts', () => receipt.dataset.state === 'succeeded' &&
    receipt.querySelectorAll('.canvas-result-chart').length === 2);
  const captions = {};
  for (const key of ['chart', 'second']) {
    const card = receipt.querySelector('[data-output="' + key + '"]');
    const label = card.querySelector('.canvas-metric');
    check(visible(label) && label.scrollHeight <= label.clientHeight + 1, 'complete caption ' + key);
    captions[key] = label.textContent;
    card.click();
    check(c('output-view').querySelector('.canvas-metric').textContent === captions[key], 'same metric at full size');
    press('close-review');
  }
  await observe({captions, saved, capsule});
"""


@pytest.mark.parametrize('live_studio', [TWO_METRICS], indirect=True, ids=['two-metrics'])
def test_chart_captions_follow_their_own_frozen_group_inputs(runtime, live_studio, record_property):
    result = live_studio[0].get(timeout=45)
    assert result.get('captions') == {
        'chart': '金额 均值 · 按 门店 分组 · 独立刻度 0 至 7',
        'second': '差额 均值 · 按 门店 分组 · 独立刻度 -5 至 3',
    }, result
    record_property('chart_captions', json.dumps(result, ensure_ascii=False))


FAILURE_GRAPH = SETUP + r"""
  operator('table.group').click();
  dragInput('input.source1', 'n2', 'csv');
  edit(inspector('[data-param="group"]'), '门店');
  edit(inspector('[data-param="value"]'), '不存在');
  check(!inspector('[data-final]'), 'failed reader has no file aliases');
""" + BUILD


INVALID_POINT = FAILURE_GRAPH + r"""
  const original = win.fetch;
  let rejected = false;
  win.fetch = async (url, init) => {
    const reply = await original(url, init);
    if (url !== '/api/execute' || JSON.parse(init.body).command !== 'analysis.result' || rejected) return reply;
    const payload = await reply.json();
    check(payload.result.record.checkpoint.completed === 1, 'verified source exists');
    payload.result.record.error.code = 'environment_failed';
    rejected = true;
    return win.Response.json(payload);
  };
  press('confirm-submit');
  await wait('inconsistent checkpoint rejected', () => rejected && visible(c('refresh')) &&
    receipt.querySelector('.error-text'));
  check(!c('resume') && !c('steps') && !c('outputs'), 'no reuse or partial results from a mismatched receipt');
  press('refresh');
  await wait('authentic checkpoint restored', () => visible(c('resume')));
  await observe({submits:calls('submit').length, queries:calls('result').length});
"""


@pytest.mark.parametrize('live_studio', [INVALID_POINT], indirect=True, ids=['unexpected-checkpoint'])
def test_canvas_rejects_checkpoint_on_ineligible_failure(runtime, live_studio):
    assert live_studio[0].get(timeout=40) == {'submits': 1, 'queries': 2}


FAILURE = FAILURE_GRAPH + r"""
  press('confirm-submit');
  await wait('verified failure', () => receipt.dataset.state === 'failed' && visible(c('rerun')));
  press('toggle-queue');
  check(visible(c('job-failures')) && c('job-failures').innerText.includes('1') && !visible(receipt), 'failed count');
  press('toggle-queue');
  const steps = Array.from(c('steps').querySelectorAll('[data-step]'), detail => ({
    id:detail.dataset.step, outputs:JSON.parse(detail.querySelector('pre').textContent)
  }));
  check(!q('.canvas-run-head').innerText.includes('table.group') && !c('outputs'),
    'no current operator or final result after failure');
  await observe({steps, reason:receipt.querySelector('.error-text').textContent, capsule, saved,
    run:receipt.dataset.run, done:c('progress').value, total:c('progress').max, trace});
"""


RESUME = SETUP + CHART + BUILD + r"""
  await observe({lease:'ready', capsule, saved});
  press('confirm-submit');
  await wait('verified checkpoint', () => receipt.dataset.state === 'failed' && visible(c('resume')));
  const source = receipt.dataset.run;
  await observe({lease:'failed', source});
  press('resume');
  await wait('explicit resume preview', () => preview() && c('resume-plan')?.textContent.includes(source));
  check(!c('target') && !q('#run-target') &&
    calls('submit').length === 1 && !c('outputs'), 'review bound checkpoint without starting');
  press('close-review');
  press('resume');
  await wait('review again', preview);
  press('confirm-submit');
  await wait('resumed', () => receipt.dataset.run !== source && visible(c('rerun')) && c('outputs'));
  const resumed = receipt.dataset.run;
  check(!c('resume') && c('run-source')?.textContent.includes(source) &&
    c('steps').querySelector('[data-step="n1"][data-reused="true"]') &&
    c('steps').querySelector('[data-step="n2"][data-reused="false"]'), 'distinguish reused and executed');
  q('[data-run="' + source + '"].canvas-job').click();
  await wait('prior failure', () => visible(c('resume')) && !c('outputs'));
  press('rerun');
  await wait('full rerun confirmation', preview);
  check(!c('resume-plan') && !c('target'), 'full replay is independent');
  press('confirm-submit');
  await wait('verified full replay', () => visible(c('rerun')) && c('outputs') &&
    ![source,resumed].includes(receipt.dataset.run));
  check(!c('run-source') && !c('steps').querySelector('[data-reused="true"]') &&
    c('job-list').querySelectorAll('.canvas-job').length === 3, 'three records with independent outputs');
  await observe({resumed, full:receipt.dataset.run, requests:calls('submit').map(row => row.args)});
"""


@pytest.mark.parametrize('live_studio', [RESUME], indirect=True)
def test_canvas_explicit_resume_and_fresh_rerun(runtime, live_studio, tmp_path, monkeypatch, record_property):
    seen, proceed, _, _ = live_studio
    ready = seen.get(timeout=40)
    assert ready.get('lease') == 'ready', ready
    plan, = (tmp_path / 'data/analysis').glob('*/capsules/*/plan.json')
    original = plan.read_bytes()
    calls = []
    execute = interpreter._run

    def fail_once(env, operator, inputs, params):
        calls.append(operator[0]['operator_id'])
        if len(calls) == 2:
            raise ValueError('controlled second step failure')
        return execute(env, operator, inputs, params)

    monkeypatch.setattr(interpreter, '_run', fail_once)
    proceed.set()
    failure = seen.get(timeout=35)
    assert failure.get('lease') == 'failed', failure
    runs = plan.parent / 'runs'
    parent = runs / (failure['source'] + '.json')
    before = parent.read_bytes()
    proceed.set()
    outcome = seen.get(timeout=40)
    assert 'full' in outcome, outcome
    assert calls == ['table.group', 'chart.bar', 'chart.bar', 'table.group', 'chart.bar']
    first, retry, replay = outcome['requests']
    assert 'resume_from' not in first and 'resume_from' not in replay and retry['resume_from'] == parent.stem
    assert {a['capsule'] for a in outcome['requests']} == {ready['capsule']}
    assert len({a['request_id'] for a in outcome['requests']}) == 3
    resumed, full = [json.loads((runs / (outcome[k] + '.json')).read_bytes())['record']
                     for k in ('resumed', 'full')]
    assert resumed['resume_from'] == parent.stem and resumed['reused_steps'] == 1 and 'resume_from' not in full
    assert resumed['steps'] == full['steps'] and resumed['result_sha256'] == full['result_sha256']
    assert parent.read_bytes() == before and plan.read_bytes() == original
    record_property('canvas_resume', json.dumps(dict(**outcome, source=parent.stem, calls=calls,
                    result=full['result_sha256'], plan_sha256=hashlib.sha256(original).hexdigest())))


def _terminal_receipts(trace, capsule, expected):
    # An expanded queue refresh can finish before the next per-run status poll.
    seen = {}
    for call in trace:
        if call['command'] == 'analysis.status':
            assert call['args']['run'] in expected
        for receipt in call.get('receipts', []):
            run = receipt['run_id']
            assert run in expected and receipt['capsule_id'] == capsule
            if call['command'] == 'analysis.status':
                assert call['args']['run'] == run
            if receipt['state'] in ('succeeded', 'failed', 'cancelled'):
                assert receipt['state'] == expected[run]
                seen[run] = receipt['state']
    assert seen == expected


def _digest(value):
    data = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode()
    return hashlib.sha256(data).hexdigest()


@pytest.mark.parametrize('live_studio', [FAILURE], indirect=True, ids=['failed'])
def test_canvas_failed_run_shows_verified_prefix(runtime, live_studio, tmp_path, record_property):
    seen = live_studio[0].get(timeout=40)
    assert 'steps' in seen, seen
    path, = (tmp_path / 'data/analysis').glob('*/capsules/*/runs/*.json')
    record = json.loads(path.read_bytes())['record']
    assert record['status'] == 'failed' and record['error']['code'] == 'step_failed'
    assert (record['run_id'], record['capsule_id'], record['revision']) == (
        seen['run'], seen['capsule'], seen['saved'])
    first, failed = record['steps']
    assert first['status'] == 'succeeded' and failed['status'] == 'failed'
    assert (seen['done'], seen['total']) == (1, 2)
    assert seen['steps'] == [{'id': 'n1', 'outputs': first['outputs']}]
    assert failed['id'] in seen['reason'] and record['error']['message'] in seen['reason']
    assert not any(row['command'] == 'analysis.export' for row in seen['trace'])
    assert [row['args'] for row in seen['trace'] if row['command'] == 'analysis.result'] == [
        {'capsule': seen['capsule'], 'run': seen['run'], 'include_failed': True}]
    record_property('failed_receipt', json.dumps({k: v for k, v in seen.items() if k != 'trace'}))


@pytest.mark.parametrize('live_studio', [DRIVER], indirect=True, ids=['local'])
def test_canvas_check_build_submit_progress_and_rerun(runtime, live_studio, tmp_path, monkeypatch, record_property):
    observed, resume, _, _ = live_studio
    frozen = observed.get(timeout=40)
    assert frozen.get('lease') == 'frozen', frozen
    capsule, revision = frozen['capsule'], frozen['saved']
    path, = (tmp_path / 'data/analysis').glob('*/capsules/*/plan.json')
    original = path.read_bytes()
    plan = json.loads(original)
    assert path.parent.name == capsule == plan['capsule_id'] == 'cap_' + _digest(plan['manifest'])
    assert plan['manifest']['graph.json'] == revision
    graph = json.loads(plan['files']['graph.json'])
    assert frozen['graph'] == graph
    assert {item['path']: item['sha256'] for item in frozen['files']} == plan['manifest']
    assert _digest(graph) == revision and graph['graph_id'] == 'store_sales'
    assert graph['outputs'] == {'chart': 'n2.svg'}
    assert [node['inputs'] for node in graph['nodes']] == [{'csv': 'input.source1'}, {'groups': 'n1.form'}]
    assert [value for key, value in plan['files'].items() if key.startswith('inputs/')] == [CSV]
    runs = path.parent / 'runs'
    assert not list(runs.glob('*.json'))

    # Hold the real second step until the browser has polled its checkpoint.
    execute = interpreter._run
    release, attempted = threading.Event(), []

    def pause_chart(env, operator, inputs, params):
        attempted.append(operator[0]['operator_id'])
        if len(attempted) == 2:
            assert release.wait(30)
        return execute(env, operator, inputs, params)

    monkeypatch.setattr(interpreter, '_run', pause_chart)
    try:
        resume.set()
        live = observed.get(timeout=35)
        assert live.get('lease') == 'running', live
        assert (live['completed'], live['total']) == (1, 2)
        assert attempted == ['table.group', 'chart.bar'] and not list(runs.glob('*.json'))
    finally:
        release.set()
        resume.set()
    completed = observed.get(timeout=35)
    assert completed.get('lease') == 'first', completed
    first = completed['first']
    assert first['run'] == live['run']
    first_path, = runs.glob('*.json')
    first_bytes = first_path.read_bytes()
    assert first_path.stem == first['run'] and path.read_bytes() == original
    resume.set()
    done = observed.get(timeout=35)
    assert 'second' in done, done
    second = done['second']
    assert first['run'] != second['run'] and attempted == ['table.group', 'chart.bar'] * 2
    assert path.read_bytes() == original and first_path.read_bytes() == first_bytes
    assert not list((path.parents[2] / 'cache').iterdir())
    assert {p.stem for p in runs.glob('*.json')} == {first['run'], second['run']}
    for row in (first, second):
        record = json.loads((runs / (row['run'] + '.json')).read_bytes())['record']
        assert record['capsule_id'] == capsule and record['revision'] == revision and record['run_id'] == row['run']
        assert record['status'] == 'succeeded' and 'resume_from' not in record and 'reused_steps' not in record
        assert hashlib.sha256(row['content'].encode()).hexdigest() == record['result_sha256']
        assert json.loads(row['content']) == record['result']
        for displayed, step, node in zip(row['steps'], record['steps'], graph['nodes'], strict=True):
            assert displayed == {'id': node['id'], 'outputs': step['outputs']}
            assert step['id'] == node['id'] and step['operator'] == node['operator']
            assert step['status'] == 'succeeded'
            for port, value in step['outputs'].items():
                assert _digest(value) == step['port_sha256'][port]
            if step['id'] == 'n1':
                assert step['outputs'].keys() == {'groups'} and step['port_sha256'].keys() == {'groups', 'form'}
            else:
                assert _digest(step['outputs']) == step['outputs_sha256']
    assert first['content'] == second['content'] and first['steps'] == second['steps']
    outputs = json.loads(first['content'])
    assert outputs.keys() == {'chart'}
    assert first['steps'][0]['outputs']['groups'] == [{'group': '北店', 'count': 2, 'sum': 12, 'mean': 6}]
    assert '北店: 6' in ElementTree.fromstring(outputs['chart']).itertext()

    def calls(verb):
        return [row['args'] for row in done['trace'] if row['command'] == 'analysis.' + verb]

    assert len(calls('save')) == 1 and calls('check') == [{'revision': revision}]
    build, = calls('build-files')
    assert not calls('build') and build['revision'] == revision and build['files'] == {} and len(build['binding_sha256']) == 64
    assert calls('preview') == [{'capsule': capsule, 'expanded': True}] * 2
    submit = calls('submit')
    assert len(submit) == 2 and len({args['request_id'] for args in submit}) == 2
    assert all(args['capsule'] == capsule and set(args) == {'capsule', 'request_id'} for args in submit)
    assert not calls('run') and not calls('group')
    assert first['run'] in {args['run'] for args in calls('status')}
    _terminal_receipts(done['trace'], capsule, {first['run']: 'succeeded', second['run']: 'succeeded'})
    assert calls('result') == [{'capsule': capsule, 'run': row['run']} for row in (first, second)]
    assert not calls('export')
    record_property('canvas_local_runs', json.dumps({
        'capsule': capsule, 'revision': revision, 'runs': [first['run'], second['run']],
        'progress': live, 'commands': [row['command'] for row in done['trace']],
    }))
