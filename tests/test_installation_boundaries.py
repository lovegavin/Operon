"""Keep independent checkouts and installed copies in their own directories."""
import json
import os
from pathlib import Path

import pytest

import operonsi
from operonsi import installation, installation_maintenance, selfcheck
from operonsi.assets import blob_store


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    monkeypatch.delenv("OPERONSI_STABLE_ROOT", raising=False)


def _desktop(app, profile="a"):
    code = app / "versions" / "current"
    (code / "operonsi").mkdir(parents=True)
    (app / "data").mkdir()
    (app / "operonsi-install.json").write_text(json.dumps({
        "schema_version": 1, "isolated": True, "profile_id": profile * 32,
    }), encoding="utf-8")
    (app / "data/installation.json").write_text('{"current":"versions/current"}', encoding="utf-8")
    return code


def _library(directory):
    (directory / "library").mkdir(parents=True)
    (directory / "library/registry.json").write_bytes(b"{}")
    return directory / "library"


def _tree(directory):
    return {p.relative_to(directory): (p.stat().st_size, p.stat().st_mtime_ns)
            for p in directory.rglob("*")}


@pytest.mark.parametrize("relative", ["scratch/source", "managed-v1/other", "managed-v1/data"])
def test_unrelated_trees_do_not_attach_to_an_installation(tmp_path, monkeypatch, relative):
    code = _desktop(tmp_path)
    _library(code)
    source = tmp_path / relative
    source.mkdir(parents=True)
    before = _tree(tmp_path)
    monkeypatch.setenv("OPERONSI_DATA", str(source / "自定义 数据"))
    env = dict(os.environ)
    assert installation.installed_root(source) is None
    assert installation.isolated_root(source) is None
    assert installation.stable_root(source) is None
    assert installation.workspace_root(source) is None
    assert installation.library_root(source) is None
    installation.configure_environment(source)
    assert dict(os.environ) == env
    assert _tree(tmp_path) == before


def test_empty_versions_directory_does_not_make_this_a_desktop(tmp_path):
    (tmp_path / "versions").mkdir()
    assert installation.installed_root(tmp_path) is None
    assert installation.stable_root(tmp_path) is None
    assert installation.installed_root(tmp_path / "versions") is None


def test_passed_root_does_not_borrow_the_running_install(tmp_path, monkeypatch):
    host, target = tmp_path / "host", tmp_path / "other"
    code = _desktop(host)
    _library(code)
    monkeypatch.setattr(operonsi, "__file__", str(code / "operonsi/__init__.py"))
    target.mkdir()
    before = _tree(tmp_path)
    assert installation.installed_root() == host
    assert installation.stable_root() == host / "data"
    assert installation.installed_root(target) is None
    assert installation.stable_root(target) is None
    assert installation.isolated_root(target) is None
    assert installation.library_root(target) is None
    assert installation.workspace_root(target) is None
    assert _tree(tmp_path) == before
    second = _desktop(target, "b")
    assert installation.profile_id(second) == "b" * 32
    assert installation.library_root(second) == target / "data/library"
    assert not (host / "data/library").exists()


def test_source_library_is_local_to_the_selected_code(tmp_path, monkeypatch):
    project = tmp_path / "project"
    source = project / "source"
    _library(tmp_path)
    host_library = _library(project)
    monkeypatch.setattr(operonsi, "__file__", str(project / "operonsi/__init__.py"))
    source.mkdir()
    assert installation.library_root() == host_library
    assert installation.library_root(source) is None
    local_library = _library(source)
    assert installation.library_root(source) == local_library
    assert installation.library_root(source / "operonsi/__init__.py") == local_library


def test_desktop_and_managed_code_keep_their_layouts(tmp_path, monkeypatch):
    app = tmp_path / "app"
    code = _desktop(app)
    managed = tmp_path / "server/managed-v1"
    remote = managed / "code-1234/runtime/python"
    remote.mkdir(parents=True)
    for path in (app, code, code / "operonsi/__init__.py", code / "runtime/python/Lib/site-packages"):
        assert installation.installed_root(path) == app
        assert installation.stable_root(path) == app / "data"
        assert installation.isolated_root(path) == app
        assert installation.workspace_root(path) == tmp_path / "workspace"
    assert installation.installed_root(remote) == managed
    assert installation.stable_root(remote) == managed / "data"
    explicit = tmp_path / "override"
    monkeypatch.setenv("OPERONSI_STABLE_ROOT", str(explicit))
    assert installation.stable_root(code) == installation.stable_root(remote) == explicit


def test_selfcheck_uses_selected_store_beside_unrelated_versions(tmp_path, monkeypatch):
    (tmp_path / "versions").mkdir()
    (tmp_path / "data/assets").mkdir(parents=True)
    (tmp_path / "data/assets/store.json").write_bytes(b"bad")
    project = tmp_path / "scratch/portable"
    project.mkdir(parents=True)
    data = tmp_path / "自定义 数据"
    monkeypatch.setattr(selfcheck, "DEFAULT_ROOT", project)
    monkeypatch.setenv("OPERONSI_ROOT", str(tmp_path / "workspace"))
    monkeypatch.setenv("OPERONSI_DATA", str(data))
    raw = tmp_path / "input.csv"
    raw.write_bytes(b"g,x\na,1\n")
    blob_store.add_asset(data, str(raw))
    before = _tree(tmp_path)
    report = selfcheck.run()
    assert report["stable_root"] is None
    findings = {item["check"]: item for item in report["findings"]}
    assert findings["installation"]["status"] == "skipped"
    assert findings["assets.store"]["status"] == "ok"
    assert Path(findings["assets.store"]["path"]) == data / "assets/store.json"
    assert _tree(tmp_path) == before


def test_python_version_directory_does_not_own_the_wheel(tmp_path, monkeypatch):
    site = tmp_path / "versions/3.12/lib/site-packages"
    (site / "operonsi").mkdir(parents=True)
    monkeypatch.setattr(operonsi, "__file__", str(site / "operonsi/__init__.py"))
    assert installation.installed_root() is None
    assert installation.stable_root(site) is None


def test_two_standalone_identities_do_not_share_an_implicit_workspace(tmp_path):
    from src.web.profile import resolve_profile

    profiles = []
    for tag in "ab":
        app = tmp_path / tag
        app.mkdir()
        record = {"schema_version": 1, "isolated": True, "profile_id": tag * 32}
        (app / "operonsi-install.json").write_text(json.dumps(record), encoding="utf-8")
        profiles.append(resolve_profile(app, home=tmp_path / "home", environ={}))
    assert profiles[0].workspace != profiles[1].workspace
    for profile, tag in zip(profiles, "ab"):
        assert profile.workspace == tmp_path / tag / "data/workspace"
        assert profile.profile_id == tag * 32
        assert "profile_id" not in profile.as_dict()


def test_explicit_workspace_keeps_its_recorded_location(tmp_path):
    app = tmp_path / "standalone"
    app.mkdir()
    (app / "operonsi-install.json").write_text(json.dumps({
        "schema_version": 1, "isolated": True, "profile_id": "a" * 32,
        "workspace": str(tmp_path / "workspace"),
    }), encoding="utf-8")
    assert installation.workspace_root(app) == tmp_path / "workspace"


def test_maintenance_does_not_attach_to_parent_or_touch_its_staging(tmp_path, monkeypatch):
    _desktop(tmp_path)
    other = tmp_path / "scratch/project"
    (other / "operonsi").mkdir(parents=True)
    monkeypatch.setattr(installation_maintenance, "__file__", str(other / "operonsi/installation_maintenance.py"))
    (tmp_path / "versions/.install-foreign").mkdir()
    before = _tree(tmp_path)
    assert installation_maintenance.installation_root() == other
    assert installation_maintenance.prune_versions() == []
    assert _tree(tmp_path) == before


@pytest.mark.parametrize("current", [None, "../elsewhere", "versions/gone", "versions/.install-only"])
def test_maintenance_needs_an_active_installed_version(tmp_path, current):
    if current is not None:
        (tmp_path / "data").mkdir()
        (tmp_path / "data/installation.json").write_text(json.dumps({"current": current}), encoding="utf-8")
    (tmp_path / "versions/.install-only").mkdir(parents=True)
    before = _tree(tmp_path)
    assert installation_maintenance.prune_versions(tmp_path) == []
    assert _tree(tmp_path) == before


def test_maintenance_skips_linked_versions(tmp_path):
    owner, target = tmp_path / "owner", tmp_path / "target"
    _desktop(target)
    (target / "versions/.install-only").mkdir()
    (owner / "data").mkdir(parents=True)
    (owner / "data/installation.json").write_bytes(b'{"current":"versions/current"}')
    try:
        (owner / "versions").symlink_to(target / "versions", target_is_directory=True)
    except OSError:
        pytest.skip("directory links unavailable")
    before = _tree(tmp_path)
    assert installation_maintenance.prune_versions(owner) == []
    assert _tree(tmp_path) == before
