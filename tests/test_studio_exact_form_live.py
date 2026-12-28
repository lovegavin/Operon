"""Read the displayed and recorded Form independently per docs/protocol/capsule-run.md."""

from hashlib import sha256
import json

import pytest

from test_studio_analysis_live import live_studio, studio_chrome
from test_studio_canvas_capsule_live import runtime
from test_studio_canvas_validation_live import DRIVER
from test_studio_operator_catalog_live import official_library, tables


EXACT = DRIVER + r"""
  const choose = key => q('#canvas-sources [data-source="' + key + '"]').click();
  const card = key => q('#canvas-output-cards [data-output="' + key + '"]');
  const log = key => q('#canvas-log-cards [data-source="' + key + '"]');
  edit(raw(), '001,9007199254740992\n1,\n００１,9007199254740994\n');
  choose('reader');
  op('operon-seed.read_table').click();
  edit(port('text'), 'input.csv1', 'change');
  edit(param('format'), 'csv_no_header');
  edit(param('column_names'), '"patient,id",x');
  edit(param('columns'), 'x');
  edit(param('info_columns'), '"patient,id"');
  choose('compute');
  op('operon-seed.impute').click();
  edit(port('form'), 'n1.form', 'change');
  edit(param('method'), 'mean');
  edit(param('dim'), 'feature');
  check(!output('form'), 'intermediate Form belongs to the audit log');
  choose('writer');
  op('operon-seed.to_csv').click();
  edit(port('form'), 'n2.form', 'change');
  edit(output('csv'), 'table');
  choose('reader');
  op('operon-seed.read_table').click();
  check(!Array.from(port('text').options, item => item.value).includes('n3.csv'),
    'a writer cannot feed another node inside the graph');
  node('n4').querySelector('[data-remove]').click();
  const saved = await saveGraph();
  await perform('build');
  await wait('submit', () => enabled(c('confirm-submit')));
  // Simulate a stale record differing by one unit. Leave the independent export unchanged.
  const read = win.fetch;
  let changed = false, submits = 0;
  win.fetch = async (url, init) => {
    const reply = await read(url, init);
    if (url !== '/api/execute') return reply;
    const {command} = JSON.parse(init.body);
    if (command === 'analysis.submit') submits++;
    if (command !== 'analysis.result' || changed) return reply;
    const text = await reply.text();
    const altered = text.replaceAll('9007199254740993', '9007199254740992');
    changed = altered !== text;
    return new win.Response(altered, {headers: {'Content-Type':'application/json'}});
  };
  c('retain-forms').click();
  c('confirm-submit').click();
  await wait('reject rounded record', () => changed && c('receipt').querySelector('.error-text') &&
    enabled(c('refresh')));
  const pending = c('receipt').dataset.run;
  check(!log('n2.form') && !card('table'), 'no results displayed for mismatched numbers');
  c('refresh').click();
  await wait('completed graph', () => enabled(log('n2.form')) && enabled(card('table')));
  check(c('receipt').dataset.run === pending && submits === 1, 'same run after refreshing result');
  const steps = [...c('steps').querySelectorAll('pre')].map(el => el.textContent);
  const forms = {}, previews = {};
  const full = c('outputs').textContent;
  function capture(name, source) {
    previews[name] = log(source).querySelector('.canvas-output-text').textContent;
    log(source).click();
    forms[name] = c('output-view').querySelector('pre').textContent;
    c('close-review').click();
  }
  capture('filled', 'n2.form');
  card('table').click();
  const link = () => q('#canvas-downloads a[download="result.csv"]');
  await wait('CSV download', () => enabled(link()));
  const blob = await (await win.fetch(link().href)).blob();
  const csv = await blob.text();
  c('close-review').click();
  c('close-job').click();

  menuAction('clear');
  edit(c('graph-id'), 'reread');
  addInput();
  const transfer = new win.DataTransfer();
  transfer.items.add(new win.File([blob], 'result.csv', {type:'text/csv'}));
  const picker = control('[data-input-file]');
  picker.files = transfer.files;
  picker.dispatchEvent(new win.Event('change', {bubbles:true}));
  await wait('load original downloaded bytes', () => raw().value === csv.replaceAll('\r\n', '\n'));
  choose('reader');
  op('operon-seed.read_table').click();
  edit(port('text'), 'input.csv1', 'change');
  edit(param('format'), 'csv_header');
  edit(param('columns'), 'x');
  edit(param('info_columns'), '"patient,id"');
  const next = await saveGraph();
  await perform('build');
  await wait('submit reader only', () => enabled(c('confirm-submit')));
  check(!c('retain-forms').checked, 'audit applies to a single run');
  c('retain-forms').click();
  c('confirm-submit').click();
  await wait('completed reread', () => enabled(log('n1.form')) && !c('outputs'));
  capture('reread', 'n1.form');
  const fresh = c('receipt').dataset.run;
  await observe({saved,run:pending,next,fresh,steps,forms,previews,csv,full,changed,submits});
"""


@pytest.mark.parametrize('live_studio', [EXACT], indirect=True, ids=['exact-form'])
def test_canvas_exact_integer_from_impute_to_writer_and_back(runtime, official_library, live_studio, tmp_path, record_property):
    seen = live_studio[0].get(timeout=60)
    assert 'forms' in seen, seen
    assert seen['changed'] and seen['submits'] == 2
    paths = {p.stem: p for p in (tmp_path / 'data/analysis').glob('*/capsules/*/runs/*.json')}
    assert paths.keys() == {seen['run'], seen['fresh']}
    record, reread = (json.loads(paths[seen[key]].read_bytes())['record'] for key in ('run', 'fresh'))
    assert record['run_id'] == seen['run'] and record['revision'] == seen['saved']
    assert record['status'] == reread['status'] == 'succeeded'
    assert record['retain_forms'] and reread['retain_forms']
    assert len(record['steps']) == 3 and len(reread['steps']) == 1
    assert reread['revision'] == seen['next'] and reread['result'] == {}
    assert record['capsule_id'] != reread['capsule_id']
    assert record['result'].keys() == {'table'}
    result = record['result']
    assert json.loads(seen['full']) == result
    assert result['table'] == seen['csv'] == (
        'x,"patient,id"\r\n9007199254740992.0,001\r\n9007199254740993,1\r\n9007199254740994.0,００１\r\n')
    for name, step in [('filled', record['steps'][1]), ('reread', reread['steps'][0])]:
        form = step['outputs']['form']
        assert form['data'] == [[2**53], [2**53 + 1], [2**53 + 2]]
        assert type(form['data'][1][0]) is int and form['info']['patient,id'] == ['001', '1', '００１']
        assert json.loads(seen['forms'][name]) == form
        assert '9007199254740993' in seen['previews'][name]
    assert list(map(json.loads, seen['steps'])) == [step['outputs'] for step in record['steps']]
    record_property('canvas_exact', json.dumps(dict(
        acceptance=False, wheel=official_library[1]['sha256'], capsule=record['capsule_id'], run=seen['run'],
        reread=dict(capsule=reread['capsule_id'], run=seen['fresh'], ports=reread['steps'][0]['port_sha256']),
        result=record['result_sha256'], steps=[s['outputs_sha256'] for s in record['steps']],
        csv=sha256(seen['csv'].encode()).hexdigest(), previews=seen['previews'],
        mismatch_refused=seen['changed'], submissions=seen['submits'])))
