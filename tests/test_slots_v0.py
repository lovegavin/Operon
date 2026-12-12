"""C2 slot product: manifest, package, install/uninstall/list/resolve."""

from __future__ import annotations

import json
import zipfile
from pathlib import Path

import pytest

from operon.slots import (
    SlotError,
    build_slot_package,
    install_slot,
    list_slots,
    read_slot_package,
    resolve_slot,
    slot_path,
    uninstall_slot,
)
from operon.slots.package import payload_digest

SLOT_ID = "slot-manifest/1"


def _manifest(name="align", version="1.0.0", protocol=None, **overrides):
    major = int(version.split(".")[0])
    document = {
        "schema": SLOT_ID,
        "name": name,
        "version": version,
        "protocol": major if protocol is None else protocol,
        "sdk": {"required": "operator-sdk/1"},
        "entry": {"command": ["python", "-m", "slot_main"], "mode": "stdio"},
        "capabilities": ["align"],
        "stateful": False,
        "limits": {"max_seconds": 60, "max_memory_mb": 256, "max_output_mb": 8},
        "created_at": "2026-12-12T00:00:00Z",
        "built_by": "tests",
    }
    document.update(overrides)
    return document


def _source(tmp_path, *, files=None, **manifest_overrides):
    source = tmp_path / "source"
    payload = source / "payload"
    payload.mkdir(parents=True, exist_ok=True)
    for relative, data in (files or {"slot_main.py": b"print('ok')\n"}).items():
        target = payload / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
    (source / "slot-manifest.json").write_text(
        json.dumps(_manifest(**manifest_overrides)), encoding="utf-8"
    )
    return source


def _read_manifest(root, name="align", version="1.0.0"):
    return json.loads((slot_path(root, name, version) / "slot-manifest.json").read_text())


def test_install_from_directory_writes_layout_index_and_lists(tmp_path):
    data = tmp_path / "data"
    source = _source(tmp_path)
    result = install_slot(data, source)

    assert result["name"] == "align"
    assert result["version"] == "1.0.0"
    assert result["protocol"] == 1
    assert result["sdk"] == "operator-sdk/1"
    assert len(result["digest"]) == 64
    assert result["replaced"] is False

    installed = slot_path(data, "align", "1.0.0")
    assert (installed / "slot-manifest.json").is_file()
    assert (installed / "payload" / "slot_main.py").read_bytes() == b"print('ok')\n"
    digest_text = (installed / "package.sha256").read_text(encoding="ascii").strip()
    assert digest_text == result["digest"]

    entries = list_slots(data)
    assert [(entry["name"], entry["version"], entry["protocol"]) for entry in entries] == [
        ("align", "1.0.0", 1)
    ]
    index = json.loads((data / "slots" / "index.json").read_text(encoding="utf-8"))
    assert index["schema"] == "slot-index/1"
    assert index["slots"][0]["version"] == "1.0.0"


def test_install_from_opslot_package_roundtrips_digest(tmp_path):
    data = tmp_path / "data"
    package = build_slot_package(_source(tmp_path))
    built = Path(package["path"])
    assert built.suffix == ".opslot"
    assert read_slot_package(built)["manifest"]["name"] == "align"

    result = install_slot(data, built, expected_sha256=package["digest"])
    assert result["digest"] == package["digest"]
    assert json.loads((data / "slots" / "index.json").read_text(encoding="utf-8"))["slots"][0][
        "digest"
    ] == package["digest"]


def test_duplicate_install_needs_replace_and_replace_swaps_payload(tmp_path):
    data = tmp_path / "data"
    install_slot(data, _source(tmp_path, files={"slot_main.py": b"print('v1')\n"}))

    with pytest.raises(SlotError) as caught:
        install_slot(data, _source(tmp_path, files={"slot_main.py": b"print('v2')\n"}))
    assert caught.value.code == "slot_exists"

    result = install_slot(
        data,
        _source(tmp_path, files={"slot_main.py": b"print('v2')\n"}),
        replace=True,
    )
    assert result["replaced"] is True
    assert (slot_path(data, "align", "1.0.0") / "payload" / "slot_main.py").read_bytes() == b"print('v2')\n"


def test_manifest_errors_carry_field_names(tmp_path):
    cases = [
        ({"schema": "slot-manifest/2"}, "schema"),
        ({"protocol": 2}, "protocol"),
        ({"sdk": {"required": "operator-sdk/2"}}, "sdk.required"),
        ({"built_by": ""}, "built_by"),
        ({"entry": {"command": ["python", "-m", "missing_module"], "mode": "stdio"}}, "entry.command"),
        ({"entry": {"command": ["missing_tool"], "mode": "stdio"}}, "entry.command"),
    ]
    for overrides, field in cases:
        data = tmp_path / "data"
        source = _source(tmp_path, **overrides)
        with pytest.raises(SlotError) as caught:
            install_slot(data, source)
        assert caught.value.code == "slot_manifest_invalid", overrides
        assert caught.value.field == field, overrides
        assert not slot_path(data, "align", "1.0.0").exists()


def test_limits_are_checked_against_root_ceilings(tmp_path):
    data = tmp_path / "data"
    with pytest.raises(SlotError) as caught:
        install_slot(
            data,
            _source(tmp_path, limits={"max_seconds": 600, "max_memory_mb": 256}),
            ceilings={"max_seconds": 300},
        )
    assert caught.value.code == "slot_manifest_invalid"
    assert caught.value.field == "limits.max_seconds"


def test_expected_digest_mismatch_and_tampered_package_are_rejected(tmp_path):
    data = tmp_path / "data"
    source = _source(tmp_path)
    with pytest.raises(SlotError) as caught:
        install_slot(data, source, expected_sha256="0" * 64)
    assert caught.value.code == "slot_package_invalid"

    package = build_slot_package(source)
    tampered = tmp_path / "tampered.opslot"
    with zipfile.ZipFile(package["path"]) as source_zip:
        members = {info.filename: source_zip.read(info.filename) for info in source_zip.infolist()}
    members["payload/slot_main.py"] = b"print('tampered')\n"
    with zipfile.ZipFile(tampered, "w") as archive:
        for name in sorted(members):
            archive.writestr(name, members[name])
    with pytest.raises(SlotError) as caught:
        install_slot(data, tampered)
    assert caught.value.code == "slot_package_invalid"


def test_uninstall_removes_slot_and_refuses_when_a_run_references_it(tmp_path):
    data = tmp_path / "data"
    install_slot(data, _source(tmp_path))

    journal = data / "runs" / "run-1"
    journal.mkdir(parents=True)
    (journal / "journal.json").write_text(
        json.dumps({"capsule": "cap1_x", "slots": [{"name": "align", "version": "1.0.0"}]})
    )
    with pytest.raises(SlotError) as caught:
        uninstall_slot(data, "align", "1.0.0")
    assert caught.value.code == "slot_in_use"

    uninstall_slot(data, "align", "1.0.0", force=True)
    assert not slot_path(data, "align", "1.0.0").exists()
    assert list_slots(data) == []
    with pytest.raises(SlotError) as caught:
        uninstall_slot(data, "align", "1.0.0")
    assert caught.value.code == "slot_not_installed"


def test_resolve_prefers_highest_version_and_honours_protocol_and_range(tmp_path):
    data = tmp_path / "data"
    for version in ("1.0.0", "1.2.0", "2.0.0"):
        install_slot(data, _source(tmp_path, version=version))

    assert resolve_slot(data, "align")["version"] == "2.0.0"
    assert resolve_slot(data, "align", protocol=1)["version"] == "1.2.0"
    assert resolve_slot(data, "align", constraint=">=1.0.0, <2.0.0")["version"] == "1.2.0"
    assert resolve_slot(data, "align", constraint="1.*")["version"] == "1.2.0"
    assert resolve_slot(data, "align", constraint="1.2")["version"] == "1.2.0"

    with pytest.raises(SlotError) as caught:
        resolve_slot(data, "align", protocol=9)
    assert caught.value.code == "slot_protocol_unavailable"
    assert caught.value.detail["alternatives"] == [1, 2]

    with pytest.raises(SlotError) as caught:
        resolve_slot(data, "align", constraint=">=3.0.0")
    assert caught.value.code == "slot_version_unavailable"
    assert caught.value.detail["available"] == ["1.0.0", "1.2.0", "2.0.0"]

    with pytest.raises(SlotError) as caught:
        resolve_slot(data, "zzz")
    assert caught.value.code == "slot_not_installed"


def test_same_name_multiple_versions_share_one_directory(tmp_path):
    data = tmp_path / "data"
    install_slot(data, _source(tmp_path, version="1.0.0"))
    install_slot(data, _source(tmp_path, version="1.1.0"))
    install_slot(data, _source(tmp_path, version="2.0.0", protocol=2))

    entries = list_slots(data, name="align")
    assert [entry["version"] for entry in entries] == ["1.0.0", "1.1.0", "2.0.0"]
    assert entries[2]["protocol"] == 2
    assert _read_manifest(data, version="1.1.0")["version"] == "1.1.0"


def test_payload_digest_is_deterministic_and_ignores_staging(tmp_path):
    data = tmp_path / "data"
    files = {"slot_main.py": b"print('ok')\n", "lib/helper.py": b"X = 1\n"}
    first = install_slot(data, _source(tmp_path, files=files))
    again = payload_digest({"slot_main.py": b"print('ok')\n", "lib/helper.py": b"X = 1\n"})
    assert again == first["digest"]
    staging = data / "slots" / ".staging"
    assert not staging.exists() or not any(staging.iterdir())
    assert [entry["name"] for entry in list_slots(data)] == ["align"]


def test_wildcard_capabilities_require_adapter(tmp_path):
    with pytest.raises(SlotError) as missing:
        build_slot_package(_source(tmp_path / "s1", capabilities=["*"]), out=tmp_path / "out")
    assert missing.value.code == "slot_manifest_invalid"
    assert missing.value.field == "adapter"

    with pytest.raises(SlotError) as stray:
        build_slot_package(
            _source(tmp_path / "s2", adapter="adapters.slot"), out=tmp_path / "out"
        )
    assert stray.value.field == "adapter"

    package = build_slot_package(
        _source(tmp_path / "s3", capabilities=["*"], adapter="adapters.slot"),
        out=tmp_path / "out",
    )
    document = read_slot_package(package["path"])
    assert document["manifest"]["capabilities"] == ["*"]
    assert document["manifest"]["adapter"] == "adapters.slot"
