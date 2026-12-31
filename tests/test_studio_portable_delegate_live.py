"""Opt-in local Studio and dedicated HTTPS receiver using two installed packages."""

import hashlib
import json
import os
import re

import pytest

from operonsi.root_state import root_fingerprint
from test_codex_portable_peer_live import (BUNDLE, HOST, SHA, _browser, _incoming_proof,
                                          _installed_https, _verify_downloads)


@pytest.mark.skipif(not (HOST and BUNDLE and SHA and os.getenv("OPERONSI_TEST_SSH_BROWSER") and
                         os.getenv("OPERONSI_TEST_INITIATOR_ARCHIVE")),
                    reason="Dedicated peer, portable builds and browser required")
def test_studio_portable_delegate(tmp_path, request, record_property):
    browser = os.environ["OPERONSI_TEST_SSH_BROWSER"]
    with _installed_https(tmp_path, record_property, request, receive=True) as (source, peer, ticket, pin, _):
        assert not peer.cli("analysis", "discover")["operators"]
        assert peer.cli("account", "grant-compute", "worker",
                        ticket=ticket("account.grant-compute:worker"))["compute_granted"]
        limits = peer.cli("account", "set-compute-limits", "worker", "--max-plan-bytes", "4194304",
                          "--max-runs", "1", "--max-running", "1", "--step-budget", "3",
                          ticket=ticket("account.set-compute-limits:worker:4194304:1:1:3"))["limits"]
        root = root_fingerprint(source.root)
        assert root and root != pin
        local = f"Current workspace · {root} · alice"
        with source.serve() as web, _browser(web, tmp_path, browser) as studio:
            declined = studio("delegate-review", password=source.analyst, executor=pin)
            cap = declined["capsule"]
            assert declined == {"local": local, "capsule": cap, "run": ""}
            plan, = (source.root / "data/analysis").glob(f"*/capsules/{cap}/plan.json")
            digest = hashlib.sha256(plan.read_bytes()).hexdigest()
            outgoing = plan.parents[2] / "outgoing"
            assert not list(outgoing.glob("*.json"))
            peer.shell("test ! -e OperonSI/workspace/data/incoming", label="no delegation before confirmation")

            receipt = studio("delegate-send", capsule=cap, executor=pin)
            run = receipt["run"]
            assert re.fullmatch("run_[0-9a-f]{32}", run)
            assert receipt == {"local": local, "capsule": cap, "run": run}
            assert source.call("analysis", "list")["capsules"][0]["runs"] == []
            selected = studio("delegate-collect", capsule=cap, run=run, local=local)
            ids = ("--capsule", cap, "--run", run)
            result = source.call("analysis", "result", *ids)
            bundle = source.call("analysis", "export", *ids)
            assert result["status"] == "succeeded" and result["run_id"] == bundle["run_id"] == run
            assert result["capsule_id"] == bundle["capsule_id"] == cap
            assert result["result_sha256"] == bundle["result_sha256"]
            verified = _verify_downloads(studio, tmp_path, selected, cap, run, bundle)

        access = source.call("remote", "check", "lab")
        assert not access["analysis_submission"] and access["cost"] == 0 and access["quota"]["limits"] == limits
        usage = access["quota"]["usage"]
        assert usage["accepted_runs"] == 1 and usage["recorded_steps"] == 3
        assert usage["stored_plan_bytes"] == plan.stat().st_size
        assert hashlib.sha256(plan.read_bytes()).hexdigest() == digest
        assert source.call("analysis", "list")["capsules"][0]["runs"] == [run]
        record = plan.parent / "runs" / (run + ".json")
        assert json.loads(record.read_bytes())["record"] == result
        proof = _incoming_proof(peer)
        assert proof == dict(root_id=pin, account="worker", capsule_id=cap, run_id=run, plan_sha256=digest,
                             request_sha256=hashlib.sha256((outgoing / (run + ".json")).read_bytes()).hexdigest(),
                             record_sha256=hashlib.sha256(record.read_bytes()).hexdigest())
    record_property("studio_installed_delegation", json.dumps({
        **proof, "source": root, "platform": source.proof["platform"], "transport": "HTTPS via SSH loopback",
        "actor": "alice", "picker": "verified HTTPS", "before_confirmation": {"outgoing": 0, "incoming": 0}, "local_before_collection": 0,
        "quota": access["quota"], "cost": access["cost"], "result_sha256": result["result_sha256"],
        "revision": result["revision"], "downloads": verified["files"], "signed_out": verified["signed_out"],
        "peer_operators": 0, "peer_authoring": False, "peer_workspace_files": 0,
    }))
