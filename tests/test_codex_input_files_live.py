"""Real Codex clients prepare a file, reconnect and reuse frozen bytes (docs/protocol/capsule.md)."""

import hashlib
import json
import time

import httpx
import pytest

from test_analysis_http_mcp import gateway
from test_codex_lost_response_live import _DISCONNECTS, _drop_first_reply
from test_codex_mcp_live import CSV, _codex, _payload, _read_groups, native_client
from test_codex_queue_live import _denied, _select


PATH = "12 月/门店.CSV"
TEXT = "\ufeff" + CSV.replace("\n", "\r\n") + "\r\n"
DATA = TEXT.encode("utf-8")
FILE = {"path": PATH, "bytes": len(DATA), "sha256": hashlib.sha256(DATA).hexdigest()}
VERBS = ("files", "import-csv", "inspect", "build-files")
NAMES = {"analysis__" + verb.replace("-", "_") for verb in VERBS}


def _error(reply, code):
    assert reply["isError"] and json.loads(reply["content"][0]["text"])["error"]["code"] == code


@native_client
@pytest.mark.parametrize("gateway", [("analysis.*", False)], indirect=True)
def test_codex_file_access_lost_reply_and_independent_readback(gateway, tmp_path, tmp_path_factory, record_property):
    config, owner, cli, key = gateway
    work = tmp_path_factory.mktemp("codex-files")
    with _codex(config, work / "原权限") as (tools, call):
        assert not NAMES.intersection(tools)
        _denied(call, "files")
        _denied(call, "import_csv", path=PATH, csv=TEXT)
        graph = _payload(call("discover"))["example"]["graph"]
        node, = [item for item in graph["nodes"] if item["operator"]["operator_id"] == "table.group"]
        node["params"] = {"group": "门店", "value": "实收"}
        revision = _payload(call("save", graph=json.dumps(graph), create_only=True))["revision"]
    assert not list((tmp_path / "data/analysis").glob("*/inputs"))
    cli("mcp-token", "revoke", key)

    config, key = _select(cli, owner, "analysis.import-csv")
    with _drop_first_reply(config, tmp_path, "body", "import_csv") as (proxy, calls, _):
        with _codex(proxy, work / "中断") as (tools, call):
            assert set(tools) == {"analysis__import_csv"}
            with pytest.raises(RuntimeError, match="(?i)" + "|".join(_DISCONNECTS)):
                call("import_csv", path=PATH, csv=TEXT)
        assert len(calls) == 1
    source, = (tmp_path / "data/analysis").glob("*/inputs/" + PATH)
    before = source.stat().st_mtime_ns
    assert source.read_bytes() == DATA
    with _codex(config, work / "重复导入") as (_, call):
        assert _payload(call("import_csv", path=PATH, csv=TEXT)) == FILE
        _error(call("import_csv", path=PATH, csv=TEXT.replace("19", "91")), "input_conflict")
        _denied(call, "inspect", path=PATH)
        assert source.stat().st_mtime_ns == before and source.read_bytes() == DATA
        cli("mcp-token", "revoke", key)
        with pytest.raises(RuntimeError, match="401|Unauthorized"):
            call("import_csv", path=PATH, csv=TEXT)

    assert cli("analysis", "files") == {"directories": [], "files": []}
    assert owner.post("/api/execute", json={"command": "analysis.inspect", "args": {"path": PATH}}).json()[
        "error"]["code"] == "not_found"
    verbs = ("files", "inspect", "build-files", "run", "export")
    config, key = _select(cli, owner, ",".join("analysis." + verb for verb in verbs))
    start = time.monotonic()
    with _codex(config, work / "按文件打包") as (tools, call):
        assert set(tools) == {"analysis__" + verb.replace("-", "_") for verb in verbs}
        assert _payload(call("files")) == {"directories": ["12 月"], "files": []}
        assert _payload(call("files", path="12 月")) == {
            "directories": [], "files": [{"path": PATH, "bytes": len(DATA)}]}
        inspected = _payload(call("inspect", path=PATH))
        assert inspected == FILE
        record_property("codex_file_access_seconds", round(time.monotonic() - start, 3))
        _error(call("build_files", revision=revision, files={"csv": {**FILE, "sha256": "0" * 64}}),
               "input_changed")
        assert not list(source.parents[2].glob("capsules/*/plan.json"))
        plan = _payload(call("build_files", revision=revision, files={"csv": inspected}))
        capsule = plan["capsule_id"]
        frozen = source.parents[2] / "capsules" / capsule / "plan.json"
        original = frozen.read_bytes()
        assert TEXT in json.loads(original)["files"].values()
        first = _payload(call("run", capsule=capsule, request_id="import-once"))
        ids = _read_groups(first)
        assert ids["capsule"] == capsule
        bundle = _payload(call("export", **ids))
    assert first["steps"][0]["outputs"]["groups"] == [
        {"group": "杭州", "count": 2, "sum": 44, "mean": 22},
        {"group": "苏州", "count": 1, "sum": 33, "mean": 33},
    ]
    assert set(first["result"]) == {"chart", "report"}

    with httpx.Client(base_url=owner.base_url, trust_env=False, timeout=15) as alice:
        login = alice.post("/api/auth/login", json={"account": "alice", "password": "Alice-Test-12345"})
        alice.headers["Authorization"] = "Bearer " + login.raise_for_status().json()["token"]

        def api(verb, **args):
            response = alice.post("/api/execute", json={"command": "analysis." + verb, "args": args})
            body = response.raise_for_status().json()
            assert body["ok"] and body["exit_code"] == 0 and not body.get("error")
            return body["result"]

        assert api("inspect", path=PATH) == FILE
        assert api("build-files", revision=revision, files={"csv": FILE}) == plan
        assert api("run", capsule=capsule, request_id="import-once") == first
        assert api("export", **ids) == bundle
    cli("mcp-token", "revoke", key)
    cli("logout")
    cli("login", "--user", "alice", "--password-stdin", stdin="Alice-Test-12345\n")
    assert cli("analysis", "inspect", "--path", PATH) == FILE
    assert cli("analysis", "result", "--capsule", capsule, "--run", ids["run"]) == first
    again = cli("analysis", "run", "--capsule", capsule, "--request-id", "import-rerun")
    assert _read_groups(again)["run"] != ids["run"] and again["result_sha256"] == first["result_sha256"]
    assert cli("analysis", "export", "--capsule", capsule, "--run", ids["run"]) == bundle
    assert bundle["result_sha256"] == first["result_sha256"]
    assert set(bundle["files"]) == {"chart.svg", "report.txt"}
    assert "groups.json" not in bundle["files"]
    for item in bundle["files"].values():
        data = item["content"].encode()
        assert len(data) == item["bytes"] and hashlib.sha256(data).hexdigest() == item["sha256"]
    persisted = [json.loads(p.read_bytes())["record"] for p in (frozen.parent / "runs").glob("*.json")]
    assert len(persisted) == 2 and first in persisted and again in persisted
    assert frozen.read_bytes() == original and source.read_bytes() == DATA
    record_property("verified_input_bytes", len(DATA))
    record_property("verified_result_sha256", first["result_sha256"])
    record_property("verified_runs", len(persisted))
