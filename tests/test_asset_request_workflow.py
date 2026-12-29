"""Two roots, one frozen plan and explicit administrator approval per docs/protocol/asset-plan.md."""

import csv
import io
import json
from pathlib import Path
import re
from xml.etree import ElementTree

from fastapi.testclient import TestClient

from operon.accounts import Accounts, DEPLOY_ASSETS
from operon.receipts import ReceiptStore, sha256_of
from operon.root_remote import RemoteAdapter
from src.web.v0 import create_app
from test_analysis_named_outputs import INPUTS, _check_branches, _graph, _json, _verify
from test_analysis_surfaces import Analyst, analysts
from test_compute_transfer_live import _collect, _limits, _sha, service
from test_stage_table_file import DIGEST, RAW
from runtime_assets import runtime_path, select_links
from scripts.build_operator_runtime import FILENAME, SHA256, SIZE
from test_web_tasks import _wait


def _approve_and_deploy(admin, accounts, plan):
    client, data = admin.client, accounts.data_root
    headers = {"Authorization": "Bearer " + admin.token}
    local = select_links(plan)
    reply = client.post("/api/asset-plans/save", headers=headers, json={"plan": local, "target": "local"})
    selected = reply.raise_for_status().json()["plan"]
    assert selected["plan_id"] == plan["plan_id"] and selected["entries"] == local["entries"]
    for original, entry in zip(plan["entries"], selected["entries"], strict=True):
        assert entry["sources"][1:] == original["sources"] and len(original["sources"]) == 2
    plan = selected
    runtime, item = plan["entries"]
    assert runtime["sha256"] == SHA256 and runtime["size"] == SIZE
    assert runtime["sources"][0] == {"kind": "local", "path": FILENAME, "mode": "hardlink"}
    source = item["sources"][0]
    assert source["kind"] == "local" and source["mode"] == "hardlink" and item["sha256"] == DIGEST
    filename = source["path"]
    assert admin.http("stage-file", path=filename, sha256=DIGEST, csv=RAW.decode()) == {
        "created": True, "sha256": DIGEST, "path": filename, "bytes": len(RAW)}
    staged = Accounts.workspace_directory(data, "curator") / filename
    assert staged.read_bytes() == RAW
    python_file = staged.parent / FILENAME
    with python_file.open("xb") as stream:
        stream.write(runtime_path().read_bytes())
    material = client.post("/api/plans", headers=headers, json={"document": plan}).raise_for_status().json()
    path = Path(material["path"])
    assert path.parent.parent == staged.parent and json.loads(path.read_bytes()) == plan
    ref = {"plan_id": plan["plan_id"], "content_sha256": plan.get("content_sha256", plan["plan_id"])}
    request = {"command": DEPLOY_ASSETS, "args": {"plan": str(path)}, "request_id": "1" * 32, "plan_ref": ref}
    challenge = client.post("/api/tasks", headers=headers, json=request).raise_for_status().json()
    assert challenge["error"]["code"] == "ticket_required"
    assert not client.get("/api/tasks", headers=headers).raise_for_status().json()["tasks"]
    approval = client.post("/api/elevated", headers=headers, json={
        "purpose": DEPLOY_ASSETS, "password": "curator-Test-12345",
        "deployment_sha256": challenge["deployment_sha256"],
    }).raise_for_status().json()
    blob = data / "assets/blobs" / item["sha256"]
    assert not blob.exists()
    approved = dict(request, ticket=approval["ticket"])
    queued = client.post("/api/tasks", headers=headers, json=approved).raise_for_status().json()["task"]
    task = _wait(client, headers, queued["task_id"], timeout=30)
    assert task["state"] == "succeeded" and task["plan_ref"] == ref, task.get("error")
    assert task["result"]["network_downloads"] == 0 and staged.samefile(blob)
    assert _sha(blob.read_bytes()) == DIGEST
    assert python_file.samefile(data / "assets/blobs" / SHA256) and _sha(python_file.read_bytes()) == SHA256
    receipt = ReceiptStore(data).get(task["receipt_id"])
    assert receipt["sha256"] == sha256_of({k: v for k, v in receipt.items() if k != "sha256"})
    assert receipt["plan_id"] == ref["plan_id"] and receipt["plan_sha256"] == ref["content_sha256"]
    assert receipt["task_id"] == task["task_id"] and receipt["request_id"] == request["request_id"]
    assert receipt["artifacts"] == [
        {"id": runtime["id"], "mode": "hardlink", "outcome": "installed", "size": SIZE, "sha256": SHA256},
        {"id": "m49_regions", "mode": "hardlink", "outcome": "installed", "size": len(RAW), "sha256": DIGEST}]
    assert approval["ticket"] not in str(receipt) and admin.token not in str(receipt)
    return dict(task=task["task_id"], receipt=task["receipt_id"], plan_ref=ref, sha256=receipt["sha256"],
                installed=receipt["artifacts"], network_downloads=task["result"]["network_downloads"])


def _check_implementation(plan, record, envelope):
    files = plan["files"]
    manifest = {name: _sha(content.encode()) for name, content in files.items()}
    assert manifest == plan["manifest"]
    assert record["capsule_id"] == plan["capsule_id"] == "cap_" + _sha(_json(manifest).encode())
    assert record["revision"] == manifest["graph.json"]
    assert set(record) == {"capsule_id", "revision", "run_id", "status", "steps", "result", "result_sha256", "file_sha256"}
    assert record["file_sha256"] == {key: _sha(value.encode()) for key, value in record["result"].items()}
    assert envelope == dict(record=record, sha256=_sha(_json(record).encode()))
    for key, raw in INPUTS.items():
        assert files[f"inputs/{_sha(key.encode())}.txt"] == raw
    graph = json.loads(files["graph.json"])
    for node, step in zip(graph["nodes"], record["steps"], strict=True):
        assert set(step) == {"id", "operator", "status", "outputs", "outputs_sha256", "source_sha256",
                             "metadata_sha256", "port_sha256"}
        operator = node["operator"]
        assert (step["id"], step["operator"]) == (node["id"], operator)
        assert set(operator) == {"library_id", "library_version", "operator_id"}
        key = [operator["library_id"], operator["library_version"], operator["operator_id"]]
        directory = "operators/" + _sha(_json(key).encode())
        metadata = json.loads(files[directory + "/operator.json"])
        assert {field: metadata[field] for field in operator} == operator
        assert step["port_sha256"].keys() == metadata["outputs"].keys()
        assert step["outputs"].keys() == {k for k, v in metadata["outputs"].items() if v != "form"}
        assert all(_sha(_json(value).encode()) == step["port_sha256"][k] for k, value in step["outputs"].items())
        assert step["metadata_sha256"] == manifest[directory + "/operator.json"]
        assert step["source_sha256"] == manifest[directory + "/operator.py"]
    return graph


def _check_outputs(record):
    _check_branches(record)
    values = record["result"]
    assert _sha(RAW) == DIGEST
    regions = {row["code"]: row["region"] for row in csv.DictReader(io.StringIO(RAW.decode()))}
    _, *sales = csv.reader(io.StringIO(INPUTS["sales"].lstrip("\ufeff")))
    resolved = [[regions[code], value] for code, value in sales]
    logs = {s["id"]: s["outputs"]["groups"] for s in record["steps"] if "groups" in s["outputs"]}
    assert logs.keys() == {"regions", "cost_total"}
    _, *costs = csv.reader(io.StringIO(INPUTS["costs"]))
    ns = "{http://www.w3.org/2000/svg}"
    charts = {}
    for branch, rows in (("sales", resolved), ("cost", costs)):
        grouped = {}
        for label, value in rows:
            grouped.setdefault(label, []).append(int(value))
        expected = [dict(group=label, count=len(nums), sum=sum(nums), mean=sum(nums) / len(nums))
                    for label, nums in sorted(grouped.items())]
        observations = logs["regions" if branch == "sales" else "cost_total"]
        assert observations == expected
        maximum = max(row["mean"] for row in expected)
        svg, report = values[branch + "_figure"], values[branch + "_summary"]
        chart = ElementTree.fromstring(svg)
        assert chart.tag == ns + "svg" and chart.get("role") == "img"
        assert chart.findtext(ns + "title") == chart.findtext(ns + "text") == "各组均值"
        bars = chart.findall(ns + "g")
        widths = []
        lines = [f"分组汇总：共 {len(expected)} 组，{len(rows)} 个有效值。", ""]
        for group, row in zip(bars, expected, strict=True):
            label, count, total, mean = row["group"], row["count"], row["sum"], row["mean"]
            assert [node.text for node in group.findall(ns + "text")] == [label, f"{mean:g}"]
            assert group.findtext(ns + "title") == f"{label}: {mean:g}"
            rect = group.find(ns + "rect")
            assert float(rect.get("height")) > 0
            widths.append(float(rect.get("width")))
            assert widths[-1] == 460 * mean / maximum
            lines.append(f'"{label}"：有效值 {count} 个，合计 {total:g}，均值 {mean:g}。')
        assert report == "\n".join(lines) + "\n"
        charts[branch] = dict(svg_sha256=_sha(svg.encode()), report_sha256=_sha(report.encode()),
                              widths=widths, rows=observations)
    return charts


def test_https_missing_assets_admin_approval_then_explicit_new_run(analysts, service, tmp_path, record_property):
    alice, _ = analysts
    accounts, pin, wire = service
    data = accounts.data_root
    destination = dict(target="lab", expected_root_id=pin, expected_account="worker")
    sender = RemoteAdapter(tmp_path, tmp_path / "data", actor="alice")
    sender.login("lab", "Worker-Test-12345", "worker")
    accounts.set_compute_grant("worker", pin, granted=True, actor="chief")
    _limits(accounts, pin, runs=2, steps=6)
    revision = alice.mcp("save", graph=_json(_graph()))["revision"]
    capsule = alice.cli("build", revision=revision, inputs=_json(INPUTS))["capsule_id"]
    local, = (tmp_path / "data/analysis").glob(f"*/capsules/{capsule}")
    bundle = (local / "plan.json").read_bytes()
    plan = json.loads(bundle)
    original = plan["files"]["asset-plan.json"]
    digest = plan["manifest"]["asset-plan.json"]
    assert digest == _sha(original.encode())
    preview = dict(capsule=capsule, **destination)
    offer = alice.http("review", **preview)
    first = alice.cli("delegate", **preview, confirmation=offer["confirmation"], request_id="first")["run_id"]
    failed = _collect(alice.mcp, destination, first)
    assert failed["state"] == "failed" and failed["reason"] == "asset_not_found"
    assert failed["asset_plan_sha256"] == digest
    incoming = data / "incoming" / accounts.compute_binding("worker", pin)
    replica = incoming / "capsules" / capsule
    failure = (local / "runs" / (first + ".json")).read_bytes()
    assert (replica / "runs" / (first + ".json")).read_bytes() == failure
    record = json.loads(failure)["record"]
    assert record["steps"] == [] and record["error"]["code"] == "environment_failed" and "result" not in record
    before = alice.cli("review", **preview)["quota"]["usage"]
    assert before == dict(accepted_runs=1, queued=0, running=0, reserved_steps=0, recorded_steps=0,
                          interrupted_steps=0, stored_plan_bytes=len(bundle))
    assert not list(incoming.rglob("asset-request.json"))
    sent = alice.http("request-assets", **destination, run=first)
    assert sent == dict(target=failed["target"], capsule_id=capsule, run_id=first,
                        submitted=True, asset_plan_sha256=digest)
    assert alice.mcp("request_assets", **destination, run=first) == sent
    pointer, = incoming.rglob("asset-request.json")
    marker = pointer.read_bytes()
    assert not (data / "assets/store.json").exists()
    with TestClient(create_app(data.parent)) as client:
        admin = Analyst(data.parent, accounts, client, "curator", role="admin")
        listing = admin.cli("asset-requests")
        row, = listing["requests"]
        identifier = row["request_id"]
        assert re.fullmatch("[0-9a-f]{64}", identifier)
        assert listing == dict(requests=[dict(request_id=identifier, account="worker", run_id=first,
                                               capsule_id=capsule, asset_plan_sha256=digest)], incomplete=False)
        detail = admin.http("asset-requests", asset_request=identifier)
        assert detail == dict(request=row, frozen_asset_plan=dict(content=original, sha256=digest))
        assert not client.get("/api/asset-plans", headers={"Authorization": "Bearer " + admin.token}).json()["plans"]
        saved = admin.mcp("save_asset_request", asset_request=identifier, asset_plan_sha256=digest)
        copy = saved["plan"]
        assert saved["request"] == row and saved["local_edits"] is False and saved["plan_id"] == copy["plan_id"]
        assert copy["created_by"]["username"] == "curator" and copy["asset_request_id"] == identifier
        assert copy["capsule_id"] == capsule and {k: copy[k] for k in json.loads(original)} == json.loads(original)
        assert not (data / "assets/store.json").exists()
        deployment = _approve_and_deploy(admin, accounts, copy)
        assert admin.cli("asset-requests", asset_request=identifier) == detail
    assert alice.cli("request-assets", **destination, run=first) == sent
    assert pointer.read_bytes() == marker and not list((data / "analysis").glob("*/capsules/*"))
    assert [digest for method, digest in wire if method == "submit"] == [_sha(bundle)]
    assert not any(item["verified"] for item in alice.http("assets", capsule=capsule)["files"])
    renewed = alice.http("review", **preview)
    assert renewed["quota"]["usage"] == before and renewed["analysis_submission"] is True
    second = alice.mcp("delegate", **preview, confirmation=renewed["confirmation"], request_id="second")["run_id"]
    assert second != first and _collect(alice.http, destination, second)["state"] == "succeeded"
    ids = dict(capsule=capsule, run=second)
    result = alice.cli("result", **ids)
    charts = _check_outputs(result)
    _verify(result, alice.mcp("export", **ids, format="json"))
    after = alice.http("review", **preview)["quota"]["usage"]
    assert after == dict(before, accepted_runs=2, recorded_steps=6)
    success = (replica / "runs" / (second + ".json")).read_bytes()
    envelope = json.loads(success)
    graph = _check_implementation(plan, result, envelope)
    assert (result["run_id"], result["revision"], result["capsule_id"]) == (second, revision, capsule)
    for folder in (local, replica):
        assert (folder / "plan.json").read_bytes() == bundle
        assert (folder / "runs" / (first + ".json")).read_bytes() == failure
        assert (folder / "runs" / (second + ".json")).read_bytes() == success
        assert {p.stem for p in (folder / "runs").glob("*.json")} == {first, second}
    assert not list((incoming / "cache").glob("*"))
    transfers = [event for event in wire if event[0] in ("submit", "request_assets")]
    assert transfers == [("submit", _sha(bundle)), *[("request_assets", None)] * 3, ("submit", _sha(bundle))]
    record_property("asset_request_workflow", _json(dict(
        root=pin, revision=revision, capsule=capsule, bundle_sha256=_sha(bundle), asset_plan_sha256=digest,
        request=row, marker_sha256=_sha(marker), first_run=first, failure_sha256=_sha(failure), failed_steps=0,
        failure_reason=failed["reason"], deployment=deployment, second_run=second, success_sha256=_sha(success),
        usage_before=before, usage_after=after, steps=[s["id"] for s in result["steps"]], charts=charts,
        result_sha256=result["result_sha256"], transfers=transfers, inputs=INPUTS, regions_csv=RAW.decode(),
        graph=graph, manifest=plan["manifest"], execution=result, record_sha256=envelope["sha256"])))
