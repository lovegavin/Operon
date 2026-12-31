"""Application releases carry the fixed interpreter from docs/protocol/capsule-run.md."""

from __future__ import annotations

import hashlib
import io
import json
import shutil
import zipfile
from pathlib import Path

import pytest

from scripts import install_server, package_release


def _snapshot_source(temporary) -> Path:
    """Copy the packaged trees so concurrent edits cannot change the input."""
    source = Path(temporary) / "source"
    source.mkdir(parents=True, exist_ok=True)
    ignore = shutil.ignore_patterns("__pycache__", "*.pyc")
    for name in ("LICENSE", "NOTICE"):
        shutil.copyfile(package_release.repo_root() / name, source / name)
    for name in ("operonsi", "operonsi_sdk", "src", "THIRD_PARTY_NOTICES"):
        shutil.copytree(package_release.repo_root() / name, source / name, ignore=ignore)
    scripts = source / "scripts"
    scripts.mkdir(parents=True, exist_ok=True)
    for name in ("host_entry.py", "install_server.py", "package_release.py", "portable_tables.py", "tables_entry.py"):
        shutil.copy2(package_release.repo_root() / "scripts" / name, scripts / name)
    return source


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    source = _snapshot_source(tmp_path_factory.mktemp("snapshot"))
    output = tmp_path_factory.mktemp("release-output")
    first = package_release.build_release(source=source, build=1, out_dir=output)
    second_output = tmp_path_factory.mktemp("release-output-2")
    second = package_release.build_release(source=source, build=1, out_dir=second_output)
    return first, second


def _read_zip(path: Path) -> zipfile.ZipFile:
    return zipfile.ZipFile(io.BytesIO(Path(path).read_bytes()))


def test_build_is_deterministic(built):
    first, second = built
    left = Path(first["path"]).read_bytes()
    right = Path(second["path"]).read_bytes()
    assert hashlib.sha256(left).hexdigest() == hashlib.sha256(right).hexdigest()
    sums = Path(first["sums"]).read_text(encoding="utf-8")
    assert sums == Path(second["sums"]).read_text(encoding="utf-8")


def test_manifest_describes_the_payload(built):
    first, _ = built
    with _read_zip(first["path"]) as archive:
        document = json.loads(archive.read("release.json").decode("utf-8"))
        names = set(archive.namelist())
        version = archive.read("operonsi/_version.txt").decode("utf-8").strip()
        build_module = archive.read("operonsi/__build__.py").decode("utf-8")
    assert document["schema"] == "release/1"
    assert document["product"] == "operonsi"
    assert document["version"] == "1.1.1"
    assert document["build"] == 1
    assert document["data_schema"] == "data/1"
    assert document["entry"] == "scripts/host_entry.py"
    assert version == "1.1.1"
    assert "BUILD = 1" in build_module
    assert set(document) == {"product", "version", "schema", "build", "data_schema", "built_at", "entry", "files"}
    assert "operonsi/capsules/interpreter.py" in names
    assert "operonsi/capsules/frozen.py" in names
    assert "operonsi/capsules/sources.py" in names
    assert "operonsi/protocols.py" not in names
    assert not any(name.startswith("operonsi/slots/") or name.endswith(".opslot") for name in names)
    assert [entry["path"] for entry in document["files"]] == sorted(
        entry["path"] for entry in document["files"]
    )
    for entry in document["files"]:
        assert set(entry) == {"path", "sha256", "mode"}
        assert len(entry["sha256"]) == 64
        assert entry["mode"] in ("0644", "0755")
    assert not any(name.startswith("docs/") for name in names)
    assert not any("__pycache__" in name for name in names)
    assert "scripts/host_entry.py" in names
    assert "scripts/install_server.py" in names
    assert {"scripts/portable_tables.py", "scripts/tables_entry.py", "operonsi/table_wheel.py"} <= names
    assert "operonsi/root_cli.py" in names
    assert "operonsi/builtin.json" in names
    assert "operonsi_sdk/protocol.py" in names
    assert "src/web/service.py" in names
    assert not any(name.startswith("library/") for name in names)


def test_checksums_file_matches_archive(built):
    first, _ = built
    line = Path(first["path"]).with_name("SHA256SUMS").read_text(encoding="utf-8").strip()
    digest, name = line.split()
    assert name == Path(first["path"]).name
    assert digest == hashlib.sha256(Path(first["path"]).read_bytes()).hexdigest()


def test_check_release_accepts_fresh_archive_and_rejects_tampering(built, tmp_path):
    first, _ = built
    accepted = package_release.check_release(Path(first["path"]))
    assert accepted["build"] == 1
    assert accepted["sha256"] == hashlib.sha256(Path(first["path"]).read_bytes()).hexdigest()

    tampered = tmp_path / "tampered.zip"
    with _read_zip(first["path"]) as source:
        members = {name: source.read(name) for name in source.namelist()}
    members["operonsi/version.py"] = members["operonsi/version.py"] + b"\n# tampered\n"
    with zipfile.ZipFile(tampered, "w") as out:
        for name, content in members.items():
            out.writestr(name, content)
    with pytest.raises(SystemExit):
        package_release.check_release(tampered)


@pytest.mark.parametrize("change", ["protocols", "protocol_version", "slot", "interpreter", "absent",
                                    "scripts/portable_tables.py", "scripts/tables_entry.py", "operonsi/table_wheel.py",
                                    "operonsi/capsules/sources.py", "operonsi/analysis_catalog.py",
                                    "duplicate", "undeclared", "member", "build"])
def test_check_and_install_refuse_an_invalid_application_before_writing(built, tmp_path, change):
    with _read_zip(built[0]["path"]) as source:
        document = json.loads(source.read("release.json"))
    if change in {"protocols", "protocol_version", "slot", "interpreter"}:
        document[change] = 1
    elif change == "build":
        document["build"] = True
    elif change.endswith(".py"):
        document["files"] = [item for item in document["files"] if item["path"] != change]
    elif change == "absent":
        document["files"] = [item for item in document["files"] if item["path"] != "operonsi/capsules/interpreter.py"]
    elif change == "duplicate":
        document["files"].append(document["files"][0])
    elif change == "member":
        document["files"][0]["slot"] = "old"
    target = tmp_path / "bad.zip"
    with _read_zip(built[0]["path"]) as source, zipfile.ZipFile(target, "w") as dest:
        dest.writestr("release.json", json.dumps(document))
        for item in {entry["path"] for entry in document["files"]}:
            dest.writestr(item, source.read(item))
        if change == "undeclared":
            dest.writestr("extra", b"unexpected")
    with pytest.raises(SystemExit):
        package_release.check_release(target)
    directory = tmp_path / "install"
    with pytest.raises(install_server.InstallerError) as caught:
        install_server.install(target, directory)
    assert caught.value.code == "package_invalid"
    assert not directory.exists()


def test_build_writes_stable_version_files(tmp_path):
    source = _snapshot_source(tmp_path / "snapshot")
    report = package_release.build_release(source=source, build=7, out_dir=tmp_path / "out")
    assert Path(report["path"]).name == "operonsi-1.1.1-7.zip"
    assert report["build"] == 7
    assert report["files"] > 100
    with _read_zip(report["path"]) as archive:
        assert archive.read("operonsi/__build__.py").decode("utf-8").strip().endswith("BUILD = 7")
