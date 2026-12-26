"""Independent numerical and plotting checks for docs/protocol/capsule-run.md."""

from decimal import Decimal
from fractions import Fraction
from io import BytesIO, StringIO
import json
import math
import re
from xml.etree import ElementTree

import pandas as pd
import pytest

from operon import analysis
from test_table_observations import DATA, OPERATORS, REFERENCE, ROOT, SOURCES, SVG, _check_form, _install_regions, _sha


LIMITS = {"pandas_sum": 1e-12, "pandas_mean": 1e-12, "exact_ulp": 1,
          "bar_pixels": 0.000500001, "display_relative": 5e-12}


def _forest(raw, spec):
    _, observations = json.loads(raw, parse_float=str)
    codes = {iso: code for code, members in spec["iso3_by_region"].items() for iso in members.split()}
    # The fixture stores these two null observations separately from its numerical reference.
    assert spec["null_in_intersection"] == ["HKG", "MAC"]
    codes.update(HKG="142", MAC="142")
    rows = []
    for item in observations:
        iso = item["countryiso3code"]
        if iso in codes:
            value = item["value"]
            rows.append((iso, item["country"]["value"], codes[iso], "" if value is None else str(value)))
    df = pd.DataFrame(rows, columns=["iso3", "country", "region", "forest_percent"])
    assert df.iso3.is_unique and len(df) == 215
    assert df.country.str.contains(",").any()
    values = pd.to_numeric(df.forest_percent.replace("", float("nan")))
    assert sorted(df.iso3[values.isna()]) == ["HKG", "MAC"]
    assert sorted(df.iso3[values == 0]) == ["GIB", "MCO", "NRU"]
    return df


def _reference(df, group, field, offset):
    expected = df.copy()
    if group == "region":
        labels = SOURCES["forest"]["region_names"]
        mapping = pd.DataFrame(list(labels.items()), columns=["region", "name"])
        enriched = df.merge(mapping, on="region", how="left", validate="many_to_one")
        assert enriched.name.notna().all()
        expected["region"] = enriched.name
    # Calculate from the original column, not the CSV passed to the operators.
    numeric = expected[field].replace("", float("nan")).astype(float) - float(offset)
    stats = numeric.groupby(expected[group], sort=True).agg(["count", "sum", "mean"])
    assert stats["mean"].min() < 0 < stats["mean"].max()
    exact = {}
    for name, rows in expected.groupby(group):
        observations = [Fraction(x) - Fraction(offset) for x in rows[field] if x]
        total = sum(observations)
        exact[name] = (total, total / len(observations))
    return expected, stats, exact


def _check_groups(groups, stats, exact):
    assert [row["group"] for row in groups] == stats.index.tolist()
    errors = {"pandas_sum": 0, "pandas_mean": 0, "exact_ulp": 0}
    for row, (name, count, total, mean) in zip(groups, stats.itertuples(), strict=True):
        assert row["count"] == count
        for key, reference, rational in zip(("sum", "mean"), (total, mean), exact[name], strict=True):
            value = row[key]
            assert type(value) in (int, float) and math.isfinite(value)
            error = abs(value - reference)
            ulps = abs(Fraction(value) - rational) / Fraction(math.ulp(float(rational)))
            assert ulps <= LIMITS["exact_ulp"]
            assert error <= LIMITS["pandas_" + key]
            errors["pandas_" + key] = max(errors["pandas_" + key], error)
            errors["exact_ulp"] = max(errors["exact_ulp"], float(ulps))
    return errors


def _check_report(report, stats):
    heading, blank, *rows = report.splitlines()
    assert heading == f'分组汇总：共 {len(stats)} 组，{stats["count"].sum()} 个有效值。'
    assert not blank
    for line, (name, count, total, mean) in zip(rows, stats.itertuples(), strict=True):
        fields = re.fullmatch(r'(".*")：有效值 (\d+) 个，合计 (\S+)，均值 (\S+)。', line)
        assert fields and json.loads(fields[1]) == name and int(fields[2]) == count
        assert math.isclose(float(fields[3]), total, rel_tol=LIMITS["display_relative"])
        assert math.isclose(float(fields[4]), mean, rel_tol=LIMITS["display_relative"])


def _check_bars(svg, stats):
    from matplotlib.figure import Figure

    # Use Matplotlib's actual bar bounds in display space, with the same plotting area.
    ax = Figure(figsize=(8.5, 4), dpi=100).add_axes([208 / 850, 0, 460 / 850, 1])
    means = stats["mean"]
    ax.set_xlim(means.min(), means.max())
    bars = ax.barh(stats.index, means)
    root = ElementTree.fromstring(svg)
    axis, = root.findall(SVG + "line")
    assert axis.get("x1") == axis.get("x2")
    errors = [abs(float(axis.get("x1")) - ax.transData.transform((0, 0))[0])]
    for item, patch, (name, mean) in zip(root.findall(SVG + "g"), bars, means.items(), strict=True):
        label, value = item.findall(SVG + "text")
        assert label.text == name and math.isclose(float(value.text), mean, rel_tol=LIMITS["display_relative"])
        assert item.findtext(SVG + "title") == f"{name}: {value.text}"
        rect, = item.findall(SVG + "rect")
        assert rect.get("fill") == ("#b44928" if mean < 0 else "#177876")
        box = patch.get_window_extent()
        errors.extend([abs(float(rect.get("x")) - box.xmin), abs(float(rect.get("width")) - box.width)])
    # The SVG stores each coordinate rounded to three decimals.
    assert max(errors) <= LIMITS["bar_pixels"]
    return float(max(errors))


@pytest.mark.parametrize("source,group,field,offset,rows,groups", [
    ("iris", "sepal_width", "petal_length", "3.5", 150, 23),
    ("abalone", "rings", "whole", "0.8", 4177, 28),
    ("forest", "region", "forest_percent", "30", 215, 5),
])
def test_table_reference_contrasts(tmp_path, monkeypatch, request, source, group, field, offset, rows, groups):
    monkeypatch.setenv("MPLCONFIGDIR", str(tmp_path / "mpl"))
    monkeypatch.setenv("MPLBACKEND", "Agg")
    import matplotlib

    assert _sha(REFERENCE) == "de73eca623826bfac3fcc88f4a7c5763ebfcb90f6afc1f1a470802f453b1cbf4"
    spec = SOURCES[source]
    raw = (DATA / spec["file"]).read_bytes()
    assert _sha(raw) == spec["sha256"]
    if source == "forest":
        df = _forest(raw, spec)
    else:
        df = pd.read_csv(BytesIO(raw), names=spec["fields"], dtype=str, keep_default_na=False)
    assert len(df) == rows
    # Fixed offsets are test contrasts only, not part of any source dataset.
    df["contrast"] = [str(Decimal(x) - Decimal(offset)) if x else "" for x in df[field]]
    expected, stats, exact = _reference(df, group, field, offset)
    assert len(stats) == groups
    assert stats["count"].sum() == (213 if source == "forest" else rows)
    if source == "iris":
        assert stats.at["2.0", "mean"] == 0

    workspace = analysis.Workspace(tmp_path / "data", {"username": "alice", "created_at": "test"})
    graph = (analysis._region_graph if source == "forest" else analysis._group_graph)(group, "contrast")
    revision = workspace.save(json.dumps(graph))["revision"]
    text = "\ufeff" + df.to_csv(index=False, lineterminator="\r\n")
    capsule = workspace.build(revision, json.dumps({"csv": text}))["capsule_id"]
    if source == "forest":
        _install_regions(workspace, capsule)
    record = workspace.run(capsule, retain_forms=True)
    assert record["status"] == "succeeded"
    assert [step["id"] for step in record["steps"]] == [node["id"] for node in graph["nodes"]]
    for step in record["steps"]:
        assert step["operator"] == {"library_id": "tables", "library_version": "1.2.0",
                                    "operator_id": OPERATORS[step["id"]]}
    result = record["result"]
    assert result.keys() == {"chart", "report"}
    assert record["file_sha256"] == {k: _sha(text.encode()) for k, text in result.items()}
    reader = record["steps"][0]
    assert reader["id"] == ("regions" if source == "forest" else "grouped")
    _check_form(reader["outputs"])
    observed = reader["outputs"]["groups"]
    assert reader["port_sha256"] == {key: analysis._digest(value) for key, value in reader["outputs"].items()}
    evidence = dict(source=source, url=spec["url"], doi=spec.get("doi"), sha256=spec["sha256"],
                    reference_sha256=_sha(REFERENCE), limits=LIMITS, acceptance=False,
                    input_sha256=_sha(text.encode()), transformation=f"{field} - {offset}", group=group,
                    rows=rows, units=spec["units"], pandas=pd.__version__, matplotlib=matplotlib.__version__,
                    expected=stats.reset_index(names="group").to_dict("records"), actual=observed, ports=reader["port_sha256"],
                    capsule=capsule, run=record["run_id"], result_sha256=record["result_sha256"],
                    report=result["report"], chart=result["chart"], file_sha256=record["file_sha256"],
                    steps=[{k: step[k] for k in ("operator", "source_sha256", "metadata_sha256", "outputs_sha256")}
                           for step in record["steps"]])
    if source == "forest":
        plan = json.loads((workspace.capsules / capsule / "plan.json").read_bytes())
        frozen, = [v for k, v in plan["files"].items() if k.startswith("inputs/")]
        assert frozen == text
        received = pd.read_csv(StringIO(frozen), dtype=str, keep_default_na=False)
        pd.testing.assert_frame_equal(received, df)
        asset = ROOT / "assets/tables/m49-regions.csv"
        labels = pd.read_csv(asset, dtype=str).set_index("code")["region"]
        received["region"] = received.region.map(labels)
        pd.testing.assert_frame_equal(received, expected)
        evidence.update(m49=spec["m49_url"], m49_page_sha256=spec["m49_page_sha256"],
                        region_asset_sha256=_sha(asset.read_bytes()), matched_rows=len(received),
                        missing={"HKG": "142", "MAC": "142"}, original_zeros=["GIB", "MCO", "NRU"])
    evidence["max_errors"] = _check_groups(observed, stats, exact)
    evidence["max_errors"]["bar_pixels"] = _check_bars(result["chart"], stats)
    _check_report(result["report"], stats)
    request.node.user_properties.append(("table_reference", json.dumps(evidence, allow_nan=False)))
