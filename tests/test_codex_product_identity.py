"""Live Codex MCP client checks for the product identity."""

import pytest

from operonsi import __version__
from test_analysis_http_mcp import gateway
from test_codex_mcp_live import _codex, _payload, native_client


@native_client
@pytest.mark.parametrize("gateway", [("version.version", False)], indirect=True)
def test_codex_reads_the_same_build_as_the_root_and_cannot_choose_a_protocol(gateway, tmp_path_factory):
    config, admin, cli, _ = gateway
    directory = tmp_path_factory.mktemp("codex-version")
    with _codex(config, directory, family="version") as (tools, call):
        assert set(tools) == {"version__version"}
        reported = _payload(call("version"))
        assert call("version", protocol="capsule/1")["isError"]
        assert _payload(call("version")) == reported
        assert "protocol" not in tools["version__version"]["description"].lower()

    status = admin.get("/api/status").raise_for_status().json()["product"]
    assert reported == cli("version") == {
        "product": __version__, "build": status["build"], "data_schema": "data/1",
    }
