"""Root-state and landing-pad rules of the three-product split.

Design: ``docs/design/PRODUCT-SPLIT-2026-12-11.md``.  These tests pin the two
decisions the installer depends on:

* first-run versus already-used is decided by the root product only
  (``gateway.json`` or ``root_id``) and never by the tree registry or the
  installer receipt;
* a remote target is reached only through a landing pad the user prepared by
  hand, and a malformed pad is rejected before any connection is attempted.

Every check in :mod:`operonsi.root_state` is read-only; the tests assert that too.
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import pytest

from operonsi import root_state

HEX32 = "0123456789abcdef0123456789abcdef"


def _write_json(path, payload):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


def _snapshot(root):
    """Every entry under ``root`` with size and mtime, to prove reads are pure."""
    entries = []
    for path in sorted(root.rglob("*")):
        info = path.stat()
        entries.append((path.relative_to(root).as_posix(), info.st_size,
                        info.st_mtime_ns))
    return entries


def _landing_pad(**overrides):
    pad = {
        "schema": "landing-pad/1",
        "root_fp": "root:" + HEX32,
        "username": "operonsi",
        "host": "10.0.0.7",
        "port": 22,
        "key_path": "/home/operonsi/.operonsi/authorized.pub",
        "managed_root": "/home/operonsi/.operonsi/managed",
        "protocol": "ssh",
    }
    pad.update(overrides)
    return pad


# ---------------------------------------------------------------------------
# first run versus already used
# ---------------------------------------------------------------------------


def test_landing_pad_field_set_matches_schema():
    assert root_state.LANDING_PAD_SCHEMA == "landing-pad/1"
    assert root_state.LANDING_PAD_FIELDS == (
        "root_fp", "username", "host", "port", "key_path", "managed_root",
        "protocol")
    assert root_state.LANDING_PAD_CODES == (
        "landing_pad_missing", "landing_pad_invalid", "landing_pad_unreachable")


def test_empty_root_is_not_initialized(tmp_path):
    before = _snapshot(tmp_path)
    assert root_state.root_initialized(tmp_path) is False
    assert root_state.root_fingerprint(tmp_path) is None
    assert _snapshot(tmp_path) == before
    assert not (tmp_path / "data" / "root_id").exists()


def test_gateway_marker_marks_an_initialized_root(tmp_path):
    for relative in root_state.GATEWAY_CANDIDATES:
        root = tmp_path / relative.replace("/", "_").replace(".", "_")
        _write_json(root / relative, {"schema": 1, "pid": 4242})
        assert root_state.root_initialized(root) is True, relative


def test_root_id_marker_marks_an_initialized_root(tmp_path):
    for relative in root_state.ROOT_ID_CANDIDATES:
        root = tmp_path / relative.replace("/", "_")
        path = root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("7f3c\n", encoding="utf-8")
        assert root_state.root_initialized(root) is True, relative


def test_live_gateway_record_outside_the_install_root_counts(tmp_path):
    # Today ensure_gateway() writes the process record into the managed pool,
    # not into the install root; the installer passes that location explicitly.
    pool = tmp_path / "pool"
    _write_json(pool / "gateway.json", {"schema": 1, "pid": 4242})
    root = tmp_path / "install-root"
    assert root_state.root_initialized(root, gateway_state=pool) is True
    decision = root_state.first_run(root, gateway_state=pool)
    assert decision["mode"] == "add_tree"
    assert decision["reason"] == "gateway_present"
    assert decision["gateway"] == str(pool / "gateway.json")


def test_legacy_tree_markers_do_not_make_a_first_run(tmp_path):
    # trees.json and the installer receipts describe trees, not the root.
    _write_json(tmp_path / "trees.json", {"schema": "operonsi-trees/1", "trees": []})
    _write_json(tmp_path / "data" / "installation.json", {"install_root": str(tmp_path)})
    _write_json(tmp_path / "root" / "installation.json", {"install_root": str(tmp_path)})
    assert root_state.root_initialized(tmp_path) is False
    decision = root_state.first_run(tmp_path)
    assert decision["mode"] == "first_install"
    assert decision["reason"] == "no_marker"
    assert decision["actions"] == list(root_state.FIRST_INSTALL_ACTIONS)


def test_empty_root_id_file_is_not_an_identity(tmp_path):
    path = tmp_path / "data" / "root_id"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("   \n", encoding="utf-8")
    assert root_state.root_initialized(tmp_path) is False
    assert root_state.read_root_id(tmp_path) is None


def test_first_run_first_install_plan(tmp_path):
    decision = root_state.first_run(tmp_path)
    assert decision["root"] == str(tmp_path)
    assert decision["initialized"] is False
    assert decision["mode"] == "first_install"
    assert decision["gateway"] is None
    assert decision["root_id_file"] is None
    assert decision["root_fp"] is None
    assert decision["actions"] == ["create_root", "install_tree", "start_gateway"]


def test_first_run_add_tree_never_restarts_the_gateway(tmp_path):
    _write_json(tmp_path / "gateway.json", {"schema": 1, "pid": 4242})
    decision = root_state.first_run(tmp_path)
    assert decision["mode"] == "add_tree"
    assert decision["reason"] == "gateway_present"
    assert decision["actions"] == ["install_tree"]
    assert "start_gateway" not in decision["actions"]


def test_first_run_reports_which_marker_decided_it(tmp_path):
    path = tmp_path / "data" / "root_id"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("7f3c\n", encoding="utf-8")
    decision = root_state.first_run(tmp_path)
    assert decision["reason"] == "root_id_present"
    assert decision["gateway"] is None
    assert decision["root_id_file"] == str(path)


def test_gateway_marker_wins_over_root_id(tmp_path):
    _write_json(tmp_path / "gateway.json", {"schema": 1, "pid": 4242})
    path = tmp_path / "data" / "root_id"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("7f3c\n", encoding="utf-8")
    assert root_state.first_run(tmp_path)["reason"] == "gateway_present"


def test_root_fingerprint_is_stable_and_root_scoped(tmp_path):
    one = tmp_path / "one"
    two = tmp_path / "two"
    for root in (one, two):
        (root / "data").mkdir(parents=True)
        (root / "data" / "root_id").write_text("7f3c\n", encoding="utf-8")
    first = root_state.root_fingerprint(one)
    assert first == root_state.root_fingerprint(one)
    assert first is not None and first.startswith("root:")
    assert len(first) == len("root:") + 32
    # Same identity, different install roots: different fingerprints.
    assert first != root_state.root_fingerprint(two)


def test_first_run_is_read_only(tmp_path):
    before = _snapshot(tmp_path)
    for _ in range(2):
        root_state.first_run(tmp_path)
    assert _snapshot(tmp_path) == before
    assert list(tmp_path.iterdir()) == []


def test_root_fingerprint_agrees_with_tree_registry(tmp_path):
    registry = pytest.importorskip("operonsi.tree_registry")
    function = getattr(registry, "root_fingerprint", None)
    if function is None:
        pytest.skip("operonsi.tree_registry.root_fingerprint was renamed")
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "root_id").write_text("7f3c\n", encoding="utf-8")
    try:
        expected = function(tmp_path)
    except Exception as exc:  # pragma: no cover - registry is owned elsewhere
        pytest.skip(f"tree_registry signature changed: {exc}")
    assert root_state.root_fingerprint(tmp_path) == expected


# ---------------------------------------------------------------------------
# landing pad
# ---------------------------------------------------------------------------


def test_valid_landing_pad_passes_structure_checks(tmp_path):
    path = _write_json(tmp_path / "landing-pad.json", _landing_pad())
    result = root_state.landing_pad_validate(path)
    assert result["ok"] is True
    assert result["code"] is None
    assert result["errors"] == []
    assert result["schema"] == "landing-pad/1"
    assert result["pad"]["port"] == 22
    assert result["pad"]["host"] == "10.0.0.7"


def test_valid_landing_pad_with_local_path_checks(tmp_path):
    key = tmp_path / "authorized.pub"
    key.write_text("ssh-ed25519 AAAA test\n", encoding="utf-8")
    managed = tmp_path / "managed"
    managed.mkdir()
    path = _write_json(tmp_path / "landing-pad.json", _landing_pad(
        key_path=str(key), managed_root=str(managed)))
    result = root_state.landing_pad_validate(path, check_paths=True)
    assert result["ok"] is True, result["errors"]
    assert result["pad"]["key_path"] == str(key)
    assert result["pad"]["managed_root"] == str(managed)


def test_numeric_string_port_is_normalized(tmp_path):
    path = _write_json(tmp_path / "pad.json", _landing_pad(port="2222"))
    result = root_state.landing_pad_validate(path)
    assert result["ok"] is True
    assert result["pad"]["port"] == 2222


def test_extra_landing_pad_keys_are_ignored(tmp_path):
    path = _write_json(tmp_path / "pad.json", _landing_pad(
        note="prepared by hand", gateway_state="/home/operonsi/.operonsi/gateway"))
    assert root_state.landing_pad_validate(path)["ok"] is True


def test_missing_landing_pad(tmp_path):
    result = root_state.landing_pad_validate(tmp_path / "absent.json")
    assert result["ok"] is False
    assert result["code"] == "landing_pad_missing"
    assert result["errors"][0]["code"] == "file_missing"
    assert result["pad"] is None


def test_landing_pad_path_that_is_a_directory(tmp_path):
    result = root_state.landing_pad_validate(tmp_path)
    assert result["code"] == "landing_pad_missing"


def test_landing_pad_invalid_json(tmp_path):
    path = tmp_path / "pad.json"
    path.write_text("{not json", encoding="utf-8")
    result = root_state.landing_pad_validate(path)
    assert result["ok"] is False
    assert result["code"] == "landing_pad_invalid"
    assert result["errors"][0]["code"] == "not_json"


def test_landing_pad_document_must_be_an_object(tmp_path):
    path = _write_json(tmp_path / "pad.json", ["landing-pad/1"])
    result = root_state.landing_pad_validate(path)
    assert result["code"] == "landing_pad_invalid"
    assert result["errors"][0]["code"] == "not_object"


@pytest.mark.parametrize("field", root_state.LANDING_PAD_FIELDS)
def test_landing_pad_missing_field(tmp_path, field):
    pad = _landing_pad()
    del pad[field]
    path = _write_json(tmp_path / "pad.json", pad)
    result = root_state.landing_pad_validate(path)
    assert result["ok"] is False
    assert result["code"] == "landing_pad_invalid"
    assert any(error["field"] == field and error["code"] == "field_missing"
               for error in result["errors"]), result["errors"]


@pytest.mark.parametrize(("field", "value", "code"), [
    ("schema", "landing-pad/2", "schema_unsupported"),
    ("schema", None, "schema_unsupported"),
    ("root_fp", "root:" + HEX32.upper(), "root_fp_invalid"),
    ("root_fp", "tf-" + HEX32, "root_fp_invalid"),
    ("root_fp", "root:short", "root_fp_invalid"),
    ("username", "", "field_invalid"),
    ("username", "op eron", "field_invalid"),
    ("username", "operonsi@10.0.0.7", "field_invalid"),
    ("host", "", "field_invalid"),
    ("host", "operonsi@10.0.0.7", "field_invalid"),
    ("host", "ssh://10.0.0.7", "field_invalid"),
    ("host", "-oProxyCommand=x", "field_invalid"),
    ("port", 0, "field_invalid"),
    ("port", 65536, "field_invalid"),
    ("port", "abc", "field_invalid"),
    ("port", True, "field_invalid"),
    ("key_path", "relative/authorized.pub", "field_invalid"),
    ("key_path", "", "field_invalid"),
    ("managed_root", "managed", "field_invalid"),
    ("managed_root", "", "field_invalid"),
    ("protocol", "telnet", "protocol_unsupported"),
    ("protocol", "ssh2", "protocol_unsupported"),
])
def test_landing_pad_invalid_values(tmp_path, field, value, code):
    path = _write_json(tmp_path / "pad.json", _landing_pad(**{field: value}))
    result = root_state.landing_pad_validate(path)
    assert result["ok"] is False, (field, value)
    assert result["code"] == "landing_pad_invalid"
    assert any(error["field"] == field and error["code"] == code
               for error in result["errors"]), result["errors"]


def test_landing_pad_missing_key_is_reported_only_with_path_checks(tmp_path):
    path = _write_json(tmp_path / "pad.json", _landing_pad(
        key_path=str(tmp_path / "no-such.pub")))
    # Structure alone is fine: the gateway must not read the far machine's
    # filesystem to validate the contract.
    assert root_state.landing_pad_validate(path)["ok"] is True
    result = root_state.landing_pad_validate(path, check_paths=True)
    assert result["ok"] is False
    assert result["code"] == "landing_pad_invalid"
    assert any(error["field"] == "key_path" and error["code"] == "key_missing"
               for error in result["errors"]), result["errors"]


def test_landing_pad_managed_root_must_be_a_directory(tmp_path):
    managed = tmp_path / "managed"
    managed.write_text("not a directory", encoding="utf-8")
    path = _write_json(tmp_path / "pad.json", _landing_pad(managed_root=str(managed)))
    result = root_state.landing_pad_validate(path, check_paths=True)
    assert result["code"] == "landing_pad_invalid"
    assert any(error["field"] == "managed_root"
               and error["code"] == "path_not_writable"
               for error in result["errors"]), result["errors"]


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX permissions only")
def test_landing_pad_managed_root_must_be_writable(tmp_path):
    if getattr(os, "geteuid", lambda: 0)() == 0:
        pytest.skip("root can write read-only directories")
    managed = tmp_path / "managed"
    managed.mkdir()
    managed.chmod(0o555)
    try:
        path = _write_json(tmp_path / "pad.json",
                           _landing_pad(managed_root=str(managed)))
        result = root_state.landing_pad_validate(path, check_paths=True)
        assert result["code"] == "landing_pad_invalid"
        assert any(error["field"] == "managed_root"
                   and error["code"] == "path_not_writable"
                   for error in result["errors"]), result["errors"]
    finally:
        managed.chmod(0o755)


def test_landing_pad_validation_is_read_only(tmp_path):
    key = tmp_path / "authorized.pub"
    key.write_text("ssh-ed25519 AAAA test\n", encoding="utf-8")
    managed = tmp_path / "managed"
    managed.mkdir()
    path = _write_json(tmp_path / "pad.json", _landing_pad(
        key_path=str(key), managed_root=str(managed)))
    before = _snapshot(tmp_path)
    for check_paths in (False, True):
        root_state.landing_pad_validate(path, check_paths=check_paths)
    assert _snapshot(tmp_path) == before


def test_landing_pad_errors_carry_field_code_message(tmp_path):
    path = _write_json(tmp_path / "pad.json", _landing_pad(port=0))
    result = root_state.landing_pad_validate(path)
    assert result["errors"]
    for error in result["errors"]:
        assert set(error) == {"field", "code", "message"}
        assert isinstance(error["message"], str) and error["message"]
