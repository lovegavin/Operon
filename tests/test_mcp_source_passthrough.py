"""Check source selections reach the intended workspace through HTTP and MCP."""
import asyncio
from hashlib import sha256
import json

from fastapi import FastAPI
from fastapi.testclient import TestClient
from mcp.shared.memory import create_connected_server_and_client_session

from operonsi import analysis, analysis_files, control_api, mcp_server, root_remote, workspace_actions
from operonsi.accounts import Accounts
from src.web.v0 import create_app


class Remotes:
    def __init__(self):
        self.calls = []

    def call(self, key, method, params=None):
        self.calls.append((key, method, params))
        return {"available": True}


class Bridge:
    id = "test-instance"

    def actor(self, request, scope="context"):
        return "user"


def test_v1_remote_source_forwards_payload(monkeypatch):
    # mount_control also mounts viewer/storage/plan APIs; those are unrelated
    # to this route and need a full Application, so stub their mounters.
    import operonsi.viewer_api
    import operonsi.storage_api
    import operonsi.plan_api

    monkeypatch.setattr(operonsi.viewer_api, "mount_viewers", lambda *a, **k: None)
    monkeypatch.setattr(operonsi.storage_api, "mount_storage", lambda *a, **k: None)
    monkeypatch.setattr(operonsi.plan_api, "mount_plans", lambda *a, **k: None)

    remotes = Remotes()

    class Service:
        pass

    service = Service()
    service.remotes = remotes

    class Application:
        pass

    application = Application()
    application.service = service

    app = FastAPI()
    control_api.mount_control(app, application, Bridge())
    client = TestClient(app)

    payload = {"path": "reads/a.fastq", "reader": "fastq"}
    response = client.post("/api/v1/remotes/r1/source", json=payload)

    assert response.status_code == 200
    assert remotes.calls == [("r1", "source", payload)]


def test_mcp_remote_source_sends_payload(tmp_path, monkeypatch):
    local = tmp_path / "local"
    accounts = Accounts(local / "data", local / "secrets")
    accounts.create("alice")
    key = accounts.issue_mcp_key("alice", scope="workspace.inspect")["key"]
    server = mcp_server.build_server(local, key)

    remote = tmp_path / "remote"
    peer = Accounts(remote / "data", remote / "secrets")
    worker = peer.create("worker")["account"]
    root_id = root_remote.RemoteAdapter(remote, peer.data_root, actor="worker").local_root_id()
    path = "reads/样本 001.csv"
    data = b"sample,value\r\n001,2\r\n"
    source = analysis_files.directory(analysis.Workspace(peer.data_root, worker)) / path
    source.parent.mkdir(parents=True)
    source.write_bytes(data)
    calls = []

    # Replace only the transport. The destination reads its own file.
    def workspace(adapter, target, action, arguments, *, expected_root_id, expected_account):
        calls.append((adapter.actor, target, expected_root_id, expected_account, action, arguments))
        return workspace_actions.perform(peer, expected_account, action, arguments)

    monkeypatch.setattr(root_remote.RemoteAdapter, "workspace", workspace)
    args = dict(target="r1", expected_root_id=root_id, expected_account="worker", path=path)
    expected = dict(path=path, bytes=len(data), sha256=sha256(data).hexdigest())

    async def inspect():
        async with create_connected_server_and_client_session(server) as session:
            rejected = await session.call_tool("workspace__inspect", {**args, "reader": "fastq"})
            assert rejected.isError and not calls
            response = await session.call_tool("workspace__inspect", args)
            assert not response.isError, response
            assert json.loads(response.content[0].text) == expected

    asyncio.run(inspect())
    token = accounts.issue_local_session("alice", source="local", channel="cli")["token"]
    with TestClient(create_app(local)) as client:
        response = client.post("/api/execute", headers={"Authorization": "Bearer " + token},
                               json={"command": "workspace.inspect", "args": args})
        assert response.status_code == 200 and response.json()["ok"]
        assert response.json()["result"] == expected
    assert calls == [("alice", "r1", root_id, "worker", "inspect", {"path": path})] * 2
