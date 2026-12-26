"""Direct Windows CLI to WSL HTTPS round trip for docs/protocol/capsule-run.md."""

from contextlib import redirect_stderr, redirect_stdout
import hashlib
import io
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time

import pytest


def _digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _windows_sender(root, origin, pin, ca, password):
    from operon.accounts import Accounts
    from operon.analysis import Workspace
    from operon.entry import main
    from operon.root_state import root_fingerprint

    assert sys.platform == "win32" and not root.drive.startswith("\\\\")
    trust = root / "peer-ca.pem"
    trust.write_text(ca, encoding="ascii")
    os.environ["SSL_CERT_FILE"] = str(trust)
    accounts = Accounts(root / "data", root / "secrets")
    owner = accounts.create("owner", "owner")["password"]
    analyst = accounts.create("alice", "agent")["password"]

    def cli(*args, stdin=None):
        out, err = io.StringIO(), io.StringIO()
        sys.stdin = io.StringIO(stdin or "")
        with redirect_stdout(out), redirect_stderr(err):
            code = main(["--root", str(root), "--json", *args])
        assert code == 0, (args[:2], code)
        assert not any(secret in out.getvalue() + err.getvalue() for secret in (owner, analyst, password, "rses1_"))
        return json.loads(out.getvalue())

    cli("login", "--user", "owner", "--password-stdin", stdin=owner + "\n")
    cli("remote", "add", "--name", "lab", "--channel", "https", "--target", origin)
    connected = cli("remote", "connect", "lab")
    local_pin = root_fingerprint(root)
    assert local_pin and connected["identity_verified"] and connected["root_id"] == pin != local_pin
    assert cli("logout")["logged_out"]

    user = cli("login", "--user", "alice", "--password-stdin", stdin=analyst + "\n")
    assert (user["username"], user["role"]) == ("alice", "agent")
    signed = cli("remote", "login", "lab", "--username", "worker", "--expected-root-id", pin,
                 "--expected-service-address", origin + "/", "--password-stdin", stdin=password + "\n")
    identity = ("--expected-root-id", pin, "--expected-account", "worker")
    target = ("--target", "lab", *identity)
    try:
        assert signed["analysis_submission"] and signed["account"] == "worker"
        graph = cli("analysis", "discover")["example"]["graph"]
        revision = cli("analysis", "save", "--graph-stdin", stdin=json.dumps(graph))["revision"]
        capsule = cli("analysis", "build", "--revision", revision, "--csv-stdin",
                      stdin="group,value\n北,3\n南,9\n北,5\n")["capsule_id"]
        alice, = accounts.list(only="alice")
        workspace = Workspace(root / "data", alice).base
        plan = workspace / "capsules" / capsule / "plan.json"
        original = _digest(plan)
        review = cli("analysis", "review", "--capsule", capsule, *target)
        assert review["target"] == dict(name="lab", root_id=pin, account="worker")
        assert review["analysis_submission"] and not review["sent"] and review["cost"] == 0
        assert review["revision"] == revision and review["steps"] == 3
        submit = ("analysis", "delegate", "--capsule", capsule, *target,
                  "--confirmation", review["confirmation"], "--request-id", "windows-direct")
        first = cli(*submit)
        run = first["run_id"]
        assert first == dict(target=review["target"], capsule_id=capsule, run_id=run, state="queued")
        assert cli("analysis", "list")["capsules"][0]["runs"] == []
        deadline = time.monotonic() + 45
        while not (done := cli("analysis", "collect", "--run", run, *target))["collected"]:
            assert done["state"] in ("queued", "started") and time.monotonic() < deadline
            time.sleep(.2)
        assert done == dict(first, state="succeeded", collected=True)
        assert cli(*submit) == dict(first, state="succeeded")
        assert cli("analysis", "list")["capsules"][0]["runs"] == [run]
        usage = cli("remote", "check", "lab")["quota"]["usage"]
    finally:
        closed = cli("remote", "logout", "lab", *identity, "--expected-expires-at", signed["expires_at"])
        assert closed["remote_revoked"] and closed["local_removed"]
        assert not list((root / "secrets/remote-sessions").glob("*.json"))

    ids = ("--capsule", capsule, "--run", run)
    result = cli("analysis", "result", *ids)
    record = plan.parent / "runs" / (run + ".json")
    assert json.loads(record.read_bytes())["record"] == result
    assert result["status"] == "succeeded" and result["revision"] == revision
    assert [(row["group"], row["mean"]) for row in result["steps"][0]["outputs"]["groups"]] == [("北", 4), ("南", 9)]
    folder = root / "导出"
    bundle = cli("analysis", "export", *ids, "--output-dir", str(folder))
    assert bundle["result_sha256"] == result["result_sha256"] and _digest(plan) == original
    digests = {name: _digest(folder / name) for name in ("chart.svg", "report.txt")}
    assert digests == {name: item["sha256"] for name, item in bundle["files"].items()}
    assert not (folder / "groups.json").exists() and bundle["groups_source"] == "grouped.groups"
    for name, field in (("chart.svg", "chart"), ("report.txt", "report")):
        assert (folder / name).read_bytes() == result["result"][field].encode("utf-8")
    assert cli("logout")["logged_out"] and not (root / "data/root/session.json").exists()
    return dict(sender=sys.platform, sender_root=local_pin, role=user["role"],
                revision=revision, capsule_id=capsule, run_id=run,
                plan_sha256=original, record_sha256=_digest(record), result_sha256=result["result_sha256"],
                request_sha256=_digest(workspace / "outgoing" / (run + ".json")), usage=usage, exports=digests)


@pytest.mark.skipif(not os.getenv("OPERON_TEST_WINDOWS_PYTHON"), reason="opt-in Windows CLI from WSL")
def test_windows_delegates_to_linux_over_direct_https(tmp_path, record_property):
    from operon.accounts import Accounts
    from operon.analysis import _encode
    from operon.analysis_delegation import compute_usage
    from operon.root_maintenance import tls_rotate
    from operon.root_remote import RemoteAdapter
    from operon.serve import create_gateway
    from test_studio_analysis_live import _serve_studio

    assert sys.platform == "linux"
    data = tmp_path / "data"
    accounts = Accounts(data, tmp_path / "secrets")
    accounts.create("chief", "owner")
    password = accounts.create("worker", "agent")["password"]
    pin = RemoteAdapter(tmp_path, data).local_root_id()
    accounts.set_compute_grant("worker", pin, actor="chief", granted=True)
    binding = accounts.compute_binding("worker", pin)
    limits = dict(max_plan_bytes=4194304, max_runs=1, max_running=1, step_budget=3)
    accounts.set_compute_limits("worker", pin, actor="chief", binding=binding, limits=limits)
    tls_rotate(data)
    tls = data / "tls"
    app = create_gateway(tmp_path, accept_capsules=True)
    methods, sent = [], []

    @app.middleware("http")
    async def observe(request, call_next):
        assert request.method == "POST" and request.url.scheme == "https"
        assert request.url.path in ("/api/compute/access", "/api/compute/run")
        body = await request.json()
        methods.append(body["method"])
        if "plan" in body:
            assert body["method"] == "submit"
            sent.append(hashlib.sha256(_encode(body["plan"])).hexdigest())
        return await call_next(request)

    script = subprocess.check_output(["wslpath", "-w", str(Path(__file__).resolve())], text=True).strip()
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        with _serve_studio(app, sock, ssl_certfile=str(tls / "server.pem"),
                           ssl_keyfile=str(tls / "server.key"), proxy_headers=False):
            payload = dict(origin=f"https://127.0.0.1:{sock.getsockname()[1]}", pin=pin,
                           ca=(tls / "ca.pem").read_text(), password=password)
            cmd = [os.environ["OPERON_TEST_WINDOWS_PYTHON"], "-I", "-B", "-X", "utf8", script]
            proc = subprocess.run(cmd, input=json.dumps(payload), capture_output=True, encoding="utf-8", timeout=120)
            assert proc.returncode == 0, proc.stderr
            proof = json.loads(proc.stdout)

    assert proof["sender"] == "win32" and proof["role"] == "agent"
    assert methods.count("submit") == 1 and sent == [proof["plan_sha256"]]
    assert methods.index("submit") < methods.index("fetch") and "status" in methods[methods.index("fetch") + 1:]
    assert methods[-1] == "auth.logout"
    incoming = data / "incoming" / binding
    job, = (incoming / "jobs").iterdir()
    capsule, = (incoming / "capsules").iterdir()
    record, = (capsule / "runs").glob("*.json")
    assert job.name == record.stem == proof["run_id"] and capsule.name == proof["capsule_id"]
    received = dict(request_sha256=_digest(job / "request.json"), plan_sha256=_digest(capsule / "plan.json"),
                    record_sha256=_digest(record))
    assert received == {name: proof[name] for name in received}
    assert not list((incoming / "cache").glob("*")) and not (data / "analysis").exists()
    assert not any(p.is_file() for p in (data / "workspaces").rglob("*"))
    assert compute_usage(accounts, pin, "worker")["usage"] == proof["usage"] == dict(
        accepted_runs=1, recorded_steps=3, running=0, queued=0, interrupted_steps=0, reserved_steps=0,
        stored_plan_bytes=(capsule / "plan.json").stat().st_size)
    sessions = json.loads((data / "remote_sessions.json").read_bytes())["sessions"].values()
    assert len(sessions) == sum(bool(s["revoked_at"]) for s in sessions) == 1
    record_property("windows_transfer", json.dumps(dict(
        **proof, receiver=sys.platform, root=pin, transport="direct loopback HTTPS", methods=methods,
        revoked=True, received=received, wire_plan_sha256=sent, state="succeeded")))


if __name__ == "__main__":
    for key in list(os.environ):
        if key.startswith(("OPERON_", "SSH_")) or key.endswith("_PROXY"):
            del os.environ[key]
    tests = Path(__file__).resolve().parent
    sys.path.insert(0, str(tests.parent))
    with tempfile.TemporaryDirectory(prefix="operon-direct-") as directory:
        print(json.dumps(_windows_sender(Path(directory), **json.load(sys.stdin))))
