"""Frozen text and exact group previews under docs/protocol/{capsule,capsule-run}.md."""

from hashlib import sha256
import json
from xml.etree import ElementTree

import httpx
import pytest

from test_studio_analysis_live import live_studio, studio_chrome
from test_studio_canvas_capsule_live import runtime
from test_studio_canvas_validation_live import DRIVER
from test_studio_capsule_inputs_live import DRIVER as CAPSULE, INPUTS, _verify_build, revisions
from test_studio_operator_catalog_live import official_library, tables


def _studio_script(live_studio):
    reply = httpx.get(live_studio[3] + '/app.js', trust_env=False)
    return sha256(reply.raise_for_status().content).hexdigest()


def _frozen(tmp_path, capsule, name):
    path, = (tmp_path / 'data/analysis').glob(f'*/capsules/{capsule}/plan.json')
    plan = json.loads(path.read_bytes())
    key = 'inputs/' + sha256(name.encode()).hexdigest() + '.txt'
    content = plan['files'][key]
    assert plan['manifest'][key] == sha256(content.encode()).hexdigest()
    return content


EDIT = r"""
  function replaceText(area, from, to, data) {
    area.focus();
    area.setSelectionRange(from, to);
    const inputType = data ? 'insertText' : 'deleteContentBackward';
    area.dispatchEvent(new win.InputEvent('beforeinput', {bubbles:true, inputType, data}));
    area.setRangeText(data, from, to, 'end');
    area.dispatchEvent(new win.InputEvent('input', {bubbles:true, inputType, data}));
  }
"""


CANVAS = DRIVER + EDIT + r"""
  const csv = '"A\rB",1\r\n"A\nB",2\r\n"A\r\nB",3\r\n001,4\r\n1,5\r\n';
  const picker = control('[data-input-file]'), transfer = new win.DataTransfer();
  transfer.items.add(new win.File([csv], 'observations.csv', {type:'text/csv'}));
  picker.files = transfer.files;
  picker.dispatchEvent(new win.Event('change', {bubbles:true}));
  await wait('file', () => !picker.isConnected && raw().value === csv.replace(/\r\n?/g, '\n'));
  op('operon-seed.read_table').click();
  edit(port('text'), 'input.csv1', 'change');
  edit(param('format'), 'csv_no_header');
  edit(param('column_names'), 'id,x');
  edit(param('columns'), 'x');
  edit(param('info_columns'), 'id');
  check(!output('form'), 'intermediate stays in the audit log');
  op('operon-seed.to_csv').click();
  edit(port('form'), 'n1.form', 'change');
  edit(output('csv'), 'written');
  const saved = await saveGraph();
  async function runWriter() {
    await perform('build');
    await wait('submit', () => enabled(c('confirm-submit')));
    check(!c('retain-forms').checked, 'fresh audit choice');
    c('retain-forms').click();
    c('confirm-submit').click();
    const card = () => q('#canvas-output-cards [data-output="written"]');
    await wait('writer output', () => enabled(card()));
    const run = c('receipt').dataset.run;
    card().click();
    const link = () => q('#canvas-downloads a[download="result.csv"]');
    await wait('CSV', () => enabled(link()));
    const written = await (await win.fetch(link().href)).text();
    const cells = [...q('.csv-preview table').rows].map(row => [...row.cells].map(cell => cell.textContent));
    c('close-review').click();
    c('export').click();
    const download = () => q('#canvas-downloads a[download="' + run + '.json"]');
    await wait('record', () => enabled(download()));
    const record = await (await win.fetch(download().href)).text();
    c('close-review').click();
    return {run,written,cells,record,full:c('outputs').textContent};
  }
  const before = await runWriter();
  node('input.csv1').click();
  const pos = raw().value.lastIndexOf('5');
  replaceText(raw(), pos, pos + 1, '6');
  check(c('submit').disabled && revision() === saved, 'new input requires its own capsule');
  const after = await runWriter();
  await observe({before,after,saved,inputs:builds.map(row => JSON.parse(row.inputs).csv1)});
"""


@pytest.mark.parametrize('live_studio', [CANVAS], indirect=True, ids=['headerless'])
def test_canvas_edit_preserves_quoted_ids_and_previous_run(runtime, official_library, live_studio, tmp_path, record_property):
    seen = live_studio[0].get(timeout=75)
    assert 'after' in seen, seen
    source = '"A\rB",1\r\n"A\nB",2\r\n"A\r\nB",3\r\n001,4\r\n1,5\r\n'
    ids = ['A\rB', 'A\nB', 'A\r\nB', '001', '1']
    assert seen['inputs'] == [source, source.replace('5', '6')]
    runs = [json.loads(p.read_bytes())['record'] for p in (tmp_path / 'data/analysis').glob('*/capsules/*/runs/*.json')]
    assert len(runs) == len({r['capsule_id'] for r in runs}) == 2
    checks = []
    for raw, step, last in zip(seen['inputs'], ('before', 'after'), (5, 6)):
        obs = seen[step]
        record, = (row for row in runs if row['run_id'] == obs['run'])
        assert record['revision'] == seen['saved'] and record == json.loads(obs['record'])['record']
        assert raw == _frozen(tmp_path, record['capsule_id'], 'csv1')
        result = record['result']
        assert json.loads(obs['full']) == result
        assert record['retain_forms'] and result.keys() == {'written'}
        form = record['steps'][0]['outputs']['form']
        assert form['info']['id'] == ids
        values = [1, 2, 3, 4, last]
        assert form['data'] == [[x] for x in values]
        assert obs['cells'] == [['x', 'id'], *[[f'{x}.0', label] for x, label in zip(values, ids)]]
        assert obs['written'] == result['written'] == (
            'x,id\r\n1.0,"A\rB"\r\n2.0,"A\nB"\r\n3.0,"A\r\nB"\r\n4.0,001\r\n' + f'{last}.0,1\r\n')
        checks.append(dict(capsule=record['capsule_id'], run=obs['run'], input=sha256(raw.encode()).hexdigest(),
                           result=record['result_sha256'], csv=sha256(obs['written'].encode()).hexdigest()))
    record_property('quoted_ids', json.dumps(dict(acceptance=False, script=_studio_script(live_studio),
                    wheel=official_library[1]['sha256'], ids=ids, runs=checks)))


REPEATED = CAPSULE + EDIT + r"""
  await select(old);
  const text = '地区,收入\r\n002,3\r002,3\n002,3\r\n142,8\r\n';
  upload('sales', text);
  await wait('mixed line endings', () => area('sales').value.includes('142,8'));
  const start = area('sales').value.indexOf('002,3\n');
  replaceText(area('sales'), start, start + 6, '');
  const end = area('sales').value.lastIndexOf('8');
  // A browser may only deliver the input event.
  area('sales').setRangeText('11', end, end + 1);
  area('sales').dispatchEvent(new win.InputEvent('input', {bubbles:true, inputType:'insertText', data:'11'}));
  check(!picker('sales').value, 'editing releases file selection');
  edit(area('costs'), costs);
  await finish();
"""


@pytest.mark.parametrize('live_studio', [REPEATED], indirect=True, ids=['repeated-rows'])
def test_capsule_edit_preserves_unselected_identical_lines(revisions, live_studio, tmp_path, record_property):
    edited = dict(INPUTS, sales='地区,收入\r\n002,3\n002,3\r\n142,11\r\n')
    _verify_build(tmp_path, revisions, edited, record_property)
    record_property('script', _studio_script(live_studio))


GROUPS = DRIVER + r"""
  const version = op('table.group').dataset.version;
  const high = version === '1.0.2' ? '9007199254740994' : '9007199254740993';
  edit(raw(), 'id,x\n001,9007199254740992\n1,' + high + '\n００１,-9007199254740994\n');
  op('table.group').click();
  edit(port('csv'), 'input.csv1', 'change');
  edit(param('group'), 'id');
  edit(param('value'), 'x');
  check(!output('groups'), 'groups are in the step log');
  op('chart.bar').click();
  edit(port('groups'), 'n1.form', 'change');
  edit(output('svg'), 'bars');
  const saved = await saveGraph();
  await perform('build');
  await wait('submit', () => enabled(c('confirm-submit')));
  c('confirm-submit').click();
  const card = key => key === 'rows' ? q('#canvas-log-cards [data-source="n1.groups"]') :
    q('#canvas-output-cards [data-output="' + key + '"]');
  await wait('results', () => enabled(card('rows')) && enabled(card('bars')));
  const means = [...card('rows').querySelectorAll('.canvas-output-groups [title]')].map(el =>
    [el.textContent, el.title]);
  const scale = card('bars').querySelector('.canvas-metric')?.textContent;
  card('rows').click();
  const rows = [...c('output-view').querySelectorAll('tbody tr')].map(tr =>
    [...tr.cells].map(td => td.textContent).concat(tr.cells[3].title));
  await observe({saved,run:c('receipt').dataset.run,means,scale,rows,version,
                 json:c('output-view').querySelector('pre').textContent,full:c('outputs').textContent});
"""


@pytest.mark.parametrize('live_studio', [GROUPS], indirect=True, ids=['group-cards'])
def test_canvas_group_cards_keep_exact_sums_means_and_scale(runtime, live_studio, tmp_path, record_property):
    seen = live_studio[0].get(timeout=50)
    assert 'rows' in seen, seen
    path, = (tmp_path / 'data/analysis').glob('*/capsules/*/runs/*.json')
    record = json.loads(path.read_bytes())['record']
    assert record['run_id'] == seen['run'] and record['revision'] == seen['saved']
    version = record['steps'][0]['operator']['library_version']
    assert version == seen['version']
    high = 2**53 + (2 if version == '1.0.2' else 1)
    values = [2**53, high, -(2**53 + 2)]
    assert record['result'].keys() == {'bars'}
    rows = record['steps'][0]['outputs']['groups']
    assert rows == [dict(group=key, count=1, sum=x, mean=x) for key, x in zip(['001', '1', '００１'], values)]
    assert json.loads(seen['full']) == record['result'] and json.loads(seen['json']) == rows
    means = [str(row['mean']) for row in rows]
    assert seen['means'] == [[text, text] for text in means]
    assert seen['rows'] == [[r['group'], '1', str(r['sum']), m, m] for r, m in zip(rows, means)]
    assert means[1] in seen['scale'] and means[2] in seen['scale']
    record_property('exact_groups', json.dumps(dict(acceptance=False, script=_studio_script(live_studio),
                    version=version, result=record['result_sha256'], means=means, scale=seen['scale'])))


QUICK = EDIT + r"""
  const win = doc.defaultView, picker = field('file'), transfer = new win.DataTransfer();
  const csv = 'id,x,note\r\n001,9007199254740992,"A\rB"\r\n1,1,"A\nB"\r\n００１,2,"A\r\nB"\r\n';
  transfer.items.add(new win.File([csv], 'observations.csv', {type:'text/csv'}));
  picker.files = transfer.files;
  picker.dispatchEvent(new win.Event('change', {bubbles:true}));
  await wait('import', () => field('csv').value.includes('００１'));
  const pos = field('csv').value.lastIndexOf(',2,') + 1;
  replaceText(field('csv'), pos, pos + 1, '3');
  input('group', 'id');
  input('value', 'x');
  await click('quick');
  const reply = await result();
  await observe({...reply,notes:field('chart-notes').textContent});
"""


@pytest.mark.parametrize('live_studio', [QUICK], indirect=True, ids=['group-page'])
def test_group_page_edit_and_chart_notes_preserve_values(runtime, live_studio, tmp_path, record_property):
    seen = live_studio[0].get(timeout=50)
    assert 'rows' in seen, seen
    source = 'id,x,note\r\n001,9007199254740992,"A\rB"\r\n1,1,"A\nB"\r\n００１,3,"A\r\nB"\r\n'
    assert _frozen(tmp_path, seen['capsule'], 'csv') == source
    path, = (tmp_path / 'data/analysis').glob('*/capsules/*/runs/*.json')
    record = json.loads(path.read_bytes())['record']
    assert seen['run'] == record['run_id']
    row = record['steps'][0]['outputs']['groups'][0]
    assert row == dict(group='001', count=1, sum=2**53, mean=2**53)
    assert seen['rows'] == [['001', '1', str(row['sum']), str(row['mean'])], ['1', '1', '1', '1'], ['００１', '1', '3', '3']]
    chart = ElementTree.fromstring(record['result']['chart'])
    label = chart.find('{*}g/{*}title').text.split(': ')[1]
    assert (str(row['mean']) in seen['notes']) == (float(label) != row['mean'])
    assert '1 = 1' in seen['notes']
    record_property('grouped_page', json.dumps(dict(acceptance=False, script=_studio_script(live_studio),
                    capsule=seen['capsule'], result=record['result_sha256'], rows=seen['rows'], notes=seen['notes'])))
