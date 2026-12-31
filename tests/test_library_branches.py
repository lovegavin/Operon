"""Exercise named releases and archival inspection under docs/protocol/operator-library.md."""
from __future__ import annotations

import hashlib
import io
import json
from pathlib import Path
import shutil
import zipfile

import pytest

import operonsi
from operonsi import libraries
from operonsi.library_install import (
    LibraryFormatError, _conflicts, _wheel_modules, inspect_library, install_library, libraries_view,
)
from operonsi.plugins import PluginManager
from operonsi_sdk.declarations import declaration_hash
from library_fixtures import counting_wheel
from test_fixed_library_package import make_package


def _zip(entries: dict[str, bytes]) -> bytes:
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, content in entries.items():
            archive.writestr(name, content)
    return stream.getvalue()


def _library(directory: Path, *, name: str, module: str, operator: str,
             package: str, version: str = "0.1.0", library_version: str = "0.0.0") -> Path:
    source = (
        '"""Synthetic operator used only by branch-coexistence tests."""\n\n\n'
        f"class {operator.title().replace('_', '')}Step:\n"
        "    def run(self, inputs, parameters):\n"
        "        return inputs\n"
    ).encode("utf-8")
    parameters = {"type": "object", "properties": {}, "additionalProperties": False}
    filename = f"{module}.py"
    descriptor = {
        "protocol_version": 1,
        "id": operator,
        "version": version,
        "kind": "operator",
        "entry_point": f"{module}:{operator.title().replace('_', '')}Step",
        "code_sha": "",
        "declaration_sha": "",
        "title": operator.replace("_", " ").title(),
        "description": "Synthetic operator used by branch tests.",
        "category": "Test",
        "parameters_schema": parameters,
        "inputs_arity": 1,
        "outputs": ["result"],
        "output_parameter": None,
        "contracts": {
            "inputs": [{"schema": {"type": "object"}}],
            "output": {"mode": "declare", "schema": {"type": "object"}},
        },
        "resources": {"memory_modes": ["memory"]},
    }
    digest = hashlib.sha256()
    digest.update(filename.encode("utf-8") + b"\0")
    digest.update(source)
    descriptor["code_sha"] = digest.hexdigest()
    descriptor["declaration_sha"] = declaration_hash(descriptor)
    info = f"{package.replace(chr(45), chr(95))}-{version}.dist-info"
    wheel_files = {
        filename: source,
        f"{module}.parameters.json": (json.dumps(parameters, indent=2) + "\n").encode("utf-8"),
        f"{info}/METADATA": (
            f"Metadata-Version: 2.1\nName: {package}\nVersion: {version}\n"
            "Summary: branch test\nRequires-Python: >=3.10\n"
        ).encode("utf-8"),
        f"{info}/WHEEL": b"Wheel-Version: 1.0\nGenerator: tests\nRoot-Is-Purelib: true\nTag: py3-none-any\n",
        f"{info}/operonsi.json": json.dumps(
            {"protocol_version": 1, "name": package, "version": version, "descriptors": [descriptor]},
            indent=2,
        ).encode("utf-8"),
    }
    record = [
        f"{entry},sha256={hashlib.sha256(content).hexdigest()},{len(content)}"
        for entry, content in wheel_files.items()
    ]
    record.append(f"{info}/RECORD,,")
    wheel_files[f"{info}/RECORD"] = ("\n".join(record) + "\n").encode("utf-8")
    wheel = _zip(wheel_files)
    wheel_name = f"{package.replace('-', '_')}-{version}-py3-none-any.whl"
    document = {
        "format": "operonsi.library",
        "library_version": library_version,
        "bundle_format": 1,
        "operator_protocol": {"version": 1, "revision": "1.0"},
        "minimum_application": operonsi.__version__,
        "builder": {"name": "tests", "version": "1.0.0"},
        "packages": [{
            "name": package,
            "version": version,
            "wheel": f"wheels/{wheel_name}",
            "wheel_sha256": hashlib.sha256(wheel).hexdigest(),
            "code_sha": descriptor["code_sha"],
            "entry_points": {operator: descriptor["entry_point"]},
        }],
    }
    entries = {
        "library.json": json.dumps(document, indent=2).encode("utf-8"),
        f"wheels/{wheel_name}": wheel,
    }
    entries["SHA256SUMS"] = "".join(
        f"{hashlib.sha256(content).hexdigest()}  {entry}\n" for entry, content in entries.items()
    ).encode("utf-8")
    target = directory / f"operonsi-library-{library_version}-{name}.operon-library.zip"
    target.write_bytes(_zip(entries))
    return target


def _release(directory, name, version):
    source, _ = make_package(directory, library=name, version=version)
    return Path(counting_wheel(source))


def test_two_libraries_coexist_with_metadata(tmp_path):
    data = tmp_path / "data"
    pins = {}
    for name, version in (("main", "1.0.0"), ("fork", "1.0.0"), ("main", "1.1.0")):
        wheel = _release(tmp_path, name, version)
        row = libraries.install_library(data, wheel)
        pins[name, version] = hashlib.sha256(wheel.read_bytes()).hexdigest()
        assert row["digest"] == pins[name, version]
        assert len(libraries.list_libraries(data)) == len(pins)
    records = libraries.list_libraries(data)
    assert {(row["name"], row["version"]): row["digest"] for row in records} == pins
    operators = libraries.list_operators(data)
    expected = {(n, v, n + "." + op) for n, v in pins for op in ("count", "length")}
    assert len(operators) == len(expected)
    assert {(r["library_id"], r["library_version"], r["operator_id"]) for r in operators} == expected
    with pytest.raises(libraries.LibraryError) as error:
        libraries.show_operator(data, "main", "main.count")
    assert error.value.code == "operator_ambiguous"
    for n, v, op in expected:
        info = libraries.show_operator(data, n, op, library_version=v)["declaration"]
        assert (info["library_id"], info["library_version"], info["operator_id"]) == (n, v, op)


def _inspect_historical_archive(path):
    result = inspect_library(path)
    try:
        package, = result["manifest"]["packages"]
        return dict(identifiers=list(package["entry_points"]), package_names=[package["name"]],
                    modules=_wheel_modules(result["directory"] / package["wheel"]))
    finally:
        shutil.rmtree(result["directory"])


@pytest.mark.parametrize(("module", "operator", "package", "expected"), [
    ("beta_step", "alpha_scale", "operonsi-beta", {("identifier", "alpha_scale")}),
    ("alpha_step", "beta_scale", "operonsi-alpha", {("package", "operonsi-alpha"), ("module", "alpha_step")}),
    ("beta_step", "beta_scale", "operonsi-beta", set()),
])
def test_historical_zip_conflicts_are_inspectable_without_install(tmp_path, module, operator, package, expected):
    base = _library(tmp_path, name="one", module="alpha_step", operator="alpha_scale", package="operonsi-alpha")
    other = _library(tmp_path, name="two", module=module, operator=operator, package=package)
    manager = PluginManager(tmp_path / "data")
    installed = {"main": dict(_inspect_historical_archive(base), library_name="main", library_version="0.0.0")}
    conflicts = _conflicts(installed, "fork", "fork", "0.0.0", **_inspect_historical_archive(other))
    assert {(c["kind"], c["id"]) for c in conflicts} == expected
    for archive in (base, other):
        before = archive.read_bytes()
        with pytest.raises(LibraryFormatError) as error:
            install_library(manager, archive)
        assert error.value.code == "wheel_required"
        assert archive.read_bytes() == before
    assert libraries_view(manager)["count"] == 0


def test_uninstall_keeps_other_library(tmp_path):
    data = tmp_path / "data"
    for name in ("main", "fork"):
        libraries.install_library(data, _release(tmp_path, name, "1.0.0"))
    other, = libraries.list_libraries(data, name="fork")
    remaining = libraries.library_path(data, "fork", "1.0.0")

    def snapshot():
        return {p.relative_to(remaining): p.read_bytes() for p in remaining.rglob("*") if p.is_file()}

    before = snapshot()
    removed = libraries.uninstall_library(data, "main", "1.0.0")
    assert removed["name"] == "main" and not Path(removed["path"]).exists()
    assert before and snapshot() == before
    assert libraries.list_libraries(data) == [other]
    assert {item["operator_id"] for item in libraries.list_operators(data)} == {"fork.count", "fork.length"}
