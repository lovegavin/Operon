"""Check docs/protocol/capsule-run.md against frozen observations and independent totals."""

from collections import Counter
import csv
from decimal import Decimal, localcontext
from fractions import Fraction
from functools import cache
from hashlib import sha256
import io
import json
import math
from pathlib import Path
from xml.etree import ElementTree

import pytest

from operonsi import analysis
from operonsi.assets import local_files
from operonsi.capsules import exchange
from runtime_assets import stage_runtime
from scripts.build_operator_runtime import SHA256


ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "tests/fixtures/observations"
REFERENCE = (DATA / "expected.json").read_bytes()
SOURCES = json.loads(REFERENCE)
COLUMNS = [(source, field) for source, spec in SOURCES.items() for field in spec["sums"]]
OPERATORS = {"regions": "table.m49_region", "grouped": "table.group", "chart": "chart.bar",
             "summary": "report.summary"}
SVG = "{http://www.w3.org/2000/svg}"


def _sha(data):
    return sha256(data).hexdigest()


def _encode(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode()


def _forest(spec, raw):
    meta, observations = json.loads(raw, parse_float=Decimal)
    assert meta["lastupdated"] == spec["updated"] and meta["total"] == len(observations) == 266
    regions = {iso: code for code, members in spec["iso3_by_region"].items() for iso in members.split()}
    assert len(regions) == sum(len(s.split()) for s in spec["iso3_by_region"].values()) == 213
    rows = []
    missing = []
    unmatched = 0
    for item in observations:
        assert item["date"] == str(spec["year"]) and item["indicator"]["id"] == spec["indicator"]
        iso = item["countryiso3code"]
        if iso in spec["null_in_intersection"]:
            assert item["value"] is None
            missing.append(iso)
        elif iso in regions:
            assert item["value"] is not None and 0 <= item["value"] <= 100
            rows.append((iso, regions[iso], str(item["value"])))
        else:
            unmatched += 1
    assert sorted(missing) == spec["null_in_intersection"] and unmatched == spec["nonmatching"]
    assert sorted(iso for iso, _, _ in rows) == sorted(regions)
    assert sorted(iso for iso, _, v in rows if not Decimal(v)) == ["GIB", "MCO", "NRU"]
    body = "".join(",".join(row) + "\n" for row in sorted(rows))
    assert _sha(body.encode()) == "25125fca83b8b6a77324b3aff0f19ae65d160ae12918261520bfdf04718587de"
    return body


def _input(source):
    spec = SOURCES[source]
    raw = (DATA / spec["file"]).read_bytes()
    assert _sha(raw) == spec["sha256"]
    if source == "iris":
        assert _sha(raw + b"\n") == spec["member_sha256"]
    body = _forest(spec, raw) if source == "forest" else raw.decode("ascii")
    return ",".join(spec["fields"]) + "\n" + body


def _reference(spec, field):
    return [(label, n, Fraction(total), Fraction(total) / n)
            for label, n, total in zip(spec["groups"], spec["counts"], spec["sums"][field], strict=True)]


def test_frozen_reference():
    assert set(SOURCES) == {"iris", "abalone", "forest"} and len(COLUMNS) == 13
    for source, spec in SOURCES.items():
        rows = list(csv.DictReader(io.StringIO(_input(source))))
        assert set(spec["fields"]) == {spec["group"], *spec["sums"], *(["iso3"] if source == "forest" else [])}
        for row in rows:
            assert set(row) == set(spec["fields"]) and all(row.values())
            if source == "forest":
                row["region"] = spec["region_names"][row["region"]]
        assert Counter(r[spec["group"]] for r in rows) == dict(zip(spec["groups"], spec["counts"], strict=True))
        for field in spec["sums"]:
            for name, _, total, _ in _reference(spec, field):
                assert sum(Fraction(r[field]) for r in rows if r[spec["group"]] == name) == total


def _install_assets(workspace, capsule, *, regions):
    folder = workspace.data / "workspaces/alice"
    runtime = stage_runtime(folder)
    files = {SHA256: runtime.name}
    if regions:
        asset = ROOT / "assets/tables/m49-regions.csv"
        copy = folder / asset.name
        copy.write_bytes(asset.read_bytes())
        files[_sha(copy.read_bytes())] = copy.name
    operators = workspace._verified(capsule)[2]
    for meta, _ in operators.values():
        assert meta["python_runtime"] == {"asset": "cpython_3_12_16_x86_64", "version": "3.12.16"}
    requirements = local_files.requirements(operators)
    plan = local_files.link_plan(workspace.data, "alice", requirements, files, capsule_id=capsule)
    local_files.link(workspace.data, "alice", requirements, plan)


@pytest.fixture(scope="module")
def execute(tmp_path_factory):
    @cache
    def run(source, field):
        workspace = analysis.Workspace(tmp_path_factory.mktemp("observations"), {"username": "alice", "created_at": "test"})
        build_graph = analysis._region_graph if source == "forest" else analysis._group_graph
        graph = build_graph(SOURCES[source]["group"], field)
        revision = workspace.save(json.dumps(graph))["revision"]
        text = _input(source)
        capsule = workspace.build(revision, json.dumps({"csv": text}))["capsule_id"]
        _install_assets(workspace, capsule, regions=source == "forest")
        plan = workspace.capsules / capsule / "plan.json"
        before = _sha(plan.read_bytes())
        inspection = workspace.inspect_capsule(exchange.pack(plan.read_bytes()))
        validations = {}
        for operator in inspection["operators"]:
            name = operator["operator_id"]
            proof = operator["validation"]
            raw = (ROOT / "library/tables" / name / "validation.json").read_bytes()
            assert proof["json"].encode() == raw and proof["sha256"] == _sha(raw)
            validation = json.loads(raw)
            assert operator["source_sha256"] == validation["source_sha256"]
            assert operator["metadata_file"]["sha256"] == validation["metadata_sha256"]
            assert "| `missing_code` |" in operator["documentation"]["markdown"]
            validations[name] = proof["sha256"]
        assert set(validations) == {node["operator"]["operator_id"] for node in graph["nodes"]}
        try:
            record = workspace.run(capsule, retain_forms=True)
        except analysis.AnalysisError as error:
            if not error.details or "run_id" not in error.details:
                raise
            path = plan.parent / "runs" / (error.details["run_id"] + ".json")
            record = json.loads(path.read_bytes())["record"]
        evidence = dict(source=source, field=field, raw_sha256=SOURCES[source]["sha256"], graph=graph,
                        reference_sha256=_sha(REFERENCE), input_sha256=_sha(text.encode()), capsule=capsule,
                        plan_sha256=before, after_sha256=_sha(plan.read_bytes()), record=record,
                        validation_sha256=validations,
                        cache_empty=not any((workspace.base / "cache").iterdir()))
        return workspace, evidence

    return run


def _display(value):
    # None of the reference values need scientific notation.
    with localcontext() as ctx:
        ctx.prec = 50
        number = Decimal(value.numerator) / Decimal(value.denominator)
        return format(number, ".12g").rstrip("0").rstrip(".") if number % 1 else str(int(number))


def _check_groups(actual, expected):
    for row, (name, n, total, mean) in zip(actual, expected, strict=True):
        assert set(row) == {"group", "count", "sum", "mean"} and row["group"] == name
        assert type(row["count"]) is int and row["count"] == n
        for field, exact in (("sum", total), ("mean", mean)):
            value = row[field]
            assert type(value) in (int, float) and math.isfinite(value)
            assert abs(Fraction(value) - exact) <= Fraction(math.ulp(float(exact)))


def _check_form(outputs):
    assert outputs.keys() == {"form", "groups"}
    groups = outputs["groups"]
    expected = {"dims": ["sample", "feature"],
                "data": [[r["count"], r["sum"], r["mean"]] for r in groups],
                "labels": {"sample": {r["group"]: i for i, r in enumerate(groups)},
                           "feature": {"count": 0, "sum": 1, "mean": 2}},
                "info": {"missing_code": None}, "axis_info": {}}
    assert _encode(outputs["form"]) == _encode(expected)


def _check_chart(svg, expected):
    root = ElementTree.fromstring(svg)
    assert root.tag == SVG + "svg" and root.get("viewBox") == f"0 0 850 {88 + 40 * len(expected)}"
    axis, = root.findall(SVG + "line")
    assert axis.get("x1") == axis.get("x2") == "208.000"
    largest = max(row[3] for row in expected)
    for i, (bar, (name, _, _, mean)) in enumerate(zip(root.findall(SVG + "g"), expected, strict=True)):
        label, value = bar.findall(SVG + "text")
        assert label.text == (name if len(name) <= 11 else name[:10] + "…")
        assert value.text == _display(mean) and bar.findtext(SVG + "title") == f"{name}: {_display(mean)}"
        rect, = bar.findall(SVG + "rect")
        assert rect.get("x") == "208.000" and rect.get("y") == str(53 + 40 * i)
        width = rect.attrib["width"]
        assert width == format(float(width), ".3f")
        assert abs(Fraction(width) - 460 * mean / largest) <= Fraction(1, 2000)


def _report(expected):
    rows = [f'"{label}"：有效值 {n} 个，合计 {_display(total)}，均值 {_display(mean)}。'
            for label, n, total, mean in expected]
    return f"分组汇总：共 {len(rows)} 组，{sum(row[1] for row in expected)} 个有效值。\n\n" + "\n".join(rows) + "\n"


@pytest.mark.parametrize("source,field,node", [
    (s, f, node) for s, f in COLUMNS for node in ("regions" if s == "forest" else "grouped", "chart", "summary")
])
def test_step(execute, source, field, node, request):
    _, evidence = execute(source, field)
    record = evidence["record"]
    expected = _reference(SOURCES[source], field)
    request.node.user_properties.append(("observation", _encode(dict(
        source=source, field=field, node=node, operator=OPERATORS[node], run=record["run_id"],
        expected=[[k, n, str(t), str(m)] for k, n, t, m in expected])).decode()))
    step, = [s for s in record["steps"] if s["id"] == node]
    assert step["status"] == "succeeded"
    assert step["operator"] == {"library_id": "tables", "library_version": "1.4.2", "operator_id": OPERATORS[node]}
    folder = ROOT / "library/tables" / OPERATORS[node]
    assert step["source_sha256"] == _sha((folder / "operator.py").read_bytes())
    assert step["metadata_sha256"] == _sha(_encode(json.loads((folder / "operator.json").read_bytes())))
    out = step["outputs"]
    assert step["outputs_sha256"] == _sha(_encode(out))
    assert step["port_sha256"] == {name: _sha(_encode(value)) for name, value in out.items()}
    if node in ("regions", "grouped"):
        _check_groups(out["groups"], expected)
        _check_form(out)
    elif node == "chart":
        _check_chart(out["svg"], expected)
    else:
        assert out == {"report": _report(expected)}


@pytest.mark.parametrize("source,field", COLUMNS)
def test_observation_record(execute, source, field, request):
    workspace, evidence = execute(source, field)
    request.node.user_properties.append(("observation_record", _encode(evidence).decode()))
    record, graph = evidence["record"], evidence["graph"]
    assert record["status"] == "succeeded" and record["capsule_id"] == evidence["capsule"]
    assert record["revision"] == _sha(_encode(graph)) and evidence["cache_empty"]
    assert evidence["plan_sha256"] == evidence["after_sha256"]
    assert [step["id"] for step in record["steps"]] == [n["id"] for n in graph["nodes"]]
    steps = {s["id"]: s["outputs"] for s in record["steps"]}
    reader = "regions" if source == "forest" else "grouped"
    assert record["retain_forms"] is True
    assert all(node["inputs"] == {"groups": reader + ".form"} for node in graph["nodes"][1:])
    result = {"chart": steps["chart"]["svg"], "report": steps["summary"]["report"]}
    assert record["result"] == result and record["result_sha256"] == _sha(_encode(result))
    assert record["file_sha256"] == {key: _sha(value.encode()) for key, value in result.items()}
    ids = record["capsule_id"], record["run_id"]
    assert workspace.result(*ids) == record
    export = workspace.export(*ids)
    assert export["groups_source"] == reader + ".groups"
    files = export["files"]
    assert files.keys() == {"chart.svg", "report.txt"}
    for key, value in (("chart.svg", result["chart"].encode()), ("report.txt", result["report"].encode())):
        assert files[key]["content"].encode() == value and files[key]["sha256"] == _sha(value)
