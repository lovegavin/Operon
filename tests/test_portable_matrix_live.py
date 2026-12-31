"""Studio file selection and frozen matrix execution per docs/protocol/{graph,capsule-run}.md."""

from hashlib import sha256
import json
import os
from pathlib import Path
import sys

import httpx
import pytest

from operonsi import analysis
from operonsi.capsules import exchange
from scripts import build_matrix_library as matrix, build_official_library as seed
from test_analysis_exchange_flow import analysis_cli
from test_codex_library_graph_live import _application, _change, _rejected
from test_codex_mcp_live import _codex, _payload, native_client
from test_codex_portable_peer_live import Initiator, _browser, _login, _release_sums
from test_codex_queue_live import _select
from test_matrix_branches import TEXT, _check, _graph as paired_graph
from test_matrix_market import CASES, TRIPLET, _reference
from test_matrix_market_exchange import NAMES, _graph as sparse_graph
from test_portable_matrix_history import replay
from test_public_case_matrix import _hash, _store, _verify, _write
from test_studio_analysis_live import studio_chrome
from test_supplied_library_live import _execute


def _cases():
    graph = sparse_graph(CASES[0], ["NA", "01"], ["1", "001"])
    # Siblings are saved in ID order within each dependency layer.
    nodes = {n["id"]: n for n in graph["nodes"]}
    graph["nodes"] = [nodes[key] for key in ("read_mtx", "select", "cpm", "to_mtx", "to_csv")]
    return [(graph, TRIPLET), (paired_graph(), {"source": TEXT})]


def _install(app, tmp_path):
    bundle = Path(os.environ["OPERONSI_TEST_INITIATOR_ARCHIVE"])
    pins = _release_sums(bundle.parent)
    assert pins[bundle.name] == app.proof["archive_sha256"]
    artifacts = {}
    for builder in (matrix, seed):
        built = builder.build(tmp_path / "build")
        wheel = bundle.parent / built.name
        assert _hash(built) == _hash(wheel) == pins[wheel.name]
        installed = _change(app, "install", "--file", str(wheel))
        assert installed["digest"] == pins[wheel.name]
        assert {k: installed[k] for k in ("name", "version")} == builder.LIBRARY
        artifacts[wheel.name] = installed["digest"]
    return artifacts


def _canvas(web, app, chrome, tmp_path, out, graph, raw):
    saved = _execute(web, "analysis.save", graph=json.dumps(graph))
    assert saved["graph"] == graph and saved["revision"] == analysis._digest(graph)
    files = {}
    for key, name in NAMES.items():
        path = tmp_path / name
        with path.open("xb") as stream:
            stream.write(raw[key].encode())
        files[key] = str(path)
    shots = out / "frames"
    shots.mkdir()
    with _browser(web, tmp_path / "studio", chrome) as studio:
        ui = studio("canvas-matrix", password=app.analyst, revision=saved["revision"],
                    files=files, directory=str(shots), results=dict(NAMES, converted="result.csv"))
    assert ui["outputs"] == graph["outputs"] and len(ui["frames"]) == 8
    assert {f["output"]["name"]: f["output"]["source"] for f in ui["frames"][4:]} == ui["outputs"]
    for frame in ui["frames"]:
        assert _hash(shots / frame["file"]) == frame["sha256"]
        assert frame["revision"] == saved["revision"]
    for key, frame in zip(files, ui["frames"][:3], strict=True):
        assert frame["selection"]["filename"] == NAMES[key]
        assert frame["selection"]["sha256"] == sha256(raw[key].encode()).hexdigest()
    run = _execute(web, "analysis.result", capsule=ui["capsule"], run=ui["run"])
    assert run["revision"] == saved["revision"] and run["retain_forms"]
    assert ui["downloads"] == run["file_sha256"]
    for key, filename in dict(NAMES, converted="result.csv").items():
        assert (tmp_path / "studio/Downloads" / filename).read_bytes() == run["result"][key].encode()
    _write(shots / "observed.json", ui)
    return run


def _scientific(record, graph, raw):
    if "source" in raw:
        return _check(record, graph, raw["source"])
    result = record["result"]
    decoded = _reference({k: result[k] for k in NAMES})
    assert decoded == dict(samples_by_features=[[0, 4], [2, 7]], barcodes=[["1"], ["001"]],
                           features=[["NA", "甲", "Gene Expression"], ["01", "A", "Gene Expression"]])
    forms = {s["id"]: s["outputs"]["form"] for s in record["steps"] if "form" in s["outputs"]}
    assert forms["read_mtx"]["data"] == _reference(raw)["samples_by_features"]
    assert forms["select"]["data"] == decoded["samples_by_features"]
    assert forms["select"]["info"]["total"] == [9, 9]
    assert result["converted"].splitlines() == [
        "NA,01,barcode,total", "0.0,444444.44444444444,1,9", "222222.22222222222,777777.7777777778,001,9"]
    return dict(writer_reread=True, decoded=decoded, totals=[9, 9])


def _execute_pair(app, admin, web, chrome, tmp_path, out):
    cases = _cases()
    first = _canvas(web, app, chrome, tmp_path, out, *cases[0])
    records = [{"studio": first}, {}]
    scope = "analysis.discover,analysis.save,analysis.build,analysis.run,analysis.result"
    config, key = _select(app.call, admin, scope)
    try:
        with _codex(config, tmp_path / "client") as (_, call):
            graph, raw = cases[1]
            saved = _payload(call("save", graph=json.dumps(graph)))
            assert saved["revision"] == analysis._digest(graph)
            args = dict(revision=saved["revision"], inputs=json.dumps(raw))
            second = _payload(call("build", **args))["capsule_id"]
            for library in (matrix.LIBRARY, seed.LIBRARY):
                _change(app, "uninstall", library["name"], library["version"])
            assert not _payload(call("discover"))["operators"]
            _rejected(call("build", **args), "build_failed")
            for cap, group in zip((first["capsule_id"], second), records, strict=True):
                group["http"] = _execute(web, "analysis.run", capsule=cap, retain_forms=True)
                group["mcp"] = _payload(call("run", capsule=cap, retain_forms=True))
                for run in group.values():
                    assert _payload(call("result", capsule=cap, run=run["run_id"])) == run
    finally:
        app.call("mcp-token", "revoke", key)
    assert admin.post("/mcp", headers=config["headers"], json={}).status_code == 401
    return records


@native_client
@pytest.mark.skipif(not os.getenv("OPERONSI_TEST_MATRIX_OUT"), reason="Requires a packaged matrix release")
def test_portable_matrix_works_after_both_libraries_are_removed(studio_chrome, tmp_path, record_property):
    out = Path(os.environ["OPERONSI_TEST_MATRIX_OUT"])
    out.mkdir()
    app = _application(tmp_path, record_property)
    assert app.proof["mode"] == "portable" and app.proof["local_operators"] == 0
    wheels = _install(app, tmp_path)
    for graph, _ in _cases():
        analysis_cli(app, "export-graph", "--graph-stdin", "--output-dir", str(out), stdin=analysis._encode(graph))
    try:
        with app.serve() as admin, httpx.Client(base_url=admin.base_url, trust_env=False, timeout=30) as alice:
            _login(admin, "owner", app.owner)
            _login(alice, "alice", app.analyst)
            build = admin.get("/api/status").raise_for_status().json()["product"]["build"]
            assert build == int(os.environ["OPERONSI_TEST_CANVAS_BUILD"])
            groups = _execute_pair(app, admin, alice, studio_chrome, tmp_path, out)
    finally:
        app.call("logout")

    app.login("alice", app.analyst)
    tasks = {}
    try:
        assert not analysis_cli(app, "discover")["operators"]
        for (graph, raw), group in zip(_cases(), groups, strict=True):
            task = graph["graph_id"]
            cap = group["http"]["capsule_id"]
            group["cli"] = analysis_cli(app, "run", "--capsule", cap, "--retain-forms")
            checks = _scientific(group["cli"], graph, raw)
            tasks[task] = {}
            for client, record in group.items():
                assert record == dict(group["cli"], run_id=record["run_id"])
                dest = out / task / client
                proof = _store(app, dest, task, graph, raw, record, source=out)
                if client == "studio":
                    downloads = tmp_path / "studio/Downloads"
                    original = (downloads / (cap + ".opcapsule")).read_bytes()
                    assert exchange.unpack(original) == exchange.unpack((dest / exchange.NAME).read_bytes())
                    assert _hash(downloads / (proof["run"] + ".json")) == proof["record_sha256"]
                tasks[task][client] = proof
            _write(out / task / "reference.json", checks)
        assert len({p["run"] for clients in tasks.values() for p in clients.values()}) == 7
        assert not list((app.root / "data/analysis").glob("*/cache/*"))
    finally:
        app.call("logout")
    proof = dict(acceptance=False, build=build, package=app.proof, wheels=wheels, tasks=tasks)
    _write(out / "proof.json", proof)
    record_property("matrix_installed", json.dumps(proof))


@pytest.mark.skipif(not os.getenv("OPERONSI_TEST_MATRIX_PEER"), reason="Requires an independent packaged export")
def test_portable_matrix_exchange_without_libraries(tmp_path, record_property):
    source = Path(os.environ["OPERONSI_TEST_MATRIX_PEER"])
    assert _hash(source / "proof.json") == os.environ["OPERONSI_TEST_MATRIX_PEER_SHA256"]
    proof = json.loads((source / "proof.json").read_bytes())
    package = proof["package"]
    assert package["mode"] == "portable" and {package["platform"], sys.platform} == {"linux", "win32"}
    assert package["archive_sha256"] == os.environ["OPERONSI_TEST_MATRIX_PEER_ARCHIVE_SHA256"]
    assert proof["build"] == int(os.environ["OPERONSI_TEST_CANVAS_BUILD"])
    app = Initiator(tmp_path, record_property)
    assert app.proof["mode"] == "portable" and app.proof["local_operators"] == 0
    out = Path(os.environ["OPERONSI_TEST_MATRIX_REPLAY"])
    out.mkdir()
    results = {}
    app.login("alice", app.analyst)
    try:
        for (graph, raw), client in zip(_cases(), ("studio", "mcp"), strict=True):
            task = graph["graph_id"]
            folder = source / task / client
            meta = proof["tasks"][task][client]
            original = json.loads((folder / "record.json").read_bytes())["record"]
            checked = _verify(original, folder, task, graph, raw, source / (task + ".opgraph"))
            assert meta["package"] == package and all(meta[k] == v for k, v in checked.items())
            pins = {exchange.NAME: meta["capsule_file_sha256"], "record.json": meta["record_sha256"]}
            results[task] = replay(app, folder, pins, matrix.LIBRARY["version"], out / task)
            assert results[task]["original"] == meta["run"]
            row = json.loads((out / task / "record.json").read_bytes())["record"]
            _write(out / task / "reference.json", _scientific(row, graph, raw))
    finally:
        app.call("logout")
    record_property("matrix_exchange", json.dumps(results))
