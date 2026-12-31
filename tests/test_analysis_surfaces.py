"""Cross-surface checks for docs/protocol/graph.md and docs/protocol/capsule-run.md."""

import asyncio
from datetime import timedelta
import io
import json
import re
from uuid import uuid4
import socket
import ssl
from unittest.mock import patch
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
import shutil
from xml.etree import ElementTree

import pytest
import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

from operonsi import analysis, entry, mcp_server
from operonsi.accounts import Accounts
from operonsi.lan_identity import ensure_identity
from operonsi.serve import create_gateway
from test_studio_analysis_live import _serve_studio
from runtime_assets import install, runtime_path
from scripts.build_operator_runtime import FILENAME, SHA256


class Analyst:
    def __init__(self, root, accounts, client, username, role="user"):
        self.root = root
        self.ca_file = root / "data/OperonSI-Trust.cer"
        self.client = client
        password = f"{username}-Test-12345"
        self.username, self.password = username, password
        accounts.create(username, password=password)
        if role == "admin":
            owner = next(row for row in accounts.list() if row.get("is_owner"))
            accounts.set_role(owner, username, "admin")
        login = client.post("/api/auth/login", json={"account": username, "password": password})
        assert login.status_code == 200
        self.token = login.json()["token"]
        self.mcp_key = accounts.issue_mcp_key(username, scope="@all")["key"]
        self.api_key = accounts.issue_api_key(username, scope="@all")["key"]

    def cli(self, verb, *, error=None, source_path=None, **args):
        if isinstance(args.get("files"), str):
            args["files"] = json.loads(args["files"])
        argv = ["--url", str(self.client.base_url), "--ca-file", str(self.ca_file),
                "--user", self.username, "--password-stdin",
                "analysis", verb, "--args", json.dumps(args)]
        if source_path is not None:
            argv += ["--source-path", source_path]
        out, err = io.StringIO(), io.StringIO()
        with patch("sys.stdin", io.StringIO(self.password + "\n")), redirect_stdout(out), redirect_stderr(err):
            code = entry.main(argv)
        assert (code == 0) == (error is None), (out.getvalue(), err.getvalue())
        if error:
            failure = json.loads(err.getvalue())["error"]
            assert failure["code"] == error, failure
            return failure
        return json.loads(out.getvalue())["result"]

    def http(self, verb, *, error=None, source_path=None, **args):
        body = {"command": "analysis." + verb, "args": args}
        if source_path is not None:
            body["source_path"] = source_path
        response = self.client.post(
            "/api/execute", headers={"Authorization": "Bearer " + self.api_key}, json=body,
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
            async with httpx.AsyncClient(headers={"Authorization": "Bearer " + self.mcp_key},
                                         verify=ssl.create_default_context(cafile=str(self.ca_file)),
                                         trust_env=False, timeout=120) as client:
                async with streamable_http_client(str(self.client.base_url.join("/mcp")),
                                                  http_client=client) as (read, write, _):
                    async with ClientSession(read, write, read_timeout_seconds=timedelta(seconds=135)) as session:
                        await session.initialize()
                        return await session.call_tool("analysis__" + verb.replace("-", "_"), args)

        reply = asyncio.run(call())
        assert reply.isError is (error is not None), reply.content
        body = json.loads(reply.content[0].text)
        if error:
            assert body["error"]["code"] == error, body
            return body["error"]
        return body


def _build(call, *, revision, inputs, error=None):
    analyst = call.__self__
    selected = {}
    for name, value in json.loads(inputs).items():
        suffix = ".tsv" if "\t" in value else ".csv"
        response = analyst.client.post(
            "/api/workspace/upload", headers={"Authorization": "Bearer " + analyst.api_key},
            params={"directory": "~/data/", "name": uuid4().hex + suffix}, content=value.encode(),
        )
        assert response.status_code == 201, response.text
        selected[name] = call("inspect", graph_inputs=True, path=response.json()["path"])
    return call("build-files", revision=revision, files=selected, error=error)


def _group(call, *, csv, group, value, error=None):
    graph = analysis._group_graph(group, value)
    graph["graph_id"] = "group_" + uuid4().hex
    saved = call("save", graph=json.dumps(graph), create_only=True)
    built = _build(call, revision=saved["revision"], inputs=json.dumps({"csv": csv}))
    return call("run", capsule=built["capsule_id"], error=error)


@pytest.fixture
def analysts(tmp_path):
    accounts = Accounts(tmp_path / "data", tmp_path / "secrets")
    accounts.mint_bootstrap_token()
    first = accounts.bootstrap("owner")
    accounts.change_password("owner", first["password"], "Owner-Test-12345")
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        origin = f"https://127.0.0.1:{listener.getsockname()[1]}"
        cert, key, ca = ensure_identity(tmp_path, ["127.0.0.1"])
        verify = ssl.create_default_context(cafile=str(ca))
        app = create_gateway(tmp_path, allow_configured_mcp=True, advertised_endpoint=origin + "/mcp")
        with _serve_studio(app, listener, ssl_certfile=cert, ssl_keyfile=key), \
             httpx.Client(base_url=origin, trust_env=False, verify=verify, timeout=120) as client:
            yield tuple(Analyst(tmp_path, accounts, client, user) for user in ("alice", "bob"))


@pytest.fixture
def provisioned(tmp_path):
    install(tmp_path / "data")


def test_search_and_describe_file_operator_across_surfaces(analysts):
    alice, _ = analysts
    criteria = dict(query="地区代码", library_id="tables", operator_id="table.m49_region", library_version="1.4.2")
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
        assert read("discover", query="tables@1.4.2 m49-regions.csv C6DDCD90") == expected
    assert alice.cli("list") == {"graphs": [], "capsules": []}


@pytest.mark.usefixtures("provisioned")
def test_reader_example_and_identifier_groups_across_surfaces(analysts, tmp_path, record_property):
    from operonsi.libraries import install_library
    from scripts.build_official_library import LIBRARY, build

    alice, _ = analysts
    install_library(tmp_path / "data", build(tmp_path / "dist"))
    criteria = dict(library_id="operonsi-seed", library_version=LIBRARY["version"], operator_id="operonsi-seed.read_table")
    listing = alice.mcp("discover", **criteria)
    assert listing == alice.http("discover", **criteria) == alice.cli("discover", **criteria)
    writer = alice.cli("discover", operator_id="operonsi-seed.to_csv")
    assert listing["form_info"] == writer["form_info"] == alice.cli("discover")["form_info"]
    assert listing["form_info"]["spot"]["axis"] == "sample" and listing["form_info"]["method"]["axis"] is None
    assert "info_columns" in listing["operator_descriptions"][0]["form_info"]["zh"]
    assert "info.transform" in writer["operator_descriptions"][0]["form_info"]["en"]
    record_property("form_info_catalog", json.dumps(listing["form_info"]))
    assert writer["operators"][0]["inputs"] == {"form": "form"}
    assert writer["operators"][0]["outputs"] == {"csv": "text"}
    for read in (alice.cli, alice.http, alice.mcp):
        assert read("discover", query=f"operonsi-seed@{LIBRARY['version']} 无表头 CSV_NO_HEADER") == listing
        for word in ("读取器", "reader"):
            assert read("discover", query=word, library_id="operonsi-seed") == listing
        for word in ("写出器", "CSV writer"):
            assert read("discover", query=word, library_id="operonsi-seed") == writer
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
    cap = _build(alice.cli, revision=revision, inputs=json.dumps(example["inputs"]))["capsule_id"]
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
        dict(id="write", operator={**criteria, "operator_id": "operonsi-seed.to_csv"},
             inputs={"form": "reader.form"}, params={}))
    graph["outputs"]["table"] = "write.csv"
    connected = dict(graph, nodes=[*graph["nodes"], dict(
        id="summarize", operator=dict(library_id="tables", library_version="1.4.2", operator_id="table.group"),
        inputs={"csv": "write.csv"}, params={"group": "batch", "value": "value"})])
    for read in (alice.cli, alice.http, alice.mcp):
        read("save", graph=json.dumps(connected), error="invalid_graph")
    revision = alice.http("save", graph=json.dumps(graph), base_revision=revision)["revision"]
    cap = _build(alice.mcp, revision=revision, inputs=json.dumps({"source": "001,2\n1,8\n001,4\n"}))["capsule_id"]
    written = alice.cli("run", capsule=cap)
    output = alice.http("export", capsule=cap, run=written["run_id"], output="table")["files"]["result.csv"]
    assert output["content"] == written["result"]["table"] == "value,batch\r\n2.0,001\r\n8.0,1\r\n4.0,001\r\n"
    # The downloaded file becomes a new raw input in its own capsule.
    result = _group(alice.mcp, csv=output["content"], group="batch", value="value")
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

    from operonsi.libraries import install_library, uninstall_library
    from scripts.build_official_library import build
    from test_official_form_formats import _node

    alice, _ = analysts
    installed = install_library(tmp_path / "data", build(tmp_path / "dist"))
    assert installed["version"] == "2.7.1"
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
    capsule = _build(alice.http, revision=revision, inputs=json.dumps({"raw": raw}))["capsule_id"]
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
    from operonsi.libraries import install_library, uninstall_library
    from scripts import build_official_library as seed, build_spatial_library as spatial
    from test_official_form_formats import _node

    alice, _ = analysts
    clients = (alice.cli, alice.http, alice.mcp)
    for lib in (seed, spatial):
        install_library(tmp_path / "data", lib.build(tmp_path / "dist"))
    reader = _node("read_table", "input.raw", format="tsv_no_header",
                   column_names="id,total,a,b", info_columns="id,total")
    depth = dict(id="depth", operator=dict(library_id="operonsi-spatial", library_version=spatial.LIBRARY["version"],
                                          operator_id="spatial.normalize"),
                 inputs={"form": "read_table.form"}, params={"target": 100})
    graph = dict(graph_id="claims", inputs={"raw": {"type": "text", "file": "counts.tsv"}},
                 nodes=[reader, depth], outputs={})
    raw = json.dumps({"raw": "001\t10\t2\t4\n1\t20\t7\t3\n"})
    plans = []
    for confirmed in (False, True):
        if confirmed:
            reader["params"]["representation"] = "counts"
        base = {"base_revision": plans[-1][0]} if plans else {}
        revision = alice.http("save", graph=json.dumps(graph), **base)["revision"]
        capsule = _build(alice.cli, revision=revision, inputs=raw)["capsule_id"]
        plans.append((revision, capsule))
    assert all(len(set(values)) == 2 for values in zip(*plans))
    for lib in (seed, spatial):
        uninstall_library(tmp_path / "data", lib.LIBRARY["name"], lib.LIBRARY["version"])

    rejected, computed = [], []
    for client in clients:
        unknown, confirmed = plans
        error = client("run", capsule=unknown[1], error="step_failed")
        detail = error["details" if client == alice.mcp else "detail"]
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
    from operonsi.libraries import install_library, uninstall_library
    from scripts.build_official_library import LIBRARY, build
    from test_official_form_formats import _node

    alice, _ = analysts
    install_library(tmp_path / "data", build(tmp_path / "dist"))
    clients = (alice.cli, alice.http, alice.mcp)
    for name, terms in (("impute", "填补 median min_scale"), ("min_max_scale", "最小最大缩放"),
                        ("softmax", "概率 softmax")):
        entry = alice.http("discover", operator_id="operonsi-seed." + name)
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
    cap = _build(alice.http, revision=revision, inputs=json.dumps({"raw": raw}))["capsule_id"]
    empty = _build(alice.cli, revision=revision, inputs=json.dumps({"raw": "001\t\t\n1\t\t\n"}))["capsule_id"]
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
    capsule = _build(alice.cli, revision=revision, inputs=json.dumps({"csv": "region,value\n142,7\n002,2\n142,4"}))["capsule_id"]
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
    from operonsi.assets import library_files

    for analyst in (alice, admin):
        analyst.cli("link", sources="{}", error="unknown_command")
        analyst.mcp("link", sources="{}", error="tool_unknown")
        denied = alice.client.post("/api/execute", headers={"Authorization": "Bearer " + analyst.api_key},
                                   json={"command": "analysis.link", "args": {"sources": "{}"}})
        assert denied.status_code == 404
    assert not (tmp_path / "data/assets").exists()

    def deploy(command, **args):
        response = admin.client.post("/api/execute", headers={"Authorization": "Bearer " + admin.api_key},
                                     json={"command": "asset." + command, "args": args})
        return response.raise_for_status().json()["result"]

    plan = deploy("generate", library="tables", version=analysis._TABLE_VERSION, operators=["table.m49_region"])
    assert plan["path"].startswith("@root/asset-plans/") and "https" not in json.dumps(plan)
    ref = {k: plan[k] for k in ("plan_id", "content_sha256")}
    assert deploy("deploy", **ref)["network_downloads"] == 2

    sources = {SHA256: runtime_path(), digest: Path(__file__).parents[1] / "assets/tables/m49-regions.csv"}

    def local_download(entry, urls, target, limit):
        path = sources[entry["sha256"]]
        assert path.stat().st_size <= limit and urls and all(url.startswith("https://") for url in urls)
        shutil.copyfile(path, target)

    monkeypatch.setattr(library_files, "_download", local_download)
    receipt = deploy("deploy", confirm=True, **ref)
    assert {item["sha256"] for item in receipt["installed"]} == {SHA256, digest}
    assert str(tmp_path) not in str(receipt)
    retry = deploy("deploy", confirm=True, **ref)
    assert not retry["installed"] and len(retry["skipped"]) == 2
    path = tmp_path / "data/assets/blobs" / digest
    assert not path.samefile(sources[digest])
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
    for scope in ("analysis.*", "@analysis", "@all"):
        key = accounts.issue_mcp_key("owner", scope=scope)["key"]
        tools = {t.name for t in mcp_server.tool_definitions(account=accounts.verify_mcp_key(key))}
        assert "analysis__link" not in tools
        assert ("asset__generate" in tools) == (scope == "@all")
        response = mcp_server.dispatch_tool(tmp_path, key, "analysis.link", {"sources": "{}"})
        assert response["error"]["code"] == "tool_unknown"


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
    edited = alice.cli("save", graph=json.dumps(graph, ensure_ascii=False), base_revision=first["revision"])
    revision = edited["revision"]
    assert re.fullmatch("[0-9a-f]{64}", revision)
    assert revision != first["revision"]
    assert alice.mcp("show", revision=first["revision"])["graph"] == first["graph"]
    assert alice.http("show", revision=revision)["graph"] == edited["graph"]

    csv = '区域,金额\r\n"A&B",2\r\n东,-4\r\nA&B,\r\nA&B,8\r\n'
    built = _build(alice.mcp, revision=revision, inputs=json.dumps({"csv": csv}, ensure_ascii=False))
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
    capsule = _build(alice.http, revision=revision, inputs=inputs)["capsule_id"]
    run = alice.mcp("run", capsule=capsule)["run_id"]
    bob.http("show", revision=revision, error="not_found")
    _build(bob.cli, revision=revision, inputs=inputs, error="not_found")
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
    capsule = _build(alice.cli, revision=revision, inputs=inputs)["capsule_id"]
    failure = alice.http("run", capsule=capsule, error="step_failed")["detail"]
    assert failure["status"] == "failed" and failure["capsule_id"] == capsule
    assert "result" not in failure and "outputs" not in failure
    run = failure["run_id"]
    for read in (alice.cli, alice.mcp):
        error = read("result", capsule=capsule, run=run, error="step_failed")
        assert error["details" if read == alice.mcp else "detail"] == failure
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
    capsule = _build(alice.mcp, revision=revision, inputs=inputs)["capsule_id"]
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
    assert _build(bob.cli, revision=revision, inputs=inputs)["capsule_id"] == capsule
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
    alternate = _build(alice.cli, revision=revision, inputs=other_inputs)["capsule_id"]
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
    alice.cli("group", csv="x,y\nA,1", group="x", value="y", error="unknown_command")
    alice.mcp("group", csv="x,y\nA,1", group="x", value="y", error="tool_unknown")
    for surface in (alice.cli, alice.http, alice.mcp):
        surface("save", graph=json.dumps(analysis._group_graph("x", "x")), error="invalid_graph")
    assert alice.cli("list") == {"graphs": [], "capsules": []}
    revision = alice.http("save", graph=json.dumps(analysis._group_graph("x", "y")))["revision"]
    for surface in (alice.cli, alice.http, alice.mcp):
        for csv in ("", "file.csv", "x,y,y\nA,1,2", "x,z\nA,1", " ,y\nA,2"):
            surface("build-files", revision=revision, files={"csv": {"text": csv}}, error="invalid_inputs")
        _build(surface, revision=revision, inputs=json.dumps({"csv": "x,y\n" + "a" * 1048576}), error="invalid_inputs")
    assert not alice.http("list")["capsules"]
    failure = _group(alice.mcp, csv="x,y\nA,wrong", group="x", value="y", error="step_failed")["details"]
    assert failure["status"] == "failed" and failure["failed_step"] == "grouped"
    lookup = dict(capsule=failure["capsule_id"], run=failure["run_id"])
    assert alice.http("result", **lookup, error="step_failed")["detail"] == failure
    bob.cli("result", **lookup, error="not_found")
    args = dict(csv="--group,--value\nA,-4\nA,8", group="--group", value="--value")
    for surface in (alice.http, alice.mcp):
        grouped = _group(surface, **args)["steps"][0]
        assert grouped["outputs"] == {"groups": [{"group": "A", "count": 2, "sum": 4, "mean": 2}]}


@pytest.mark.usefixtures("provisioned")
def test_history_matches_verified_column_pairs_without_opening_other_runs(analysts, monkeypatch):
    alice, bob = analysts
    args = dict(group="门店", value="收入")
    raw = "门店,收入,支出\n西店,12,3\n"
    first = _group(alice.cli, csv=raw, **args)
    second = alice.http("run", capsule=first["capsule_id"])
    graph = alice.cli("show", revision=first["revision"])["graph"]
    next(node for node in graph["nodes"] if node["operator"]["operator_id"] == "table.group")["params"]["value"] = " 收入 "
    revision = alice.http("save", graph=json.dumps(graph), base_revision=first["revision"])["revision"]
    built = _build(alice.cli, revision=revision, inputs=json.dumps({"csv": raw}))
    spaced = alice.http("run", capsule=built["capsule_id"])
    failed = _group(alice.mcp, csv="门店,收入\n西店,错\n", **args, error="step_failed")["details"]
    unrelated = _group(alice.mcp, csv=raw, group="门店", value="支出")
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


def test_withdrawn_delegation_leaves_private_capsule_local(analysts, tmp_path):
    alice, bob = analysts
    example = alice.cli("discover")["example"]
    revision = alice.http("save", graph=json.dumps(example["graph"]))["revision"]
    cap = _build(alice.mcp, revision=revision, inputs=json.dumps(example["inputs"]))["capsule_id"]
    before = alice.cli("preview", capsule=cap)
    for who in (alice, bob):
        for verb in ("review", "delegate", "collect", "cancel-remote"):
            who.cli(verb, capsule=cap, error="unknown_command")
            who.mcp(verb, capsule=cap, error="tool_unknown")
            reply = who.client.post("/api/execute", headers={"Authorization": "Bearer " + who.api_key},
                                    json={"command": "analysis." + verb, "args": {"capsule": cap}})
            assert reply.status_code == 404 and reply.json()["error"]["code"] == "unknown_command"
    assert alice.http("preview", capsule=cap) == before
    assert not (tmp_path / "data/incoming").exists()
    assert alice.cli("list")["capsules"][0]["runs"] == []
    plan_path, = (tmp_path / "data/analysis").glob(f"*/capsules/{cap}/plan.json")
    plan = json.loads(plan_path.read_bytes())
    plan["files"]["graph.json"] += "private-material"
    canonical = json.dumps(plan, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    for text, code in ((json.dumps(plan), "integrity_error"), (canonical, "invalid_plan")):
        plan_path.write_bytes(text.encode("utf-8"))
        for read in (alice.cli, alice.http, alice.mcp):
            denied = read("preview", capsule=cap, error=code)
            assert "private-material" not in str(denied)
