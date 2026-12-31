"""Studio C1.12: the web bundle is a deterministic, self-describing release.

The archive is the install input for the Studio product (model section 10), so
the same ``frontend/dist`` snapshot must always produce the same bytes and the
sibling manifest must describe exactly what the archive carries.  These tests
build a fake dist under ``tmp_path`` and never require a real frontend build.
"""

from __future__ import annotations

import hashlib
import json
import zipfile
from pathlib import Path

import pytest

from scripts import package_studio

BUILD = 5
EXPECTED_PATHS = [
    "assets/index-abc123.css",
    "assets/index-abc123.js",
    "favicon.svg",
    "font-licenses/geist-OFL.txt",
    "index.html",
]


def _make_dist(base: Path) -> Path:
    dist = base / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text(
        '<!doctype html><div id="root"></div>\n', encoding="utf-8"
    )
    (dist / "assets" / "index-abc123.js").write_text(
        "console.log('studio');\n", encoding="utf-8"
    )
    (dist / "assets" / "index-abc123.css").write_text("body{margin:0}\n", encoding="utf-8")
    (dist / "favicon.svg").write_text(
        "<svg xmlns='http://www.w3.org/2000/svg'/>\n", encoding="utf-8"
    )
    (dist / "font-licenses").mkdir()
    (dist / "font-licenses" / "geist-OFL.txt").write_text("OFL\n", encoding="utf-8")
    return dist


@pytest.fixture
def dist(tmp_path):
    return _make_dist(tmp_path)


@pytest.fixture
def built(tmp_path, dist):
    first = package_studio.build_studio(source=dist, build=BUILD, out_dir=tmp_path / "out-1")
    second = package_studio.build_studio(source=dist, build=BUILD, out_dir=tmp_path / "out-2")
    return first, second


def test_build_is_deterministic(built):
    first, second = built
    left = Path(first["path"]).read_bytes()
    right = Path(second["path"]).read_bytes()
    assert hashlib.sha256(left).hexdigest() == hashlib.sha256(right).hexdigest()
    assert first["sha256"] == hashlib.sha256(left).hexdigest()
    assert first["size"] == len(left)
    assert Path(first["path"]).name == "studio-1.1.1-5.zip"
    assert Path(first["metadata"]).read_bytes() == Path(second["metadata"]).read_bytes()
    assert Path(first["sums"]).read_bytes() == Path(second["sums"]).read_bytes()


def test_zip_layout_is_fixed(built):
    first, _ = built
    with zipfile.ZipFile(first["path"]) as archive:
        infos = archive.infolist()
        names = [info.filename for info in infos]
        assert names == sorted(names) == EXPECTED_PATHS
        assert "studio-5.json" not in names
        for info in infos:
            assert not info.is_dir()
            assert info.date_time == (1980, 1, 1, 0, 0, 0)
            assert info.create_system == 3
            assert (info.external_attr >> 16) & 0o777 == 0o644
            assert info.compress_type == zipfile.ZIP_DEFLATED


def test_metadata_describes_the_payload(built, dist):
    first, _ = built
    metadata_path = Path(first["metadata"])
    document = json.loads(metadata_path.read_text(encoding="utf-8"))
    assert metadata_path.name == "studio-5.json"
    assert document["schema"] == "studio-release/1"
    assert document["product"] == "studio"
    assert document["version"] == "1.1.1"
    assert document["build"] == 5
    assert document["entry"] == "index.html"
    assert document["built_at"].endswith("Z")

    paths = [item["path"] for item in document["files"]]
    assert paths == sorted(paths) == EXPECTED_PATHS
    with zipfile.ZipFile(first["path"]) as archive:
        assert [info.filename for info in archive.infolist()] == paths
        for item in document["files"]:
            assert set(item) == {"path", "sha256"}
            expected = hashlib.sha256((dist / item["path"]).read_bytes()).hexdigest()
            assert item["sha256"] == expected
            assert hashlib.sha256(archive.read(item["path"])).hexdigest() == expected


def test_sha256sums_keeps_other_products(tmp_path, dist):
    out = tmp_path / "out"
    out.mkdir()
    previous = "a" * 64 + "  operonsi-1.0.0-1.zip\n"
    (out / "SHA256SUMS").write_text(previous, encoding="utf-8")

    report = package_studio.build_studio(source=dist, build=7, out_dir=out)
    package_studio.build_studio(source=dist, build=7, out_dir=out)

    lines = (out / "SHA256SUMS").read_text(encoding="utf-8").splitlines()
    assert len(lines) == 2
    recorded = {}
    for line in lines:
        digest, name = line.split(None, 1)
        recorded[name] = digest
    assert list(recorded) == sorted(recorded)
    assert recorded["operonsi-1.0.0-1.zip"] == "a" * 64
    assert recorded["studio-1.1.1-7.zip"] == report["sha256"]
    assert report["sha256"] == hashlib.sha256(Path(report["path"]).read_bytes()).hexdigest()


def test_missing_dist_and_entry_are_rejected(tmp_path):
    with pytest.raises(FileNotFoundError, match="studio dist not found"):
        package_studio.build_studio(
            source=tmp_path / "absent", build=1, out_dir=tmp_path / "out"
        )
    empty = tmp_path / "empty"
    empty.mkdir()
    (empty / "other.txt").write_text("x\n", encoding="utf-8")
    with pytest.raises(FileNotFoundError, match="index.html"):
        package_studio.build_studio(source=empty, build=1, out_dir=tmp_path / "out")


def test_build_resolution_follows_environment(tmp_path, dist, monkeypatch):
    monkeypatch.setenv("OPERONSI_BUILD", "9")
    report = package_studio.build_studio(source=dist, build=None, out_dir=tmp_path / "env")
    assert report["build"] == 9
    assert Path(report["path"]).name == "studio-1.1.1-9.zip"
    document = json.loads(Path(report["metadata"]).read_text(encoding="utf-8"))
    assert document["build"] == 9
    assert package_studio.resolve_build(3) == 3


def test_built_at_follows_source_date_epoch(tmp_path, dist, monkeypatch):
    monkeypatch.setenv("SOURCE_DATE_EPOCH", "0")
    report = package_studio.build_studio(source=dist, build=1, out_dir=tmp_path / "out")
    document = json.loads(Path(report["metadata"]).read_text(encoding="utf-8"))
    assert document["built_at"] == "1970-01-01T00:00:00Z"


def test_junk_files_are_not_packaged(tmp_path):
    dist = _make_dist(tmp_path)
    (dist / ".DS_Store").write_bytes(b"junk")
    (dist / "Thumbs.db").write_bytes(b"junk")
    report = package_studio.build_studio(source=dist, build=1, out_dir=tmp_path / "out")
    assert report["files"] == len(EXPECTED_PATHS)
    with zipfile.ZipFile(report["path"]) as archive:
        assert archive.namelist() == EXPECTED_PATHS


@pytest.mark.parametrize(
    "name",
    ["../escape", "/absolute", "nested\\backslash", "a//b", "./dot", "C:/drive", "trailing/"],
)
def test_safe_member_rejects_escapes(name):
    with pytest.raises(ValueError):
        package_studio.safe_member(name)


def test_safe_member_accepts_nested_asset():
    assert package_studio.safe_member("assets/index.js") == "assets/index.js"
