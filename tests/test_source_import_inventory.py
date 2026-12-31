"""Static evidence only. Admission and execution follow docs/protocol/{operator,capsule-run}.md."""

import ast
from hashlib import sha256
import json
import os
from pathlib import Path
import sys

from operonsi.capsules import interpreter, python_runtime
from runtime_assets import install
from scripts.build_official_library import SEED
from scripts.build_operator_runtime import SHA256, runtime_declaration
from test_source_evidence_inventory import _digest, _review


def _top_level(tree):
    roots = set()
    for node in tree.body:
        if isinstance(node, ast.Import):
            roots.update(alias.name.partition(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and not node.level:
            roots.add(node.module.partition(".")[0])
    return roots


def _partition(names, declared, catalog, missing):
    external = names - catalog
    return dict(external=len(external), absent_from_import_list=len(external - declared),
                unavailable_standard=len(names & missing), roots_sha256=_digest(sorted(names)))


def test_lexical_roots_distinguish_eager_imports_from_other_references():
    tree = ast.parse("import a.b as module\nfrom b import value\nfrom . import c\n"
                     "if False:\n    import d\ndef measure():\n    import e\n")
    assert _top_level(tree) == {"a", "b"}
    result = _partition({"csv", "fcntl", "price", "numpy"}, {"price"}, {"csv", "fcntl"}, {"fcntl"})
    assert result["external"] == 2 and result["absent_from_import_list"] == result["unavailable_standard"] == 1


def test_compare_source_import_lists_to_probed_runtime(tmp_path, record_property):
    # Probe the reference ZIP only. The historical sources are parsed, never executed here.
    meta = runtime_declaration()
    install(tmp_path / "data")
    folder = tmp_path / "probe"
    env = interpreter._prepare(folder, meta, tmp_path / "data")
    release, catalog, missing = python_runtime.prepare(meta, env, "", 30)
    assert release == (3, 12, 16) and "csv" in catalog - missing
    assert "numpy" not in catalog and "scipy" not in catalog
    runtime = dict(version=list(release), asset_sha256=SHA256,
                   executable_sha256=sha256(python_runtime.executable(folder).read_bytes()).hexdigest(),
                   standard_library=sorted(catalog), unavailable=sorted(missing))
    sources, entries = _review()
    local = {key.partition(".")[0] for key in sources} | {"src"}
    modules = {}
    for name, item in sources.items():
        data = (SEED / item["path"]).read_bytes()
        assert sha256(data).hexdigest() == item["sha256"]
        eager = _top_level(ast.parse(data)) - local
        lexical = {v.partition(".")[0] for v in item["imports"]["external"]} - local
        assert eager <= lexical
        modules[name] = eager, lexical
    rows = []
    for entry in entries:
        declared = {v.partition(".")[0] for v in entry["dependency_imports"]}
        eager, own = modules[entry["source_module"]]
        reachable = set().union(*(modules[m][1] for m in entry["static_modules"]))
        assert eager <= own <= reachable and entry["protocol_identity"] is None
        assert not entry["evidence_in_current_wheels"] and not entry["accepted_comparisons"]
        rows.append(dict(entry_point=entry["entry_point"], source_sha256=entry["entry_file_sha256"],
                         declaration_sha256=entry["definition_sha256"], modules_sha256=entry["static_files_sha256"],
                         declared_imports=len(declared), distribution_requirements=len(entry["dependencies"]),
                         dynamic=bool(entry["dynamic_modules"]), unresolved=bool(entry["unresolved_within_seed"]),
                         **{key: _partition(names, declared, catalog, missing) for key, names in
                            [("eager", eager), ("entry", own), ("reachable", reachable)]}))
    assert len({x["entry_point"] for x in rows}) == len(rows) == 1190
    summary = {k: dict(has_external=sum(bool(r[k]["external"]) for r in rows),
                       incomplete_import_list=sum(bool(r[k]["absent_from_import_list"]) for r in rows),
                       unavailable_standard=sum(bool(r[k]["unavailable_standard"]) for r in rows))
               for k in ("eager", "entry", "reachable")}
    assert 0 < summary["eager"]["incomplete_import_list"] <= summary["entry"]["incomplete_import_list"]
    assert summary["entry"]["incomplete_import_list"] <= summary["reachable"]["incomplete_import_list"]
    totals = dict(entries=len(rows), files=len({entry["source"] for entry in entries}),
                  no_import_list=sum(not r["declared_imports"] for r in rows),
                  no_distribution_list=sum(not r["distribution_requirements"] for r in rows),
                  dynamic=sum(r["dynamic"] for r in rows), unresolved=sum(r["unresolved"] for r in rows))
    report = dict(acceptance=False, platform=sys.platform, scope="lexical_source_review", runtime=runtime,
                  protocol_validations=0, totals=totals, summary=summary, entries=rows,
                  limitations="Lexical references may be conditional or unused. Import lists do not determine distributions.")
    payload = json.dumps(report, sort_keys=True, ensure_ascii=False, allow_nan=False).encode()
    if filename := os.getenv("OPERONSI_SOURCE_IMPORT_REVIEW"):
        with Path(filename).open("xb") as stream:
            stream.write(payload)
    record_property("source_imports", json.dumps(dict(summary=summary, totals=totals, sha256=sha256(payload).hexdigest())))
