"""Two installed roots sharing only a frozen plan and its docs/protocol/capsule-run.md records."""

from contextlib import contextmanager
import hashlib
import json
import os
import time

import pytest

from test_analysis_named_outputs import INPUTS, _check_branches, _graph, _json, _verify
from test_cli_output_files import verify_saved
from test_codex_compute_transfer_live import _ask
from test_codex_mcp_live import _codex, native_client
from test_codex_portable_peer_live import BUNDLE, HOST, SHA, _installed_https, _login
from test_codex_sync_recovery_live import _tables


def _execute(web, command, **args):
    reply = web.post("/api/execute", json={"command": command, "args": args}).raise_for_status().json()
    if not reply["ok"]:
        pytest.fail(f"{command} failed with {reply['error']['code']}", pytrace=False)
    return reply["result"]


@contextmanager
def _analyst(source, path):
    scope = "remote.check,analysis.save,analysis.review,analysis.delegate,analysis.collect,analysis.result"
    with source.serve() as web:
        _login(web, "owner", source.owner)
        issued = _execute(web, "mcp-token.issue", account="alice", scope=scope, expires="1d")
        config = issued["mcp_config"]["mcpServers"]["operon"]
        key = dict(key_id=issued["key_id"])
        try:
            web.post("/api/mcp-service", json=key).raise_for_status()
            with _codex(config, path) as (tools, call):
                assert set(tools) == {item.replace(".", "__") for item in scope.split(",")}
                yield call
        finally:
            _execute(web, "mcp-token.revoke", **key)
            assert web.post("/mcp", headers=config["headers"], json={}).status_code == 401
            web.post("/api/auth/logout", json={}).raise_for_status()


def _provision(peer, required):
    # Supply a separately verified file on the executing host. No transfer via the capsule.
    peer.shell("Operon/tables install ../operon_table_library-1.0.1-py3-none-any.whl", label="install tables")
    entry, = peer.cli("analysis", "assets")["files"]
    assert entry["selector"] == required["selector"] and not entry["verified"]
    digest = entry["selector"]["sha256"]
    peer.shell(f"test $(sha256sum ../m49-regions.csv | cut -d' ' -f1) = {digest}; "
               f"Operon/operon --json analysis stage-file --path m49-regions.csv --sha256 {digest} "
               "--csv-stdin < ../m49-regions.csv", label="stage local table")
    peer.cli("analysis", "link", "--sources", _json({digest: "m49-regions.csv"}))
    assert peer.cli("analysis", "assets")["files"][0]["verified"]
    peer.shell("Operon/tables remove", label="remove catalog before execution")
    assert not peer.cli("analysis", "discover")["operators"]
    return digest


def _receive(call, target, run):
    deadline = time.monotonic() + 60
    while True:
        status = _ask(call, "collect", **target, run=run)
        assert status["run_id"] == run
        if status["collected"]:
            return status["state"]
        assert status["state"] in ("queued", "started") and time.monotonic() < deadline
        time.sleep(.2)


@native_client
@pytest.mark.skipif(not (HOST and BUNDLE and SHA and os.getenv("OPERON_TEST_INITIATOR_ARCHIVE")),
                    reason="Dedicated Linux test peer and both portable packages required")
def test_native_client_collects_seven_steps_after_peer_only_asset_repair(tmp_path, request, record_property):
    started = time.monotonic()
    with _installed_https(tmp_path, record_property, request, receive=True) as (source, peer, ticket, pin, _):
        local = source.call
        assert not peer.cli("analysis", "discover")["operators"]
        peer.cli("account", "grant-compute", "worker", ticket=ticket("account.grant-compute:worker"))
        peer.cli("account", "set-compute-limits", "worker", "--max-plan-bytes", "4194304",
                 "--max-runs", "2", "--max-running", "1", "--step-budget", "7",
                 ticket=ticket("account.set-compute-limits:worker:4194304:2:1:7"))
        target = dict(target="lab", expected_root_id=pin, expected_account="worker")
        with _analyst(source, tmp_path / "首次") as call:
            revision = _ask(call, "save", graph=_json(_graph()))["revision"]
            built = local("analysis", "build", "--revision", revision, "--inputs-stdin", stdin=_json(INPUTS))
            cap = built["capsule_id"]
            plan, = (source.root / "data/analysis").glob(f"*/capsules/{cap}/plan.json")
            before = plan.read_bytes()
            required, = local("analysis", "assets", "--capsule", cap)["files"]
            _tables(source, "remove")
            assert not local("analysis", "discover")["operators"]
            selection = dict(capsule=cap, **target)
            review = _ask(call, "review", **selection)
            assert review["analysis_submission"] and not review["sent"] and review["cost"] == 0
            assert review["steps"] == 7 and len(review["inputs"]) == 2 and len(review["operators"]) == 4
            peer.shell("test ! -e Operon/workspace/data/incoming", label="no plan before confirmation")
            first = _ask(call, "delegate", **selection, confirmation=review["confirmation"], request_id="first")
            failed = first["run_id"]
            assert _receive(call, target, failed) == "failed"
            _ask(call, "result", capsule=cap, run=failed, error="environment_failed")
        directory = plan.parent / "runs"
        failure = json.loads((directory / (failed + ".json")).read_bytes())["record"]
        assert failure["steps"] == [] and "result" not in failure
        digest = _provision(peer, required)
        assert not local("analysis", "assets", "--capsule", cap)["files"][0]["verified"]
        with _analyst(source, tmp_path / "重启") as call:
            checked = _ask(call, "review", **selection)
            assert checked["analysis_submission"] and checked["confirmation"] == review["confirmation"]
            approved = dict(**selection, confirmation=checked["confirmation"], request_id="second")
            job = _ask(call, "delegate", **approved)
            run = job["run_id"]
            assert run != failed and _receive(call, target, run) == "succeeded"
            assert _ask(call, "delegate", **approved)["run_id"] == run
            result = _ask(call, "result", capsule=cap, run=run)
            _check_branches(result)
        with source.serve() as web:
            _login(web, "alice", source.analyst)
            assert _execute(web, "analysis.result", capsule=cap, run=run) == result
            bundle = _execute(web, "analysis.export", capsule=cap, run=run, format="json")
            _verify(result, bundle)
            web.post("/api/auth/logout", json={}).raise_for_status()
        dest = tmp_path / "七项结果"
        saved = local("analysis", "export", "--capsule", cap, "--run", run, "--format", "json",
                      "--output-dir", str(dest))
        files = verify_saved(saved, dest, bundle)
        usage = local("remote", "check", "lab")["quota"]["usage"]
        assert usage == dict(accepted_runs=2, queued=0, running=0, recorded_steps=7, interrupted_steps=0,
                             reserved_steps=0, stored_plan_bytes=len(before))
        assert before == plan.read_bytes()
        expected = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in [plan, *directory.glob("*.json")]}
        assert set(expected) == {"plan.json", failed + ".json", run + ".json"}
        proof = peer.shell("cd Operon/workspace/data; test ! -e analysis; "
                           "test -z \"$(find incoming -path '*/cache/*' -print -quit)\"; "
                           "sha256sum incoming/*/capsules/*/plan.json incoming/*/capsules/*/runs/*.json",
                           label="compare frozen plan and both records").stdout.splitlines()
        assert len(proof) == 3 and {line.rsplit("/", 1)[1]: line.split()[0] for line in proof} == expected
    record_property("installed_seven", _json(dict(
        platform=source.proof["platform"], transport="HTTPS via SSH loopback", root=pin, capsule=cap,
        revision=revision, failed_run=failed, missing_asset_steps=len(failure["steps"]), peer_only_asset=digest,
        operators_installed_during_execution=0, steps=[step["id"] for step in result["steps"]],
        outputs=sorted(result["result"]), run=run, hashes=expected, files=files, usage=usage,
        elapsed_seconds=round(time.monotonic() - started, 2), result_sha256=result["result_sha256"])))
