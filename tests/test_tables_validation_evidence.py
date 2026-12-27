"""Replay the tables operator evidence under docs/protocol/operator.md."""

from contextlib import closing
from copy import deepcopy
import csv
from hashlib import sha256
import io
import json
from pathlib import Path
import re
import runpy
import sqlite3
from xml.etree import ElementTree

import pytest


ROOT = Path(__file__).resolve().parents[1]
TABLES = ROOT / "library/tables"
MAPPING = ROOT / "assets/tables/m49-regions.csv"
GROUPS = ('\ufeffteam,amount\r\n001,1.5\r\n1,-2\r\n001,\r\n００１,4\r\n"West, A",5\r\n'
          '001,3\r\n1,5\r\n００１,0\r\nabsent,\r\n')
REGIONS = "code,amount\n142,8\n009,-1\n019,4\n002,7.5\n150,0\n002,1\n019,\n142,6\n"
REPORT = 'team,amount\n"B,2",1.5\nA,-2\n"B,2",\nA,6\n"B,2",3\n"Q""1",0\n'
AGGREGATE = ("SELECT label, COUNT(value), SUM(value), AVG(value) FROM observations "
             "WHERE value IS NOT NULL GROUP BY label ORDER BY label")
JOIN = ("SELECT region, COUNT(value), SUM(value), AVG(value) FROM observations "
        "JOIN regions ON observations.label = regions.code WHERE value IS NOT NULL "
        "GROUP BY region ORDER BY region")


def _query(text, query, mapping=None):
    with closing(sqlite3.connect(":memory:")) as db:
        db.execute("CREATE TABLE observations (label TEXT, value REAL)")
        rows = csv.reader(io.StringIO(text), strict=True)
        next(rows)
        db.executemany("INSERT INTO observations VALUES (?,?)", ((k, v or None) for k, v in rows))
        if mapping is not None:
            db.execute("CREATE TABLE regions (code TEXT PRIMARY KEY, region TEXT)")
            db.executemany("INSERT INTO regions VALUES (:code,:region)", csv.DictReader(io.StringIO(mapping)))
        return [dict(group=key, count=n, sum=total, mean=mean) for key, n, total, mean in db.execute(query)]


def _form(labels, features, data):
    return dict(dims=["sample", "feature"], info={"missing_code": None}, axis_info={}, data=data,
                labels={"sample": {v: i for i, v in enumerate(labels)},
                        "feature": {v: i for i, v in enumerate(features)}})


def _exact(inputs, parameters, expected, observed, scope, limitations, reference=None):
    if reference is None:
        reference = dict(implementation="sqlite3.Connection.execute", version=sqlite3.sqlite_version)
    return dict(reference=reference,
                input=inputs, parameters=parameters, expected=expected, observed=observed, metric="exact",
                tolerance=0, deviation=int(expected != observed), scope=scope, limitations=limitations)


def _pandas(inputs, mapping):
    pd = pytest.importorskip("pandas")
    key = "team" if mapping is None else "code"
    options = dict(engine="c", keep_default_na=False, na_values={"amount": [""]},
                   dtype={key: "str", "amount": "float64"})
    inputs.update(read_csv=options, dropna=["amount"], sort=True, aggregate=["count", "sum", "mean"])
    frame = pd.read_csv(io.BytesIO(inputs["csv"].encode("utf-8")), **options)
    if mapping is not None:
        inputs.update(join=dict(on="code", how="left", validate="many_to_one"))
        regions = pd.read_csv(io.BytesIO(mapping), dtype=str, engine="c", keep_default_na=False)
        frame = frame.merge(regions, **inputs["join"])
        assert frame["region"].notna().all()
        key = "region"
    inputs["group_by"] = key
    groups = frame.dropna(subset=inputs["dropna"]).groupby(key, sort=True)["amount"].agg(inputs["aggregate"])
    rows = [dict(group=label, count=int(n), sum=float(total), mean=float(mean))
            for label, n, total, mean in groups.itertuples(name=None)]
    return rows, dict(implementation="pandas.read_csv + DataFrame.groupby", version=pd.__version__)


def _reader(name, run, index):
    raw = None
    if name == "table.m49_region":
        text, query = REGIONS, JOIN
        params = {"column": "code", "value": "amount"}
        raw = MAPPING.read_bytes()
        files = json.loads((TABLES / name / "operator.json").read_bytes())["assets"]
        asset, = (item for item in files if item["id"] == "m49_regions")
        assert sha256(raw).hexdigest() == asset["selector"]["sha256"]
        inputs = dict(source="Synthetic measurements joined to the bundled M49 region table",
                      csv=text, mapping="assets/tables/m49-regions.csv", mapping_sha256=sha256(raw).hexdigest(),
                      sql=query)
        scope = ("UTF-8 CSV with five three-digit codes and one blank measurement. Compare the 5 by 3 Form, "
                 "ordered English labels, null missing marker and JSON summaries to SQL JOIN and aggregates.")
        limitations = ("Valid rows only. Output groups use region names and lose individual codes. "
                       "No independent audit of the UN mapping or asset installation.")
    else:
        text, query = GROUPS, AGGREGATE
        params = {"group": "team", "value": "amount"}
        inputs = dict(source="Synthetic CSV with literal identifiers, a quoted comma and a missing amount",
                      csv=text, sql=query)
        scope = ("UTF-8 BOM, CRLF, quoted comma, literal 001, 1 and full-width IDs. Compare the 4 by 3 Form, "
                 "labels, null missing marker and JSON summaries. Omit blank values and the all-blank group.")
        limitations = ("Finite binary fractions and integers only. The aggregate discards individual rows. "
                       "No accuracy claim for extremes or other CSV dialects.")
    if index == 0:
        rows = _query(text, query, raw.decode("utf-8") if raw else None)
        reference = None
    else:
        del inputs["sql"]
        rows, reference = _pandas(inputs, raw)
        scope = scope.replace("SQL JOIN and aggregates", "pandas merge and groupby")
    expected = dict(groups=rows, form=_form([r["group"] for r in rows], ["count", "sum", "mean"],
                                            [[r["count"], r["sum"], r["mean"]] for r in rows]))
    observed = run({"csv": text}, params)
    assert len(observed["form"]["data"]) == (5 if name == "table.m49_region" else 4)
    assert all(type(row[0]) is int and len(row) == 3 for row in observed["form"]["data"])
    return _exact(inputs, params, expected, observed, scope, limitations, reference)


def _read_back(run, form, filename):
    form["axis_info"] = {"feature": ["unit"], "sample": ["note"]}
    form["info"]["unit"] = ["observations" if k == "count" else "cm" for k in form["labels"]["feature"]]
    form["info"]["note"] = ["note-" + str(i) for i in range(len(form["data"]))]
    original = deepcopy(form)
    port = "svg" if filename.suffix == ".svg" else "report"
    output = run({"groups": form}, {})
    assert form == original and set(output) == {port}
    filename.write_bytes(output[port].encode("utf-8"))
    text = filename.read_bytes().decode("utf-8")
    assert text == output[port]
    assert not any(value in text for key in ("unit", "note") for value in form["info"][key])
    return text


def _report(run, tmp_path):
    # Fixed writer input in nonalphabetical sample order and a different feature order.
    form = _form(['B,2', 'Q"1', 'A'], ["mean", "count", "sum"], [[2.25, 2, 4.5], [0, 1, 0], [2, 2, 4]])
    rows = _query(REPORT, AGGREGATE)
    expected = dict(group_count=len(rows), valid_count=sum(row["count"] for row in rows), groups=rows)
    heading, blank, *lines = _read_back(run, form, tmp_path / "result.txt").splitlines()
    assert blank == ""
    groups, valid = re.fullmatch(r"分组汇总：共 (\d+) 组，(\d+) 个有效值。", heading).groups()
    observed = dict(group_count=int(groups), valid_count=int(valid), groups=[])
    for line in lines:
        label, n, total, mean = re.fullmatch(r'(".*")：有效值 (\d+) 个，合计 (.+)，均值 (.+)。', line).groups()
        observed["groups"].append(dict(group=json.loads(label), count=int(n), sum=float(total), mean=float(mean)))
    return _exact(dict(source="Synthetic CSV and its independently specified, reordered writer Form",
                       csv=REPORT, groups=form, sql=AGGREGATE), {}, expected, observed,
                  "Read UTF-8 text back. Compare counts, sums, means and quoted labels to SQL aggregates. "
                  "The Form retains its units and notes, which the report omits.",
                  "No reference for Chinese wording, layout or general numeric formatting.")


def _chart(run, tmp_path):
    mpl = pytest.importorskip("matplotlib")
    from matplotlib.figure import Figure

    form = _form(["C", "A", "B"], ["mean"], [[5], [-2], [0]])
    labels, values = ["A", "B", "C"], [-2, 0, 5]
    figure = Figure(figsize=(4.6, 2), dpi=100)
    axis = figure.add_axes([0, 0, 1, 1])
    bars = axis.barh(labels, values)
    axis.set_xlim(-2, 5)
    expected = [[round(float(v), 9) for v in (bar.get_window_extent().xmin, bar.get_window_extent().width)]
                for bar in bars]
    svg = ElementTree.fromstring(_read_back(run, form, tmp_path / "result.svg"))
    assert svg.tag == "{http://www.w3.org/2000/svg}svg"
    observed = []
    for row, label, value in zip(svg.findall("{*}g"), labels, values, strict=True):
        assert row.findtext("{*}title") == f"{label}: {value}"
        assert [el.text for el in row.findall("{*}text")] == [label, str(value)]
        rect = row.find("{*}rect")
        observed.append([round(float(rect.get("x")) - 208, 9), float(rect.get("width"))])
    deviation = _max_abs(expected, observed)
    return dict(reference=dict(implementation="matplotlib.axes.Axes.barh", version=mpl.__version__),
                input=dict(source="Synthetic means with negative, zero and positive bars", groups=form,
                           labels=labels, means=values, xlim=[-2, 5], plot_width=460, plot_left=208),
                parameters={}, expected=expected, observed=observed, metric="max_abs",
                tolerance=0.000500001, deviation=deviation,
                scope="Read SVG back by label and value. Compare the left edge and width on 460 plot units "
                      "within half a 0.001 SVG unit plus 1e-9. The SVG omits units and notes from the Form.",
                limitations="No comparison of fonts, colors, label shortening, rendering or full SVG bytes.")


def _max_abs(a, b):
    return max(abs(x - y) for row, other in zip(a, b, strict=True) for x, y in zip(row, other, strict=True))


def _measure(name, tmp_path, index=0):
    source = TABLES / name / "operator.py"
    run = runpy.run_path(str(source))["run"]
    if name == "chart.bar":
        case = _chart(run, tmp_path)
    elif name == "report.summary":
        case = _report(run, tmp_path)
    else:
        case = _reader(name, run, index)
    return {"source_sha256": sha256(source.read_bytes()).hexdigest(), "cases": [case]}


@pytest.fixture
def mapping(tmp_path, monkeypatch):
    (tmp_path / MAPPING.name).write_bytes(MAPPING.read_bytes())
    monkeypatch.chdir(tmp_path)


@pytest.mark.usefixtures("mapping")
@pytest.mark.parametrize("name,index", [("table.group", 0), ("table.group", 1), ("table.m49_region", 0),
                                        ("table.m49_region", 1), ("report.summary", 0), ("chart.bar", 0)])
def test_reference_results(name, index, tmp_path, record_property):
    saved = json.loads((TABLES / name / "validation.json").read_bytes())
    measured = _measure(name, tmp_path, index)
    assert saved["source_sha256"] == measured["source_sha256"]
    assert len(saved["cases"]) == (2 if name.startswith("table.") else 1)
    recorded = saved["cases"][index]
    actual, = measured["cases"]
    assert recorded["reference"]["version"]
    assert recorded["reference"]["implementation"] == actual["reference"]["implementation"]
    for key in ("input", "parameters", "metric", "scope", "tolerance", "limitations"):
        assert recorded[key] == actual[key]
    for case in (recorded, actual):
        left, right = case["expected"], case["observed"]
        error = _max_abs(left, right) if case["metric"] == "max_abs" else int(left != right)
        assert error == case["deviation"] <= case["tolerance"]
    assert recorded["observed"] == actual["observed"]
    if actual["metric"] == "max_abs":
        assert _max_abs(recorded["expected"], actual["expected"]) <= 1e-9
    else:
        assert recorded["expected"] == actual["expected"]
    record_property("table_reference", json.dumps(measured, ensure_ascii=False, allow_nan=False))


@pytest.mark.usefixtures("mapping")
@pytest.mark.parametrize("name", ["table.group", "table.m49_region"])
@pytest.mark.parametrize("body", ["002,1,2", "002,\n009,", "002,NaN", "002,1\n009"])
def test_reader_rejects_invalid_rows_or_no_observations(name, body):
    run = runpy.run_path(str(TABLES / name / "operator.py"))["run"]
    key = "column" if name == "table.m49_region" else "group"
    with pytest.raises(ValueError):
        run({"csv": "code,amount\n" + body}, {key: "code", "value": "amount"})


@pytest.mark.usefixtures("mapping")
@pytest.mark.parametrize("name", ["table.group", "table.m49_region"])
def test_duplicate_csv_header(name):
    run = runpy.run_path(str(TABLES / name / "operator.py"))["run"]
    key = "column" if name == "table.m49_region" else "group"
    with pytest.raises(ValueError, match="unique"):
        run({"csv": "code,amount, amount\n002,1,2\n"}, {key: "code", "value": "amount"})


def test_m49_requires_asset(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    run = runpy.run_path(str(TABLES / "table.m49_region/operator.py"))["run"]
    with pytest.raises(FileNotFoundError, match=MAPPING.name):
        run({"csv": REGIONS}, {"column": "code", "value": "amount"})


@pytest.mark.usefixtures("mapping")
@pytest.mark.parametrize("code", ["2", "999", ""])
def test_m49_rejects_missing_or_unmapped_code(code):
    run = runpy.run_path(str(TABLES / "table.m49_region/operator.py"))["run"]
    with pytest.raises(ValueError, match="M49"):
        run({"csv": f"code,amount\n{code},2\n"}, {"column": "code", "value": "amount"})


@pytest.mark.parametrize("name", ["report.summary", "chart.bar"])
@pytest.mark.parametrize("damage", ["missing_mean", "wrong_dims", "short_row", "missing_marker", "bad_index",
                                    "duplicate_sample", "conflicting_marker"])
def test_writer_rejects_unusable_form(name, damage):
    form = _form(["A"], ["count", "sum", "mean"], [[2, 6, 3]])
    if damage == "missing_mean":
        form["data"][0][2] = None
    elif damage == "wrong_dims":
        form["dims"].reverse()
    elif damage == "short_row":
        form["data"][0].pop()
    elif damage == "missing_marker":
        del form["info"]["missing_code"]
    elif damage == "duplicate_sample":
        form["data"].append([1, 2, 2])
        form["labels"]["sample"]["B"] = 0
    elif damage == "conflicting_marker":
        form["info"]["missing_code"] = -1
    else:
        form["labels"]["sample"]["A"] = 1
    run = runpy.run_path(str(TABLES / name / "operator.py"))["run"]
    with pytest.raises(ValueError):
        run({"groups": form}, {})
