"""Use a separately authorized Codex client to prepare a source before approval."""

import json
import time

import pytest

from test_analysis_http_mcp import gateway
from test_codex_lost_response_live import _DISCONNECTS, _drop_first_reply
from test_codex_mcp_live import _codex, _payload, native_client
from test_codex_queue_live import _denied, _select
from test_stage_table_file import DIGEST, FIELDS, PATH, RAW, RECEIPT


@native_client
@pytest.mark.parametrize("gateway", [("analysis.*", False)], indirect=True)
def test_codex_stage_is_not_authority_to_link_and_survives_lost_reply(gateway, tmp_path, record_property):
    original, owner, cli, first = gateway
    with _codex(original, tmp_path / "普通分析") as (tools, call):
        assert "analysis__stage_file" not in tools
        _denied(call, "stage_file", **FIELDS)
        missing, = _payload(call("assets"))["files"]
        assert not missing["verified"] and missing["selector"]["sha256"] == DIGEST
    cli("mcp-token", "revoke", first)
    config, key = _select(cli, owner, "analysis.stage-file", "owner")
    start = time.monotonic()
    with _drop_first_reply(config, tmp_path, "body", "stage_file") as (proxy, calls, _):
        with _codex(proxy, tmp_path / "文件准备") as (tools, call):
            assert set(tools) == {"analysis__stage_file"}
            discovered = time.monotonic() - start
            with pytest.raises(RuntimeError, match="(?i)" + "|".join(_DISCONNECTS)):
                call("stage_file", **FIELDS)
        assert len(calls) == 1
    source = tmp_path / "data/workspaces/owner" / PATH
    before = source.stat().st_mtime_ns
    assert source.read_bytes() == RAW and source.stat().st_nlink == 1
    with _codex(config, tmp_path / "文件重试") as (tools, call):
        assert _payload(call("stage_file", **FIELDS)) == {**RECEIPT, "created": False}
        _denied(call, "link", sources=json.dumps({DIGEST: PATH}))
        assert source.stat().st_mtime_ns == before
        assert cli("analysis", "assets")["files"] == [missing]
        cli("mcp-token", "revoke", key)
        with pytest.raises(RuntimeError, match="401|Unauthorized"):
            call("stage_file", **FIELDS)
    assert owner.post("/mcp", headers=config["headers"], json={}).status_code == 401
    other, new = _select(cli, owner, "analysis.link,analysis.assets", "owner")
    try:
        with _codex(other, tmp_path / "管理员链接") as (tools, call):
            assert set(tools) == {"analysis__link", "analysis__assets"}
            _denied(call, "stage_file", **FIELDS)
            receipt, = _payload(call("link", sources=json.dumps({DIGEST: PATH})))["files"]
            assert receipt["sha256"] == DIGEST and source.samefile(tmp_path / "data/assets/blobs" / DIGEST)
            verified, = _payload(call("assets"))["files"]
            assert verified["verified"] and verified["selector"] == missing["selector"]
    finally:
        cli("mcp-token", "revoke", new)
    assert owner.post("/mcp", headers=other["headers"], json={}).status_code == 401
    assert source.stat().st_mtime_ns == before and source.read_bytes() == RAW
    assert cli("analysis", "list") == {"graphs": [], "capsules": []}
    record_property("codex_source", json.dumps({**RECEIPT, "posts_before_disconnect": len(calls),
                     "unchanged": True, "revoked": 2, "linked_separately": True, "discovery": round(discovered, 3)}))
