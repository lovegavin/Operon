"""Run a complete statistical graph per docs/protocol/{graph,capsule-run}.md."""

from functools import partial
from hashlib import sha256
import json
import os
from pathlib import Path
import sys

import httpx
import pytest

from operonsi import analysis
from operonsi.capsules import exchange
from operonsi.libraries.package import wheel_filename
from runtime_assets import supply_portable
from scripts import build_official_library as seed, build_statistics_library as stats
from test_analysis_exchange_flow import analysis_cli, replay_cli
from test_codex_library_graph_live import _application, _change, _rejected
from test_codex_mcp_live import _codex, _payload, native_client
from test_codex_portable_peer_live import Initiator, _browser, _login, _release_sums
from test_codex_queue_live import _select
from test_public_case_matrix import _hash, _store, _verify, _write
from test_statistics_adjustment_graph import graph as adjustment_graph, source, verify_output
import test_statistics_contingency_graph as contingency
import test_statistics_exact_graph as exact
import test_statistics_observation_graph as inference
from test_studio_analysis_live import studio_chrome
from test_supplied_library_live import _execute


def _statistics_version():
    folder = Path(os.environ["OPERONSI_TEST_INITIATOR_ARCHIVE"]).parent
    version, = [v for v in stats.MEMBERS if (folder / wheel_filename(stats.LIBRARY["name"], v)).is_file()]
    return version


REFERENCES = {"fisher_exact": "scipy.stats.fisher_exact", "sign_test": "scipy.stats.binomtest",
              "mcnemar": "statsmodels.stats.contingency_tables.mcnemar"}


def _study(name):
    if name == "adjustments":
        return adjustment_graph(_statistics_version()), source(), verify_output
    version = _statistics_version()
    if name in inference.METHODS or name in inference.normality.METHODS:
        assert name in stats.MEMBERS[version]
        return (inference.graph(name, version), inference.source(name),
                partial(inference.verify_output, name=name, version=version))
    if name in contingency.METHODS:
        return (contingency.graph(name, version), contingency.source(),
                partial(contingency.verify_output, name=name, version=version))
    assert name in stats.MEMBERS[version] and name in REFERENCES
    return exact.graph(name, version=version), exact.source(name), partial(exact.verify_output, name=name, version=version)


def _install(app, tmp_path):
    container = Path(os.environ["OPERONSI_TEST_INITIATOR_ARCHIVE"])
    assert _hash(container.parent / "SHA256SUMS.txt") == os.environ["OPERONSI_TEST_SUMS_SHA256"]
    pins = _release_sums(container.parent)
    assert pins[container.name] == app.proof["archive_sha256"]
    wheels = {}
    for lib in (seed, stats):
        options = {"version": _statistics_version()} if lib is stats else {}
        built = lib.build(tmp_path / "wheels", **options)
        file = container.parent / built.name
        assert _hash(file) == _hash(built) == pins[file.name]
        installed = _change(app, "install", "--file", str(file))
        assert installed["digest"] == pins[file.name]
        wheels[file.name] = installed["digest"]
    return wheels


def _in_studio(app, web, chrome, revision, tmp_path, out, g, text):
    folder = out / "frames"
    folder.mkdir()
    raw = tmp_path / "family.csv"
    with raw.open("xb") as stream:
        stream.write(text.encode())
    files = {k: "result.csv" for k in g["outputs"]}
    references = ["statsmodels.stats.multitest.multipletests"]
    if g["graph_id"] in REFERENCES:
        references.append(REFERENCES[g["graph_id"]])
    elif g["graph_id"] in contingency.METHODS:
        references.append("scipy.stats.chi2_contingency")
    elif g["graph_id"] in inference.normality.METHODS:
        references.append("scipy.stats." + inference.normality.METHODS[g["graph_id"]][0])
    elif g["graph_id"] in inference.METHODS:
        references.append("scipy.stats." + inference.METHODS[g["graph_id"]][0])
    with _browser(web, tmp_path / "studio", chrome) as browser:
        ui = browser("canvas-statistics", password=app.analyst, revision=revision, files={"source": str(raw)},
                     directory=str(folder), results=files, nodes=len(g["nodes"]) + 1, references=references)
    assert ui["outputs"] == g["outputs"] and len(ui["frames"]) == 6
    assert ui["nodes"] == len(g["nodes"]) + 1 and ui["references"] == references
    # The textarea normalizes line breaks. Verify the original bytes separately in the downloaded plan.
    preview = text.replace("\r\n", "\n").encode()
    selection = ui["frames"][0]["selection"]
    assert selection["bytes"] == len(preview) and selection["sha256"] == sha256(preview).hexdigest()
    assert selection["filename"] == raw.name and selection["sha256"] != _hash(raw)
    plan = tmp_path / "studio/Downloads" / (ui["capsule"] + ".opcapsule")
    frozen = json.loads(exchange.unpack(plan.read_bytes()))["files"]
    stored, = [v.encode() for k, v in frozen.items() if k.startswith("inputs/")]
    assert stored == raw.read_bytes() == text.encode()
    assert stored.count(b"\r\n") == text.count("\r\n") > 1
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


def _run(app, web, admin, tmp_path, chrome, out, g, text):
    scope = "analysis.discover,analysis.save,analysis.build,analysis.run,analysis.result"
    config, key = _select(app.call, admin, scope)
    try:
        with _codex(config, tmp_path / "client") as (_, call):
            saved = _payload(call("save", graph=json.dumps(g)))
            assert saved["graph"] == g and saved["revision"] == analysis._digest(g)
            first = _in_studio(app, web, chrome, saved["revision"], tmp_path, out, g, text)
            cap = first["capsule_id"]
            args = dict(revision=saved["revision"], inputs=json.dumps({"source": text}))
            assert _payload(call("build", **args))["capsule_id"] == cap
            for lib in (dict(stats.LIBRARY, version=_statistics_version()), seed.LIBRARY):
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
@pytest.mark.skipif(not os.getenv("OPERONSI_STATISTICS_OUT"), reason="Requires the packaged statistical library")
def test_packaged_adjustments_on_all_interfaces(tmp_path, record_property, studio_chrome):
    out = Path(os.environ["OPERONSI_STATISTICS_OUT"])
    _exercise("adjustments", out, tmp_path, record_property, studio_chrome)


@native_client
@pytest.mark.parametrize("name", sorted(REFERENCES))
@pytest.mark.skipif(not os.getenv("OPERONSI_EXACT_OUT"), reason="Requires the packaged exact tests")
def test_packaged_exact_on_all_interfaces(name, tmp_path, record_property, studio_chrome):
    _exercise(name, Path(os.environ["OPERONSI_EXACT_OUT"]) / name, tmp_path, record_property, studio_chrome)


@native_client
@pytest.mark.parametrize("name", sorted(inference.METHODS))
@pytest.mark.skipif(not os.getenv("OPERONSI_INFERENCE_OUT"), reason="Requires the packaged inference library")
def test_packaged_inference_on_all_interfaces(name, tmp_path, record_property, studio_chrome):
    _exercise(name, Path(os.environ["OPERONSI_INFERENCE_OUT"]) / name, tmp_path, record_property, studio_chrome)


@native_client
@pytest.mark.parametrize("name", sorted(inference.normality.METHODS))
@pytest.mark.skipif(not os.getenv("OPERONSI_NORMALITY_OUT"), reason="Requires the packaged normality tests")
def test_packaged_normality_on_all_interfaces(name, tmp_path, record_property, studio_chrome):
    _exercise(name, Path(os.environ["OPERONSI_NORMALITY_OUT"]) / name, tmp_path, record_property, studio_chrome)


@native_client
@pytest.mark.parametrize("name", sorted(contingency.METHODS))
@pytest.mark.skipif(not os.getenv("OPERONSI_CONTINGENCY_OUT"), reason="Requires packaged independent count tests")
def test_packaged_contingency_on_all_interfaces(name, tmp_path, record_property, studio_chrome):
    _exercise(name, Path(os.environ["OPERONSI_CONTINGENCY_OUT"]) / name, tmp_path, record_property, studio_chrome)


def _exercise(task, out, tmp_path, record_property, studio_chrome):
    g, text, verify = _study(task)
    assert g["graph_id"] == task
    out.mkdir(parents=True)
    app = _application(tmp_path, record_property)
    assert app.proof["mode"] == "portable" and app.proof["local_operators"] == 0
    try:
        wheels = _install(app, tmp_path)
        supply_portable(app, tmp_path)
        analysis_cli(app, "export-graph", "--graph-stdin", "--output-dir", str(out), stdin=analysis._encode(g))
        with app.serve() as admin, httpx.Client(base_url=admin.base_url, trust_env=False, timeout=30) as alice:
            _login(admin, "owner", app.owner)
            _login(alice, "alice", app.analyst)
            build = admin.get("/api/status").raise_for_status().json()["product"]["build"]
            assert build == int(os.environ["OPERONSI_TEST_CANVAS_BUILD"])
            records = _run(app, alice, admin, tmp_path, studio_chrome, out, g, text)
    finally:
        app.call("logout")
    app.login("alice", app.analyst)
    try:
        cap = records["studio"]["capsule_id"]
        records["cli"] = analysis_cli(app, "run", "--capsule", cap, "--retain-forms")
        assert len({row["run_id"] for row in records.values()}) == 4
        checks = verify(records["cli"])
        results = {}
        for name, row in records.items():
            assert row == dict(records["cli"], run_id=row["run_id"])
            results[name] = _store(app, out / name, task, g, {"source": text}, row, source=out)
        downloads = tmp_path / "studio/Downloads"
        assert exchange.unpack((downloads / (cap + ".opcapsule")).read_bytes()) == exchange.unpack(
            (out / "studio" / exchange.NAME).read_bytes())
        assert _hash(downloads / (records["studio"]["run_id"] + ".json")) == results["studio"]["record_sha256"]
        assert not list((app.root / "data/analysis").glob("*/cache/*"))
    finally:
        app.call("logout")
    proof = dict(build=build, package=app.proof, wheels=wheels, acceptance=False, results=results, checks=checks)
    _write(out / "proof.json", proof)
    record_property("installed_" + task, json.dumps(proof, allow_nan=False))


@pytest.mark.skipif(not os.getenv("OPERONSI_STATISTICS_PEER"), reason="Requires the peer Studio export")
def test_recompute_statistical_capsule_in_empty_installation(tmp_path, record_property):
    root = Path(os.environ["OPERONSI_STATISTICS_PEER"])
    out = Path(os.environ["OPERONSI_STATISTICS_REPLAY"])
    _recompute("adjustments", root, os.environ["OPERONSI_STATISTICS_PEER_SHA256"], out, tmp_path, record_property)


@pytest.mark.parametrize("name", sorted(REFERENCES))
@pytest.mark.skipif(not os.getenv("OPERONSI_EXACT_PEER"), reason="Requires the peer Studio exact test exports")
def test_recompute_exact_in_empty_installation(name, tmp_path, record_property):
    root = Path(os.environ["OPERONSI_EXACT_PEER"]) / name
    pins = json.loads(os.environ["OPERONSI_EXACT_PEER_SHA256"])
    assert set(pins) == set(REFERENCES)
    _recompute(name, root, pins[name], Path(os.environ["OPERONSI_EXACT_REPLAY"]) / name, tmp_path, record_property)


@pytest.mark.parametrize("name", sorted(inference.METHODS))
@pytest.mark.skipif(not os.getenv("OPERONSI_INFERENCE_PEER"), reason="Requires the other system's Studio exports")
def test_recompute_inference_in_empty_installation(name, tmp_path, record_property):
    root = Path(os.environ["OPERONSI_INFERENCE_PEER"]) / name
    pins = json.loads(os.environ["OPERONSI_INFERENCE_PEER_SHA256"])
    assert set(pins) == set(inference.METHODS)
    _recompute(name, root, pins[name], Path(os.environ["OPERONSI_INFERENCE_REPLAY"]) / name, tmp_path, record_property)


@pytest.mark.parametrize("name", sorted(inference.normality.METHODS))
@pytest.mark.skipif(not os.getenv("OPERONSI_NORMALITY_PEER"), reason="Requires the peer Studio normality exports")
def test_recompute_normality_in_empty_installation(name, tmp_path, record_property):
    root = Path(os.environ["OPERONSI_NORMALITY_PEER"]) / name
    pins = json.loads(os.environ["OPERONSI_NORMALITY_PEER_SHA256"])
    assert set(pins) == set(inference.normality.METHODS)
    _recompute(name, root, pins[name], Path(os.environ["OPERONSI_NORMALITY_REPLAY"]) / name, tmp_path, record_property)


@pytest.mark.parametrize("name", sorted(contingency.METHODS))
@pytest.mark.skipif(not os.getenv("OPERONSI_CONTINGENCY_PEER"), reason="Requires the other system's Studio exports")
def test_recompute_contingency_in_empty_installation(name, tmp_path, record_property):
    root = Path(os.environ["OPERONSI_CONTINGENCY_PEER"]) / name
    pins = json.loads(os.environ["OPERONSI_CONTINGENCY_PEER_SHA256"])
    assert set(pins) == set(contingency.METHODS)
    _recompute(name, root, pins[name], Path(os.environ["OPERONSI_CONTINGENCY_REPLAY"]) / name, tmp_path, record_property)


def _recompute(task, root, digest, out, tmp_path, record_property):
    assert _hash(root / "proof.json") == digest
    proof = json.loads((root / "proof.json").read_bytes())
    assert {proof["package"]["platform"], sys.platform} == {"linux", "win32"}
    assert proof["package"]["archive_sha256"] == os.environ["OPERONSI_STATISTICS_PEER_ARCHIVE_SHA256"]
    assert proof["build"] == int(os.environ["OPERONSI_TEST_CANVAS_BUILD"])
    src = root / "studio"
    meta = proof["results"]["studio"]
    before = {f.name: _hash(f) for f in src.iterdir()}
    original = json.loads((src / "record.json").read_bytes())["record"]
    g, text, verify = _study(task)
    raw = {"source": text}
    checked = _verify(original, src, task, g, raw, root / (task + ".opgraph"))
    assert all(meta[k] == v for k, v in checked.items())
    out.mkdir(parents=True)
    app = Initiator(tmp_path, record_property)
    app.login("owner", app.owner)
    try:
        supply_portable(app, tmp_path)
    finally:
        app.call("logout")
    assert app.proof["mode"] == "portable" and app.proof["local_operators"] == 0
    app.login("alice", app.analyst)
    try:
        assert not analysis_cli(app, "discover")["operators"]
        plan = exchange.unpack((src / exchange.NAME).read_bytes())
        row, replay = replay_cli(app, original, plan, (src / "record.json").read_bytes(), capsule_file=src / exchange.NAME)
        checks = verify(row)
        result = _store(app, out / "independent", task, g, raw, row, source=root)
        for key in ("graph_sha256", "plan_sha256", "inputs_sha256", "revision", "ports", "results"):
            assert result[key] == checked[key]
        assert row["run_id"] != original["run_id"] and row == dict(original, run_id=row["run_id"])
        assert replay["record_sha256"] == result["record_sha256"]
        assert not analysis_cli(app, "discover")["operators"]
    finally:
        app.call("logout")
    assert before == {f.name: _hash(f) for f in src.iterdir()}
    report = dict(acceptance=False, result=result, replay=replay, checks=checks, peer=proof["package"])
    _write(out / "proof.json", report)
    record_property("adjustment_exchange" if task == "adjustments" else task + "_exchange",
                    json.dumps(report, allow_nan=False))
