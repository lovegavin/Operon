"""Admission and Studio visibility for docs/protocol/identity.md."""

import io
import json
import socket
import ssl
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import httpx
import pytest
from fastapi.testclient import TestClient

from operonsi import entry, root_removal
from operonsi.accounts import Accounts
from operonsi.lan_identity import ensure_identity
from operonsi.serve import create_gateway
from src.web.v0 import create_app
from test_analysis_queue import local
from test_root_removal import deployed
from test_studio_analysis_live import _serve_studio, live_studio, studio_chrome


@pytest.fixture(autouse=True)
def isolated(monkeypatch):
    for variable in ("OPERONSI_DATA", "OPERONSI_SECRETS", "OPERONSI_SMTP_HOST", "OPERONSI_MAIL_DOMAINS"):
        monkeypatch.delenv(variable, raising=False)


@pytest.fixture
def schedule(monkeypatch, tmp_path):
    state = {"deadline": int(time.time()) + 5 * 86400, "due": False}

    def public_state(root):
        assert root == tmp_path.resolve()
        return dict(state, local_only="must stay private") if state else None

    monkeypatch.setattr(root_removal, "public_state", public_state)
    return state


def bearer(token):
    return {"Authorization": "Bearer " + token}


def rejected(reply):
    assert reply.status_code == 503 and reply.headers["cache-control"] == "no-store"
    assert reply.json()["error"]["code"] == "root_removal_due"
    assert "deadline" not in reply.json()["error"]


def test_real_installation_announcement_and_local_cancellation(deployed):
    folder, clock = deployed
    root = folder / "workspace"
    accounts = Accounts(root / "data", root / "secrets")
    accounts.mint_bootstrap_token()
    first = accounts.bootstrap("owner")
    accounts.change_password("owner", first["password"], "Owner-Test-12345")
    accounts.create("alice", password="Alice-Test-12345")
    with TestClient(create_app(root)) as web:
        def login(username):
            credentials = {"account": username, "password": username.title() + "-Test-12345"}
            return bearer(web.post("/api/auth/login", json=credentials).json()["token"])

        owner, alice = login("owner"), login("alice")
        assert "removal" not in web.get("/api/status", headers=owner).json()
        plan = root_removal.control(folder, "schedule")
        root_removal.scheduler.register.assert_called_once_with(folder, plan)
        root_removal._confirm.assert_called_once()
        deadline = plan["created"] + 60 * 86400
        for principal in (owner, alice):
            response = web.get("/api/status", headers=principal)
            assert response.json()["removal"] == {"deadline": deadline, "due": False}
            assert plan["id"] not in response.text and folder.name not in response.text
            assert "root.uninstall" not in web.get("/api/catalog", headers=principal).text
        call = {"command": "analysis.list", "args": {}}
        clock[0] = deadline - 1
        assert web.post("/api/execute", headers=alice, json=call).json()["ok"]
        clock[0] = deadline
        rejected(web.post("/api/execute", headers=owner, json=call))
        assert web.get("/api/status", headers=alice).json()["removal"] == {"deadline": deadline, "due": True}
        cancelled = root_removal.control(folder, "cancel")
        root_removal.scheduler.unregister.assert_called_once_with(folder, cancelled)
        assert "removal" not in web.get("/api/status", headers=alice).json()
        assert web.post("/api/execute", headers=alice, json=call).json()["ok"]
        (folder / root_removal.PLAN).write_text('{"broken": "local-only"}', encoding="utf-8")
        for response in (web.post("/api/execute", headers=owner, json=call),
                         web.get("/api/status", headers=alice)):
            assert response.status_code == 503 and response.headers["cache-control"] == "no-store"
            assert response.json()["error"]["code"] == "root_removal_unavailable"
            assert folder.name not in response.text and "local-only" not in response.text
        assert web.post("/api/auth/logout", headers=alice).json()["ok"]
    assert root.is_dir() and (folder / root_removal.PLAN).is_file()


def test_deadline_stops_https_and_keeps_service_lock_until_queue_is_empty(deployed, monkeypatch):
    from types import SimpleNamespace
    from operonsi import serve
    from operonsi.analysis_queue import LocalQueue
    from operonsi.capsules import interpreter
    from operonsi.host_service import service_lock
    from operonsi.mcp_service import endpoint_path
    from runtime_assets import install
    from test_analysis_queue import build

    folder, clock = deployed
    root = folder / "workspace"
    users = Accounts(root / "data", root / "secrets")
    users.mint_bootstrap_token()
    owner = users.bootstrap("owner")
    users.change_password("owner", owner["password"], "Owner-Test-12345")
    alice = users.create("alice", password="Alice-Test-12345")["account"]
    install(users.data_root)
    queue = LocalQueue(users, alice)
    capsule = build(queue.workspace)
    plan = root_removal.control(folder, "schedule")
    monkeypatch.setattr("sys.stdin", io.StringIO("Owner-Test-12345\n" * 2))

    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        host, port = sock.getsockname()
    options = SimpleNamespace(root=root, user="owner", password_stdin=True, host=host, port=port,
                              releases=None, open=False)
    entered, release = threading.Event(), threading.Event()
    run = interpreter._run
    controllers = []

    def capture(*args, **kwargs):
        gateway = create_gateway(*args, **kwargs)
        controllers.append(gateway.state.studio_update)
        return gateway

    def pause(*args, **kwargs):
        entered.set()
        assert release.wait(30)
        return run(*args, **kwargs)

    monkeypatch.setattr(serve, "create_gateway", capture)
    monkeypatch.setattr(interpreter, "_run", pause)
    with ThreadPoolExecutor(max_workers=1) as pool:
        service = pool.submit(serve.run_serve, options)
        try:
            timeout = time.monotonic() + 20
            while not endpoint_path(root).exists():
                assert not service.done() and time.monotonic() < timeout
                time.sleep(.05)
            ca = root / "data" / "OperonSI-Trust.cer"
            with httpx.Client(base_url=f"https://{host}:{port}", trust_env=False, timeout=15,
                              verify=ssl.create_default_context(cafile=str(ca))) as web:
                login = web.post("/api/auth/login", json={"account": "alice", "password": "Alice-Test-12345"})
                web.headers.update(bearer(login.json()["token"]))
                assert web.get("/api/status").json()["removal"]["deadline"] == plan["deadline"]

                def submit(request):
                    args = {"capsule": capsule, "request_id": request}
                    reply = web.post("/api/execute", json={"command": "analysis.submit", "args": args})
                    assert reply.json()["ok"], reply.text
                    return reply.json()["result"]["run_id"]

                active = submit("active")
                assert entered.wait(15)
                waiting = submit("waiting")
                assert queue.status(waiting)["state"] == "queued"
            clock[0] = plan["deadline"]
            assert controllers[0].queue_stop.wait(10)
            with service_lock(root) as free:
                assert not free
            assert queue.status(active)["state"] == "started"
            assert not service.done()
        finally:
            clock[0] = plan["deadline"]
            release.set()
        assert service.result(timeout=40) == 0
    with service_lock(root) as free:
        assert free
    assert not endpoint_path(root).exists()
    assert queue.status(active)["state"] == queue.status(waiting)["state"] == "succeeded"
    assert serve.run_serve(options) == 3
    assert not endpoint_path(root).exists()
    assert root_removal.control(folder, "status") == plan


def test_scheduled_and_due_over_https(tmp_path, schedule, monkeypatch, capsys):
    accounts = Accounts(tmp_path / "data", tmp_path / "secrets")
    accounts.mint_bootstrap_token()
    accounts.bootstrap("owner")
    accounts.create("alice", password="Alice-Test-12345")
    api = bearer(accounts.issue_api_key("alice", scope="root.status")["key"])
    limited = bearer(accounts.issue_api_key("alice", scope="analysis.list")["key"])
    mcp = bearer(accounts.issue_mcp_key("alice", scope="analysis.list")["key"])
    request = {"command": "analysis.list", "args": {}}
    rpc = {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
           "params": {"name": "analysis__list", "arguments": {}}}
    mcp.update(Accept="application/json, text/event-stream")
    cert, key, ca = ensure_identity(tmp_path, ["127.0.0.1"])
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        url = f"https://127.0.0.1:{listener.getsockname()[1]}"
        gateway = create_gateway(tmp_path, allow_configured_mcp=True, advertised_endpoint=url + "/mcp")
        verify = ssl.create_default_context(cafile=str(ca))
        with _serve_studio(gateway, listener, ssl_certfile=cert, ssl_keyfile=key), \
                httpx.Client(base_url=url, verify=verify, trust_env=False, timeout=15) as web:
            assert "removal" not in web.get("/api/status").json()
            assert web.get("/api/status", headers=bearer("unavailable")).status_code == 401
            assert web.get("/api/status", headers=limited).status_code == 403
            reply = web.get("/api/status", headers=api)
            assert reply.json()["removal"] == schedule
            assert reply.headers["cache-control"] == "no-store"
            login = {"account": "alice", "password": "Alice-Test-12345"}
            token = web.post("/api/auth/login", json=login).json()["token"]
            session = bearer(token)
            cli = ["--url", url, "--ca-file", str(ca), "--session-stdin"]
            monkeypatch.setattr("sys.stdin", io.StringIO((token + "\n") * 3))
            assert entry.main(cli + ["status"]) == 0
            assert json.loads(capsys.readouterr().out)["removal"] == schedule
            assert web.post("/api/execute", json=request, headers=limited).json()["ok"]
            tools = web.post("/mcp", json=rpc, headers=mcp)
            assert tools.status_code == 200 and '"isError":false' in tools.text, tools.text
            schedule.update(due=True, deadline=int(time.time()))
            assert entry.main(cli + ["analysis", "list"]) != 0
            assert json.loads(capsys.readouterr().err)["error"]["code"] == "root_removal_due"
            assert entry.main(cli + ["status"]) == 0
            assert json.loads(capsys.readouterr().out)["removal"] == schedule
            for headers in (session, limited):
                rejected(web.post("/api/execute", json=request, headers=headers))
            rejected(web.post("/mcp", json=rpc, headers=mcp))
            rejected(web.post("/api/auth/login", json=login))
            rejected(web.post("/api/workspace/upload", headers=session, content=b"data",
                              params={"directory": "~/data/", "name": "new.txt"}))
            rejected(web.get("/api/workspace/download", headers=session))
            rejected(web.post("/api/studio/update/install", headers=session, json={}))
            rejected(web.get("/downloads/runtime.zip"))
            assert web.get("/api/tasks", headers=session).status_code == 200
            assert web.get("/api/receipts", headers=session).status_code == 200
            assert "removal" not in web.get("/api/status").json()
            assert web.post("/api/auth/logout", headers=session).json()["ok"]
            assert web.get("/api/status", headers=session).status_code == 401
            schedule.clear()
            assert "removal" not in web.get("/api/status", headers=api).json()
            assert web.post("/api/execute", json=request, headers=limited).json()["ok"]
            assert not (accounts.workspace_directory(accounts.data_root, "alice") / "data/new.txt").exists()


def test_admitted_call_completes_without_a_second_check(tmp_path, schedule, monkeypatch):
    gateway = create_gateway(tmp_path, allow_configured_mcp=True)
    accounts = Accounts(tmp_path / "data", tmp_path / "secrets")
    accounts.create("alice", password="Alice-Test-12345")
    arrived, release = threading.Event(), threading.Event()
    reads = []

    def admitted(root):
        before = dict(schedule)
        reads.append(root)
        if len(reads) == 1:
            arrived.set()
            assert release.wait(10)
        return before

    monkeypatch.setattr(root_removal, "public_state", admitted)
    with TestClient(gateway) as web, ThreadPoolExecutor(max_workers=1) as pool:
        pending = pool.submit(web.post, "/api/auth/login", json={"account": "alice", "password": "Alice-Test-12345"})
        try:
            assert arrived.wait(10)
            schedule.update(due=True)
            rejected(web.post("/api/auth/login", json={}))
        finally:
            release.set()
        assert pending.result(timeout=10).json()["token"]
        assert reads == [tmp_path.resolve()] * 2


def test_unactivated_update_worker_does_not_take_queued_work(tmp_path, schedule, monkeypatch):
    from operonsi import analysis_queue

    def unexpected_work(accounts):
        pytest.fail("An update candidate has not received the queue")

    monkeypatch.setattr(analysis_queue, "work_once", unexpected_work)
    app = create_app(tmp_path)
    app.state.studio_update.queue_enabled.clear()
    (tmp_path / "data" / "analysis").mkdir(parents=True)
    with TestClient(app, root_path="/cluster") as client:
        schedule.update(due=True)
        rejected(client.post("/cluster/api/execute", json={}))
        rejected(client.post("/cluster/api/workspace/upload", content=b"data"))


@pytest.mark.parametrize("due", [True, False])
def test_only_removal_drains_waiting_capsules(local, schedule, monkeypatch, due):
    from operonsi.capsules import interpreter

    accounts, _, queue, _, capsule = local
    app = create_app(accounts.data_root.parent)
    entered = threading.Event()
    stop = app.state.studio_update.queue_stop
    run = interpreter._run

    def pause(*args, **kwargs):
        entered.set()
        assert stop.wait(20)
        return run(*args, **kwargs)

    monkeypatch.setattr(interpreter, "_run", pause)
    active = queue.submit(capsule, "active")["run_id"]
    with TestClient(app):
        assert entered.wait(15)
        assert queue.status(active)["state"] == "started"
        waiting = queue.submit(capsule, "waiting")["run_id"]
        assert queue.status(waiting)["state"] == "queued"
        schedule.update(due=due)
    assert queue.status(active)["state"] == "succeeded"
    assert queue.status(waiting)["state"] == ("succeeded" if due else "queued")


SCENARIO = r"""
  const win = doc.defaultView, notice = doc.querySelector('#removal-notice');
  const visible = () => notice.getClientRects().length && !notice.hidden;
  await wait('pending deadline', () => visible() && notice.textContent.includes('永久删除'));
  check(notice.textContent.includes('约剩') && notice.textContent.includes('UTC'), 'deadline');
  check(!notice.querySelector('button, a, input'), 'read only');
  const lang = doc.querySelector('#lang');
  lang.value = 'en';
  lang.dispatchEvent(new win.Event('change'));
  await wait('English deadline', () => notice.textContent.includes('permanently deleted'));
  await win.refreshStatus();
  win.frameElement.width = 1360;
  win.frameElement.height = 850;
  await wait('desktop canvas', () => win.innerWidth > 1300);
  const canvas = doc.getElementById("page-canvas");
  check(notice.getBoundingClientRect().bottom <= canvas.getBoundingClientRect().top, 'canvas is unobstructed');
  check(canvas.getBoundingClientRect().bottom <= win.innerHeight, 'canvas stays on screen');
  await observe({lease: 'cancel', notice:notice.textContent});
  doc.dispatchEvent(new win.Event('visibilitychange'));
  await wait('cancelled', () => notice.hidden && !notice.textContent);
  await observe({lease: 'due'});
  await win.refreshStatus();
  await wait('closed', () => visible() && notice.textContent.includes('stopped accepting new work'));
  await logout();
  check(notice.hidden && !notice.textContent, 'logout clears deadline');
  await observe({ok:true});
"""


@pytest.mark.parametrize("live_studio", [SCENARIO], indirect=True, ids=["deadline"])
def test_banner_across_login_language_cancellation_and_exit(schedule, live_studio):
    observed, resume, _, _ = live_studio
    first = observed.get(timeout=30)
    when = time.strftime("%Y-%m-%d %H:%M:%S UTC", time.gmtime(schedule["deadline"]))
    assert first.get("lease") == "cancel" and when in first["notice"], first
    schedule.clear()
    resume.set()
    assert observed.get(timeout=30) == {"lease": "due"}
    schedule.update(deadline=int(time.time()), due=True)
    resume.set()
    assert observed.get(timeout=30) == {"ok": True}
