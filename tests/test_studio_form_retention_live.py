"""Exercise per-run audit selection and frozen port values under docs/protocol/capsule-run.md."""

from hashlib import sha256
import json
import os

import pytest
from historical_capsule import historical_plan

from operonsi.analysis import _encode
from operonsi.capsules import exchange, interpreter
from test_studio_analysis_live import live_studio, studio_chrome
from test_studio_canvas_validation_live import DRIVER
from test_studio_delegate_live import receiver
from test_studio_operator_catalog_live import official_library, tables


FORM_GRAPH = DRIVER + r"""
  const choose = key => q('#canvas-sources [data-source="' + key + '"]').click();
  const counts = (inputs, outputs) => check(
    control('.form-counts')?.innerText.match(/\d+/g)?.join() === [inputs,outputs].join(), 'visible Form counts');
  choose('reader');
  op('operonsi-seed.read_table').click();
  enterText('text', '001,1\n1,\n００１,5\n');
  counts(0,1);
  check(!output('form'), 'a Form cannot be named as a file');
  edit(port('text'), 'input.source1', 'change');
  edit(param('format'), 'csv_no_header');
  edit(param('column_names'), 'id,x');
  edit(param('columns'), 'x');
  edit(param('info_columns'), 'id');
  choose('compute');
  op('operonsi-seed.impute').click();
  counts(1,1);
  check(!output('form') && !output('summary') && !node('n2').querySelector('[data-port="summary"]'),
    'only Forms have connectors');
  edit(port('form'), 'n1.form', 'change');
  edit(param('method'), 'mean');
  edit(param('dim'), 'feature');
  choose('writer');
  op('operonsi-seed.to_csv').click();
  counts(1,0);
  check(!node('n3').querySelector('[data-port="csv"]') && output('csv')?.placeholder === 'n3.csv' &&
    Array.from(port('form').options, o => o.value).filter(Boolean).sort().join() === 'n1.form,n2.form',
    'only Form sources, CSV file has a default identifier');
  edit(port('form'), 'n2.form', 'change');
  edit(output('csv'), 'table');
  const saved = await saveGraph();
  await perform('build');
  const capsule = c('result').textContent.trim();
  const retain = () => c('retain-forms');
  const ready = () => enabled(c('confirm-submit')) && enabled(retain());
  const done = () => !c('review-dialog').open && enabled(c('rerun')) && c('outputs')?.textContent;
  const take = () => {
    const steps = [...c('steps').querySelectorAll('[data-step]')].map(el => {
      el.open = true;
      const ports = [...el.querySelectorAll('[data-port]')].map(row => {
        const hash = row.querySelector('code').textContent;
        check(hash.startsWith('SHA-256 ') && row.getClientRects().length, 'visible digest');
        const kept = row.dataset.retained === 'true';
        check(kept !== /未保留|not retained/.test(row.innerText), 'retention label');
        return {name:row.dataset.port,kept,sha:hash.slice(8)};
      });
      const raw = el.querySelector('pre');
      const values = JSON.parse(raw.textContent);
      check(!!raw.getClientRects().length === !!Object.keys(values).length, 'show retained values only');
      return {id:el.dataset.step, ports, values};
    });
    return {run:c('receipt').dataset.run, audit:c('run-retention').dataset.audit === 'true', steps,
      result:JSON.parse(c('outputs').textContent)};
  };
  await wait('first preview', ready);
  check(!retain().checked && !retain().disabled, 'audit is opt-in');
  const hint = c('retention-note').innerText;
  check(/仅本次|This run only/.test(hint) && /额外占用空间|extra space/.test(hint) &&
    /从头复算|from the start/.test(hint) && /中间值|intermediate/.test(hint), 'audit cost and cleanup');
"""


TWO_RUNS = FORM_GRAPH + r"""
  const read = win.fetch, submissions = [];
  let missing = false;
  win.fetch = async (url, init) => {
    const reply = await read(url, init);
    if (url !== '/api/execute') return reply;
    const {command,args} = JSON.parse(init.body);
    if (command === 'analysis.submit') submissions.push(args);
    if (command === 'analysis.result' && submissions.length === 2 && !missing) {
      const body = await reply.clone().json();
      if (body.result?.retain_forms) {
        missing = true;
        delete body.result.steps[0].outputs.form;
        return win.Response.json(body);
      }
    }
    return reply;
  };
  retain().click();
  retain().click();
  c('confirm-submit').click();
  await wait('ordinary run', done);
  const first = take();
  check(!first.audit && !Object.hasOwn(submissions[0],'retain_forms'), 'default omitted');
  check(!first.steps[0].values.form && first.steps[1].values.summary.n_imputed === 1,
    'intermediate discarded, summary available');
  const openFinal = q('#canvas-steps [data-step="n3"] button');
  check(enabled(openFinal), 'final value linked from its port');
  openFinal.click();
  const shown = c('output-view').querySelector('pre').textContent;
  c('close-review').click();
  await observe({lease:'compact',first,shown});
  c('rerun').click();
  await wait('fresh confirmation', ready);
  check(!retain().checked && !c('resume-plan'), 'fresh execution');
  retain().click();
  c('confirm-submit').click();
  await wait('incomplete audit refused', () => missing && enabled(c('refresh')) &&
    c('receipt').querySelector('.error-text') && !c('steps') && !c('outputs'));
  const pending = c('receipt').dataset.run;
  c('refresh').click();
  await wait('verified audit', done);
  const second = take();
  check(second.audit && second.run === pending && pending !== first.run && submissions.length === 2 &&
    submissions[1].retain_forms === true && !submissions[1].resume_from, 'same request, fresh audit');
  c('rerun').click();
  await wait('third preview', ready);
  check(!retain().checked, 'audit does not persist');
  c('close-review').click();
  q('#canvas-job-list [data-run="' + first.run + '"]').click();
  await wait('original compact record', () => c('receipt').dataset.run === first.run && done());
  await observe({saved,capsule,second,original:take(),missing,submissions});
"""


def _verify_display(view, record):
    assert view['run'] == record['run_id'] and view['result'] == record['result']
    assert view['audit'] is record.get('retain_forms', False)
    assert record['file_sha256'] == {key: sha256(text.encode()).hexdigest() for key, text in record['result'].items()}
    for shown, step in zip(view['steps'], record['steps'], strict=True):
        assert shown['id'] == step['id'] and shown['values'] == step['outputs']
        assert {p['name']: p['sha'] for p in shown['ports']} == step['port_sha256']
        expected = set(step['outputs'])
        if step['id'] == 'n3':
            expected.add('csv')
        assert {p['name'] for p in shown['ports'] if p['kept']} == expected


@pytest.mark.parametrize('live_studio', [TWO_RUNS], indirect=True, ids=['normal-then-audit'])
def test_canvas_retention_is_scoped_and_preserves_original(official_library, live_studio, tmp_path, record_property):
    observations, proceed, _, _ = live_studio
    compact = observations.get(timeout=60)
    assert compact.get('lease') == 'compact', compact
    first = compact['first']
    path, = (tmp_path / 'data/analysis').glob('*/capsules/*/runs/*.json')
    raw = path.read_bytes()
    a = json.loads(raw)['record']
    _verify_display(first, a)
    assert compact['shown'] == a['result']['table'] and 'retain_forms' not in a
    assert not any('form' in step['outputs'] for step in a['steps'])
    assert a['steps'][1]['outputs']['summary']['n_imputed'] == 1
    assert [line.split(',')[-1] for line in a['result']['table'].splitlines()] == ['id', '001', '1', '００１']
    proceed.set()
    seen = observations.get(timeout=60)
    assert seen.get('missing') and seen['original'] == first, seen
    b = json.loads(path.with_name(seen['second']['run'] + '.json').read_bytes())['record']
    _verify_display(seen['second'], b)
    assert b['retain_forms'] and 'resume_from' not in b and path.read_bytes() == raw
    assert len(list(path.parent.glob('*.json'))) == len(seen['submissions']) == 2
    assert b['capsule_id'] == a['capsule_id'] == seen['capsule'] and b['revision'] == a['revision'] == seen['saved']
    assert a['result'] == b['result'] and a['result_sha256'] == b['result_sha256']
    assert b['steps'][0]['outputs']['form']['data'] == [[1], [None], [5]]
    assert b['steps'][1]['outputs']['form']['data'] == [[1], [3], [5]]
    for normal, audit in zip(a['steps'], b['steps'], strict=True):
        assert normal['outputs_sha256'] == audit['outputs_sha256'] == sha256(_encode(audit['outputs'])).hexdigest()
        hashes = {port: sha256(_encode(value)).hexdigest() for port, value in audit['outputs'].items()}
        assert normal['port_sha256'] == audit['port_sha256'] == hashes
    record_property('studio_form_retention', json.dumps(dict(
        acceptance=False, capsule=a['capsule_id'], revision=a['revision'], normal=first['run'], audit=b['run_id'],
        result=a['result_sha256'], hashes=[s['port_sha256'] for s in b['steps']], requests=seen['submissions'],
        original_unchanged=sha256(raw).hexdigest(), incomplete_audit_refused=seen['missing'])))


INTERRUPTED = FORM_GRAPH.replace("edit(output('csv'), 'table');", "check(!output('csv').value, 'no alias');") + r"""
  const read = win.fetch, submissions = [];
  win.fetch = (url, init) => {
    if (url === '/api/execute') {
      const {command,args} = JSON.parse(init.body);
      if (command === 'analysis.submit') submissions.push(args);
    }
    return read(url, init);
  };
  await observe({lease:'ready'});
  c('confirm-submit').click();
  await wait('writer interrupted', () => enabled(c('resume')) && enabled(c('rerun')));
  const source = c('receipt').dataset.run;
  c('resume').click();
  await wait('checkpoint confirmation', ready);
  retain().click();
  const note = c('review-note').textContent;
  check(c('confirm-submit').disabled && /从头复算|from the start/.test(note), 'partial audit blocked');
  retain().click();
  check(ready() && submissions.length === 1, 'the ordinary checkpoint remains usable');
  c('close-review').click();
  c('rerun').click();
  await wait('choose full audit', ready);
  check(!retain().checked && !c('resume-plan'), 'rerun with original inputs');
  retain().click();
  c('confirm-submit').click();
  await wait('successful full audit', done);
  const audit = take();
  q('#canvas-output-cards [data-output="n3.csv"]').click();
  const link = () => q('#canvas-downloads a[download="result.csv"]');
  await wait('unnamed file download', () => enabled(link()));
  const csv = await (await fetch(link().href)).text();
  await observe({source,submissions,note,audit,csv});
"""


@pytest.mark.parametrize('live_studio', [INTERRUPTED], indirect=True, ids=['partial-checkpoint'])
def test_incomplete_checkpoint_cannot_silently_start_an_audit(
        official_library, live_studio, tmp_path, monkeypatch, record_property):
    events, proceed, _, _ = live_studio
    assert events.get(timeout=45) == {'lease': 'ready'}
    execute, calls = interpreter._run, []

    def stop_writer(env, operator, *args, **kwargs):
        calls.append(operator[0]['operator_id'])
        if len(calls) == 3:
            raise ValueError('controlled writer interruption')
        return execute(env, operator, *args, **kwargs)

    monkeypatch.setattr(interpreter, '_run', stop_writer)
    proceed.set()
    seen = events.get(timeout=60)
    assert 'audit' in seen, seen
    expected = ['operonsi-seed.' + name for name in ('read_table', 'impute', 'to_csv')]
    assert calls == expected * 2
    normal, audit = seen['submissions']
    assert 'retain_forms' not in normal and audit['retain_forms'] and 'resume_from' not in audit
    path, = (tmp_path / 'data/analysis').glob('*/capsules/*/runs')
    records = {p.stem: json.loads(p.read_bytes())['record'] for p in path.glob('*.json')}
    assert len(records) == 2
    failed = records[seen['source']]
    assert failed['status'] == 'failed' and 'result' not in failed
    assert 'form' not in failed['steps'][0]['outputs'] and 'form' in failed['steps'][1]['outputs']
    repeated = records[seen['audit']['run']]
    assert 'resume_from' not in repeated and repeated['retain_forms'] and repeated['status'] == 'succeeded'
    _verify_display(seen['audit'], repeated)
    assert repeated['result'] == {'n3.csv': seen['csv']}
    record_property('studio_audit_checkpoint', json.dumps(dict(
        acceptance=False, executed=calls, requests=seen['submissions'], message=seen['note'],
        source=seen['source'], audit=repeated['run_id'], result=repeated['result_sha256'])))


LOG_ONLY = r"""
  const rows = large ? original + Array.from({length:1200}, (_,i) => '门店' + i + ',1\n').join('') : original;
  function openLog(element) {
    const details = element.closest('details'), summary = details.querySelector('summary');
    check(enabled(summary) && details.open === !large && (element.textContent.length > 65536) === large,
      'keep the full large log collapsed initially');
    if (large) summary.click();
    check(details.open && element.getClientRects().length, 'show complete log on demand');
  }
  op('table.group').click();
  enterText('csv', rows);
  edit(param('group'), '门店');
  edit(param('value'), '金额');
  check(!output('groups') && !output('form') && !node('n1').querySelector('[data-port="groups"]') &&
    node('n1').querySelector('[data-port="form"]'), 'group log cannot be connected or named');
  const saved = await saveGraph();
  await perform('build');
  const capsule = c('result').textContent.trim();
  await wait('log only plan', () => enabled(c('confirm-submit')));
  check(/没有写出器|No writer/.test(c('review-dialog').innerText), 'no writer before execution');
  c('confirm-submit').click();
  await wait('log only run', () => enabled(c('rerun')) && c('log-json')?.textContent);
  check(enabled(c('run-retention')) && enabled(c('progress')) && enabled(c('steps')),
    'run mode, progress and steps are visible before opening the log');
  openLog(c('log-json'));
  const run = c('receipt').dataset.run, log = JSON.parse(c('log-json').textContent);
  check(c('log-json').getClientRects().length && !c('outputs') && !c('final-outputs') &&
    !c('output-cards') && enabled(q('#canvas-log-cards [data-source="n1.groups"]')) &&
    !q('#canvas-log-cards [data-source="n1.form"]'), 'show log without empty output file');
  c('export').click();
  const link = () => q('#canvas-downloads a[download="' + run + '.json"]');
  await wait('original log download', () => enabled(link()));
  const rawRecord = await (await fetch(link().href)).text();
  c('close-review').click();
  win.location.hash = '#/analysis';
  await wait('open analysis page', () => !q('#page-analysis').hidden && enabled(field('save')));
  input('capsule', capsule);
  input('run-id', run);
  await click('lookup');
  const detail = field('log-json');
  openLog(detail);
  check(detail.getClientRects().length && field('result').hidden && field('named').hidden &&
    !field('download-outputs').hasAttribute('href'), 'log without empty named output');
  await observe({saved,capsule,run,log,rawRecord,analysis:JSON.parse(detail.textContent)});
"""


@pytest.mark.parametrize('live_studio,large', [
    (DRIVER + '  const large = false;\n' + LOG_ONLY, False),
    (DRIVER + '  const large = true;\n' + LOG_ONLY, True),
], indirect=['live_studio'], ids=['log-only', 'large-log-only'])
def test_reader_without_writer_shows_log_and_preserves_record_bytes(
        tables, live_studio, tmp_path, record_property, large):
    seen = live_studio[0].get(timeout=60)
    assert 'log' in seen, seen
    path, = (tmp_path / 'data/analysis').glob('*/capsules/*/runs/*.json')
    original = path.read_bytes()
    record = json.loads(original)['record']
    assert seen['rawRecord'].encode('utf-8') == original
    assert seen['analysis'] == seen['log'] == record
    assert record['run_id'] == seen['run'] and record['revision'] == seen['saved']
    assert record['capsule_id'] == seen['capsule'] and record['result'] == {}
    assert record['result_sha256'] == sha256(b'{}').hexdigest() and record['file_sha256'] == {}
    step, = record['steps']
    assert step['port_sha256'].keys() == {'groups', 'form'}
    assert step['outputs'].keys() == {'groups'} and step['outputs']['groups'][0]['group'] == '旧店'
    assert len(step['outputs']['groups']) == (1201 if large else 1)
    assert step['port_sha256']['groups'] == sha256(_encode(step['outputs']['groups'])).hexdigest()
    record_property('studio_log_only', json.dumps(dict(
        acceptance=False, run=seen['run'], revision=seen['saved'], capsule=seen['capsule'],
        files=record['result'], initially_collapsed=large, log_bytes=len(original), log_sha256=sha256(original).hexdigest(),
        ports=step['port_sha256'])))


GROUPED_AUDIT = r"""
  const viewed = async () => {
    const outcome = await result();
    check(field('download-groups').hidden && !field('download-groups').hasAttribute('href') &&
      field('download-chart').href && field('download-report').href && field('groups-log').innerText.includes('grouped.groups'),
      'two files and a group log');
    await click('load-steps');
    await wait('step detail', () => !field('step-detail').hidden);
    check(field('step-output').value === 'groups', 'show group log by default');
    const port = field('step-output'), log = JSON.parse(field('log-json').textContent);
    const groups = JSON.parse(field('step-value').textContent);
    port.value = 'form';
    port.dispatchEvent(new Event('change', {bubbles:true}));
    return {outcome,log,groups,form:field('step-value').textContent,digest:field('step-port-digest').textContent};
  };
  check(!field('retain-forms').checked, 'audit is off initially');
  await click('quick');
  const ordinary = await viewed();
  field('retain-forms').click();
  await click('run');
  await observe({ordinary,audit:await viewed()});
"""


@pytest.mark.parametrize('live_studio', [GROUPED_AUDIT], indirect=True, ids=['grouped-audit'])
def test_analysis_group_log_stays_separate_from_chart_and_report(tables, live_studio, tmp_path, record_property):
    seen = live_studio[0].get(timeout=60)
    assert 'audit' in seen, seen
    runs, = (tmp_path / 'data/analysis').glob('*/capsules/*/runs')
    records = {p.stem: json.loads(p.read_bytes())['record'] for p in runs.glob('*.json')}
    assert len(records) == 2
    for key in ('ordinary', 'audit'):
        shown = seen[key]
        outcome = shown['outcome']
        record = records[outcome['run']]
        assert shown['log'] == record and outcome['capsule'] == record['capsule_id']
        assert record.get('retain_forms', False) == (key == 'audit')
        assert record['result'] == dict(chart=outcome['chart'], report=outcome['report'])
        assert record['result_sha256'] == sha256(_encode(record['result'])).hexdigest()
        grouped = record['steps'][0]
        assert shown['groups'] == grouped['outputs']['groups']
        assert shown['digest'] == 'SHA-256 ' + grouped['port_sha256']['form']
        if key == 'audit':
            assert json.loads(shown['form']) == grouped['outputs']['form']
        else:
            assert 'form' not in grouped['outputs']
            assert '未保留' in shown['form'] or 'not retained' in shown['form']
    a, b = records.values()
    assert a['capsule_id'] == b['capsule_id'] and a['result_sha256'] == b['result_sha256']
    assert a['steps'][0]['port_sha256'] == b['steps'][0]['port_sha256']
    record_property('studio_group_log', json.dumps(dict(
        acceptance=False, capsule=a['capsule_id'], runs=sorted(records), result_sha256=a['result_sha256'],
        files=sorted(a['result']), grouped=a['steps'][0]['port_sha256'])))

GROUPED_FILES = DRIVER + r"""
  group();
  op('chart.bar').click();
  edit(port('groups'), 'n1.form', 'change');
  edit(output('svg'), '10');
  op('report.summary').click();
  edit(port('groups'), 'n1.form', 'change');
  edit(output('report'), '2');
  const saved = await saveGraph();
  await perform('build');
  const capsule = c('result').textContent.trim();
  await wait('grouped plan', () => enabled(c('confirm-submit')));
  const read = win.fetch, refused = [], requests = [];
  const faults = {
    downgraded(record) {
      delete record.file_sha256;
      for (const step of record.steps) delete step.port_sha256;
      record.steps[0].outputs.form = {};
    },
    absent(record) { delete record.file_sha256; },
    missing(record) { delete record.file_sha256['2']; },
    extra(record) { record.file_sha256.log = '0'.repeat(64); },
    port(record) { record.file_sha256['10'] = record.steps[1].port_sha256.svg; }
  };
  let damage;
  win.fetch = async (url, init) => {
    const reply = await read(url, init);
    if (url !== '/api/execute') return reply;
    const {command,args} = JSON.parse(init.body);
    if (command === 'analysis.submit') requests.push(args.request_id);
    if (command === 'analysis.result' && damage) {
      const body = await reply.json();
      faults[damage](body.result);
      refused.push({fault:damage,run:args.run});
      damage = null;
      return win.Response.json(body);
    }
    return reply;
  };
  for (const fault of Object.keys(faults)) {
    damage = fault;
    c(refused.length ? 'refresh' : 'confirm-submit').click();
    await wait('invalid file hash ' + fault, () => !damage && enabled(c('refresh')) &&
      c('receipt').querySelector('.error-text') && !c('steps') && !c('outputs') && !c('output-cards'));
  }
  c('refresh').click();
  const card = name => q('#canvas-output-cards [data-output="' + name + '"]');
  await wait('both files', () => enabled(card('2')) && enabled(card('10')));
  const run = c('receipt').dataset.run;
  check(!card('groups') && enabled(q('#canvas-log-cards [data-source="n1.groups"]')), 'groups in log only');
  const files = {}, hashes = {};
  for (const [name,filename] of [['10','result.svg'],['2','result.txt']]) {
    card(name).click();
    const link = () => q('#canvas-downloads a[download="' + filename + '"]');
    await wait('verified ' + filename, () => enabled(link()));
    files[name] = await (await win.fetch(link().href)).text();
    check(c('file-digest').getClientRects().length && c('file-digest').textContent.startsWith('SHA-256 '),
      'visible writer file digest');
    hashes[name] = c('file-digest').textContent.slice(8);
    c('close-review').click();
  }
  win.location.hash = '#/analysis';
  await wait('open analysis page', () => !q('#page-analysis').hidden && enabled(field('save')));
  input('capsule', capsule);
  input('run-id', run);
  await click('lookup');
  const display = await result();
  damage = 'port';
  await click('lookup');
  check(!damage && field('result').hidden && !field('download-chart').hasAttribute('href') &&
    !field('download-report').hasAttribute('href'), 'invalid grouped file hash clears former downloads');
  await click('lookup');
  check(JSON.stringify(await result()) === JSON.stringify(display), 'same grouped run after refresh');
  check(!field('download-groups').hasAttribute('href') && field('groups-log').innerText.includes('n1.groups'),
    'lookup with nonstandard writer aliases and node ID');
  await observe({run,capsule,saved,files,display,hashes,requests,refused});
"""


@pytest.mark.parametrize('live_studio', [GROUPED_FILES], indirect=True, ids=['aliases'])
def test_chart_and_report_download_preserves_original_alias_order(tables, live_studio, tmp_path, record_property):
    seen = live_studio[0].get(timeout=60)
    assert 'files' in seen, seen
    path, = (tmp_path / 'data/analysis').glob('*/capsules/*/runs/*.json')
    record = json.loads(path.read_bytes())['record']
    assert record['run_id'] == seen['run'] and record['capsule_id'] == seen['capsule']
    assert record['revision'] == seen['saved'] and record['result'] == seen['files']
    assert record['result'] == {'10': seen['display']['chart'], '2': seen['display']['report']}
    assert len(seen['requests']) == 1 and seen['refused'] == [
        dict(fault=fault, run=record['run_id']) for fault in ('downgraded', 'absent', 'missing', 'extra', 'port', 'port')]
    assert seen['hashes'] == record['file_sha256'] == {
        key: sha256(text.encode()).hexdigest() for key, text in record['result'].items()}
    assert record['file_sha256']['10'] != record['steps'][1]['port_sha256']['svg']
    assert seen['display']['rows'] == [['旧店', '1', '1', '1']]
    assert record['result_sha256'] == sha256(_encode(record['result'])).hexdigest()
    record_property('studio_group_files', json.dumps(dict(
        acceptance=False, run=record['run_id'], capsule=record['capsule_id'],
        result_sha256=record['result_sha256'],
        refused=seen['refused'], requests=seen['requests'], files=seen['hashes'])))


def _multiple_aliases(request):
    from operonsi.accounts import Accounts
    from operonsi.analysis import Workspace, _group_graph

    root = request.getfixturevalue('tmp_path')
    actor, = Accounts(root / 'data', root / 'secrets').list(only='alice')
    workspace = Workspace(root / 'data', actor)
    graph = _group_graph('id', 'v')
    graph['outputs'] = request.getfixturevalue('aliases')
    revision = workspace.save(json.dumps(graph))['revision']
    row, = workspace.list()['graphs']
    assert row['revision'] == revision and row['output_count'] == 2
    capsule = workspace.build(revision, json.dumps({'csv':'id,v\n001,1\n'}))['capsule_id']
    expected = workspace.preview(capsule, expanded=True)['writer_outputs']
    ids = dict(capsule=capsule, revision=revision, count=row['output_count'], bindings=expected)
    return DRIVER + '\n  const ids = ' + json.dumps(ids) + r""";
  c('open-capsule').click();
  const choice = () => q('[data-frozen="' + ids.capsule + '"]');
  await wait('existing capsule', () => enabled(choice()));
  choice().click();
  await wait('review all names', () => enabled(c('confirm-submit')));
  const preview = q('#canvas-review-dialog .canvas-sources');
  const title = preview.querySelector('b').innerText;
  check(title.endsWith('· ' + ids.count) &&
    [...preview.querySelectorAll('span')].length === Object.keys(ids.bindings).length &&
    Object.entries(ids.bindings).every(([k,v]) => preview.innerText.includes(k + ' ← ' + v)),
    'preview counts unique writer ports and retains all names');
  c('confirm-submit').click();
  const cards = () => [...c('output-cards').querySelectorAll('[data-output]')];
  await wait('successful receipt', () => enabled(c('rerun')) && c('output-cards') && cards().every(enabled));
  const run = c('receipt').dataset.run, receipt = c('final-outputs').querySelector('b').innerText;
  check(title === receipt && cards().length === Object.keys(ids.bindings).length,
    'receipt counts the same files and preserves aliases');
  const downloads = {};
  for (const card of cards()) {
    const name = card.dataset.output, source = ids.bindings[name];
    check(card.dataset.source === source, 'alias binding');
    card.click();
    const filename = source === 'chart.svg' ? 'result.svg' : 'result.txt';
    const link = () => q('#canvas-downloads a[download="' + filename + '"]');
    await wait('individual alias download', () => enabled(link()));
    downloads[name] = await (await win.fetch(link().href)).text();
    c('close-review').click();
  }
  win.location.hash = '#/analysis';
  await wait('open analysis page', () => !q('#page-analysis').hidden && enabled(field('save')));
  input('capsule', ids.capsule);
  input('run-id', run);
  const read = win.fetch, refused = [];
  const faults = {
    omitted(bundle) { delete bundle.writer_aliases; },
    duplicate(bundle) { bundle.writer_aliases.chart.push(bundle.writer_aliases.chart[0]); },
    reversed(bundle) {
      const names = bundle.writer_names ??= {chart:'chart', report:'report'};
      [names.chart,bundle.writer_aliases.chart[0]] = [bundle.writer_aliases.chart[0],names.chart];
    },
    unknown(bundle) { bundle.writer_aliases.groups = ['extra']; },
    empty(bundle) { bundle.writer_aliases.chart = []; }
  };
  let damage;
  win.fetch = async (url, init) => {
    const reply = await read(url, init);
    if (damage && url === '/api/execute' && JSON.parse(init.body).command === 'analysis.export') {
      const body = await reply.json();
      faults[damage](body.result);
      refused.push(damage);
      damage = null;
      return win.Response.json(body);
    }
    return reply;
  };
  await click('lookup');
  const display = await result();
  for (const key of Object.keys(faults)) {
    damage = key;
    await click('lookup');
    check(!damage && field('result').hidden && !field('download-chart').hasAttribute('href') &&
      !field('download-report').hasAttribute('href'), 'reject edited aliases ' + key);
  }
  await click('lookup');
  check(JSON.stringify(display) === JSON.stringify(await result()), 'refresh the same verified grouped downloads');
  await observe({ids, run, title, receipt, downloads, display, refused});
"""


@pytest.mark.parametrize('aliases', [
    {'sales':'chart.svg', 'copy':'chart.svg'},
    {'report_2':'summary.report', 'chart_2':'chart.svg', 'report':'summary.report', 'chart':'chart.svg'},
], ids=['unnamed-report', 'both-aliased'])
@pytest.mark.parametrize('live_studio', [_multiple_aliases], indirect=True, ids=['writer-names'])
def test_file_count_tracks_writer_ports_and_keeps_alias_downloads(
        tables, aliases, live_studio, tmp_path, record_property):
    seen = live_studio[0].get(timeout=60)
    assert 'ids' in seen, seen
    path, = (tmp_path / 'data/analysis').glob('*/capsules/*/runs/*.json')
    record = json.loads(path.read_bytes())['record']
    bindings = dict(aliases)
    if 'summary.report' not in bindings.values():
        bindings['summary.report'] = 'summary.report'
    assert seen['ids']['bindings'] == bindings and seen['run'] == record['run_id']
    assert seen['ids']['capsule'] == record['capsule_id'] and seen['ids']['revision'] == record['revision']
    assert seen['refused'] == ['omitted', 'duplicate', 'reversed', 'unknown', 'empty']
    assert seen['downloads'] == record['result'] == {
        name:seen['display']['chart' if source == 'chart.svg' else 'report'] for name, source in bindings.items()}
    assert record['file_sha256'] == {name:sha256(data.encode()).hexdigest() for name, data in seen['downloads'].items()}
    assert record['result_sha256'] == sha256(_encode(record['result'])).hexdigest()
    record_property('writer_aliases', json.dumps(dict(
        acceptance=False, **seen['ids'], preview=seen['title'], receipt=seen['receipt'], run=seen['run'],
        refused=seen['refused'], hashes=record['file_sha256'], result_sha256=record['result_sha256'])))


DURABLE_PREFIX = FORM_GRAPH + r"""
  const read = win.fetch, submissions = [];
  let checkpoint;
  win.fetch = async (url, init) => {
    const reply = await read(url, init);
    if (url !== '/api/execute') return reply;
    const {command,args} = JSON.parse(init.body);
    if (command === 'analysis.submit') submissions.push(args);
    if (command === 'analysis.result' && !checkpoint) {
      const body = await reply.json(), record = body.result.record;
      checkpoint = {run:record.run_id, logged:record.steps.length, frozen:record.checkpoint.completed};
      record.checkpoint.completed = 0;
      return win.Response.json(body);
    }
    return reply;
  };
  await observe({lease:'ready'});
  c('confirm-submit').click();
  await wait('invalid checkpoint rejected', () => checkpoint && enabled(c('refresh')) &&
    c('receipt').querySelector('.error-text') && !c('resume') && !c('steps'));
  c('refresh').click();
  await wait('verified failure', () => enabled(c('resume')) && enabled(c('rerun')));
  check(c('receipt').dataset.run === checkpoint.run && c('progress').value === checkpoint.logged &&
    c('steps').querySelectorAll('[data-step]').length === checkpoint.logged && !c('outputs'),
    'step log remains distinct from checkpoint');
  c('resume').click();
  await wait('explicit resume', ready);
  const plan = c('resume-plan').textContent;
  check(plan.includes(checkpoint.run) && (checkpoint.frozen === 3 || plan.includes('n2 · operonsi-seed.impute')),
    'resume after last durable step');
  retain().click();
  if (checkpoint.frozen === 3) {
    check(c('confirm-submit').disabled, 'compact full prefix lacks audit data');
    retain().click();
  }
  check(ready() && submissions.length === 1, 'audit considers only the durable prefix');
  await observe({lease:'review', checkpoint, plan});
  c('confirm-submit').click();
  await wait('successful resume', done);
  const reused = [...c('steps').querySelectorAll('[data-reused="true"]')].map(el => el.dataset.step);
  await observe({reused, submissions, result:take()});
"""


@pytest.mark.parametrize('live_studio', [DURABLE_PREFIX], indirect=True, ids=['resume'])
@pytest.mark.parametrize('code,logged,frozen', [
    ('checkpoint_failed', 2, 1),
    ('cancellation_check_failed', 1, 1),
    ('cancellation_cleanup_failed', 1, 1),
    ('cleanup_failed', 3, 3),
])
def test_canvas_reuses_only_the_last_durable_checkpoint(
        official_library, live_studio, tmp_path, monkeypatch, record_property, code, logged, frozen):
    from operonsi import analysis
    from operonsi.analysis_queue import LocalQueue

    events, proceed, _, _ = live_studio
    assert events.get(timeout=45) == {'lease': 'ready'}
    execute, create = interpreter._run, analysis._create
    stop, cleanup = LocalQueue._stop, interpreter._cleanup
    calls = []

    def track(env, operator, *args, **kwargs):
        calls.append(operator[0]['operator_id'])
        return execute(env, operator, *args, **kwargs)

    def deny(path, obj, **kwargs):
        if path.suffix == '.progress' and not obj['running'] and len(obj['outcome']['record']['steps']) == 2:
            raise analysis.AnalysisError('io_error', 'controlled failure before checkpoint replacement')
        return create(path, obj, **kwargs)

    def cancel(self, entry):
        if len(calls) == 1:
            if code == 'cancellation_check_failed':
                raise ValueError('controlled cancellation check failure')
            return True
        return stop(self, entry)

    def cleanup_error(cache):
        cleanup(cache)
        raise OSError('controlled cleanup error')

    monkeypatch.setattr(interpreter, '_run', track)
    with monkeypatch.context() as faults:
        if code == 'checkpoint_failed':
            faults.setattr(analysis, '_create', deny)
        if code.startswith('cancellation_'):
            faults.setattr(LocalQueue, '_stop', cancel)
        if code.endswith('cleanup_failed'):
            faults.setattr(interpreter, '_cleanup', cleanup_error)
        proceed.set()
        review = events.get(timeout=55)
        assert review.get('lease') == 'review', review
    first, = (tmp_path / 'data/analysis').glob('*/capsules/*/runs/*.json')
    raw = first.read_bytes()
    failed = json.loads(raw)['record']
    assert review['checkpoint'] == dict(run=first.stem, logged=logged, frozen=frozen)
    assert failed['status'] == 'failed' and failed['error']['code'] == code and 'result' not in failed
    assert len(failed['steps']) == logged and failed['checkpoint_count'] == frozen
    if code == 'checkpoint_failed':
        assert 'form' in failed['steps'][0]['outputs'] and 'form' not in failed['steps'][1]['outputs']
    proceed.set()
    seen = events.get(timeout=55)
    assert 'result' in seen, seen
    one, two = seen['submissions']
    assert one['request_id'] != two['request_id'] and two['resume_from'] == first.stem
    assert two.get('retain_forms', False) == (frozen == 1)
    record = json.loads(first.with_name(seen['result']['run'] + '.json').read_bytes())['record']
    assert record['status'] == 'succeeded' and record['reused_steps'] == frozen
    assert record['resume_from'] == first.stem and first.read_bytes() == raw
    assert seen['reused'] == [step['id'] for step in failed['steps'][:frozen]]
    _verify_display(seen['result'], record)
    expected = ['operonsi-seed.' + name for name in ('read_table', 'impute', 'to_csv')]
    assert calls == expected[:logged] + expected[frozen:]
    assert record['steps'][1]['outputs']['summary']['n_imputed'] == 1
    if frozen == 1:
        assert record['steps'][1]['outputs']['form']['data'] == [[1], [3], [5]]
    record_property('studio_checkpoint_boundary', json.dumps(dict(
        acceptance=False, error=code, logged=logged, checkpoint=frozen, executed=calls,
        source=first.stem, source_sha256=sha256(raw).hexdigest(), requests=seen['submissions'],
        reused=seen['reused'], resumed=record['run_id'], result=record['result_sha256'])))


def _compatible_seed(request):
    from pathlib import Path
    from uuid import uuid4
    from zipfile import ZipFile

    from operonsi.accounts import Accounts
    from operonsi.analysis import Workspace, _digest
    from operonsi.capsules import frozen
    from operonsi.libraries.manifest import operator_declaration
    from test_official_form_formats import _node
    from test_portable_reader_inventory import WHEELS

    root = request.getfixturevalue('tmp_path')
    actor, = Accounts(root / 'data', root / 'secrets').list(only='alice')
    workspace = Workspace(root / 'data', actor)
    path = Path(os.environ['OPERONSI_SEED_241'])
    assert sha256(path.read_bytes()).hexdigest() == WHEELS['2.4.1']
    graph = dict(graph_id='csv_241', inputs={'raw': {'type':'text', 'file':'table.csv'}},
                 nodes=[_node('read_table', 'input.raw', format='csv_no_header', column_names='id,x',
                              columns='x', info_columns='id'), _node('to_csv', 'read_table.form'),
                        dict(_node('to_csv', 'read_table.form'), id='copy')],
                 outputs={'file':'to_csv.csv'})
    operators = {}
    prefix = 'operonsi_library/operonsi-seed/'
    with ZipFile(path) as archive:
        manifest = json.loads(archive.read(prefix + 'library.json'))
        for node in graph['nodes']:
            op = node['operator']
            op['library_version'] = '2.4.1'
            row, = [r for r in manifest['operators'] if r['id'] == op['operator_id']]
            source = archive.read(prefix + row['entry'].rsplit('.', 1)[0] + '.py').decode()
            key = (op['library_id'], op['library_version'], op['operator_id'])
            operators[key] = (operator_declaration(row, manifest['library']), source)
    plan = historical_plan(graph, {'raw':'001,2\n1,3\n'}, operators)
    capsule = plan['capsule_id']
    workspace.import_capsule(exchange.pack(_encode(plan)), capsule)
    preview = workspace.preview(capsule, expanded=True)
    assert preview['accepts_legacy_records'] is True and preview.get('run_supported', True)
    # Reconstruct a pre-digest run in the isolated workspace from the two original 2.4.1 operators.
    original = workspace.run(capsule, retain_forms=True)
    audit = original['run_id']
    run = original['run_id'] = 'run_' + uuid4().hex
    del original['result']['copy.csv']
    original['result_sha256'] = _digest(original['result'])
    del original['retain_forms'], original['file_sha256']
    for step in original['steps']:
        del step['port_sha256']
    raw = _encode({'record': original, 'sha256': _digest(original)})
    record = workspace.capsules / capsule / 'runs' / (run + '.json')
    with record.open('xb') as stream:
        stream.write(raw)
    assert workspace.result(capsule, run) == original
    return DRIVER + '\n  const ids = ' + json.dumps(dict(capsule=capsule, run=run, audit=audit)) + r""";
  const card = () => q('#canvas-output-cards [data-output="file"]');
  const receipt = c('receipt'), ready = () => enabled(c('rerun')) && enabled(card());
  async function openOld() {
    c('open-capsule').click();
    const row = () => q('[data-capsule-run="' + ids.run + '"]');
    await wait('historical direct run', () => row());
    row().closest('details').open = true;
    check(enabled(q('[data-frozen="' + ids.capsule + '"]')), 'the old graph is runnable');
    row().click();
    await wait('legacy result', () => !c('review-dialog').open && receipt.dataset.run === ids.run && ready());
    check(receipt.dataset.run === ids.run && receipt.dataset.capsule === ids.capsule &&
      /历史记录|Historical record/.test(c('run-retention').innerText), 'legacy status');
  }
  async function readRecord(run) {
    c('export').click();
    const download = () => q('#canvas-downloads a[download="' + run + '.json"]');
    await wait('original record download', () => enabled(download()));
    const text = await (await win.fetch(download().href)).text();
    c('close-review').click();
    return text;
  }
  async function compare(text) {
    c('compare-record').click();
    const picker = c('transfer-file'), transfer = new win.DataTransfer();
    transfer.items.add(new win.File([text], 'record.json', {type:'application/json'}));
    picker.files = transfer.files;
    picker.dispatchEvent(new win.Event('change', {bubbles:true}));
    c('read-file').click();
    await wait('compatible result', () => c('comparison')?.dataset.match === 'true');
    const history = c('comparison-history');
    check(enabled(history) && /未命名文件|unnamed files/.test(history.innerText), 'source of unnamed files');
    const rows = [...c('comparison').querySelectorAll('details[data-match]')];
    check(rows.length === 5 && rows.every(row => row.dataset.match === 'true') &&
      rows.some(row => row.innerText.includes('copy.csv')), 'three steps and both writers match');
    const hashes = JSON.parse(history.nextElementSibling.querySelector('pre').textContent);
    c('close-review').click();
    return hashes;
  }
  await openOld();
  const form = () => JSON.parse(q('#canvas-steps [data-step="read_table"] pre').textContent).form;
  const archived = {form:form(),outputs:JSON.parse(c('outputs').textContent)};
  const text = await readRecord(ids.run);
  c('rerun').click();
  await wait('explicit rerun', () => enabled(c('confirm-submit')));
  check(!c('retain-forms').checked && !c('resume-plan'), 'fresh normal request');
  c('confirm-submit').click();
  await wait('fresh result', () => ready() && receipt.dataset.run !== ids.run);
  const run = receipt.dataset.run;
  check(receipt.dataset.capsule === ids.capsule && !form() && c('run-retention').dataset.audit === 'false',
    'same plan and compact new record');
  card().click();
  const link = () => q('#canvas-downloads a[download="result.csv"]');
  await wait('current verified writer file', () => enabled(link()) && enabled(c('file-digest')));
  const file = await (await win.fetch(link().href)).text(), digest = c('file-digest').textContent;
  c('close-review').click();
  const fresh = await readRecord(run);
  const forward = await compare(text);
  await openOld();
  const backward = await compare(fresh);
  check(await readRecord(ids.run) === text, 'comparison left original bytes intact');
  win.location.hash = '#/analysis';
  await wait('history tab', () => !q('#page-analysis').hidden && options('capsules').includes(ids.capsule));
  input('capsule',ids.capsule);
  input('run-id',ids.run);
  await click('lookup');
  await click('load-steps');
  await wait('old steps', () => !field('step-detail').hidden && !field('load-steps').disabled);
  await observe({ids,original:archived,text,run,file,digest,forward,backward,
    log:JSON.parse(field('log-json').textContent)});
"""


@pytest.mark.skipif(not os.getenv('OPERONSI_SEED_241'), reason='Requires the original 2.4.1 wheel')
@pytest.mark.parametrize('live_studio', [_compatible_seed], indirect=True, ids=['seed-241'])
def test_studio_reopens_compatible_legacy_record_and_reruns_with_digests(
        live_studio, tmp_path, record_property):
    seen = live_studio[0].get(timeout=75)
    assert 'ids' in seen, seen
    ids = seen['ids']
    records, = (tmp_path / 'data/analysis').glob('*/capsules/' + ids['capsule'] + '/runs')
    assert {f.stem for f in records.glob('*.json')} == {ids['run'], ids['audit'], seen['run']}
    raw = (records / (ids['run'] + '.json')).read_bytes()
    assert seen['text'].encode() == raw
    original = json.loads(raw)['record']
    assert original == seen['log'] and 'file_sha256' not in original
    assert original['steps'][0]['outputs']['form'] == seen['original']['form']
    assert all('port_sha256' not in step for step in original['steps'])
    new = json.loads((records / (seen['run'] + '.json')).read_bytes())['record']
    assert new['capsule_id'] == original['capsule_id'] == ids['capsule']
    assert new['run_id'] == seen['run'] != original['run_id']
    assert original['result'] == seen['original']['outputs'] == {'file':'x,id\r\n2.0,001\r\n3.0,1\r\n'}
    assert seen['file'] == new['result']['file']
    assert new['result'] == {'file': seen['file'], 'copy.csv': seen['file']}
    assert new['file_sha256'] == {k: sha256(seen['file'].encode()).hexdigest() for k in new['result']}
    assert seen['forward'] == dict(sha256=new['result_sha256'], reference_sha256=original['result_sha256'])
    assert seen['backward'] == dict(sha256=original['result_sha256'], reference_sha256=new['result_sha256'])
    assert seen['digest'] == 'SHA-256 ' + new['file_sha256']['file']
    for old, step in zip(original['steps'], new['steps'], strict=True):
        assert step['port_sha256'] == {key: sha256(_encode(val)).hexdigest() for key, val in old['outputs'].items()}
    record_property('compatible_record', json.dumps(dict(acceptance=False, synthetic=True, **ids,
                    forward=seen['forward'], backward=seen['backward'],
                    original_sha256=sha256(raw).hexdigest(), rerun=seen['run'], file_sha256=new['file_sha256'])))


RECEIPT_FAULT = r"""
  const sendReceipt = win.fetch, responses = [];
  win.fetch = async (url, init) => {
    const reply = await sendReceipt.call(win, url, init);
    if (url !== '/api/execute') return reply;
    const {command,args} = JSON.parse(init.body);
    if (!['analysis.submit', 'analysis.delegate'].includes(command)) return reply;
    const body = await reply.clone().json();
    check(body.ok && body.result.run_id && args.retain_forms === body.result.retain_forms &&
      args.retain_forms === (audit ? true : undefined), 'real service accepted the selected retention');
    responses.push({command, request:args.request_id, run:body.result.run_id, audit:!!args.retain_forms});
    if (responses.length % 2 === 0) return reply;
    if (audit) delete body.result.retain_forms;
    else body.result.retain_forms = true;
    return win.Response.json(body);
  };
"""


def _local_audit_receipts(request):
    audit = request.getfixturevalue('audit')
    return DRIVER + '\n  const audit = ' + json.dumps(audit) + ';\n' + RECEIPT_FAULT + r"""
  group();
  await saveGraph();
  await perform('build');
  const capsule = c('result').textContent.trim();
  await wait('prepared canvas submission', () => enabled(c('confirm-submit')));
  if (audit) c('retain-forms').click();
  c('confirm-submit').click();
  await wait('canvas rejects inconsistent receipt', () => responses.length === 1 &&
    enabled(c('refresh')) && c('receipt').querySelector('.error-text') && !c('receipt').dataset.run);
  check(!c('steps') && !c('outputs') && c('receipt').innerText.includes(responses[0].request),
    'mismatched audit receipt stays unconfirmed');
  c('refresh').click();
  await wait('canvas accepts verified retry', () => enabled(c('rerun')) &&
    c('receipt').dataset.run === responses[0].run && c('run-retention').dataset.audit === String(audit));
  win.location.hash = '#/analysis';
  await wait('open analysis', () => !q('#page-analysis').hidden && enabled(field('save')));
  input('capsule', capsule);
  if (audit) field('retain-forms').click();
  await click('queue');
  check(responses.length === 3 && !field('recovery').hidden && !field('jobs').value &&
    field('request-id').textContent === responses[2].request, 'analysis rejects mismatched local receipt');
  await click('retry');
  await wait('analysis accepts verified retry', () => field('jobs').value === responses[2].run &&
    field('jobs').selectedOptions[0].dataset.state === 'succeeded');
  check(field('recovery').hidden, 'clear unconfirmed submission only after a matching receipt');
  await observe({capsule, responses});
"""


@pytest.mark.parametrize('audit', [True, False], ids=['dropped-audit', 'unexpected-audit'])
@pytest.mark.parametrize('live_studio', [_local_audit_receipts], indirect=True, ids=['local-retry'])
def test_canvas_and_analysis_check_audit_receipts_before_claiming_local_jobs(
        live_studio, audit, tmp_path, record_property):
    seen = live_studio[0].get(timeout=60)
    assert 'capsule' in seen, seen
    first, retry_first, second, retry_second = seen['responses']
    assert first == retry_first and second == retry_second
    assert first['request'] != second['request'] and first['run'] != second['run']
    runs, = (tmp_path / 'data/analysis').glob('*/capsules/' + seen['capsule'] + '/runs')
    assert {p.stem for p in runs.glob('*.json')} == {first['run'], second['run']}
    for receipt in first, second:
        assert receipt['command'] == 'analysis.submit' and receipt['audit'] is audit
        record = json.loads((runs / (receipt['run'] + '.json')).read_bytes())['record']
        assert record['status'] == 'succeeded' and record.get('retain_forms', False) is audit
        assert ('form' in record['steps'][0]['outputs']) is audit
    record_property('local_receipt_retention', json.dumps(dict(acceptance=False, **seen)))


def _remote_audit_receipt(request):
    from operonsi.root_remote import RemoteAdapter

    root = request.getfixturevalue('tmp_path')
    peer = request.getfixturevalue('receiver')
    adapter = RemoteAdapter(root, root / 'data', actor='alice')
    adapter.login('lab', 'Worker-Test-12345', username='worker')
    adapter.check('lab', expected_root_id=peer.root_id, expected_account='worker')
    return 'const win = doc.defaultView, audit = true;\n' + RECEIPT_FAULT + r"""
  await wait('remote destination', () => options('target').includes('lab'));
  input('csv', 'group,value\nEast,2\nEast,8\n');
  await save();
  await click('build');
  const capsule = field('capsule').value;
  field('target').value = 'lab';
  field('target').dispatchEvent(new win.Event('change', {bubbles:true}));
  field('retain-forms').click();
  await click('review');
  win.confirm = () => true;
  await click('delegate');
  check(responses.length === 1 && !field('run-id').value && field('retain-forms').checked &&
    field('watch').hidden && /未核实远端回执|Remote receipt unverified/.test(field('status').innerText),
    'do not trust a delegated receipt missing the selected audit mode');
  await click('review');
  const run = responses[0].run;
  check(field('run-id').value === run && !field('collect').hidden, 'recover original pending remote run');
  await click('collect');
  await wait('verified remote result', () => !field('watch').hidden || options('runs').includes(run));
  await wait('collect original audit', () => options('runs').includes(run));
  await click('lookup');
  await click('load-steps');
  await wait('group log', () => !field('step-detail').hidden && field('log-json').textContent);
  const record = JSON.parse(field('log-json').textContent);
  check(record.retain_forms && record.run_id === run && record.steps[0].outputs.form,
    'audit and Form only from the verified run');
  await observe({capsule, responses, run});
"""


@pytest.mark.parametrize('live_studio', [_remote_audit_receipt], indirect=True, ids=['remote-audit'])
def test_analysis_rechecks_a_remote_receipt_that_omits_retention(
        live_studio, receiver, tmp_path, record_property):
    seen = live_studio[0].get(timeout=60)
    assert 'capsule' in seen, seen
    receipt, = seen['responses']
    assert receipt['command'] == 'analysis.delegate' and receipt['audit'] and receipt['run'] == seen['run']
    assert receiver.calls.count('submit') == 1
    suffix = '*/capsules/' + seen['capsule'] + '/runs/' + seen['run'] + '.json'
    local, = (tmp_path / 'data/analysis').glob(suffix)
    remote, = (receiver.accounts.data_root / 'incoming').glob(suffix)
    assert local.read_bytes() == remote.read_bytes()
    record = json.loads(local.read_bytes())['record']
    assert record['status'] == 'succeeded' and record['retain_forms'] and 'form' in record['steps'][0]['outputs']
    record_property('remote_receipt_retention', json.dumps(dict(
        acceptance=False, **seen, record_sha256=sha256(local.read_bytes()).hexdigest())))


def _kill_second_step(root, accounts, workspace, capsule):
    from pathlib import Path
    import subprocess
    import sys
    import time

    from operonsi.analysis_queue import work_once
    from test_analysis_checkpoints import _KILL

    args = [sys.executable, '-B', '-c', _KILL, str(root), capsule, 'named', '']
    with subprocess.Popen(args, cwd=Path(__file__).resolve().parents[1]) as worker:
        try:
            deadline = time.monotonic() + 30
            while not (root / 'paused').exists():
                assert worker.poll() is None and time.monotonic() < deadline
                time.sleep(.025)
            marker, = (workspace.base / 'running').glob('*.json')
            run = json.loads(marker.read_bytes())['run_id']
        finally:
            worker.kill()
            worker.wait(timeout=15)
    assert work_once(accounts)
    return run


def _interrupted_process(request):
    from operonsi.accounts import Accounts
    from operonsi.analysis import AnalysisError, Workspace
    from test_analysis_placement import Scheduler
    from test_analysis_queue import build

    root = request.getfixturevalue('tmp_path')
    accounts = Accounts(root / 'data', root / 'secrets')
    actor, = accounts.list(only='alice')
    workspace = Workspace(root / 'data', actor)
    capsule = build(workspace)
    code = request.getfixturevalue('code')
    if code == 'worker_interrupted':
        run = _kill_second_step(root, accounts, workspace, capsule)
    else:
        with request.getfixturevalue('monkeypatch').context() as patch:
            scheduler = Scheduler(patch)
            scheduler.fail_at = 2
            with pytest.raises(AnalysisError) as caught:
                workspace.run(capsule, 'dispatch')
            assert caught.value.code == code and scheduler.steps == ['roomy', 'roomy']
            run = caught.value.details['run_id']
    record = workspace.capsules / capsule / 'runs' / (run + '.json')
    ids = dict(code=code, capsule=capsule, run=run, digest=sha256(record.read_bytes()).hexdigest())
    return DRIVER + '\n  const ids = ' + json.dumps(ids) + r""";
  const read = win.fetch, refused = [], requests = [];
  const faults = {
    id(step) { step.id = 'summary'; },
    operator(step) { step.operator.operator_id = 'report.summary'; },
    metadata(step) { step.metadata_sha256 = '0'.repeat(64); },
    source(step) { step.source_sha256 = '0'.repeat(64); },
    state(step) { step.status = 'succeeded'; },
    output(step) { step.outputs = {}; },
    code(step, record) { record.error.code = 'checkpoint_failed'; },
    placement(step, record) {
      record.error.code = 'compute_node_unavailable';
      delete record.compute_node;
    }
  };
  if (ids.code === 'compute_node_unavailable')
    faults.missing = (step, record) => { delete record.interrupted_step; };
  let damage;
  win.fetch = async (url, init) => {
    const reply = await read(url, init);
    if (url !== '/api/execute') return reply;
    const {command,args} = JSON.parse(init.body);
    if (command === 'analysis.submit') requests.push(args);
    if (command === 'analysis.result' && damage) {
      const body = await reply.json();
      faults[damage](body.result.record.interrupted_step, body.result.record);
      refused.push(damage);
      damage = null;
      return win.Response.json(body);
    }
    return reply;
  };
  c('open-capsule').click();
  const row = () => q('[data-capsule-run="' + ids.run + '"]');
  await wait('interrupted record', () => row());
  row().closest('details').open = true;
  await wait('one durable step', () => row().dataset.checkpoint === '1');
  for (const key of Object.keys(faults)) {
    damage = key;
    row().click();
    await wait('rejected ' + key, () => !damage && enabled(row()) && c('review-note').innerText);
    check(!c('interrupted-step') && !c('steps') && !c('resume'), 'no unverified checkpoint');
  }
  row().click();
  await wait('interruption details', () => enabled(c('resume')) && c('interrupted-step'));
  const detail = c('interrupted-step');
  check(c('receipt').querySelector('.error-text').innerText.includes(ids.code), 'show the failure reason');
  check(c('receipt').dataset.run === ids.run && c('progress').value === 1 && c('progress').max === 3 &&
    c('steps').querySelectorAll('[data-step]').length === 1 && !c('output-cards'), 'interruption is not completion');
  const label = detail.querySelector('summary');
  check(enabled(label) && label.innerText.includes('chart.bar') && label.innerText.includes('tables@1.3.0'),
    'visible interrupted operator identity');
  label.click();
  const attempted = JSON.parse(detail.querySelector('pre').innerText);
  check(/不计入断点|excluded from the checkpoint/.test(detail.innerText), 'separate from completed steps');
  c('resume').click();
  await wait('review one checkpoint', () => enabled(c('confirm-submit')) && c('resume-plan'));
  check(!requests.length && c('resume-plan').textContent.includes('chart.bar'), 'restart the interrupted step');
  c('confirm-submit').click();
  await wait('resumed result', () => enabled(c('rerun')) && c('receipt').dataset.run !== ids.run && c('outputs'));
  const reused = [...c('steps').querySelectorAll('[data-reused="true"]')].map(el => el.dataset.step);
  check(!c('interrupted-step'), 'no stale interruption');
  await observe({ids,refused,attempted,requests,reused,run:c('receipt').dataset.run});
"""


@pytest.mark.parametrize('code', ['worker_interrupted', 'compute_node_unavailable'])
@pytest.mark.parametrize('live_studio', [_interrupted_process], indirect=True, ids=['resume'])
def test_studio_verifies_interrupted_step_without_reusing_it(live_studio, tmp_path, record_property, code):
    seen = live_studio[0].get(timeout=65)
    assert 'ids' in seen, seen
    ids = seen['ids']
    directory, = (tmp_path / 'data/analysis').glob('*/capsules/' + ids['capsule'] + '/runs')
    raw = (directory / (ids['run'] + '.json')).read_bytes()
    assert sha256(raw).hexdigest() == ids['digest']
    failed = json.loads(raw)['record']
    assert failed['error']['code'] == ids['code'] == code
    assert failed['interrupted_step'] == seen['attempted']
    assert seen['attempted']['id'] == 'chart' and seen['attempted']['status'] == 'interrupted'
    assert 'outputs' not in seen['attempted'] and len(failed['steps']) == failed['checkpoint_count'] == 1
    expected = ['id', 'operator', 'metadata', 'source', 'state', 'output', 'code', 'placement']
    if code == 'compute_node_unavailable':
        assert failed['compute_node'] == 'roomy'
        expected.append('missing')
    assert seen['refused'] == expected
    submit, = seen['requests']
    assert submit['resume_from'] == ids['run'] and submit['capsule'] == ids['capsule']
    resumed = json.loads((directory / (seen['run'] + '.json')).read_bytes())['record']
    assert resumed['status'] == 'succeeded' and resumed['resume_from'] == ids['run']
    assert resumed['reused_steps'] == 1 and seen['reused'] == ['grouped']
    assert {s['id']: s['status'] for s in resumed['steps']} == dict.fromkeys(
        ['grouped', 'chart', 'summary'], 'succeeded')
    record_property('interrupted_step', json.dumps(dict(acceptance=False, **seen)))
