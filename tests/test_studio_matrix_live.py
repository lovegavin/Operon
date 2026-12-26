"""Create, run, inspect and replay a two-branch graph per docs/protocol/graph.md."""

import json

import pytest

from operon import analysis
from operon.libraries import install_library
from scripts import build_matrix_library, build_official_library
from test_analysis_surfaces import analysts
from test_matrix_branches import IDS, TEXT, _check, _graph
from test_studio_analysis_live import live_studio, studio_chrome
from test_studio_canvas_validation_live import DRIVER, _alice
from test_studio_operator_catalog_live import official_library, tables


@pytest.fixture
def matrix_library(official_library, tmp_path):
    return install_library(tmp_path / "data", build_matrix_library.build(tmp_path / "matrix"))


CANVAS = DRIVER + r"""
  const choose = key => q('#canvas-sources [data-source="' + key + '"]').click();
  edit(raw(), 'id,a,b,c\n001,1,3,\n1,5,7,2\n００１,7,1,8\n"q,2",2,8,3\n');
  choose('reader');
  op('operon-seed.read_table').click();
  edit(port('text'), 'input.csv1', 'change');
  edit(param('format'), 'csv_header');
  edit(param('info_columns'), 'id');
  choose('compute');
  for (const method of ['scale_features','zscore']) {
    op('operon-seed.' + method).click();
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
  op('operon-seed.to_csv').click();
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
  edit(raw(), 'id,total,A,B\n001,4,1,1\n1,10,5,4\n');
  choose('reader');
  op('operon-seed.read_table').click();
  edit(port('text'), 'input.csv1', 'change');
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
  op('operon-seed.to_csv').click();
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
    from operon import mcp_server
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
        assert studio["steps"][2]["operator"]["library_version"] == "1.1.0"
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


def test_cli_http_mcp_rebuild_identical_plan_and_replay_six_steps(analysts, tmp_path, record_property):
    pytest.importorskip("sklearn")
    for library in (build_official_library, build_matrix_library):
        install_library(tmp_path / "data", library.build(tmp_path / "matrix"))
    alice, _ = analysts
    graph = _graph()
    doc = json.dumps(graph, ensure_ascii=False)
    ids = {}
    for name, client in (("cli", alice.cli), ("http", alice.http), ("mcp", alice.mcp)):
        operators = client("discover", library_id="operon-matrix")["operators"]
        assert {op["operator_id"] for op in operators} == {
            "matrix.select", "matrix.score_difference", "matrix.cpm"}
        revision = client("save", graph=doc)["revision"]
        assert revision == analysis._digest(graph)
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
