"""Independent checks of the five public tasks under docs/protocol/operator.md."""

from collections import Counter
from decimal import Decimal
from io import StringIO
import json
import math
import os
from pathlib import Path
import re
from xml.etree import ElementTree

import pytest

from test_delegation_evidence import _matching_comparison
from test_iris_table_capsule import SVG, _bars
from test_public_case_matrix import (
    DATA_COMMIT, FILES, GROUPS, TASKS, TOLERANCE, _graphs, _hash, _raw, _verify, _write,
)
from test_spatial_factorial_reference import _check_trial, _deviation, _independent_inputs


def _groups(raw, group, measurement):
    import pandas as pd

    frame = pd.read_csv(StringIO(raw), dtype=str, keep_default_na=False)
    assert frame[group].str.strip().ne("").all() and frame[measurement].ne("").all()
    values = frame[measurement].map(Decimal)
    grouped = values.groupby(frame[group], sort=True)
    sizes = grouped.size()
    return [{"group": key, "count": int(sizes[key]), "sum": str(total),
             "mean": str(total / int(sizes[key]))} for key, total in grouped.sum().items()]


def _numbers(value, exact):
    ref = Decimal(exact)
    error = abs(Decimal(value) - ref)
    relative = error / abs(ref) if ref else error
    return dict(absolute=float(error), relative=float(relative))


def _check_group_chart(observed, svg, reference):
    """Check the audit Forms, log and actual SVG even when no report writer was requested."""
    expected = {"count": 0, "sum": 1, "mean": 2}
    form = observed["form"]
    assert form["dims"] == ["sample", "feature"] and form["axis_info"] == {}
    assert form["info"] == {"missing_code": None}
    assert form["labels"] == {"sample": {r["group"]: i for i, r in enumerate(reference)}, "feature": expected}
    bars = _bars(svg)
    drawing = ElementTree.fromstring(svg)
    assert drawing.findtext(SVG + "title") == "各组均值"
    names = [g.findtext(SVG + "text") for g in drawing.findall(SVG + "g")]
    largest = max(Decimal(x["mean"]) for x in reference)
    differences = []
    for row, log, cells, bar, name in zip(reference, observed["groups"], form["data"], bars, names, strict=True):
        assert log["group"] == row["group"] and log["count"] == row["count"]
        assert type(log["count"]) is type(cells[0]) is int and cells == [log[k] for k in expected]
        item = {"group": row["group"]}
        for key in ("sum", "mean"):
            assert type(log[key]) in (int, float) and math.isfinite(log[key])
            deviation = _numbers(log[key], row[key])
            assert deviation["absolute"] <= TOLERANCE["group_ulp"] * math.ulp(float(row[key]))
            item[key] = deviation
        assert bar["title"] == f'{row["group"]}: {bar["value"]}'
        assert name == (row["group"] if len(row["group"]) <= 11 else row["group"][:10] + "…")
        assert re.fullmatch(r"\d+(?:\.\d+)?", bar["value"])
        item["display_mean"] = _numbers(bar["value"], row["mean"])
        assert item["display_mean"]["relative"] <= TOLERANCE["decimal_display_rtol"]
        item["width_difference_px"] = float(abs(Decimal(bar["width"]) - 460 * Decimal(row["mean"]) / largest))
        assert item["width_difference_px"] <= TOLERANCE["svg_pixels"]
        differences.append(item)
    return differences


def _check_group(observed, svg, report, reference):
    differences = _check_group_chart(observed, svg, reference)
    heading, empty, *lines = report.splitlines()
    assert heading == f'分组汇总：共 {len(reference)} 组，{sum(x["count"] for x in reference)} 个有效值。'
    assert empty == ""
    for row, item, bar, line in zip(reference, differences, _bars(svg), lines, strict=True):
        m = re.fullmatch(r'(".*")：有效值 (\d+) 个，合计 ([\d.]+)，均值 ([\d.]+)。', line)
        assert m and json.loads(m[1]) == row["group"] and int(m[2]) == row["count"]
        assert bar["value"] == m[4]
        item["display_sum"] = _numbers(m[3], row["sum"])
        assert item["display_sum"]["relative"] <= TOLERANCE["decimal_display_rtol"]
    return differences


def _ref_groups(g, raw, record):
    output = {s["id"]: s["outputs"] for s in record["steps"]}
    values = {}
    for node in g["nodes"]:
        if node["operator"]["operator_id"] != "table.group":
            continue
        key = node["id"].removesuffix("_groups")
        source = node["inputs"]["csv"].removeprefix("input.")
        p = node["params"]
        ref = _groups(raw[source], p["group"], p["value"])
        differences = _check_group(output[node["id"]], output[key + "_svg"]["svg"],
                                   output[key + "_report"]["report"], ref)
        values[key] = dict(input=source, group=p["group"], value=p["value"], reference=ref, errors=differences)
    assert len(values) * 3 == len(g["nodes"])
    return values


def _ref_trees(raw, record, *, tie_method="average"):
    import pandas as pd
    from scipy.stats import rankdata
    from sklearn.preprocessing import StandardScaler

    observed = {s["id"]: s["outputs"]["form"] for s in record["steps"] if "form" in s["outputs"]}
    data = pd.read_csv(StringIO(raw["trees"]), dtype={"rownames": str}, float_precision="round_trip")
    names = data.pop("rownames").tolist()
    assert len(set(names)) == 31
    values = data.to_numpy()
    expected = {"read_table": (values, 0, None), "rank_transform": (rankdata(values, axis=0, method=tie_method), TOLERANCE["rank"], "ranks"),
                "scale_features": (StandardScaler().fit_transform(values), TOLERANCE["scale"], "scaled")}
    assert set(observed) == set(expected)
    result = {}
    for key, (reference, tol, writer) in expected.items():
        form = observed[key]
        assert form["dims"] == ["sample", "feature"] and form["axis_info"] == {"sample": ["rownames"]}
        assert form["labels"]["feature"] == {name: i for i, name in enumerate(data.columns)}
        assert form["info"]["rownames"] == names and form["info"]["missing_code"] is None
        if key == "rank_transform":
            assert form["info"]["method"] == tie_method and form["info"]["normal_score"] is False
        if key == "scale_features":
            assert form["info"]["representation"] == "scaled"
        result[key] = dict(reference=reference.tolist(), errors=_deviation(form["data"], reference, tol))
        if writer:
            restored = pd.read_csv(StringIO(record["result"][writer]), dtype={"rownames": str}, float_precision="round_trip")
            assert restored.pop("rownames").tolist() == names and list(restored.columns) == list(data.columns)
            assert _deviation(restored.to_numpy(), form["data"], 0)["max_abs"] == 0
    return result


def _check_output(folder, record, g):
    for n, source in g["outputs"].items():
        f = folder / (n + "." + source.rsplit(".", 1)[1])
        assert _hash(f) == record["file_sha256"][n] and f.read_bytes() == record["result"][n].encode()


@pytest.mark.parametrize("fault", ["width", "label", "mean", "group", "count", "sum", "report", "extra"])
def test_group_chart_and_report_have_separate_checks(fault):
    reference = [dict(group="x", count=1, sum="3", mean="3")]
    form = dict(dims=["sample", "feature"], axis_info={}, info=dict(missing_code=None), data=[[1, 3, 3]],
                labels=dict(sample={"x": 0}, feature={"count": 0, "sum": 1, "mean": 2}))
    observed = dict(form=form, groups=[dict(group="x", count=1, sum=3, mean=3)])
    svg = ('<svg xmlns="http://www.w3.org/2000/svg"><title>各组均值</title><g><title>x: 3</title>'
           '<text>x</text><rect width="460"/><text>3</text></g></svg>')
    report = '分组汇总：共 1 组，1 个有效值。\n\n"x"：有效值 1 个，合计 3，均值 3。'
    chart, = _check_group_chart(observed, svg, reference)
    full, = _check_group(observed, svg, report, reference)
    assert "display_sum" not in chart and full == dict(chart, display_sum=dict(absolute=0, relative=0))
    if fault in ("report", "extra"):
        invalid = report.replace("合计 3", "合计 4") if fault == "report" else report + "\nextra"
        with pytest.raises((AssertionError, ValueError)):
            _check_group(observed, svg, invalid, reference)
        return
    if fault == "width":
        svg = svg.replace("460", "459")
    elif fault == "label":
        svg = svg.replace(">x<", ">y<")
    elif fault == "mean":
        svg = svg.replace("x: 3", "x: 2").replace(">3<", ">2<")
    else:
        observed["groups"][0][fault] = {"group": "y", "count": True, "sum": 4}[fault]
    with pytest.raises(AssertionError):
        _check_group_chart(observed, svg, reference)


def test_group_contrast_detects_equal_totals_with_wrong_identifiers():
    pytest.importorskip("pandas")
    expected = _groups("group,value\na,1.2\nb,3\na,1.8\n", "group", "value")
    assert expected == [dict(group="a", count=2, sum="3.0", mean="1.5"),
                        dict(group="b", count=1, sum="3", mean="3")]
    bad = dict(dims=["sample", "feature"], axis_info={}, info=dict(missing_code=None),
               labels=dict(sample={"b": 0, "a": 1}, feature={"count": 0, "sum": 1, "mean": 2}))
    with pytest.raises(AssertionError):
        _check_group({"form": bad}, "", "", expected)


@pytest.mark.skipif(not os.getenv("OPERONSI_CASE_REFERENCE_OUT"), reason="Requires two complete sets of case outputs")
def test_public_scientific_reference(record_property):
    import numpy as np
    import pandas as pd
    import scipy
    import sklearn

    out = Path(os.environ["OPERONSI_CASE_REFERENCE_OUT"])
    out.mkdir()
    versions = dict(numpy=np.__version__, pandas=pd.__version__, scipy=scipy.__version__, sklearn=sklearn.__version__)
    sources = {}
    for name, (rows, digest) in FILES.items():
        sources[name] = dict(rows=rows, sha256=digest,
                             url=f"https://raw.githubusercontent.com/vincentarelbundock/Rdatasets/{DATA_COMMIT}/csv/datasets/{name}.csv")
    report = dict(acceptance=False, versions=versions, files=sources, limits=TOLERANCE,
                  scope={"growth": "Marginal means by age or day. Repeated observations remain separate.",
                         "treatment": "Marginal means by group. ToothGrowth pools supplements at each dose.",
                         "tree_traits": "Within-column ranks and population standardization of three measurements.",
                         "iris": "Species means for all four measurements in cm.",
                         "spatial_domains": "Blind partition with two rounds and seed 1. Reference used only for scoring."},
                  cases={})
    for os_name in ("linux", "windows"):
        parent = Path(os.environ["OPERONSI_CASE_" + os_name.upper()])
        cases = {}
        for task, g in _graphs().items():
            folder = parent / task
            raw = _raw(task)
            record = json.loads((folder / "record.json").read_bytes())["record"]
            meta = _verify(record, folder, task, g, raw, folder / (task + ".opgraph"))
            trail = json.loads((folder / "proof.json").read_bytes())
            assert all(trail[k] == v for k, v in meta.items())
            _check_output(folder, record, g)
            if task in GROUPS or task == "iris":
                checks = _ref_groups(g, raw, record)
            elif task == "tree_traits":
                checks = _ref_trees(raw, record)
            else:
                item = {"case": os_name + "-spatial", "rounds": 2, "seed": 1}
                _, checks = _check_trial(_independent_inputs(raw), item, record, out)
            cases[task] = dict(metadata=meta, checks=checks)
        report["cases"][os_name] = cases
    for key in TASKS:
        left, right = (report["cases"][platform][key]["metadata"] for platform in ("linux", "windows"))
        assert left["run"] != right["run"]
        for binding in ("capsule", "revision", "inputs_sha256", "plan_sha256", "graph_sha256", "ports", "results"):
            assert left[binding] == right[binding]
    _write(out / "reference.json", report)
    record_property("reference_sha256", _hash(out / "reference.json"))


def _read(file):
    return json.loads(file.read_bytes())


def _case_matrix(roots, destinations, reference_file, *, graphs=None):
    graphs = _graphs() if graphs is None else graphs
    assert graphs.keys() == set(TASKS)
    science = _read(reference_file)
    assert set(science["cases"]) == set(roots)
    used, rows, baselines = set(), [], []
    for os_name, source in roots.items():
        receiver = "linux" if os_name == "windows" else "windows"
        dest = destinations[receiver]
        assert _read(source / "parameters.json") == _read(dest / "parameters.json")
        for task, graph in graphs.items():
            raw = _raw(task)
            original = science["cases"][os_name][task]["metadata"]
            before = _read(source / task / "record.json")["record"]
            graph_path = source / task / (task + ".opgraph")
            assert original == _verify(before, source / task, task, graph, raw, graph_path)
            _check_output(source / task, before, graph)
            assert original["run"] not in used
            used.add(original["run"])
            baselines.append(dict(system=os_name, **original))
            for attempt in range(1, 4):
                folder = dest / task / str(attempt)
                record = _read(folder / "record.json")["record"]
                meta = _verify(record, folder, task, graph, raw, graph_path)
                _check_output(folder, record, graph)
                proof = _read(folder / "proof.json")
                assert all(proof[k] == v for k, v in meta.items())
                assert proof["reference"] == before["run_id"] and proof["attempt"] == attempt
                assert proof["source"]["platform"] == ("win32" if os_name == "windows" else "linux")
                assert proof["package"]["platform"] == ("win32" if receiver == "windows" else "linux")
                assert proof["package"]["local_operators"] == 0
                assert record["run_id"] not in used
                used.add(record["run_id"])
                assert record == dict(before, run_id=record["run_id"])
                comparison = _read(folder / "comparison.json")
                assert comparison == _matching_comparison(graph, before, record["run_id"], remote=False)
                rows.append(dict(id=f"{os_name}-{receiver}-{task}-{attempt}", source=os_name, receiver=receiver,
                                 source_archive_sha256=proof["source"]["archive_sha256"],
                                 receiver_archive_sha256=proof["package"]["archive_sha256"],
                                 baseline=before["run_id"], attempt=attempt,
                                 comparison_sha256=_hash(folder / "comparison.json"), **meta))
    assert len(rows) == 30 and len(used) == 40
    assert Counter((r["source"], r["task"]) for r in rows) == {(s, t): 3 for s in roots for t in TASKS}
    return dict(acceptance=False, distinct_physical_hosts_verified=False, remote_delegations=0,
                datasets=len(FILES) + 2, tasks=len(TASKS), baseline_runs=len(baselines),
                software_reference_sha256=_hash(reference_file), cross_os_recomputations=len(rows),
                originals=baselines, runs=rows)


def _record_case_matrix(file, result, record_property):
    runs, tasks = len(result["runs"]), len({row["task"] for row in result["runs"]})
    assert runs == result["cross_os_recomputations"] and tasks == result["tasks"]
    _write(file, result)
    record_property("cross_os_case_audit", json.dumps(dict(sha256=_hash(file), runs=runs, tasks=tasks)))


def test_audit_property_tracks_only_recomputed_rows(tmp_path):
    report = dict(cross_os_recomputations=3, tasks=2, originals=[dict(task="a"), dict(task="b")],
                  runs=[dict(task=name) for name in ("a", "b", "a")])
    path = tmp_path / "audit.json"
    properties = {}
    _record_case_matrix(path, report, properties.__setitem__)
    assert _read(path) == report
    assert json.loads(properties["cross_os_case_audit"]) == dict(sha256=_hash(path), runs=3, tasks=2)
    for wrong in (dict(cross_os_recomputations=5), dict(tasks=3)):
        with pytest.raises(AssertionError):
            _record_case_matrix(tmp_path / "invalid.json", dict(report, **wrong), properties.__setitem__)
    assert not (tmp_path / "invalid.json").exists()


@pytest.mark.skipif(not os.getenv("OPERONSI_CASE_AUDIT_OUT"), reason="Needs four independent case folders")
def test_independent_case_matrix_is_disjoint(record_property):
    roots = {os_name: Path(os.environ["OPERONSI_CASE_" + os_name.upper()]) for os_name in ("windows", "linux")}
    destinations = {os_name: Path(os.environ["OPERONSI_CASE_REPLAY_" + os_name.upper()]) for os_name in roots}
    reference_file = Path(os.environ["OPERONSI_CASE_REFERENCE_OUT"]) / "reference.json"
    result = _case_matrix(roots, destinations, reference_file)
    _record_case_matrix(Path(os.environ["OPERONSI_CASE_AUDIT_OUT"]), result, record_property)
