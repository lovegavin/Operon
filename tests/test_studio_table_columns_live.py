"""Exercise column choices on real graph revisions under docs/protocol/{graph,capsule-run}.md."""

import csv
from hashlib import sha256
from io import StringIO
import json

import pytest

from operon.capsules import frozen, interpreter, validation
from scripts.build_operator_runtime import runtime_declaration
from test_studio_analysis_live import live_studio, studio_chrome
from test_studio_canvas_capsule_live import runtime
from test_studio_canvas_validation_live import DRIVER, _alice
from test_studio_operator_catalog_live import official_library, tables


PICKER = DRIVER + r"""
  const button = () => control('[data-choose-columns]');
  const note = () => control('[data-columns-note]').textContent;
  const dialog = () => control('dialog.table-columns[open]');
  const fields = () => [...dialog().querySelectorAll('tbody select')];
  const action = key => dialog().querySelector('[data-' + key + ']');
  const editor = () => control('[data-params-json]');
  const params = () => JSON.parse(editor().value);
  const apply = () => {
    check(enabled(action('apply')), 'applicable choices');
    action('apply').click();
    check(!dialog(), 'return to graph');
  };
  const open = () => {
    check(enabled(button()), 'column picker available ' + note());
    button().click();
    check(dialog()?.matches(':modal'), 'column dialog ' + note());
    check(dialog().scrollWidth <= dialog().clientWidth + 1, 'no horizontal scrolling');
    return fields();
  };
  const read = () => {
    op('operon-seed.read_table').click();
    check(button().disabled && note().includes('连接'), 'unbound reader');
    edit(port('text'), 'input.csv1', 'change');
    check(button().disabled && note().includes('CSV'), 'no default layout');
  };
  const upload = (file) => {
    const picker = control('[data-input-file]'), transfer = new win.DataTransfer();
    transfer.items.add(file);
    picker.files = transfer.files;
    picker.dispatchEvent(new win.Event('change', {bubbles:true}));
    return picker;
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
    return PICKER + 'const data = ' + json.dumps(_case(layout)) + r""";
  const picker = upload(new win.File([data.text], 'local-only.txt'));
  await wait('file retained', () => !picker.isConnected && raw().value.startsWith('\ufeff'));
  read();
  for (const [key, value] of Object.entries(data.params)) edit(param(key), value);
  const zh = button().textContent.trim();
  check(zh.includes('选择列') && c('inspector').innerText.includes('大整数') &&
    c('inspector').innerText.includes('数值测量列') && c('inspector').innerText.includes('文本注释列'), 'Chinese guidance');
  await workspacePage('profile');
  edit(q('#lang'), 'en', 'change');
  await workspacePage('canvas');
  await wait('English guidance', () => enabled(op('operon-seed.read_table')) && enabled(button()) &&
    c('inspector').innerText.includes('large integers'));
  const en = button().textContent.trim();
  check(en.includes('Choose columns') && param('representation').value === '' &&
    c('inspector').innerText.includes('Numeric columns') && c('inspector').innerText.includes('Text annotations'),
    'English labels and no implicit counts');
  const savedBefore = await saveGraph();
  const before = editor().value;
  const choices = open();
  check(choices.length === 6 && choices.every(el => !el.value) && action('apply').disabled,
    'no classification from column names or values');
  check(choices[0].options[2].text === 'Text annotation' &&
    win.getComputedStyle(dialog().querySelector('tbody th')).textTransform === 'none',
    'translated choices keep case-sensitive names');
  const sample = [...dialog().querySelectorAll('tbody td:nth-child(2)')].map(cell => cell.textContent);
  check(sample[0] === '001' && sample[2] === '9007199254740993' && sample[5] === '<i>omit</i>' &&
    !dialog().querySelector('b, i'), 'literal preview');
  check(choices[5].options[2].disabled === (data.labels[5] === 'missing_code'), 'Form-wide annotation name');
  edit(choices[0], 'info', 'change');
  dialog().dispatchEvent(new win.KeyboardEvent('keydown', {key:'z', ctrlKey:true, bubbles:true}));
  action('cancel').click();
  check(!dialog() && editor().value === before && revision() === savedBefore, 'cancel preserves revision');
  const roles = open();
  for (const i of [0,1,3]) edit(roles[i], 'info', 'change');
  edit(roles[5], 'skip', 'change');
  action('fill').click();
  check(roles.map(o => o.value).join() === 'info,info,numeric,info,numeric,skip', 'remaining measurements');
  apply();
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
  open();
  apply();
  check(revision() === saved && editor().value === selected, 'no-op does not rewrite a revision');
  const capsule = await build();
  check(!JSON.stringify(saves).includes('9007199254740993') && !JSON.stringify(builds).includes('local-only') &&
    JSON.parse(builds[0].inputs).csv1 === data.text, 'file stays local until build, exact frozen bytes');
  await observe({savedBefore, saved, capsule, zh, en, sample, selected:params()});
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
    with _alice(live_studio[3]) as api:
        binding = dict(library_id='operon-seed', library_version='2.7.1', operator_id='operon-seed.read_table')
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
    assert record['retain_forms'] and record['result'] == {} and raw == {'csv1': source['text']}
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


MANUAL = PICKER + r"""
  edit(raw(), 'id,a,b,c,team,name\n001,2,3,4,G,X\n');
  read();
  edit(param('format'), 'csv_header');
  edit(param('columns'), ' "b", a ');
  edit(param('info_columns'), 'team, id');
  edit(param('representation'), 'counts');
  const initial = editor().value, saved = await saveGraph();
  const existing = open();
  check(existing.map(el => el.value).join() === 'info,numeric,numeric,skip,info,skip', 'manual roles');
  apply();
  check(editor().value === initial && revision() === saved, 'keep manual quoting and order');
  const changed = open();
  edit(changed[3], 'numeric', 'change');
  edit(changed[5], 'info', 'change');
  apply();
  check(params().columns === 'b,a,c' && params().info_columns === 'team,id,name' &&
    params().representation === 'counts', 'append only new columns and retain count confirmation');
  const keep = editor().value;
  for (const choice of open()) edit(choice, 'skip', 'change');
  check(action('apply').disabled && dialog().innerText.includes('至少'), 'require a measurement');
  edit(fields()[4], 'numeric', 'change');
  apply();
  check(params().columns === 'team' && !Object.hasOwn(params(), 'info_columns'), 'unset empty annotations');
  menuAction('undo');
  node('n1').click();
  check(editor().value === keep, 'undo unset');
  control('.canvas-advanced summary').click();
  edit(editor(), '{"columns":');
  editor().dispatchEvent(new win.Event('change', {bubbles:true}));
  check(button().disabled && note().includes('JSON') && c('save').disabled, 'lock during JSON editing');
  button().click();
  check(!dialog() && editor().value === '{"columns":', 'draft preserved');
  control('[data-discard-params]').click();
  check(editor().value === keep && enabled(button()), 'discard resets controls');
  edit(param('format'), 'json');
  check(button().disabled && note().includes('JSON') && enabled(param('info_columns')), 'manual JSON mode');
  edit(param('format'), 'csv_header');
  const savedAfter = await saveGraph(), capsule = await build();
  await observe({saved, savedAfter, capsule});
"""


@pytest.mark.parametrize('live_studio', [MANUAL], indirect=True, ids=['manual-order'])
def test_manual_order_and_json_draft(runtime, official_library, live_studio, record_property):
    seen = live_studio[0].get(timeout=50)
    assert 'capsule' in seen, seen
    with _alice(live_studio[3]) as api:
        previous, = api('show', revision=seen['saved'])['graph']['nodes']
        assert previous['params']['columns'] == ' "b", a ' and previous['params']['info_columns'] == 'team, id'
        record = api('run', capsule=seen['capsule'], retain_forms=True)
    form = record['steps'][0]['outputs']['form']
    assert record['revision'] == seen['savedAfter'] != seen['saved']
    assert form['data'] == [[3, 2, 4]] and form['labels']['feature'] == {'b': 0, 'a': 1, 'c': 2}
    assert form['axis_info'] == {'sample': ['team', 'id', 'name']}
    assert form['info'] == {'missing_code': None, 'representation': 'counts', 'team': ['G'], 'id': ['001'], 'name': ['X']}
    record_property('manual_order', validation.canonical(dict(seen=seen, record=record, acceptance=False)).decode())


INVALID = PICKER + r"""
  read();
  edit(param('format'), 'csv_header');
  const rejected = [];
  function reject(key, reason) {
    const before = editor().value;
    check(enabled(button()), 'editable before ' + key);
    button().click();
    check(!dialog() && note().includes(reason) && before === editor().value &&
      enabled(param('columns')) && enabled(param('info_columns')), 'reject ' + key + ' — ' + note());
    rejected.push(key);
  }
  for (const [key, value, reason] of [
    ['duplicate', 'id,id\n1,2', '唯一'], ['empty', 'id,\n1,2', '非空'],
    ['spaces', 'id, x\n1,2', '空白'], ['unclosed', '"id,x\n1,2', '闭合'],
    ['trailing', '"id"x,y\n1,2', '分隔符'], ['header-only', 'id,x\n', '数据'],
    ['length', 'id,x\n1,2,3\n', '列数'], ['blank-row', 'x\n\n1', '空行'],
    ['long', 'a'.repeat(513) + '\n1', '过长'], ['wide', 'x,'.repeat(256) + 'y\n1', '256']
  ]) {
    node('input.csv1').click();
    edit(raw(), value);
    node('n1').click();
    reject(key, reason);
  }
  node('input.csv1').click();
  edit(raw(), 'id,missing_code,x\n001,NA,2\n');
  node('n1').click();
  check(!enabled(param('column_names')), 'hide unused names for a header');
  edit(param('format'), 'csv_no_header');
  edit(param('column_names'), 'id,code,x');
  edit(param('format'), 'csv_header');
  check(enabled(param('column_names')), 'allow stale names to be unset');
  reject('names-with-header', 'column_names');
  edit(param('format'), 'tsv_no_header');
  reject('wrong-separator', '列数');
  control('[data-unset="column_names"]').click();
  edit(param('format'), 'csv_header');
  for (const [key, value] of [['missing','not_found'], ['repeat','x,x'], ['empty-selection',''],
      ['extra-record','id\nx'], ['quote','"x']]) {
    edit(param('columns'), value);
    reject(key, key === 'quote' ? '闭合' : key === 'empty-selection' || key === 'extra-record' ? '列表' : '列名');
  }
  edit(param('columns'), 'x');
  edit(param('info_columns'), 'x');
  reject('overlap', '重复');
  edit(param('info_columns'), 'missing_code');
  reject('reserved', '冲突');
  edit(param('info_columns'), 'id');
  const choices = open();
  check(choices[1].options[2].disabled && !choices[1].options[1].disabled, 'reserved only for annotations');
  action('cancel').click();
  check(!saves.length && !builds.length, 'nothing sent');
  await observe({rejected, params:params()});
"""


@pytest.mark.parametrize('live_studio', [INVALID], indirect=True, ids=['invalid'])
def test_unavailable_previews_preserve_parameters(official_library, live_studio, record_property):
    seen = live_studio[0].get(timeout=50)
    assert 'rejected' in seen and len(set(seen['rejected'])) == 19, seen
    assert seen['params'] == dict(format='csv_header', columns='x', info_columns='id')
    record_property('manual_fallback', json.dumps(seen))


SWITCH = PICKER + r"""
  addInput();
  let release;
  const file = new win.File(['late'], 'slow.csv');
  file.arrayBuffer = () => new Promise(done => { release = done; });
  upload(file);
  read();
  edit(param('format'), 'csv_header');
  edit(port('text'), 'input.csv2', 'change');
  check(button().disabled && note().includes('读取'), 'pending connected file');
  release(new TextEncoder().encode('id,x\n001,3\n').buffer);
  await wait('new input arrives while inspecting reader', () => enabled(button()));
  const second = open();
  check(second.map(choice => choice.getAttribute('aria-label')).join() === 'id,x', 'second input names');
  edit(second[0], 'info', 'change');
  edit(second[1], 'numeric', 'change');
  apply();
  edit(port('text'), 'input.csv1', 'change');
  button().click();
  check(!dialog() && note().includes('缺失') && params().columns === 'x', 'switch leaves manual choices intact');
  control('[data-unset="columns"]').click();
  control('[data-unset="info_columns"]').click();
  const first = open();
  check(first.map(choice => choice.getAttribute('aria-label')).join() === '门店,金额', 'use connected file only');
  edit(first[0], 'info', 'change');
  edit(first[1], 'numeric', 'change');
  action('cancel').click();
  edit(port('text'), '', 'change');
  check(!dialog() && button().disabled && note().includes('连接'), 'disconnect');
  node('input.csv1').click();
  edit(raw(), '');
  node('n1').click();
  edit(port('text'), 'input.csv1', 'change');
  check(button().disabled && note().includes('文件'), 'empty input');
  op('table.group').click();
  check(!button() && !dialog(), 'other readers use their own controls');
  await observe({saves, builds});
"""


@pytest.mark.parametrize('live_studio', [SWITCH], indirect=True, ids=['switch'])
def test_column_preview_follows_connected_input(official_library, live_studio):
    assert live_studio[0].get(timeout=45) == dict(saves=[], builds=[])
