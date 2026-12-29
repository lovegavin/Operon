"""Studio file exchange under docs/protocol/{graph,capsule,capsule-run}.md."""

import json
from hashlib import sha256
import time

import pytest

from operon.analysis import Workspace
from operon.capsules import frozen
from operon.capsules.exchange import unpack
from runtime_assets import install
from test_studio_analysis_live import live_studio, studio_chrome
from test_studio_canvas_capsule_live import runtime
from test_studio_canvas_validation_live import DRIVER, numeric_library
from test_studio_operator_catalog_live import official_library, tables


FILE_DRIVER = DRIVER + r"""
  const select = (input, content, filename) => {
    const data = new win.DataTransfer();
    data.items.add(new win.File([content], filename));
    input.files = data.files;
    input.dispatchEvent(new win.Event('change', {bubbles:true}));
  };
"""


INVALID_BINDINGS = FILE_DRIVER + r"""
  group();
  op('chart.bar').click();
  edit(port('groups'), 'n1.form', 'change');
  const saved = await saveGraph(), capsule = await build();
  const base = JSON.parse(saves[0].graph);
  delete base.inputs.csv1.file;
  node('input.csv1').click();
  let confirmations = 0;
  win.confirm = () => { confirmations++; return false; };
  const messages = [];
  const cases = [
    [g => g.nodes[1].params.groups = 'private-value', 'n2.params', 'n2.inputs', '输入端口', 'Bind'],
    [g => g.nodes[1].params.format = 'private-value', 'n2.params', '', '没有参数', 'Declared parameters'],
    [g => g.nodes[1].inputs.groups = 'n1.Form', 'n2.inputs.groups', 'n1.form', '大小写', 'including case'],
    [g => delete g.nodes[1].inputs.groups, 'n2.inputs', 'groups', '需要连接', 'Required input ports'],
    [g => g.nodes[1].operator.library_version = '0.0.1', 'n2', '0.0.1', '算子库', 'unavailable operator'],
    [g => g.outputs.bad = 'n1.form', 'graph.outputs.bad', 'n2.svg', '写出器', 'writer output'],
    [g => g.nodes[0].inputs.csv = 'input.csv1.Form', 'n1.inputs.csv', 'input.<ID>', '点号', 'one period'],
    [g => g.outputs.bad = 'node.n2.svg', 'graph.outputs.bad', 'writer.port', '点号', 'one period'],
    [g => {
      g.nodes.push({...JSON.parse(JSON.stringify(g.nodes[0])), id: 'n0'});
      g.nodes[1].params.groups = 'private-value';
      g.nodes[0].inputs.csv = 'n0.form';
      g.nodes[1].inputs.groups = 'n1.Form';
      g.outputs.bad = 'n1.form';
    }, 'n2.params', 'graph.outputs.bad', '写出器', 'writer output'],
  ];
  for (const locale of ['zh', 'en']) {
    if (q('#lang').value !== locale) {
      await workspacePage('profile');
      edit(q('#lang'), locale, 'change');
      await workspacePage('canvas');
      await wait('translated draft', () => enabled(raw()) && enabled(c('submit')));
    }
    for (const [mutate, where, target, zh, en] of cases) {
      const bad = JSON.parse(JSON.stringify(base));
      mutate(bad);
      select(c('graph-file'), JSON.stringify(bad), 'invalid.opgraph');
      await wait('failed import', () => !q('#page-canvas').inert);
      const result = c('result'), message = result.textContent;
      check(!result.hidden && message.includes(where) && message.includes(target) &&
        message.includes(locale === 'zh' ? zh : en) && !message.includes('private-value'),
        locale + ' error for ' + where + ' : ' + message);
      if (bad.nodes[1].params.groups && bad.outputs.bad) {
        const lines = message.split('\n');
        check(lines.length === 4 && lines.every((s, i) => s.startsWith((i + 1) + '. ')) &&
          lines[1].includes('n1.inputs.csv') && lines[1].includes('input.csv1') &&
          lines[2].includes('n2.inputs.groups') && lines[2].includes('n1.form') &&
          lines[3].includes('n2.svg') && win.getComputedStyle(result).whiteSpace === 'pre-line',
          'separate binding errors in ' + locale + ' : ' + message);
      }
      messages.push(message);
      check(revision() === saved && raw().value === original && enabled(c('submit')) &&
        !confirmations && saves.length === 1 && builds.length === 1, 'preserved original draft and preview');
    }
  }
  await observe({saved, capsule, messages});
"""


@pytest.mark.parametrize("live_studio", [INVALID_BINDINGS], indirect=True, ids=["invalid-bindings"])
def test_studio_explains_invalid_graph_bindings_in_both_languages(live_studio, tmp_path, record_property):
    observations, _, accounts, _ = live_studio
    seen = observations.get(timeout=45)
    assert len(seen.get("messages", [])) == 18, seen
    alice = Workspace(tmp_path / "data", accounts.list(only="alice")[0])
    assert alice.show(seen["saved"])["graph"]["nodes"][1]["inputs"] == {"groups": "n1.form"}
    assert len(alice.list()["graphs"]) == len(alice.list()["capsules"]) == 1
    assert alice.list()["capsules"][0]["runs"] == []
    record_property("invalid_graph_imports", json.dumps(seen, ensure_ascii=False))


EXCHANGE = FILE_DRIVER + r"""
  const privateName = 'private-original.csv', initial = '00000001,41\n';
  const incoming = '001,2\r\n1,8\r\n9007199254740993,4\r\n';
  edit(raw(), initial);
  edit(control('[data-input-name]'), privateName);
  op('operon-seed.read_table').click();
  edit(port('text'), 'input.csv1', 'change');
  edit(param('format'), 'csv_no_header');
  edit(param('column_names'), 'id,value');
  edit(param('info_columns'), 'id');
  op('operon-seed.to_csv').click();
  edit(port('form'), 'n1.form', 'change');
  edit(output('csv'), 'table');
  const old = await saveGraph(), oldCapsule = await build();
  const requests = [], api = win.fetch;
  win.fetch = (path, init) => {
    if (path === '/api/execute' && init.body.includes('-graph"')) requests.push(init.body);
    return api.call(win, path, init);
  };
  let href, name;
  const anchorClick = win.HTMLAnchorElement.prototype.click;
  win.HTMLAnchorElement.prototype.click = function() {
    if (this.download.endsWith('.opgraph')) { href = this.href; name = this.download; }
    return anchorClick.call(this);
  };
  menuAction('export-graph');
  await wait('export done', () => !q('#page-canvas').inert);
  check(href && name === 'branch.opgraph', 'download graph: ' + c('result').textContent);
  const text = await (await win.fetch(href)).text(), docGraph = JSON.parse(text);
  check(!text.includes(privateName) && !text.includes('00000001') &&
    JSON.stringify(docGraph.inputs) === '{"csv1":{"type":"text"}}' &&
    docGraph.outputs.table === 'n2.csv' && docGraph.nodes[1].inputs.form === 'n1.form',
    'logical graph, no source data or local names');
  check(revision() === old && enabled(c('submit')), 'export leaves built capsule available');
  const upload = async (content, filename = name) => {
    select(c('graph-file'), content, filename);
    await wait('import complete', () => !q('#page-canvas').inert);
  };
  let confirmations = 0;
  win.confirm = () => { confirmations++; return false; };
  node('input.csv1').click();
  for (const [content, filename] of [
    [text, 'wrong.opcapsule'], [new Uint8Array([255]), name], [' '.repeat(65537), name],
    [text.replace('n1.form', 'n1.removed'), name],
    [text.replace('"type":"text"', '"type":"text","file":"leak.csv"'), name],
  ]) {
    await upload(content, filename);
    check(revision() === old && raw().value === initial && enabled(c('submit')) &&
      !c('result').hidden && !confirmations, 'reject invalid import without replacing draft');
  }
  const picker = c('graph-file');
  check(picker.accept === '.opgraph', 'only graph files accepted');
  let picked = false;
  picker.onclick = event => { event.preventDefault(); picked = true; };
  menuAction('import-graph');
  check(picked, 'import launches graph picker');
  await upload(text);
  check(confirmations === 1 && revision() === old && raw().value === initial && enabled(c('submit')),
    'cancel preserves the graph and original binding');
  win.confirm = () => { confirmations++; return true; };
  const transfer = new win.DataTransfer();
  transfer.items.add(new win.File(['\ufeff', text], 'shared.OPGRAPH'));
  const drop = new win.DragEvent('drop', {dataTransfer:transfer, bubbles:true, cancelable:true});
  check(!q('#canvas').dispatchEvent(drop), 'drop handled');
  await wait('graph imported', () => !q('#page-canvas').inert);
  check(confirmations === 2 && !revision() && !enabled(c('submit')) && !enabled(c('build')) &&
    c('undo').disabled && c('redo').disabled && saves.length === 1 && builds.length === 1,
    'unbound draft, no implicit save or build: ' + c('result').textContent);
  node('input.csv1').click();
  check(raw().value === '' && control('[data-input-name]').value !== privateName &&
    !control('[data-input-file]').files.length && requests.every(s => !s.includes('00000001') && !s.includes(privateName)),
    'no old binding or local filename in exchange requests');
  edit(c('graph-id'), 'received');
  const saved = await saveGraph();
  check(!enabled(c('build')) && saved !== old, 'saved revision still needs a file');
  node('input.csv1').click();
  select(control('[data-input-file]'), incoming, 'receiver-local.csv');
  await wait('file bound', () => enabled(c('build')));
  await perform('build');
  const capsule = c('result').textContent.trim();
  await wait('new preview', () => enabled(c('confirm-submit')));
  check(capsule !== oldCapsule && JSON.parse(builds[1].inputs).csv1 === incoming, 'build only with replacement input');
  c('confirm-submit').click();
  await wait('CSV result', () => enabled(c('export')) && c('receipt').dataset.state === 'succeeded');
  const run = c('receipt').dataset.run;
  c('export').click();
  await wait('separate downloads', () => c('downloads')?.querySelectorAll('a[download]').length === 2);
  const downloads = Array.from(c('downloads').querySelectorAll('a[download]'));
  check(downloads[0].download === capsule + '.opcapsule' && downloads[1].download === run + '.json',
    'capsule and separate JSON record');
  downloads.forEach(link => link.click());
  await observe({old, oldCapsule, saved, capsule, run, name, text, incoming});
"""


@pytest.mark.parametrize("live_studio", [EXCHANGE], indirect=True, ids=["draft-to-replay"])
def test_studio_graph_rebind_capsule_and_independent_replay(
        official_library, runtime, live_studio, tmp_path, record_property):
    observations, _, accounts, _ = live_studio
    seen = observations.get(timeout=55)
    assert "run" in seen, seen
    folder = tmp_path / "Downloads"
    cap, run = seen["capsule"], seen["run"]
    graph, archive, reference = (folder / name for name in (seen["name"], cap + ".opcapsule", run + ".json"))
    deadline = time.monotonic() + 10
    while not all(f.is_file() for f in (graph, archive, reference)) and time.monotonic() < deadline:
        time.sleep(.05)
    assert graph.read_bytes() == seen["text"].encode("utf-8")
    portable = json.loads(graph.read_bytes())
    assert portable["inputs"] == {"csv1": {"type": "text"}}
    alice = Workspace(tmp_path / "data", accounts.list(only="alice")[0])
    assert alice.show(seen["old"])["graph"]["inputs"]["csv1"]["file"] == "private-original.csv"
    assert len(alice.list()["graphs"]) == len(alice.list()["capsules"]) == 2
    data = archive.read_bytes()
    plan = unpack(data)
    assert plan == (alice.capsules / cap / "plan.json").read_bytes()
    files = json.loads(plan)["files"]
    assert [v for k, v in files.items() if k.startswith("inputs/")] == [seen["incoming"]]
    assert json.loads(files["graph.json"])["nodes"] == portable["nodes"]
    first = alice.result(cap, run)
    assert json.loads(reference.read_bytes())["record"] == first
    assert first["result"] == {"table": "value,id\r\n2.0,001\r\n8.0,1\r\n4.0,9007199254740993\r\n"}
    assert "form" not in first["steps"][0]["outputs"]
    peer = Workspace(tmp_path / "independent" / "data", {"username": "reviewer", "created_at": "2026"})
    assert peer.inspect_capsule(data)["capsule_id"] == cap
    assert peer.list() == {"graphs": [], "capsules": []}
    peer.import_capsule(data, cap)
    install(peer.data)
    fresh = peer.run(cap)
    assert fresh["run_id"] != run and fresh["result"] == first["result"]
    assert fresh["result_sha256"] == first["result_sha256"]
    assert fresh["steps"] == first["steps"]
    assert peer.list()["capsules"][0]["runs"] == [fresh["run_id"]]
    assert archive.read_bytes() == data
    record_property("graph_capsule_exchange", json.dumps({
        "files": {f.name: sha256(f.read_bytes()).hexdigest() for f in (graph, archive, reference)},
        "graph": seen["saved"], "capsule": cap, "runs": [run, fresh["run_id"]],
        "result_sha256": fresh["result_sha256"], "ports": [s["port_sha256"] for s in fresh["steps"]],
        "rows": 3, "acceptance": False,
    }))


MULTI_INPUT = FILE_DRIVER + r"""
  group();
  op('prices.count').click();
  edit(port('form'), 'n1.form', 'change');
  edit(output('rows'), 'count1');
  edit(output('__proto__'), 'other,extra');
  const exact = {limit:'9007199254740993', threshold:'5.0', zero:'-0.0', power:'5e-324'};
  for (const [key, value] of Object.entries(exact)) edit(param(key), value);
  edit(param('__proto__'), '9'.repeat(320));
  addInput();
  edit(raw(), replacement);
  op('table.group').click();
  edit(port('csv'), 'input.csv2', 'change');
  edit(param('group'), '门店');
  edit(param('value'), '金额');
  op('prices.count').click();
  edit(port('form'), 'n3.form', 'change');
  edit(output('rows'), 'count2');
  edit(param('limit'), '10000000000000000000001');
  edit(param('threshold'), '1e20');
  let href;
  const download = win.HTMLAnchorElement.prototype.click;
  win.HTMLAnchorElement.prototype.click = function() {
    if (this.download.endsWith('.opgraph')) href = this.href;
    return download.call(this);
  };
  const exported = async () => {
    href = null;
    menuAction('export-graph');
    await wait('graph ready', () => !q('#page-canvas').inert);
    check(href, 'missing export: ' + c('result').textContent);
    return (await win.fetch(href)).text();
  };
  const text = await exported();
  win.confirm = () => true;
  select(c('graph-file'), text, 'multi.OPGRAPH');
  await wait('import complete', () => !q('#page-canvas').inert);
  check(c('result').hidden && !revision(), 'import failed: ' + c('result').textContent);
  node('n2').click();
  for (const [key, value] of Object.entries(exact)) check(param(key).value === value, key);
  check(param('__proto__').value === '9'.repeat(320), 'large integer');
  check(await exported() === text, 'changed graph after import and re-export');
  const saved = await saveGraph();
  for (const [key, data] of [['csv2','门店,金额\r\n甲,1\r\n乙,2\r\n'], ['csv1','门店,金额\n单,10\n']]) {
    node('input.' + key).click();
    check(!raw().value && !enabled(c('build')), 'unbound ' + key);
    select(control('[data-input-file]'), data, 'same.csv');
  }
  await wait('both files bound', () => enabled(c('build')));
  await perform('build');
  const cap = c('result').textContent.trim();
  check(/^cap_[a-f0-9]{64}$/.test(cap), 'build failed: ' + cap);
  await observe({text, saved, cap});
"""


@pytest.mark.parametrize("live_studio", [MULTI_INPUT], indirect=True, ids=["two-inputs"])
def test_studio_graph_exchange_keeps_numbers_aliases_and_independent_inputs(
        numeric_library, live_studio, tmp_path, record_property):
    observations, _, accounts, _ = live_studio
    seen = observations.get(timeout=55)
    assert "saved" in seen, seen
    ws = Workspace(tmp_path / "data", accounts.list(only="alice")[0])
    plan = json.loads((ws.capsules / seen["cap"] / "plan.json").read_bytes())
    graph, inputs, _ = frozen.verify(plan)
    assert inputs == {"csv1": "门店,金额\n单,10\n", "csv2": "门店,金额\r\n甲,1\r\n乙,2\r\n"}
    assert graph == ws.show(seen["saved"])["graph"]
    assert graph["outputs"] == {"count1": "n2.rows", "count2": "n4.rows", "other": "n2.__proto__", "extra": "n2.__proto__"}
    assert ws.export_graph(plan["files"]["graph.json"])["document"] == seen["text"]
    assert json.loads(seen["text"])["inputs"] == {"csv1": {"type": "text"}, "csv2": {"type": "text"}}
    record_property("multi_input", json.dumps({
        "graph_sha256": sha256(seen["text"].encode()).hexdigest(), "revision": seen["saved"], "capsule": seen["cap"],
        "inputs": {k: sha256(v.encode()).hexdigest() for k, v in inputs.items()},
    }))
