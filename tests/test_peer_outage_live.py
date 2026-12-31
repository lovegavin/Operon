"""Exercise loss of the link between two temporary roots under docs/protocol/capsule-run.md."""

from contextlib import contextmanager
import json
import os
from pathlib import Path
from select import select
import socket
from socketserver import BaseRequestHandler, ThreadingTCPServer
import sys
from threading import Event, Thread
from time import monotonic, sleep
from urllib.parse import urlsplit

import pytest

from operonsi import analysis
from operonsi.capsules import exchange
from test_analysis_exchange_flow import analysis_cli
from test_codex_https_portable_transfer_live import _execute
from test_portable_https_spatial import _pair
from test_public_case_matrix import _graphs, _hash, _raw, _verify, _write
from test_public_loopback import _collect, _submit, _verify_delivery


class _LocalLink:
    def __init__(self):
        self.offline = Event()
        self.dropped = Event()

    @contextmanager
    def connect(self, url):
        peer = urlsplit(url)
        assert peer.scheme == "https" and peer.hostname == "127.0.0.1" and peer.port
        offline, dropped = self.offline, self.dropped

        class Link(BaseRequestHandler):
            def handle(self):
                # TLS terminates at the test roots. Never inspect the stream.
                if offline.is_set():
                    dropped.set()
                    return
                try:
                    with socket.create_connection(("127.0.0.1", peer.port), timeout=20) as dest:
                        self.request.settimeout(20)
                        endpoints = {dest: self.request, self.request: dest}
                        while not offline.is_set():
                            readable, _, _ = select(list(endpoints), [], [], .1)
                            for entry in readable:
                                data = entry.recv(65536)
                                if not data:
                                    return
                                endpoints[entry].sendall(data)
                except ConnectionError:
                    return

        with ThreadingTCPServer(("127.0.0.1", 0), Link) as local:
            thread = Thread(target=local.serve_forever, daemon=True)
            thread.start()
            try:
                yield f"https://127.0.0.1:{local.server_address[1]}"
            finally:
                offline.set()
                local.shutdown()
                thread.join(timeout=5)
                assert not thread.is_alive()


@pytest.mark.skipif(not os.getenv("OPERONSI_OUTAGE_OUT"), reason="Requires two packaged roots and a public run")
def test_interrupted_peer_link_retains_progress_until_collection(tmp_path, record_property):
    output = Path(os.environ["OPERONSI_OUTAGE_OUT"])
    task = "spatial_domains"
    root = Path(os.environ["OPERONSI_CASE_" + ("WINDOWS" if sys.platform == "win32" else "LINUX")]) / task
    original = (root / "record.json").read_bytes()
    ref = json.loads(original)["record"]
    meta = _verify(ref, root, task, _graphs()[task], _raw(task), root / (task + ".opgraph"))
    archive = root / exchange.NAME
    plan = exchange.unpack(archive.read_bytes())
    cap, steps = meta["capsule"], ref["steps"]
    build = int(os.environ["OPERONSI_TEST_CANVAS_BUILD"])
    link = _LocalLink()
    with _pair(tmp_path, build, record_property, steps=len(steps), runs=1, link=link.connect) as pair:
        source, peer, web, roots, limits = pair
        pin = roots["peer"]
        selected = dict(root_id=pin, account="alice", name="lab")
        target = dict(target="lab", expected_root_id=pin, expected_account="alice")
        args = ("--capsule-file", str(archive))
        preview = analysis_cli(source, "inspect-capsule", *args)
        assert preview["capsule_id"] == cap and preview["revision"] == ref["revision"]
        analysis_cli(source, "import-capsule", *args, "--capsule", cap)
        receipt, polls, start = _submit(web, selected, target, ref, "peer-link", limits, plan, disconnect=True)
        run = receipt["run_id"]
        a, = (source.root / "data/analysis").iterdir()
        incoming = peer.root / "data/incoming"
        job, = incoming.glob(f"*/jobs/{run}")
        b = job.parent.parent
        expected = {b}
        if os.name == "nt":
            request_data = json.loads((job / "request.json").read_bytes())["request"]
            assert request_data["run_id"] == run and request_data["target"]["binding"] == b.name
            lease = b / "cache" / run / analysis._digest(request_data)
            expected.add(analysis._runtime_cache(lease))
        assert set(incoming.iterdir()) == expected
        claim = job / "claim.json"
        claimed = claim.stat().st_mtime_ns
        request = a / "outgoing" / (run + ".json")
        snapshot = a / "outgoing" / (run + ".progress")
        record = Path("capsules") / cap / "runs" / (run + ".json")
        saved = {f: _hash(f) for f in (request, snapshot, claim)}
        progress = json.loads(snapshot.read_bytes())["progress"]
        assert polls[-1]["progress"] == progress and 0 < progress["completed"] < len(steps)
        assert not (b / record).exists()
        errors = []
        cut = monotonic()
        split = len(polls)
        link.offline.set()
        try:
            for phase in ("running", "finished"):
                link.dropped.clear()
                reply = web.post("/api/execute", json={"command": "analysis.collect",
                                 "args": dict(target, run=run)}).raise_for_status().json()
                assert not reply["ok"] and reply["result"] is None and reply["error"]["code"] == "remote_unreachable"
                assert link.dropped.is_set() and not (a / record).exists()
                assert all(_hash(f) == value for f, value in saved.items())
                errors.append(dict(phase=phase, code=reply["error"]["code"], ms=round(1000 * (monotonic() - cut))))
                if phase == "running":
                    while not (b / record).exists():
                        assert monotonic() - start < 150
                        sleep(.1)
                    completed = json.loads((b / record).read_bytes())["record"]
                    assert completed["run_id"] == run and completed["status"] == "succeeded"
        finally:
            link.offline.clear()
        duration = round(1000 * (monotonic() - cut))
        _collect(web, target, run, cap, selected, steps, start, polls)
        assert len(polls) == split + 1 and polls[-1]["collected"] and not snapshot.exists()
        assert not (b / "cache" / run).exists()
        assert set(incoming.iterdir()) == {b}
        digest = _hash(a / record)
        again = _execute(web, "analysis.collect", **target, run=run)
        assert again == {k: v for k, v in polls[-1].items() if k != "elapsed_ms"}
        assert not snapshot.exists() and _hash(a / record) == _hash(b / record) == digest
        assert _hash(request) == saved[request] and _hash(claim) == saved[claim] and claim.stat().st_mtime_ns == claimed
        assert list((b / "jobs").iterdir()) == [job] and list((a / "outgoing").glob("*.json")) == [request]
        usage = source.call("remote", "check", "lab")["quota"]["usage"]
        assert usage["accepted_runs"] == 1 and usage["recorded_steps"] == len(steps)
        assert not any(usage[k] for k in ("queued", "running", "reserved_steps", "interrupted_steps"))
        proof = _verify_delivery(web, source, peer, selected, ref, original, receipt, plan, output)
        assert _hash(archive) == meta["capsule_file_sha256"] and (root / "record.json").read_bytes() == original
    results = dict(transport="HTTPS loopback", platform=sys.platform, package=source.proof, roots=roots,
                   physical_hosts=1, remote_physical_trials=0, independent_replays=0, acceptance=False,
                   run=run, baseline=ref["run_id"], receipt=receipt, polls=polls, usage=usage, steps=len(steps),
                   disconnected_after_poll=split, outage_ms=duration, errors=errors, result_while_offline=True,
                   progress_sha256=saved[snapshot], claim_sha256=saved[claim], repeat_collection=again, **proof)
    _write(output / "outage.json", results)
    record_property("peer_outage", json.dumps(results))
