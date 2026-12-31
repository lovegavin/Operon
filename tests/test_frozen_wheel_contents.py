"""Isolated dependency preflight and worker checks for docs/protocol/capsule-run.md."""

from base64 import urlsafe_b64encode
from hashlib import sha256
from io import BytesIO
import json
import sys
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

import pytest

from operonsi.capsules import interpreter, sources, wheels
from runtime_assets import prepare
from test_analysis_placement import Scheduler
from test_frozen_wheel_environments import _build, _provision


def _package(tmp_path, *, project="ledger_rates", modules=None, headers="", change="", short=False,
             tag="py3-none-any"):
    name = f"{project}-1.0.0"
    mount = project + ".whl" if short else f"{name}-{tag}.whl"
    info = name + ".dist-info/"
    payload = {
        **(modules if modules is not None else {"ledger_rates.py": b"rate = 42\n"}),
        info + "METADATA": f"Metadata-Version: 2.1\nName: {project}\nVersion: 1.0.0\n{headers}\n".encode(),
        info + "WHEEL": f"Wheel-Version: 1.0\nRoot-Is-Purelib: true\nTag: {tag}\n".encode(),
    }
    if change == "wrong name":
        payload[info + "METADATA"] = payload[info + "METADATA"].replace(project.encode(), b"other")
    elif change in ("abi", "python", "platform", "tags"):
        tag = {"abi": "py3-cp312-any", "python": "py2-none-any", "platform": "py3-none-win_amd64",
               "tags": "py311-none-any"}[change]
        payload[info + "WHEEL"] = payload[info + "WHEEL"].replace(b"py3-none-any", tag.encode())
        if change != "tags":
            mount = mount.replace("py3-none-any", tag)
    elif change == "invalid tag":
        payload[info + "WHEEL"] = payload[info + "WHEEL"].replace(b"py3", b"\xff")
    elif change == "binary":
        payload[info + "WHEEL"] = payload[info + "WHEEL"].replace(b"true", b"false")
    elif change == "bad wheel version":
        payload[info + "WHEEL"] = payload[info + "WHEEL"].replace(b"1.0", b"2.0")
    elif change == "missing metadata":
        del payload[info + "METADATA"]
    if change == "filename":
        mount = mount.replace("1.0.0", "1.0.1")
    record = info + "RECORD"
    rows = []
    for filename, data in payload.items():
        digest = urlsafe_b64encode(sha256(data).digest()).rstrip(b"=").decode()
        rows.append(f"{filename},sha256={digest},{len(data)}\n")
    if change == "record omits file":
        rows.pop(0)
    if change == "duplicate row":
        rows.append(rows[0])
    if change == "hash":
        rows[0] = rows[0].replace("sha256=", "sha256=bad")
    if change == "length":
        rows[0] = rows[0].rsplit(",", 1)[0] + ",0\n"
    if change != "no record":
        payload[record] = ("".join(rows) + f"{record},,\n").encode()
    data = BytesIO()
    with ZipFile(data, "w") as archive:
        for filename, content in payload.items():
            entry = ZipInfo(filename)
            # Windows normalizes a separator at construction. Keep the test's raw archive bytes.
            entry.filename = filename
            entry.compress_type = ZIP_DEFLATED
            if change == "symlink" and filename == "ledger_rates.py":
                entry.create_system = 3
                entry.external_attr = 0o120777 << 16
            archive.writestr(entry, content)
    payload = data.getvalue()
    (tmp_path / mount).write_bytes(payload)
    return {"id": project, "kind": "file", "mount": mount, "required": True,
            "selector": {"sha256": sha256(payload).hexdigest()}}


def _validate(directory, assets, source="import ledger_rates", *, python_version=None):
    metadata = {"assets": assets, "environment": [item["id"] for item in assets]}
    missing = "fcntl" if sys.platform == "win32" else "winreg"
    wheels.validate_environment(directory, interpreter._wheels(metadata), assets, source,
                                python_version=python_version or sys.version_info[:3],
                                stdlib_names=sys.stdlib_module_names, missing_stdlib=frozenset({missing}))
    return metadata


@pytest.mark.parametrize("change", [
    "hash", "length", "no record", "record omits file", "duplicate row", "missing metadata", "wrong name",
    "filename", "abi", "python", "platform", "tags", "binary", "bad wheel version", "symlink", "invalid tag",
])
def test_invalid_wheel_rejected_even_with_a_valid_outer_digest(tmp_path, change):
    asset = _package(tmp_path, change=change)
    with pytest.raises(ValueError, match="invalid Python wheel"):
        _validate(tmp_path, [asset])


@pytest.mark.parametrize("modules", [
    {"different_name.py": b""}, {"ledger_rates.py": b"def if\n"},
    {"ledger_rates/__init__.py": b"", "ledger_rates.py": b""},
    {"ledger_rates/rows.py": b""}, {"ledger_rates.py": b"import undeclared_module\n"},
    {"ledger_rates/__init__.py": b"from .missing import price\n"},
    {"ledger_rates.py": b"from .invalid import price\n"},
    *({"ledger_rates.py": b"", name: b""} for name in (
        "csv.py", "ledger_rates.pyc", "LEDGER_RATES.py", "lib.so", "run.pth", "native.pyd",
        "../outside.py", "rates.data/scripts/run")),
])
def test_unsupported_content_rejected_before_import(tmp_path, modules):
    asset = _package(tmp_path, modules=modules)
    with pytest.raises(ValueError):
        _validate(tmp_path, [asset])
    assert list(tmp_path.iterdir()) == [tmp_path / asset["mount"]]


@pytest.mark.parametrize("header", [
    "Requires-Python: >=99", "Requires-Dist: missing>=1", "Requires-Dist: ledger-addon>=2",
    "Requires-Dist: ledger-addon @ https://example.invalid/addon.whl",
])
def test_dependencies_must_be_satisfied_in_the_same_cache(tmp_path, header):
    rate = _package(tmp_path, headers=header + "\n")
    addon = _package(tmp_path, project="ledger_addon", modules={"ledger_addon.py": b""})
    with pytest.raises(ValueError):
        _validate(tmp_path, [rate, addon])


def test_undeclared_file_and_missing_dotted_imports_are_rejected(tmp_path):
    entry = "from ledger_rates.rows import rate\n"
    with pytest.raises(ValueError, match="undeclared"):
        sources.collect("operator.py", {"operator.py": entry}, assets=[{"id": "ledger_rates", "mount": "x.csv"}])
    asset = _package(tmp_path)
    for source in (entry, 'import importlib\nimportlib.import_module("ledger_rates.rows")'):
        with pytest.raises(ValueError, match="missing module"):
            _validate(tmp_path, [asset], source)
    with pytest.raises(ValueError, match="ambiguous"):
        sources.collect("operator.py", {"operator.py": entry, "ledger_rates.py": b""},
                        assets=[dict(asset, id="rates_v1")])


def test_compressed_package_imports_happen_only_in_the_isolated_worker(tmp_path, monkeypatch, record_property):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("PYTHONPATH", str(tmp_path))
    (tmp_path / "csv.py").write_text("raise RuntimeError('cache root is not a package path')\n")
    (tmp_path / "host_only.py").write_text("value = 1\n")
    sentinel = tmp_path / "loaded"
    package = _package(tmp_path, short=True, headers=(
        "Requires-Python: >=3.11\nRequires-Dist: ledger-addon==1.0.0\n"
        'Requires-Dist: skipped; python_version < "3.0"\n'
    ), modules={
        "ledger_rates/__init__.py": b'from pathlib import Path\nPath("loaded").touch()\nfrom .rows import rate\n',
        "ledger_rates/rows.py": b"from ledger_addon import apply\nrate = apply(4)\n",
    })
    addon = _package(tmp_path, project="ledger_addon", modules={"ledger_addon.py": b"def apply(x): return x * 3\n"})
    source = """import csv, sys, importlib.util
from ledger_rates.rows import rate
def run(inputs, params):
    assert sys.flags.isolated and sys.flags.no_site and sys.dont_write_bytecode
    assert importlib.util.find_spec("host_only") is None
    assert importlib.util.find_spec("packaging") is None
    return {"value": next(csv.reader([str(rate)]))[0]}
"""
    before = list(sys.path)
    assets = [package, addon]
    metadata = _validate(tmp_path, assets, source)
    assert not sentinel.exists()
    assert sys.path == before and "ledger_rates" not in sys.modules
    env = prepare(tmp_path, metadata, source)
    result = interpreter._run(env, (metadata, source), {}, {})
    assert result == {"value": "12"} and sentinel.is_file()
    assert sys.path == before and "ledger_rates" not in sys.modules and not list(tmp_path.rglob("*.pyc"))
    sentinel.unlink()
    (tmp_path / addon["mount"]).write_bytes(b"modified")
    with pytest.raises(ValueError, match="changed after preparation"):
        interpreter._run(env, (metadata, source), {}, {})
    assert not sentinel.exists()
    with pytest.raises(ValueError, match="invalid Python wheel"):
        _validate(tmp_path, assets, source)
    record_property("isolated_package", json.dumps({"result": result, "assets": assets}))


def test_selected_compute_worker_uses_its_own_prepared_wheel(tmp_path, monkeypatch, record_property):
    ws, cap, catalog, files = _build(tmp_path, monkeypatch, "adjust")
    _provision(ws, catalog, files)
    scheduler = Scheduler(monkeypatch)
    monkeypatch.setattr(interpreter.nodes, "select_for_run",
                        lambda *args: {"name": "roomy", "score": 0.9, "partition": "batch"})
    record = ws.run(cap, retain_forms=True)
    assert scheduler.steps == ["roomy", "roomy"]
    assert record["compute_node"] == "roomy"
    assert record["result"] == {} and record["steps"][-1]["outputs"]["form"]["data"] == [[18]]
    assert [step["outputs"]["version"] for step in record["steps"]] == ["1.0.0", "2.0.0"]
    assert not list((ws.base / "cache").iterdir())
    record_property("simulated_scheduler_real_workers", json.dumps(record))


@pytest.mark.parametrize("version", [(3, 10, 14), (3, 11, 9), (3, 12, 8)])
def test_python_tags_and_version_markers_follow_the_declared_interpreter(tmp_path, version, record_property):
    minor = version[1]
    full = ".".join(map(str, version))
    rate = _package(tmp_path, headers=(
        f"Requires-Python: =={full}\n"
        f'Requires-Dist: missing; python_version != "3.{minor}"\n'
        f'Requires-Dist: missing; python_full_version != "{full}"\n'
        f'Requires-Dist: missing; implementation_version != "{full}"\n'))
    _validate(tmp_path, [rate], python_version=version)
    with pytest.raises(ValueError):
        _validate(tmp_path, [rate], python_version=(3, minor, 1))
    marker = _package(tmp_path, headers=f'Requires-Dist: missing; python_full_version == "{full}"\n')
    with pytest.raises(ValueError, match="missing or incompatible"):
        _validate(tmp_path, [marker], python_version=version)
    _validate(tmp_path, [marker], python_version=(3, minor, 1))
    exact = _package(tmp_path, tag=f"cp3{minor}-none-any")
    _validate(tmp_path, [exact], python_version=version)
    with pytest.raises(ValueError):
        _validate(tmp_path, [exact], python_version=(3, minor + 1, 1))
    record_property("target_version", json.dumps({"version": version, "exact_tag": exact["mount"]}))


def test_source_syntax_incompatible_with_target_version_fails_during_assembly(tmp_path):
    source = "try:\n    pass\nexcept* ValueError:\n    pass\n"
    rate = _package(tmp_path, modules={"ledger_rates.py": source.encode()})
    _validate(tmp_path, [rate], python_version=(3, 11, 0))
    with pytest.raises(ValueError):
        _validate(tmp_path, [rate], python_version=(3, 10, 0))
    rate = _package(tmp_path)
    with pytest.raises(ValueError, match="operator requires"):
        _validate(tmp_path, [rate], source, python_version=(3, 10, 0))


def test_imports_follow_the_target_standard_library_even_without_wheels(tmp_path):
    target = dict(python_version=(3, 10, 14), stdlib_names=sys.stdlib_module_names - {"tomllib"},
                  missing_stdlib=frozenset())
    with pytest.raises(ValueError, match="undeclared"):
        wheels.validate_environment(tmp_path, {}, [], "import tomllib", **target)
    wheels.validate_environment(tmp_path, {}, [], "import csv", **target)
    asset = _package(tmp_path, modules={"ledger_rates.py": b"import tomllib\n"})
    pins = interpreter._wheels({"assets": [asset]})
    with pytest.raises(ValueError, match="missing import"):
        wheels.validate_environment(tmp_path, pins, [asset], "import ledger_rates", **target)
    wheels.validate_environment(tmp_path, pins, [asset], "import ledger_rates", python_version=(3, 11, 1),
                                stdlib_names=frozenset({"tomllib"}), missing_stdlib=frozenset())
    with pytest.raises(ValueError, match="invalid Python wheel"):
        wheels.validate_environment(tmp_path, pins, [asset], "import ledger_rates",
                                    python_version=(3, 11, 1), missing_stdlib=frozenset(),
                                    stdlib_names=frozenset({"ledger_rates", "tomllib"}))


def test_backslash_member_is_rejected_even_if_the_host_normalizes_it(tmp_path):
    asset = _package(tmp_path, modules={"ledger_rates.py": b"", r"sub\path.txt": b"data"})
    path = tmp_path / asset["mount"]
    with ZipFile(path) as archive:
        assert any(item.orig_filename == r"sub\path.txt" for item in archive.infolist())
        with pytest.raises(ValueError, match="invalid or duplicate wheel entry"):
            wheels._members(archive)
    with pytest.raises(ValueError, match="invalid Python wheel"):
        _validate(tmp_path, [asset])


def test_missing_platform_module_in_operator_or_wheel_fails_preparation(tmp_path):
    missing = "fcntl" if sys.platform == "win32" else "winreg"
    assert missing in sys.stdlib_module_names
    rate = _package(tmp_path)
    with pytest.raises(ValueError, match=missing):
        _validate(tmp_path, [rate], source=f"import {missing}\nimport ledger_rates")
    rate = _package(tmp_path, modules={"ledger_rates.py": f"import {missing}\n".encode()})
    with pytest.raises(ValueError, match=missing):
        _validate(tmp_path, [rate])
    optional = f"try:\n    import {missing}\nexcept ImportError:\n    pass\n"
    rate = _package(tmp_path, modules={"ledger_rates.py": optional.encode()})
    _validate(tmp_path, [rate])
