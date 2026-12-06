"""FIX-082: the studio bundle lives in ``frontend/`` after installation.

``package_release.py`` copies ``frontend/dist`` to ``frontend/`` in the payload,
so a packaged install has ``frontend/index.html`` and no ``frontend/dist``.
Three entry points nevertheless defaulted to ``<root>/frontend/dist`` and the
CLI therefore reported ``Frontend index.html is missing`` on a fresh install
(the desktop host passed ``--frontend`` explicitly and worked).
"""
from pathlib import Path

from src.web.profile import resolve_frontend


def _bundle(directory: Path) -> Path:
    (directory / "assets").mkdir(parents=True)
    (directory / "index.html").write_text("<html></html>", encoding="utf-8")
    (directory / "assets" / "index-abc.js").write_text("//", encoding="utf-8")
    return directory


def test_packaged_layout_resolves_frontend(tmp_path: Path):
    packaged = _bundle(tmp_path / "frontend")
    assert resolve_frontend(tmp_path) == packaged.resolve()


def test_development_layout_resolves_dist(tmp_path: Path):
    source = tmp_path / "frontend"
    source.mkdir()
    (source / "index.html").write_text("<div id=root></div>", encoding="utf-8")
    dist = _bundle(source / "dist")
    assert resolve_frontend(tmp_path) == dist.resolve()


def test_explicit_frontend_wins(tmp_path: Path):
    _bundle(tmp_path / "frontend")
    override = _bundle(tmp_path / "elsewhere")
    assert resolve_frontend(tmp_path, override) == override.resolve()


def test_unbundled_source_tree_is_not_servable(tmp_path: Path):
    """A checkout has ``frontend/index.html`` without the built assets."""
    source = tmp_path / "frontend"
    source.mkdir()
    (source / "index.html").write_text("<div id=root></div>", encoding="utf-8")
    resolved = resolve_frontend(tmp_path)
    assert resolved == (tmp_path / "frontend/dist").resolve()


def test_missing_bundle_keeps_expected_error_path(tmp_path: Path):
    assert resolve_frontend(tmp_path) == (tmp_path / "frontend/dist").resolve()
