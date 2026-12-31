"""Reconcile each indexed source with file and release evidence under docs/protocol/operator.md."""

import ast
from collections import Counter
from hashlib import sha256
from importlib.util import resolve_name
import json
import os
from pathlib import Path

import pytest

from operonsi.capsules import interpreter
from scripts import build_classification_library, build_matrix_library, build_partition_library, build_statistics_library
from scripts import build_forecast_library, build_bivariate_library
from scripts import build_glm_library
from scripts import build_annotation_library
from scripts import build_alignment_library, build_binomial_library, build_posthoc_library, build_probability_library
from scripts import build_agreement_library, build_calibration_library, build_grayscale_library, build_partial_library
from scripts import build_similarity_library
from scripts import build_association_library, build_diagnostics_library, build_influence_library, build_twosample_library
from scripts.build_official_library import SEED
from test_delivered_operator_inventory import _delivered, _wheels
from test_operator_source_census import _original

# A matching basename alone is insufficient to establish an explicit file binding.
UNBOUND = {"chain_coverage_summary", "liftover_intervals", "liftover_variants"}


def _digest(value):
    return sha256(json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False,
                             separators=(",", ":")).encode()).hexdigest()


def _imports(module, package, tree, local):
    """Index lexical imports only, including imports inside branches and functions."""
    internal, external, unresolved, dynamic = set(), set(), set(), set()

    def add(name):
        if name in local:
            internal.add(name)
        elif name == "src" or name.startswith("src."):
            unresolved.add(name)
        else:
            external.add(name)

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                add(alias.name)
        elif isinstance(node, ast.ImportFrom):
            name = "." * node.level + (node.module or "")
            target = resolve_name(name, package) if node.level else name
            add(target)
            for alias in node.names:
                child = target + "." + alias.name
                if child in local:
                    internal.add(child)
        elif isinstance(node, ast.Call):
            f = node.func
            if ((isinstance(f, ast.Attribute) and f.attr == "import_module")
                    or (isinstance(f, ast.Name) and f.id in ("__import__", "import_module"))):
                dynamic.add(node.lineno)
    internal.discard(module)
    return dict(local=sorted(internal), external=sorted(external), unresolved=sorted(unresolved),
                dynamic_call_lines=sorted(dynamic))


def _sources(root, entries):
    paths = {}
    for file in sorted((root / "src").rglob("*.py")):
        relative = file.relative_to(root)
        module = ".".join((relative.parent if file.name == "__init__.py" else relative.with_suffix("")).parts)
        assert module not in paths
        paths[module] = file
    declarations, sources = {}, {}
    for module, file in paths.items():
        data = file.read_bytes()
        tree = ast.parse(data, filename=str(file))
        package = module if file.name == "__init__.py" else module.rpartition(".")[0]
        sources[module] = dict(path=file.relative_to(root).as_posix(), sha256=sha256(data).hexdigest(),
                               imports=_imports(module, package, tree, paths))
        for node in tree.body:
            if not isinstance(node, ast.ClassDef):
                continue
            entry = module + ":" + node.name
            if entry not in entries:
                continue
            fields = {"parameter_lines": []}
            for stmt in node.body:
                if not isinstance(stmt, (ast.Assign, ast.AnnAssign)):
                    continue
                for target in stmt.targets if isinstance(stmt, ast.Assign) else [stmt.target]:
                    if isinstance(target, ast.Name) and target.id in {"definition", "parameters_file"}:
                        value = ast.literal_eval(stmt.value)
                        if target.id == "parameters_file":
                            fields["parameter_lines"].append(stmt.lineno)
                            assert fields.get(target.id, value) == value
                        else:
                            assert target.id not in fields
                        fields[target.id] = value
            assert "definition" in fields and entry not in declarations
            declarations[entry] = fields
    assert declarations.keys() == entries
    return sources, declarations


def _reachable(module, sources):
    todo, seen = [module], set()
    while todo:
        name = todo.pop()
        if name not in seen:
            seen.add(name)
            todo.extend(sources[name]["imports"]["local"])
    return sorted(seen)


def _review():
    library = json.loads((SEED / "library.json").read_bytes())
    manifest = {row["id"]: row for row in library["operators"]}
    original = _original()
    entries = {row["entry_point"] for row in original}
    assert len(entries) == len(original)
    sources, declarations = _sources(SEED, entries)
    files, reviewed = set(), []
    for row in original:
        entry = row["entry_point"]
        module, _ = entry.split(":")
        src = sources[module]
        assert src["sha256"] == row["entry_file_sha256"] and src["path"] == row["source"]
        path = SEED / src["path"]
        d = declarations[entry]["definition"]
        assert d["kind"] == row["index"] and d["id"] == row["id"] and d["version"] == row["declaration_version_in_source"]
        pointer = declarations[entry].get("parameters_file")
        if pointer is None:
            assert row["index"] == "operator" and row["id"] in UNBOUND
            schema = path.with_suffix(".parameters.json")
        else:
            assert isinstance(pointer, str) and Path(pointer).name == pointer and pointer.endswith(".parameters.json")
            schema = path.parent / pointer
        assert schema not in files
        files.add(schema)
        raw = schema.read_bytes()
        fields = json.loads(raw)
        assert fields["type"] == "object" and isinstance(fields["properties"], dict)
        current = None
        if row["index"] == "operator":
            current = manifest.pop(library["library"]["name"] + "." + row["id"])
            assert current["entry"] == entry.replace(":", ".") and current["params_schema"] == fields
        direct = src["imports"]
        reachable = _reachable(module, sources)
        digests = {item:sources[item]["sha256"] for item in reachable}
        reviewed.append(dict(row, definition_sha256=_digest(d), parameter_file=schema.relative_to(SEED).as_posix(),
            parameter_file_sha256=sha256(raw).hexdigest(), explicit_parameter_file=pointer is not None,
            parameter_declaration_lines=declarations[entry]["parameter_lines"],
            parameter_names=sorted(fields["properties"]), required=sorted(fields.get("required", [])),
            manifest_match=True if current else None, manifest_entry_sha256=_digest(current) if current else None,
            category=d.get("category"), dependencies=d.get("dependencies", []),
            dependency_imports=d.get("dependency_imports", []), required_assets=d["required_assets"],
            source_module=module, static_modules=reachable, static_files_sha256=_digest(digests),
            unresolved_within_seed=sorted({name for key in reachable for name in sources[key]["imports"]["unresolved"]}),
            dynamic_modules=[key for key in reachable if sources[key]["imports"]["dynamic_call_lines"]],
            dynamic_entry_imports=bool(direct["dynamic_call_lines"]), input_output_contract_sha256=_digest(d["contracts"]),
            protocol_identity=None, accepted_comparisons=0, scientific_evidence_sha256=None))
    assert not manifest and files == set((SEED / "src").rglob("*.parameters.json"))
    return sources, reviewed


def test_lexical_imports_distinguish_relative_absolute_and_dynamic_imports():
    tree = ast.parse("from . import lib\nfrom ..core import read\nimport pandas as pd\n"
                     "def load():\n    import src.absent\n    return __import__('unknown')")
    found = _imports("src.data.op", "src.data", tree, {"src.data", "src.data.lib", "src.core"})
    assert found == dict(local=["src.core", "src.data", "src.data.lib"], external=["pandas"],
                         unresolved=["src.absent"], dynamic_call_lines=[6])
    sources = {"a":{"imports":{"local":["a", "b"]}}, "b":{"imports":{"local":["a"]}}}
    assert _reachable("a", sources) == ["a", "b"]


def test_conflicting_class_bindings_cannot_select_an_arbitrary_schema(tmp_path):
    source = tmp_path / "src" / "example.py"
    source.parent.mkdir()
    fields = "class Example:\n    definition = {}\n    parameters_file = 'a.json'\n"
    source.write_text(fields + "    parameters_file = 'b.json'\n", encoding="utf-8")
    with pytest.raises(AssertionError):
        _sources(tmp_path, {"src.example:Example"})
    source.write_text(fields + "    parameters_file = 'a.json'\n", encoding="utf-8")
    _, entries = _sources(tmp_path, {"src.example:Example"})
    assert entries["src.example:Example"]["parameter_lines"] == [3, 4]


def test_source_evidence_denominators_and_file_pairs(tmp_path, record_property):
    sources, rows = _review()
    assert len(rows) == 1190 and len({row["source"] for row in rows}) == 1189
    assert {row["id"] for row in rows if not row["explicit_parameter_file"]} == UNBOUND
    repeated = sorted(row["id"] for row in rows if len(row["parameter_declaration_lines"]) > 1)
    assert repeated == ["rt_alignment", "selection_index"]
    assert all(row["manifest_match"] is (True if row["index"] == "operator" else None) for row in rows)
    assert all(not row["evidence_in_current_wheels"] for row in rows)
    wheels = [*_wheels(tmp_path), build_matrix_library.build(tmp_path / "matrix"),
              build_statistics_library.build(tmp_path / "statistics"),
              build_partition_library.build(tmp_path / "partition"),
              build_classification_library.build(tmp_path / "classification"),
              build_influence_library.build(tmp_path / "influence"),
              build_twosample_library.build(tmp_path / "twosample"),
              build_association_library.build(tmp_path / "association"),
              build_diagnostics_library.build(tmp_path / "diagnostics"),
              build_agreement_library.build(tmp_path / "agreement"),
              build_calibration_library.build(tmp_path / "calibration"),
              build_grayscale_library.build(tmp_path / "grayscale"),
              build_similarity_library.build(tmp_path / "similarity"),
              build_partial_library.build(tmp_path / "partial"), build_probability_library.build(tmp_path / "probability"),
              build_posthoc_library.build(tmp_path / "posthoc"), build_binomial_library.build(tmp_path / "binomial"),
              build_alignment_library.build(tmp_path / "alignment"), build_annotation_library.build(tmp_path / "annotation"),
              build_glm_library.build(tmp_path / "glm"), build_forecast_library.build(tmp_path / "forecast"),
              build_bivariate_library.build(tmp_path / "bivariate")]
    verified = _delivered(wheels)
    exact = {}
    for name in ("reader", "operator"):
        subset = [item for item in rows if item["index"] == name]
        exact[name] = dict(entries=len(subset), with_parameter_file=sum(v["explicit_parameter_file"] for v in subset),
                           parameter_fields=sum(len(v["parameter_names"]) for v in subset),
                           declares_dependencies=sum(bool(v["dependencies"]) for v in subset),
                           dynamic_import_in_entry=sum(v["dynamic_entry_imports"] for v in subset),
                           any_dynamic_module=sum(bool(v["dynamic_modules"]) for v in subset),
                           unresolved_within_seed=sum(bool(v["unresolved_within_seed"]) for v in subset),
                           references_local_helper=sum(len(v["static_modules"])>1 for v in subset),
                           original_comparisons=sum(v["accepted_comparisons"] for v in subset))
    assert sum(v["parameter_fields"] for v in exact.values()) == 7053
    assert sum(v["declares_dependencies"] for v in exact.values()) == 584
    assert all(s["protocol_identity"] is None and s["scientific_evidence_sha256"] is None for s in rows)
    assert set(verified) <= interpreter.PUBLISHED_IDENTITIES
    candidate = [verified[k] for k in sorted(verified)]
    assert all(set(v["files"]) == {"operator.py", "operator.json", "operator.md", "asset-plan.json", "validation.json"}
               for v in candidate)
    assert not {s["entry_file_sha256"] for s in rows} & {v["files"]["operator.py"] for v in candidate}
    registered = {k:interpreter._APPROVED[k] for k in sorted(interpreter.PUBLISHED_IDENTITIES)}
    summary = dict(acceptance=False, official_coverage=None, indexed=exact, original_source_files=1189,
                   separate_parameter_files=1190, same_basename_only=sorted(UNBOUND), repeated_declarations=repeated,
                   registered_identities=len(registered), registered_outside_candidate=len(registered.keys()-verified.keys()),
                   candidate_roles=Counter(row["role"] for row in candidate), candidate_identities=len(candidate),
                   candidate_comparisons=sum(len(v["comparisons"]) for v in candidate),
                   original_entries_with_candidate_source_match=0, historic_entrypoints_promoted=0,
                   static_imports_only=True, lexical_modules=len(sources))
    assert len(candidate) == 123 and summary["candidate_comparisons"] == 860
    assert summary["candidate_roles"] == {"reader": 5, "computation": 114, "writer": 4}
    report = dict(summary, source_index=rows, modules=sources, current=candidate,
                  bindings=[dict(identity=k, metadata_sha256=v[0], source_sha256=v[1], in_candidate=k in verified)
                            for k,v in registered.items()],
                  index_sha256={name:sha256((SEED / name).read_bytes()).hexdigest()
                                for name in ("library.json", "reader_index.json", "operator_index.json")})
    raw = json.dumps(report, sort_keys=True, ensure_ascii=False, indent=2, allow_nan=False).encode()
    if path := os.getenv("OPERONSI_SOURCE_REVIEW"):
        with Path(path).open("xb") as out:
            out.write(raw)
    record_property("source_evidence", json.dumps(dict(summary, sha256=sha256(raw).hexdigest())))
