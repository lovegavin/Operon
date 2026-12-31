"""Temporary operator distributions for docs/protocol/operator-library.md tests."""

from contextlib import contextmanager
import csv
from hashlib import sha256
import io
import json
import platform
from pathlib import Path
import subprocess
from shutil import copyfile
from tempfile import TemporaryDirectory

from operonsi.analysis import TABLES
from operonsi.capsules import documentation, interpreter, validation
from operonsi.graphs.bindings import _identity
from operonsi.libraries.manifest import operator_declaration
from operonsi.libraries.package import _build_library_wheel, _check_operators


def legacy_wheel(source, out=None):
    """Reproduce a pre-evidence fixture with the same checks as reading a delivered wheel."""
    return _build_library_wheel(source, out, check=_check_operators)


def table_companions(folder, entry, identifier):
    """Copy the release originals even in tests that mutate their local copy of the code."""
    source = TABLES / identifier
    target = folder / validation.directory(entry)
    target.mkdir(parents=True, exist_ok=True)
    for filename in ("operator.json", "asset-plan.json", "validation.json"):
        copyfile(source / filename, target / filename)
    meta = json.loads((source / "operator.json").read_bytes())
    key = _identity(meta)
    pair = meta, (source / "operator.py").read_bytes().decode("utf-8")
    text = documentation.build({"nodes": []}, {key: pair})[key]
    (target / "operator.md").write_bytes(text.encode("utf-8"))
    return target


def counter_entry(imports, expression, *, newline="\n"):
    """The multi-module fixtures use the same one-cell Form as make_package."""
    code = (imports + '\ndef run(inputs, params):\n'
            '    return {"rows": {"dims": ["sample", "feature"], "data": [[' + expression + ']],\n'
            '                     "labels": {"sample": {"table": 0}, "feature": {"count": 0}},\n'
            '                     "info": {"missing_code": None}, "axis_info": {}}}\n')
    return code.replace("\n", newline).encode()


@contextmanager
def _fixture_environment(metadata, source, resources=None):
    """Use the declared runtime and actual files even for test-only operator measurements."""
    from operonsi.assets import blob_store
    from operonsi.capsules import python_runtime
    from operonsi.capsules.sources import entry_text
    from operonsi.graphs.bindings import validate_declaration
    from runtime_assets import install

    validate_declaration(metadata)
    with TemporaryDirectory() as tmp:
        root = Path(tmp).resolve()
        data = root / "data"
        install(data)
        for name, payload in (resources or {}).items():
            asset = root / name
            asset.write_bytes(payload)
            blob_store.add_asset(data, str(asset))
        cache = root / "cache"
        env = interpreter._prepare(cache, metadata, data)
        python_runtime.prepare(metadata, env, entry_text(source), 30)
        yield env, python_runtime.executable(cache)


def counting_wheel(folder, *, sample="table", feature="count", dependency=None, resources_by_id=None):
    """Measure only the synthetic counters authored in these tests, in a clean interpreter."""
    from operonsi.assets import library_files, local_files, plan
    from operonsi.capsules.sources import collect
    from operonsi.libraries import build_library_wheel
    from operonsi.libraries.manifest import load_manifest, operator_entries
    from operonsi.libraries.package import payload_files

    payload = payload_files(folder)
    manifest = load_manifest(folder / "library.json", payload)
    snapshot = list(operator_entries(manifest, payload))
    projections = library_files.snapshot_sources(payload, manifest["library"], snapshot, None)
    entries = {entry for _, entry, _ in snapshot}
    for path in payload:
        if path.endswith("asset-plan.json"):
            (folder / path).unlink()
    text = "001,1\r\n1,2\r\n"
    count = sum(1 for row in csv.reader(io.StringIO(text, newline=""), strict=True))
    expected = {"rows": {"dims": ["sample", "feature"], "data": [[count]],
                         "labels": {"sample": {sample: 0}, "feature": {feature: 0}},
                         "info": {"missing_code": None}, "axis_info": {}}}
    for metadata, entry, item in snapshot:
        source = collect(entry, payload, assets=metadata["assets"], other_entries=entries)
        parameters = {"limit": 8} if "limit" in metadata["parameters"] else {}
        module, function = item["entry"].rsplit(".", 1)
        assert function == "run"
        resources = {}
        for asset in metadata["assets"]:
            if resources_by_id and asset["id"] in resources_by_id:
                payload_bytes = resources_by_id[asset["id"]]
                assert sha256(payload_bytes).hexdigest() == asset["selector"]["sha256"]
                resources[asset["mount"]] = payload_bytes
            if asset["mount"].endswith(".whl"):
                assert dependency and asset["selector"]["sha256"] == sha256(dependency.read_bytes()).hexdigest()
                resources[asset["mount"]] = dependency.read_bytes()
        with _fixture_environment(metadata, source, resources) as (env, binary):
            paths = [str(folder), *(str(Path(env["HOME"]) / name) for name in resources if name.endswith(".whl"))]
            proc = subprocess.run(
                [str(binary), "-I", "-B", "-S", "-c",
                 "import importlib, json, sys\n"
                 "paths, module, inputs, parameters = json.load(sys.stdin)\n"
                 "sys.path[:0] = paths\n"
                 "print(json.dumps(importlib.import_module(module).run(inputs, parameters)))"],
                env=env, cwd=env["HOME"], input=json.dumps([paths, module, {"csv": text}, parameters]).encode(),
                capture_output=True, timeout=15)
        assert proc.returncode == 0, proc.stderr
        observed = json.loads(proc.stdout)
        assert validation.canonical(observed) == validation.canonical(expected)
        case = dict(reference=dict(implementation="csv.reader", version=platform.python_version()),
                    input=dict(source="Synthetic two-record, headerless CSV", csv=text),
                    parameters=parameters, expected=expected, observed=observed, metric="exact",
                    tolerance=0, deviation=0, scope="Record count and complete single-cell Form.",
                    limitations="No headers, quoted newlines, blank records or truncation tested.")
        target = _measured(folder, entry, metadata, case, source=source)
        selected = projections[_identity(metadata)]
        files = [{**local_files._entry(asset, asset["mount"]), **selected.get(asset["id"], {})}
                 for asset in metadata["assets"]]
        document = plan.finalize_plan({"schema": "asset-plan", "entries": files,
                                       "source": {"type": "operator", "operator": metadata["operator_id"]}})
        (target / "asset-plan.json").write_bytes(validation.canonical(document))
    return build_library_wheel(folder)


def ledger_dependency(folder, operator):
    """Supply the actual zip-imported module bytes used for the external-import comparison."""
    from base64 import urlsafe_b64encode
    from zipfile import ZipFile, ZipInfo

    dependency = folder.parent / "ledger_rates-1.0.0-py3-none-any.whl"
    info = "ledger_rates-1.0.0.dist-info"
    contents = {
        "ledger_rates/__init__.py": b"",
        "ledger_rates/rows.py": (b"def count(rows):\n"
                                 b"    return len(rows.splitlines() if isinstance(rows, str) else list(rows))\n"),
        f"{info}/METADATA": b"Metadata-Version: 2.1\nName: ledger-rates\nVersion: 1.0.0\n\n",
        f"{info}/WHEEL": b"Wheel-Version: 1.0\nGenerator: tests\nRoot-Is-Purelib: true\nTag: py3-none-any\n",
    }
    record = []
    for path, data in contents.items():
        digest = urlsafe_b64encode(sha256(data).digest()).rstrip(b"=").decode()
        record.append(f"{path},sha256={digest},{len(data)}\n")
    contents[f"{info}/RECORD"] = ("".join(record) + f"{info}/RECORD,,\n").encode()
    with ZipFile(dependency, "x") as archive:
        for path, data in contents.items():
            archive.writestr(ZipInfo(path), data)
    operator["environment"].append("ledger_rates")
    operator["assets"].append({
        "id": "ledger_rates", "kind": "file", "mount": "ledger_rates.whl", "required": True,
        "selector": {"sha256": sha256(dependency.read_bytes()).hexdigest()},
    })
    return dependency


_CSV_WRITER = ('def run(inputs, params):\n'
              '    return {"csv": "".join(",".join(map(str, row)) + "\\n" for row in inputs["form"]["data"])}\n')


def csv_writer(folder, library, operator, *, resources=None):
    """Measure the little numeric writer used by the mixed-library fixture."""
    entry = "operators/copies.py"
    assert operator["entry"] == "operators.copies:run"
    (folder / entry).parent.mkdir(parents=True, exist_ok=True)
    (folder / entry).write_bytes(_CSV_WRITER.encode())
    form = {"dims": ["sample", "feature"], "data": [[-2, 3], [0, 4]],
            "labels": {"sample": {"001": 0, "1": 1}, "feature": {"min": 0, "max": 1}},
            "info": {"missing_code": None, "unit": ["cm", "cm"]}, "axis_info": {"feature": ["unit"]}}
    original = validation.canonical(form)
    metadata = operator_declaration(operator, library)
    with _fixture_environment(metadata, _CSV_WRITER, resources) as (env, _):
        result = interpreter._run(env, (metadata, _CSV_WRITER), {"form": form}, {})
    assert original == validation.canonical(form)
    rows = csv.reader(io.StringIO(result["csv"], newline=""), strict=True)
    observed = [[int(v) for v in row] for row in rows]
    assert observed == form["data"]
    case = dict(reference=dict(implementation="csv.reader", version=platform.python_version()),
                input=dict(source="Synthetic 2 by 2 integer Form, headerless comma-separated export", form=form),
                parameters={}, expected=form["data"], observed=observed, metric="exact",
                tolerance=0, deviation=0, scope="Check each value and its position in headerless CSV.",
                limitations="No labels, units or annotations exported. No missing or text values tested.")
    return _measured(folder, entry, operator_declaration(operator, library), case)


def measure_reader(folder, entry, library, operator):
    """Rerun the SQLite comparison on this test implementation and its own release."""
    from test_tables_validation_evidence import MAPPING, _reader

    metadata = operator_declaration(operator, library)
    source = (folder / entry).read_bytes().decode()
    assert operator["id"] in {"table.group", "table.m49_region"}
    resources = {MAPPING.name: MAPPING.read_bytes()} if operator["id"] == "table.m49_region" else {}
    with _fixture_environment(metadata, source, resources) as (env, _):
        def run(inputs, params):
            return interpreter._run(env, (metadata, source), inputs, params)

        case = _reader(operator["id"], run, 0)
    return _measured(folder, entry, metadata, case)


def _measured(folder, entry, metadata, case, *, source=None):
    assert case["deviation"] == 0
    if source is None:
        source = (folder / entry).read_bytes().decode()
    key = _identity(metadata)
    target = folder / validation.directory(entry)
    target.mkdir(parents=True, exist_ok=True)
    measurements = dict(source_sha256=validation.source_digest(source), cases=[case])
    description = documentation.build({"nodes": []}, {key: (metadata, source)})[key]
    (target / "operator.json").write_bytes(validation.canonical(metadata))
    (target / "operator.md").write_bytes(description.encode())
    (target / "validation.json").write_bytes(validation.bind(metadata, source, validation.canonical(measurements)))
    return target
