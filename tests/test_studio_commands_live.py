"""Live Studio catalog entry for docs/protocol/graph.md and capsule.md."""

from hashlib import sha256
import json

import pytest

from operonsi import analysis, analysis_files
from test_stage_table_file import RAW
from test_studio_analysis_live import live_studio, studio_chrome
from test_studio_canvas_validation_live import numeric_library
from test_table_asset_downloads import published


FORM = r"""
  const w = doc.defaultView, el = id => doc.getElementById(id), arg = key => el('arg-' + key);
  const sent = [], send = w.fetch;
  w.fetch = (url, init) => {
    if (url === '/api/execute') sent.push(init.body);
    return send.call(w, url, init);
  };
  doc.querySelector('a[href="#/commands"]').click();
  await wait('commands', () => !el('page-commands').hidden && el('command-list').children.length);
  function choose(id) {
    const item = el('command-list').querySelector('[data-id="analysis.' + id + '"]');
    check(item, id);
    item.click();
  }
  async function submit() {
    const result = el('command-result');
    result.textContent = '';
    el('command-form').requestSubmit();
    await wait('submit ' + el('command-title').textContent,
               () => result.textContent && result.textContent !== 'running…');
    return result.textContent;
  }
  async function ok() {
    const text = await submit();
    check(text.startsWith('{'), text);
    const reply = JSON.parse(text);
    check(reply.ok, text.slice(0,220));
    return reply.result;
  }
  const calls = id => sent.filter(s => JSON.parse(s).command === 'analysis.' + id);
  function file(bytes) {
    const data = new w.DataTransfer();
    data.items.add(new w.File([bytes], 'chosen.csv', {type:'text/csv'}));
    arg('csv-file').files = data.files;
    arg('csv-file').dispatchEvent(new w.Event('change', {bubbles:true}));
  }
"""

FREEZE = FORM + r"""
  choose('discover');
  const graph = (await ok()).example.graph;
  graph.name = '部门: "sales"';
  const text = ' \n' + JSON.stringify(graph, null, 2) + '\n ';
  choose('save');
  arg('graph').value = text;
  arg('create_only').checked = true;
  const saved = await ok();
  const args = JSON.parse(calls('save')[0]).args;
  check(args.graph === text && args.create_only === true && !('base_revision' in args), 'string graph');
  choose('draft');
  check(arg('graph').matches('textarea[data-json-text]') && !arg('base_revision') && !arg('create_only'), 'create only');
  const draft = JSON.stringify({...graph, graph_id:'independent'}, null, 2);
  arg('graph').value = draft;
  const otherGraph = await ok();
  check(otherGraph.revision !== saved.revision && JSON.parse(calls('draft')[0]).args.graph === draft, 'draft graph');
  check(JSON.parse(await submit()).error.code === 'revision_conflict', 'repeating draft does not overwrite');
  choose('import-csv');
  const csv = '\ufeffgroup,value,note\r\n甲,3,"first\r\nsecond"\r\n乙,9,  \r\n';
  arg('path').value = '部门/sales.csv';
  arg('csv').value = 'must not override the file';
  file(csv);
  check(arg('csv').disabled && !calls('import-csv').length, 'local file selection');
  const metadata = await ok();
  check(JSON.parse(calls('import-csv')[0]).args.csv === csv, 'exact CSV bytes');
  choose('build-files');
  arg('revision').value = saved.revision;
  arg('files').value = JSON.stringify({csv:metadata}, null, 2);
  const built = await ok();
  check(typeof JSON.parse(calls('build-files')[0]).args.files === 'object', 'object not string');
  choose('build');
  const inputs = '\n  ' + JSON.stringify({csv}, null, 2) + '\n';
  arg('inputs').value = inputs;
  arg('revision').value = saved.revision;
  const direct = await ok();
  check(built.capsule_id === direct.capsule_id && JSON.parse(calls('build')[0]).args.inputs === inputs,
        'same exact inputs');
  choose('import-csv');
  arg('path').value = 'pasted.csv';
  const pasted = '  group,value\nA,8 \n\n';
  arg('csv').value = pasted;
  file(csv);
  arg('csv-clear').click();
  check(!arg('csv').disabled && !arg('csv-file').files.length, 'return to text');
  const other = await ok();
  check(JSON.parse(calls('import-csv')[1]).args.csv === pasted, 'exact text');
  await observe({metadata, other, capsule:built.capsule_id, saved:saved.revision});
"""


@pytest.mark.parametrize('live_studio', [FREEZE], indirect=True, ids=['files-and-raw-input'])
def test_studio_commands_freeze_exact_inputs(live_studio, record_property):
    observations, _, accounts, _ = live_studio
    event = observations.get(timeout=45)
    assert 'capsule' in event, event
    actor, = accounts.list(only='alice')
    ws = analysis.Workspace(accounts.data_root, actor)
    raw = '\ufeffgroup,value,note\r\n甲,3,"first\r\nsecond"\r\n乙,9,  \r\n'.encode()
    for key, path, content in [('metadata', '部门/sales.csv', raw), ('other', 'pasted.csv', b'  group,value\nA,8 \n\n')]:
        assert event[key] == dict(path=path, bytes=len(content), sha256=sha256(content).hexdigest())
        assert (analysis_files.directory(ws) / path).read_bytes() == content
    plan = json.loads((ws.capsules / event['capsule'] / 'plan.json').read_bytes())
    assert plan['manifest']['graph.json'] == event['saved']
    assert raw.decode() in plan['files'].values()
    record_property('commands_freeze', json.dumps(event, ensure_ascii=False))


GUARD = FORM + r"""
  const blocked = [];
  async function reject(name, value) {
    const n = sent.length;
    arg(name).value = value;
    const reason = await submit();
    check(reason && sent.length === n, 'rejected before sending: ' + value);
    blocked.push(reason);
  }
  choose('build-files');
  arg('revision').value = 'f'.repeat(64);
  for (const value of ['[]', 'null', '3', '"{}"', '{', '{"csv":1,"csv":2}',
      '{"csv":{"bytes":2,"byt\\u0065s":8}}', '{"a":[{"same":0,"same":1}]}',
      '{"csv":{"bytes":1e999}}', '{"x":0.100000000000000001}']) await reject('files', value);
  const literal = '{"csv":{"bytes":9007199254740993,"a":[5.0,5,1.125],"path":"a:b\\\"c\\\\d"}}';
  arg('files').value = literal;
  await submit();
  const posted = calls('build-files');
  check(posted.length === 1 && posted[0].includes('"files":' + literal), 'number tokens and quoted colons');
  choose('save');
  await reject('graph','{"nodes":[],"nodes":[1]}');
  choose('build');
  await reject('inputs','{"csv":"one","\\u0063sv":"two"}');
  choose('import-csv');
  arg('path').value = 'unused.csv';
  arg('csv').value = 'not a fallback';
  for (const bytes of [new Uint8Array([255, 255]), new Uint8Array(1048577), '', 'A\0B']) {
    file(bytes);
    const failure = await submit();
    check(failure.includes('UTF-8') && !calls('import-csv').length, 'rejected before copy');
    blocked.push(failure);
  }
  await observe({blocked,posted:posted[0]});
"""


@pytest.mark.parametrize('live_studio', [GUARD], indirect=True, ids=['object-and-file-validation'])
def test_studio_commands_validate_before_submitting(live_studio, record_property):
    observations, _, accounts, _ = live_studio
    event = observations.get(timeout=40)
    assert 'blocked' in event, event
    assert len(event['blocked']) == 16
    obj = json.loads(event['posted'])['args']['files']['csv']
    assert obj['bytes'] == 9007199254740993 and type(obj['bytes']) is int
    assert [type(v) for v in obj['a']] == [float, int, float]
    actor, = accounts.list(only='alice')
    ws = analysis.Workspace(accounts.data_root, actor)
    assert not analysis_files.directory(ws).exists() and not ws.list()['capsules']
    record_property('commands_guard', json.dumps(event, ensure_ascii=False))


STALE = FORM + r"""
  for (const step of ['switch', 'sign-out']) {
    choose('import-csv');
    arg('path').value = 'stale.csv';
    file('A,B\r\nx,1\r\n');
    const picker = arg('csv-file'), chosen = picker.files[0], read = chosen.arrayBuffer.bind(chosen);
    let release, reads = 0;
    const hold = new Promise(resolve => { release = resolve; });
    chosen.arrayBuffer = async () => { reads++; const raw = await read(); await hold; return raw; };
    el('command-form').requestSubmit();
    el('command-form').requestSubmit();
    await wait('read started', () => reads > 0);
    if (step === 'switch') {
      choose('files');
      await ok();
    } else {
      doc.querySelector('a[href="#/analysis"]').click();
      await wait('analysis before sign-out', () => !el('page-analysis').hidden);
      await logout();
      await login('Bob');
    }
    const prior = el('command-result').textContent;
    release();
    await wait('read ended', () => !picker.dataset.busy);
    check(reads === 1 && !calls('import-csv').length, 'no duplicate or stale import: ' + step);
    check(el('command-result').textContent === prior, 'no stale output');
  }
  await observe({imports:calls('import-csv').length});
"""


@pytest.mark.parametrize('live_studio', [STALE], indirect=True, ids=['selection-and-session'])
def test_studio_commands_drop_stale_reads(live_studio, record_property):
    observations, _, accounts, _ = live_studio
    event = observations.get(timeout=45)
    assert event == {'imports': 0}
    for user in ('alice', 'bob'):
        actor, = accounts.list(only=user)
        assert not analysis_files.directory(analysis.Workspace(accounts.data_root, actor)).exists()
    record_property('commands_stale_imports', event['imports'])


LOSSLESS_GRAPH_COMMAND = FORM + r"""
  choose('discover');
  const graph = (await ok()).example.graph;
  const reader = graph.nodes[0];
  graph.nodes = [reader, {
    id: 'count', inputs: {form: reader.id + '.form'},
    operator: {library_id:'prices', library_version:'2.0.0', operator_id:'prices.count'},
    params: 'NUMBERS'
  }];
  graph.outputs = {count: 'count.rows'};
  const numbers = '{"limit":9007199254740993,"threshold":5.0,"zero":-0.0,"__proto__":' + '9'.repeat(320) + '}';
  const source = JSON.stringify(graph, null, 2).replace('"NUMBERS"', numbers);
  choose('export-graph');
  check(arg('graph').tagName === 'TEXTAREA', 'multiline export');
  arg('graph').value = source;
  const portable = (await ok()).document;
  check(JSON.parse(calls('export-graph')[0]).args.graph === source, 'exact export request');
  choose('import-graph');
  check(arg('document').tagName === 'TEXTAREA', 'multiline import');
  arg('document').value = portable;
  const imported = await submit();
  check(JSON.parse(calls('import-graph')[0]).args.document === portable, 'exact import request');
  choose('save');
  arg('graph').value = source;
  arg('create_only').checked = true;
  const saved = await submit();
  choose('show');
  arg('revision').value = JSON.parse(saved).result.revision;
  const shown = await submit();
  await observe({source, portable, imported, saved, shown});
"""


@pytest.mark.parametrize('live_studio', [LOSSLESS_GRAPH_COMMAND], indirect=True,
                         ids=['lossless-graph-command-json'])
def test_studio_command_page_preserves_graph_number_tokens(numeric_library, live_studio, record_property):
    observations, _, accounts, _ = live_studio
    event = observations.get(timeout=45)
    assert 'shown' in event, event
    source = json.loads(event['source'])
    workspace = analysis.Workspace(accounts.data_root, accounts.list(only='alice')[0])
    assert workspace.export_graph(event['source'])['document'] == event['portable']
    revision = json.loads(event['saved'])['result']['revision']
    original = json.dumps(source['nodes'][1]['params'], sort_keys=True)
    for name in ('imported', 'saved', 'shown'):
        reply = json.loads(event[name])
        assert reply['ok'], reply
        assert json.dumps(reply['result']['graph']['nodes'][1]['params'], sort_keys=True) == original, name
    assert json.dumps(workspace.show(revision)['graph']['nodes'][1]['params'], sort_keys=True) == original
    record_property('studio_command_graph_numbers', json.dumps({
        'revision': revision, 'document_sha256': sha256(event['portable'].encode()).hexdigest(),
        'parameter_sha256': sha256(original.encode()).hexdigest(),
        'views': ['export-graph', 'import-graph', 'save', 'show'],
    }))


STAGE = FORM + r"""
  choose('group');
  const csv = '\ufeff"store\nname",value\r\nA,3\r\nA,7\r\n';
  file(csv);
  arg('group').value = 'store\nname';
  arg('value').value = 'value';
  const grouped = await ok();
  const request = JSON.parse(calls('group')[0]).args;
  check(request.csv === csv && request.group === 'store\nname', 'multiline headers');
  doc.querySelector('a[href="#/analysis"]').click();
  await wait('analysis before changing role', () => !el('page-analysis').hidden);
  await logout();
  await login('Owner');
  doc.querySelector('a[href="#/commands"]').click();
  await wait('owner commands', () => !el('page-commands').hidden && el('command-list').children.length);
  choose('assets');
  const info = (await ok()).files.find(f => f.id === 'm49_regions');
  const source = await (await fetch('/downloads/m49-regions.csv')).arrayBuffer();
  check(source.byteLength === 68 && info, 'published M49');
  choose('stage-file');
  arg('path').value = 'lookup.csv';
  arg('sha256').value = info.selector.sha256;
  const changed = new Uint8Array(source.slice(0));
  changed[0] = 88;
  file(changed);
  check((await submit()).includes('M49') && !calls('stage-file').length, 'blocked local mismatch');
  file(source);
  const staged = await ok();
  check(calls('stage-file').length === 1 && !calls('link').length, 'single explicit stage');
  await observe({staged, grouped:grouped.capsule_id});
"""


@pytest.mark.parametrize('live_studio', [STAGE], indirect=True, ids=['group-and-stage'])
def test_studio_commands_multiline_columns_and_reference(published, live_studio, record_property):
    observations, _, accounts, _ = live_studio
    event = observations.get(timeout=45)
    assert 'staged' in event, event
    assert event['staged'] == dict(path='lookup.csv', bytes=len(RAW), sha256=sha256(RAW).hexdigest(), created=True)
    assert (accounts.workspace_directory(accounts.data_root, 'owner') / 'lookup.csv').read_bytes() == RAW
    actor, = accounts.list(only='alice')
    ws = analysis.Workspace(accounts.data_root, actor)
    run, = ws.list()['capsules'][0]['runs']
    result = ws.result(event['grouped'], run)
    assert result['status'] == 'succeeded'
    record_property('commands_group_stage', json.dumps(event))
