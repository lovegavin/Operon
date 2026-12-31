"""Offline Studio-to-CLI replay on another OS under docs/protocol/capsule-run.md."""

from hashlib import sha256
import json
import os
from pathlib import Path

import pytest

from operonsi.analysis import _digest
from test_analysis_exchange_flow import replay_cli
from test_codex_portable_peer_live import Initiator
from test_portable_https_spatial import _reference
from test_spatial_capsule import check_domain_csv, check_public_rows
from test_studio_spatial_live import INPUT_DIGEST, studio_chrome


@pytest.mark.skipif(not os.getenv("OPERONSI_TEST_SPATIAL_PEER"), reason="Requires the other OS's Studio downloads")
def test_replay_spatial_downloads_without_installed_libraries(tmp_path, record_property):
    peer = Path(os.environ["OPERONSI_TEST_SPATIAL_PEER"])
    _replay_downloads(tmp_path, record_property, peer, portable=True)


@pytest.mark.skipif(not os.getenv("OPERONSI_TEST_SPATIAL_SOURCE_PEER"), reason="Requires opposite OS source Studio downloads")
def test_replay_source_spatial_downloads_without_seed_or_spatial(tmp_path, record_property, monkeypatch):
    monkeypatch.delenv("OPERONSI_TEST_INITIATOR_ARCHIVE", raising=False)
    monkeypatch.delenv("OPERONSI_TEST_INITIATOR_SHA256", raising=False)
    peer = Path(os.environ["OPERONSI_TEST_SPATIAL_SOURCE_PEER"])
    _replay_downloads(tmp_path, record_property, peer, portable=False)


def _replay_downloads(tmp_path, record_property, peer, *, portable):
    studio, plan, original = _reference(peer)
    source = studio["package"]
    assert source["platform"] == ("linux" if os.name == "nt" else "win32")
    if portable:
        assert source["mode"] == "portable" and source["archive_sha256"] == os.environ["OPERONSI_TEST_SPATIAL_PEER_SHA256"]
    else:
        assert source["mode"] == "source"
    files = json.loads(plan)["files"]
    raw = {name: files["inputs/" + sha256(name.encode()).hexdigest() + ".txt"] for name in ("counts", "reference")}
    assert _digest(raw) == studio["input_sha256"] == INPUT_DIGEST
    checked = check_public_rows(raw, original)
    reference = peer / (original["run_id"] + ".json")
    record = reference.read_bytes()
    assert sha256(record).hexdigest() == studio["files"][reference.name]

    app = Initiator(tmp_path, record_property)
    if portable:
        assert app.proof["mode"] == "portable" and app.proof["local_operators"] == 0
    else:
        assert app.proof["mode"] == "source"
    app.login("alice", app.analyst)
    try:
        operators = app.call("analysis", "discover")["operators"]
        assert {op["library_id"] for op in operators} == (set() if portable else {"tables"})
        archive = peer / (original["capsule_id"] + ".opcapsule")
        report_digest = studio["files"][archive.name]
        assert sha256(archive.read_bytes()).hexdigest() == report_digest
        replay, report = replay_cli(app, original, plan, record, capsule_file=archive)
        report["operonsi_sha256"] = report_digest
        assert check_public_rows(raw, replay) == checked
        assert all(item["match"] for item in report["comparison"]["outputs"])
        assert not report["comparison"]["port_differences"]
        assert replay["file_sha256"] == original["file_sha256"]
        if studio["entry"] == "writer":
            dest = tmp_path / "received"
            bundle = app.call("analysis", "export", "--capsule", replay["capsule_id"], "--run", replay["run_id"],
                              "--output", "domains_csv", "--output-dir", str(dest))
            data = (dest / "result.csv").read_bytes()
            assert data == (peer / "result.csv").read_bytes()
            proof = check_domain_csv(replay, data)
            assert proof["sha256"] == bundle["files"]["result.csv"]["sha256"] == studio["files"]["result.csv"]
            report["writer"] = proof
            assert replay["file_sha256"] == {"domains_csv": proof["sha256"]}
            report["ordinary"] = _ordinary_run(app, replay, record, data, tmp_path)
        assert app.call("analysis", "discover")["operators"] == operators
    finally:
        app.call("logout")
    assert reference.read_bytes() == record and sha256(archive.read_bytes()).hexdigest() == report_digest
    record_property("offline_spatial", json.dumps(dict(
        acceptance=False, source=source, destination=app.proof, input_sha256=INPUT_DIGEST,
        entry=studio["entry"], checked=checked, replay=report), ensure_ascii=False))


def _ordinary_run(app, audited, reference, data, tmp_path):
    cap = audited["capsule_id"]
    ordinary = app.call("analysis", "run", "--capsule", cap)
    run = ordinary["run_id"]
    assert run != audited["run_id"] and not ordinary.get("retain_forms")
    assert ordinary["result"] == audited["result"] and ordinary["result_sha256"] == audited["result_sha256"]
    assert ordinary["file_sha256"] == audited["file_sha256"] == {"domains_csv": sha256(data).hexdigest()}
    for step, full in zip(ordinary["steps"], audited["steps"], strict=True):
        retained = {k: v for k, v in full["outputs"].items() if k in {"summary", "csv"}}
        assert step == dict(full, outputs=retained)
        assert step["port_sha256"] == {k: _digest(v) for k, v in full["outputs"].items()}
        assert step["outputs_sha256"] == _digest(full["outputs"])
    target = tmp_path / "ordinary"
    bundle = app.call("analysis", "export", "--capsule", cap, "--run", run,
                      "--output", "domains_csv", "--output-dir", str(target))
    assert (target / "result.csv").read_bytes() == data
    assert bundle["files"]["result.csv"]["sha256"] == ordinary["file_sha256"]["domains_csv"]
    compared = app.call("analysis", "compare", "--capsule", cap, "--run", run,
                        "--reference-stdin", stdin=reference.decode("utf-8"))
    assert compared["match"] and compared["result_match"] and not compared["port_differences"]
    assert not compared["reused_steps"] and not compared["reference_reused_steps"]
    assert all(item["match"] for item in compared["steps"] + compared["outputs"])
    return dict(run=run, file_sha256=ordinary["file_sha256"], csv=check_domain_csv(ordinary, data),
                port_sha256={s["id"]: s["port_sha256"] for s in ordinary["steps"]}, comparison=compared)


@pytest.mark.skipif(not os.getenv("OPERONSI_TEST_SPATIAL_WRITER_PEER"), reason="Requires opposite OS writer downloads")
def test_studio_keeps_received_plan_bytes_across_spatial_run(studio_chrome, tmp_path, record_property):
    from zipfile import ZIP_STORED, ZipFile, ZipInfo

    from operonsi.capsules import exchange
    from test_codex_portable_peer_live import _browser
    from test_studio_spatial_live import check_run, digest

    peer = Path(os.environ["OPERONSI_TEST_SPATIAL_WRITER_PEER"])
    studio, canonical, original = _reference(peer)
    assert studio["entry"] == "writer"
    source = studio["package"]
    assert source["platform"] == ("linux" if os.name == "nt" else "win32")
    assert source["archive_sha256"] == os.environ["OPERONSI_TEST_SPATIAL_PEER_SHA256"]
    cap, reference_run = original["capsule_id"], original["run_id"]
    reference = peer / (reference_run + ".json")
    document = json.loads(canonical, object_pairs_hook=lambda items: dict(reversed(items)))
    text = json.dumps(document, ensure_ascii=False, indent=2).replace("\n", "\r\n") + "\r\n"
    received = text.encode("utf-8-sig")
    assert json.loads(received) == json.loads(canonical) and list(document) != list(json.loads(canonical))
    archive = tmp_path / "原始 计划.opcapsule"
    with ZipFile(archive, "x", compression=ZIP_STORED) as package:
        entry = ZipInfo("plan.json")
        entry.create_system = 3
        package.writestr(entry, received)
    original_digest = digest(archive)
    assert exchange.unpack(archive.read_bytes()) == received
    files = document["files"]
    raw = {name: files["inputs/" + sha256(name.encode()).hexdigest() + ".txt"] for name in ("counts", "reference")}
    assert _digest(raw) == studio["input_sha256"] == INPUT_DIGEST
    shots = Path(os.getenv("OPERONSI_TEST_CANVAS_FRAMES", tmp_path / "frames")).resolve()
    shots.mkdir(parents=True)
    initial = tmp_path / "Downloads"
    downloads = tmp_path / "exports"
    downloads.mkdir()

    def delivered(folder):
        # Chrome can also place unrelated component downloads in its profile's download directory.
        return {file.name: file for file in folder.iterdir() if file.suffix in {".opcapsule", ".csv", ".json"}}

    app = Initiator(tmp_path, record_property)
    assert app.proof["mode"] == "portable" and app.proof["local_operators"] == 0
    base = app.root / "data/analysis"
    with app.serve() as web, _browser(web, tmp_path, studio_chrome) as browser:
        build = web.get("/api/status").raise_for_status().json()["product"]["build"]
        if os.getenv("OPERONSI_TEST_CANVAS_BUILD"):
            assert build == int(os.environ["OPERONSI_TEST_CANVAS_BUILD"])
        static = Path(__file__).resolve().parents[1] / "src/web/v0/studio"
        served = {}
        for name in ("app.js", "style.css", "index.html"):
            data = web.get("/" if name == "index.html" else "/" + name).raise_for_status().content
            assert data == (static / name).read_bytes()
            served[name] = sha256(data).hexdigest()

        def stage(phase, **args):
            folder = shots / phase
            folder.mkdir()
            ui = browser("canvas-spatial", exchange=phase, directory=str(folder), capsule=cap, **args)
            for frame in ui["frames"]:
                assert digest(folder / frame["file"]) == frame["sha256"]
                assert not frame["nodes"] and not frame["revision"]
            return ui

        inspected = stage("inspect", password=app.analyst, plan=str(archive), revision=original["revision"])
        assert not list(base.glob("*/capsules/*")) and not delivered(initial)
        imported = stage("import")
        path, = base.glob("*/capsules/*/plan.json")
        assert path.parent.name == cap and path.read_bytes() == canonical
        assert not list(base.glob("*/capsules/*/runs/*")) and not list(base.glob("*/graphs/*.json"))
        before, = delivered(initial).values()
        assert before.name == cap + ".opcapsule"
        with (shots / "import" / before.name).open("xb") as out:
            out.write(before.read_bytes())
        replay = stage("run", original=reference_run, reference=str(reference))

    item = replay["received"]
    actual, record = check_run(path, item, document)
    assert actual == dict(original, run_id=item["run"]) and item["run"] != reference_run
    checked = check_public_rows(raw, actual)
    assert path.read_bytes() == canonical and not list((path.parents[2] / "cache").iterdir())
    assert list(base.glob("*/capsules/*/runs/*.json")) == [record]
    assert set(delivered(downloads)) == {before.name, record.name, "result.csv"}
    assert (downloads / record.name).read_bytes() == record.read_bytes()
    csv = (downloads / "result.csv").read_bytes()
    assert csv == (peer / "result.csv").read_bytes()
    writer = check_domain_csv(actual, csv)
    assert digest(archive) == original_digest and digest(reference) == studio["files"][reference.name]
    digests = {"step:" + step["id"]: step["outputs_sha256"] for step in actual["steps"]}
    digests.update({"output:" + name: _digest(value) for name, value in actual["result"].items()})
    for row in replay["comparison"]:
        label = row["label"]
        expected = digests.pop(("output:" if "←" in label else "step:") + label.split()[0])
        assert row["hashes"] == [expected, expected]
    assert not digests
    after = downloads / before.name
    unpacked = [exchange.unpack(p.read_bytes()) for p in (before, after)]
    for file in (archive, *delivered(downloads).values()):
        with (shots / file.name).open("xb") as out:
            out.write(file.read_bytes())
    proof = dict(acceptance=False, source=source, destination=app.proof, build=build, static=served,
                 capsule=cap, revision=actual["revision"], checked=checked, writer=writer,
                 reference=reference_run, record_sha256=digest(record), reference_sha256=digest(reference),
                 archive_sha256=original_digest, canonical_sha256=digest(path), received_sha256=sha256(received).hexdigest(),
                 exported_sha256=[digest(p) for p in (before, after)],
                 exported_plan_sha256=[sha256(plan).hexdigest() for plan in unpacked],
                 preserved=[plan == received for plan in unpacked], comparison=replay["comparison"],
                 received=item, frames=dict(inspect=inspected["frames"], imported=imported["frames"], run=replay["frames"]))
    with (shots / "received.json").open("x", encoding="utf-8") as out:
        json.dump(proof, out, ensure_ascii=False, indent=2)
    record_property("studio_spatial_exchange", json.dumps(proof, ensure_ascii=False))
    assert proof["preserved"] == [True, True]
