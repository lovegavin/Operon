"""Reconcile source review work separately from executable roles in docs/protocol/operator.md."""

import ast
from collections import Counter
from hashlib import sha256
import json
import os
from pathlib import Path

import pytest

from scripts.build_official_library import SEED
from test_source_evidence_inventory import _review


PLOTS = {"barplot", "boxplot", "dotplot", "enrichment_plot", "forest_plot", "heatmap", "histogram",
         "kaplan_meier", "line", "ma_plot", "manhattan", "scatter", "violin", "volcano"}
UNRESOLVED = {
    "reader_to_file": "no_form_from_reader",
    "files_to_file": "no_form_on_either_side",
    "mixed_inputs": "form_and_file_inputs",
    "no_declared_input": "no_external_input_declared",
}


def _source_class(entry):
    raw = (SEED / entry["source"]).read_bytes()
    assert sha256(raw).hexdigest() == entry["entry_file_sha256"]
    cls, = [n for n in ast.parse(raw).body
            if isinstance(n, ast.ClassDef) and n.name == entry["entry_point"].split(":")[1]]
    return cls, ast.parse(raw)


def _writer_calls(entry):
    cls, _ = _source_class(entry)
    lines = {}
    for node in ast.walk(cls):
        if isinstance(node, ast.Call):
            call = node.func
            name = call.id if isinstance(call, ast.Name) else call.attr if isinstance(call, ast.Attribute) else ""
            if name in ("save_figure", "write_text", "write_bytes", "savefig"):
                lines.setdefault(name, []).append(node.lineno)
    return {key: sorted(value) for key, value in lines.items()}


def _classify(entry):
    shape = entry["shape"]
    if shape in UNRESOLVED:
        return None, UNRESOLVED[shape], {}
    if shape == "reader_to_form":
        return "reader", "reader_form_output", {}
    if shape == "files_to_form":
        # A file_artifact edge would need an explicit raw input binding for a reader.
        return "reader", "file_inputs_require_review", {}
    if shape == "forms_to_form":
        return "computation", "form_inputs_and_output", {}
    if shape == "forms_to_file":
        return "writer", "file_output", {}
    if shape == "variable_arity":
        assert entry["inputs"] == ["form"] and entry["outputs"] in (["form"], ["file_artifact"])
        return ("writer" if entry["outputs"] == ["file_artifact"] else "computation"), "variable_form_count", {}
    assert shape == "forms_without_declared_output"
    name, calls = entry["id"], _writer_calls(entry)
    if name == "describe":
        assert not calls
        return None, "summary_only", {}
    if name == "result_report":
        assert calls.keys() == {"write_text"}
        return "writer", "report_written_by_step", calls
    assert name in PLOTS and calls.keys() == {"save_figure"}
    return "writer", "figure_written_by_step", calls


def _trace(entry):
    """Record the old source boundary only. See docs/protocol/{operator,graph,asset-library}.md."""
    cls, tree = _source_class(entry)
    name, shape = entry["id"], entry["shape"]
    method = "read" if entry["index"] == "reader" else "run"
    run, = [n for n in cls.body if isinstance(n, ast.FunctionDef) and n.name == method]
    calls = {}
    stores = []
    for node in ast.walk(run):
        if isinstance(node, ast.Call):
            label = getattr(node.func, "id", getattr(node.func, "attr", ""))
            if label:
                calls.setdefault(label, []).append(node.lineno)
        if isinstance(node, ast.Subscript) and isinstance(node.ctx, ast.Store) and isinstance(node.value, ast.Name):
            if node.value.id == "ctx":
                stores.append(node.lineno)
    fields = set(entry["parameter_names"])
    info = dict(method=method, lines=[run.lineno, run.end_lineno], ctx_stores=sorted(stores),
                input_parameters={}, implementation_calls={})

    def observed(outcome, *required, params=(), helper=None):
        for call in required:
            info["implementation_calls"][call] = sorted(calls[call])
        scope = run
        if helper:
            scope, = [f for f in tree.body if isinstance(f, ast.FunctionDef) and f.name == helper]
            assert helper in required
        for key in params:
            assert key in fields
            refs = sorted(n.lineno for n in ast.walk(scope) if isinstance(n, ast.Constant) and n.value == key)
            assert refs, (name, key)
            info["input_parameters"][key] = refs
        return dict(info, disposition=outcome)

    if shape == "reader_to_file":
        assert not entry["inputs"] and entry["outputs"] == ["file_artifact"]
        return observed("file_reference_only", "FileArtifact" if name == "FileReader" else "read_file_source")
    if shape == "files_to_file":
        assert set(entry["inputs"]) == {"file_artifact"} and entry["outputs"] == ["file_artifact"]
        if name in {"align_reads", "build_contacts"}:
            assert any(isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == "execute"
                       and isinstance(n.args[0], ast.Constant) and n.args[0].value == name for n in ast.walk(run))
            return observed("file_adapter", "execute")
        assert stores
        return observed("file_conversion", "FileArtifact", "write_bytes" if "write_bytes" in calls else "write")
    if shape == "mixed_inputs":
        assert sorted(entry["inputs"]) == ["file_artifact", "form"] and stores
        if entry["outputs"] == ["form"]:
            return observed("mixed_to_form", "Form")
        assert entry["outputs"] == ["file_artifact"]
        return observed("mixed_to_file", "FileArtifact", "write_bytes")
    if shape == "forms_without_declared_output":
        assert name == "describe" and not stores and not entry["outputs"]
        export, = [n for n in cls.body if isinstance(n, ast.FunctionDef) and n.name == "export"]
        assert any(isinstance(n, ast.Return) and isinstance(n.value, ast.Attribute)
                   and n.value.attr == "_export_data" for n in ast.walk(export))
        info["export_line"] = export.lineno
        return observed("summary_without_form")
    assert shape == "no_declared_input" and entry["arity"] == 0 and not entry["inputs"] and stores
    if entry["outputs"] == ["file_artifact"]:
        if name == "alphafold2_batch_predict":
            return observed("parameter_paths_to_file", "FileArtifact", "fasta_files",
                            params=("fasta_paths", "fasta_dir"), helper="fasta_files")
        assert name == "alphafold2_rank_models"
        return observed("parameter_paths_to_file", "FileArtifact", params=("models_dir", "scores_json"))
    assert entry["outputs"] == ["form"]
    if name in {"resource_fetch", "resource_preflight"}:
        return observed("asset_operation", "_download_one" if name == "resource_fetch" else "check_many",
                        params=("resource", "root"))
    if "output_path" in fields:
        return observed("parameter_to_form_and_file", "Form", "write_text", params=("smiles", "output_path"))
    if "structure_paths" in fields:
        return observed("parameter_paths_to_form", "Form", params=("structure_paths", "structure_dir"))
    if name.startswith("power_"):
        return observed("parameter_design_to_form", "form",
                        params=("p1", "p2") if name == "power_prop_test" else ("effect_size",))
    choices = [keys for keys in (("smiles",), ("newick",), ("smiles_a", "smiles_b"),
               ("reactants_a", "reactants_b"), ("prompt",)) if set(keys) <= fields]
    keys, = choices
    return observed("parameter_values_to_form", params=keys)


def _boundary(entry, role, reason):
    if role is None:
        return _trace(entry)
    # Even a plausible single role is not proof of a valid current declaration.
    if reason in {"variable_form_count", "file_inputs_require_review"}:
        return dict(disposition=reason)
    return dict(disposition="single_role_review")


def _inventory(rows):
    result, seen = [], set()
    for entry in rows:
        assert entry["entry_point"] not in seen
        seen.add(entry["entry_point"])
        assert entry["protocol_identity"] is None and entry["accepted_comparisons"] == 0
        assert entry["scientific_evidence_sha256"] is None and not entry["evidence_in_current_wheels"]
        role, reason, calls = _classify(entry)
        keys = ("index", "id", "entry_point", "source", "entry_file_sha256", "declaration_version_in_source",
                "definition_sha256", "input_output_contract_sha256", "parameter_file", "parameter_file_sha256",
                "static_files_sha256", "shape", "arity", "inputs", "outputs", "protocol_identity")
        result.append(dict({k: entry[k] for k in keys}, review_role=role, reason=reason, file_call_lines=calls,
                           protocol_role=None, accepted_validation=None, boundary=_boundary(entry, role, reason)))
    counts = Counter(x["review_role"] or "unresolved" for x in result)
    outcomes = Counter(x["boundary"]["disposition"] for x in result)
    reasons = Counter(x["reason"] for x in result)
    return dict(acceptance=False, official_coverage=None, original_entries=len(result),
                review_roles=counts, reasons=reasons, source_boundaries=outcomes, protocol_eligible=0, rows=result)


def test_original_review_roles_cover_every_entry_without_conferring_identity(record_property):
    _, rows = _review()
    report = _inventory(rows)
    assert report["original_entries"] == sum(report["review_roles"].values()) == 1190
    assert report["review_roles"] == dict(reader=156, computation=940, writer=18, unresolved=76)
    assert report["source_boundaries"] == dict(
        single_role_review=1050, variable_form_count=7, file_inputs_require_review=57,
        file_reference_only=12, file_conversion=9, file_adapter=2, mixed_to_form=7, mixed_to_file=1,
        summary_without_form=1, asset_operation=2, parameter_paths_to_file=2, parameter_paths_to_form=1,
        parameter_design_to_form=3, parameter_to_form_and_file=2, parameter_values_to_form=34)
    assert all(row["protocol_role"] is None and row["accepted_validation"] is None for row in report["rows"])
    assert {r["id"] for r in report["rows"] if r["boundary"]["disposition"] == "asset_operation"} == {
        "resource_fetch", "resource_preflight"}
    assert all(r["review_role"] or "lines" in r["boundary"] for r in report["rows"])
    assert {row["id"] for row in report["rows"] if row["reason"] == "figure_written_by_step"} == PLOTS
    assert report["reasons"] == dict(reader_form_output=99, no_form_from_reader=12, form_inputs_and_output=934,
                                     file_output=2, file_inputs_require_review=57, variable_form_count=7,
                                     report_written_by_step=1, figure_written_by_step=14, summary_only=1,
                                     no_form_on_either_side=11, form_and_file_inputs=8, no_external_input_declared=44)
    raw = json.dumps(report, ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False).encode()
    if target := os.getenv("OPERONSI_SOURCE_ROLE_REVIEW"):
        with Path(target).open("xb") as out:
            out.write(raw)
    summary = {k: v for k, v in report.items() if k != "rows"}
    record_property("source_review_roles", json.dumps(dict(summary, sha256=sha256(raw).hexdigest())))


@pytest.mark.parametrize("change", ["protocol_identity", "accepted_comparisons", "scientific_evidence_sha256",
                                    "evidence_in_current_wheels", "duplicate", "unrecognized_shape"])
def test_review_rejects_inherited_evidence_or_unrecognized_entries(change):
    item = dict(index="operator", id="example", entry_point="example:Step", shape="forms_to_form",
                source="example.py", entry_file_sha256="a"*64, declaration_version_in_source="1.0.0",
                definition_sha256="b"*64, input_output_contract_sha256="c"*64, parameter_file="parameters.json",
                parameter_file_sha256="d"*64, static_files_sha256="e"*64, arity=1, inputs=["form"], outputs=["form"],
                accepted_comparisons=0, evidence_in_current_wheels=False, protocol_identity=None,
                scientific_evidence_sha256=None)
    assert _inventory([item])["review_roles"] == {"computation": 1}
    if change == "unrecognized_shape":
        item["shape"] = "other"
    elif change != "duplicate":
        item[change] = 1
    with pytest.raises(AssertionError):
        _inventory([item, item] if change == "duplicate" else [item])
