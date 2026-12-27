"""Cross-surface checks for docs/protocol/graph.md and docs/protocol/capsule-run.md."""

import asyncio
import io
import json
import re
import shlex
import sys
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
import shutil
from xml.etree import ElementTree

import pytest
from fastapi.testclient import TestClient
from mcp.shared.memory import create_connected_server_and_client_session

from operon import analysis, entry, mcp_server
from operon.accounts import Accounts
from src.web.v0 import create_app
from runtime_assets import install, runtime_path
from scripts.build_operator_runtime import FILENAME, SHA256


class Analyst:
    def __init__(self, root, accounts, client, username, role="agent"):
        self.root = root
        self.client = client
        password = f"{username}-Test-12345"
        accounts.create(username, role, password=password)
        login = client.post("/api/auth/login", json={"account": username, "password": password})
        assert login.status_code == 200
        self.token = login.json()["token"]
        self.server = mcp_server.build_server(root, accounts.issue_mcp_key(username)["key"])

    def cli(self, verb, *, error=None, **args):
        argv = ["--root", str(self.root), "--json", "--token", self.token, "analysis", verb]
        for key, value in args.items():
            flag = "--" + key.replace("_", "-")
            if isinstance(value, bool):
                if value:
                    argv.append(flag)
            else:
                argv.extend([flag, value])
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = entry.main(argv)
        assert (code == 0) == (error is None), (out.getvalue(), err.getvalue())
        if error:
            failure = json.loads(err.getvalue())["error"]
            assert failure["code"] == error, failure
            return failure
        return json.loads(out.getvalue())

    def http(self, verb, *, error=None, **args):
        response = self.client.post(
            "/api/execute", headers={"Authorization": "Bearer " + self.token},
            json={"command": "analysis." + verb, "args": args},
        )
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["ok"] is (error is None), body
        assert (body["exit_code"] == 0) == (error is None), body
        if error:
            assert body["result"] is None
            assert body["error"]["code"] == error, body
            return body["error"]
        return body["result"]

    def mcp(self, verb, *, error=None, **args):
        async def call():
            async with create_connected_server_and_client_session(self.server) as session:
                return await session.call_tool("analysis__" + verb, args)

        reply = asyncio.run(call())
        assert reply.isError is (error is not None), reply.content
        body = json.loads(reply.content[0].text)
        if error:
            assert body["error"]["code"] == error, body
            return body["error"]
        return body


@pytest.fixture
def analysts(tmp_path):
    accounts = Accounts(tmp_path / "data", tmp_path / "secrets")
    accounts.create("owner", "owner", password="Owner-Test-12345")
    with TestClient(create_app(tmp_path)) as client:
        yield tuple(Analyst(tmp_path, accounts, client, user) for user in ("alice", "bob"))


@pytest.fixture
def provisioned(tmp_path):
    install(tmp_path / "data")


def test_search_and_describe_file_operator_across_surfaces(analysts):
    alice, _ = analysts
    criteria = dict(query="地区代码", library_id="tables", operator_id="table.m49_region", library_version="1.4.0")
    expected = alice.cli("discover", **criteria)
    op, = expected["operators"]
    assert op["operator_id"] == criteria["operator_id"]
    assert op["python_runtime"] == {"asset": "cpython_3_12_16_x86_64", "version": "3.12.16"}
    assert op["environment"] == [op["python_runtime"]["asset"], "m49_regions"]
    assert op["inputs"] == {"csv": "text"} and op["outputs"] == {"form": "form", "groups": "json"}
    assert expected["operator_descriptions"][0]["form_counts"] == {"inputs": 0, "outputs": 1}
    assert expected["example"]["graph"]["nodes"][0]["operator"]["operator_id"] == op["operator_id"]
    for read in (alice.http, alice.mcp):
        assert read("discover", **criteria) == expected
        assert read("discover", query="--group")["operators"] == []
        assert read("discover", library_version="2.0")["example"] is None
    for read in (alice.cli, alice.http, alice.mcp):
        assert read("discover", query="tables@1.4.0 m49-regions.csv C6DDCD90") == expected
    assert alice.cli("list") == {"graphs": [], "capsules": []}


@pytest.mark.usefixtures("provisioned")
def test_reader_example_and_identifier_groups_across_surfaces(analysts, tmp_path, record_property):
    from operon.libraries import install_library
    from scripts.build_official_library import LIBRARY, build

    alice, _ = analysts
    install_library(tmp_path / "data", build(tmp_path / "dist"))
    criteria = dict(library_id="operon-seed", library_version=LIBRARY["version"], operator_id="operon-seed.read_table")
    listing = alice.mcp("discover", **criteria)
    assert listing == alice.http("discover", **criteria) == alice.cli("discover", **criteria)
    writer = alice.cli("discover", operator_id="operon-seed.to_csv")
    assert listing["form_info"] == writer["form_info"] == alice.cli("discover")["form_info"]
    assert listing["form_info"]["spot"]["axis"] == "sample" and listing["form_info"]["method"]["axis"] is None
    assert "info_columns" in listing["operator_descriptions"][0]["form_info"]["zh"]
    assert "info.transform" in writer["operator_descriptions"][0]["form_info"]["en"]
    record_property("form_info_catalog", json.dumps(listing["form_info"]))
    assert writer["operators"][0]["inputs"] == {"form": "form"}
    assert writer["operators"][0]["outputs"] == {"csv": "text"}
    for read in (alice.cli, alice.http, alice.mcp):
        assert read("discover", query=f"operon-seed@{LIBRARY['version']} 无表头 CSV_NO_HEADER") == listing
        for word in ("读取器", "reader"):
            assert read("discover", query=word, library_id="operon-seed") == listing
        for word in ("写出器", "CSV writer"):
            assert read("discover", query=word, library_id="operon-seed") == writer
    description, = listing["operator_descriptions"]
    fields = description["parameter_help"]
    assert [choice["value"] for choice in fields["representation"]["choices"]] == ["counts"]
    assert listing["operators"][0]["parameters"]["representation"] == {"type": "string", "required": False}
    assert fields.keys() == listing["operators"][0]["parameters"].keys()
    assert {choice["value"] for choice in fields["format"]["choices"]} == {
        "csv_header", "csv_no_header", "tsv_header", "tsv_no_header", "json"}
    assert "001" in fields["info_columns"]["en"] and "001" in fields["info_columns"]["zh"]
    assert "大整数" in fields["columns"]["zh"] and "large integers" in fields["columns"]["en"]
    example = listing["example"]
    graph = example["graph"]
    assert graph["nodes"][0]["operator"] == criteria
    assert "representation" not in graph["nodes"][0]["params"]
    revision = alice.mcp("save", graph=json.dumps(graph))["revision"]
    cap = alice.cli("build", revision=revision, inputs=json.dumps(example["inputs"]))["capsule_id"]
    assert graph["outputs"] == {}
    ordinary = alice.http("run", capsule=cap)
    audited = alice.cli("run", capsule=cap, retain_forms=True)
    assert ordinary["result"] == audited["result"] == {}
    assert ordinary["result_sha256"] == audited["result_sha256"] == analysis._digest({})
    first, = ordinary["steps"]
    complete, = audited["steps"]
    assert first == dict(complete, outputs={})
    form = complete["outputs"]["form"]
    assert first["port_sha256"] == {"form": analysis._digest(form)}
    assert first["outputs_sha256"] == analysis._digest(complete["outputs"])
    assert form["info"]["batch"] == ["001", "1", "001"] and form["data"] == [[2], [4], [6]]

    graph["nodes"].append(
        dict(id="write", operator={**criteria, "operator_id": "operon-seed.to_csv"},
             inputs={"form": "reader.form"}, params={}))
    graph["outputs"]["table"] = "write.csv"
    connected = dict(graph, nodes=[*graph["nodes"], dict(
        id="summarize", operator=dict(library_id="tables", library_version="1.4.0", operator_id="table.group"),
        inputs={"csv": "write.csv"}, params={"group": "batch", "value": "value"})])
    for read in (alice.cli, alice.http, alice.mcp):
        read("save", graph=json.dumps(connected), error="invalid_graph")
    revision = alice.http("save", graph=json.dumps(graph))["revision"]
    cap = alice.mcp("build", revision=revision, inputs=json.dumps({"source": "001,2\n1,8\n001,4\n"}))["capsule_id"]
    written = alice.cli("run", capsule=cap)
    output = alice.http("export", capsule=cap, run=written["run_id"], output="table")["files"]["result.csv"]
    assert output["content"] == written["result"]["table"] == "value,batch\r\n2.0,001\r\n8.0,1\r\n4.0,001\r\n"
    # The downloaded file becomes a new raw input in its own capsule.
    result = alice.mcp("group", csv=output["content"], group="batch", value="value")
    assert result["capsule_id"] != cap and result["result"].keys() == {"chart", "report"}
    groups = result["steps"][0]["outputs"]["groups"]
    assert groups == [
        {"group": "001", "count": 2, "sum": 6, "mean": 3},
        {"group": "1", "count": 1, "sum": 8, "mean": 8},
    ]
    assert result["steps"] == alice.http("run", capsule=result["capsule_id"])["steps"]
    record_property("group_identity", json.dumps(dict(capsule=cap, revision=revision,
                    writer_sha256=output["sha256"], grouped_capsule=result["capsule_id"],
                    groups=groups, result_sha256=result["result_sha256"])))


@pytest.mark.usefixtures("provisioned")
def test_long_ids_and_exact_count_exports_across_surfaces(analysts, tmp_path, record_property):
    from hashlib import sha256

    from operon.libraries import install_library, uninstall_library
    from scripts.build_official_library import build
    from test_official_form_formats import _node

    alice, _ = analysts
    installed = install_library(tmp_path / "data", build(tmp_path / "dist"))
    assert installed["version"] == "2.7.0"
    long_id = "0" * 131072 + '甲,"乙'
    quoted = '"' + long_id.replace('"', '""') + '"'
    ids = ["001", "1", long_id]
    values = [1000000000000000128, 2**53 + 1, 2**100]
    raw = f"001,{values[0]}\n1,{values[1]}\n{quoted},{values[2]}\n"
    csv = f"value,id\r\n{values[0]},001\r\n{values[1]},1\r\n{values[2]},{quoted}\r\n"
    params = dict(format="csv_no_header", column_names="id,value", columns="value", info_columns="id")
    # Exercise both the unconfirmed binary64 writer input and the confirmed JSON integer path.
    ordinary = _node("read_table", "input.raw", **params)
    counts = dict(_node("read_table", "input.raw", **params, representation="counts"), id="confirmed")
    graph = dict(graph_id="exact_exports", inputs={"raw": {"type": "text", "file": "values.csv"}},
                 nodes=[ordinary, counts, _node("to_csv", "read_table.form")],
                 outputs={"table": "to_csv.csv"})
    revision = alice.cli("save", graph=json.dumps(graph))["revision"]
    capsule = alice.http("build", revision=revision, inputs=json.dumps({"raw": raw}))["capsule_id"]
    uninstall_library(tmp_path / "data", installed["name"], installed["version"])
    records = []
    for read in (alice.cli, alice.http, alice.mcp):
        record = read("run", capsule=capsule, retain_forms=True)
        assert record["status"] == "succeeded" and record["revision"] == revision
        assert record["retain_forms"] is True and record["result"].keys() == {"table"}
        steps = {step["id"]: step["outputs"] for step in record["steps"]}
        plain = steps["read_table"]["form"]
        assert "representation" not in plain["info"] and type(plain["data"][0][0]) is float
        assert plain["info"]["id"] == ids and plain["data"] == [[v] for v in values]
        confirmed = steps["confirmed"]["form"]
        assert confirmed["info"] == dict(id=ids, missing_code=None, representation="counts")
        assert confirmed["data"] == [[v] for v in values] and all(type(x) is int for x, in confirmed["data"])
        location = dict(capsule=capsule, run=record["run_id"])
        table = read("export", **location, output="table")["files"]["result.csv"]
        assert table["content"] == csv == record["result"]["table"]
        assert table["sha256"] == sha256(csv.encode()).hexdigest()
        output = read("export", **location, format="json")["files"]["outputs.json"]
        body = output["content"].encode()
        assert output["sha256"] == record["result_sha256"] == sha256(body).hexdigest()
        # Comparing Python numbers alone would equate certain rounded floats with these integers.
        frozen = alice.cli("export-capsule", **location)["files"]["record.json"]["content"]
        assert json.loads(frozen)["record"] == record
        exact = json.loads(frozen, parse_float=str, parse_int=str)["record"]
        confirmed_step, = [s for s in exact["steps"] if s["id"] == "confirmed"]
        assert confirmed_step["outputs"]["form"]["data"] == [[str(v)] for v in values]
        assert "counts" not in exact["result"]
        assert json.loads(body) == record["result"]
        records.append(record)
    assert len({r["run_id"] for r in records}) == 3
    assert all(r["steps"] == records[0]["steps"] for r in records)
    record_property("exact_count_exports", json.dumps(dict(
        wheel=installed["digest"], revision=revision, capsule=capsule, long_id_chars=len(long_id),
        input_sha256=sha256(raw.encode()).hexdigest(), decimal_tokens=[str(v) for v in values],
        csv_sha256=table["sha256"], json_sha256=output["sha256"], runs=[r["run_id"] for r in records])))


@pytest.mark.usefixtures("provisioned")
def test_source_confirmation_is_frozen_and_checked_on_all_surfaces(analysts, tmp_path, record_property):
    from operon.libraries import install_library, uninstall_library
    from scripts import build_official_library as seed, build_spatial_library as spatial
    from test_official_form_formats import _node

    alice, _ = analysts
    clients = (alice.cli, alice.http, alice.mcp)
    for lib in (seed, spatial):
        install_library(tmp_path / "data", lib.build(tmp_path / "dist"))
    reader = _node("read_table", "input.raw", format="tsv_no_header",
                   column_names="id,total,a,b", info_columns="id,total")
    depth = dict(id="depth", operator=dict(library_id="operon-spatial", library_version=spatial.LIBRARY["version"],
                                          operator_id="spatial.normalize"),
                 inputs={"form": "read_table.form"}, params={"target": 100})
    graph = dict(graph_id="claims", inputs={"raw": {"type": "text", "file": "counts.tsv"}},
                 nodes=[reader, depth], outputs={})
    raw = json.dumps({"raw": "001\t10\t2\t4\n1\t20\t7\t3\n"})
    plans = []
    for confirmed in (False, True):
        if confirmed:
            reader["params"]["representation"] = "counts"
        revision = alice.http("save", graph=json.dumps(graph))["revision"]
        capsule = alice.cli("build", revision=revision, inputs=raw)["capsule_id"]
        plans.append((revision, capsule))
    assert all(len(set(values)) == 2 for values in zip(*plans))
    for lib in (seed, spatial):
        uninstall_library(tmp_path / "data", lib.LIBRARY["name"], lib.LIBRARY["version"])

    rejected, computed = [], []
    for client in clients:
        unknown, confirmed = plans
        error = client("run", capsule=unknown[1], error="step_failed")
        detail = error["detail" if client == alice.http else "details"]
        assert detail["failed_step"] == "depth" and "info.representation=counts" in json.dumps(error)
        failed = client("result", capsule=unknown[1], run=detail["run_id"], include_failed=True)["record"]
        assert failed["revision"] == unknown[0] and "result" not in failed
        assert "representation" not in failed["steps"][0]["outputs"]["form"]["info"]
        rejected.append(detail["run_id"])
        record = client("run", capsule=confirmed[1], retain_forms=True)
        assert record["status"] == "succeeded" and record["revision"] == confirmed[0]
        assert record["result"] == {} and record["retain_forms"] is True
        assert record["steps"][0]["outputs"]["form"]["info"]["representation"] == "counts"
        assert record["steps"][1]["outputs"]["form"]["info"] == dict(
            missing_code=None, id=["001", "1"], total=["10", "20"], transform="spatial.normalize")
        computed.append(record)
    assert len(set(rejected + [row["run_id"] for row in computed])) == 6
    assert all(row["steps"] == computed[0]["steps"] for row in computed)
    assert len({row["result_sha256"] for row in computed}) == 1
    record_property("source_confirmation", json.dumps(dict(
        plans=plans, clients=["cli", "http", "mcp"], rejected=rejected,
        succeeded=[row["run_id"] for row in computed], result=computed[0]["result_sha256"],
        normalized=computed[0]["steps"][1]["port_sha256"]["form"])))


@pytest.mark.usefixtures("provisioned")
def test_transform_chain_and_failed_imputation_across_surfaces(analysts, tmp_path, record_property):
    from operon.libraries import install_library, uninstall_library
    from scripts.build_official_library import LIBRARY, build
    from test_official_form_formats import _node

    alice, _ = analysts
    install_library(tmp_path / "data", build(tmp_path / "dist"))
    clients = (alice.cli, alice.http, alice.mcp)
    for name, terms in (("impute", "填补 median min_scale"), ("min_max_scale", "最小最大缩放"),
                        ("softmax", "概率 softmax")):
        entry = alice.http("discover", operator_id="operon-seed." + name)
        op, = entry["operators"]
        desc, = entry["operator_descriptions"]
        assert op["library_version"] == LIBRARY["version"] and op["inputs"] == {"form": "form"}
        assert op["outputs"] == {"form": "form", "summary": "json"}
        assert not entry.get("unsupported_operators")
        assert desc["parameter_help"].keys() == op["parameters"].keys()
        if name in {"min_max_scale", "softmax"}:
            assert "样本为行、特征为列" in desc["parameter_help"]["dim"]["zh"]
            assert "sample-by-feature" in desc["parameter_help"]["dim"]["en"]
        for read in clients:
            assert read("discover", query=terms) == entry
    graph = dict(graph_id="transforms", inputs={"raw": {"type": "text", "file": "measure.tsv"}},
                 nodes=[_node("read_table", "input.raw", format="tsv_no_header",
                              column_names="id,x,y", info_columns="id"),
                        _node("impute", "read_table.form", dim="feature"),
                        _node("min_max_scale", "impute.form", dim="sample"),
                        _node("softmax", "min_max_scale.form"),
                        _node("to_csv", "softmax.form")],
                 outputs={"csv": "to_csv.csv"})
    for submit in clients:
        submit("save", graph=json.dumps(graph), error="invalid_graph")
    graph["nodes"][1]["params"]["method"] = "mean"
    invalid = dict(graph, outputs=dict(graph["outputs"], summary="impute.summary"))
    for submit in clients:
        submit("save", graph=json.dumps(invalid), error="invalid_graph")
    saved = alice.mcp("save", graph=json.dumps(graph))
    revision = saved["revision"]
    raw = "001\t1\t3\n1\t\t2\n007\t5\t1\n"
    cap = alice.http("build", revision=revision, inputs=json.dumps({"raw": raw}))["capsule_id"]
    empty = alice.cli("build", revision=revision, inputs=json.dumps({"raw": "001\t\t\n1\t\t\n"}))["capsule_id"]
    uninstall_library(tmp_path / "data", LIBRARY["name"], LIBRARY["version"])
    runs = [submit("run", capsule=cap, retain_forms=True) for submit in clients]
    first = runs[0]
    assert len({run["run_id"] for run in runs}) == 3
    assert all(run["steps"] == first["steps"] and run["result"] == first["result"] for run in runs)
    assert [step["operator"] for step in first["steps"]] == [node["operator"] for node in graph["nodes"]]
    assert first["steps"][1]["outputs"]["summary"]["n_imputed"] == 1
    assert first["steps"][1]["outputs"]["form"]["data"] == [[1, 3], [3, 2], [5, 1]]
    assert first["steps"][2]["outputs"]["form"]["data"] == [[0, 1], [.5, .5], [1, 0]]
    assert first["steps"][2]["outputs"]["form"]["info"]["transform"] == "min_max_scale"
    assert first["steps"][3]["outputs"]["form"]["info"]["transform"] == "softmax"
    expected = ("x,y,id\r\n0.2689414322376251,0.7310585975646973,001\r\n"
                "0.5,0.5,1\r\n0.7310585975646973,0.2689414322376251,007\r\n")
    ordinary = alice.http("run", capsule=cap)
    assert ordinary["result"] == first["result"] == {"csv": expected}
    assert ordinary["result_sha256"] == first["result_sha256"] == analysis._digest(first["result"])
    assert ordinary["steps"] == [
        dict(step, outputs={k: v for k, v in step["outputs"].items() if k != "form"})
        for step in first["steps"]
    ]
    failure = alice.mcp("run", capsule=empty, error="step_failed")["details"]
    assert failure["failed_step"] == "impute"
    failed = dict(capsule=empty, run=failure["run_id"])
    for read in clients:
        out = read("export", capsule=cap, run=first["run_id"], output="csv")
        assert out["files"]["result.csv"]["content"] == expected
        read("export", **failed, output="csv", error="step_failed")
        record = read("result", **failed, include_failed=True)["record"]
        assert "result" not in record and [s["id"] for s in record["steps"]] == ["read_table", "impute"]
        assert record["checkpoint"]["completed"] == 1
    record_property("transform_surfaces", json.dumps(dict(
        acceptance=False, capsule=cap, revision=revision, runs=[run["run_id"] for run in runs],
        ordinary=ordinary["run_id"], result_sha256=first["result_sha256"],
        csv_sha256=out["files"]["result.csv"]["sha256"],
        failed=failed, stopped_at=failure["failed_step"])))


def test_missing_asset_admin_supply_and_same_capsule_recovery(analysts, tmp_path, monkeypatch):
    alice, bob = analysts
    accounts = Accounts(tmp_path / "data", tmp_path / "secrets")
    admin = Analyst(tmp_path, accounts, alice.client, "curator", role="admin")
    example = alice.mcp("discover", operator_id="table.m49_region")["example"]
    revision = alice.http("save", graph=json.dumps(example["graph"]))["revision"]
    capsule = alice.cli("build", revision=revision, inputs=json.dumps({"csv": "region,value\n142,7\n002,2\n142,4"}))["capsule_id"]
    required = alice.mcp("assets", capsule=capsule)
    assert required == alice.cli("assets", capsule=capsule) == alice.http("assets", capsule=capsule)
    runtime, file = required["files"]
    assert runtime["mount"] == FILENAME and runtime["selector"]["sha256"] == SHA256
    assert file["id"] == "m49_regions"
    assert all(item["error"] == "asset_not_found" and not item["verified"] for item in required["files"])
    assert admin.cli("assets")["files"] == [runtime, file]
    assert not (tmp_path / "data/assets").exists()
    assert alice.cli("list")["capsules"][0]["runs"] == []
    bob.http("assets", capsule=capsule, error="not_found")
    admin.cli("assets", capsule=capsule, error="not_found")
    failed = alice.http("run", capsule=capsule, error="environment_failed")["detail"]
    assert failed["failed_step"] is None

    digest = file["selector"]["sha256"]
    source = "基础数据/大区.csv"
    sources = json.dumps({SHA256: FILENAME, digest: source})
    alice.cli("link", sources=sources, error="forbidden")
    alice.mcp("link", sources=sources, error="permission_denied")
    denied = alice.client.post("/api/execute", headers={"Authorization": "Bearer " + alice.token},
                               json={"command": "analysis.link", "args": {"sources": sources}})
    assert denied.status_code == 403
    assert not (tmp_path / "data/assets").exists()
    error = admin.http("link", sources=sources, error="asset_source_missing")
    assert str(tmp_path) not in str(error)
    folder = tmp_path / "data/workspaces/curator"
    folder.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(runtime_path(), folder / FILENAME)
    admin.cli("link", sources=json.dumps({SHA256: FILENAME, digest: "../other/file.csv"}), error="asset_path_denied")
    admin.mcp("link", sources="{}", error="asset_plan_incomplete")
    path = tmp_path / "data/workspaces/curator" / source
    path.parent.mkdir(parents=True)
    path.write_bytes(b"wrong")
    admin.http("link", sources=sources, error="asset_mismatch")
    assert not (tmp_path / "data/assets").exists()
    shutil.copyfile(Path(__file__).parents[1] / "assets/tables/m49-regions.csv", path)
    receipt = admin.mcp("link", sources=sources)
    assert receipt == admin.http("link", sources=sources) == admin.cli("link", sources=sources)
    assert {f["sha256"] for f in receipt["files"]} == {SHA256, digest} and str(tmp_path) not in str(receipt)
    assert (folder / FILENAME).samefile(tmp_path / "data/assets/blobs" / SHA256)
    assert path.samefile(tmp_path / "data/assets/blobs" / digest)
    monkeypatch.setattr(analysis, "TABLES", tmp_path / "uninstalled")
    assert alice.cli("assets")["files"] == []
    linked = alice.http("assets", capsule=capsule)["files"]
    assert len(linked) == 2 and all(f["verified"] and f["error"] is None for f in linked)
    success = alice.mcp("run", capsule=capsule)
    assert success["run_id"] != failed["run_id"]
    assert success["result"].keys() == {"chart", "report"}
    assert success["steps"][0]["outputs"]["groups"] == [
        {"group": "Africa", "sum": 2, "mean": 2, "count": 1},
        {"group": "Asia", "sum": 11, "mean": 5.5, "count": 2},
    ]
    lookup = dict(capsule=capsule, run=success["run_id"])
    bundle = alice.cli("export", **lookup)
    assert bundle == alice.http("export", **lookup) == alice.mcp("export", **lookup)
    assert bundle["groups_source"] == "regions.groups" and bundle["files"].keys() == {"chart.svg", "report.txt"}
    assert alice.mcp("result", capsule=capsule, run=failed["run_id"], error="environment_failed")["details"] == failed
    for read in (alice.cli, alice.http, alice.mcp):
        record = read("result", capsule=capsule, run=failed["run_id"], include_failed=True)["record"]
        assert record["status"] == "failed" and record["steps"] == [] and "result" not in record
        assert record["error"]["code"] == "environment_failed" and record["error"]["reason"] == "asset_not_found"
    path.write_bytes(path.read_bytes().replace(b"Asia", b"asia"))
    runtime, damaged = alice.cli("assets", capsule=capsule)["files"]
    assert runtime["verified"] and runtime["selector"]["sha256"] == SHA256
    assert not damaged["verified"] and damaged["error"] == "asset_store_corrupt"
    alice.mcp("run", capsule=capsule, error="environment_failed")
    assert alice.http("result", **lookup) == success


def test_analysis_wildcard_cannot_publish_assets(analysts, tmp_path):
    accounts = Accounts(tmp_path / "data", tmp_path / "secrets")
    for scope, allowed in (("analysis.*", False), ("@analysis", False), ("analysis.link", True)):
        key = accounts.issue_mcp_key("owner", scope=scope)["key"]
        tools = {t.name for t in mcp_server.tool_definitions(account=accounts.verify_mcp_key(key))}
        assert ("analysis__link" in tools) == allowed
        response = mcp_server.dispatch_tool(tmp_path, key, "analysis.link", {"sources": "{}"})
        assert response["error"]["code"] == ("asset_plan_incomplete" if allowed else "scope_denied")


@pytest.mark.usefixtures("provisioned")
def test_discover_edit_freeze_run_and_reopen_across_surfaces(analysts):
    alice, _ = analysts
    discovery = alice.mcp("discover")
    assert {op["operator_id"] for op in discovery["operators"]} >= {
        "table.group", "chart.bar", "report.summary",
    }
    graph = discovery["example"]["graph"]
    assert graph["outputs"] == {"chart": "chart.svg", "report": "summary.report"}
    group = next(n for n in graph["nodes"] if n["operator"]["operator_id"] == "table.group")
    assert group["params"] == {"group": "group", "value": "value"}
    first = alice.http("save", graph=json.dumps(graph))
    group["params"] = {"group": "区域", "value": "金额"}
    edited = alice.cli("save", graph=json.dumps(graph, ensure_ascii=False))
    revision = edited["revision"]
    assert re.fullmatch("[0-9a-f]{64}", revision)
    assert revision != first["revision"]
    assert alice.mcp("show", revision=first["revision"])["graph"] == first["graph"]
    assert alice.http("show", revision=revision)["graph"] == edited["graph"]

    csv = '区域,金额\r\n"A&B",2\r\n东,-4\r\nA&B,\r\nA&B,8\r\n'
    built = alice.mcp("build", revision=revision, inputs=json.dumps({"csv": csv}, ensure_ascii=False))
    assert built["revision"] == revision
    capsule = built["capsule_id"]
    assert re.fullmatch("cap_[0-9a-f]{64}", capsule)
    run = alice.http("run", capsule=capsule)
    assert run["capsule_id"] == capsule and run["status"] == "succeeded"
    assert re.fullmatch("run_[0-9a-f]{32}", run["run_id"])
    result = run["result"]
    assert result.keys() == {"chart", "report"} and run["result_sha256"] == analysis._digest(result)
    grouped, chart_step, report_step = run["steps"]
    assert grouped["outputs"].keys() == {"groups"}
    assert grouped["outputs"]["groups"] == [
        {"group": "A&B", "count": 2, "sum": 10, "mean": 5},
        {"group": "东", "count": 1, "sum": -4, "mean": -4},
    ]
    assert grouped["port_sha256"]["groups"] == analysis._digest(grouped["outputs"]["groups"])
    assert chart_step["outputs"] == {"svg": result["chart"]}
    assert report_step["outputs"] == {"report": result["report"]}
    chart = ElementTree.fromstring(result["chart"])
    assert chart.tag == "{http://www.w3.org/2000/svg}svg"
    assert {"A&B", "东"} <= set(chart.itertext())
    assert '"A&B"' in result["report"] and '"东"' in result["report"]
    again = alice.cli("run", capsule=capsule)
    assert again["run_id"] != run["run_id"] and again["result"] == result
    assert again["steps"] == run["steps"] and again["result_sha256"] == run["result_sha256"]
    for read, record in ((alice.mcp, run), (alice.cli, again)):
        opened = read("result", capsule=capsule, run=record["run_id"])
        assert opened["run_id"] == record["run_id"]
        assert opened["capsule_id"] == capsule and opened["result"] == result
    index = alice.http("list")
    assert {row["revision"] for row in index["graphs"]} == {first["revision"], revision}
    saved, = index["capsules"]
    assert saved["capsule_id"] == capsule and saved["revision"] == revision
    assert sorted(saved["runs"]) == sorted([run["run_id"], again["run_id"]])


@pytest.mark.usefixtures("provisioned")
def test_agent_cannot_list_or_use_another_agents_analysis(analysts):
    alice, bob = analysts
    example = alice.cli("discover")["example"]
    revision = alice.mcp("save", graph=json.dumps(example["graph"]))["revision"]
    inputs = json.dumps(example["inputs"])
    capsule = alice.http("build", revision=revision, inputs=inputs)["capsule_id"]
    run = alice.mcp("run", capsule=capsule)["run_id"]
    bob.http("show", revision=revision, error="not_found")
    bob.cli("build", revision=revision, inputs=inputs, error="not_found")
    bob.mcp("run", capsule=capsule, error="not_found")
    bob.http("result", capsule=capsule, run=run, error="not_found")
    for read in (bob.http, bob.cli, bob.mcp):
        read("export", capsule=capsule, run=run, error="not_found")
    index = bob.mcp("list")
    assert index["graphs"] == [] and index["capsules"] == []
    assert alice.cli("list")["capsules"][0]["runs"] == [run]


@pytest.mark.usefixtures("provisioned")
def test_invalid_graph_and_failed_runs_remain_errors_across_surfaces(analysts):
    alice, _ = analysts
    graph = alice.http("discover")["example"]["graph"]
    revision = alice.cli("save", graph=json.dumps(graph))["revision"]
    chart = next(n for n in graph["nodes"] if n["operator"]["operator_id"] == "chart.bar")
    chart["inputs"]["groups"] = "input.csv"  # The writer requires a Form.
    alice.mcp("save", graph=json.dumps(graph), error="invalid_graph")
    inputs = json.dumps({"csv": "group,value\nA,1\nB,oops\n"})
    capsule = alice.cli("build", revision=revision, inputs=inputs)["capsule_id"]
    failure = alice.http("run", capsule=capsule, error="step_failed")["detail"]
    assert failure["status"] == "failed" and failure["capsule_id"] == capsule
    assert "result" not in failure and "outputs" not in failure
    run = failure["run_id"]
    for read in (alice.cli, alice.mcp):
        error = read("result", capsule=capsule, run=run, error="step_failed")
        assert error["details"] == failure
    for read in (alice.cli, alice.http, alice.mcp):
        read("export", capsule=capsule, run=run, error="step_failed")
    index = alice.http("list")
    assert [row["revision"] for row in index["graphs"]] == [revision]
    assert index["capsules"][0]["runs"] == [run]


@pytest.mark.usefixtures("provisioned")
def test_failed_step_inspection_is_explicit_private_and_verified(analysts, tmp_path, record_property):
    alice, bob = analysts
    graph = alice.http("discover")["example"]["graph"]
    group = next(node for node in graph["nodes"] if node["operator"]["operator_id"] == "table.group")
    graph["nodes"].insert(1, {**group, "id": "invalid", "params": {"group": "group", "value": "cost"}})
    report = next(node for node in graph["nodes"] if node["operator"]["operator_id"] == "report.summary")
    graph["nodes"].append(dict(report, id="cost_report", inputs={"groups": "invalid.form"}))
    graph["outputs"]["costs"] = "cost_report.report"
    inputs = json.dumps({"csv": "group,value,cost\nA,2,1\nA,4,wrong\n"})
    revision = alice.cli("save", graph=json.dumps(graph))["revision"]
    capsule = alice.mcp("build", revision=revision, inputs=inputs)["capsule_id"]
    failed = alice.http("run", capsule=capsule, error="step_failed")["detail"]
    assert failed["failed_step"] == "invalid"
    run = failed["run_id"]
    lookup = {"capsule": capsule, "run": run}
    path, = (tmp_path / "data/analysis").glob(f"*/capsules/{capsule}/runs/{run}.json")
    original = path.read_bytes()
    stored = json.loads(original)["record"]
    visible = {key: stored[key] for key in ("capsule_id", "run_id", "revision", "status", "steps", "error")}
    visible["checkpoint"] = {"completed": 1, "total": len(graph["nodes"]), "remote": False}
    first, last = visible["steps"]
    assert first["status"] == "succeeded" and first["id"] == group["id"]
    assert first["outputs"] == {
        "groups": [{"group": "A", "count": 2, "sum": 6.0, "mean": 3.0}],
        "form": {
            "dims": ["sample", "feature"],
            "labels": {"sample": {"A": 0}, "feature": {"count": 0, "sum": 1, "mean": 2}},
            "info": {"missing_code": None}, "axis_info": {}, "data": [[2, 6.0, 3.0]],
        },
    }
    assert first["port_sha256"] == {k: analysis._digest(v) for k, v in first["outputs"].items()}
    assert first["outputs_sha256"] == analysis._digest(first["outputs"])
    assert last["status"] == "failed" and last["id"] == "invalid" and "outputs" not in last
    assert visible["status"] == "failed" and visible["error"]["code"] == "step_failed"

    # Even the same frozen plan in another account cannot grant access to this run.
    assert bob.http("save", graph=json.dumps(graph))["revision"] == revision
    assert bob.cli("build", revision=revision, inputs=inputs)["capsule_id"] == capsule
    accounts = Accounts(tmp_path / "data", tmp_path / "secrets")
    limited = accounts.issue_mcp_key("alice", scope="analysis.list")["key"]
    denied = mcp_server.dispatch_tool(tmp_path, limited, "analysis.result", dict(lookup, include_failed=True))
    assert denied["error"]["code"] == "scope_denied" and "record" not in denied
    for read, other in ((alice.cli, bob.cli), (alice.http, bob.http), (alice.mcp, bob.mcp)):
        assert read("result", **lookup, include_failed=True) == {"record": visible}
        other("result", **lookup, include_failed=True, error="not_found")
        for options in ({}, {"include_failed": False}):
            error = read("result", **lookup, **options, error="step_failed")
            assert "steps" not in error.get("detail", error.get("details", {}))
        read("export", **lookup, error="step_failed")
        read("export", **lookup, format="json", error="step_failed")
    assert path.read_bytes() == original
    assert alice.cli("list")["capsules"][0]["runs"] == [run]
    assert bob.mcp("list")["capsules"][0]["runs"] == []
    record_property("failed_inspection", json.dumps(visible, sort_keys=True))

    retry = alice.mcp("run", capsule=capsule, resume_from=run, error="step_failed")["details"]["run_id"]
    assert retry != run
    for read in (alice.cli, alice.http, alice.mcp):
        inspected = read("result", capsule=capsule, run=retry, include_failed=True)["record"]
        assert inspected == dict(visible, run_id=retry, resume_from=run, reused_steps=1)
        assert "checkpoint_scope" not in inspected and "resume_sha256" not in inspected
    assert path.read_bytes() == original

    # Neither a changed checkpoint nor fabricated outputs beyond it can be exposed.
    other_inputs = json.dumps({"csv": "group,value,cost\nA,200,1\nA,400,2\n"})
    alternate = alice.cli("build", revision=revision, inputs=other_inputs)["capsule_id"]
    replacement = alice.cli("run", capsule=alternate, retain_forms=True)["steps"][0]
    assert replacement["outputs_sha256"] != first["outputs_sha256"]
    for index in (0, 1):
        changed = json.loads(original)["record"]
        step = changed["steps"][index]
        for key in ("outputs", "outputs_sha256", "port_sha256"):
            step[key] = replacement[key]
        path.write_bytes(analysis._encode({"record": changed, "sha256": analysis._digest(changed)}))
        for read in (alice.cli, alice.http, alice.mcp):
            error = read("result", **lookup, include_failed=True, error="integrity_error")
            assert "steps" not in str(error)


@pytest.mark.usefixtures("provisioned")
def test_group_uses_only_explicit_inputs_and_keeps_real_failures(analysts):
    alice, bob = analysts
    for surface in (alice.cli, alice.http, alice.mcp):
        for csv in ("", "file.csv", "x,y,y\nA,1,2", "x,z\nA,1", " ,y\nA,2", "x,y\n" + "a" * 1048576):
            surface("group", csv=csv, group="x", value="y", error="invalid_inputs")
        surface("group", csv="x,y\nA,1", group="x", value="x", error="invalid_inputs")
    assert alice.cli("list") == {"graphs": [], "capsules": []}
    failure = alice.mcp("group", csv="x,y\nA,wrong", group="x", value="y", error="step_failed")["details"]
    assert failure["status"] == "failed" and failure["failed_step"] == "grouped"
    lookup = dict(capsule=failure["capsule_id"], run=failure["run_id"])
    assert alice.http("result", **lookup, error="step_failed")["detail"] == failure
    bob.cli("result", **lookup, error="not_found")
    args = dict(csv="--group,--value\nA,-4\nA,8", group="--group", value="--value")
    for surface in (alice.http, alice.mcp):
        grouped = surface("group", **args)["steps"][0]
        assert grouped["outputs"] == {"groups": [{"group": "A", "count": 2, "sum": 4, "mean": 2}]}


@pytest.mark.usefixtures("provisioned")
def test_history_matches_verified_column_pairs_without_opening_other_runs(analysts, monkeypatch):
    alice, bob = analysts
    args = dict(group="门店", value="收入")
    raw = "门店,收入,支出\n西店,12,3\n"
    first = alice.cli("group", csv=raw, **args)
    second = alice.http("run", capsule=first["capsule_id"])
    graph = alice.cli("show", revision=first["revision"])["graph"]
    next(node for node in graph["nodes"] if node["operator"]["operator_id"] == "table.group")["params"]["value"] = " 收入 "
    revision = alice.http("save", graph=json.dumps(graph))["revision"]
    built = alice.cli("build", revision=revision, inputs=json.dumps({"csv": raw}))
    spaced = alice.http("run", capsule=built["capsule_id"])
    failed = alice.mcp("group", csv="门店,收入\n西店,错\n", **args, error="step_failed")["details"]
    unrelated = alice.mcp("group", csv=raw, group="门店", value="支出")
    before = alice.cli("list")
    expected = sorted([{k: r[k] for k in ("capsule_id", "revision", "run_id", "status")}
                       for r in (first, second, spaced, failed)], key=lambda r: (r["capsule_id"], r["run_id"]))
    read = analysis._read

    def guarded(path):
        assert path.stem != unrelated["run_id"]
        return read(path)

    def forbidden(*args, **kwargs):
        pytest.fail("history must not execute, write or consult installed operators")

    monkeypatch.setattr(analysis, "_read", guarded)
    monkeypatch.setattr(analysis, "_catalog", forbidden)
    monkeypatch.setattr(analysis, "_create", forbidden)
    monkeypatch.setattr(analysis.interpreter, "execute", forbidden)
    for surface in (alice.cli, alice.http, alice.mcp):
        assert surface("list", **args) == {**args, "matches": expected}
        assert surface("list", group="门店", value="收")["matches"] == []
        for bad in ({"group": "门店"}, {"value": "收入"}, {"group": "x", "value": " x "}, {"group": " ", "value": "y"}):
            surface("list", **bad, error="invalid_argument")
    assert bob.mcp("list", **args) == {**args, "matches": []}
    assert alice.http("list") == before
    path, = (alice.root / "data" / "analysis").glob(f"*/capsules/*/runs/{first['run_id']}.json")
    path.write_bytes(b'{}')
    remaining = [row for row in expected if row["run_id"] != first["run_id"]]
    assert alice.mcp("list", **args) == {**args, "matches": remaining, "unavailable_count": 1}
    for verb in ("result", "export"):
        alice.mcp(verb, capsule=first["capsule_id"], run=first["run_id"], error="integrity_error")


def test_history_filters_require_result_access(analysts, tmp_path):
    alice, _ = analysts
    accounts = Accounts(tmp_path / "data", tmp_path / "secrets")
    key = accounts.issue_mcp_key("alice", scope="analysis.list")["key"]
    tool, = mcp_server.tool_definitions(account=accounts.verify_mcp_key(key))
    assert tool.name == "analysis__list" and tool.input_schema["properties"] == {}
    assert "column" not in tool.description and "run IDs only" in tool.description
    assert mcp_server.dispatch_tool(tmp_path, key, "analysis.list", {}) == alice.cli("list")
    denied = mcp_server.dispatch_tool(tmp_path, key, "analysis.list", {"group": "x", "value": "y"})
    assert denied["error"]["code"] == "scope_denied"


def test_review_checks_only_the_selected_peer_after_local_verification(analysts, tmp_path, monkeypatch):
    from operon.root_remote import RemoteAdapter
    from operon.root_state import root_fingerprint

    alice, bob = analysts
    peer = tmp_path / "peer root"
    remote = Accounts(peer / "data", peer / "secrets")
    remote.create("chief", "owner", password="Chief-Test-12345")
    remote.create("worker", "agent", password="Worker-Test-12345")
    command = shlex.join([sys.executable, "-B", "-m", "operon.root_cli", "--root", str(peer), "__remote-exec"])
    RemoteAdapter(tmp_path, tmp_path / "data", actor="owner").add("lab", "loopback", exec=command)
    adapter = RemoteAdapter(tmp_path, tmp_path / "data", actor="alice")
    adapter.login("lab", "Worker-Test-12345", username="worker")
    profile = adapter.profile_path("lab")
    before = profile.read_bytes()
    root_id = root_fingerprint(peer)
    example = alice.cli("discover")["example"]
    revision = alice.http("save", graph=json.dumps(example["graph"]))["revision"]
    raw = "group,value\nlocal-only,5\n"
    capsule = alice.mcp("build", revision=revision, inputs=json.dumps({"csv": raw}))["capsule_id"]
    args = dict(capsule=capsule, target="lab", expected_root_id=root_id, expected_account="worker")
    calls = []
    execute = RemoteAdapter.execute

    def capture(self, profile, method, params=None, **kwargs):
        calls.append((method, params))
        return execute(self, profile, method, params, **kwargs)

    monkeypatch.setattr(RemoteAdapter, "execute", capture)
    preview = alice.http("preview", capsule=capsule)
    accounts = Accounts(tmp_path / "data", tmp_path / "secrets")
    for scope in ("analysis.*", "remote.check", "analysis.review", "remote.check,analysis.preview"):
        key = accounts.issue_mcp_key("alice", scope=scope)["key"]
        assert "analysis__review" not in {t.name for t in mcp_server.tool_definitions(account=accounts.verify_mcp_key(key))}
        denied = mcp_server.dispatch_tool(tmp_path, key, "analysis.review", args)
        assert denied["error"]["code"] == "scope_denied"
    for read in (bob.cli, bob.http, bob.mcp):
        read("review", **args, error="not_found")
    for read in (alice.cli, alice.http, alice.mcp):
        for field in ("expected_root_id", "expected_account"):
            read("review", **{**args, field: "changed"}, error="remote_target_changed")
    assert not calls
    for granted, read in ((False, alice.cli), (True, alice.http), (False, alice.mcp)):
        remote.set_compute_grant("worker", root_id, granted=granted, actor="chief")
        reply = read("review", **args)
        assert reply == {**preview, "target": {"name": "lab", "root_id": root_id, "account": "worker"},
                         "signed_in": True, "compute_granted": granted, "analysis_submission": False, "quota": None}
        assert reply["cost"] is None and not reply["sent"] and "local-only" not in str(reply)
        assert [method for method, _ in calls] == ["root.info", "compute.access"]
        assert all(not params for _, params in calls)
        calls.clear()
    remote.revoke_remote_session(adapter._session_for(adapter.get("lab")))
    for read in (alice.cli, alice.http, alice.mcp):
        denied = read("review", **args, error="remote_session_revoked")
        assert "rses1_" not in str(denied) and "local-only" not in str(denied)
    calls.clear()
    assert alice.cli("list")["capsules"][0]["runs"] == []
    plan_path, = (tmp_path / "data" / "analysis").glob(f"*/capsules/{capsule}/plan.json")
    plan = json.loads(plan_path.read_bytes())
    plan["files"]["graph.json"] += "private-material"
    # Storage encoding is checked before the frozen file digests.
    canonical = json.dumps(plan, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    for text, code in ((json.dumps(plan), "integrity_error"), (canonical, "invalid_plan")):
        plan_path.write_bytes(text.encode("utf-8"))
        for read in (alice.cli, alice.http, alice.mcp):
            denied = read("review", **args, error=code)
            assert "private-material" not in str(denied) and "local-only" not in str(denied)
        assert not calls
    assert profile.read_bytes() == before
    assert not (peer / "data" / "incoming").exists()
