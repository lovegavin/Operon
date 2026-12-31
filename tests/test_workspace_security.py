"""Acceptance cases for docs/protocol/security.md."""
from pathlib import PurePosixPath
import time
import json
import hashlib
import pytest
from fastapi.testclient import TestClient
from operonsi import analysis, analysis_files, mcp_server
from operonsi.accounts import Accounts
from src.web.v0 import create_app


@pytest.fixture
def site(tmp_path):
    accounts = Accounts(tmp_path / "data", tmp_path / "secrets")
    with TestClient(create_app(tmp_path)) as client:
        auth = {}
        for user in ("owner", "admin", "alice", "bob"):
            password = "Workspace-Test-12345"
            if user == "owner":
                accounts.mint_bootstrap_token()
                first = accounts.bootstrap(user)
                password = first["password"]
            else:
                accounts.create(user, password=password)
                if user == "admin":
                    accounts.set_role(first["account"], user, "admin")
            reply = client.post("/api/auth/login", json={"account":user,"password":password})
            auth[user] = {"Authorization": "Bearer " + reply.raise_for_status().json()["token"]}
        yield accounts, client, auth


def execute(client, auth, command, args=None, **kwargs):
    reply = client.post("/api/execute", headers=auth, json={"command": command, "args": args or {}, **kwargs})
    body = reply.json()
    assert reply.is_success and body["ok"], body
    return body["result"]


def limits(site, actor="admin", user="alice", size=0, rate=0):
    accounts, client, auth = site
    login = auth[actor]
    rows = execute(client, login, "account.storage", {"everyone":True})["accounts"]
    assert {row["username"] for row in rows} == ({"owner","admin","alice","bob"} if actor == "owner" else {"admin","alice","bob"})
    row = next(row for row in rows if row["username"] == user)
    assert set(row) == {"download_bytes_per_second", "monthly_upload_bytes", "monthly_download_bytes",
                        "month", "uploaded_bytes", "downloaded_bytes", "username", "created_at", "used_bytes", "remaining_bytes", "storage_bytes", "upload_bytes_per_second"}
    ticket = accounts.issue_elevated(actor, "account.set-storage")["token"]
    return execute(client, login, "account.set-storage", {"name":user, "created_at":row["created_at"],
        "storage_bytes":size, "upload_bytes_per_second":rate}, ticket=ticket)


def test_two_workspaces(site, tmp_path):
    accounts, client, auth = site
    assert client.get("/api/files").status_code == 401
    roots = {user:client.get("/api/files",headers=headers).raise_for_status().json() for user,headers in auth.items()}
    shared = roots["owner"]["root_workspace"]
    assert roots["admin"]["root_workspace"] == shared and "root_workspace" not in roots["alice"]
    for login, home in roots.items():
        assert home["parent"] == ""
        assert client.get("/api/files",headers=auth[login],params={"path":shared}).status_code == (200 if login in ("admin","owner") else 403)
        for path in (tmp_path, tmp_path / "data", tmp_path / "secrets", tmp_path.anchor):
            assert client.get("/api/files",headers=auth[login],params={"path":str(path)}).status_code == 403
        assert home["path"] == home["workspace"] == "~/"
        assert {x["name"] for x in home["entries"] if x["protected"]} == {
            "graphs", "capsules", "receipts", "data", "mailbox"}
        for other in roots:
            if login == other:
                continue
            native = str(accounts.workspace_directory(accounts.data_root, other))
            assert client.get("/api/files",headers=auth[login],params={"path":native}).status_code == 403
            assert client.post("/api/workspace/upload",headers=auth[login],params={"directory":native,"name":"x"},content=b"a").status_code == 403
        result = client.post("/api/workspace/upload",headers=auth[login],params={"directory":"~/","name":"identity"},content=login.encode())
        assert result.status_code == 201
    for login in roots:
        assert client.get("/api/workspace/download",headers=auth[login],params={"path":"~/identity"}).content == login.encode()
    for username, other in (("alice","admin"),("admin","owner")):
        directory = roots[username]["path"] if username == "alice" else shared
        target = str(PurePosixPath(directory) / "试验.tsv")
        h = auth[username]
        for name in ["../escape", "C:\\escape", "NUL", "/tmp/data", "x:stream"]:
            assert client.post("/api/workspace/upload",headers=h,params={"name":name},content=b"x").is_client_error
        query = {"name":"试验.tsv","directory":directory}
        upload = client.post("/api/workspace/upload",headers=h,params=query,content=b"a\tb\tc\td\n")
        assert upload.status_code == 201,upload.text
        assert client.post("/api/workspace/upload",headers=h,params=query,content=b"b").status_code == 409
        peer = auth[other]
        path = {"path":target}
        assert client.get("/api/workspace/download",headers=peer,params=path).status_code == (404 if username == "alice" else 200)
        if username == "alice":
            for route,verb in (("files","post"),("text","get"),("text","put")):
                assert getattr(client,verb)("/api/workspace/"+route,headers=peer,params={**path,"action":"delete","sha256":"x"}).status_code == 404
        else:
            h = peer
        before = client.get("/api/workspace/text",headers=h,params=path).raise_for_status().json()
        assert before["text"] == "a\tb\tc\td\n"
        params = {**path,"sha256":before["sha256"]}
        assert client.put("/api/workspace/text",headers=h,params=params,content=b"new").status_code == 200
        assert client.put("/api/workspace/text",headers=h,params=params,content=b"stale").status_code == 409
        assert client.get("/api/workspace/download",headers=h,params=path).content == b"new"
        for action in ("rename", "delete"):
            row = client.post("/api/workspace/files",headers=h,params={**path,"action":action,"name":"renamed"})
            assert row.is_success,row.text
            if action == "rename":
                path["path"] = str(PurePosixPath(directory)/"renamed")
        for action in ("mkdir", "touch"):
            row = client.post("/api/workspace/files", headers=h, params={**path, "action":action})
            if username == "alice":
                row.raise_for_status()
                client.post("/api/workspace/files", headers=h, params={**path, "action":"delete"}).raise_for_status()
            else:
                assert row.status_code == 403


def test_limits(site,tmp_path):
    accounts,client,auth = site
    h = auth["alice"]
    def summary():
        row, = execute(client,h,"account.storage")["accounts"]
        return row
    assert summary()["remaining_bytes"] is None
    assert limits(site,size=5,rate=10)["used_bytes"] == 0
    start = time.monotonic()
    uploaded = client.post("/api/workspace/upload",headers=h,params={"name":"a.txt"},content=b"hello")
    assert uploaded.status_code == 201,uploaded.text
    assert time.monotonic() - start >= 0.48
    assert summary()["remaining_bytes"] == 0
    assert limits(site,"owner",size=2)["used_bytes"] == 5
    assert client.post("/api/workspace/upload",headers=h,params={"name":"b"},content=b"x").status_code == 413
    assert client.post("/api/plans",headers=h,json={"document":{"a":1}}).is_client_error
    assert client.get("/api/workspace/download", headers=h, params={"path":uploaded.json()["path"]}).content == b"hello"
    row = accounts._peer_account("alice")
    ws = analysis.Workspace(accounts.data_root,row,root=tmp_path)
    with pytest.raises(analysis.AnalysisError,match="free space"):
        analysis_files.import_csv(ws,"more.csv","a,b")
    graph = json.dumps(analysis.discover()["example"]["graph"])
    with pytest.raises(analysis.AnalysisError,match="free space"):
        ws.save(graph)
    assert not list(ws.graphs.glob("*.json"))
    limits(site)
    rev = ws.save(graph)["revision"]
    sz = summary()["used_bytes"]
    assert sz > 5
    limits(site,size=sz+1)
    with pytest.raises(analysis.AnalysisError,match="free space"):
        ws.build(rev,json.dumps({"csv":"group,value\nA,1\n"}))
    limits(site)
    cap = ws.build(rev,json.dumps({"csv":"group,value\nA,1\n"}))["capsule_id"]
    assert summary()["used_bytes"] > sz
    assert summary()["used_bytes"] == sz+(ws.capsules/cap/"plan.json").stat().st_size
    key = accounts.issue_mcp_key("alice", scope="@all")["key"]
    assert "error" in mcp_server.dispatch_tool(tmp_path,key,"account.set-storage",{})
    assert "error" in mcp_server.dispatch_tool(tmp_path,key,"account.storage",{"everyone":True})
    assert mcp_server.dispatch_tool(tmp_path,key,"account.storage",{})["accounts"] == [summary()]
    outside = str(tmp_path)
    assert "error" in mcp_server.dispatch_tool(tmp_path,key,"analysis.files",{"graph_inputs":True,"path":outside})
    assert not list((accounts.data_root/"accounts/storage").rglob("*.part"))
