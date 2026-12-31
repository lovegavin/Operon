"""Opt-in single-tab spatial workflow, per docs/protocol/{graph,capsule,capsule-run}.md."""

from hashlib import sha256
import json
import os
from pathlib import Path
import struct
import subprocess
import time

import pytest

from operonsi import analysis
from operonsi.capsules import exchange
from operonsi.libraries import install_library
from runtime_assets import install, supply_portable
from scripts import build_official_library as official, build_spatial_library as spatial
from test_codex_portable_peer_live import Initiator, _browser
from test_spatial_capsule import check_domain_csv, check_public_rows, graph
from test_studio_analysis_live import studio_chrome


TITLE = "人脑皮层 · 空间分区 151673"
INPUT_DIGEST = "53975f9c7b8e033e336adf820445f01a73b3eccfb3abfbad9147e5cfbd9bc37a"


def digest(file):
    return sha256(file.read_bytes()).hexdigest()


def check_run(path, item, frozen):
    record_file = path.parent / "runs" / (item["run"] + ".json")
    record = json.loads(record_file.read_bytes())["record"]
    job = item["receipt"]
    assert record["status"] == job["state"] == "succeeded"
    assert record["run_id"] == job["run_id"] == item["run"]
    assert record["capsule_id"] == job["capsule_id"] == item["capsule"] == frozen["capsule_id"]
    assert record["revision"] == frozen["manifest"]["graph.json"]
    assert not {"reused_steps", "resume_from", "resume_sha256"}.intersection(record)
    doc = json.loads(frozen["files"]["graph.json"])
    assert item["cards"] == doc["outputs"]
    assert item["result_sha256"] == record["result_sha256"] == sha256(analysis._encode(record["result"])).hexdigest()
    assert item["steps"] == [step["id"] for step in record["steps"]]
    assert record["file_sha256"] == {name: sha256(text.encode()).hexdigest() for name, text in record["result"].items()}
    for step, node in zip(record["steps"], doc["nodes"], strict=True):
        assert step["status"] == "succeeded" and not step.get("reused")
        assert step["id"] == node["id"] and step["operator"] == node["operator"]
        assert step["outputs_sha256"] == sha256(analysis._encode(step["outputs"])).hexdigest()
    for name, ref in doc["outputs"].items():
        owner, field = ref.split(".")
        step, = [s for s in record["steps"] if s["id"] == owner]
        assert record["result"][name] == step["outputs"][field]
    assert record["retain_forms"] is True and job["retain_forms"] is True
    metrics = next(s for s in record["steps"] if s["id"] == "evaluate")["outputs"]["summary"]
    assert [metrics[k] for k in ("total", "evaluated", "unlabeled")] == [3639, 3611, 28]
    return record, record_file


@pytest.mark.skipif(not os.getenv("OPERONSI_SPATIAL_INPUTS"), reason="Requires the locally verified 151673 tables")
@pytest.mark.parametrize("entry", ["saved", "blank", "writer"])
def test_studio_spatial_live(studio_chrome, tmp_path, record_property, entry):
    started = time.monotonic()
    folder = Path(os.environ["OPERONSI_SPATIAL_INPUTS"]).resolve()
    paths = {key: folder / f"{key}.csv" for key in ("counts", "reference")}
    raw = {key: path.read_bytes().decode("utf-8") for key, path in paths.items()}
    assert sha256(analysis._encode(raw)).hexdigest() == INPUT_DIGEST
    frames = Path(os.getenv("OPERONSI_TEST_CANVAS_FRAMES", tmp_path / "frames")).resolve()
    writer = entry == "writer"
    if entry != "saved":
        frames = frames / entry
    frames.mkdir(parents=True)
    app = Initiator(tmp_path, record_property)
    libs = {}
    external = os.getenv("OPERONSI_SPATIAL_WHEELS")
    for package in (official, spatial):
        built = package.build(tmp_path / "wheels")
        wheel = Path(external) / built.name if external else built
        assert digest(wheel) == digest(built)
        installed = install_library(app.root / "data", wheel)
        assert installed["digest"] == digest(wheel)
        libs[wheel.name] = installed["digest"]
    portable = app.proof["mode"] == "portable"
    if portable:
        app.login("owner", app.owner)
        try:
            runtime = supply_portable(app, tmp_path)
        finally:
            app.call("logout")
    else:
        runtime = install(app.root / "data")["sha256"]
        app.proof["runtime_sha256"] = runtime
    record_property("runtime_sha256", runtime)
    tables = os.getenv("OPERONSI_TEST_TABLE_WHEEL") if portable and writer else None
    if tables:
        wheel = Path(tables).resolve()
        libs[wheel.name] = digest(wheel)
        assert libs[wheel.name] == os.environ["OPERONSI_TEST_TABLE_SHA256"]
        manager = app.root.parent / ("tables.cmd" if os.name == "nt" else "tables")
        subprocess.run([manager, "install", wheel], cwd=app.cwd, env=app.env, check=True, timeout=30)
    spec = graph(annotated=True, name=TITLE, writer=writer)
    step_count = len(spec["nodes"])
    app.login("alice", app.analyst)
    try:
        assert app.call("analysis", "list") == {"graphs": [], "capsules": []}
        catalog = app.call("analysis", "discover")
        entries = catalog["operators"]
        expected_sizes = {"operonsi-seed": 14, "operonsi-spatial": 6}
        if tables or not portable:
            expected_sizes["tables"] = 4
        ids = [item["library_id"] for item in entries]
        assert {name: ids.count(name) for name in set(ids)} == expected_sizes
        assert not catalog.get("unsupported_operators") and not catalog.get("ambiguous_operators")
        revision = analysis._digest(spec)
        if entry != "blank":
            saved = app.call("analysis", "save", "--graph-stdin", stdin=json.dumps(spec, ensure_ascii=False))
            assert saved["revision"] == revision and saved["graph"] == spec
    finally:
        app.call("logout")
    static = Path(__file__).resolve().parents[1] / "src/web/v0/studio"
    assets = {}
    with app.serve() as web:
        build = web.get("/api/status").raise_for_status().json()["product"]["build"]
        if os.getenv("OPERONSI_TEST_CANVAS_BUILD"):
            assert build == int(os.environ["OPERONSI_TEST_CANVAS_BUILD"])
        for name in ("app.js", "style.css", "index.html"):
            route = "/" if name == "index.html" else "/" + name
            assets[name] = sha256(web.get(route).raise_for_status().content).hexdigest()
            assert assets[name] == digest(static / name)
        with _browser(web, tmp_path, studio_chrome) as studio:
            ui = studio("canvas-spatial", password=app.analyst, directory=str(frames), revision=revision,
                        author=spec if entry == "blank" else None, writer=writer,
                        name=TITLE, files={key: str(path) for key, path in paths.items()})

    assert ui["roles"] == {"reader": 2 + 2 * ("tables" in expected_sizes), "compute": 17,
                           "writer": 1 + 2 * ("tables" in expected_sizes)}
    first, replay = ui["first"], ui["replay"]
    revision_file, = (app.root / "data/analysis").glob(f"*/graphs/{revision}.json")
    path, = (app.root / "data/analysis").glob("*/capsules/*/plan.json")
    frozen = json.loads(path.read_bytes())
    assert frozen["manifest"]["graph.json"] == revision
    declarations = [json.loads(text) for key, text in frozen["files"].items() if key.endswith("/operator.json")]
    assert len(declarations) == step_count
    for declaration in declarations:
        required = declaration["python_runtime"]
        assert required["version"] == "3.12.16" and required["asset"] in declaration["environment"]
        asset, = [row for row in declaration["assets"] if row["id"] == required["asset"]]
        assert asset["required"] and asset["selector"]["sha256"] == runtime
    saved_graph = json.loads(frozen["files"]["graph.json"])
    assert saved_graph == spec
    reader, = [node for node in saved_graph["nodes"] if node["id"] == "matrix"]
    assert reader["params"]["representation"] == "counts"
    assert {k: v for k, v in frozen["files"].items() if k.startswith("inputs/")} == {
        "inputs/" + sha256(key.encode()).hexdigest() + ".txt": value for key, value in raw.items()}
    original, old_path = check_run(path, first, frozen)
    repeated, new_path = check_run(path, replay, frozen)
    for record in (original, repeated):
        steps = {step["id"]: step["outputs"] for step in record["steps"]}
        source = steps["matrix"]["form"]["info"]
        normalized = steps["depth"]["form"]["info"]
        assert source["representation"] == "counts" and "transform" not in source
        assert normalized["transform"] == "spatial.normalize" and "representation" not in normalized
        assert all(normalized[key] == source[key] for key in ("spot", "row", "col", "x", "y", "total"))
    assert original["run_id"] != repeated["run_id"]
    assert original["steps"] == repeated["steps"] and original["result"] == repeated["result"]
    assert set(old_path.parent.glob("*.json")) == {old_path, new_path}
    filename = first["capsule"] + ".opcapsule"
    archive = tmp_path / "Downloads" / filename
    assert exchange.unpack(archive.read_bytes()) == path.read_bytes()
    downloads = {filename: archive, old_path.name: old_path, new_path.name: new_path}
    checked = check_public_rows(raw, original)
    assert checked["points_sha256"] == "933a961bc7c9fde4fceea0cf836aee85649444d1c1dfb5f266b30e574c892e18"
    metrics = next(s for s in original["steps"] if s["id"] == "evaluate")["outputs"]["summary"]
    assert metrics["ari"] == pytest.approx(0.3099148566994326, abs=1e-14, rel=0)
    assert set(original["result"]) == ({"domains_csv"} if writer else set())
    if writer:
        app.login("alice", app.analyst)
        try:
            target = tmp_path / "cli"
            bundle = app.call("analysis", "export", "--capsule", first["capsule"], "--run", first["run"],
                              "--output", "domains_csv", "--output-dir", str(target))
            downloads["result.csv"] = target / "result.csv"
            written = check_domain_csv(original, downloads["result.csv"].read_bytes())
            assert written["rows"] == 3639 and written["sha256"] == bundle["files"]["result.csv"]["sha256"]
            record_property("writer_delivery", json.dumps(written))
        finally:
            app.call("logout")
    assert {p.name for p in (tmp_path / "Downloads").iterdir()} == set(downloads)
    for name, original_file in downloads.items():
        payload = (tmp_path / "Downloads" / name).read_bytes()
        assert payload == original_file.read_bytes()
        with (frames / name).open("xb") as export:
            export.write(payload)
    assert not list((path.parents[2] / "cache").iterdir())
    digests = {"step:" + s["id"]: s["outputs_sha256"] for s in original["steps"]}
    digests.update({"output:" + name: sha256(analysis._encode(value)).hexdigest()
                    for name, value in original["result"].items()})
    for line in ui["comparison"]:
        name = line["label"].split()[0]
        expected = digests.pop(("output:" if "←" in line["label"] else "step:") + name)
        assert line["hashes"] == [expected, expected]
    assert not digests
    shots = ui["frames"]
    if entry == "blank":
        assert [shot["file"].split("-", 1)[1] for shot in shots[:3]] == ["workspace.png", "counts.png", "reference.png"]
        assert [s["nodes"] for s in shots[:3]] == [[], ["input.counts"], ["input.counts", "input.reference"]]
        assert [s["operator"] for s in shots[3:11]] == [n["operator"] for n in spec["nodes"]]
        assert [s["edges"] for s in shots[:12]] == [0, 0, 0, 1, 2, 3, 4, 5, 7, 8, 10, 10]
        assert [s["nodes"][-1] for s in shots[3:11]] == [n["id"] for n in spec["nodes"]]
        assert all(not s["revision"] for s in shots[:12])
    saved_at = 12 if entry == "blank" else 4
    assert len(shots) == saved_at + 18 + int(writer)
    assert shots[saved_at]["saved"] == revision
    assert shots[saved_at]["edges"] == 10 + int(writer) and len(shots[saved_at]["nodes"]) == step_count + 2
    assert all(earlier["elapsed_ms"] < later["elapsed_ms"] for earlier, later in zip(shots, shots[1:]))
    for index, shot in enumerate(shots, 1):
        image = frames / shot["file"]
        assert image.name.startswith(f"{index:02d}-")
        png = image.read_bytes()
        assert png.startswith(b"\x89PNG\r\n\x1a\n") and struct.unpack(">II", png[16:24]) == (1920, 1200)
        assert len(png) == shot["bytes"] and digest(image) == shot["sha256"]
        assert shot["route"] in ("", "#/canvas")
        if index > (saved_at if entry == "blank" else 1):
            assert shot["revision"] == revision
        if "selection" in shot:
            item = shot["selection"]
            source = paths[item["key"]]
            assert item["sha256"] == digest(source) and item["bytes"] == source.stat().st_size
    assert [shot["selection"]["key"] for shot in shots if "selection" in shot] == ["counts", "reference"]
    assert [shot["output"]["name"] for shot in shots if "output" in shot] == ["comparison", "domains", "metrics"]
    shots = shots[saved_at:]
    assert shots[10]["step"] == "matrix"
    if writer:
        assert shots[11]["file"].endswith("-download-csv.png") and shots[11]["view"] == "output"
        assert shots[11]["run"] == first["run"] and shots[11]["progress"] == step_count
        shots = shots[:11] + shots[12:]
    queued, active = shots[4:6]
    assert queued["run"] == active["run"] == first["run"]
    assert queued["progress"] == 0 < active["progress"] < active["total"] == step_count
    assert active["state"] == "started"
    operator = original["steps"][active["progress"]]["operator"]
    assert operator["operator_id"] in active["operator"]
    for shot in [*shots[6:13], shots[-1]]:
        assert shot["run"] == first["run"] and shot["progress"] == step_count
    for shot in shots[13:16]:
        assert shot["run"] == replay["run"] and shot["progress"] == step_count
    assert shots[-3]["view"] == "comparison"
    pair = {first["run"], replay["run"]}
    for shot in shots[13:]:
        assert {row["run"] for row in shot["queue"]} == pair
        assert all(row["state"] == "succeeded" and row["submitted"] and row["capsule"] == first["capsule"]
                   for row in shot["queue"])
    assert not any(row["selected"] for row in shots[-2]["queue"])
    assert [row["run"] for row in shots[-1]["queue"] if row["selected"]] == [first["run"]]
    proof = dict(acceptance=False, entry=entry, package=app.proof, build=build, studio_assets=assets,
                 supplied_wheels=bool(external),
                 wheels=libs, installed=expected_sizes, revision=revision, input_sha256=INPUT_DIGEST,
                 reader=reader, file_sha256=original["file_sha256"],
                 metrics=metrics, checked=checked,
                 revision_sha256=digest(revision_file), plan_sha256=digest(path),
                 files={name: digest(p) for name, p in downloads.items()},
                 elapsed_seconds=round(time.monotonic() - started, 3), **ui)
    with (frames / "spatial.json").open("x", encoding="utf-8") as output:
        json.dump(proof, output, ensure_ascii=False, indent=2)
    record_property("spatial_" + app.proof["mode"], json.dumps(proof, ensure_ascii=False))
