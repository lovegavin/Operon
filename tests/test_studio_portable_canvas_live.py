"""Live unpacked Studio check for docs/protocol/{graph,capsule,capsule-run}.md."""

import hashlib
from io import BytesIO
import json
import os
import re
from decimal import Decimal
from pathlib import Path
from zipfile import ZipFile

import pytest

from operonsi.capsules.exchange import unpack
from runtime_assets import install, supply_portable
from scripts.build_operator_runtime import runtime_declaration
from test_codex_portable_peer_live import Initiator, _browser
from test_codex_sync_recovery_live import _tables
from test_iris_table_capsule import DATA, FIELDS, TABLE_RELEASE, _bars, _check_groups, _expected, _json, _reference
from test_studio_analysis_live import studio_chrome


def _sha(data):
    return hashlib.sha256(data).hexdigest()


OUTPUTS = {"plot": "n2.svg", "report": "n3.report"}
IRIS_BINDINGS = {
    node: dict(library_id="tables", library_version=TABLE_RELEASE, operator_id=op)
    for node, op in (("n1", "table.group"), ("n2", "chart.bar"), ("n3", "report.summary"))
}


def _studio_files(build, wheel=None, digest=None):
    names = ("app.js", "style.css", "index.html")
    folder = "src/web/v0/studio"
    if not wheel and not digest:
        source = Path(__file__).resolve().parents[1] / folder
        return {name: (source / name).read_bytes() for name in names}
    # An archived portable is compared with the independently pinned wheel of its own build.
    data = Path(wheel).read_bytes() if wheel else b""
    if not wheel or not digest or _sha(data) != digest:
        raise ValueError("Expected a pinned Studio wheel")
    with ZipFile(BytesIO(data)) as archive:
        paths = [folder + "/" + name for name in names]
        stamp = "operonsi/__build__.py"
        if any(archive.namelist().count(name) != 1 for name in [stamp, *paths]):
            raise ValueError("Missing or duplicate Studio member")
        if archive.read(stamp) != f"BUILD = {build}\n".encode():
            raise ValueError("Wrong Studio build")
        return {name: archive.read(folder + "/" + name) for name in names}


def test_archived_studio_requires_its_own_build_and_wheel_digest(tmp_path):
    wheel = tmp_path / "studio.whl"
    with ZipFile(wheel, "x") as archive:
        archive.writestr("operonsi/__build__.py", b"BUILD = 7\n")
        for name in ("app.js", "style.css", "index.html"):
            archive.writestr("src/web/v0/studio/" + name, name.encode())
    digest = _sha(wheel.read_bytes())
    assert _studio_files(7, wheel, digest)["app.js"] == b"app.js"
    with pytest.raises(ValueError, match="Wrong Studio build"):
        _studio_files(8, wheel, digest)
    for path, pin in ((wheel, None), (wheel, "0" * 64), (None, digest)):
        with pytest.raises(ValueError, match="pinned"):
            _studio_files(7, path, pin)


def _check_bindings(nodes):
    assert len(nodes) == len(IRIS_BINDINGS)
    assert {node["id"]: node["operator"] for node in nodes} == IRIS_BINDINGS


def _check_frames(shots, frames, start):
    for index, frame in enumerate(frames, start):
        assert re.fullmatch(fr"{index:02d}-[a-z-]+\.png", frame["file"])
        png = (shots / frame["file"]).read_bytes()
        assert png.startswith(b"\x89PNG\r\n\x1a\n")
        assert len(png) == frame["bytes"] and _sha(png) == frame["sha256"]
        assert frame["route"] in ("", "#/canvas")


def _check_selection(frame, path):
    selection = frame["selection"]
    assert selection["filename"] == path.name and path.name in selection["status"]
    assert selection["bytes"] == path.stat().st_size and selection["sha256"] == _sha(path.read_bytes())


def _check_cards(item):
    cards = item["cards"]
    assert len(cards) == 2 and {card["name"]: card["source"] for card in cards} == OUTPUTS
    for card in cards:
        assert card["name"] in card["label"] and card["source"] in card["label"]


def _check_files(record):
    assert record["result"].keys() == OUTPUTS.keys()
    assert record["file_sha256"] == {k: _sha(v.encode()) for k, v in record["result"].items()}
    assert "form" not in record["steps"][0]["outputs"]


def _check_comparison(ui, record):
    steps = record["steps"]
    assert len(steps) == 3 and record["result"].keys() == OUTPUTS.keys()
    _check_bindings(steps)
    labels = [step["id"] + "·" + step["operator"]["operator_id"] + "·tables@" + TABLE_RELEASE for step in steps]
    labels.extend(name + "←" + source for name, source in OUTPUTS.items())
    assert ["".join(row.split()) for row in ui["match"]] == [label + "一致" for label in labels]
    digests = [s["outputs_sha256"] for s in steps]
    digests.extend(_sha(_json(record["result"][name]).encode()) for name in OUTPUTS)
    assert ui["digests"] == [[digest, digest] for digest in digests]


def test_source_canvas_iris_and_restart(studio_chrome, tmp_path, record_property, monkeypatch):
    from src.web.v0.status import product

    for key in ("OPERONSI_TEST_INITIATOR_ARCHIVE", "OPERONSI_TEST_INITIATOR_SHA256", "OPERONSI_TEST_CANVAS_FRAMES"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("OPERONSI_TEST_CANVAS_BUILD", str(product()["build"]))
    app = Initiator(tmp_path, record_property)
    assert app.proof["mode"] == "source"
    app.proof["runtime_sha256"] = install(app.root / "data")["sha256"]
    _exercise_iris(app, studio_chrome, tmp_path, record_property)


@pytest.mark.skipif(not os.getenv("OPERONSI_TEST_INITIATOR_ARCHIVE"), reason="Provide a portable archive and digest")
def test_portable_canvas_iris_and_restart(studio_chrome, tmp_path, record_property):
    app = iris_installation(tmp_path, record_property)
    _tables(app, "install")
    _exercise_iris(app, studio_chrome, tmp_path, record_property)


def iris_installation(tmp_path, record_property):
    app = Initiator(tmp_path, record_property)
    assert app.proof["mode"] == "portable" and app.proof["local_operators"] == 0
    app.login("owner", app.owner)
    try:
        record_property("runtime_sha256", supply_portable(app, tmp_path))
    finally:
        app.call("logout")
    return app


def _exercise_iris(app, studio_chrome, tmp_path, record_property):
    spec = json.loads((DATA / "expected.json").read_bytes())["iris"]
    raw = (DATA / spec["file"]).read_bytes()
    assert _sha(raw) == spec["sha256"]
    source = tmp_path / "iris.csv"
    source.write_bytes((",".join((*FIELDS, "species")) + "\n").encode() + raw)
    replacement = tmp_path / "subset" / "iris.csv"
    replacement.parent.mkdir()
    header, *rows = source.read_bytes().splitlines(keepends=True)
    replacement.write_bytes(header + b"".join(rows[::2]))
    _, reference = _reference(raw.decode("ascii"), spec)
    expected = _expected(reference["petal_length"])
    shots = Path(os.getenv("OPERONSI_TEST_CANVAS_FRAMES", tmp_path / "frames"))
    shots.mkdir(parents=True)
    pids = []
    builds = []

    def exercise(phase, **args):
        with app.serve(on_start=lambda proc: pids.append(proc.pid)) as web:
            build = web.get("/api/status").raise_for_status().json()["product"]["build"]
            builds.append(build)
            if os.getenv("OPERONSI_TEST_CANVAS_BUILD"):
                assert build == int(os.environ["OPERONSI_TEST_CANVAS_BUILD"])
            wheel = digest = None
            if app.proof["mode"] == "portable":
                wheel = os.getenv("OPERONSI_TEST_STUDIO_WHEEL")
                digest = os.getenv("OPERONSI_TEST_STUDIO_WHEEL_SHA256")
            static = _studio_files(build, wheel, digest)
            for name, data in static.items():
                route = "/" if name == "index.html" else "/" + name
                assert web.get(route).raise_for_status().content == data
            record_property(phase + "_static", json.dumps(dict(build=build, wheel_sha256=digest,
                files={name: _sha(data) for name, data in static.items()})))
            with _browser(web, tmp_path / phase, studio_chrome) as studio:
                return studio(phase, password=app.analyst, file=str(source), directory=str(shots),
                              tableVersion=TABLE_RELEASE, **args)

    first = exercise("canvas-iris")
    original, replay = first["first"], first["replay"]
    revision = first["revision"]
    capsule = original["capsule"]
    assert capsule == replay["capsule"] and original["run"] != replay["run"]
    assert original["outputs"] == replay["outputs"] and original["steps"] == replay["steps"]
    plan_path, = (app.root / "data/analysis").glob("*/capsules/*/plan.json")
    plan = json.loads(plan_path.read_bytes())
    assert plan["capsule_id"] == capsule and plan["manifest"]["graph.json"] == revision
    graph = json.loads(plan["files"]["graph.json"])
    assert graph["outputs"] == OUTPUTS
    _check_bindings(graph["nodes"])
    declarations = [json.loads(v) for k, v in plan["files"].items() if k.endswith("/operator.json")]
    required = runtime_declaration()
    assert len(declarations) == len(IRIS_BINDINGS)
    assert required["assets"][0]["selector"]["sha256"] == app.proof["runtime_sha256"]
    for meta in declarations:
        assert meta["python_runtime"] == required["python_runtime"]
        assert required["assets"][0] in meta["assets"] and required["environment"][0] in meta["environment"]
    assert [v for k, v in plan["files"].items() if k.startswith("inputs/")] == [source.read_text("ascii")]
    results = []
    records = plan_path.parent / "runs"
    for item in (original, replay):
        _check_cards(item)
        record = json.loads((records / (item["run"] + ".json")).read_bytes())["record"]
        assert item["receipt"]["run_id"] == record["run_id"] == item["run"]
        assert item["receipt"]["capsule_id"] == record["capsule_id"] == capsule
        _check_bindings(record["steps"])
        assert record["revision"] == revision and record["status"] == "succeeded"
        assert _sha(item["outputs"].encode()) == record["result_sha256"]
        assert json.loads(item["outputs"]) == record["result"]
        assert item["steps"] == [dict(id=s["id"], outputs=s["outputs"]) for s in record["steps"]]
        assert len(item["steps"]) == 3
        outputs = record["result"]
        _check_files(record)
        _check_groups(record["steps"][0]["outputs"]["groups"], expected["groups"])
        assert _bars(outputs["plot"]) == expected["svg"] and outputs["report"] == expected["report"]
        results.append(record)

    def snapshot():
        files = [plan_path, plan_path.parents[2] / "graphs" / (revision + ".json"), *records.glob("*.json")]
        assert len(files) == 4 and not list((plan_path.parents[2] / "cache").iterdir())
        return {file.name: _sha(file.read_bytes()) for file in files}

    saved = snapshot()
    restart = exercise("canvas-reopen", revision=revision, replacement=str(replacement), original=original["run"],
                       replay=replay["run"])
    assert restart["empty"] and saved == snapshot() and len(set(pids)) == 2
    assert builds[0] == builds[1]
    changed = restart["changed"]
    _check_cards(changed)
    assert changed["capsule"] != capsule and changed["run"] not in {original["run"], replay["run"]}
    other = plan_path.parent.parent / changed["capsule"]
    other_plan = json.loads((other / "plan.json").read_bytes())
    assert other_plan["manifest"]["graph.json"] == revision
    assert [v for k, v in other_plan["files"].items() if k.startswith("inputs/")] == [replacement.read_text("ascii")]
    other_record = json.loads((other / "runs" / (changed["run"] + ".json")).read_bytes())["record"]
    _check_bindings(other_record["steps"])
    assert other_record["revision"] == revision and other_record["status"] == "succeeded"
    assert json.loads(changed["outputs"]) == other_record["result"]
    assert _sha(changed["outputs"].encode()) == other_record["result_sha256"]
    assert other_record["run_id"] == changed["run"] and other_record["capsule_id"] == changed["capsule"]
    assert changed["steps"] == [dict(id=s["id"], outputs=s["outputs"]) for s in other_record["steps"]]
    subset = []
    for species in spec["groups"]:
        values = [Decimal(line.decode().split(",")[2]) for line in rows[::2]
                  if line.decode().strip().split(",")[-1] == species]
        assert len(values) == 25
        subset.append(dict(group=species, count=len(values), sum=str(sum(values)),
                           mean=str(sum(values) / len(values))))
    _check_files(other_record)
    _check_groups(other_record["steps"][0]["outputs"]["groups"], subset)
    frames = first["frames"] + restart["frames"]
    assert len(first["frames"]) == 14 and len(frames) == 24 and first["viewport"] == restart["viewport"]
    _check_frames(shots, frames, 1)
    _check_selection(frames[1], source)
    _check_selection(frames[15], source)
    _check_selection(frames[16], replacement)
    assert [f["view"] for f in frames[9:12]] == ["output"] * 3
    assert all(f["run"] == original["run"] and f["capsule"] == capsule for f in frames[7:13])
    assert frames[12]["expandedStep"] == "n1"
    table, plot, report = (f["output"] for f in frames[9:12])
    assert {out["name"]: out["source"] for out in (table, plot, report)} == {"groups": "n1.groups", **OUTPUTS}
    assert table["rows"] == [[str(row[k]) for k in ("group", "count", "sum", "mean")]
                             for row in expected["groups"]]
    high = max(Decimal(row["mean"]) for row in expected["groups"])
    captions = (f"petal_length 均值 · 按 species 分组 · 独立刻度 0 至 {high}",
                f"Mean of petal_length by species · Independent scale 0 to {high}")
    assert plot["alt"] in {" · ".join([caption, "plot", *(bar["title"] for bar in expected["svg"])])
                           for caption in captions}
    assert plot["legend"] == [bar["title"] for bar in expected["svg"]]
    assert report["text"] == expected["report"]
    assert frames[13]["run"] == replay["run"] and frames[18]["run"] == changed["run"]
    assert [f["view"] for f in frames[21:]] == ["export", "compare", "comparison"]
    assert frames[21]["run"] == original["run"] and all(f["run"] == replay["run"] for f in frames[22:])
    _check_comparison(restart, results[0])
    for key in ("run", "capsule", "steps", "outputs", "cards"):
        assert restart["old"][key] == original[key]
    pair = {original["run"], replay["run"]}
    assert all({row["run"] for row in frame["queue"]} == pair for frame in frames[13:18])
    all_runs = pair | {changed["run"]}
    for frame in frames[18:]:
        assert len(frame["queue"]) == 3
        assert {row["run"] for row in frame["queue"] if row["state"] == "succeeded"} == all_runs
        for row in frame["queue"]:
            assert row["capsule"] == (capsule if row["run"] in pair else changed["capsule"])
    assert not any(row["selected"] for row in frames[19]["queue"])
    for row in frames[19]["queue"]:
        assert row["capsule"][4:12] in row["label"] and revision[:8] in row["label"]
        assert row["run"][4:12] in row["label"]
        assert isinstance(row["submitted"], int) and row["submitted"] > 0
    assert [row["run"] for row in frames[20]["queue"] if row["selected"]] == [original["run"]]
    assert all(frame["revision"] == revision for frame in frames[3:])
    # Peer tests consume only these public Iris files saved by Studio's actual download links.
    exports = tmp_path / "canvas-reopen" / "Downloads"
    _check_selection(frames[22], exports / (original["run"] + ".json"))
    plans, references = {}, {}
    files = {p.parent.name + ".opcapsule": p for p in (plan_path, other / "plan.json")}
    files.update({p.name: p for folder in (records, other / "runs") for p in folder.glob("*.json")})
    assert {p.name for p in exports.iterdir()} == set(files)
    for name, path in files.items():
        payload = (exports / name).read_bytes()
        assert (unpack(payload) if name.endswith(".opcapsule") else payload) == path.read_bytes()
        with (shots / name).open("xb") as out:
            out.write(payload)
        (plans if name.startswith("cap_") else references)[name] = _sha(payload)
    assert len(plans) == 2 and len(references) == 3
    proof = dict(acceptance=False, source=spec, input_sha256=_sha(source.read_bytes()), package=app.proof,
                 pids=pids, revision=revision, capsule=capsule, runs=results, frames=frames, plans=plans,
                 records=references, comparison=restart["match"], comparison_sha256=restart["digests"],
                 output_cards=original["cards"], viewport=first["viewport"],
                 before_restart=saved, after_restart=snapshot(),
                 builds=builds, raw_input_reselected=True, reference=expected,
                 changed_input=dict(sha256=_sha(replacement.read_bytes()), source_rows="1,3,...,149",
                                    record=other_record, reference=subset))
    with (shots / "canvas.json").open("x", encoding="utf-8") as out:
        json.dump(proof, out, ensure_ascii=False, indent=2)
    record_property("canvas_iris_" + app.proof["mode"], json.dumps(proof, ensure_ascii=False))
