from pathlib import Path

from src.web.profile import resolve_frontend

ROOT = Path(__file__).resolve().parents[1]


def test_desktop_server_uses_the_shared_resolver():
    text = (ROOT / "scripts/desktop_server.py").read_text(encoding="utf-8")
    assert "resolve_frontend" in text
    assert "from src.web.profile import" in text


def test_pool_service_uses_the_shared_resolver():
    text = (ROOT / "operonsi/pool_service.py").read_text(encoding="utf-8")
    assert "resolve_frontend(root)" in text


def test_installed_layout_resolves_to_the_frontend_directory(tmp_path):
    bundle = tmp_path / "frontend"
    (bundle / "assets").mkdir(parents=True)
    (bundle / "index.html").write_text("<title>OperonSI</title>", encoding="utf-8")
    (bundle / "assets" / "app-1.js").write_text("", encoding="utf-8")
    assert resolve_frontend(tmp_path) == bundle.resolve()


def test_source_layout_resolves_to_dist(tmp_path):
    dist = tmp_path / "frontend/dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text("<title>OperonSI</title>", encoding="utf-8")
    (dist / "assets" / "app-1.js").write_text("", encoding="utf-8")
    assert resolve_frontend(tmp_path) == dist.resolve()


def test_unbuilt_source_tree_is_not_served_as_a_bundle(tmp_path):
    frontend = tmp_path / "frontend"
    frontend.mkdir()
    (frontend / "index.html").write_text("<title>OperonSI</title>", encoding="utf-8")
    assert resolve_frontend(tmp_path) == (tmp_path / "frontend/dist").resolve()
