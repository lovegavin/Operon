"""Paired HTTPS runs for docs/protocol/{capsule,capsule-run}.md."""

from contextlib import contextmanager, ExitStack
import json
import os
from pathlib import Path
import re
import select
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import monotonic, sleep

import pytest

if __name__ == "__main__":
    tests = Path(__file__).resolve().parent
    sys.path[:0] = [str(tests), str(tests.parent), str(tests.parent / "src")]

from operonsi import analysis
from operonsi.capsules import exchange
from runtime_assets import supply_portable
from test_analysis_exchange_flow import analysis_cli
from test_codex_https_portable_transfer_live import _execute
from test_codex_portable_peer_live import _login
from test_peer_outage_live import _LocalLink
from test_portable_https_spatial import _https, _initialize, _ticket
from test_public_case_matrix import TASKS, _graphs, _hash, _raw, _verify, _write
from test_public_loopback import _collect, _submit, _verify_collected


PLATFORMS = ("linux", "win32")
TRIALS = [(f"{task}-{i}", task) for i in range(1, 4) for task in TASKS]
OUTAGE = ("link-outage", "spatial_domains")
SCHEDULE = [*TRIALS, OUTAGE]
SCOPE = dict(transport="HTTPS loopback", physical_hosts=1, remote_physical_trials=0,
             independent_replays=0, acceptance=False)


def _read(path):
    return json.loads(path.read_bytes())


def _save(path, data):
    with path.open("xb") as stream:
        stream.write(data)
    return _hash(path)


def _baseline(task):
    folder = Path(os.environ["OPERONSI_CASE_" + ("WINDOWS" if sys.platform == "win32" else "LINUX")]) / task
    original = (folder / "record.json").read_bytes()
    ref = json.loads(original)["record"]
    meta = _verify(ref, folder, task, _graphs()[task], _raw(task), folder / (task + ".opgraph"))
    proof = _read(folder / "proof.json")
    assert meta == {k: proof[k] for k in meta}
    assert proof["package"]["platform"] == sys.platform
    archive = folder / exchange.NAME
    return archive, exchange.unpack(archive.read_bytes()), original, ref


@contextmanager
def _connected(tmp, sync, build, serve_port):
    app, me, ca = _initialize(tmp / "root", lambda *_: None, portable=True)
    graphs = _graphs()
    budget = sum(len(graphs[task]["nodes"]) for _, task in SCHEDULE)
    count = len(SCHEDULE)
    with ExitStack() as server, ExitStack() as stack:
        stack.callback(app.call, "logout")
        supply_portable(app, tmp)
        grant = app.call("account", "grant-compute", "alice", ticket=_ticket(app, "account.grant-compute:alice"))
        assert grant["compute_granted"]
        limits = app.call("account", "set-compute-limits", "alice", "--max-plan-bytes", "4194304",
                          "--max-runs", str(count), "--max-running", "1", "--step-budget", str(budget),
                          ticket=_ticket(app, f"account.set-compute-limits:alice:4194304:{count}:1:{budget}"))["limits"]
        public_ca = (app.root / "data/tls/ca.pem").read_bytes().decode("ascii")
        identity = dict(platform=sys.platform, root=me, package=app.proof, ca_sha256=ca, limits=limits, build=build)
        # Only local bootstrap and synchronization use the anonymous pipes. No credentials in the evidence.
        other = sync("bootstrap", dict(root=me, ca=public_ca, password=app.analyst))
        pin = other["root"]
        assert pin != me and re.fullmatch(r"root:[a-f0-9]{32}", pin)
        trust = tmp / "peer.pem"
        peer_ca = _save(trust, other["ca"].encode("ascii"))
        assert peer_ca != ca
        app.env["SSL_CERT_FILE"] = str(trust)
        web = server.enter_context(_https(app, build, receive=True, port=serve_port))
        port = sync("port", web.base_url.port)
        assert type(port) is int and 0 < port < 65536
        link = _LocalLink()
        origin = f"https://127.0.0.1:{port}"
        url = stack.enter_context(link.connect(origin))
        profile = app.call("remote", "add", "--name", "lab", "--channel", "https", "--target", url)
        assert not profile["identity_verified"] and profile["service_address"] == url + "/"
        verified = app.call("remote", "connect", "lab")
        assert verified["identity_verified"] and verified["root_id"] == pin and not verified["logged_in"]
        app.call("logout")
        app.login("alice", app.analyst)
        signed = app.call("remote", "login", "lab", "--username", "alice", "--expected-root-id", pin,
                          "--expected-service-address", url + "/", "--password-stdin", stdin=other.pop("password") + "\n")
        assert signed["compute_granted"] and signed["analysis_submission"] and signed["account"] == "alice"

        @stack.callback
        def revoke():
            ended = app.call("remote", "logout", "lab", "--expected-root-id", pin, "--expected-account", "alice",
                             "--expected-expires-at", signed["expires_at"])
            assert ended["remote_revoked"] and ended["local_removed"]
            assert not app.call("remote", "show", "lab")["accounts"]

        _login(web, "alice", app.analyst)

        @stack.callback
        def logout():
            assert web.post("/api/auth/logout", json={}).raise_for_status().json()["ok"]

        assert not app.call("analysis", "discover")["operators"]
        yield app, web, link, dict(identity, peer=pin, peer_ca_sha256=peer_ca)
        # Keep each HTTPS server up until both remote sessions have been revoked.
        sync("finished", None)
        server.callback(sync, "revoked", None)
    assert not (app.root / "data/root/session.json").exists()


def _cut(web, link, target, run, polls, source, record, sync):
    progress = source / "outgoing" / (run + ".progress")
    request = source / "outgoing" / (run + ".json")
    current = _read(progress)["progress"]
    assert current == polls[-1]["progress"] and 0 < current["completed"] < current["total"]
    saved = _hash(progress), _hash(request)
    errors = []
    start = monotonic()
    link.offline.set()
    try:
        for phase in ("running", "finished"):
            link.dropped.clear()
            reply = web.post("/api/execute", json={"command": "analysis.collect",
                             "args": dict(target, run=run)}).raise_for_status().json()
            assert not reply["ok"] and reply["result"] is None and reply["error"]["code"] == "remote_unreachable"
            assert link.dropped.is_set() and not record.exists()
            assert saved == (_hash(progress), _hash(request))
            errors.append(dict(phase=phase, code=reply["error"]["code"]))
            if phase == "running":
                assert sync("offline", run) is None
                assert sync("executed", None) == run
    finally:
        link.offline.clear()
    return dict(disconnected_after_poll=len(polls), errors=errors, progress_sha256=saved[0],
                outage_ms=round((monotonic() - start) * 1000))


def _send(app, web, link, identity, sync, folder, case, task, baseline):
    archive, plan, original, ref = baseline
    cap, pin = ref["capsule_id"], identity["peer"]
    target = dict(target="lab", expected_root_id=pin, expected_account="alice")
    selected = dict(name="lab", root_id=pin, account="alice")
    request_id = sys.platform + "-" + case
    receipt, polls, start = _submit(web, selected, target, ref, request_id, identity["limits"], plan,
                                    disconnect=case == OUTAGE[0])
    run = receipt["run_id"]
    source, = (app.root / "data/analysis").iterdir()
    record = source / "capsules" / cap / "runs" / (run + ".json")
    outage = None
    if case == OUTAGE[0]:
        outage = _cut(web, link, target, run, polls, source, record, sync)
        _collect(web, target, run, cap, selected, ref["steps"], start, polls)
        assert len(polls) == outage["disconnected_after_poll"] + 1
    assert not (source / "outgoing" / (run + ".progress")).exists()
    before = _hash(record)
    repeated = _execute(web, "analysis.collect", **target, run=run)
    assert repeated == dict(receipt, collected=True, state="succeeded") and _hash(record) == before
    raw = (source / "outgoing" / (run + ".json")).read_bytes()
    binding = json.loads(raw)["request"]["target"]["binding"]
    out = folder / "sent" / case
    proof = _verify_collected(web, app, selected, binding, ref, original, receipt, plan, out)
    assert _save(out / "request.json", raw) == proof["request_sha256"]
    key = analysis._digest([source.name, request_id])
    claim = (source / "requests" / key / "claim.json").read_bytes()
    stamp = (source / "queue" / (run + ".submitted")).read_bytes()
    assert plan == exchange.unpack(archive.read_bytes()) and original == (archive.parent / "record.json").read_bytes()
    row = dict(case=case, task=task, request_id=request_id, receipt=receipt, polls=polls, outage=outage,
               baseline=ref["run_id"], run=run, revision=ref["revision"], repeat_collection=repeated,
               workspace=source.name, claim_sha256=_save(out / "claim.json", claim),
               stamp_sha256=_save(out / "submitted.json", stamp), **proof)
    _write(out / "receipt.json", row)
    return run


def _receive(app, identity, sync, folder, case, task, baseline):
    _, plan, _, ref = baseline
    cap = ref["capsule_id"]
    cut = case == OUTAGE[0]
    run = sync("offline" if cut else "delivered", None)
    assert re.fullmatch(r"run_[a-f0-9]{32}", run)
    incoming = app.root / "data/incoming"
    job, = incoming.glob(f"*/jobs/{run}")
    inbox = job.parent.parent
    assert re.fullmatch(r"[a-f0-9]{64}", inbox.name)
    claim = job / "claim.json"
    request = job / "request.json"
    capsule = inbox / "capsules" / cap
    record = capsule / "runs" / (run + ".json")
    target = dict(root_id=identity["root"], account="alice", binding=inbox.name)
    body = dict(request=dict(target=target, run_id=run, capsule_id=cap, retain_forms=True), retain_forms=True)
    assert _read(request) == dict(body, sha256=analysis._digest(body))
    # On Windows a running lease temporarily owns a short path next to the inbox.
    expected = {inbox}
    if cut and os.name == "nt":
        lease = inbox / "cache" / run / analysis._digest(body["request"])
        expected.add(analysis._runtime_cache(lease))
    assert set(incoming.iterdir()) == expected
    assert _read(claim) == {"action": "execute"}
    claimed = claim.stat().st_mtime_ns
    if cut:
        assert not record.exists()
        deadline = monotonic() + 150
        while not record.exists():
            assert monotonic() < deadline
            sleep(.1)
    raw = record.read_bytes()
    assert plan == (capsule / "plan.json").read_bytes()
    graph, _, ops = analysis.Workspace._verify_plan(cap, json.loads(plan), history=True)
    result = analysis.Workspace._verify_record(cap, run, graph, ops, json.loads(raw))
    assert result == dict(ref, run_id=run)
    if cut:
        assert sync("executed", run) is None
        assert sync("delivered", None) == run
    assert claim.stat().st_mtime_ns == claimed and record.read_bytes() == raw
    assert not (inbox / "cache" / run).exists()
    assert set(incoming.iterdir()) == {inbox}
    out = folder / "received" / case
    out.mkdir()
    row = dict(case=case, task=task, run=run, root=identity["root"], binding=inbox.name,
               capsule=cap, steps=len(result["steps"]), file_sha256=result["file_sha256"],
               record_sha256=_save(out / "record.json", raw), plan_sha256=_hash(capsule / "plan.json"),
               request_sha256=_save(out / "request.json", request.read_bytes()),
               claim_sha256=_save(out / "claim.json", claim.read_bytes()), finished_while_disconnected=cut)
    _write(out / "execution.json", row)
    return run


def _endpoint(output, sync, *, serve_port=0, channel=None):
    folder = output / sys.platform
    folder.mkdir()
    for subdir in ("sent", "received"):
        (folder / subdir).mkdir()
    build = int(os.environ["OPERONSI_TEST_CANVAS_BUILD"])
    sent, received = [], []
    baselines = {task: _baseline(task) for task in TASKS}
    with TemporaryDirectory(prefix="ox-") as tmp, _connected(Path(tmp), sync, build, serve_port) as endpoint:
        app, web, link, identity = endpoint
        for archive, plan, _, ref in baselines.values():
            args = ("--capsule-file", str(archive))
            preview = analysis_cli(app, "inspect-capsule", *args)
            assert preview["capsule_id"] == ref["capsule_id"] and preview["revision"] == ref["revision"]
            analysis_cli(app, "import-capsule", *args, "--capsule", ref["capsule_id"])
        assert not list((app.root / "data/incoming").glob("*/jobs/*"))
        assert not any(c["runs"] for c in _execute(web, "analysis.list")["capsules"])
        sync("ready", None)
        for case, task in SCHEDULE:
            for source in PLATFORMS:
                if source == sys.platform:
                    run = _send(app, web, link, identity, sync, folder, case, task, baselines[task])
                    assert sync("delivered", run) is None
                    sent.append(run)
                else:
                    run = _receive(app, identity, sync, folder, case, task, baselines[task])
                    received.append(run)
                assert sync("verified", run) == run
        inbox, = (app.root / "data/incoming").iterdir()
        workspace, = (app.root / "data/analysis").iterdir()
        assert sorted(p.name for p in (inbox / "jobs").iterdir()) == sorted(received)
        assert sorted(p.stem for p in inbox.glob("capsules/*/runs/*.json")) == sorted(received)
        assert sorted(p.stem for p in workspace.glob("outgoing/*.json")) == sorted(sent)
        assert sorted(r for c in _execute(web, "analysis.list")["capsules"] for r in c["runs"]) == sorted(sent)
        assert not list((inbox / "cache").glob("*"))
        assert not list((workspace / "outgoing").glob("*.progress"))
        for task, (_, plan, _, ref) in baselines.items():
            name = ref["capsule_id"]
            assert plan == (workspace / "capsules" / name / "plan.json").read_bytes()
            assert plan == (inbox / "capsules" / name / "plan.json").read_bytes()
            _save(folder / "received" / (task + ".json"), plan)
        usage = app.call("remote", "check", "lab")["quota"]["usage"]
        assert usage == dict(accepted_runs=len(sent), running=0, queued=0, reserved_steps=0, interrupted_steps=0,
                             recorded_steps=identity["limits"]["step_budget"],
                             stored_plan_bytes=sum(len(data[1]) for data in baselines.values()))
        root = app.root
    assert not root.exists()
    _write(folder / "endpoint.json", dict(**identity, **(SCOPE if channel is None else channel),
                                          usage=usage, sent=sent, received=received))


def _pipe(reader, writer):
    def sync(event, value):
        def send():
            writer.write(json.dumps([event, value]).encode("ascii") + b"\n")
            writer.flush()

        if sys.platform == "linux":
            send()
            if not select.select([reader], [], [], 240)[0]:
                raise TimeoutError(f"Windows endpoint timed out at {event}")
        line = reader.readline(8192)
        if not line or not line.endswith(b"\n"):
            raise RuntimeError(f"Partner stopped at {event}")
        kind, reply = json.loads(line)
        if kind != event:
            raise RuntimeError(f"Unexpected synchronization event at {event}")
        if sys.platform == "win32":
            send()
        return reply

    return sync


def _native_path(path):
    return subprocess.check_output(["wslpath", "-w", str(path)], text=True).strip()


def _exercise(folder):
    assert sys.platform == "linux"
    script = Path(__file__).resolve()
    if checkout := os.getenv("OPERONSI_CROSS_WINDOWS_CHECKOUT"):
        script = Path(checkout) / "tests" / script.name
        assert _hash(script) == _hash(Path(__file__))
    config = {key: _native_path(os.environ[key]) for key in (
        "OPERONSI_CASE_WINDOWS", "OPERONSI_PUBLIC_INPUTS", "OPERONSI_SPATIAL_INPUTS")}
    config.update(OPERONSI_TEST_CANVAS_BUILD=os.environ["OPERONSI_TEST_CANVAS_BUILD"],
                  OPERONSI_TEST_INITIATOR_ARCHIVE=_native_path(os.environ["OPERONSI_CROSS_WINDOWS_ARCHIVE"]),
                  OPERONSI_TEST_INITIATOR_SHA256=os.environ["OPERONSI_CROSS_WINDOWS_SHA256"],
                  OPERONSI_TEST_SUMS_SHA256=os.environ["OPERONSI_CROSS_WINDOWS_SUMS_SHA256"])
    folder.mkdir()
    cmd = [os.environ["OPERONSI_TEST_WINDOWS_PYTHON"], "-I", "-B", "-X", "utf8", _native_path(script)]
    with subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, bufsize=0) as native:
        try:
            native.stdin.write(json.dumps([_native_path(folder), config]).encode("ascii") + b"\n")
            _endpoint(folder, _pipe(native.stdout, native.stdin))
        finally:
            native.stdin.close()
            try:
                native.wait(timeout=65)
            except subprocess.TimeoutExpired:
                native.terminate()
                native.wait(timeout=10)
                raise
        assert native.returncode == 0


@pytest.mark.skipif(not os.getenv("OPERONSI_CROSS_OUT"), reason="Needs Windows and WSL packaged roots")
def test_cross_system_delegations(record_property):
    folder = Path(os.environ["OPERONSI_CROSS_OUT"])
    _exercise(folder)
    for platform in PLATFORMS:
        record_property(platform, json.dumps(_read(folder / platform / "endpoint.json")))


if __name__ == "__main__":
    assert sys.platform == "win32" and __debug__
    destination, config = json.loads(sys.stdin.buffer.readline())
    for key in list(os.environ):
        if key.startswith("OPERONSI_"):
            del os.environ[key]
    os.environ.update(config)
    _endpoint(Path(destination), _pipe(sys.stdin.buffer, sys.stdout.buffer))
