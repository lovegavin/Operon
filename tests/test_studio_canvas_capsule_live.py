"""Single-canvas execution under docs/protocol/{graph,capsule,capsule-run}.md."""

import hashlib
import json
import threading
from xml.etree import ElementTree

import pytest

from operon.capsules import interpreter
from test_studio_analysis_live import live_studio, studio_chrome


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
  win.fetch = (url, init) => {
    if (url === '/api/execute') {
      const {command, args} = JSON.parse(init.body);
      if (command.startsWith('analysis.')) trace.push({command, args});
    }
    return send.call(win, url, init);
  };
  const calls = verb => trace.filter(row => row.command === 'analysis.' + verb);
  await wait('canvas after login', () => !page.hidden && visible(operator('table.group')));
  edit(c('graph-id'), 'store_sales');
  c('palette').querySelector('[data-add-input]').click();
  edit(inspector('[data-input-text]'), csv);
  operator('table.group').click();
  edit(inspector('[data-connection="csv"]'), 'input.csv1');
  edit(inspector('[data-param="group"]'), '门店');
  edit(inspector('[data-param="value"]'), '金额');
  edit(inspector('[data-final="groups"]'), 'sales');
"""
CHART = r"""
  operator('chart.bar').click();
  edit(inspector('[data-connection="groups"]'), 'n1.groups');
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
  const subtitle = q('.workflow-node[data-node="n1"] .node-copy p');
  check(subtitle?.title === subtitle?.textContent && subtitle.title.includes('n1 · tables@1.0.2') &&
    subtitle.title.endsWith('参数 2') && subtitle.scrollWidth <= subtitle.clientWidth,
    'full library and parameter count fits node; hover exposes exact text');
  const sections = Array.from(dialog.querySelectorAll('pre'), el => JSON.parse(el.textContent));
  const graph = sections.find(section => section.graph_id === 'store_sales');
  const files = sections.find(section => Array.isArray(section) && section.some(file => file.path === 'graph.json'));
  await observe({lease:'frozen', saved, capsule, graph, files});
  check(c('target').value === 'local', 'default local root');
  press('confirm-submit');
  const progress = () => c('progress');
  await wait('second operator on this root', () => visible(progress()) && progress().value === 1 &&
    progress().max === 2 && receipt.innerText.includes('chart.bar'));
  check(!visible(c('outputs')) && calls('submit').length === 1, 'no partial result or resubmission');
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
    receipt.querySelector('[data-output="chart"]').click();
    const view = c('output-view');
    const legend = view.querySelector('.canvas-chart-legend li');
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
  const first = await readReceipt();
  await observe({lease:'first', first});
  press('rerun');
  await wait('review the same frozen plan', preview);
  check(dialog.textContent.includes(capsule) && c('target').value === 'local' &&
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
  reopened('.workflow-node[data-node="input.csv1"]').click();
  check(reopened('#canvas-inspector [data-input-text]').value === '' &&
    reopened('#canvas-build').disabled && reopened('#canvas-submit').disabled, 'reselect raw input');
  reopened('#canvas-check').click();
  await wait('missing input review', () => reopened('#canvas-review-dialog').open);
  check(reopened('#canvas-confirm-build').disabled && reopened('#canvas-review-dialog').textContent.includes('csv1'),
    'identify missing file before building');
  await observe({second, trace});
"""


FAILURE = SETUP + r"""
  operator('table.group').click();
  edit(inspector('[data-connection="csv"]'), 'input.csv1');
  edit(inspector('[data-param="group"]'), '门店');
  edit(inspector('[data-param="value"]'), '不存在');
  edit(inspector('[data-final="groups"]'), 'invalid');
""" + BUILD + r"""
  press('confirm-submit');
  await wait('verified failure', () => receipt.dataset.state === 'failed' && visible(c('rerun')));
  const steps = Array.from(c('steps').querySelectorAll('[data-step]'), detail => ({
    id:detail.dataset.step, outputs:JSON.parse(detail.querySelector('pre').textContent)
  }));
  check(!q('.canvas-run-head').innerText.includes('table.group') && !c('outputs'),
    'no current operator or final result after failure');
  await observe({steps, reason:receipt.querySelector('.error-text').textContent, capsule, saved,
    run:receipt.dataset.run, done:c('progress').value, total:c('progress').max, trace});
"""


def _digest(value):
    data = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode()
    return hashlib.sha256(data).hexdigest()


@pytest.mark.parametrize('live_studio', [FAILURE], indirect=True, ids=['failed'])
def test_canvas_failed_run_shows_verified_prefix(live_studio, tmp_path, record_property):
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
def test_canvas_check_build_submit_progress_and_rerun(live_studio, tmp_path, monkeypatch, record_property):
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
    assert graph['outputs'] == {'sales': 'n1.groups', 'chart': 'n2.svg'}
    assert [node['inputs'] for node in graph['nodes']] == [{'csv': 'input.csv1'}, {'groups': 'n1.groups'}]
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
            assert step['status'] == 'succeeded' and _digest(step['outputs']) == step['outputs_sha256']
    assert first['content'] == second['content'] and first['steps'] == second['steps']
    outputs = json.loads(first['content'])
    assert outputs['sales'] == [{'group': '北店', 'count': 2, 'sum': 12, 'mean': 6}]
    assert '北店: 6' in ElementTree.fromstring(outputs['chart']).itertext()

    def calls(verb):
        return [row['args'] for row in done['trace'] if row['command'] == 'analysis.' + verb]

    assert len(calls('save')) == 1 and calls('check') == [{'revision': revision}]
    build, = calls('build')
    assert build['revision'] == revision and json.loads(build['inputs']) == {'csv1': CSV}
    assert calls('preview') == [{'capsule': capsule, 'expanded': True}] * 2
    submit = calls('submit')
    assert len(submit) == 2 and len({args['request_id'] for args in submit}) == 2
    assert all(args['capsule'] == capsule and set(args) == {'capsule', 'request_id'} for args in submit)
    assert not calls('run') and not calls('group')
    assert {args['run'] for args in calls('status')} == {first['run'], second['run']}
    assert calls('result') == [{'capsule': capsule, 'run': row['run']} for row in (first, second)]
    assert calls('export') == [dict(args, format='json') for args in calls('result')]
    record_property('canvas_local_runs', json.dumps({
        'capsule': capsule, 'revision': revision, 'runs': [first['run'], second['run']],
        'progress': live, 'commands': [row['command'] for row in done['trace']],
    }))
