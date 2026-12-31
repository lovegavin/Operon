"""Live Studio group display and frozen bindings per docs/protocol/{graph,capsule-run}.md."""

from base64 import b64encode
from hashlib import sha256
import json
import os
from xml.etree import ElementTree

import pytest

from operonsi.accounts import Accounts
from operonsi.analysis import Workspace
from operonsi.capsules.exchange import pack
from test_studio_analysis_live import live_studio, studio_chrome
from test_studio_canvas_exchange_live import FILES
from test_studio_canvas_validation_live import DRIVER
from test_studio_input_preservation_live import _studio_script


VIEWS = r"""
  win.frameElement.width = 1350;
  win.frameElement.height = 920;
  const card = key => q('#canvas-output-cards [data-output="' + key + '"]') ||
    (key === 'groups' && q('#canvas-log-cards [data-source="n1.groups"]'));
  const cells = body => Array.from(body.rows, tr => Array.from(tr.cells, td => td.innerText));
  async function readHistory({capsule, run}) {
    win.location.hash = '#/analysis';
    await wait('group page', () => !q('#page-analysis').hidden && options('capsules').includes(capsule));
    input('capsule', capsule);
    input('run-id', run);
    await click('lookup');
    const history = await result();
    history.visible = cells(field('rows'));
    history.notes = field('chart-notes').innerText;
    if (field('download-groups').hasAttribute('href')) {
      history.table = await (await win.fetch(field('download-groups').href)).text();
    } else {
      await groupLog();
      history.table = field('step-value').textContent;
    }
    return history;
  }
  async function readCards(capsule, version) {
    const receipt = c('receipt');
    await wait('group outputs', () => receipt.dataset.capsule === capsule &&
      receipt.dataset.state === 'succeeded' && enabled(card('groups')) && enabled(card('chart')));
    const run = receipt.dataset.run;
    const view = () => c('output-view');
    const preview = Array.from(card('groups').querySelectorAll('.canvas-output-groups > span'),
      el => el.innerText).slice(2);
    const summary = card('report').querySelector('.canvas-output-text').innerText;
    const scale = card('chart').querySelector('.canvas-metric').innerText;
    const open = key => {
      card(key).click();
      check(c('review-dialog').innerText.includes('tables@' + version), 'output binding ' + key);
    };
    open('groups');
    const body = view().querySelector('tbody'), rows = cells(body);
    for (const row of body.rows) {
      const name = row.cells[0];
      const selection = win.getSelection();
      selection.selectAllChildren(name);
      check(selection.toString() === name.textContent && name.innerText === name.textContent,
        'copy and display the original group name');
      selection.removeAllRanges();
    }
    check(!view().querySelector('em'), 'plain text keys');
    c('close-review').click();
    open('chart');
    const legend = Array.from(view().querySelectorAll('.canvas-chart-legend li'), item => item.innerText);
    const chart = view().querySelector('pre').textContent;
    c('close-review').click();
    open('report');
    const report = view().querySelector('pre').textContent;
    c('close-review').click();
    return {run,capsule,preview,summary,scale,rows,legend,chart,report,full:c('outputs').textContent};
  }
"""


VALUES = {' A': 2**53, 'A': 2**53 + 1, 'A ': -(2**53 + 1), 'A  B': 2**60 + 1, 'A B': 2**60, 'X  <em> ': 2}
CSV = 'id,value\n' + ''.join(f'"{k}",{v}\n' for k, v in VALUES.items())
CURRENT = DRIVER + VIEWS + "  op('table.group').click();\n  enterText('csv', " + json.dumps(CSV) + r""");
  edit(port('csv'), 'input.source1', 'change');
  edit(param('group'), 'id');
  edit(param('value'), 'value');
  check(!output('groups'), 'groups belong to the log');
  for (const [operator, key, name] of [['chart.bar','svg','chart'],['report.summary','report','report']]) {
    op(operator).click();
    edit(port('groups'), 'n1.form', 'change');
    edit(output(key), name);
  }
  await saveGraph();
  await perform('build');
  await wait('preview', () => enabled(c('confirm-submit')));
  const capsule = c('result').textContent.trim();
  c('confirm-submit').click();
  const seen = await readCards(capsule, '1.3.0');
  const history = await readHistory(seen);
  await observe({seen,history});
"""


@pytest.mark.parametrize('live_studio', [CURRENT], indirect=True, ids=['group-keys'])
def test_studio_exact_integer_captions_and_distinct_group_names(live_studio, tmp_path, record_property):
    observed = live_studio[0].get(timeout=60)
    assert 'seen' in observed, observed
    seen, history = observed['seen'], observed['history']
    path, = (tmp_path / 'data/analysis').glob('*/capsules/*/runs/*.json')
    record = json.loads(path.read_bytes())['record']
    assert seen['run'] == history['run'] == record['run_id']
    assert seen['capsule'] == history['capsule'] == record['capsule_id']
    assert {step['operator']['library_version'] for step in record['steps']} == {'1.3.0'}
    result = record['result']
    rows = [[key, '1', str(n), str(n)] for key, n in VALUES.items()]
    assert seen['rows'] == history['visible'] == history['rows'] == rows
    assert seen['preview'] == [x for row in rows[:3] for x in (row[0], row[3])]
    assert str(min(VALUES.values())) in seen['scale'] and str(max(VALUES.values())) in seen['scale']
    assert json.loads(seen['full']) == result and json.loads(history['table']) == record['steps'][0]['outputs']['groups']
    assert seen['report'] == history['report'] == result['report']
    assert seen['chart'] == history['chart'] == result['chart']
    assert seen['summary'].rstrip() == result['report'][:350].rstrip()
    for name, number in VALUES.items():
        assert f'"{name}"：有效值 1 个，合计 {number}，均值 {number}。' in seen['report']
    labels = [f'{key}: {n}' for key, n in VALUES.items()]
    bars = ElementTree.fromstring(seen['chart']).findall('{*}g')
    assert seen['legend'] == labels == [g.findtext('{*}title') for g in bars]
    assert 'X  <em>  = 2' in history['notes']
    record_property('studio_group_keys', json.dumps(dict(acceptance=False, script=_studio_script(live_studio),
                    run=seen['run'], capsule=seen['capsule'], rows=rows, scale=seen['scale'],
                    legend=labels, result=record['result_sha256'])))


def _historical(request):
    from test_tables_102_replay import _existing_workspace, _references

    root = request.getfixturevalue('tmp_path')
    accounts = Accounts(root / 'data', root / 'secrets')
    actor, = accounts.list(only='alice')
    workspace = Workspace(root / 'data', actor)
    _, _, records = _references()
    files = []
    for key, (record, data) in records.items():
        _existing_workspace(workspace, record, data)
        archive = b64encode(pack(data['plan.json'])).decode('ascii')
        files.append(dict(key=key, id=record['capsule_id'], file=archive, run=record['run_id']))
    return DRIVER + VIEWS + r"""
  const dialog = c('review-dialog'), visible = enabled;
  const version = op('table.group').dataset.version;
  check(version === '1.3.0', 'current library available');
  const cases = """ + json.dumps(files).replace('<', r'\u003c') + ';\n' + FILES + r"""
  const runs = [], commands = [], request = win.fetch;
  win.fetch = (url, init) => {
    if (url === '/api/execute') commands.push(JSON.parse(init.body).command);
    return request(url, init);
  };
  for (const {key,id,file,run} of cases) {
    c('open-capsule').click();
    await wait('open exchange', () => view('browse') && canPick());
    selectFile(fromBase64(file), id + '.opcapsule');
    c('read-file').click();
    await wait('inspect historical archive', () => view('inspect') && visible(c('close-review')));
    check(!c('import-plan') && !c('confirm-submit') && /只读|Read only/.test(dialog.innerText) &&
      /无法导入或运行|Import and execution are unavailable/.test(c('review-note').innerText),
      'read only preview without import or execution');
    const operators = dialog.querySelector('details > ul');
    operators.parentElement.querySelector('summary').click();
    check(dialog.innerText.includes(id) && operators.children.length === 3 &&
      [...operators.children].every(el => el.innerText.includes('tables@1.0.2')), 'historical preview');
    c('close-review').click();
    c('open-capsule').click();
    const row = () => q('[data-capsule-run="' + run + '"]');
    await wait('saved history', () => view('browse') && row());
    check(choices().find(el => el.dataset.frozen === id).disabled, 'no historical run button');
    row().closest('details').open = true;
    row().click();
    const item = await readCards(id, '1.0.2');
    check(item.run === run && !c('rerun') && !c('resume') && enabled(c('export')), 'original run only');
    const steps = [...c('steps').querySelectorAll('summary')].map(el => el.textContent);
    runs.push({...item,key,steps});
    check(op('table.group').dataset.version === version && !revision() && !saves.length && !builds.length,
      'preserved the current library and local draft');
  }
  for (const run of runs) run.history = await readHistory(run);
  await observe({version,runs,commands});
"""


@pytest.mark.skipif(not os.getenv('OPERONSI_TEST_TABLES_102_PEER'), reason='Requires archived 1.0.2 exports')
@pytest.mark.parametrize('live_studio', [_historical], indirect=True, ids=['tables-102'])
def test_studio_inspects_frozen_groups_without_import_or_execution(live_studio, tmp_path, record_property):
    from test_tables_102_replay import _references

    proof, _, records = _references()
    observed = live_studio[0].get(timeout=90)
    assert 'runs' in observed, observed
    assert len(observed['runs']) == len(records) == 3
    assert observed['commands'].count('analysis.inspect-capsule') == len(records)
    assert not {'analysis.import-capsule', 'analysis.submit', 'analysis.run', 'analysis.delegate',
                'analysis.group', 'analysis.build', 'analysis.save'}.intersection(observed['commands'])
    assert {item['key'] for item in observed['runs']} == records.keys()
    evidence = []
    for seen in observed['runs']:
        original, data = records[seen['key']]
        cap, run = seen['capsule'], seen['run']
        root, = (tmp_path / 'data/analysis').glob(f'*/capsules/{cap}')
        assert (root / 'plan.json').read_bytes() == data['plan.json']
        path, = (root / 'runs').glob('*.json')
        record = json.loads(path.read_bytes())['record']
        assert run == original['run_id'] and record == original and path.read_bytes() == data['record.json']
        result = original['result']
        assert json.loads(seen['full']) == result
        history = seen['history']
        assert history['capsule'] == cap and history['run'] == run
        assert seen['report'] == history['report'] == data['report.txt'].decode()
        assert seen['chart'] == history['chart'] == data['chart.svg'].decode()
        assert history['table'] == data['groups.json'].decode()
        assert history['visible'] == history['rows']
        bars = ElementTree.fromstring(result['chart']).findall('{*}g')
        assert seen['legend'] == [g.findtext('{*}title') for g in bars]
        labels = [row['group'] for row in result['groups']]
        assert [row[0] for row in seen['rows']] == [row[0] for row in history['rows']] == labels
        assert len(seen['steps']) == 3 and all('tables@1.0.2' in label for label in seen['steps'])
        evidence.append(dict(case=seen['key'], capsule=cap, run=run, original=original['run_id'],
                             steps=seen['steps'], result=record['result_sha256'],
                             plan=sha256(data['plan.json']).hexdigest()))
    record_property('studio_legacy_groups', json.dumps(dict(acceptance=False, script=_studio_script(live_studio),
                    source=proof['package'], installed=observed['version'], runs=evidence, commands=observed['commands'])))
