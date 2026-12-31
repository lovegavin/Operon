"""Writer file readback for docs/protocol/operator.md. Source measurements only."""

from copy import deepcopy
from importlib.metadata import version
import json
import math
import os
from pathlib import Path
from xml.etree import ElementTree

import numpy as np
import pytest

from field_observations import observations
from src.core import StepError
from test_seed_observation_statistics import _Context
from test_source_file_measurements import _sha, _source
from test_source_group_plot_measurements import _run, _ticks
from test_source_partition_measurements import _matrix, _snapshot
from test_source_plot_measurements import SCALE, _axis, _vertices


FOREST, KM, BAR, MA, VOL, POSITION = (
    "forest_plot", "kaplan_meier", "enrichment_plot", "ma_plot", "volcano", "manhattan")
NAMES = [FOREST, KM, BAR, MA, VOL, POSITION]
ATOL = 2e-6
PIXEL = 2.5


def _effects():
    from scipy.stats import ttest_ind
    from statsmodels.stats.multitest import multipletests

    _, frame, _, _, meta = observations("huairou")
    fields = ["PM2.5", "PM10", "SO2", "NO2", "CO", "O3"]
    rows = []
    for name in fields:
        a, b = [series.dropna().to_numpy() for series in (frame[name][:72], frame[name][-72:])]
        p = float(ttest_ind(a, b, equal_var=False).pvalue)
        ratio = float(a.mean() / b.mean())
        se = math.hypot(a.std(ddof=1)/math.sqrt(len(a))/a.mean(), b.std(ddof=1)/math.sqrt(len(b))/b.mean())
        rows.append([float(a.mean()), float(b.mean()), math.log2(ratio), p, ratio,
                     ratio*math.exp(-1.96*se), ratio*math.exp(1.96*se), len(a)+len(b)])
    adjusted = multipletests([r[3] for r in rows], method="fdr_bh")[1]
    for row, q in zip(rows, adjusted, strict=True):
        row.append(float(q))
    source = dict(meta["source"], selection="First vs last 72 hours, omit missing per field",
                  transformation="Welch p, BH adjusted, means and log2 ratios, log ratio +/- 1.96 delta SE",
                  limitations="Plotting coordinates only. Hourly samples are dependent. No inferential claim.")
    return rows, fields, source


def _fixture(name, case):
    p = dict(title="Observed values", filename=name + ".svg", figure_width_mm=127,
             figure_height_mm=101.6, figure_dpi=96)
    source = "Synthetic grouped positions and numeric scores, no external records"
    if name == KM:
        fields = ["time", "event", "group"]
        rows = [[1, 1, 0], [2, 0, 0], [3, 1, 0], [3, 0, 0], [5, 1, 0], [6, 0, 0],
                [1, 0, 1], [4, 1, 1], [7, 0, 1]]
        ids = [str(i) for i in range(len(rows))]
        if case == "public":
            _, frame, _, _, meta = observations("huairou")
            source = dict(meta["source"], selection="Seven 24-hour windows. Time to first wind speed >=3 m/s, "
                          "censor at 24 hours. Group days 1-3 and 4-7. No probability inference.")
            days = frame.WSPM.to_numpy().reshape(7, 24)
            assert np.isfinite(days).all()
            rows = []
            for i, day in enumerate(days):
                hits = np.flatnonzero(day >= 3)
                rows.append([int(hits[0])+1 if len(hits) else 24, int(bool(len(hits))), int(i >= 3)])
            ids = [f"day-{i+1}" for i in range(7)]
        p.update(time_label="time", event_label="event", group_label="group", group_map={"0": "A", "1": "B"},
                 show_ci=case == "transposed", xlabel="Hours", ylabel="Fraction without event")
    elif name == POSITION:
        fields = ["P"]
        rows = [[.01], [.002], [.9], [.04], [.3], [.0003]]
        ids = ["item-1", "item-2", "item-3", "item-4", "item-5", "item-6"]
        if case == "public":
            effects, ids, source = _effects()
            rows = [[r[3]] for r in effects]
            p.update(title="Air measurements by display section")
            source.update(sections="Fixed plotting sections and item positions for six observed air variables. "
                                   "No genomic interpretation.")
        p.update(dim="sample", p_dim="statistic", chrom_label="section", pos_label="order", p_label="P",
                 point_size=28, alpha=1.)
    else:
        rows, ids, source = _effects()
        fields = ["mean_a", "mean_b", "log2FC", "P", "ratio", "lo", "hi", "n", "Q_VALUE"]
        if name == FOREST:
            p.update(dim="sample", hr_label="ratio", low_label="lo", high_label="hi", xlabel="Mean ratio",
                     log_scale=False, sort_by="hr")
        elif name == BAR:
            p.update(size_column="n", term_dim="sample", top_n=10)
        else:
            p.update(dim="sample", label_top=2, p_threshold=1e-12, point_size=28, alpha=1.)
    if case == "missing":
        rows[0][fields.index("time" if name == KM else "Q_VALUE" if name == BAR else
                             "ratio" if name == FOREST else "P")] = math.nan
    if case == "invalid":
        col, val = {KM: ("event", .5), BAR: ("Q_VALUE", -.2), FOREST: ("lo", 4)}.get(name, ("P", 1.5))
        rows[0][fields.index(col)] = val
    form = _matrix(rows, ids, "statistic", fields, case == "transposed")
    if name == POSITION:
        form.info.update(section=["10", "2", "1", "10", "1", "2"], order=[8, 5, 4, 1, 7, 9])
        form.axis_info["sample"].extend(["section", "order"])
    return form, p, dict(zip(ids, rows, strict=True)), source


def _geometry(axis, image, name, params, rows, report, form):
    text = [t.text for t in axis.findall(".//{*}text")]
    assert params["title"] in text
    got, want = [], []
    if name == BAR:
        selected = sorted([(key, r) for key, r in rows.items() if math.isfinite(r[-1])], key=lambda kv: kv[1][-1])
        labels = [k for k, _ in selected]
        assert [r["term"] for r in report["plotted_terms"]] == labels
        assert report["n_plotted"] == len(labels) and "-log10(Q)" in text
        ys = _ticks(axis, "y", labels)
        sx, ox = _axis(axis, "x")
        bars = [p for p in axis.findall(".//{*}path") if p.get("clip-path") and "fill:" in p.get("style", "")]
        for (_, row), y, path, logged in zip(selected, ys, bars, report["plotted_terms"], strict=True):
            vertices = _vertices(path)
            assert logged["Q_VALUE"] == row[-1] and logged["n"] == row[-2]
            got.append([(vertices[1][0]-ox)/sx, (vertices[0][1]+vertices[-1][1])/2])
            want.append([-math.log10(row[-1]), y])
    elif name == FOREST:
        selected = sorted([(key, r) for key, r in rows.items() if math.isfinite(r[4])], key=lambda kv: kv[1][4])
        labels = [k for k, _ in selected]
        assert report["n_valid"] == len(labels) and params["xlabel"] in text
        ys = _ticks(axis, "y", labels)
        sx, ox = _axis(axis, "x")
        segments = [p for p in axis.findall(".//{*}path") if "stroke-width: 1.4" in p.get("style", "")]
        marks = [g.find(".//{*}use") for g in axis.findall(".//{*}g")
                 if g.get("id", "").startswith("PathCollection_")]
        for (key, row), y, line, mark, log in zip(selected, ys, segments, marks, report["rows"], strict=True):
            (a, y0), (b, y1) = _vertices(line)
            got.append([(a-ox)/sx, (float(mark.get("x"))-ox)/sx, (b-ox)/sx, y0, y1, float(mark.get("y"))])
            want.append([row[5], row[4], row[6], y, y, y])
            assert log["covariate"] == key and log["HR"] == row[4] and log["P"] == row[3]
            assert f"{row[4]:.2f} ({row[5]:.2f}–{row[6]:.2f})  P={row[3]:.3g}" in text
    elif name == KM:
        from scipy.stats import CensoredData, ecdf

        sx, ox = _axis(axis, "x")
        sy, oy = _axis(axis, "y")
        assert params["xlabel"] in text and params["ylabel"] in text
        assert report["groups"] == ["A", "B"]
        for i, color in enumerate(["#1f77b4", "#ff7f0e"]):
            samples = [(t, e) for t, e, g in rows.values() if g == i and math.isfinite(t)]
            stops = sorted(t for t, e in samples if not e)
            events = sorted({t for t, e in samples if e})
            curve = ecdf(CensoredData(uncensored=[t for t, e in samples if e], right=stops)).sf
            times = [0, *events]
            values = curve.evaluate(times).tolist()
            log = report["curves"]["AB"[i]]
            assert log["time"] == times and log["n"] == len(samples) and log["censor_times"] == stops
            assert log["at_risk"] == [sum(t >= v for t, _ in samples) for v in times]
            np.testing.assert_allclose(log["survival"], values, rtol=0, atol=1e-12)
            assert f"{'AB'[i]} (n={len(samples)})" in text
            line, = [p for p in axis.findall(".//{*}path") if p.get("clip-path")
                     and color in p.get("style", "") and "stroke-width: 1.5" in p.get("style", "")]
            want.append([0, 1])
            for j in range(1, len(times)):
                want.extend([[times[j], values[j-1]], [times[j], values[j]]])
            if stops and stops[-1] > times[-1]:
                want.append([stops[-1], values[-1]])
            got.extend([[(x-ox)/sx, (y-oy)/sy] for x, y in _vertices(line)])
            censors = [m for m in axis.findall(".//{*}use") if "stroke: " + color in m.get("style", "")]
            assert len(censors) == len(stops)
            got.extend([[(float(m.get("x"))-ox)/sx, (float(m.get("y"))-oy)/sy] for m in censors])
            want.extend([[t, float(curve.evaluate(t))] for t in stops])
            if params["show_ci"]:
                ci = curve.confidence_interval(confidence_level=.95, method="linear")
                np.testing.assert_allclose(log["ci_low"], ci.low.evaluate(times), atol=1e-12, rtol=0)
                np.testing.assert_allclose(log["ci_high"], ci.high.evaluate(times), atol=1e-12, rtol=0)
                assert any(color in m.get("style", "") and "opacity" in m.get("style", "")
                           for m in axis.iter())
            else:
                assert log["ci_low"] is None and log["ci_high"] is None
    else:
        sy, oy = _axis(axis, "y")
        if name == POSITION:
            valid = [(int(c), pos, row[0]) for c, pos, row in zip(form.info["section"], form.info["order"],
                     rows.values(), strict=True) if math.isfinite(row[0])]
            valid.sort()
            ticks = _ticks(axis, "x", ["1", "2", "10"])
            centers = [np.mean([i for i, row in enumerate(valid) if row[0] == label]) for label in (1, 2, 10)]
            sx = (ticks[-1] - ticks[0])/(centers[-1] - centers[0])
            ox = ticks[0] - sx*centers[0]
            np.testing.assert_allclose(ticks, sx*np.array(centers)+ox, atol=ATOL, rtol=0)
            coords = [(j, -math.log10(p)) for j, (_, _, p) in enumerate(valid)]
            assert report["n_variants"] == len(valid) and report["chromosomes"] == ["1", "2", "10"]
        else:
            sx, ox = _axis(axis, "x")
            selected = [(k, r) for k, r in rows.items() if math.isfinite(r[3])]
            labels = [k for k, _ in sorted(selected, key=lambda pair: pair[1][3])[:2]]
            assert all(k in text for k in labels) and report["annotated_labels"] == labels
            assert report["n_valid"] == len(selected)
            coords = [(math.log2(1+(r[0]+r[1])/2), r[2]) if name == MA else (r[2], -math.log10(r[3]))
                      for _, r in selected]
        for x, y in coords:
            px, py = (sx*x+ox)*SCALE, (sy*y+oy)*SCALE
            col, row = int(px), int(py)
            crop = image[row-5:row+6, col-5:col+6].astype(float)
            color = crop.max(axis=2)-crop.min(axis=2) > 45
            pale = (crop.min(axis=2) >= 175) & (crop.max(axis=2) <= 204)
            yy, xx = np.nonzero(color | pale)
            assert len(xx) >= 12, (x, y, px, py, len(xx))
            got.append([float(col-5+xx.mean()+.5), float(row-5+yy.mean()+.5)])
            want.append([px, py])
    limit = PIXEL if name in (MA, VOL, POSITION) else ATOL
    assert len(got) == len(want) > 0
    delta = np.abs(np.array(got) - np.asarray(want))
    assert delta.max() <= limit, (got, want)
    return dict(expected=want, observed=got, metric="maximum absolute coordinate error",
                units="pixels" if limit == PIXEL else "data units or SVG points", deviation=float(delta.max()),
                tolerance=limit, errors=delta.tolist())


def _record(record_property, proof, **fields):
    helper = Path("library/seed/src/task/step/steps/_plot_helpers.py")
    proof.update(test_sha256=_sha(Path(__file__)), helper_sha256=_sha(helper),
                 versions={key: version(key) for key in ("matplotlib", "numpy", "scipy", "Pillow", "statsmodels")},
                 limitations="Source-only. Inspect SVG geometry, PNG and page size. No visual layout assessment, "
                             "inference from the samples, or assertion that plots are lossless.", **fields)
    record_property("source_effect_plot", json.dumps(proof, sort_keys=True, allow_nan=False))


@pytest.mark.parametrize("name,case", [(k, c) for k in NAMES for c in ("ordered", "transposed", "missing")] +
                         [(KM, "public"), (POSITION, "public")])
def test_effect_figure_readback(name, case, tmp_path, record_property):
    from PIL import Image

    folder = tmp_path
    if root := os.getenv("OPERONSI_TEST_PLOT_OUTPUT"):
        folder = Path(root) / (name + "-" + case)
        folder.mkdir()
    form, params, rows, provenance = _fixture(name, case)
    proof, before, path, report, files = _run(name, [form], params, folder)
    with Image.open(path.with_suffix(".png")) as png:
        assert png.size == (480, 384) and png.format == "PNG"
        image = np.asarray(png.convert("RGB"))
        assert image.min() < 100
    page = path.with_suffix(".pdf").read_bytes()
    assert page.startswith(b"%PDF-") and b"/MediaBox [ 0 0 360 288 ]" in page and page.rstrip().endswith(b"%%EOF")
    svg = ElementTree.parse(path)
    axis = svg.find(".//{*}g[@id='axes_1']")
    result = _geometry(axis, image, name, params, rows, report, form)
    _record(record_property, proof, case=case, provenance=provenance, parameters=params,
            inputs=before, log=report, files=files, reference="ElementTree SVG paths and ticks, Pillow PNG readback, "
            "PDF MediaBox and figure JSON. scipy.stats.ecdf for time-to-event curves.",
            lost=["original ordering where sorted", "per-observation metadata", "unrounded raw measurements"],
            conclusion="pass", **result)


@pytest.mark.parametrize("name", NAMES)
def test_bad_effect_data_rejected_before_writing(name, tmp_path, record_property):
    import matplotlib

    step, proof = _source(name)
    form, params, _, _ = _fixture(name, "invalid")
    before = _snapshot(form)
    ctx = _Context(**deepcopy(params))
    ctx.out_dir, ctx.memory = tmp_path, None
    with matplotlib.rc_context(), pytest.raises(StepError) as exc:
        step.run(ctx, [form])
    assert not list(tmp_path.iterdir()) and not ctx and before == _snapshot(form)
    _record(record_property, proof, case="invalid", parameters=params, inputs=[before],
            expected="Reject invalid event, reversed interval or out-of-range probability before writing",
            observed=str(exc.value), conclusion="rejected")
