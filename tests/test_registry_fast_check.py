"""The stat fingerprint keeps the registry staleness check cheap."""
from __future__ import annotations

from pathlib import Path

import operonsi.registry as registry


def test_source_fingerprint_tracks_edits(monkeypatch, tmp_path: Path) -> None:
    steps = tmp_path / "src/task/step/steps"
    readers = tmp_path / "src/reader/readers"
    steps.mkdir(parents=True)
    readers.mkdir(parents=True)
    module = steps / "a.py"
    module.write_text("x = 1\n", encoding="utf-8")
    monkeypatch.setattr(registry, "source_root", lambda root=None: tmp_path)

    first = registry.source_fingerprint(tmp_path)
    assert [entry[0] for entry in first] == ["src/task/step/steps/a.py"]
    assert first[0][1] == module.stat().st_size

    module.write_text("x = 2\n", encoding="utf-8")
    assert registry.source_fingerprint(tmp_path) != first


def test_maintain_check_skips_scan_when_the_fingerprint_matches(monkeypatch, tmp_path: Path) -> None:
    (tmp_path / "operonsi").mkdir(parents=True)
    (tmp_path / "src/web").mkdir(parents=True)
    monkeypatch.setattr(registry, "source_root", lambda root=None: tmp_path)
    (tmp_path / registry.PACKAGE_INDEX).write_text("{}", encoding="utf-8")
    (tmp_path / registry.ROUTE_INDEX).write_text("{}", encoding="utf-8")
    (tmp_path / registry.REGISTRY_STATE).write_text(
        '{"schema_version": 1, "source": ' + __import__("json").dumps(registry.source_fingerprint(tmp_path))
        + ', "operators": 1, "readers": 1, "packages": 1, "routes": 1}', encoding="utf-8")

    def explode(*args, **kwargs):
        raise AssertionError("the registry was rescanned although the sources did not change")

    monkeypatch.setattr(registry, "scan_sources", explode)
    report = registry.maintain(action="check", root=tmp_path, output_dir=tmp_path)
    assert report["changed"] == []
    assert report["operators"] == 1


def test_maintain_check_rescans_after_a_source_edit(monkeypatch, tmp_path: Path) -> None:
    (tmp_path / "operonsi").mkdir(parents=True)
    (tmp_path / "src/web").mkdir(parents=True)
    (tmp_path / "src/task/step/steps").mkdir(parents=True)
    (tmp_path / "src/reader/readers").mkdir(parents=True)
    (tmp_path / "src/task/step/steps/a.py").write_text("x = 1\n", encoding="utf-8")
    (tmp_path / registry.PACKAGE_INDEX).write_text("{}", encoding="utf-8")
    (tmp_path / registry.ROUTE_INDEX).write_text("{}", encoding="utf-8")
    monkeypatch.setattr(registry, "source_root", lambda root=None: tmp_path)
    (tmp_path / registry.REGISTRY_STATE).write_text(
        '{"schema_version": 1, "source": ' + __import__("json").dumps(registry.source_fingerprint(tmp_path))
        + ', "operators": 1, "readers": 1, "packages": 1, "routes": 1}', encoding="utf-8")
    monkeypatch.setattr(registry, "scan_sources", lambda root=registry.ROOT, sources=None, warnings_out=None, **kwargs: ([], []))
    monkeypatch.setattr(registry, "package_manifest", lambda descriptors, previous, root=None: {"schema_version": 1, "packages": [{"name": "x"}]})
    monkeypatch.setattr(registry, "build_routes", lambda root, catalog, previous, route_roots=None: ({"routes": [{"id": "r"}]}, []))

    (tmp_path / "src/task/step/steps/a.py").write_text("x = 2\n", encoding="utf-8")
    report = registry.maintain(action="check", root=tmp_path, output_dir=tmp_path)
    assert report["changed"]


def test_build_writes_the_fingerprint_cache(monkeypatch, tmp_path: Path) -> None:
    (tmp_path / "operonsi").mkdir(parents=True)
    (tmp_path / "src/web").mkdir(parents=True)
    (tmp_path / "src/task/step/steps").mkdir(parents=True)
    (tmp_path / "src/reader/readers").mkdir(parents=True)
    monkeypatch.setattr(registry, "source_root", lambda root=None: tmp_path)
    monkeypatch.setattr(registry, "scan_sources", lambda root=registry.ROOT, sources=None, warnings_out=None, **kwargs: ([], []))
    monkeypatch.setattr(registry, "package_manifest", lambda descriptors, previous, root=None: {"schema_version": 1, "packages": []})
    monkeypatch.setattr(registry, "build_routes", lambda root, catalog, previous, route_roots=None: ({"routes": []}, []))
    report = registry.maintain(action="build", root=tmp_path, output_dir=tmp_path)
    assert report["written"]
    cached = __import__("json").loads((tmp_path / registry.REGISTRY_STATE).read_text(encoding="utf-8"))
    assert cached["source"] == registry.source_fingerprint(tmp_path)
