import importlib

import pytest

from operonsi import mcp_compat


def test_installed_sdk_is_supported():
    pytest.importorskip("mcp")
    report = mcp_compat.probe()
    assert report.present, report.describe()
    assert report.ok, report.describe()
    assert report.content_ops_available


def test_missing_sdk_reports_structured_error(monkeypatch):
    real = importlib.import_module

    def fake(name):
        if name.startswith("mcp"):
            raise ModuleNotFoundError(name)
        return real(name)

    def no_version():
        raise RuntimeError("metadata unavailable")

    report = mcp_compat.probe(import_module=fake, version_lookup=no_version)
    assert not report.present
    assert not report.ok
    with pytest.raises(mcp_compat.McpSdkIncompatible) as error:
        mcp_compat.require(report)
    assert error.value.code == "mcp_sdk_incompatible"
    assert "mcp>=1.20,<2" in str(error.value)


def test_version_outside_range_is_rejected():
    report = mcp_compat.classify(version_text="2.1.0", types_module=None, server_module=None)
    assert report.version == (2, 1, 0)
    assert not report.in_range
    with pytest.raises(mcp_compat.McpSdkIncompatible):
        mcp_compat.require(report)


def test_content_types_are_detected_from_the_types_module():
    class Types:
        Content = object
        TextContent = object
        ImageContent = object

    class Server:
        run = object
        create_initialization_options = object

    report = mcp_compat.classify(version_text="1.30.0", types_module=Types, server_module=Server)
    assert report.content_types == ("Content", "TextContent", "ImageContent")
    assert report.content_ops_available
    assert report.ok


def test_lowlevel_members_gate_startup():
    class Server:
        run = object

    report = mcp_compat.classify(version_text="1.30.0", types_module=object(), server_module=Server)
    assert report.lowlevel_missing == ("create_initialization_options",)
    assert not report.ok


def test_version_parsing_tolerates_dev_suffixes():
    assert mcp_compat._parse_version("1.30.0.dev0") == (1, 30, 0)
    assert mcp_compat._parse_version("") is None
