"""Exercise column choices on real graph revisions under docs/protocol/{graph,capsule-run}.md."""

import csv
from hashlib import sha256
from io import StringIO
import json

import pytest

from operonsi.capsules import frozen, interpreter, validation
from scripts.build_operator_runtime import runtime_declaration
from test_studio_analysis_live import live_studio, studio_chrome
from test_studio_canvas_capsule_live import runtime
from test_studio_canvas_validation_live import DRIVER, _alice
from test_studio_operator_catalog_live import official_library, tables


READER = DRIVER + r"""
  const editor = () => control('[data-params-json]');
  const params = () => JSON.parse(editor().value);
  const read = async (text = original, suffix = '.csv') => {
    op('operonsi-seed.read_table').click();
    check(!raw().value && !port('text') && !control('[data-input-text],[data-choose-columns]'),
      'reader only exposes a file path');
    await bindFixture('text', text, suffix);
    check(raw().title.startsWith('SHA-256 ') && !param('format').value, 'binding has no implicit layout');
  };
  const writeParams = values => {
    const advanced = control('.canvas-advanced');
    if (!advanced.open) advanced.querySelector('summary').click();
    edit(editor(), JSON.stringify(values));
    editor().dispatchEvent(new win.Event('change', {bubbles:true}));
  };
"""


def _record(fields, sep=','):
    stream = StringIO(newline='')
    csv.writer(stream, delimiter=sep).writerow(fields)
    return stream.getvalue()


def _case(layout):
    sep = '\t' if layout.startswith('tsv') else ','
    header = 'no_header' not in layout
    labels = ['<b>sid</b>', 'visit,code', 'n"obs', 'first\r\nline', 'value', 'missing_code']
    params = dict(format=layout)
    if not header:
        if sep == ',':
            labels = [f'column_{i}' for i in range(1, 7)]
        else:
            labels[3] = 'line\tkey'
            params['column_names'] = _record(labels).removesuffix('\r\n')
    rows = [['001', 'NA', '9007199254740993', 'A\r\nB', '', '<i>omit</i>'],
            ['1', '1.0', '9007199254740992', 'A\nB', '5.25', '2'],
            ['001', '00', '-9007199254740993', 'A\rB', '0', '3']]
    text = '\ufeff' + (_record(labels, sep) if header else '') + ''.join(_record(row, sep) for row in rows)
    return dict(text=text, params=params, labels=labels, rows=rows)


def _select(layout):
    source = _case(layout)
    labels = source["labels"]
    source["params_after"] = dict(source["params"], columns=_record([labels[i] for i in (2, 4)])[:-2],
                                  info_columns=_record([labels[i] for i in (0, 1, 3)])[:-2])
    return READER + 'const data = ' + json.dumps(source) + r""";
  await read(data.text, data.params.format.startsWith('tsv') ? '.tsv' : '.csv');
  writeParams(data.params);
  const zh = c('inspector').innerText;
  check(zh.includes('大整数') && zh.includes('数值测量列') && zh.includes('文本注释列'), 'Chinese labels');
  await workspacePage('preferences');
  edit(q('#lang'), 'en', 'change');
  let releaseCatalog;
  const fetchBeforeReturn = win.fetch;
  win.fetch = async (url, init) => {
    const reply = await fetchBeforeReturn.call(win, url, init);
    if (url === '/api/execute' && JSON.parse(init.body).command === 'analysis.discover')
      await new Promise(resolve => { releaseCatalog = resolve; });
    return reply;
  };
  await workspacePage('canvas');
  await wait('catalog refresh', () => releaseCatalog);
  check(!enabled(editor()) && !enabled(c('save')), 'no stale edits during catalog refresh');
  win.fetch = fetchBeforeReturn;
  releaseCatalog();
  await wait('English guidance', () => enabled(op('operonsi-seed.read_table')) &&
    c('inspector').innerText.includes('large integers'));
  const en = c('inspector').innerText;
  check(!param('representation').value && en.includes('Numeric columns') &&
    en.includes('Text annotations'), 'English labels and no implicit counts');
  const savedBefore = await saveGraph();
  const before = editor().value;
  writeParams(data.params_after);
  const selected = editor().value;
  check(!revision() && !Object.hasOwn(params(), 'representation') && !builds.length && saves.length === 1,
    'one local edit without sending the input');
  menuAction('undo');
  node('n1').click();
  check(revision() === savedBefore && editor().value === before, 'undo both columns together');
  menuAction('redo');
  node('n1').click();
  check(!revision() && editor().value === selected, 'redo both columns together');
  if (data.labels[3].includes('\r')) {
    const area = param('info_columns');
    area.setSelectionRange(0, 0);
    area.dispatchEvent(new win.InputEvent('beforeinput', {bubbles:true, inputType:'insertText', data:' '}));
    area.setRangeText(' ', 0, 0, 'end');
    area.dispatchEvent(new win.InputEvent('input', {bubbles:true, inputType:'insertText', data:' '}));
    check(params().info_columns === ' ' + JSON.parse(selected).info_columns, 'keep CRLF in unedited names');
    menuAction('undo');
    node('n1').click();
    check(editor().value === selected, 'undo manual edit');
  }
  const saved = await saveGraph();
  check(await saveGraph() === saved && editor().value === selected, 'resaving preserves the revision');
  const capsule = await build();
  check(!JSON.stringify(saves).includes('9007199254740993') && builds.length === 1 &&
    builds[0].binding_sha256 && !builds[0].inputs && !Object.keys(builds[0].files).length, 'bound files only');
  await observe({savedBefore, saved, capsule, selected:params()});
"""


LAYOUTS = ('csv_header', 'tsv_header', 'csv_no_header', 'tsv_no_header')


@pytest.mark.parametrize('live_studio,layout', [(_select(k), k) for k in LAYOUTS], indirect=['live_studio'], ids=LAYOUTS)
def test_column_selection_and_replay(runtime, official_library, live_studio, layout, tmp_path, record_property):
    seen = live_studio[0].get(timeout=50)
    assert 'capsule' in seen, seen
    source = _case(layout)
    labels, rows = source['labels'], source['rows']
    info = [labels[i] for i in (0, 1, 3)]
    features = [labels[i] for i in (2, 4)]
    params = dict(source['params'], info_columns=_record(info)[:-2], columns=_record(features)[:-2])
    assert seen['selected'] == params
    with _alice(live_studio[3], tmp_path) as api:
        binding = dict(library_id='operonsi-seed', library_version='2.7.1', operator_id='operonsi-seed.read_table')
        details, = api('discover', **binding)['operator_descriptions']
        assert binding.items() <= details.items()
        help_text = details['parameter_help']
        assert '大整数' in help_text['columns']['zh'] and 'large integers' in help_text['columns']['en']
        assert all('001' in help_text['info_columns'][lang] for lang in ('zh', 'en'))
        assert [c['value'] for c in help_text['representation']['choices']] == ['counts']
        old, = api('show', revision=seen['savedBefore'])['graph']['nodes']
        assert old['params'] == source['params']
        result = api('run', capsule=seen['capsule'], retain_forms=True)
    path, = (tmp_path / 'data/analysis').glob('*/capsules/*/runs/*.json')
    plan = json.loads((path.parent.parent / 'plan.json').read_bytes())
    graph, raw, operators = frozen.verify(plan, check_operators=interpreter.check_trusted)
    record = json.loads(path.read_bytes())['record']
    interpreter.verify_record(record, graph, operators)
    assert result['run_id'] == record['run_id'] and record['status'] == 'succeeded'
    assert record['revision'] == seen['saved'] and record['capsule_id'] == seen['capsule']
    assert record['retain_forms'] and record['result'] == {} and raw == {'source1': source['text']}
    (meta, _), = operators.values()
    assert runtime_declaration().items() <= meta.items()
    assert graph['nodes'][0]['params'] == params
    expected = dict(dims=['sample', 'feature'],
                    data=[[int(row[2]), float(row[4]) if row[4] else None] for row in rows],
                    labels=dict(sample={str(i): i for i in range(3)}, feature=dict(zip(features, range(2)))),
                    info={'missing_code': None, **{labels[i]: [row[i] for row in rows] for i in (0, 1, 3)}},
                    axis_info={'sample': info})
    form = record['steps'][0]['outputs']['form']
    assert form == expected and type(form['data'][0][0]) is int
    record_property('table_columns', validation.canonical(dict(
        scope='Studio column selection and one retained reader Form', acceptance=False, layout=layout,
        wheel=official_library[1]['sha256'], source=source, raw_sha256=sha256(source['text'].encode()).hexdigest(),
        expected=expected, hints=help_text, seen=seen, record=record)).decode())


MANUAL = READER + r"""
  await read('id,a,b,c,team,name\n001,2,3,4,G,X\n');
  edit(param('format'), 'csv_header');
  edit(param('columns'), ' "b", a ');
  edit(param('info_columns'), 'team, id');
  edit(param('representation'), 'counts');
  const initial = editor().value, saved = await saveGraph();
  check(editor().value === initial && revision() === saved, 'keep manual quoting and order');
  edit(param('columns'), 'b,a,c');
  edit(param('info_columns'), 'team,id,name');
  check(params().representation === 'counts', 'retain explicit count confirmation');
  const keep = editor().value;
  control('[data-unset="info_columns"]').click();
  check(!Object.hasOwn(params(), 'info_columns'), 'unset annotations');
  menuAction('undo');
  node('n1').click();
  check(editor().value === keep, 'undo unset');
  control('.canvas-advanced summary').click();
  edit(editor(), '{"columns":');
  editor().dispatchEvent(new win.Event('change', {bubbles:true}));
  check(param('columns').disabled && c('save').disabled && editor().value === '{"columns":', 'draft preserved');
  control('[data-discard-params]').click();
  check(editor().value === keep && enabled(param('columns')), 'discard resets controls');
  edit(param('format'), 'json');
  check(c('save').disabled && !raw().validity.valid && enabled(param('info_columns')), 'CSV conflicts with JSON');
  edit(param('format'), 'csv_header');
  const savedAfter = await saveGraph(), capsule = await build();
  await observe({saved, savedAfter, capsule});
"""


@pytest.mark.parametrize('live_studio', [MANUAL], indirect=True, ids=['manual-order'])
def test_manual_order_and_json_draft(runtime, official_library, live_studio, tmp_path, record_property):
    seen = live_studio[0].get(timeout=50)
    assert 'capsule' in seen, seen
    with _alice(live_studio[3], tmp_path) as api:
        previous, = api('show', revision=seen['saved'])['graph']['nodes']
        assert previous['params']['columns'] == ' "b", a ' and previous['params']['info_columns'] == 'team, id'
        record = api('run', capsule=seen['capsule'], retain_forms=True)
    form = record['steps'][0]['outputs']['form']
    assert record['revision'] == seen['savedAfter'] != seen['saved']
    assert form['data'] == [[3, 2, 4]] and form['labels']['feature'] == {'b': 0, 'a': 1, 'c': 2}
    assert form['axis_info'] == {'sample': ['team', 'id', 'name']}
    assert form['info'] == {'missing_code': None, 'representation': 'counts', 'team': ['G'], 'id': ['001'], 'name': ['X']}
    record_property('manual_order', validation.canonical(dict(seen=seen, record=record, acceptance=False)).decode())


INVALID = READER + r"""
  await read();
  edit(param('format'), 'csv_header');
  edit(param('columns'), 'x');
  edit(param('info_columns'), 'id');
  const before = editor().value, path = raw().value, rejected = [];
  for (const invalid of ['x.tsv', 'x.json', 'x.mtx', 'a.txt', 'no-extension', 'table.csv.zip']) {
    edit(raw(), invalid);
    check(!raw().validity.valid && c('build').disabled && c('save').disabled && editor().value === before,
      'reject mismatched extension ' + invalid);
    raw().dispatchEvent(new win.KeyboardEvent('keydown', {key:'Escape',bubbles:true}));
    check(raw().value === path && raw().validity.valid && !c('save').disabled, 'restore original binding');
    rejected.push(invalid);
  }
  check(!enabled(param('column_names')), 'hide unused names for a header');
  edit(param('format'), 'csv_no_header');
  edit(param('column_names'), 'id,x');
  edit(param('format'), 'csv_header');
  check(enabled(param('column_names')), 'allow stale names to be unset');
  control('[data-unset="column_names"]').click();
  check(!enabled(param('column_names')) && !saves.length && !builds.length, 'no file contents sent');
  await observe({rejected, params:params()});
"""


@pytest.mark.parametrize('live_studio', [INVALID], indirect=True, ids=['invalid'])
def test_invalid_file_names_preserve_parameters(official_library, live_studio, record_property):
    seen = live_studio[0].get(timeout=50)
    assert 'rejected' in seen and len(set(seen['rejected'])) == 6, seen
    assert seen['params'] == dict(format='csv_header', columns='x', info_columns='id')
    record_property('invalid_paths', json.dumps(seen))


SWITCH = READER + r"""
  await read();
  edit(param('format'), 'csv_header');
  edit(param('columns'), 'z');
  edit(param('info_columns'), 'private');
  const previous = raw().value, config = editor().value;
  await observe({lease:'server'});
  await selectServer(control('[data-server-input]'), 'columns.csv');
  check(raw().value === 'columns.csv' && !control('[data-input-text]') && !c('inspector').innerText.includes('001,2'),
    'select without reading contents in browser');
  check(editor().value === config && !node('input.source2'), 'reuse existing edge');
  menuAction('undo');
  node('n1').click();
  check(raw().value === previous && editor().value === config, 'undo file change');
  menuAction('redo');
  node('n1').click();
  check(raw().value === 'columns.csv' && editor().value === config, 'redo file change');
  await bindPath('', 'text');
  check(!raw().value && c('build').disabled, 'unbound readers cannot build');
  await observe({saves, builds});
"""


@pytest.mark.parametrize('live_studio', [SWITCH], indirect=True, ids=['switch'])
def test_column_parameters_follow_connected_input(official_library, live_studio, tmp_path):
    from operonsi.analysis import Workspace
    from test_analysis_files import put
    observed, resume, accounts, _ = live_studio
    assert observed.get(timeout=45) == {'lease': 'server'}
    ws = Workspace(accounts.data_root, accounts._peer_account('alice'), root=tmp_path)
    put(ws, 'columns.csv', b'private,z\n001,2\n')
    resume.set()
    assert observed.get(timeout=45) == dict(saves=[], builds=[])
