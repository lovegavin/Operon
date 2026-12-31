"""Tests for the standalone library builder."""

from __future__ import annotations

import csv
import io
import json
import shutil
from hashlib import sha256
from pathlib import Path
from zipfile import ZipFile

import pytest

from operonsi_library_builder import manifest, wheel
from operonsi_library_builder.build import build_library
from operonsi_library_builder.cli import main as cli_main
from operonsi_library_builder.descriptors import canonical_module
from operonsi_library_builder.gate import builder_import_violations, gate
from operonsi_library_builder.identity import code_identity, file_sha256
from operonsi_sdk.declarations import declaration_hash
from operonsi_sdk.protocol import Descriptor

REPO = Path(__file__).resolve().parents[1]
SEED = REPO / "library" / "seed"
PACKAGE_ROOT = Path(__file__).resolve().parents[1] / "operonsi_library_builder"


def _copy(source: Path, target: Path) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(source, target)


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


@pytest.fixture()
def synthetic_seed(tmp_path: Path) -> Path:
    seed = tmp_path / "seed"
    steps = seed / "src" / "task" / "step" / "steps"
    readers = seed / "src" / "reader" / "readers"
    _write(
        seed / "operonsi" / "builtin_packages.json",
        json.dumps(
            {
                "protocol_version": 1,
                "packages": [
                    {"name": "operonsi-core"},
                    {"name": "operonsi-microbiome"},
                    {"name": "operonsi-readers"},
                ],
            }
        ),
    )
    _write(
        seed / "operonsi" / "environments.json",
        json.dumps({"version": 1, "environments": {"core": {}}}),
    )
    _write(
        seed / "operonsi" / "environment_assignments.json",
        json.dumps({"default": "core", "operators": {"aggregate": "core", "RnkReader": "core", "sc_spatial_neighbors": "core"}}),
    )

    for name in (
        "sc_spatial_neighbors.py",
        "sc_spatial_neighbors.ScSpatialNeighborsStep.parameters.json",
    ):
        _copy(SEED / "src" / "task" / "step" / "steps" / name, steps / name)
    for name in (
        "aggregate.py",
        "aggregate.parameters.json",
    ):
        _copy(SEED / "src" / "task" / "step" / "steps" / name, steps / name)
    for name in (
        "rnk_reader.py",
        "rnk_reader.RnkReader.parameters.json",
    ):
        _copy(SEED / "src" / "reader" / "readers" / name, readers / name)

    _write(steps / "_b65_common.py", "def numeric(*args, **kwargs):\n    raise NotImplementedError\n")
    _write(steps / "shared_support.py", "VALUE = 1\n")
    _write(
        readers / "_gsea_common.py",
        "from src.reader.readers import _table_common\n\nVALUE = 1\n",
    )
    _write(readers / "_table_common.py", "VALUE = 2\n")
    return seed


def _package(document: dict, name: str) -> dict:
    return next(package for package in document["packages"] if package["name"] == name)


def test_identity_is_deterministic_and_normalizes_newlines() -> None:
    assert code_identity({"a.py": b"x\r\ny\r"}) == code_identity({"a.py": b"x\ny\n"})
    assert code_identity({"a.py": b"x", "b.py": b"y"}) == code_identity({"b.py": b"y", "a.py": b"x"})
    assert code_identity({"a.py": b"x", "notes.md": b"one"}) == code_identity(
        {"a.py": b"x", "notes.md": b"two"}
    )
    assert code_identity({"a.py": b"x"}) != code_identity({"b.py": b"x"})
    assert file_sha256(b"x") == sha256(b"x").hexdigest()
    assert canonical_module("operonsi-core") == "operonsi_core"
    assert canonical_module("operonsi.readers") == "operonsi_readers"


def test_wheel_is_reproducible() -> None:
    files = {"operonsi_demo/__init__.py": b'"""demo"""\n', "operonsi_demo/mod.py": b"VALUE = 1\n"}
    descriptors = [
        {
            "id": "demo",
            "kind": "operator",
            "entry_point": "operonsi_demo.mod:DemoStep",
            "code_sha": "a" * 64,
        }
    ]
    first = wheel.build_wheel(
        "operonsi-demo", "0.0.0", files, code_sha="a" * 64, descriptors=descriptors
    )
    second = wheel.build_wheel(
        "operonsi-demo", "0.0.0", files, code_sha="a" * 64, descriptors=descriptors
    )
    assert first == second
    assert wheel.wheel_filename("operonsi-demo", "0.0.0") == "operonsi_demo-0.0.0-py3-none-any.whl"

    with ZipFile(io.BytesIO(first)) as archive:
        names = archive.namelist()
        assert names[:-1] == sorted(names[:-1])
        assert names[-1] == "operonsi_demo-0.0.0.dist-info/RECORD"
        assert all(info.date_time == (1980, 1, 1, 0, 0, 0) for info in archive.infolist())

        metadata = archive.read("operonsi_demo-0.0.0.dist-info/METADATA").decode("utf-8")
        assert "Metadata-Version: 2.1" in metadata
        assert "Name: operonsi-demo" in metadata
        assert "Version: 0.0.0" in metadata
        assert "Requires-Python: >=3.11" in metadata

        wheel_metadata = archive.read("operonsi_demo-0.0.0.dist-info/WHEEL").decode("utf-8")
        assert "Wheel-Version: 1.0" in wheel_metadata
        assert "Generator: OperonSI library" in wheel_metadata
        assert "Root-Is-Purelib: true" in wheel_metadata
        assert "Tag: py3-none-any" in wheel_metadata

        identity = json.loads(archive.read("operonsi_demo-0.0.0.dist-info/operonsi_identity.json"))
        assert identity == {"package": "operonsi-demo", "version": "0.0.0", "code_sha": "a" * 64}

        install = json.loads(archive.read("operonsi_demo-0.0.0.dist-info/operonsi.json"))
        assert install == {
            "protocol_version": 1,
            "name": "operonsi-demo",
            "version": "0.0.0",
            "title": None,
            "origin": "wheel",
            "descriptors": descriptors,
        }
        points = archive.read("operonsi_demo-0.0.0.dist-info/entry_points.txt").decode("utf-8")
        assert "[operonsi.operators]" in points
        assert "[operonsi.readers]" in points
        assert "demo = operonsi_demo.mod:DemoStep" in points

        record = list(csv.reader(io.StringIO(archive.read("operonsi_demo-0.0.0.dist-info/RECORD").decode())))
        assert record[-1] == ["operonsi_demo-0.0.0.dist-info/RECORD", "", ""]
        recorded = {row[0]: row for row in record}
        assert set(recorded) == set(names)
        for name, row in recorded.items():
            if name.endswith("RECORD"):
                continue
            algorithm, _, value = row[1].partition("=")
            assert algorithm == "sha256"
            assert value == wheel_b64(archive.read(name))
            assert row[2] == str(len(archive.read(name)))


def wheel_b64(data: bytes) -> str:
    import base64

    return base64.urlsafe_b64encode(sha256(data).digest()).rstrip(b"=").decode("ascii")


def test_synthetic_build_manifest_and_descriptors(synthetic_seed: Path, tmp_path: Path) -> None:
    result = build_library(synthetic_seed, tmp_path / "dist")
    document = result.document

    assert set(document) == manifest.LIBRARY_KEYS
    assert document["format"] == "operonsi.library"
    assert document["operator_protocol"] == {"version": 1, "revision": "1.0"}
    assert document["descriptor_count"] == result.descriptors == 3
    assert document["operator_count"] == 2
    assert document["reader_count"] == 1
    assert [package["name"] for package in document["packages"]] == [
        "operonsi-core",
        "operonsi-microbiome",
        "operonsi-readers",
    ]

    core = _package(document, "operonsi-core")
    assert core["kind_counts"] == {"operator": 1, "reader": 0}
    assert core["entry_points"] == {
        "sc_spatial_neighbors": "operonsi_core.steps.sc_spatial_neighbors:ScSpatialNeighborsStep"
    }
    microbiome = _package(document, "operonsi-microbiome")
    assert microbiome["entry_points"] == {
        "aggregate": "operonsi_microbiome.steps.aggregate:AggregateStep"
    }
    readers = _package(document, "operonsi-readers")
    assert readers["kind_counts"] == {"operator": 0, "reader": 1}
    assert readers["entry_points"] == {"RnkReader": "operonsi_readers.readers.rnk_reader:RnkReader"}
    assert set(manifest.package_pins(document)) == {
        "sc_spatial_neighbors",
        "aggregate",
        "RnkReader",
    }
    assert manifest.package_pins(document)["aggregate"] == {
        "package": "operonsi-microbiome",
        "version": "0.0.0",
        "code_sha": microbiome["code_sha"],
    }

    entries = manifest.read_entries(result.path)
    descriptors = json.loads(entries["descriptors.json"])
    assert [descriptor["id"] for descriptor in descriptors] == [
        "aggregate",
        "sc_spatial_neighbors",
        "RnkReader",
    ]
    packages_by_id = {
        identifier: package["code_sha"]
        for package in document["packages"]
        for identifier in package["entry_points"]
    }
    for descriptor in descriptors:
        Descriptor.model_validate(descriptor)
        assert declaration_hash(descriptor) == descriptor["declaration_sha"]
        assert descriptor["code_sha"] == packages_by_id[descriptor["id"]]

    with ZipFile(io.BytesIO(entries["wheels/operonsi_core-0.0.0-py3-none-any.whl"])) as archive:
        names = set(archive.namelist())
        source = archive.read("operonsi_core/steps/sc_spatial_neighbors.py").decode("utf-8")
        reader_helper = archive.read("operonsi_core/readers/_gsea_common.py").decode("utf-8")
    assert "src.task.step.steps" not in source
    assert "src.reader.readers" not in reader_helper
    assert "from operonsi_core.steps._b65_common import" in source
    assert "from operonsi_core.readers import _table_common" in reader_helper
    assert "operonsi_core/steps/_b65_common.py" in names
    assert "operonsi_core/steps/shared_support.py" in names
    assert "operonsi_core/readers/_gsea_common.py" in names
    assert "operonsi_core/__init__.py" in names

    with ZipFile(io.BytesIO(entries["wheels/operonsi_core-0.0.0-py3-none-any.whl"])) as archive:
        install = json.loads(archive.read("operonsi_core-0.0.0.dist-info/operonsi.json"))
    assert [descriptor["id"] for descriptor in install["descriptors"]] == ["sc_spatial_neighbors"]
    assert install["name"] == "operonsi-core"

    checks = gate(result.path)
    assert len(checks) == 3 + len(document["packages"])


def test_gate_rejects_tampered_code_sha(synthetic_seed: Path, tmp_path: Path) -> None:
    result = build_library(synthetic_seed, tmp_path / "dist")
    entries = manifest.read_entries(result.path)
    document = json.loads(entries["library.json"])
    document["packages"][0]["code_sha"] = "f" * 64
    entries["library.json"] = manifest.json_bytes(document)
    entries.pop("SHA256SUMS")
    entries["SHA256SUMS"] = manifest.sha256sums(entries)
    tampered = manifest.write_bundle(entries, tmp_path / "tampered.zip")

    with pytest.raises(manifest.BundleError, match="code_sha"):
        gate(tampered)


def test_builder_sources_never_import_operonsi() -> None:
    assert builder_import_violations(PACKAGE_ROOT) == []
    for path in PACKAGE_ROOT.glob("*.py"):
        source = path.read_text(encoding="utf-8")
        assert "import operonsi\n" not in source.replace("import operonsi_sdk", "")
        assert "from operonsi import" not in source


def test_real_seed_build_and_gate(tmp_path: Path) -> None:
    assert (SEED / "operonsi" / "builtin_packages.json").is_file()
    dist = tmp_path / "dist"
    assert cli_main(["build", "--source", str(SEED), "--output", str(dist), "--version", "0.0.0"]) == 0
    bundle = dist / "operonsi-library-main-v0.0.0.operon-library.zip"
    assert bundle.is_file()
    assert cli_main(["verify", "--dist", str(dist)]) == 0

    document, descriptors = manifest.verify_entries(manifest.read_entries(bundle))
    catalog = json.loads((SEED / "operonsi" / "builtin_packages.json").read_text(encoding="utf-8"))
    declared = [d for package in catalog["packages"] for d in package["descriptors"]]
    operators = [d for d in declared if d.get("kind") == "operator"]
    readers = [d for d in declared if d.get("kind") == "reader"]
    assert len(document["packages"]) == len(catalog["packages"])
    assert document["descriptor_count"] == len(declared)
    assert document["operator_count"] == len(operators)
    assert document["reader_count"] == len(readers)
    assert len(descriptors) == len(declared)

    checks = gate(bundle)
    assert len(checks) == 3 + len(document["packages"])
    assert any("verify" in check or "archive verified" in check for check in checks)
