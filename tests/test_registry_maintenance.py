from __future__ import annotations

from pathlib import Path

import operonsi.registry as registry


def test_maintenance_lock_path_prefers_writable_state(monkeypatch, tmp_path: Path) -> None:
    import operonsi.client

    state = tmp_path / "state"
    monkeypatch.setattr(operonsi.client, "data_directory", lambda: state)
    lock = registry.maintenance_lock_path(tmp_path / "source")
    assert lock.parent == state
    assert state.is_dir()


def test_maintenance_lock_path_falls_back_to_destination(monkeypatch, tmp_path: Path) -> None:
    import operonsi.client

    def broken():
        raise RuntimeError("no profile")

    monkeypatch.setattr(operonsi.client, "data_directory", broken)
    assert registry.maintenance_lock_path(tmp_path) == tmp_path / ".registry-maintenance.lock"


def test_single_bad_route_does_not_block_the_rest(monkeypatch, tmp_path: Path) -> None:
    route = {"id": "route_ok", "version": 1, "name": "OK", "graph": {}}
    monkeypatch.setattr(registry, "scan_sources", lambda root=registry.ROOT, sources=None, warnings_out=None, **kwargs: ([], []))
    monkeypatch.setattr(registry, "package_manifest", lambda descriptors, previous, root=None: {"schema_version": 1, "packages": []})
    monkeypatch.setattr(
        registry,
        "build_routes",
        lambda root, catalog, previous, route_roots=None: (
            {"schema_version": 1, "sources": {}, "routes": [route]},
            [{"source": "src/web/routes/broken/task.yaml", "error": "boom"}],
        ),
    )
    report = registry.maintain(action="build", root=tmp_path, output_dir=tmp_path, scope="routes")
    assert report["route_errors"] == 1
    assert report["errors"], "the bad route must stay visible"
    assert report["written"], "the valid route index must still be written"
    assert (tmp_path / registry.ROUTE_INDEX).is_file()


def test_package_errors_still_abort(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setattr(
        registry,
        "scan_sources",
        lambda root=registry.ROOT, sources=None, warnings_out=None, **kwargs: ([], [{"source": "x.py", "error": "bad"}]),
    )
    report = registry.maintain(action="build", root=tmp_path, output_dir=tmp_path, scope="packages")
    assert report["route_errors"] == 0
    assert report["written"] == []

def test_stale_indexes_reports_changed_paths(monkeypatch):
    from operonsi import registry
    monkeypatch.setattr(registry, "maintain", lambda action, **kwargs: {"changed": ["operonsi/builtin_packages.json"]})
    assert registry.stale_indexes() == ["operonsi/builtin_packages.json"]


def test_desktop_server_consults_the_strict_guard():
    root = Path(__file__).resolve().parents[1]
    text = (root / "scripts/desktop_server.py").read_text(encoding="utf-8")
    assert 'OPERONSI_REGISTRY_STRICT' in text
    assert 'stale_indexes' in text


def test_desktop_server_autobuilds_only_when_asked():
    root = Path(__file__).resolve().parents[1]
    script = (root / "scripts" / "desktop_server.py").read_text(encoding="utf-8")
    assert 'os.environ.get("OPERONSI_REGISTRY_AUTOBUILD") == "1"' in script
    body = script.split('if os.environ.get("OPERONSI_REGISTRY_AUTOBUILD") == "1":', 1)[1]
    assert 'maintain("build")' in body.split('if os.environ.get("OPERONSI_REGISTRY_STRICT")', 1)[0]
    assert 'OPERONSI_REGISTRY_AUTOBUILD' not in (root / "operonsi" / "registry.py").read_text(encoding="utf-8")

def test_route_errors_do_not_cache_the_source_fingerprint(monkeypatch, tmp_path: Path) -> None:
    """A cached fingerprint would hide a failed route from later checks."""
    monkeypatch.setattr(registry, "scan_sources", lambda root=registry.ROOT, sources=None, warnings_out=None, **kwargs: ([], []))
    monkeypatch.setattr(registry, "package_manifest", lambda descriptors, previous, root=None: {"schema_version": 1, "packages": []})
    monkeypatch.setattr(registry, "source_fingerprint", lambda root=registry.ROOT: "signature")
    monkeypatch.setattr(
        registry,
        "build_routes",
        lambda root, catalog, previous, route_roots=None: (
            {"schema_version": 1, "sources": {}, "routes": []},
            [{"source": "src/web/routes/broken/task.yaml", "error": "boom"}],
        ),
    )
    report = registry.maintain(action="build", root=tmp_path, output_dir=tmp_path)
    assert report["route_errors"] == 1
    assert not (tmp_path / registry.REGISTRY_STATE).exists()
    assert any(item["source"] == registry.REGISTRY_STATE.as_posix() for item in report["warnings"])

