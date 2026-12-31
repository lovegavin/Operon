"""Run the installed Codex client against a real, short-lived HTTPS gateway."""

from contextlib import ExitStack, contextmanager
import ssl
import time

import httpx
import pytest

from test_analysis_http_mcp import gateway
from test_codex_mcp_live import CSV, _codex, _payload, _read_groups, native_client


@contextmanager
def _client(config, directory, ca=None):
    # _codex snapshots the environment when it starts app-server. Restore the
    # test runner's environment before any other command or client is launched.
    with ExitStack() as processes:
        with pytest.MonkeyPatch.context() as env:
            env.delenv("SSL_CERT_FILE", raising=False)
            env.delenv("CODEX_CA_CERTIFICATE", raising=False)
            if ca is not None:
                env.setenv("CODEX_CA_CERTIFICATE", str(ca))
            session = processes.enter_context(_codex(config, directory))
        yield session


def _reject_untrusted(config, directory, ca=None):
    # Codex reports a generic HTTP transport error for an untrusted issuer.
    # Independently check that certificate verification fails at this URL.
    trust = ssl.create_default_context(cafile=str(ca)) if ca else True
    with pytest.raises(httpx.ConnectError, match="CERTIFICATE_VERIFY_FAILED"):
        httpx.get(config["url"], verify=trust, trust_env=False, timeout=5)
    with pytest.raises(RuntimeError, match="HTTP request failed|[Cc]ertificate") as denied:
        with _client(config, directory, ca):
            pytest.fail("Codex accepted an untrusted gateway")
    assert "HTTP 401" not in str(denied.value)


@native_client
@pytest.mark.parametrize("gateway", [("@analysis", True)], indirect=True)
def test_codex_tls_trust_reconnect_export_and_revoke(gateway, tmp_path, tmp_path_factory, record_property):
    from operonsi.root_maintenance import tls_rotate

    config, admin, cli, key_id = gateway
    assert config["url"].startswith("https://127.0.0.1:")
    client = tmp_path_factory.mktemp("codex-tls")
    ca = tmp_path / "data/tls/ca.pem"
    _reject_untrusted(config, client / "初次未信任")
    assert admin.get("/ready").is_success

    columns = {"group": "门店", "value": "实收"}
    started = time.monotonic()
    with _client(config, client / "仅信任本次 CA", ca) as (tools, call):
        assert set(tools) == {"analysis__" + verb for verb in "discover group list result export".split()}
        assert _payload(call("list")) == {"graphs": [], "capsules": []}
        result = _payload(call("group", csv=CSV, **columns))
        ids = _read_groups(result)
        record_property("codex_tls_result_seconds", round(time.monotonic() - started, 2))

    # A new CA with the same subject name must not authenticate this gateway.
    other = tmp_path_factory.mktemp("other-root")
    tls_rotate(other)
    _reject_untrusted(config, client / "错误 CA", other / "tls/ca.pem")
    _reject_untrusted(config, client / "未继承上次信任")
    assert admin.get("/api/mcp-service").json()["capability"]["effective_key_id"] == key_id

    issued = cli("mcp-token", "issue", "--account", "alice", "--scope", "@results")
    readonly = issued["mcp_config"]["mcpServers"]["operonsi"]
    assert readonly["url"] == config["url"]
    admin.post("/api/mcp-service", json={"key_id": issued["key_id"]}).raise_for_status()
    cli("mcp-token", "revoke", key_id)
    started = time.monotonic()
    with _client(readonly, client / "只读恢复", ca) as (tools, call):
        assert set(tools) == {"analysis__list", "analysis__result", "analysis__export"}
        match, = _payload(call("list", **columns))["matches"]
        assert (match["capsule_id"], match["run_id"]) == (ids["capsule"], ids["run"])
        assert _payload(call("result", **ids)) == result
        bundle = _payload(call("export", **ids))
        assert bundle["result_sha256"] == result["result_sha256"]
        record_property("codex_tls_recovery_seconds", round(time.monotonic() - started, 2))
        cli("mcp-token", "revoke", issued["key_id"])
        with pytest.raises(RuntimeError, match="401|Unauthorized"):
            call("list")

    assert admin.post("/mcp", headers=readonly["headers"], json={}).status_code == 401
    with pytest.raises(RuntimeError, match="401|Unauthorized"):
        with _client(readonly, client / "撤销后重连", ca):
            pytest.fail("Codex reconnected with a revoked key")
    assert cli("analysis", "list") == {"graphs": [], "capsules": []}
    cli("logout")
    cli("login", "--user", "alice", "--password-stdin", stdin="Alice-Test-12345\n")
    capsule, = cli("analysis", "list")["capsules"]
    assert capsule["capsule_id"] == ids["capsule"] and capsule["runs"] == [ids["run"]]
    assert cli("analysis", "export", "--capsule", ids["capsule"], "--run", ids["run"]) == bundle
