"""Publishing-side contract for the operator-library catalogue index.

These tests exercise the two scripts the release workflow calls, end to end:
``scripts/build_library_index.py`` measures real bundle files and
``scripts/verify_library_index.py`` refuses anything an installation must not
trust. Nothing here imports the application, so the checks hold on a bare CI
runner.
"""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BUILD = ROOT / "scripts" / "build_library_index.py"
VERIFY = ROOT / "scripts" / "verify_library_index.py"
DEFAULT_ANNOTATIONS = ROOT / "library" / "annotations.json"


def run(script: Path, *arguments: object) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, "-I", str(script), *[str(item) for item in arguments]],
        capture_output=True,
        text=True,
        cwd=ROOT,
    )


def make_bundle(
    directory: Path,
    *,
    version: str = "2.6.15",
    name: str = "main",
    platform: str = "",
    operator_count: int = 7,
    reader_count: int = 3,
    environments: int = 2,
    packages: tuple = (("operonsi-core", "2.6.15"),),
) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"operonsi-library-{name}-v{version}{platform}.operon-library.zip"
    library = {
        "format": "operonsi-library-bundle/1",
        "bundle_format": "operonsi-library-bundle/1",
        "library_version": version,
        "library_name": name,
        "operator_protocol": {"version": 3},
        "minimum_application": "5.11.4",
        "builder": {"name": "test-builder"},
        "packages": [{"name": package, "version": release} for package, release in packages],
        "descriptor_count": operator_count + reader_count,
        "operator_count": operator_count,
        "reader_count": reader_count,
    }
    document = {
        "version": version,
        "environments": {f"env{index}": {"python": "3.11"} for index in range(environments)},
    }
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("library.json", json.dumps(library))
        archive.writestr("environments.json", json.dumps(document))
        archive.writestr("descriptors.json", "{}")
    return path


def annotation_repository(tmp_path: Path, *, drop: tuple = (), **overrides: object) -> Path:
    """Write library/annotations.json plus the Markdown it points at."""
    library = tmp_path / "library"
    library.mkdir(parents=True, exist_ok=True)
    (library / "README.md").write_text("# OperonSI builtin library\n\nOperators for OperonSI Studio.\n", encoding="utf-8")
    document = json.loads(DEFAULT_ANNOTATIONS.read_text(encoding="utf-8"))
    document.update(overrides)
    for field in drop:
        document.pop(field, None)
    path = library / "annotations.json"
    path.write_text(json.dumps(document), encoding="utf-8")
    return path


def build(tmp_path: Path, *arguments: object, bundles: Path | None = None) -> tuple:
    output = tmp_path / "library-index.json"
    bundle_dir = bundles if bundles is not None else tmp_path / "assets"
    completed = run(
        BUILD,
        "--bundle-dir",
        bundle_dir,
        "--annotations",
        tmp_path / "library" / "annotations.json",
        "--repository-root",
        tmp_path,
        "--output",
        output,
        *arguments,
    )
    return completed, output


def load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def test_builds_counts_digests_platforms_and_description(tmp_path: Path) -> None:
    assets = tmp_path / "assets"
    windows = make_bundle(assets, platform="-windows", operator_count=9, reader_count=4, environments=3)
    linux = make_bundle(assets, platform="-linux", operator_count=9, reader_count=4, environments=3)
    annotation_repository(tmp_path)

    completed, output = build(tmp_path, "--generated-at", "2026-12-04T02:00:00Z")

    assert completed.returncode == 0, completed.stderr
    assert "wrote" in completed.stdout
    index = load(output)
    assert index["format"] == "operonsi-library-index/1"
    assert index["repository"] == "lovegavin/OperonSI"
    assert index["generated_at"] == "2026-12-04T02:00:00Z"
    assert len(index["libraries"]) == 1
    entry = index["libraries"][0]
    assert entry["name"] == "main"
    assert entry["library_version"] == "2.6.15"
    assert entry["release_tag"] == "library-v2.6.15"
    assert entry["operator_count"] == 9
    assert entry["reader_count"] == 4
    assert entry["environment_count"] == 3
    assert entry["packages"] == [{"name": "operonsi-core", "version": "2.6.15"}]
    assert entry["annotations"]["name"] == "main"
    assert entry["annotations"]["license"] == "Apache-2.0"
    assert "description" not in entry["annotations"]
    assert entry["description_path"] == "library/README.md"
    assert "OperonSI builtin library" in entry["description_markdown"]
    assert [asset["platform"] for asset in entry["assets"]] == ["linux", "windows"]
    expected_sha = hashlib.sha256(windows.read_bytes()).hexdigest()
    published = {asset["name"]: asset for asset in entry["assets"]}
    assert published[windows.name]["sha256"] == expected_sha
    assert published[windows.name]["size_bytes"] == windows.stat().st_size
    assert published[windows.name]["url"] == (
        "https://github.com/lovegavin/OperonSI/releases/download/library-v2.6.15/" + windows.name
    )
    assert published[linux.name]["sha256"] == hashlib.sha256(linux.read_bytes()).hexdigest()


def test_fixed_generated_at_is_reproducible(tmp_path: Path) -> None:
    make_bundle(tmp_path / "assets")
    annotation_repository(tmp_path)
    first = tmp_path / "first.json"
    second = tmp_path / "second.json"
    for output in (first, second):
        completed = run(
            BUILD,
            "--bundle-dir",
            tmp_path / "assets",
            "--annotations",
            tmp_path / "library" / "annotations.json",
            "--repository-root",
            tmp_path,
            "--generated-at",
            "2026-12-04T02:00:00Z",
            "--output",
            output,
        )
        assert completed.returncode == 0, completed.stderr
    assert first.read_bytes() == second.read_bytes()


def test_missing_annotation_field_blocks_the_publish(tmp_path: Path) -> None:
    make_bundle(tmp_path / "assets")
    annotation_repository(tmp_path, drop=("license",))
    completed, output = build(tmp_path)
    assert completed.returncode == 2
    assert "license" in completed.stderr
    assert not output.exists()


def test_description_must_stay_inside_the_repository(tmp_path: Path) -> None:
    make_bundle(tmp_path / "assets")
    annotation_repository(tmp_path, description="../outside.md")
    completed, output = build(tmp_path)
    assert completed.returncode == 2
    assert "escapes the repository" in completed.stderr
    assert not output.exists()


def test_annotation_name_must_match_the_bundle(tmp_path: Path) -> None:
    make_bundle(tmp_path / "assets", name="main")
    annotation_repository(tmp_path, name="other")
    completed, output = build(tmp_path)
    assert completed.returncode == 2
    assert "main" in completed.stderr and "other" in completed.stderr
    assert not output.exists()


def test_two_assets_for_one_platform_are_rejected(tmp_path: Path) -> None:
    make_bundle(tmp_path / "assets", platform="-windows")
    make_bundle(tmp_path / "assets", platform="-win64")
    annotation_repository(tmp_path)
    completed, output = build(tmp_path)
    assert completed.returncode == 2
    assert "more than one asset for platform" in completed.stderr
    assert not output.exists()


def release_manifest(tmp_path: Path, minimum: str = "5.11.4") -> Path:
    path = tmp_path / "release.json"
    path.write_text(json.dumps({"version": "2.6.15", "minimum_application": minimum}), encoding="utf-8")
    return path


def test_verify_accepts_a_generated_index(tmp_path: Path) -> None:
    make_bundle(tmp_path / "assets", platform="-windows")
    make_bundle(tmp_path / "assets", platform="-linux")
    annotation_repository(tmp_path)
    completed, output = build(tmp_path)
    assert completed.returncode == 0, completed.stderr
    verified = run(
        VERIFY,
        output,
        "--bundle-dir",
        tmp_path / "assets",
        "--annotations",
        tmp_path / "library" / "annotations.json",
        "--release",
        release_manifest(tmp_path),
    )
    assert verified.returncode == 0, verified.stderr
    assert "ok — 1 library, 2 asset(s)" in verified.stdout


def test_verify_rejects_a_stale_digest(tmp_path: Path) -> None:
    make_bundle(tmp_path / "assets")
    annotation_repository(tmp_path)
    completed, output = build(tmp_path)
    assert completed.returncode == 0, completed.stderr
    index = load(output)
    index["libraries"][0]["assets"][0]["sha256"] = "0" * 64
    output.write_text(json.dumps(index), encoding="utf-8")
    verified = run(VERIFY, output, "--bundle-dir", tmp_path / "assets")
    assert verified.returncode == 2
    assert "does not match the published digest" in verified.stderr


def test_verify_rejects_a_foreign_asset_url(tmp_path: Path) -> None:
    make_bundle(tmp_path / "assets")
    annotation_repository(tmp_path)
    completed, output = build(tmp_path)
    assert completed.returncode == 0, completed.stderr
    index = load(output)
    index["libraries"][0]["assets"][0]["url"] = "https://evil.example/payload.operon-library.zip"
    output.write_text(json.dumps(index), encoding="utf-8")
    verified = run(VERIFY, output)
    assert verified.returncode == 2
    assert "url must be" in verified.stderr


def test_verify_rejects_missing_annotations(tmp_path: Path) -> None:
    make_bundle(tmp_path / "assets")
    annotation_repository(tmp_path)
    completed, output = build(tmp_path)
    assert completed.returncode == 0, completed.stderr
    index = load(output)
    del index["libraries"][0]["annotations"]["license"]
    output.write_text(json.dumps(index), encoding="utf-8")
    verified = run(VERIFY, output)
    assert verified.returncode == 2
    assert "annotations missing license" in verified.stderr


def test_verify_rejects_a_release_minimum_mismatch(tmp_path: Path) -> None:
    make_bundle(tmp_path / "assets")
    annotation_repository(tmp_path)
    completed, output = build(tmp_path)
    assert completed.returncode == 0, completed.stderr
    verified = run(VERIFY, output, "--release", release_manifest(tmp_path, minimum="5.12.0"))
    assert verified.returncode == 2
    assert "must equal the release manifest value" in verified.stderr


def test_verify_rejects_a_tampered_bundle(tmp_path: Path) -> None:
    bundle = make_bundle(tmp_path / "assets")
    annotation_repository(tmp_path)
    completed, output = build(tmp_path)
    assert completed.returncode == 0, completed.stderr
    with bundle.open("ab") as handle:
        handle.write(b"tampered")
    verified = run(VERIFY, output, "--bundle-dir", tmp_path / "assets")
    assert verified.returncode == 2
    combined = verified.stderr
    assert "does not match the published digest" in combined or "does not match the published" in combined


def test_verify_json_mode_reports_a_verdict(tmp_path: Path) -> None:
    make_bundle(tmp_path / "assets")
    annotation_repository(tmp_path)
    completed, output = build(tmp_path)
    assert completed.returncode == 0, completed.stderr
    verified = run(VERIFY, output, "--bundle-dir", tmp_path / "assets", "--json")
    assert verified.returncode == 0, verified.stderr
    verdict = json.loads(verified.stdout)
    assert verdict["ok"] is True
    assert verdict["libraries"] == 1
    assert verdict["assets"] == 1
