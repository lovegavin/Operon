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


def _writer_calls(entry):
    raw = (SEED / entry["source"]).read_bytes()
    assert sha256(raw).hexdigest() == entry["entry_file_sha256"]
    cls, = [n for n in ast.parse(raw).body
            if isinstance(n, ast.ClassDef) and n.name == entry["entry_point"].split(":")[1]]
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
                           protocol_role=None, accepted_validation=None))
    counts = Counter(x["review_role"] or "unresolved" for x in result)
    reasons = Counter(x["reason"] for x in result)
    return dict(acceptance=False, official_coverage=None, original_entries=len(result),
                review_roles=counts, reasons=reasons, protocol_eligible=0, rows=result)


def test_original_review_roles_cover_every_entry_without_conferring_identity(record_property):
    _, rows = _review()
    report = _inventory(rows)
    assert report["original_entries"] == sum(report["review_roles"].values()) == 1190
    assert report["review_roles"] == dict(reader=156, computation=940, writer=18, unresolved=76)
    assert {row["id"] for row in report["rows"] if row["reason"] == "figure_written_by_step"} == PLOTS
    assert report["reasons"] == dict(reader_form_output=99, no_form_from_reader=12, form_inputs_and_output=934,
                                     file_output=2, file_inputs_require_review=57, variable_form_count=7,
                                     report_written_by_step=1, figure_written_by_step=14, summary_only=1,
                                     no_form_on_either_side=11, form_and_file_inputs=8, no_external_input_declared=44)
    raw = json.dumps(report, ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False).encode()
    if target := os.getenv("OPERON_SOURCE_ROLE_REVIEW"):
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
