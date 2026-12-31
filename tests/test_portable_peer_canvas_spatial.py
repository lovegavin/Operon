"""One Studio tab on two roots, using docs/protocol/capsule-run.md."""

from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import struct
import sys
from tempfile import TemporaryDirectory
import time

import pytest

from operonsi.analysis import _digest
from test_codex_https_portable_transfer_live import _execute
from test_codex_portable_peer_live import _browser
from test_portable_https_spatial import _pair, _reference, _verify_run
from test_studio_analysis_live import studio_chrome
from test_studio_spatial_live import check_run


def _commands(trace, root, capsule):
    for row in trace:
        name = row["command"]
        assert name and row["path"] in {"/api/execute", "/api/tasks"}
        assert name not in {"analysis.submit", "analysis.run", "analysis.status", "analysis.build", "analysis.build-files"}
        if name not in {"analysis.review", "analysis.delegate", "analysis.collect"}:
            continue
        assert row["target"] == "lab" and row["expected_root_id"] == root and row["expected_account"] == "alice"
        if name == "analysis.collect":
            assert row["run"].startswith("run_")
        else:
            assert row["capsule"] == capsule
        yield row


def _verify_trace(ui, root, cap, first, replay):
    pending = list(_commands(ui["trace"], root, cap))
    for run in (first, replay):
        if run == replay:
            # Selecting the previous peer triggers a new default preview, before enabling full audit.
            initial = pending.pop(0)
            assert initial["command"] == "analysis.review" and "retain_forms" not in initial
        review, submit = pending.pop(0), pending.pop(0)
        assert review["command"] == "analysis.review" and submit["command"] == "analysis.delegate"
        assert review["retain_forms"] is submit["retain_forms"] is True
        polls = []
        while pending and pending[0]["command"] == "analysis.collect":
            row = pending.pop(0)
            assert row["run"] == run
            polls.append(row["timestamp"])
        assert len(polls) >= 2 and polls == sorted(set(polls))
    assert not pending


def _validate_frames(folder, frames, peer, cap, first, replay, reference):
    assert len(frames) == 15
    for index, shot in enumerate(frames, 1):
        assert shot["file"].startswith(f"{index:02}-")
        data = (folder / shot["file"]).read_bytes()
        assert data[:8] == b"\x89PNG\r\n\x1a\n" and struct.unpack(">II", data[16:24]) == (1920, 1200)
        assert len(data) == shot["bytes"] and sha256(data).hexdigest() == shot["sha256"]
        if index > 1:
            assert frames[index-2]["captured"] < shot["captured"]
        if index <= 4:
            assert not shot["jobs"]
        if index in (3, 10):
            assert shot["view"] == "preview" and shot["target"] == "lab" and peer in shot["summary"]
        if index in (6, 11):
            assert shot["state"] == "started" and 0 < shot["progress"] < shot["total"] == len(reference["steps"])
            step = reference["steps"][shot["progress"]]
            assert step["operator"]["operator_id"] in shot["operator"]
        if index in (7, 8, 9, 10, 12, 13, 15):
            assert shot["state"] == "succeeded" and shot["progress"] == shot["total"] == len(reference["steps"])
        if index >= 5 and index != 14:
            assert shot["capsule"] == cap and shot["run"] == (replay if 11 <= index <= 13 else first)
        if index >= 12:
            assert {j["run"] for j in shot["jobs"]} == {first, replay} and len(shot["jobs"]) == 2
            assert all(j["state"] == "succeeded" and "lab" in j["label"] for j in shot["jobs"])
    assert not any(j["selected"] for j in frames[-2]["jobs"])
    assert [j["run"] for j in frames[-1]["jobs"] if j["selected"]] == [first]
    assert frames[1]["target"] == "local" and frames[3]["view"] == "browse"
    assert frames[7]["step"] == "matrix" and frames[8]["view"] == "output"


@pytest.mark.skipif(sys.platform != "linux" or not os.getenv("OPERONSI_TEST_PEER_FRAMES"),
                    reason="Requires Linux archive, Studio spatial exports and a new frame directory")
def test_portable_peer_canvas_spatial(studio_chrome, record_property):
    exports = Path(os.environ["OPERONSI_TEST_SPATIAL_DIR"]).resolve()
    output = Path(os.environ["OPERONSI_TEST_PEER_FRAMES"]).resolve()
    _peer_canvas(studio_chrome, record_property, exports, output, portable=True)


@pytest.mark.skipif(sys.platform != "linux" or not os.getenv("OPERONSI_TEST_SOURCE_SPATIAL_DIR"),
                    reason="Requires Linux source Studio downloads")
def test_source_peer_canvas_spatial(studio_chrome, record_property, tmp_path, monkeypatch):
    monkeypatch.delenv("OPERONSI_TEST_INITIATOR_ARCHIVE", raising=False)
    monkeypatch.delenv("OPERONSI_TEST_INITIATOR_SHA256", raising=False)
    exports = Path(os.environ["OPERONSI_TEST_SOURCE_SPATIAL_DIR"]).resolve()
    _peer_canvas(studio_chrome, record_property, exports, tmp_path / "frames", portable=False)


def _peer_canvas(studio_chrome, record_property, exports, output, *, portable):
    started = time.monotonic()
    assert not output.exists()
    studio, plan, reference = _reference(exports)
    if portable:
        assert studio["package"]["archive_sha256"] == os.environ["OPERONSI_TEST_INITIATOR_SHA256"]
    else:
        assert studio["package"]["mode"] == "source"
    cap, steps = reference["capsule_id"], len(reference["steps"])
    with TemporaryDirectory(prefix="peer-canvas-") as scratch:
        folder = Path(scratch)
        frames = folder / "frames"
        frames.mkdir()
        with _pair(folder, studio["build"], record_property, steps=steps, portable=portable) as pair:
            source, peer, web, roots, limits = pair
            pin = roots["peer"]
            receiver = peer.root / "data/incoming"
            context = dict(directory=str(frames), peer=pin, capsule=cap, revision=reference["revision"],
                           steps=steps, files=len(reference["result"]))
            with _browser(web, folder, studio_chrome, loopback_cert=source.root / "data/tls/server.pem") as browser:
                preview = browser("canvas-peer-spatial", **context, password=source.analyst,
                                  plan=str(exports / (cap + ".opcapsule")))
                review, = _commands(preview["trace"], pin, cap)
                assert review["command"] == "analysis.review" and review["retain_forms"] is True
                actions = [r["command"] for r in preview["trace"]]
                assert actions.count("analysis.inspect-capsule") == actions.count("analysis.import-capsule") == 1
                local, = (source.root / "data/analysis").iterdir()
                local_plan = local / "capsules" / cap / "plan.json"
                assert local_plan.read_bytes() == plan and not receiver.exists()
                assert not list((local / "outgoing").glob("run_*.json"))
                ui = browser("canvas-peer-spatial", **context)
            first, replay = ui["first"]["run"], ui["replay"]["run"]
            assert ui["signed_out"] and len({first, replay, reference["run_id"], studio["replay"]["run"]}) == 4
            _verify_trace(ui, pin, cap, first, replay)
            ui["frames"] = preview["frames"] + ui["frames"]
            _validate_frames(frames, ui["frames"], pin, cap, first, replay, reference)
            incoming, = receiver.iterdir()
            assert (incoming / "capsules" / cap / "plan.json").read_bytes() == local_plan.read_bytes() == plan
            assert {d.name for d in (incoming / "jobs").iterdir()} == {first, replay}
            assert not list((incoming / "cache").glob("*"))
            assert not (peer.root / "data/analysis").exists()
            assert {p.stem for p in (local / "outgoing").glob("*.json")} == {first, replay}
            marks = {}
            for run in (first, replay):
                request = json.loads((local / "outgoing" / (run + ".json")).read_bytes())["request"]
                marker = json.loads((local / "queue" / (run + ".submitted")).read_bytes())
                raw = marker["submitted"]
                assert type(raw) is int and raw > 0
                assert marker["retain_forms"] is request.get("retain_forms", False)
                assert _digest([local.name, request, raw, marker["retain_forms"]]) == marker["sha256"]
                marks[run] = raw // 1_000_000
            assert marks[first] < marks[replay]
            jobs = _execute(web, "analysis.jobs", expanded=True)["jobs"]
            assert [(j["run_id"], j["submitted_ms"]) for j in jobs] == list(marks.items())
            assert all(j["state"] == "succeeded" and j["collected"] and j["target"]["root_id"] == pin for j in jobs)
            for shot in ui["frames"][4:]:
                assert shot["jobs"]
                for j in shot["jobs"]:
                    assert j["submitted"] == marks[j["run"]] and j["display"] and j["display"] != "—"
            refresh = ui["refresh"]
            visible = ui["frames"][13]["jobs"]
            assert all(j["visible"] and j["display"] in j["label"] for j in visible)
            assert refresh["restored"] == [{k: j[k] for k in ("run", "state", "submitted", "display", "visible")} for j in visible]
            assert refresh["after"] > refresh["before"]
            assert refresh["replay"] == {"run": replay, "result_sha256": reference["result_sha256"]}
            after = [entry["command"] for entry in ui["trace"][refresh["offset"]:]]
            assert "analysis.jobs" in after and after.count("analysis.result") == 2
            assert {"analysis.submit","analysis.delegate","analysis.collect","analysis.run","analysis.review"}.isdisjoint(after)
            ui.update(submitted_ms=marks, verified_reload_without_resubmission=True)
            original = exports / (reference["run_id"] + ".json")
            prior = folder / "Downloads" / (first + ".json")
            for item, frame in zip((ui["first"], ui["replay"]), (ui["frames"][5], ui["frames"][10]), strict=True):
                assert item["receipt"]["target"] == dict(name="lab", root_id=pin, account="alice")
                assert item["receipt"]["collected"]
                record, path = check_run(local_plan, item, json.loads(plan))
                if item["run"] == first:
                    assert prior.read_bytes() == path.read_bytes()
                item["verified"] = _verify_run(source, pin, web, local, incoming, reference, item["run"], original)
                original = prior
                progress = item["poll"]
                assert frame["receipt"] == progress
                assert progress["run_id"] == item["run"] and progress["capsule_id"] == cap
                assert progress["target"] == item["receipt"]["target"] and progress["state"] == "started"
                p = progress["progress"]
                events = item["events"]
                assert [e["ms"] for e in events] == sorted(e["ms"] for e in events)
                assert frame["progress"] == p["completed"] and frame["total"] == p["total"]
                assert any(e["state"] == "started" and e["completed"] == p["completed"] and
                           e.get("current") == p["current"] for e in events)
                assert p["reused"] == 0 and 0 < p["completed"] < p["total"] == len(reference["steps"])
                assert p["current"] == p["completed"] + 1 and p["operator"] == record["steps"][p["completed"]]["operator"]
            compared = ui["replay"]["verified"]["comparison"]
            expected = {("step", s["id"]): s["outputs_sha256"] for s in compared["steps"]}
            expected.update({("output", o["name"]): o["sha256"] for o in compared["outputs"]})
            for row in ui["comparison"]:
                category = "output" if "←" in row["label"] else "step"
                assert row["hashes"] == [expected.pop((category, row["label"].split()[0]))] * 2
            assert not expected
            quota = source.call("remote", "check", "lab")["quota"]
            assert quota["limits"] == limits and quota["usage"] == dict(accepted_runs=2, queued=0, running=0,
                recorded_steps=2 * steps, interrupted_steps=0, reserved_steps=0, stored_plan_bytes=len(plan))
        shutil.copytree(frames, output)
    assert not Path(scratch).exists()
    evidence = dict(acceptance=False, transport="HTTPS loopback", build=studio["build"], roots=roots,
                    mode=source.proof["mode"], archive_sha256=source.proof.get("archive_sha256"),
                    plan_sha256=sha256(plan).hexdigest(),
                    result_sha256=reference["result_sha256"],
                    review_only=preview["trace"], no_submission_on_review=True, quota=quota, cleaned=True,
                    elapsed_seconds=round(time.monotonic() - started, 3), **ui)
    record_property(source.proof["mode"] + "_peer_canvas_spatial", json.dumps(evidence, ensure_ascii=False))
    with (output / "peer-studio.json").open("x", encoding="utf-8") as file:
        json.dump(evidence, file, ensure_ascii=False, indent=2)
