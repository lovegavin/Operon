"""Private-network deployment under docs/protocol/remote-connection.md."""

import hashlib
import io
import json
import os
import secrets
import socket
import ssl
from types import SimpleNamespace

import httpx
import pytest

from operonsi import entry, lan_addresses, mcp_service
from operonsi.accounts import Accounts
from test_host_service import _call, _port


def test_active_private_interfaces_only(monkeypatch):
    interfaces = {"lo": ["127.0.0.1", "10.255.255.255"], "lan": ["192.168.3.4", "fd01::2"],
                  "vpn": ["10.0.0.1"], "down": ["10.2.3.4"], "other": ["169.254.12.1", "203.0.113.2", "fe80::5%1"]}
    monkeypatch.setattr(lan_addresses.psutil, "net_if_addrs", lambda: {
        k: [SimpleNamespace(family=socket.AF_INET6 if ":" in v else socket.AF_INET, address=v)
            for v in values] for k, values in interfaces.items()})
    monkeypatch.setattr(lan_addresses.psutil, "net_if_stats", lambda: {
        k: SimpleNamespace(isup=k != "down") for k in interfaces})
    monkeypatch.setattr(lan_addresses, "_primary", lambda family: "192.168.3.4" if family == socket.AF_INET else "::")
    assert lan_addresses.lan_addresses() == ["192.168.3.4", "10.0.0.1", "fd01::2"]


@pytest.mark.parametrize("host", ["127.0.0.1", "localhost", "[::1]", "192.168.2.1", "example.org"])
def test_refuse_plaintext_before_reading_credentials(host, monkeypatch):
    url = f"http://{host}:8765"
    with pytest.raises(ValueError, match="HTTPS"):
        mcp_service.client_config("test", url + "/mcp")
    source = io.StringIO("unread\n")
    monkeypatch.setattr("sys.stdin", source)
    assert entry.main(["--url", url, "--user", "admin", "--password-stdin", "status"]) == 2
    assert source.tell() == 0


def test_private_start_tls_and_authentication(tmp_path, monkeypatch, capsys):
    for name in ("OPERONSI_DATA", "OPERONSI_ROOT", "OPERONSI_SECRETS"):
        monkeypatch.delenv(name, raising=False)
    port = _port()
    password = secrets.token_urlsafe(32) + "5Ra!"
    accounts = Accounts(tmp_path / "data", tmp_path / "secrets")
    accounts.mint_bootstrap_token()
    initial = accounts.bootstrap("owner")
    accounts.change_password("owner", initial["password"], password)
    try:
        report = _call(tmp_path, "start", "--port", str(port), password=password)
        addresses = lan_addresses.lan_addresses() + ["127.0.0.1"]
        live = json.loads(mcp_service.endpoint_path(tmp_path).read_bytes())
        assert live["addresses"] == addresses
        url = mcp_service.public_origin(addresses[0], port)
        assert url in report and live["url"] == url + "/mcp"
        trust = tmp_path / "data/OperonSI-Trust.cer"
        assert hashlib.sha256(ssl.PEM_cert_to_DER_cert(trust.read_text())).hexdigest().upper() in report
        context = ssl.create_default_context(cafile=str(trust))
        with httpx.Client(trust_env=False, verify=context, timeout=5) as web:
            for host in addresses:
                target = mcp_service.public_origin(host, port)
                assert web.get(target + "/ready").is_success
                assert web.post(target + "/mcp", json={}).status_code == 401
                assert web.get(target + "/api/status").json()["authenticated"] is False
        with pytest.raises(httpx.ConnectError, match="CERTIFICATE_VERIFY_FAILED"):
            httpx.get(url + "/ready", trust_env=False)
        with pytest.raises(httpx.TransportError):
            httpx.get(url.replace("https:", "http:") + "/ready", trust_env=False, timeout=3)
        monkeypatch.setenv("NO_PROXY", "*")
        monkeypatch.setenv("no_proxy", "*")
        monkeypatch.setattr("sys.stdin", io.StringIO(password + "\n"))
        assert entry.main(["--url", url, "--ca-file", str(trust), "--user", "owner",
                           "--password-stdin", "status"]) == 0
        assert json.loads(capsys.readouterr().out)["listeners"]["studio"]["url"] == url
    finally:
        _call(tmp_path, "stop", password=password)
