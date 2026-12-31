"""Exercise approved supply across live loopback services per docs/protocol/asset-library.md."""

from contextlib import ExitStack
import hashlib
import json
import secrets
import socket
import ssl
import time

import httpx

from operonsi.accounts import Accounts
from operonsi.receipts import ReceiptStore
from src.web.v0 import create_app
from sales_library import RUNTIME, asset_bytes
from scripts.build_operator_runtime import FILENAME
from test_asset_install_cli import local_mirror
from test_selected_library_assets import FILES, NAME, VERSION, _install
from test_studio_analysis_live import _serve_studio


def approved_supply(admin, path, document, password):
    """Use the same administrator request on a local or forwarded test service."""
    import secrets
    import time

    purpose = "library-installer.deploy-assets"
    reference = {"plan_id": document["plan_id"], "content_sha256": document.get("content_sha256", document["plan_id"])}
    request = {"command": purpose, "args": {"plan": str(path)}, "request_id": secrets.token_hex(16),
               "plan_ref": reference}
    challenge = admin.post("/api/tasks", json=request).raise_for_status().json()
    assert challenge["error"]["code"] == "ticket_required" and not challenge["task"]
    proof = admin.post("/api/elevated", json={"purpose": purpose, "password": password,
                                              "deployment_sha256": challenge["deployment_sha256"]})
    approval = proof.raise_for_status().json()["ticket"]
    signed = {**request, "ticket": approval}
    task = admin.post("/api/tasks", json=signed).raise_for_status().json()["task"]
    deadline = time.monotonic() + 30
    while task["state"] in {"queued", "running"}:
        assert time.monotonic() < deadline
        time.sleep(.05)
        task = admin.get("/api/tasks/" + task["task_id"]).raise_for_status().json()["task"]
    assert task["plan_ref"] == reference and task["correlation"] == request["request_id"]
    assert approval not in str(task)
    repeated = admin.post("/api/tasks", json=signed).raise_for_status().json()["task"]
    assert repeated["task_id"] == task["task_id"]
    return task


def _execute(client, command, **args):
    response = client.post("/api/execute", json={"command": command, "args": args}).raise_for_status().json()
    assert response["ok"], response.get("error", {}).get("code")
    result = response["result"]
    return result["receipt"]["detail"] if "receipt" in result else result


def test_live_ordinary_selection_then_admin_batch_supply_and_offline_review(tmp_path, local_mirror, record_property):
    url, files, calls = local_mirror
    files.update({"/" + name + ".csv": raw for name, raw in FILES.items() if name != "regions"})
    root = tmp_path / "临时工作根"
    root.mkdir()
    data = root / "data"
    accounts = Accounts(data, root / "secrets")
    credentials = {}
    for name, role in (("owner", "owner"), ("supplier", "admin"), ("analyst", "agent"), ("other", "agent")):
        credentials[name] = secrets.token_urlsafe(24) + "aB1-"
        accounts.create(name, role, password=credentials[name])
    _install(root, url, union=True)
    tls = tmp_path / "tls"
    verify = ssl.create_default_context(cafile=str(tls / "ca.pem"))
    with ExitStack() as stack:
        sock = stack.enter_context(socket.socket())
        sock.bind(("127.0.0.1", 0))
        origin = f"https://127.0.0.1:{sock.getsockname()[1]}"
        stack.enter_context(_serve_studio(create_app(root), sock, ssl_certfile=str(tls / "server.pem"),
                                          ssl_keyfile=str(tls / "server.key")))

        def login(account):
            client = stack.enter_context(httpx.Client(base_url=origin, timeout=30, verify=verify, trust_env=False))
            auth = client.post("/api/auth/login", json={"account": account, "password": credentials[account]})
            client.headers["Authorization"] = "Bearer " + auth.raise_for_status().json()["token"]
            return client

        analyst, admin, other = map(login, ("analyst", "supplier", "other"))
        names = ["count", "total", "empty"]
        selected = _execute(analyst, "asset.resolve", library=NAME, version=VERSION, operators=",".join(names), save=True)
        document = selected["plan"]
        assert set(document["operators"]) == {f"{NAME}@{VERSION}:{name}" for name in names}
        assert len(document["entries"]) == len(FILES) + 1
        assert all("placement" not in row for row in document["entries"])
        reference, = _execute(analyst, "asset.list")["verification_refs"]
        assert reference["plan_id"] == document["plan_id"]
        before = _execute(analyst, "analysis.verify-assets", **reference)
        assert before["verified_count"] == 0 and {row["state"] for row in before["entries"]} == {"missing"}
        denied = other.post("/api/execute", json={"command": "analysis.verify-assets", "args": reference})
        assert denied.raise_for_status().json()["error"]["code"] == "asset_plan_not_found"
        assert not _execute(other, "asset.list")["verification_refs"]
        task = {"command": "library-installer.deploy-assets", "args": {"plan": reference["plan_id"]}}
        assert analyst.post("/api/tasks", json=task).status_code == 403
        assert not calls and not (data / "assets/store.json").exists()
        visible, = admin.get("/api/asset-plans").raise_for_status().json()["plans"]
        assert visible["owner"] == "analyst" and visible["plan_id"] == reference["plan_id"]
        material = admin.post("/api/plans", json={"document": document}).raise_for_status().json()
        assert material["account"] == "supplier"
        stock = Accounts.workspace_directory(data, "supplier") / "现有/regions.csv"
        stock.parent.mkdir(parents=True, exist_ok=True)
        stock.write_bytes(FILES["regions"])
        runtime = stock.parents[1] / FILENAME
        runtime.write_bytes(asset_bytes(RUNTIME))
        assert _execute(admin, "analysis.verify-assets", **reference) == before and not calls
        task = approved_supply(admin, material["path"], document, credentials["supplier"])
        assert task["state"] == "succeeded", task.get("error", {}).get("code")
        result = task["result"]
        assert result["network_downloads"] == 2 and len(result["installed"]) == 4
        assert sorted(calls) == ["/prices.csv", "/totals.csv"]
        assert (data / "assets/blobs" / document["entries"][1]["sha256"]).samefile(stock)
        receipt = ReceiptStore(data).get(task["receipt_id"])
        assert receipt["plan_sha256"] == reference["content_sha256"]
        assert {item["id"]: item["mode"] for item in receipt["artifacts"]} == {
            "regions": "hardlink", "totals": "download", "prices": "download", RUNTIME: "hardlink"}
        assert str(stock) not in str(receipt) and url not in str(receipt)
        files.clear()
        calls.clear()
        good = _execute(analyst, "analysis.verify-assets", **reference)
        assert good["entry_count"] == good["verified_count"] == len(FILES) + 1
        for row in good["entries"]:
            payload = asset_bytes(row["id"])
            assert row["bytes"] == len(payload) and row["sha256"] == hashlib.sha256(payload).hexdigest()
        assert str(root) not in str(good) and url not in str(good)
        stock.write_bytes(b"!" * len(FILES["regions"]))
        damaged = _execute(analyst, "analysis.verify-assets", **reference)
        assert damaged["verified_count"] == 3
        assert [row["id"] for row in damaged["entries"] if row["state"] == "changed"] == ["regions"]
        stock.write_bytes(FILES["regions"])
        stock.unlink()
        runtime.unlink()
        again = approved_supply(admin, material["path"], document, credentials["supplier"])
        assert again["state"] == "succeeded" and again["receipt_id"] != task["receipt_id"]
        assert not again["result"]["installed"] and len(again["result"]["skipped"]) == 4
        assert again["result"]["network_downloads"] == 0 and not calls
        assert _execute(analyst, "analysis.verify-assets", **reference) == good
        record_property("batch", json.dumps({
            "library": NAME, "version": VERSION, "operators": sorted(names), "files": good["entries"],
            "network_downloads": result["network_downloads"], "local_links": 2, "offline_reused": 4,
            "verified_counts": [before["verified_count"], good["verified_count"], damaged["verified_count"],
                                good["verified_count"]], "approved_tasks": 2,
        }))
