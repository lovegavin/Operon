"""Create, run, inspect and replay a two-branch graph per docs/protocol/graph.md."""

import json

import pytest

from operonsi import analysis
from operonsi.libraries import install_library
from scripts import build_matrix_library, build_official_library
from test_analysis_surfaces import analysts
from test_matrix_branches import IDS, TEXT, _check, _graph
from test_studio_analysis_live import live_studio, operator_runtime, studio_chrome
from test_studio_canvas_validation_live import DRIVER, _alice
from test_studio_operator_catalog_live import official_library, tables


@pytest.fixture
def matrix_library(official_library, tmp_path, operator_runtime):
    return install_library(tmp_path / "data", build_matrix_library.build(tmp_path / "matrix"))


CANVAS = DRIVER + r"""
  const choose = key => q('#canvas-sources [data-source="' + key + '"]').click();
  choose('reader');
  op('operonsi-seed.read_table').click();
  await bindFixture('text', 'id,a,b,c\n001,1,3,\n1,5,7,2\n００１,7,1,8\n"q,2",2,8,3\n');
  edit(param('format'), 'csv_header');
  edit(param('info_columns'), 'id');
  choose('compute');
  for (const method of ['scale_features','zscore']) {
    op('operonsi-seed.' + method).click();
    edit(port('form'), 'n1.form', 'change');
    edit(param('dim'), 'sample');
  }
  op('matrix.select').click();
  edit(port('form'), 'n3.form', 'change');
  edit(param('sample_key'), 'id');
  edit(param('samples'), '["q,2","００１","1","001"]');
  edit(param('features'), '["c","a","b"]');
  op('matrix.score_difference').click();
  for (const name of ['left','right']) {
    check([...port(name).options].some(o => o.value === 'n4.form'), 'branch output offered');
    check(![...port(name).options].some(o => o.value.endsWith('.summary')), 'no log port offered');
    const field = param(name+'_state');
    check(field.tagName === 'SELECT' && !field.value && field.required, 'must specify each state');
  }
  edit(port('left'), 'n2.form', 'change');
  edit(port('right'), 'n4.form', 'change');
  edit(param('sample_key'), 'id');
  edit(param('left_state'), 'scaled');
  edit(param('right_state'), 'zscore');
  choose('writer');
  op('operonsi-seed.to_csv').click();
  edit(port('form'), 'n5.form', 'change');
  edit(output('csv'), 'difference');
  const revisionID = await saveGraph();
  await perform('build');
  const capsule = c('result').textContent.trim();
  await wait('preview', () => enabled(c('confirm-submit')));
  const detail = c('review-dialog').textContent;
  check(detail.includes('pandas.DataFrame.sub') && detail.includes('pandas.DataFrame.loc'), 'both frozen comparisons');
  c('retain-forms').click();
  c('confirm-submit').click();
  const card = () => q('#canvas-output-cards [data-output="difference"]');
  await wait('matrix output', () => enabled(card()));
  card().click();
  const link = () => q('#canvas-downloads a[download="result.csv"]');
  await wait('CSV download', () => enabled(link()));
  const csv = await (await win.fetch(link().href)).text();
  check(saves.length === 1 && builds.length === 1, 'one revision and capsule');
  await observe({revisionID, capsule, run:c('receipt').dataset.run, csv});
"""


@pytest.mark.parametrize("live_studio", [CANVAS], indirect=True, ids=["paired-matrix"])
def test_studio_creates_a_two_input_matrix_comparison(matrix_library, live_studio, record_property):
    observed, _, _, url = live_studio
    item = observed.get(timeout=55)
    assert "csv" in item, item
    with _alice(url) as api:
        record = api("result", capsule=item["capsule"], run=item["run"])
        graph = api("show", revision=item["revisionID"])["graph"]
    assert record["result"]["difference"] == item["csv"] and record["retain_forms"]
    assert record["revision"] == analysis._digest(graph) == item["revisionID"]
    assert graph["nodes"][4]["inputs"] == {"left": "n2.form", "right": "n4.form"}
    assert json.loads(graph["nodes"][3]["params"]["samples"]) == IDS[::-1]
    assert record["steps"][4]["outputs"]["summary"] == dict(samples=4, features=3, missing=1,
                                                            samples_reordered=True, features_reordered=True)
    assert record["steps"][4]["outputs"]["form"]["info"]["id"] == IDS
    record_property("studio_matrix", json.dumps(item, ensure_ascii=False))


CPM_CANVAS = DRIVER + r"""
  const choose = key => q('#canvas-sources [data-source="' + key + '"]').click();
  choose('reader');
  op('operonsi-seed.read_table').click();
  await bindFixture('text', 'id,total,A,B\n001,4,1,1\n1,10,5,4\n');
  edit(param('format'), 'csv_header');
  edit(param('info_columns'), 'id,total');
  edit(param('representation'), 'counts');
  choose('compute');
  op('matrix.select').click();
  edit(port('form'), 'n1.form', 'change');
  edit(param('sample_key'), 'id');
  edit(param('samples'), '["1","001"]');
  edit(param('features'), '["B"]');
  op('matrix.cpm').click();
  edit(port('form'), 'n2.form', 'change');
  edit(param('sample_key'), 'id');
  choose('writer');
  op('operonsi-seed.to_csv').click();
  edit(port('form'), 'n3.form', 'change');
  edit(output('csv'), 'per_million');
  const revisionID = await saveGraph();
  await perform('build');
  const capsule = c('result').textContent.trim();
  await wait('preview', () => enabled(c('confirm-submit')));
  check(c('review-dialog').textContent.includes('pandas.DataFrame.mul/div'), 'frozen CPM comparison');
  c('retain-forms').click();
  c('confirm-submit').click();
  const card = () => q('#canvas-output-cards [data-output="per_million"]');
  await wait('CPM output', () => enabled(card()));
  card().click();
  const link = () => q('#canvas-downloads a[download="result.csv"]');
  await wait('CSV', () => enabled(link()));
  const csv = await (await win.fetch(link().href)).text();
  check(saves.length === 1 && builds.length === 1, 'single build');
  await observe({revisionID, capsule, run:c('receipt').dataset.run, csv});
"""


@pytest.mark.parametrize("live_studio", [CPM_CANVAS], indirect=True, ids=["source-totals"])
def test_studio_cpm_replayed_by_three_clients(matrix_library, live_studio, tmp_path, record_property):
    import asyncio
    from mcp.shared.memory import create_connected_server_and_client_session
    from operonsi import mcp_server
    from test_studio_analysis_live import _studio_cli

    observed, _, accounts, url = live_studio
    item = observed.get(timeout=55)
    assert "csv" in item, item
    assert item["csv"] == "B,id,total\r\n400000.0,1,10\r\n250000.0,001,4\r\n"
    cap = item["capsule"]
    with _alice(url) as api:
        studio = api("result", capsule=cap, run=item["run"])
        http = api("run", capsule=cap, retain_forms=True)
        assert studio["steps"][2]["outputs"]["form"]["info"] == {
            "id":["1","001"], "total":["10","4"], "transform":"cpm", "missing_code":None}
        assert studio["steps"][2]["operator"]["library_version"] == build_matrix_library.LIBRARY["version"]
    cli = _studio_cli(tmp_path, "alice")
    try:
        from_cli = cli("analysis", "run", "--capsule", cap, "--retain-forms")
    finally:
        cli("logout")

    async def execute():
        key = accounts.issue_mcp_key("alice", scope="analysis.run")["key"]
        server = mcp_server.build_server(tmp_path, key)
        async with create_connected_server_and_client_session(server) as session:
            response = await session.call_tool("analysis__run", dict(capsule=cap, retain_forms=True))
        assert not response.isError, response.content
        return json.loads(response.content[0].text)

    records = dict(studio=studio, http=http, cli=from_cli, mcp=asyncio.run(execute()))
    runs = {name:r["run_id"] for name,r in records.items()}
    assert len(set(runs.values())) == 4
    for current in records.values():
        assert current["status"] == "succeeded" and not current.get("reused_steps")
        assert current["capsule_id"] == cap and current["revision"] == item["revisionID"]
        assert current["steps"] == studio["steps"] and current["result"] == {"per_million":item["csv"]}
    record_property("studio_cpm", json.dumps(dict(capsule=cap, revision=item["revisionID"], runs=runs,
                                                    result=studio["result_sha256"], csv=item["csv"])))


def test_cli_http_mcp_rebuild_identical_plan_and_replay_six_steps(analysts, tmp_path, record_property, operator_runtime):
    pytest.importorskip("sklearn")
    for library in (build_official_library, build_matrix_library):
        install_library(tmp_path / "data", library.build(tmp_path / "matrix"))
    alice, _ = analysts
    graph = _graph()
    doc = json.dumps(graph, ensure_ascii=False)
    ids = {}
    for name, client in (("cli", alice.cli), ("http", alice.http), ("mcp", alice.mcp)):
        operators = client("discover", library_id="operonsi-matrix")["operators"]
        assert {op["operator_id"] for op in operators} == {
            "matrix.select", "matrix.score_difference", "matrix.cpm", "matrix.read_mtx", "matrix.to_mtx"}
        revision = client("save", graph=doc)["revision"]
        logical = dict(graph, inputs={"source": {"type": "text"}})
        assert client("show", revision=revision)["graph"] == logical
        assert revision == analysis._digest(logical)
        cap = client("build", revision=revision, inputs=json.dumps({"source": TEXT}))["capsule_id"]
        record = client("run", capsule=cap, retain_forms=True)
        assert record == client("result", capsule=cap, run=record["run_id"])
        assert len(record["steps"]) == 6 and record["status"] == "succeeded"
        if not ids:
            _check(record, graph, TEXT)
            first = record
        assert record["capsule_id"] == first["capsule_id"]
        assert record["steps"] == first["steps"] and record["result"] == first["result"]
        ids[name] = record["run_id"]
    assert len(set(ids.values())) == 3
    record_property("matrix_clients", json.dumps(dict(capsule=cap, revision=revision, runs=ids,
                                                     result=record["result_sha256"])))



MTX_CANVAS = DRIVER + r"""
  const choose = key => q('#canvas-sources [data-source="' + key + '"]').click();
  choose('reader');
  op('matrix.read_mtx').click();
  await bindFixture('matrix', '%%MatrixMarket matrix coordinate integer general\n3 2 4\n1 2 9\n2 2 6\n3 1 3\n1 1 2\n', '.mtx');
  await bindFixture('features', '01\tA\tGene Expression\n1\tB\tGene Expression\nβ\tC\tGene Expression\n', '.tsv');
  await bindFixture('barcodes', '001\n1\n', '.tsv');
  for (const [i,key] of ['matrix','features','barcodes'].entries())
    check(node('input.source' + (i+1)) && fileField(key).title.startsWith('SHA-256 ') && !port(key), 'automatic connection for ' + key);
  check(!param('representation').value && !param('complete_counts').checked, 'no inferred units');
  check([...param('representation').options].some(o => o.value === 'copy_number'), 'copy number option');
  edit(param('representation'), 'counts');
  param('complete_counts').click();
  choose('compute');
  op('matrix.select').click();
  edit(port('form'), 'n1.form', 'change');
  edit(param('sample_key'), 'barcode');
  edit(param('samples'), '["1","001"]');
  edit(param('features'), '["β","01"]');
  choose('writer');
  op('matrix.to_mtx').click();
  edit(port('form'), 'n2.form', 'change');
  edit(param('sample_key'), 'barcode');
  for (const key of ['matrix','features','barcodes'])
    edit(output(key), 'chosen_' + key);
  const revisionID = await saveGraph();
  await perform('build');
  const capsule = c('result').textContent.trim();
  await wait('preview', () => enabled(c('confirm-submit')));
  check(c('review-dialog').textContent.includes('scipy.io.mmread'), 'independent matrix comparison');
  c('retain-forms').click();
  c('confirm-submit').click();
  const files = {};
  for (const key of ['matrix','features','barcodes']) {
    const card = () => q('#canvas-output-cards [data-output="chosen_' + key + '"]');
    const name = key === 'matrix' ? 'matrix.mtx' : key + '.tsv';
    await wait('writer card ' + key, () => enabled(card()));
    check(card().textContent.includes(name), 'shows ' + name);
    card().click();
    const link = () => q('#canvas-downloads a[download="' + name + '"]');
    await wait('writer download ' + key, () => enabled(link()));
    files[key] = await (await win.fetch(link().href)).text();
    c('close-review').click();
  }
  check(saves.length === 1 && builds.length === 1, 'single revision');
  await observe({revisionID, capsule, run:c('receipt').dataset.run, files});
"""


@pytest.mark.parametrize("live_studio", [MTX_CANVAS], indirect=True, ids=["mtx-files"])
def test_studio_mtx_three_files_and_named_cli_http_mcp_exports(matrix_library, live_studio, tmp_path, record_property):
    import asyncio
    from hashlib import sha256
    from mcp.shared.memory import create_connected_server_and_client_session
    from operonsi import mcp_server
    from test_matrix_market import _reference
    from test_studio_analysis_live import _studio_cli

    pytest.importorskip("scipy")
    pytest.importorskip("pandas")
    observed, _, accounts, url = live_studio
    item = observed.get(timeout=55)
    assert "files" in item, item
    who = dict(capsule=item["capsule"], run=item["run"])
    files = item["files"]
    assert _reference(files) == dict(samples_by_features=[[0, 9], [3, 2]], barcodes=[["1"], ["001"]],
                                     features=[["β", "C", "Gene Expression"], ["01", "A", "Gene Expression"]])
    with _alice(url) as api:
        record = api("result", **who)
        assert record["revision"] == item["revisionID"] and record["status"] == "succeeded"
        assert record["steps"][1]["outputs"]["form"]["info"]["total"] == [15, 5]
        assert record["result"] == {"chosen_" + key: value for key, value in files.items()}
        exports = {key: api("export", **who, output="chosen_" + key) for key in files}
        http = api("run", capsule=who["capsule"], retain_forms=True)
    cli = _studio_cli(tmp_path, "alice")
    dest = tmp_path / "triplet"
    try:
        command = cli("analysis", "run", "--capsule", who["capsule"], "--retain-forms")
        for key, text in files.items():
            name = "matrix.mtx" if key == "matrix" else key + ".tsv"
            item_out = cli("analysis", "export", "--capsule", who["capsule"], "--run", who["run"],
                           "--output", "chosen_" + key, "--output-dir", str(dest))
            assert (dest / name).read_bytes() == text.encode()
            entry = exports[key]["files"][name]
            assert entry["content"] == text
            assert entry["sha256"] == item_out["files"][name]["sha256"] == sha256(text.encode()).hexdigest()
    finally:
        cli("logout")

    async def via_mcp():
        key = accounts.issue_mcp_key("alice")["key"]
        server = mcp_server.build_server(tmp_path, key)
        async with create_connected_server_and_client_session(server) as session:
            for port in files:
                reply = await session.call_tool("analysis__export", dict(who, output="chosen_" + port))
                assert not reply.isError and json.loads(reply.content[0].text) == exports[port]
            replay = await session.call_tool("analysis__run", dict(capsule=who["capsule"], retain_forms=True))
            assert not replay.isError
            return json.loads(replay.content[0].text)

    records = dict(studio=record, http=http, cli=command, mcp=asyncio.run(via_mcp()))
    assert all(r["steps"] == record["steps"] and r["result"] == record["result"]
               and r["capsule_id"] == who["capsule"] and not r.get("reused_steps") for r in records.values())
    runs = {k: v["run_id"] for k, v in records.items()}
    assert len(set(runs.values())) == 4
    record_property("mtx_studio", json.dumps(dict(capsule=who["capsule"], revision=item["revisionID"],
                                                   runs=runs, files=record["file_sha256"], result=record["result_sha256"])))
