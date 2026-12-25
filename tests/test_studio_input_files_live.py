"""Local Studio CSV handling and verified input freezing for docs/protocol/capsule.md."""

import hashlib
import json
import shutil
import socket

import pytest

from operon import analysis, analysis_files
from operon.serve import create_gateway
from test_codex_mcp_live import _codex, _payload, native_client
from test_studio_analysis_live import _serve_studio, live_studio, studio_chrome


PATH = "月报/12 月/销售.CSV"
MARK = "private-input-7829"
CSV = f"\ufeff门店,净额,备注\r\n北,5,{MARK}\r\n北,9,\r\n南,-2,\r\n".encode()


def _workspace(accounts, username="alice"):
    actor, = accounts.list(only=username)
    assert actor["role"] == "agent"
    return analysis.Workspace(accounts.data_root, actor)


DRIVER = r"""
  const win = doc.defaultView, path = '月报/12 月/销售.CSV', mark = 'private-input-7829';
  const csv = '\ufeff门店,净额,备注\r\n北,5,' + mark + '\r\n北,9,\r\n南,-2,\r\n';
  const calls = [], send = win.fetch;
  let hold, release, lose, alter;
  win.fetch = async (url, init) => {
    const reply = await send.call(win, url, init);
    if (url !== '/api/execute') return reply;
    const {command, args} = JSON.parse(init.body);
    calls.push({command, args});
    if (command === hold) {
      hold = '';
      await reply.clone().arrayBuffer();
      await new Promise(done => { release = done; });
    }
    if (command === lose) {
      lose = '';
      return new win.Response((await reply.text()).slice(0, 5));
    }
    if (command === alter) {
      alter = '';
      const data = await reply.json();
      data.result.sha256 = 'f'.repeat(64);
      return new win.Response(JSON.stringify(data));
    }
    return reply;
  };
  const change = (el, value) => {
    el.value = value;
    check(el.value === value, 'choice missing ' + value);
    el.dispatchEvent(new win.Event('change', {bubbles:true}));
  };
  const lang = code => change(doc.querySelector('#lang'), code);
  const source = async name => {
    change(field('source'), name);
    await wait('switch source', () => !field(name === 'saved' ? 'storage' : 'browser').hidden);
  };
  const message = () => field('input-status').textContent;
  const metadata = () => field('metadata').textContent;
  const requests = action => calls.filter(item => item.command === 'analysis.' + action).map(item => item.args);
  const privateData = () => {
    check(!JSON.stringify([win.localStorage, win.sessionStorage]).includes(mark), 'persisted raw CSV');
    check(!calls.some(it => it.command !== 'analysis.import-csv' && JSON.stringify(it.args).includes(mark)),
          'CSV sent outside requested copy');
    check(!calls.some(it => it.command.startsWith('workspace.')), 'contacted SSH workspace');
  };
  const folder = async name => {
    change(field('input'), name);
    await click('inspect');
    check(field('folder').textContent === name, 'wrong folder');
  };
  const choose = async () => {
    await source('saved');
    await folder('月报');
    await folder('月报/12 月');
    change(field('input'), path);
  };
  const upload = async () => {
    const data = new win.DataTransfer();
    data.items.add(new win.File([csv], '原始 数据.csv', {type:'text/csv'}));
    field('file').files = data.files;
    field('file').dispatchEvent(new win.Event('change'));
    await wait('local reading', () => field('csv').value.includes(mark));
    field('copy').open = true;
    input('copy-path', path);
    input('group', '门店');
    input('value', '净额');
  };
  const clean = () => {
    privateData();
    check(!field('copy-path').value && !field('copy').open && !field('file').value && !metadata() &&
      !field('folder').textContent && !options('input').length && !message() && field('source').value === 'browser' &&
      !field('capsule').value && !field('csv').value.includes(mark), 'stale account selection');
  };
"""

SUCCESS = DRIVER + r"""
  await upload();
  check(!calls.length && field('copy').innerText.includes('保存并使用副本'), 'local file posted early');
  const revision = await save();
  check(!requests('import-csv').length, 'graph uploaded file');
  privateData();
  await click('import-csv');
  check(requests('import-csv').length === 1 && requests('import-csv')[0].csv === csv &&
    requests('import-csv')[0].path === path, 'exact bytes');
  check(field('source').value === 'saved' && field('input').value === path && metadata().includes(path) &&
    field('quick').hidden && field('quick').disabled && !field('build').disabled, 'copy not selected ' + message());
  const original = metadata();
  lang('en');
  check(field('source').selectedOptions[0].text.includes('My saved CSV') &&
    message().includes('Copy saved') && metadata() === original, 'translated copy state');
  await logout();
  clean();
  await login('Alice');
  change(field('saved'), revision);
  await click('open');
  await choose();
  check(field('build').disabled && !metadata() && !field('csv').value.includes(mark), 'unconfirmed input');
  await click('up');
  check(field('folder').textContent === '月报' && !field('input').value, 'up');
  await folder('月报/12 月');
  change(field('input'), path);
  await click('inspect');
  check(metadata() === original && !field('build').disabled, 'inspected contents');
  await click('build');
  const capsule = field('capsule').value;
  check(capsule && !field('run-id').value && !requests('run').length && !requests('build').length, 'frozen');
  privateData();
  await observe({revision, capsule, files:requests('build-files'), original});
  await click('run');
  const first = await result();
  await click('run');
  const second = await result();
  check(first.capsule === capsule && second.capsule === capsule && first.run !== second.run, 'repeat runs');
  privateData();
  await observe({runs:[first.run, second.run], rows:second.rows, report:second.report});
"""


@pytest.mark.parametrize("live_studio", [SUCCESS], indirect=True, ids=["copy-browse-build-run"])
def test_saved_input_survives_signout_and_capsule_outlives_source(live_studio):
    observations, resume, accounts, _ = live_studio
    workspace = _workspace(accounts)
    event = observations.get(timeout=45)
    assert "capsule" in event, event
    source = analysis_files.directory(workspace) / PATH
    assert source.read_bytes() == CSV
    capsule = event["capsule"]
    sha = hashlib.sha256(CSV).hexdigest()
    assert sha in event["original"]
    assert event["files"] == [{"revision": event["revision"], "files": {
        "csv": {"path": PATH, "bytes": len(CSV), "sha256": sha}}}]
    assert workspace._verified(capsule)[1]["csv"].encode() == CSV
    assert MARK not in json.dumps(workspace.show(event["revision"]))
    plan = workspace.capsules / capsule / "plan.json"
    frozen = plan.read_bytes()
    source.unlink()
    resume.set()
    result = observations.get(timeout=45)
    assert result.get("rows") == [["北", "2", "14", "7"], ["南", "1", "-2", "-2"]], result
    for run in result["runs"]:
        assert result["report"] == workspace.export(capsule, run)["files"]["report.txt"]["content"]
    assert plan.read_bytes() == frozen


RETRY = DRIVER + r"""
  await upload();
  input('copy-path', '../bad.csv');
  await click('import-csv');
  check(message().includes('相对路径') && !calls.length, 'invalid path posted');
  input('copy-path', path);
  lose = 'analysis.import-csv';
  await click('import-csv');
  check(message().includes('未确认') && field('source').value === 'browser', 'lost copy');
  lang('en');
  check(message().includes('Save unconfirmed'), 'translating recovery');
  alter = 'analysis.import-csv';
  await click('import-csv');
  check(!metadata() && message().includes('Save unconfirmed'), 'unchecked receipt');
  await click('import-csv');
  check(metadata().includes(path) && requests('import-csv').every(item => item.csv === csv), 'copy retry');
  await source('browser');
  check(field('csv').value.includes(mark), 'lost browser draft');
  input('csv', csv.replace(',9,', ',3,'));
  await click('import-csv');
  check(message().includes('Different contents') && !metadata() && field('csv').value.includes(',3,'), 'overwrite');
  await choose();
  await click('inspect');
  const first = metadata();
  await save();
  await observe({probe:'replace'});
  await click('build');
  check(message().includes('File changed') && !metadata() && !field('capsule').value &&
    field('build').disabled && field('run').disabled, 'changed input');
  await click('inspect');
  check(metadata() !== first, 'reinspect changed contents');
  lose = 'analysis.build-files';
  await click('build');
  check(message().includes('Build unconfirmed') && !field('capsule').value && field('run').disabled, 'lost build');
  await click('build');
  const attempts = requests('build-files');
  check(attempts.length === 3 && JSON.stringify(attempts[1]) === JSON.stringify(attempts[2]), 'build retry');
  const capsule = field('capsule').value;
  await click('run');
  const record = await result();
  privateData();
  await observe({capsule, rows:record.rows, run:record.run});
"""


@pytest.mark.parametrize("live_studio", [RETRY], indirect=True, ids=["conflict-retry-recheck"])
def test_lost_or_altered_reply_never_admits_an_unconfirmed_input(live_studio):
    observations, resume, accounts, _ = live_studio
    workspace = _workspace(accounts)
    assert observations.get(timeout=45) == {"probe": "replace"}
    source = analysis_files.directory(workspace) / PATH
    assert source.read_bytes() == CSV
    assert not workspace.list()["capsules"]
    changed = CSV.replace(b",9,", b",1,")
    source.write_bytes(changed)
    resume.set()
    done = observations.get(timeout=45)
    assert done.get("rows") == [["北", "2", "6", "3"], ["南", "1", "-2", "-2"]], done
    capsule, = workspace.list()["capsules"]
    assert capsule["capsule_id"] == done["capsule"] and capsule["runs"] == [done["run"]]
    assert workspace._verified(done["capsule"])[1]["csv"].encode() == changed


SWITCH = DRIVER + r"""
  await upload();
  if (operation === 'import-csv' || operation === 'copy-list') {
    hold = operation === 'copy-list' ? 'analysis.files' : 'analysis.import-csv';
    field('import-csv').click();
  } else {
    await click('import-csv');
    hold = 'analysis.' + operation;
    if (operation === 'files') field('files').click();
    if (operation === 'inspect') field('inspect').click();
    if (operation === 'build-files') {
      await save();
      field('build').click();
    }
  }
  const deadline = Date.now() + 15000;
  while (!release && Date.now() < deadline) await new Promise(r => setTimeout(r, 50));
  check(release && field('controls').disabled, 'waiting for previous account');
  await logout();
  clean();
  await login('Bob');
  clean();
  await source('saved');
  check(!options('input').length && field('build').disabled, 'mixed accounts');
  const count = calls.length;
  release();
  await new Promise(r => setTimeout(r, 250));
  lang('en');
  check(calls.length === count && !field('folder').textContent && !metadata() && !message() &&
    !options('input').length && !field('capsule').value && !field('csv').value.includes(mark) &&
    !field('controls').textContent.includes(path), 'late previous account reply');
  await source('browser');
  clean();
  await observe({account:doc.querySelector('#whoami').textContent});
"""


@pytest.mark.parametrize(("live_studio", "operation"), [
    ("const operation = '" + action + "';\n" + SWITCH, action)
    for action in ("import-csv", "copy-list", "files", "inspect", "build-files")
], indirect=["live_studio"])
def test_in_flight_replies_belong_to_the_initiating_account(live_studio, operation):
    observations, _, accounts, _ = live_studio
    assert observations.get(timeout=45) == {"account": "bob"}
    alice, bob = _workspace(accounts), _workspace(accounts, "bob")
    assert (analysis_files.directory(alice) / PATH).read_bytes() == CSV
    assert not analysis_files.directory(bob).exists()
    assert len(alice.list()["capsules"]) == int(operation == "build-files")
    assert bob.list() == {"graphs": [], "capsules": []}

LIBRARY = DRIVER + r"""
  await observe({probe:'uninstall'});
  await click('refresh');
  const hint = field('install');
  const commands = action => ['./bin/tables', '.\\bin\\tables.cmd'].every(cmd =>
    hint.innerText.includes(cmd + ' ' + action + ' "operon_table_library-1.0.1-py3-none-any.whl"'));
  check(!hint.hidden && hint.innerText.includes('安装目录') && hint.innerText.includes('同一软件包目录') &&
    commands('install'), 'installation commands');
  input('csv', '门店,净额\n北,11\n');
  input('copy-path', path);
  field('copy').open = true;
  lose = 'analysis.files';
  await click('import-csv');
  check(message().includes('已保存') && !metadata() && field('build').disabled, 'copy saved but listing missing');
  await choose();
  await click('inspect');
  check(metadata().includes(path) && field('build').disabled && field('save').disabled, 'missing library blocks build');
  await observe({probe:'damage'});
  await click('refresh');
  lang('en');
  check(hint.innerText.includes('installation folder') && hint.innerText.includes('same package directory') &&
    commands('repair'), 'repair commands');
  await observe({probe:'restore'});
  await click('refresh');
  check(hint.hidden && metadata().includes(path), 'verified file survived repair');
  input('group', '门店');
  input('value', '净额');
  await save();
  await click('build');
  await click('run');
  const built = await result();
  check(requests('import-csv').length === 1 && !requests('build').length, 'duplicate copy');
  await observe({rows:built.rows});
"""


@pytest.mark.parametrize("live_studio", [LIBRARY], indirect=True, ids=["ordinary-install"])
def test_saved_inputs_do_not_depend_on_an_installed_library(monkeypatch, tmp_path, live_studio):
    observations, resume, _, _ = live_studio
    assert observations.get(timeout=45) == {"probe": "uninstall"}
    original = analysis.TABLES
    installed = tmp_path / "ordinary/library/tables"
    monkeypatch.setattr(analysis, "TABLES", installed)
    resume.set()
    assert observations.get(timeout=45) == {"probe": "damage"}
    shutil.copytree(original, installed)
    chart = "chart.bar/operator.py"
    (installed / chart).unlink()
    resume.set()
    assert observations.get(timeout=45) == {"probe": "restore"}
    shutil.copyfile(original / chart, installed / chart)
    resume.set()
    assert observations.get(timeout=45) == {"rows": [["北", "1", "11", "11"]]}


NAMED_CSV = DRIVER + r"""
  await observe({lease:'ready'});
  await click('refresh');
  const saved = options('saved')[0];
  const replacement = '\ufeff门店,净额\r\n002,5\r\n142,-2\r\n002,9\r\n';
  const transfer = new win.DataTransfer();
  transfer.items.add(new win.File([replacement], '新订单.csv', {type:'text/csv'}));
  field('file').files = transfer.files;
  field('file').dispatchEvent(new win.Event('change'));
  await wait('read replacement', () => field('csv').value === replacement.replaceAll('\r\n', '\n'));
  input('group', '门店');
  input('value', '净额');
  await click('find');
  check(options('matches').length === 1 && !field('matches').value, 'one unselected prior run');
  change(field('matches'), options('matches')[0]);
  await click('open-match');
  check(saved && field('revision').textContent === saved && field('saved').value === saved &&
    field('csv').value === replacement.replaceAll('\r\n', '\n'), 'open named CSV without changing the input');
  await click('lookup');
  const original = await result(), mode = field('mode').value;
  await click('build');
  const direct = field('capsule').value;
  check(direct && direct !== original.capsule && !field('run-id').value, 'new capsule without running');
  field('copy').open = true;
  input('copy-path', path);
  await click('import-csv');
  check(field('source').value === 'saved', 'saved CSV');
  await click('open');
  await click('build');
  check(field('capsule').value === direct && !requests('run').length, 'same capsule from inspected copy');
  await click('run');
  const updated = await result();
  await click('find');
  check(options('matches').length === 2 && !field('matches').value, 'choose which run to inspect');
  for (const item of [original, updated]) {
    change(field('matches'), item.run);
    await click('lookup');
    check(JSON.stringify(await result()) === JSON.stringify(item), 'reopen the selected result');
  }
  for (const kind of ['groups', 'chart', 'report']) field('download-' + kind).click();
  await observe({original, updated, mode, direct, raw:requests('build'), stored:requests('build-files'),
    runs:requests('run').length, quick:requests('group').length, saves:requests('save').length});
"""


@pytest.mark.parametrize("live_studio", [NAMED_CSV], indirect=True, ids=["named-csv"])
@pytest.mark.parametrize("key, regional", [("orders", False), ("csv1", True)])
def test_open_named_csv_and_rebuild_from_browser_and_saved_file(live_studio, tmp_path, record_property, key, regional):
    from test_analysis_named_outputs import _supply
    from test_studio_analysis_live import _studio_cli, verify_exports, wait_for_downloads

    observations, resume, accounts, url = live_studio
    assert observations.get(timeout=35) == {"lease": "ready"}
    ws = _workspace(accounts)
    graph = (analysis._region_graph if regional else analysis._group_graph)("门店", "净额")
    graph["inputs"] = {key: {"type": "text", "file": "原始订单.csv"}}
    graph["nodes"][0]["inputs"]["csv"] = "input." + key
    cli = _studio_cli(tmp_path, "alice")
    revision = cli("analysis", "save", "--graph-stdin", stdin=json.dumps(graph))["revision"]
    inputs = {key: "门店,净额\n019,20\n"}
    first = cli("analysis", "build", "--revision", revision, "--inputs-stdin", stdin=json.dumps(inputs))["capsule_id"]
    assert ws._verified(first)[:2] == (graph, inputs)
    if regional:
        asset, = ws.assets(first)["files"]
        owner = analysis.Workspace(accounts.data_root, accounts.list(only="owner")[0])
        owner.link(_supply(tmp_path, "owner", asset))
    prior = cli("analysis", "run", "--capsule", first)
    assert prior["revision"] == revision and ws.result(first, prior["run_id"]) == prior
    resume.set()
    seen = observations.get(timeout=50)
    assert "updated" in seen, seen
    old, new = seen["original"], seen["updated"]
    assert seen["mode"] == ("m49" if regional else "standard")
    assert (old["capsule"], old["run"]) == (first, prior["run_id"])
    assert old["rows"] == [["Americas" if regional else "019", "1", "20", "20"]]
    assert new["capsule"] == seen["direct"] != first and new["run"] != old["run"]
    assert new["rows"] == [["Africa" if regional else "002", "2", "14", "7"],
                           ["Asia" if regional else "142", "1", "-2", "-2"]]
    assert seen["runs"] == 1 and seen["quick"] == seen["saves"] == 0
    text = "\ufeff门店,净额\r\n002,5\r\n142,-2\r\n002,9\r\n"
    meta = {"path": PATH, "sha256": hashlib.sha256(text.encode()).hexdigest(), "bytes": len(text.encode())}
    raw, = seen["raw"]
    assert raw["revision"] == revision and json.loads(raw["inputs"]) == {key: text}
    assert seen["stored"] == [{"revision": revision, "files": {key: meta}}]
    assert ws._verified(new["capsule"])[1] == {key: text}
    assert ws.show(revision)["graph"] == graph and ws.result(first, old["run"]) == prior
    files = wait_for_downloads(tmp_path)
    assert (files / "chart.svg").read_bytes() == new["chart"].encode()
    assert (files / "report.txt").read_bytes() == new["report"].encode()
    history = verify_exports(tmp_path, accounts, url, new, files)
    assert len(history["graphs"]) == 1 and len(history["capsules"]) == 2
    assert {(row["revision"], row["capsule_id"], tuple(row["runs"])) for row in history["capsules"]} == {
        (revision, item["capsule"], (item["run"],)) for item in (old, new)}
    downloads = {name: hashlib.sha256((files / name).read_bytes()).hexdigest()
                 for name in ("groups.json", "chart.svg", "report.txt")}
    seen["cli"] = {k: prior[k] for k in ("revision", "capsule_id", "run_id", "result_sha256", "status")}
    record_property("named_csv", json.dumps(dict(seen, revision=revision, key=key, downloads=downloads,
                                                   synthetic=True, acceptance=False)))


NAMED_LIMIT = DRIVER + r"""
  await observe({lease:'ready'});
  await click('refresh');
  const sample = field('csv').value;
  const revisionFor = key => Array.from(field('saved').options).find(o => o.text.includes('Case ' + key)).value;
  async function reopen(key) {
    const saved = revisionFor(key);
    change(field('saved'), saved);
    await click('open');
    check(field('revision').textContent === saved, 'open ' + key);
  }
  const encoder = new TextEncoder();
  const prefix = '\ufeff门店,净额,备注\r\n' + ('北,2,' + 'x'.repeat(1000) + '\r\n').repeat(1000) + '北,2,';
  const boundary = (key, start = prefix) => start + 'x'.repeat(1048576 - encoder.encode(JSON.stringify({[key]:start})).length);
  const limited = () => field('status').textContent.includes('1 MiB');
  async function readFile(text) {
    const transfer = new win.DataTransfer();
    transfer.items.add(new win.File([text], '订单.csv', {type:'text/csv'}));
    field('file').files = transfer.files;
    field('file').dispatchEvent(new win.Event('change'));
    await wait('file limit', () => true);
  }
  await reopen('x');
  const exact = boundary('x');
  await readFile(exact);
  check(field('csv').value === exact.replaceAll('\r\n', '\n'), 'short key fits exactly');
  await click('quick');
  check(limited() && !requests('group').length, 'quick uses the default key limit');
  await reopen('orders');
  await click('build');
  check(limited() && !requests('build').length && !field('capsule').value, 'longer key blocked locally');
  await reopen('x');
  await click('build');
  const capsule = field('capsule').value;
  check(capsule && JSON.parse(requests('build')[0].inputs).x === exact, 'original bytes survived switching');
  change(field('saved'), revisionFor('two'));
  await click('open');
  check(field('status').textContent.includes('这里只能编辑') && field('revision').textContent === revisionFor('x') &&
    field('build').disabled, 'do not interpret multiple inputs as one');
  await reopen('orders');
  await readFile(boundary('orders') + 'x');
  check(limited() && !field('csv').value, 'long key exceeds the file limit by one byte');
  await readFile(boundary('orders'));
  check(field('csv').value === boundary('orders').replaceAll('\r\n', '\n'), 'long key fits exactly');
  const edited = boundary('csv', prefix.replaceAll('\r\n', '\n'));
  input('csv', edited);
  await click('build');
  check(limited() && requests('build').length === 1, 'recheck edited CSV');
  await click('quick');
  const quickResult = await result();
  check(requests('group').length === 1 && requests('group')[0].csv === edited, 'default quick command');
  await reopen('orders');
  await click('example');
  check(sample && field('csv').value === sample && !field('file').value, 'example restores the default CSV');
  await observe({capsule, quick:quickResult.capsule, rows:quickResult.rows, builds:requests('build').length});
"""


@pytest.mark.parametrize("live_studio", [NAMED_LIMIT], indirect=True, ids=["switch-input-limit"])
def test_csv_json_size_uses_the_opened_input_and_quick_uses_csv(live_studio):
    from test_analysis_named_outputs import _graph

    observations, resume, accounts, _ = live_studio
    assert observations.get(timeout=35) == {"lease": "ready"}
    ws = _workspace(accounts)
    ws.save(json.dumps(dict(_graph(), name="Case two")))
    for key in ("x", "orders"):
        graph = analysis._group_graph("门店", "净额")
        graph.update(name="Case " + key, graph_id="case_" + key)
        graph["inputs"] = {key: graph["inputs"]["csv"]}
        graph["nodes"][0]["inputs"]["csv"] = "input." + key
        ws.save(json.dumps(graph))
    resume.set()
    seen = observations.get(timeout=45)
    assert seen.get("builds") == 1 and seen["rows"] == [["北", "1001", "2002", "2"]], seen
    for source, key in (("capsule", "x"), ("quick", "csv")):
        graph, raw, *_ = ws._verified(seen[source])
        assert list(graph["inputs"]) == list(raw) == [key]
        assert len(json.dumps(raw, ensure_ascii=False, separators=(",", ":")).encode()) == 1048576


HANDOFF = DRIVER + r"""
  await upload();
  await click('import-csv');
  const revision = await save();
  await observe({revision});
  await click('refresh');
  const capsule = options('capsules')[0];
  input('capsule', capsule);
  const run = options('runs')[0];
  input('run-id', run);
  await click('lookup');
  const original = await result();
  await click('run');
  const again = await result();
  privateData();
  check(original.report === again.report && original.chart === again.chart &&
    JSON.stringify(original.rows) === JSON.stringify(again.rows), 'rerun output mismatch');
  await observe({capsule, run, second:again.run, rows:again.rows});
"""


@native_client
@pytest.mark.parametrize("live_studio", [HANDOFF], indirect=True, ids=["studio-codex-reconnect"])
def test_codex_runs_saved_studio_file_and_reads_back_a_browser_rerun(live_studio, tmp_path, tmp_path_factory):
    observations, resume, accounts, _ = live_studio
    initial = observations.get(timeout=45)
    assert "revision" in initial, initial
    actor = _workspace(accounts)
    scope = "analysis.files,analysis.inspect,analysis.build-files,analysis.run,analysis.result"
    issued = accounts.issue_mcp_key("alice", scope=scope)
    work = tmp_path_factory.mktemp("codex-studio")
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        url = f"http://127.0.0.1:{sock.getsockname()[1]}/mcp"
        config = {"headers": {"Authorization": "Bearer " + issued["key"]}, "url": url}
        gateway = create_gateway(tmp_path, mcp_token=issued["key"], advertised_endpoint=url)
        with _serve_studio(gateway, sock):
            with _codex(config, work / "打包") as (tools, call):
                assert set(tools) == {"analysis__files", "analysis__inspect", "analysis__build_files",
                                      "analysis__run", "analysis__result"}
                assert _payload(call("files"))["directories"] == ["月报"]
                info = _payload(call("inspect", path=PATH))
                assert info == {"path": PATH, "bytes": len(CSV), "sha256": hashlib.sha256(CSV).hexdigest()}
                plan = _payload(call("build_files", revision=initial["revision"], files={"csv": info}))
                capsule = plan["capsule_id"]
                record = _payload(call("run", capsule=capsule, request_id="studio-file"))
            assert actor._verified(capsule)[1]["csv"].encode() == CSV
            resume.set()
            event = observations.get(timeout=45)
            assert event.get("run") == record["run_id"] and event.get("capsule") == capsule, event
            assert event["rows"] == [["北", "2", "14", "7"], ["南", "1", "-2", "-2"]]
            assert event["second"] != event["run"]
            with _codex(config, work / "复核") as (_, call):
                assert _payload(call("result", capsule=capsule, run=event["run"])) == record
                second = _payload(call("result", capsule=capsule, run=event["second"]))
                assert second["result_sha256"] == record["result_sha256"]
                accounts.revoke_mcp_key(issued["key_id"])
                with pytest.raises(RuntimeError, match="401|Unauthorized"):
                    call("result", capsule=capsule, run=event["second"])
