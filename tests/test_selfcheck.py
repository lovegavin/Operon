"""Installation health and frozen replay for docs/protocol/operator-library.md."""

import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import zipfile

import pytest

from operonsi import analysis, selfcheck
from operonsi.assets import AssetError, blob_store, plan as asset_plan
from operonsi.version import APP_VERSION
from scripts import install_server, portable_tables
from runtime_assets import install as install_runtime
from test_install_wheels import wheels
from test_installer import archives


@pytest.fixture(autouse=True)
def isolated_root(tmp_path, monkeypatch):
    monkeypatch.delenv("OPERONSI_DATA", raising=False)
    monkeypatch.delenv("OPERONSI_STABLE_ROOT", raising=False)
    monkeypatch.setenv("OPERONSI_ROOT", str(tmp_path / "runtime"))


def _finding(report, check):
    item, = [entry for entry in report["findings"] if entry["check"] == check]
    return item


def _snapshot(root):
    return {p.relative_to(root): (p.stat().st_mtime_ns, p.stat().st_size) for p in root.rglob("*")}


def _copy_application(root):
    for name in ("operonsi/capsules/interpreter.py", "operonsi/capsules/frozen.py",
                 "operonsi/capsules/sources.py", "operonsi/graphs/bindings.py", "pyproject.toml"):
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(selfcheck.DEFAULT_ROOT / name, root / name)


def test_source_has_one_embedded_interpreter_and_the_live_catalog():
    report = selfcheck.run(selfcheck.DEFAULT_ROOT, stable_root=None)
    assert report["status"] == "ok", report
    assert selfcheck.exit_code(report) == 0
    assert {item["check"] for item in report["findings"]} >= {
        "installation", "interpreter", "table_library", "assets", "version", "version.installation"}
    assert _finding(report, "table_library")["actual"] == analysis.table_library()
    assert _finding(report, "interpreter")["status"] == "ok"
    assert not any("protocol" in item["check"] for item in report["findings"])
    text = selfcheck.render(report)
    assert "OperonSI selfcheck: ok" in text and "Result: ok (0 broken)" in text


def test_missing_installation_record_is_broken_and_exits_2(tmp_path):
    report = selfcheck.run(tmp_path, stable_root=tmp_path / "stable")
    assert report["status"] == "broken"
    assert selfcheck.exit_code(report) == 2
    finding = next(item for item in report["findings"] if item["check"] == "installation")
    assert finding["status"] == "broken"
    assert "installation.json" in finding["path"]


def test_corrupt_asset_index_and_plan_are_reported(tmp_path):
    assets = tmp_path / "assets"
    (assets / "plans").mkdir(parents=True)
    (assets / "index.json").write_text("{not json", encoding="utf-8")
    (assets / "plans" / "bad.json").write_text("{}", encoding="utf-8")
    report = selfcheck.run(assets_root=assets, stable_root=None)
    assert report["status"] == "broken"
    checks = {item["check"]: item["status"] for item in report["findings"]}
    assert checks["assets.index"] == "broken"
    assert checks["assets.plans"] == "broken"


def test_valid_empty_library_plan_is_readable(tmp_path):
    assets = tmp_path / "assets"
    assets.mkdir()
    document = {
        "schema": "asset-plan",
        "created_at": "2026-01-01T00:00:00Z",
        "source": {"type": "library"},
        "manifest": None,
        "entries": [],
        "operators": {},
        "bytes_total": 0,
    }
    document["plan_id"] = asset_plan._digest(
        {key: value for key, value in document.items() if key not in ("plan_id", "created_at")})
    asset_plan.publish_plan(assets, document)
    report = selfcheck.run(assets_root=assets, stable_root=None)
    assert report["status"] == "ok", json.dumps(report, indent=2)
    finding = next(item for item in report["findings"] if item["check"] == "assets.plans")
    assert finding["status"] == "ok"
    assert "1 plans" in finding["detail"]

    # Even an empty environment map is outside docs/protocol/asset-plan.md.
    document["environments"] = {}
    document["plan_id"] = asset_plan._digest(
        {key: value for key, value in document.items() if key not in ("plan_id", "created_at")})
    with pytest.raises(AssetError, match="configure an environment"):
        asset_plan.publish_plan(assets, document)
    invalid = assets / asset_plan.ASSET_PLAN_DIR / "invalid.json"
    invalid.write_text(json.dumps(document), encoding="utf-8")
    before = _snapshot(assets)
    report = selfcheck.run(assets_root=assets, stable_root=None)
    assert report["status"] == "broken"
    assert "configure an environment" in _finding(report, "assets.plans")["actual"]
    assert _snapshot(assets) == before


def test_version_constant_mismatch_is_broken(monkeypatch):
    monkeypatch.setattr(selfcheck, "__version__", "5.0.0")
    report = selfcheck.run(stable_root=None)
    assert report["status"] == "broken"
    finding = next(item for item in report["findings"] if item["check"] == "version")
    assert finding["expected"] == APP_VERSION
    assert finding["actual"] == "5.0.0"


def test_cli_prints_json_and_exits_2_on_breakage(tmp_path, capsys):
    assert selfcheck.cli(json_output=True, code_root=tmp_path) == 2
    payload = json.loads(capsys.readouterr().out)
    assert payload["schema"] == "operonsi.selfcheck/1"
    assert payload["status"] == "broken"


def test_installed_wheel_and_frozen_replay_without_library(tmp_path, wheels):
    app, wheel, _ = wheels
    site = tmp_path / "独立 安装"
    tables = site / "library/tables"
    with zipfile.ZipFile(app) as archive:
        archive.extractall(site)
    env = {key: value for key, value in os.environ.items() if not key.startswith(("PYTHONPATH", "OPERONSI_"))}

    env["OPERONSI_ROOT"] = str(tmp_path / "runtime")

    def installed(code, *args):
        program = """
import json, sys
from pathlib import Path
from operonsi import analysis, selfcheck
assert selfcheck.DEFAULT_ROOT == Path.cwd().resolve()
workspace = analysis.Workspace(Path('../data'), {'username': 'alice', 'created_at': 'test'})
""" + code
        result = subprocess.run([sys.executable, "-B", "-X", "utf8", "-c", program, *args],
                                cwd=site, env=env, timeout=30, capture_output=True, check=True)
        return json.loads(result.stdout)

    def check(expected):
        before = _snapshot(tmp_path)
        report = installed("selfcheck.cli(json_output=True)")
        assert report == selfcheck.run(site, assets_root=tmp_path / "runtime/data/assets")
        assert _snapshot(tmp_path) == before
        assert report["status"] == expected
        assert _finding(report, "interpreter")["status"] == "ok"
        return _finding(report, "table_library")["actual"]

    assert check("ok")["state"] == "absent"
    candidate = selfcheck.run(site, bundle=wheel)
    assert _finding(candidate, "library.bundle")["status"] == "ok"
    assert "4 verified operators" in _finding(candidate, "library.bundle")["detail"]
    assert _finding(candidate, "table_library")["actual"]["operators"] == []
    assert candidate["status"] == "ok" and not tables.exists()
    assert not _finding(candidate, "table_library")["repairable"]
    portable_tables.install(wheel, tables)
    assert check("ok")["state"] == "ready"
    install_runtime(tmp_path / "data")
    first = installed(r"""
graph = analysis.discover(operator_id='table.group')['example']['graph']
graph['nodes'][0]['params'] = {'group': '部门', 'value': '金额'}
saved = workspace.save(json.dumps(graph))
built = workspace.build(saved['revision'], json.dumps({'csv': '部门,金额\n研发,3\n研发,5\n'}))
print(json.dumps(workspace.run(built['capsule_id'])))
""")
    assert first["result"].keys() == {"chart", "report"}
    assert first["steps"][0]["outputs"]["groups"] == [{"group": "研发", "count": 2, "sum": 8, "mean": 4}]
    plan, = (tmp_path / "data").rglob("plan.json")
    frozen = plan.read_bytes()
    portable_tables.remove(tables)
    assert check("ok")["state"] == "absent"
    replay = installed("""
try:
    workspace.build(sys.argv[1], json.dumps({'csv': 'a,b'}))
except analysis.AnalysisError as exc:
    assert exc.code == 'build_failed'
else:
    raise AssertionError('built a new capsule without the library')
print(json.dumps(workspace.run(sys.argv[2])))
""", first["revision"], first["capsule_id"])
    assert replay["result"] == first["result"] and replay["result_sha256"] == first["result_sha256"]
    assert replay["run_id"] != first["run_id"] and replay["steps"] == first["steps"]
    assert plan.read_bytes() == frozen and not tables.exists()
    tables.mkdir()
    assert check("ok")["state"] == "incomplete"
    embedded = site / "operonsi/capsules/interpreter.py"
    embedded.write_bytes(embedded.read_bytes() + b"\n")
    assert _finding(selfcheck.run(site), "interpreter")["status"] == "broken"
    record, = site.glob("operonsi_studio-*.dist-info/RECORD")
    record.write_bytes(b"malformed,too,many,columns")
    assert _finding(selfcheck.run(site), "interpreter")["status"] == "broken"


def test_server_release_upgrade_does_not_reuse_a_previous_catalog(archives, wheels, tmp_path):
    initial, upgrade = archives
    _, wheel, _ = wheels
    owner, data = tmp_path / "安装", tmp_path / "另一个目录/data"
    install_server.install(initial, owner, data_root=data)
    first = owner / "releases/1"
    portable_tables.install(wheel, first / "library/tables")
    assert selfcheck.run(first)["status"] == "ok"
    install_server.update(upgrade, owner)
    second = owner / "releases/2"
    before = _snapshot(tmp_path)
    report = selfcheck.run(owner)
    assert report == selfcheck.run(second)
    assert report["status"] == "ok" and report["stable_root"] == str(data.resolve())
    assert _finding(report, "table_library")["actual"]["state"] == "absent"
    assert _finding(selfcheck.run(first), "installation")["status"] == "broken"
    assert _snapshot(tmp_path) == before
    (data / "root_id").write_bytes(b"broken")
    assert _finding(selfcheck.run(second), "installation")["status"] == "broken"
    (owner / "current.json").write_text('{"build": true}', encoding="utf-8")
    assert _finding(selfcheck.run(owner), "installation")["status"] == "broken"


def test_read_only_checks_respect_each_root_during_damage_and_repair(tmp_path, wheels, monkeypatch):
    _, wheel, _ = wheels
    one, two = tmp_path / "first", tmp_path / "second"
    _copy_application(one)
    _copy_application(two)
    live, other = one / "library/tables", two / "library/tables"
    portable_tables.install(wheel, live)
    monkeypatch.setattr(analysis, "TABLES", live)
    prefix = tmp_path / "portable/python"
    prefix.mkdir(parents=True)
    monkeypatch.setattr(sys, "prefix", str(prefix))
    (prefix.parent / "tables.py").touch()
    (prefix.parent / ("tables.cmd" if os.name == "nt" else "tables")).touch()
    expected = analysis.discover()
    assert selfcheck.run(one)["status"] == "ok"
    candidate = _finding(selfcheck.run(two), "table_library")["actual"]
    assert candidate["state"] == "absent" and candidate["portable"] is None
    portable_tables.install(wheel, other)
    (other / "chart.bar/operator.json").unlink()
    assert _finding(selfcheck.run(two), "table_library")["actual"]["state"] == "incomplete"
    (other / "table.group/operator.py").write_bytes(b"not the installed source")
    before = _snapshot(tmp_path)
    report = selfcheck.run(two, bundle=wheel)
    assert report["status"] == "broken" and selfcheck.exit_code(report) == 2
    assert _finding(report, "table_library")["actual"] == {
        "library_id": "tables", "library_version": wheel.name.split("-")[1],
        "state": "invalid", "operators": ["report.summary", "table.m49_region"],
        "missing": ["chart.bar"], "invalid": ["table.group"], "portable": None}
    assert analysis.TABLES == live and analysis.discover() == expected
    assert _snapshot(tmp_path) == before
    portable_tables.repair(wheel, other)
    assert selfcheck.run(two)["status"] == "ok"


def test_seed_registry_and_old_bundles_are_not_installed_libraries(tmp_path):
    _copy_application(tmp_path)
    library = tmp_path / "library"
    seed = library / "seed"
    (seed / "operonsi").mkdir(parents=True)
    (seed / "operator_index.json").write_bytes(b'[{"name":"table.group"}]')
    (seed / "reader_index.json").write_bytes(b"[]")
    (seed / "operonsi/builtin_packages.json").write_bytes(b'{"packages":[]}')
    stable = tmp_path / "data"
    (stable / "library").mkdir(parents=True)
    (stable / "library/registry.json").write_bytes(b"{}")
    (stable / "installation.json").write_bytes(b'{"schema_version":1}')
    bundle = library / "old.operon-library.zip"
    member, payload = "packages/example.whl", b"old"
    with zipfile.ZipFile(bundle, "w") as archive:
        archive.writestr("library.json", json.dumps({
            "format": "operonsi.library", "version": "1.0.0", "protocol_version": 1,
            "minimum_application": APP_VERSION, "files": {member: hashlib.sha256(payload).hexdigest()},
            "packages": [{"name": "example", "runtime": {"slot": "python"}}],
        }))
        archive.writestr(member, payload)
    before = _snapshot(tmp_path)
    report = selfcheck.run(tmp_path, stable_root=stable)
    assert report["status"] == "ok"
    assert _finding(report, "table_library")["actual"]["state"] == "absent"
    assert not any(item["check"].startswith("library.") for item in report["findings"])
    invalid = selfcheck.run(tmp_path, stable_root=stable, bundle=bundle)
    assert _finding(invalid, "library.bundle")["status"] == "broken"
    assert selfcheck.exit_code(invalid) == 2 and _snapshot(tmp_path) == before


@pytest.mark.parametrize("damage", ["runtime", "protocol_version", "corrupt", "wrong-wheel",
                                    "missing-info", "wrong-name"])
def test_unusable_wheel_cannot_substitute_for_the_catalog(damage, wheels, tmp_path):
    app, wheel, _ = wheels
    candidate = tmp_path / "tables.whl"
    if damage == "corrupt":
        candidate.write_bytes(b"broken")
    elif damage == "wrong-wheel":
        candidate = app
    else:
        with zipfile.ZipFile(wheel) as src, zipfile.ZipFile(candidate, "w") as dest:
            for name in src.namelist():
                payload = src.read(name)
                if damage == "missing-info" and ".dist-info/" in name:
                    continue
                if damage == "wrong-name" and name.endswith("/METADATA"):
                    payload = payload.replace(b"operonsi-table-library", b"unrelated-package")
                if damage in {"runtime", "protocol_version"} and name.endswith("table.group/operator.json"):
                    declaration = json.loads(payload)
                    declaration[damage] = {"slot": "python"} if damage == "runtime" else 1
                    payload = json.dumps(declaration).encode()
                dest.writestr(name, payload)
    report = selfcheck.run(stable_root=None, bundle=candidate)
    assert _finding(report, "library.bundle")["status"] == "broken"
    assert _finding(report, "table_library")["status"] == "ok"
    assert report["status"] == "broken"


def test_isolated_identity_and_application_version_are_read_from_disk(tmp_path):
    root = tmp_path / "versions" / "current"
    _copy_application(root)
    (tmp_path / "data").mkdir()
    (tmp_path / "data/installation.json").write_bytes(b'{"current":"versions/current"}')
    locator = tmp_path / "operonsi-install.json"
    identity = {"schema_version": 1, "profile_id": "a" * 32, "isolated": True, "product": "OperonSI"}
    locator.write_text(json.dumps(identity), encoding="utf-8")
    assert _finding(selfcheck.run(root), "installation")["status"] == "ok"
    locator.write_text(json.dumps(dict(identity, profile_id="../outside")), encoding="utf-8")
    assert _finding(selfcheck.run(root), "installation")["status"] == "broken"
    (root / "pyproject.toml").write_bytes(b'version = "0.0.1"')
    assert _finding(selfcheck.run(root), "version.installation")["status"] == "broken"


@pytest.mark.parametrize("damage", ["missing", "syntax", "entrypoint"])
def test_malformed_interpreter_is_reported_without_importing_it(tmp_path, damage):
    _copy_application(tmp_path)
    path = tmp_path / "operonsi/capsules/interpreter.py"
    if damage == "missing":
        path.unlink()
    elif damage == "syntax":
        path.write_bytes(b"def execute(:")
    else:
        path.write_text(f"open({str(tmp_path / 'unexpected')!r}, 'w').close()", encoding="utf-8")
    before = _snapshot(tmp_path)
    report = selfcheck.run(tmp_path)
    assert _finding(report, "interpreter")["status"] == "broken"
    assert selfcheck.exit_code(report) == 2 and _snapshot(tmp_path) == before


@pytest.mark.parametrize("damage", ["missing", "bytes", "invalid", "duplicate"])
def test_data_store_bytes_are_verified_without_any_repairs(tmp_path, monkeypatch, damage):
    data = tmp_path / "自定义 数据"
    monkeypatch.setenv("OPERONSI_DATA", str(data))
    source = tmp_path / "input"
    source.write_bytes(b"example")
    record = blob_store.add_asset(data, str(source))
    assets = data / "assets"
    index = assets / "store.json"
    blob = assets / "blobs" / record["sha256"]
    before = _snapshot(tmp_path)
    report = selfcheck.run()
    assert report["status"] == "ok"
    assert _finding(report, "assets.store")["path"] == str(index)
    assert _snapshot(tmp_path) == before
    if damage == "missing":
        blob.unlink()
    elif damage == "bytes":
        blob.write_bytes(b"changed")
    elif damage == "invalid":
        index.write_bytes(b"{}")
    else:
        index.write_bytes(index.read_bytes().replace(b"{", b'{"assets":[],', 1))
    before = _snapshot(tmp_path)
    report = selfcheck.run()
    assert _finding(report, "assets.store")["status"] == "broken"
    assert selfcheck.exit_code(report) == 2 and before == _snapshot(tmp_path)
