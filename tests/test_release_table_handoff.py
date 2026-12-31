"""Separate, checked downloads per docs/protocol/{operator-library,asset-library,asset-plan}.md."""

import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import zipfile

from fastapi.testclient import TestClient
import pytest

from operonsi.analysis import table_library
from operonsi.operator_runtime_asset import FILENAME, SHA256, SIZE
from runtime_assets import runtime_path
from operonsi.serve import create_gateway
from operonsi.table_data import REGION_DIGEST, REGION_FILE, REGION_SIZE
from operonsi.table_wheel import ALL, layout, release_bytes, verified
from scripts import build_operator_runtime, build_portable, install_server, portable_tables
from test_release_setup import APP, WHEEL, inputs
from test_release_tables import _cli, _launcher


def test_private_library_uses_separate_public_assets_and_replays_after_removal(
        inputs, tmp_path, capsys, record_property):
    release = tmp_path / "下载"
    release.mkdir()
    csv = build_portable.publish_table_data(release)
    assert csv == {"name": REGION_FILE, "bytes": REGION_SIZE, "sha256": REGION_DIGEST}
    assert build_portable.publish_table_data(release) == csv
    runtime = build_operator_runtime.publish(runtime_path(), release)
    assert runtime == {"filename": FILENAME, "size": SIZE, "sha256": SHA256}
    assert {p.name for p in release.iterdir()} == {REGION_FILE, FILENAME}
    with TestClient(create_gateway(tmp_path / "host", releases_dir=release)) as web:
        listing = web.get("/api/downloads").raise_for_status().json()["files"]
        expected = {REGION_FILE: csv}
        expected[FILENAME] = dict(name=FILENAME, bytes=SIZE, sha256=SHA256)
        for lang, title in (("zh", "算子运行时"), ("en", "Operator runtime")):
            page = web.get("/downloads?lang=" + lang).raise_for_status().text
            assert FILENAME in page and title in page and SHA256 in page
        assert {row["name"] for row in listing} == set(expected)
        for row in listing:
            name = row["name"]
            data = web.get("/downloads/" + name).raise_for_status().content
            assert row == {**expected[name], "platform": "any", "build": 0}
            assert row["sha256"] == hashlib.sha256(data).hexdigest() and row["bytes"] == len(data)
            (tmp_path / name).write_bytes(data)
    local = shutil.copyfile(inputs / WHEEL, tmp_path / WHEEL.name)
    assert set(verified(local)) == layout(ALL)
    root = tmp_path / "安装"
    assert install_server.main(["install", "--source", str(inputs / APP), "--install-root", str(root)]) == 0
    installer = capsys.readouterr().out
    assert "official operator libraries" in installer and ".whl" in installer
    assert "path-to-table-wheel" not in installer and REGION_FILE not in installer
    assert not list(root.rglob(FILENAME)) and "Python runtime" in installer
    assert not list(root.rglob(REGION_FILE)) and not list(root.rglob("table.m49_region"))
    manager = root / "bin" / ("tables.cmd" if os.name == "nt" else "tables")
    result = subprocess.run([manager, "install", WHEEL.name], cwd=tmp_path, capture_output=True,
                            text=True, timeout=40, check=True)
    assert REGION_FILE in result.stdout and REGION_DIGEST in result.stdout
    assert FILENAME in result.stdout and SHA256 in result.stdout
    assert len(list(root.rglob("table.m49_region"))) == 1
    assert not list(root.rglob(REGION_FILE)) and not (root / "data/assets/blobs").exists()
    password = "Offline-Test-8675309"
    install_server.create_admin(root, "alice", password)
    assert _cli(root, "login", "--user", "alice", "--password-stdin", stdin=password + "\n")["logged_in"]
    example = _cli(root, "analysis", "discover", "--operator-id", "table.m49_region")["example"]
    saved = _cli(root, "analysis", "save", "--graph", json.dumps(example["graph"]))
    built = _cli(root, "analysis", "build", "--revision", saved["revision"], "--inputs",
                 json.dumps(example["inputs"]))
    capsule = built["capsule_id"]
    plan, = (root / "data/analysis").glob("*/capsules/*/plan.json")
    frozen = plan.read_bytes()
    files = json.loads(frozen)["files"]
    assert all(Path(name).name != REGION_FILE and REGION_DIGEST != hashlib.sha256(data.encode()).hexdigest()
               for name, data in files.items())
    assert not _cli(root, "analysis", "assets", "--capsule", capsule)["files"][0]["verified"]
    with (tmp_path / REGION_FILE).open("rb") as source:
        result = subprocess.run([_launcher(root, "operonsi"), "--json", "analysis", "stage-file",
                                 "--path", REGION_FILE, "--sha256", REGION_DIGEST, "--csv-stdin"],
                                stdin=source, cwd=tmp_path, capture_output=True, timeout=40, check=True)
    assert json.loads(result.stdout)["created"] and not (root / "data/assets/blobs").exists()
    runtime_file = root / "data/workspaces/alice" / FILENAME
    shutil.copyfile(tmp_path / FILENAME, runtime_file)
    pending, staged = _cli(root, "analysis", "assets", "--capsule", capsule)["files"]
    assert not pending["verified"] and not staged["verified"] and pending["selector"]["sha256"] == SHA256
    linked = _cli(root, "analysis", "link", "--capsule", capsule,
                  "--sources", json.dumps({SHA256: FILENAME, REGION_DIGEST: REGION_FILE}))
    assert [entry["sha256"] for entry in linked["files"]] == [SHA256, REGION_DIGEST]
    verified_runtime, installed = _cli(root, "analysis", "assets", "--capsule", capsule)["files"]
    assert installed["verified"] and verified_runtime["verified"]
    assert runtime_file.samefile(root / "data/assets/blobs" / SHA256)
    subprocess.run([manager, "remove"], cwd=tmp_path, capture_output=True, timeout=40, check=True)
    run = _cli(root, "analysis", "run", "--capsule", capsule)
    assert run["result"].keys() == {"chart", "report"}
    reader = run["steps"][0]
    assert reader["id"] == "regions" and reader["port_sha256"].keys() == {"form", "groups"}
    assert reader["outputs"] == {"groups": [
        {"group": "Africa", "count": 2, "sum": 4, "mean": 2},
        {"group": "Asia", "count": 1, "sum": 4, "mean": 4}]}
    exported = _cli(root, "analysis", "export", "--capsule", capsule, "--run", run["run_id"])
    assert exported["groups_source"] == "regions.groups"
    assert exported["files"].keys() == {"chart.svg", "report.txt"}
    assert run["file_sha256"] == {"chart": exported["files"]["chart.svg"]["sha256"],
                                   "report": exported["files"]["report.txt"]["sha256"]}
    for name, key in (("chart.svg", "chart"), ("report.txt", "report")):
        assert exported["files"][name]["content"] == run["result"][key]
        assert exported["files"][name]["sha256"] == hashlib.sha256(run["result"][key].encode()).hexdigest()
    assert plan.read_bytes() == frozen
    record_property("separate_installer_inputs", json.dumps({
        "table_data": csv, "private_wheel_sha256": build_portable.digest(local),
        "runtime": runtime, "revision": saved["revision"], "capsule": capsule, "plan_sha256": hashlib.sha256(frozen).hexdigest(),
        "staged_only_verified": staged["verified"], "linked_verified": installed["verified"],
        "run_without_wheel": run["run_id"],
        "reader_ports": reader["port_sha256"], "exports": {k: v["sha256"] for k, v in exported["files"].items()},
        "result_sha256": run["result_sha256"],
    }))


@pytest.mark.parametrize("damage", ["not-wheel", "identity", "source", "linked", "empty-metadata",
                                    "operator.md", "validation.json", "asset-plan.json"])
def test_gateway_excludes_even_valid_table_wheels_and_preserves_the_local_file(inputs, tmp_path, damage):
    release = tmp_path / "release"
    release.mkdir()
    good = shutil.copyfile(inputs / WHEEL, release / WHEEL.name)
    bad = good.with_name("operonsi_table_library-9.0.0-py3-none-any.whl") if damage == "identity" else good
    with TestClient(create_gateway(tmp_path / "host", releases_dir=release)) as web:
        def names():
            return [f["name"] for f in web.get("/api/downloads").raise_for_status().json()["files"]]

        original = release_bytes(good, require_region=True)
        assert not names()
        assert web.get("/downloads/" + good.name).status_code == 404
        for lang in ("zh", "en"):
            assert good.name not in web.get("/downloads?lang=" + lang).raise_for_status().text
        assert good.read_bytes() == original
        if damage == "not-wheel":
            bad.write_bytes(b"not a table library")
        elif damage == "identity":
            shutil.copyfile(good, bad)
        elif damage == "linked":
            os.link(good, tmp_path / "hardlink.whl")
        else:
            with zipfile.ZipFile(inputs / WHEEL) as source, zipfile.ZipFile(bad, "w") as target:
                for name in source.namelist():
                    payload = source.read(name)
                    if name == f"library/tables/chart.bar/{damage}":
                        continue
                    if damage == "empty-metadata" and name.endswith("/WHEEL"):
                        payload = b""
                    if damage == "source" and name.endswith("operator.py"):
                        payload += b"\n"
                    target.writestr(name, payload)
        with pytest.raises(ValueError):
            release_bytes(bad, require_region=True)
        assert not names()
        assert web.get("/downloads/" + bad.name).status_code == 404


@pytest.mark.parametrize("encoding", ["utf-8-sig", "utf-16"])
def test_invalid_local_metadata_cannot_block_m49_or_be_installed_or_repaired(
        inputs, tmp_path, monkeypatch, encoding):
    source = tmp_path / "source"
    member = "library/tables/table.m49_region/operator.json"
    bad = tmp_path / WHEEL.name
    shutil.copytree(build_portable.ROOT / "library/tables", source / "library/tables")
    with zipfile.ZipFile(inputs / WHEEL) as original, zipfile.ZipFile(bad, "w") as wheel:
        for name in original.namelist():
            data = original.read(name)
            if name == member:
                data = data.decode("utf-8").encode(encoding)
                (source / name).write_bytes(data)
            wheel.writestr(name, data)
    shutil.copytree(build_portable.ROOT / "assets/tables", source / "assets/tables")
    assert table_library(source / "library/tables")["invalid"] == ["table.m49_region"]
    output = tmp_path / "publish"
    output.mkdir()
    with monkeypatch.context() as env:
        env.setattr(build_portable, "ROOT", source)
        assert build_portable.publish_table_data(output)["sha256"] == REGION_DIGEST
    assert list(output.iterdir()) == [output / REGION_FILE]
    target = tmp_path / "installed" / "tables"
    with pytest.raises(ValueError):
        portable_tables.install(bad, target)
    assert not target.exists()
    portable_tables.install(inputs / WHEEL, target)
    before = {path: path.read_bytes() for path in target.rglob("*") if path.is_file()}
    with pytest.raises(ValueError):
        portable_tables.repair(bad, target)
    assert {path: path.read_bytes() for path in target.rglob("*") if path.is_file()} == before
    assert table_library(target)["state"] == "ready"


def test_m49_build_uses_only_the_independent_asset_and_preserves_other_files(tmp_path, monkeypatch):
    source = tmp_path / "source"
    (source / "assets/tables").mkdir(parents=True)
    shutil.copyfile(build_portable.ROOT / "assets/tables" / REGION_FILE, source / "assets/tables" / REGION_FILE)
    monkeypatch.setattr(build_portable, "ROOT", source)
    out = tmp_path / "output"
    out.mkdir()
    local = out / WHEEL.name
    local.write_bytes(b"original")
    assert build_portable.publish_table_data(out)["sha256"] == REGION_DIGEST
    assert set(out.iterdir()) == {out / REGION_FILE, local} and local.read_bytes() == b"original"


def test_replaced_csv_and_declaration_cannot_override_the_pinned_reference(tmp_path, monkeypatch):
    base = tmp_path / "source"
    csv = base / "assets/tables" / REGION_FILE
    csv.parent.mkdir(parents=True)
    csv.write_bytes(b"x" * REGION_SIZE)
    manifest = Path("library/tables/table.m49_region/operator.json")
    operator = json.loads((build_portable.ROOT / manifest).read_bytes())
    region, = (entry for entry in operator["assets"] if entry["id"] == "m49_regions")
    region["selector"]["sha256"] = hashlib.sha256(csv.read_bytes()).hexdigest()
    (base / manifest).parent.mkdir(parents=True)
    (base / manifest).write_text(json.dumps(operator), encoding="utf-8")
    monkeypatch.setattr(build_portable, "ROOT", base)
    with pytest.raises(ValueError):
        build_portable.publish_table_data(tmp_path)
    assert not (tmp_path / REGION_FILE).exists()


def test_output_collision_preserves_the_other_writers_bytes(tmp_path, monkeypatch):
    link = os.link

    def publish(source, destination):
        if destination.name == REGION_FILE:
            destination.write_bytes(b"other writer")
        return link(source, destination)

    monkeypatch.setattr(os, "link", publish)
    with pytest.raises(FileExistsError):
        build_portable.publish_table_data(tmp_path)
    assert (tmp_path / REGION_FILE).read_bytes() == b"other writer"
    assert not (tmp_path / WHEEL.name).exists()
