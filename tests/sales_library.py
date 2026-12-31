"""Synthetic installed library with fixed declarations and optional download sources."""

import hashlib
import json

from operonsi.assets import local_files, plan
from runtime_assets import runtime_path
from scripts.build_operator_runtime import FILENAME, SHA256, runtime_declaration


NAME = "sample-sales"
VERSION = "1.0.0"
FILES = {"prices": b"item,price\nA,34\n", "regions": b"area,tax\nwest,0\n", "totals": b"count\n7\n"}
RUNTIME = "runtime"
RUNTIME_REF = f"{RUNTIME}@any@{SHA256}"


def asset_bytes(name):
    return runtime_path().read_bytes() if name == RUNTIME else FILES[name]


def _requirement(name):
    if name == RUNTIME:
        return dict(runtime_declaration()["assets"][0], id=RUNTIME)
    raw = FILES[name]
    return {"id": name, "kind": "file", "mount": name + ".csv", "required": True,
            "selector": {"sha256": hashlib.sha256(raw).hexdigest(), "min_bytes": len(raw),
                         "max_bytes": len(raw), "media_type": "text/csv"}}


def _environment(resources):
    names = [*resources, RUNTIME]
    runtime = dict(runtime_declaration()["python_runtime"], asset=RUNTIME)
    return dict(python_runtime=runtime, environment=names, assets=[_requirement(name) for name in names])


def _declarations(version=VERSION):
    operators = []
    for short, files in (("count", ["prices", "regions"]), ("total", ["totals", "prices"]), ("empty", [])):
        operators.append({"id": short, "title": short.title(),
                          "entry": f"operators.{short}:run", "inputs": {"csv": "text"},
                          "outputs": {"rows": "form"}, "parameters": {}, **_environment(files)})
    return {"library": {"name": NAME, "version": version}, "operators": operators}


def _entry(name, url):
    item = _requirement(name)
    if name == RUNTIME:
        return local_files._entry(item, FILENAME)
    if name == "regions":
        sources = [{"kind": "local", "path": "现有/" + item["mount"], "mode": "link"}]
    else:
        sources = [{"kind": "https", "url": url + "/" + item["mount"]}]
    return {"id": name, "platform": "any", "kind": "resource", "version": "1", "unpack": "none",
            "size": len(FILES[name]), "sha256": item["selector"]["sha256"], "sources": sources}


def _write(path, source, entries, **extras):
    document = plan.finalize_plan({"schema": "asset-plan", "source": source, "entries": entries, **extras})
    path.write_text(json.dumps(document), encoding="utf-8")
    return document


def _source(folder, url, *, version=VERSION, separate=True, union=False):
    manifest = _declarations(version)
    target = folder / "operators"
    target.mkdir(parents=True)
    (folder / "library.json").write_text(json.dumps(manifest), encoding="utf-8")
    (target / "__init__.py").write_text("", encoding="utf-8")
    entries, mapping = {}, {}
    for operator in manifest["operators"]:
        name = operator["id"]
        (target / (name + ".py")).write_text(
            'def run(inputs, params):\n'
            '    return {"rows": {"dims": ["sample", "feature"], "data": [[len(inputs["csv"].splitlines())]],\n'
            '                     "labels": {"sample": {"file": 0}, "feature": {"rows": 0}},\n'
            '                     "info": {"missing_code": None}, "axis_info": {}}}\n', encoding="utf-8", newline="\n")
        selected = [_entry(item["id"], url) for item in operator["assets"]]
        mapping[name] = [entry["id"] + "@any@" + entry["version"] for entry in selected]
        entries.update({entry["id"]: entry for entry in selected})
        if separate and selected:
            _write(target / (name + ".asset-plan.json"),
                   {"type": "operator", "operator": name}, selected)
    if union:
        _write(folder / "asset-plan.json", {"type": "library", "library_id": NAME, "library_version": version},
               list(entries.values()), operators=mapping)
    return manifest


def measured_sales_wheel(folder):
    from library_fixtures import counting_wheel

    return counting_wheel(folder, sample="file", feature="rows", resources_by_id=FILES)


def _install(root, url, *, version=VERSION, separate=True, union=False, measured=False):
    from operonsi.libraries import install_library
    from library_fixtures import legacy_wheel

    folder = root / ("source-" + version)
    _source(folder, url, version=version, separate=separate, union=union)
    return install_library(root / "data", measured_sales_wheel(folder) if measured else legacy_wheel(folder))
