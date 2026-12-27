"""Run a complete statistical graph per docs/protocol/{graph,capsule-run}.md."""

from hashlib import sha256
import json
import os
from pathlib import Path
import sys

import httpx
import pytest

from operon import analysis
from operon.capsules import exchange
from scripts import build_official_library as seed, build_statistics_library as stats
from test_analysis_exchange_flow import analysis_cli, replay_cli
from test_codex_library_graph_live import _application, _change, _rejected
from test_codex_mcp_live import _codex, _payload, native_client
from test_codex_portable_peer_live import Initiator, _browser, _login, _release_sums
from test_codex_queue_live import _select
from test_public_case_matrix import _hash, _store, _verify, _write
from test_statistics_adjustment_graph import graph, source, verify_output
from test_studio_analysis_live import studio_chrome
from test_supplied_library_live import _execute


def _install(app, tmp_path):
    container = Path(os.environ["OPERON_TEST_INITIATOR_ARCHIVE"])
    assert _hash(container.parent / "SHA256SUMS.txt") == os.environ["OPERON_TEST_SUMS_SHA256"]
    pins = _release_sums(container.parent)
    assert pins[container.name] == app.proof["archive_sha256"]
    wheels = {}
    for lib in (seed, stats):
        built = lib.build(tmp_path / "wheels")
        file = container.parent / built.name
        assert _hash(file) == _hash(built) == pins[file.name]
        installed = _change(app, "install", "--file", str(file))
        assert installed["digest"] == pins[file.name]
        wheels[file.name] = installed["digest"]
    return wheels


def _in_studio(app, web, chrome, revision, tmp_path, out):
    folder = out / "frames"
    folder.mkdir()
    raw = tmp_path / "family.csv"
    with raw.open("xb") as stream:
        stream.write(source().encode())
    files = {k: "result.csv" for k in graph()["outputs"]}
    with _browser(web, tmp_path / "studio", chrome) as browser:
        ui = browser("canvas-statistics", password=app.analyst, revision=revision, files={"source": str(raw)},
                     directory=str(folder), results=files)
    assert ui["outputs"] == graph()["outputs"] and len(ui["frames"]) == 6
    # The textarea normalizes line breaks. Verify the original bytes separately in the downloaded plan.
    preview = source().replace("\r\n", "\n").encode()
    selection = ui["frames"][0]["selection"]
    assert selection["bytes"] == len(preview) and selection["sha256"] == sha256(preview).hexdigest()
    assert selection["filename"] == raw.name and selection["sha256"] != _hash(raw)
    plan = tmp_path / "studio/Downloads" / (ui["capsule"] + ".opcapsule")
    frozen = json.loads(exchange.unpack(plan.read_bytes()))["files"]
    stored, = [v.encode() for k, v in frozen.items() if k.startswith("inputs/")]
    assert stored == raw.read_bytes() == source().encode() and stored.count(b"\r\n") == 11
    ui.update(frozen_input_sha256=_hash(raw), frozen_bytes=len(stored), preview_bytes=len(preview))
    for frame in ui["frames"]:
        assert frame["revision"] == revision and _hash(folder / frame["file"]) == frame["sha256"]
    row = _execute(web, "analysis.result", capsule=ui["capsule"], run=ui["run"])
    assert row["revision"] == revision and row["file_sha256"] == ui["downloads"]
    assert row["retain_forms"] and not row.get("reused_steps")
    for shot in ui["frames"][2:]:
        card = shot["output"]
        name = card["name"]
        assert card["source"] == ui["outputs"][name]
        downloaded = tmp_path / "studio/Downloads" / name / files[name]
        assert _hash(downloaded) == row["file_sha256"][name]
        assert downloaded.read_bytes() == row["result"][name].encode()
    _write(folder / "observed.json", ui)
    return row


def _run(app, web, admin, tmp_path, chrome, out):
    scope = "analysis.discover,analysis.save,analysis.build,analysis.run,analysis.result"
    config, key = _select(app.call, admin, scope)
    try:
        with _codex(config, tmp_path / "client") as (_, call):
            saved = _payload(call("save", graph=json.dumps(graph())))
            assert saved["graph"] == graph() and saved["revision"] == analysis._digest(graph())
            first = _in_studio(app, web, chrome, saved["revision"], tmp_path, out)
            cap = first["capsule_id"]
            args = dict(revision=saved["revision"], inputs=json.dumps({"source": source()}))
            assert _payload(call("build", **args))["capsule_id"] == cap
            for lib in (stats.LIBRARY, seed.LIBRARY):
                _change(app, "uninstall", lib["name"], lib["version"])
            assert not _payload(call("discover"))["operators"]
            _rejected(call("build", **args), "build_failed")
            records = dict(studio=first, mcp=_payload(call("run", capsule=cap, retain_forms=True)),
                           http=_execute(web, "analysis.run", capsule=cap, retain_forms=True))
            for row in records.values():
                assert _payload(call("result", capsule=cap, run=row["run_id"])) == row
    finally:
        app.call("mcp-token", "revoke", key)
    assert admin.post("/mcp", headers=config["headers"], json={}).status_code == 401
    return records


@native_client
@pytest.mark.skipif(not os.getenv("OPERON_STATISTICS_OUT"), reason="Requires the packaged statistical library")
def test_packaged_adjustments_on_all_interfaces(tmp_path, record_property, studio_chrome):
    out = Path(os.environ["OPERON_STATISTICS_OUT"])
    out.mkdir()
    app = _application(tmp_path, record_property)
    assert app.proof["mode"] == "portable" and app.proof["local_operators"] == 0
    try:
        wheels = _install(app, tmp_path)
        analysis_cli(app, "export-graph", "--graph-stdin", "--output-dir", str(out), stdin=analysis._encode(graph()))
        with app.serve() as admin, httpx.Client(base_url=admin.base_url, trust_env=False, timeout=30) as alice:
            _login(admin, "owner", app.owner)
            _login(alice, "alice", app.analyst)
            build = admin.get("/api/status").raise_for_status().json()["product"]["build"]
            assert build == int(os.environ["OPERON_TEST_CANVAS_BUILD"])
            records = _run(app, alice, admin, tmp_path, studio_chrome, out)
    finally:
        app.call("logout")
    app.login("alice", app.analyst)
    try:
        cap = records["studio"]["capsule_id"]
        records["cli"] = analysis_cli(app, "run", "--capsule", cap, "--retain-forms")
        assert len({row["run_id"] for row in records.values()}) == 4
        checks = verify_output(records["cli"])
        results = {}
        for name, row in records.items():
            assert row == dict(records["cli"], run_id=row["run_id"])
            results[name] = _store(app, out / name, "adjustments", graph(), {"source": source()}, row, source=out)
        downloads = tmp_path / "studio/Downloads"
        assert exchange.unpack((downloads / (cap + ".opcapsule")).read_bytes()) == exchange.unpack(
            (out / "studio" / exchange.NAME).read_bytes())
        assert _hash(downloads / (records["studio"]["run_id"] + ".json")) == results["studio"]["record_sha256"]
        assert not list((app.root / "data/analysis").glob("*/cache/*"))
    finally:
        app.call("logout")
    proof = dict(build=build, package=app.proof, wheels=wheels, acceptance=False, results=results, checks=checks)
    _write(out / "proof.json", proof)
    record_property("installed_adjustments", json.dumps(proof, allow_nan=False))


@pytest.mark.skipif(not os.getenv("OPERON_STATISTICS_PEER"), reason="Requires the peer Studio export")
def test_recompute_statistical_capsule_in_empty_installation(tmp_path, record_property):
    root = Path(os.environ["OPERON_STATISTICS_PEER"])
    assert _hash(root / "proof.json") == os.environ["OPERON_STATISTICS_PEER_SHA256"]
    proof = json.loads((root / "proof.json").read_bytes())
    assert {proof["package"]["platform"], sys.platform} == {"linux", "win32"}
    assert proof["package"]["archive_sha256"] == os.environ["OPERON_STATISTICS_PEER_ARCHIVE_SHA256"]
    assert proof["build"] == int(os.environ["OPERON_TEST_CANVAS_BUILD"])
    src = root / "studio"
    meta = proof["results"]["studio"]
    before = {f.name: _hash(f) for f in src.iterdir()}
    original = json.loads((src / "record.json").read_bytes())["record"]
    raw = {"source": source()}
    checked = _verify(original, src, "adjustments", graph(), raw, root / "adjustments.opgraph")
    assert all(meta[k] == v for k, v in checked.items())
    out = Path(os.environ["OPERON_STATISTICS_REPLAY"])
    out.mkdir()
    app = Initiator(tmp_path, record_property)
    assert app.proof["mode"] == "portable" and app.proof["local_operators"] == 0
    app.login("alice", app.analyst)
    try:
        assert not analysis_cli(app, "discover")["operators"]
        plan = exchange.unpack((src / exchange.NAME).read_bytes())
        row, replay = replay_cli(app, original, plan, (src / "record.json").read_bytes(), capsule_file=src / exchange.NAME)
        checks = verify_output(row)
        result = _store(app, out / "independent", "adjustments", graph(), raw, row, source=root)
        assert replay["record_sha256"] == result["record_sha256"]
        assert not analysis_cli(app, "discover")["operators"]
    finally:
        app.call("logout")
    assert before == {f.name: _hash(f) for f in src.iterdir()}
    report = dict(acceptance=False, result=result, replay=replay, checks=checks, peer=proof["package"])
    _write(out / "proof.json", report)
    record_property("adjustment_exchange", json.dumps(report, allow_nan=False))
