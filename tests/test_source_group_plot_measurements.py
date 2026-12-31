"""Independent readback of grouped and matrix writers under docs/protocol/operator.md."""

from copy import deepcopy
import csv
from importlib.metadata import version
import json
import math
import os
from pathlib import Path
import re
from statistics import mean, median, pstdev, quantiles
from xml.etree import ElementTree as ET

import numpy as np
import pytest

from field_observations import BASE
from src.core import StepError
from test_seed_observation_statistics import _Context
from test_source_file_measurements import _sha, _source
from test_source_partition_measurements import _matrix, _snapshot
from test_source_plot_measurements import _axis, _vertices, SCALE


NAMES = ("barplot", "heatmap", "dotplot", "boxplot", "violin")
CASES = ("ordered", "transposed", "missing", "reversed")
FEATURES = ["width", "height", "depth"]
TOLERANCE = 2e-6
COLOR_LIMIT = 2
SUMMARY_LIMIT = 1e-12


def _fixture(name, case):
    ids = ["001", "1", "A2", "B3", "C4", "D5", "E6", "F7", "G8", "H9", "J0", "K1"]
    data = [[0, 2, 3], [1, 5, 2], [4, 9, 1], [2, 6, 3], [0, 4, 5], [6, 8, 0],
            [3, 5, 2], [4, 8, 1], [2, 7, 4], [0, 11, 3], [5, 3, 2], [7, 12, 0]]
    meta = {k: (10 if i % 2 == 0 else 20) for i, k in enumerate(ids)}
    if case == "missing":
        data[0][1] = math.nan
        data[5][2] = math.nan
        data[6] = [0, 0, 0]
        del meta["J0"]
        meta["other"] = 20
        meta["B3"] = math.nan
    if case == "reversed":
        data.reverse()
        ids.reverse()
    forms = [_matrix(data, ids, "feature", FEATURES, case in ("transposed", "missing"))]
    p = dict(filename=name + "." + ("svg", "png", "pdf", "svg")[CASES.index(case)],
             title="Measurements by sample", figure_width_mm=127, figure_height_mm=101.6, figure_dpi=96)
    if name == "barplot":
        p.update(dim="feature", sample_dim="sample", xlabel="Sample ID", ylabel="Fraction" if case != "reversed" else "Value",
                 normalize=case != "reversed", top_n=1 if case in ("transposed", "missing") else 0,
                 other_label="Remainder", cmap="tab10", legend_ncol=1)
    elif name == "heatmap":
        p.update(dim="feature", other_dim="sample", show_row_labels=True, show_col_labels=True, cmap="gray",
                 cluster_rows=False, cluster_cols=False, nan_color="#e34a33", top_n=2,
                 select=("all", "label", "all", "variance")[CASES.index(case)],
                 standardize=("none", "row", "none", "col")[CASES.index(case)])
        if p["select"] == "label":
            p["labels"] = ["depth", "width"]
    else:
        keys = list(meta)[3:] + list(meta)[:3]
        forms.append(_matrix([[meta[k], -7] for k in keys], keys, "meta", ["batch", "unused"],
                             case in ("ordered", "transposed")))
        p.update(group_dim="sample", group_label="batch")
        if case == "reversed":
            p["groups"] = ["20", "10"]
        if name == "dotplot":
            p.update(feature_dim="feature", features=["depth", "width", "height"], dot_scale=324, cmap="gray",
                     statistic=("mean", "sum", "mean", "median")[CASES.index(case)],
                     proportion_mode="threshold" if case in ("transposed", "missing") else "nonzero",
                     threshold=3, xlabel="Metric", ylabel="Batch")
        else:
            p.update(dim="feature", value_label="height", xlabel="Batch", ylabel="Height (mm)", show_points=False)
            if name == "violin":
                p["inner"] = "box"
    return forms, p, ids, data, meta


def _iris(name):
    spec = json.loads((BASE / "expected.json").read_bytes())["iris"]
    raw = BASE / spec["file"]
    assert _sha(raw) == spec["sha256"]
    with raw.open(encoding="ascii", newline="") as stream:
        rows = [row for row in csv.reader(stream) if row]
    assert len(rows) == 150
    indices = [*range(6), *range(50, 56)]
    ids = [str(i+1) for i in indices]
    names = spec["fields"][:3]
    data = [[float(x) for x in rows[i][:3]] for i in indices]
    categories = dict(zip(spec["groups"][:2], (10, 20), strict=True))
    meta = {str(i+1): categories[rows[i][-1]] for i in indices}
    forms = [_matrix(data, ids, "feature", names, True)]
    _, p, *_ = _fixture(name, "ordered")
    p["title"] = "Iris measurements (cm)"
    if name in ("dotplot", "boxplot", "violin"):
        forms.append(_matrix([[meta[k]] for k in ids[::-1]], ids[::-1], "meta", ["species"], False))
        p.update(group_label="species")
        if name == "dotplot":
            p.update(features=[names[i] for i in (2, 0, 1)], ylabel="Species code", proportion_mode="threshold",
                     threshold=2.5)
        else:
            p.update(value_label=names[0], ylabel="Sepal length (cm)", xlabel="Species code")
    elif name == "barplot":
        p.update(normalize=False, ylabel="Length (cm)", title="Iris stacked lengths")
    source = dict(doi=spec["doi"], sha256=spec["sha256"], file=spec["file"], fields=names,
                  positions_one_based=[i+1 for i in indices], group_codes=categories, units="cm",
                  selection="First six records of each of two species, reversed key order for group table.")
    return forms, p, ids, data, meta, source


def _run(name, forms, params, folder):
    import matplotlib

    step, proof = _source(name)
    before = [_snapshot(f) for f in forms]
    ctx = _Context(**deepcopy(params))
    ctx.out_dir, ctx.memory = folder, None
    with matplotlib.rc_context():
        step.run(ctx, forms)
        report = step.export(ctx)
    assert not ctx and before == [_snapshot(f) for f in forms]
    f = folder / "figures" / params["filename"]
    assert Path(report["path"]) == f and report["kind"] == name and report["filename"] == f.name
    figures = report["figures"]
    assert len(figures) == 3 and figures == json.loads(f.with_suffix(".figure.json").read_bytes())
    assert {i["format"] for i in figures} == {"svg", "pdf", "png"}
    for i in figures:
        dst = f.with_suffix("." + i["format"])
        assert Path(i["path"]) == dst and i["filename"] == dst.name and i["title"] == params["title"]
        assert (i["dpi"], i["width_mm"], i["height_mm"]) == (96, 127, 101.6)
    files = {item.name: _sha(item) for item in f.parent.iterdir()}
    assert set(files) == {name + "." + ext for ext in ("svg", "pdf", "png", "figure.json")}
    return proof, before, f, report, files


def _ticks(ax, which, labels):
    ticks = [g for g in ax.findall(".//{*}g") if g.get("id", "").startswith(which + "tick_")]
    assert [t.find(".//{*}text").text for t in ticks] == labels
    return [float(t.find(".//{*}use").get(which)) for t in ticks]


def _gray(v, lo, hi):
    if not math.isfinite(v):
        return [227, 74, 51]
    return [round(255 * min(1, max(0, (v - lo) / (hi - lo))))] * 3


def _rgb(element):
    fill = re.search(r"fill:\s*#([0-9a-fA-F]{6})", element.get("style", ""))
    return list(bytes.fromhex(fill[1])) if fill else [0, 0, 0]


def _deviation(expected, observed):
    if isinstance(expected, dict):
        assert expected.keys() == observed.keys()
        errors = [_deviation(v, observed[k]) for k, v in expected.items()]
    elif isinstance(expected, (list, tuple)):
        errors = [_deviation(a, b) for a, b in zip(expected, observed, strict=True)]
    elif isinstance(expected, (int, float)) and not isinstance(expected, bool):
        assert math.isfinite(expected) and math.isfinite(observed)
        errors = [abs(expected - observed)]
    else:
        assert expected == observed
        errors = []
    return max(errors, default=0)


def _measure(expected, observed, limit):
    error = _deviation(expected, observed)
    assert error <= limit, (expected, observed, error, limit)
    return dict(expected=expected, observed=observed, tolerance=limit, deviation=error)


def _bars(ax, p, ids, rows, probes, features=FEATURES):
    xs = _ticks(ax, "x", ids)
    sy, oy = _axis(ax, "y")
    data = [[v if math.isfinite(v) else 0 for v in row] for row in rows]
    if p["normalize"]:
        data = [[v / (sum(row) or 1) for v in row] for row in data]
    if p["top_n"]:
        best = max(range(len(features)), key=lambda i: sum(row[i] for row in data))
        labels = [features[best], p["other_label"]]
        data = [[row[best], sum(row) - row[best]] for row in data]
    else:
        labels = features
    legend = ax.find(".//{*}g[@id='legend_1']")
    assert [t.text for t in legend.findall(".//{*}text")] == labels
    colors = [_rgb(path) for path in legend.findall(".//{*}path")]
    assert len(colors) == len(set(map(tuple, colors))) == len(labels)
    paths = [t for t in ax.findall("./{*}g/{*}path") if _rgb(t) in colors]
    assert len(paths) == len(ids) * len(labels)
    expected, observed = [], []
    for ix, path in enumerate(paths):
        k, j = divmod(ix, len(ids))
        assert _rgb(path) == colors[k]
        (l, base), (r, b), (right, cap), (left, top) = _vertices(path)
        assert l == left and r == right and b == base and top == cap
        start = sum(data[j][:k])
        amount = data[j][k]
        expected.append([xs[j], start, amount])
        observed.append([(l + r) / 2, (base - oy) / sy, (top - base) / sy])
        if amount:
            probes.append([xs[j], oy + sy * (start + amount / 2), colors[k]])
    stats = dict(samples=ids, feature_order=labels, normalize=p["normalize"], n_features_shown=len(labels),
                 n_features_original=len(features), n_samples=len(ids), top_n=p["top_n"],
                 per_sample={k: dict(zip(labels, row, strict=True)) for k, row in zip(ids, data, strict=True)})
    return stats, dict(center_pt_base_and_height=_measure(expected, observed, TOLERANCE))


def _standardize(row):
    avg, scale = mean(row), pstdev(row)
    return [(x - avg) / (scale or 1) for x in row]


def _heat(ax, p, ids, rows, probes, features=FEATURES):
    import base64
    from io import BytesIO
    from PIL import Image

    by_feature = dict(zip(features, zip(*rows, strict=True), strict=True))
    names = p.get("labels", features)
    if p["select"] == "variance":
        names = sorted(features, key=lambda k: pstdev(by_feature[k]), reverse=True)[:p["top_n"]]
    data = [by_feature[k] for k in names]
    if p["standardize"] == "row":
        data = [_standardize(row) for row in data]
    if p["standardize"] == "col":
        data = list(zip(*[_standardize(col) for col in zip(*data, strict=True)], strict=True))
    finite = [x for row in data for x in row if math.isfinite(x)]
    cuts = quantiles(finite, n=50, method="inclusive")
    low, high = cuts[0], cuts[-1]
    xs, ys = _ticks(ax, "x", ids), _ticks(ax, "y", names)
    img, = ax.findall(".//{*}image")
    data_uri = img.get("{http://www.w3.org/1999/xlink}href")
    assert data_uri.startswith("data:image/png;base64,") and img.get("transform").startswith("scale(1 -1)")
    rgb_expect, rgb_seen = [], []
    with Image.open(BytesIO(base64.b64decode(data_uri.split(",")[1]))) as im:
        rgb = im.convert("RGB")
        for y, row in zip(ys, data, strict=True):
            for x, v in zip(xs, row, strict=True):
                color = _gray(v, low, high)
                probes.append([x, y, color])
                rgb_expect.append(color)
                j = int((x - float(img.get("x"))) * SCALE)
                i = im.height - 1 - int((y + float(img.get("y"))) * SCALE)
                assert 0 <= i < im.height and 0 <= j < im.width
                rgb_seen.append(list(rgb.getpixel((j, i))))
    stats = dict(row_order=names, col_order=ids, n_rows=len(names), n_cols=len(ids), vmin=low, vmax=high,
                 select=p["select"], standardize=p["standardize"], cluster_rows=False, cluster_cols=False)
    return stats, dict(embedded_cell_rgb=_measure(rgb_expect, rgb_seen, COLOR_LIMIT))


def _groups(ids, data, meta, p, features=FEATURES):
    by_id = dict(zip(ids, data, strict=True))
    common = by_id.keys() & meta.keys()
    order = p.get("groups", ["10", "20"])
    subsets = {}
    for g in order:
        selected = [by_id[k] for k in ids if k in common and meta[k] == int(g)]
        subsets[g] = {f: [v for v in vals if math.isfinite(v)]
                      for f, vals in zip(features, zip(*selected, strict=True), strict=True)}
    return dict(groups=order, n_samples=len(common), n_groups=len(order)), subsets


def _dots(ax, p, ids, rows, meta, probes, features=FEATURES):
    stats, by_group = _groups(ids, rows, meta, p, features)
    xs, ys = _ticks(ax, "x", p["features"]), _ticks(ax, "y", stats["groups"])
    fun = {"mean": mean, "median": median, "sum": sum}[p["statistic"]]
    threshold = p["proportion_mode"] == "threshold"
    values, fractions = {}, {}
    for g, sample in by_group.items():
        values[g] = {f: fun(row) for f, row in sample.items()}
        fractions[g] = {f: mean(int(v >= p["threshold"] if threshold else v != 0) for v in row)
                        for f, row in sample.items()}
    all_values = [v for row in values.values() for v in row.values()]
    stats.update(features=p["features"], statistic=p["statistic"], value=values, proportion=fractions,
                 proportion_mode=p["proportion_mode"], threshold=p["threshold"] if threshold else None)
    markers = [g for g in ax.findall("./{*}g") if g.get("id", "").startswith("PathCollection_")]
    assert len(markers) == len(xs) * len(ys)
    expected, observed, fills, colors = [], [], [], []
    for n, marker in enumerate(markers):
        i, j = divmod(n, len(xs))
        g, f = stats["groups"][i], p["features"][j]
        use, = marker.findall(".//{*}use")
        path, = marker.findall(".//{*}path")
        assert use.get("{http://www.w3.org/1999/xlink}href") == "#" + path.get("id")
        start, = _vertices(path)
        expected.append([xs[j], ys[i], math.sqrt(max(1, p["dot_scale"] * fractions[g][f])) / 2])
        observed.append([float(use.get("x")), float(use.get("y")), abs(start[1])])
        color = _gray(values[g][f], min(all_values), max(all_values))
        colors.append(color)
        fills.append(_rgb(use))
        if expected[-1][2] > 2:
            probes.append([xs[j], ys[i], color])
    return stats, dict(center_and_radius_pt=_measure(expected, observed, TOLERANCE),
                       marker_rgb=_measure(colors, fills, COLOR_LIMIT))


def _density(shape, values, x, dx, sy, oy):
    from scipy.stats import gaussian_kde

    path, = shape.findall(".//{*}path")
    use, = shape.findall(".//{*}use")
    assert use.get("{http://www.w3.org/1999/xlink}href") == "#" + path.get("id")
    dx0, dy0 = float(use.get("x")), float(use.get("y"))
    points = re.findall(r"[ML]\s+([-0-9.]+)\s+([-0-9.]+)", path.get("d"))
    seen = sorted(set((float(a) + dx0, float(b) + dy0) for a, b in points))
    assert len(seen) == 200
    grid = np.linspace(min(values), max(values), 100)
    weights = gaussian_kde(values, bw_method="scott")(grid)
    radii = .35 * dx * weights / max(weights)
    expected = [[float(x + sign * r), float(oy + sy * v)] for v, r in zip(grid, radii, strict=True)
                for sign in (-1, 1)]
    observed = sorted(seen, key=lambda pair: (-pair[1], pair[0]))
    return _measure(expected, [list(pair) for pair in observed], 5e-5)


def _boxes(ax, name, p, ids, rows, meta, probes, features=FEATURES):
    stats, by_group = _groups(ids, rows, meta, p, features)
    xs = _ticks(ax, "x", stats["groups"])
    sy, oy = _axis(ax, "y")
    violin = name == "violin"
    dx = xs[1] - xs[0]
    boxes, lines, shapes = [], [], []
    for node in ax.findall("./{*}g"):
        key = node.get("id", "")
        path = node.find("./{*}path")
        if "PolyCollection" in key:
            shapes.append(node)
        elif key.startswith("patch_") and path is not None and path.get("clip-path"):
            boxes.append(_vertices(path))
        elif key.startswith("line2d_"):
            lines.append(_vertices(path))
    assert len(boxes) == len(xs) and len(lines) == len(xs) * 5
    assert len(shapes) == (len(xs) if violin else 0)
    stats["summary"] = {}
    checks = {}
    for i, (g, x) in enumerate(zip(stats["groups"], xs, strict=True)):
        values = by_group[g][p["value_label"]]
        q1, q2, q3 = quantiles(values, method="inclusive")
        stats["summary"][g] = dict(n=len(values), min=min(values), max=max(values), mean=mean(values),
                                   std=pstdev(values), q25=q1, median=q2, q75=q3)
        fence = 1.5 * (q3 - q1)
        inside = [v for v in values if q1 - fence <= v <= q3 + fence]
        points = boxes[i]
        left, right = min(a for a, _ in points), max(a for a, _ in points)
        assert abs((left + right) / 2 - x) < TOLERANCE
        low, high = sorted({(b - oy) / sy for _, b in points})
        segments = [line for line in lines if abs((line[0][0] + line[1][0]) / 2 - x) < TOLERANCE]
        assert len(segments) == 5
        mid, = [line for line in segments if abs(line[0][0] - left) < TOLERANCE
                and abs(line[1][0] - right) < TOLERANCE]
        assert mid[0][1] == mid[1][1]
        ends = [(b - oy) / sy for seg in segments for _, b in seg]
        checks["box_" + g] = _measure([min(inside), q1, q2, q3, max(inside)],
                                      [min(ends), low, (mid[0][1] - oy) / sy, high, max(ends)], TOLERANCE)
        if violin:
            checks["density_pt_" + g] = _density(shapes[i], values, x, dx, sy, oy)
            probes.append([x + .14 * dx, oy + sy * q2, [184, 211, 230]])
        else:
            # A repeated quartile can put the median stroke on one edge of the box.
            edge = q1 if q2 - q1 > q3 - q2 else q3
            probes.append([x + .15 * dx, oy + sy * (edge + q2) / 2, [214, 228, 240]])
    return stats, checks


def _record(record_property, proof, **kwargs):
    versions = {k: version(k) for k in ("matplotlib", "numpy", "pillow", "scipy")}
    here = Path(__file__).resolve()
    helper = here.parents[1] / "library/seed" / Path(proof["source"]).parent / "_plot_helpers.py"
    drivers = {n: _sha(here.with_name(n + ".py")) for n in (
        "test_source_file_measurements", "test_source_partition_measurements",
        "test_source_plot_measurements", "test_seed_observation_statistics")}
    data = dict(proof, versions=versions, test_sha256=_sha(here), plot_helper_sha256=_sha(helper),
                helpers=drivers, **kwargs)
    record_property("source_group_plot", json.dumps(data, ensure_ascii=False, allow_nan=False, sort_keys=True))


@pytest.mark.parametrize("name", NAMES)
@pytest.mark.parametrize("case", (*CASES, "iris"))
def test_original_matrix_or_grouped_files(name, case, tmp_path, record_property):
    from PIL import Image

    folder = tmp_path
    if root := os.getenv("OPERONSI_TEST_GROUP_PLOTS"):
        folder = Path(root) / (name + "-" + case)
        folder.mkdir()
    if case == "iris":
        forms, params, ids, data, meta, source = _iris(name)
        features = source["fields"]
    else:
        forms, params, ids, data, meta = _fixture(name, case)
        features, source = FEATURES, None
    proof, before, f, report, files = _run(name, forms, params, folder)
    svg = ET.parse(f.with_suffix(".svg"))
    assert svg.getroot().get("viewBox") == "0 0 360 288"
    ax = svg.find(".//{*}g[@id='axes_1']")
    text = [t.text for t in ax.findall(".//{*}text")]
    assert params["title"] in text
    if name == "heatmap":
        assert params["dim"] in text and params["other_dim"] in text
    else:
        assert params["xlabel"] in text and params["ylabel"] in text
    probes = []
    if name == "barplot":
        stats, checks = _bars(ax, params, ids, data, probes, features)
    elif name == "heatmap":
        stats, checks = _heat(ax, params, ids, data, probes, features)
    elif name == "dotplot":
        stats, checks = _dots(ax, params, ids, data, meta, probes, features)
    else:
        stats, checks = _boxes(ax, name, params, ids, data, meta, probes, features)
    checks["summary"] = _measure(stats, {k: report[k] for k in stats}, SUMMARY_LIMIT)
    assert probes
    with Image.open(f.with_suffix(".png")) as png:
        assert png.size == (480, 384) and png.format == "PNG"
        rgb = png.convert("RGB")
        seen = [list(rgb.getpixel((int(x * SCALE), int(y * SCALE)))) for x, y, _ in probes]
    checks["png_rgb"] = _measure([color for _, _, color in probes], seen, COLOR_LIMIT)
    pdf = f.with_suffix(".pdf").read_bytes()
    assert pdf.startswith(b"%PDF-") and pdf.rstrip().endswith(b"%%EOF")
    page, = re.findall(rb"/MediaBox\s*\[([^\]]+)]", pdf)
    assert list(map(float, page.split())) == [0, 0, 360, 288]
    _record(record_property, proof, case=case, conclusion="matched", inputs=before, parameters=params,
            checks=checks, probes_pt=probes, files=files, metric="max_abs_by_field",
            reference="Python statistics, SciPy gaussian_kde, SVG tick positions and paths, Pillow RGB",
            provenance=source, lost=["unrounded values", "original annotation arrays"],
            limitations="Linear axes, no clustering or jitter. PDF page box only. "
                        "Color and point coordinates are quantized. Aggregation can lose row identity.")


@pytest.mark.parametrize("name", NAMES)
def test_rejected_plot_inputs_leave_no_files(name, tmp_path, record_property):
    import matplotlib

    rejected = {}
    for fault in ("dimension", "selection", "values", "size"):
        step, proof = _source(name)
        forms, params, *_ = _fixture(name, "ordered")
        if fault == "dimension":
            params["feature_dim" if name == "dotplot" else "dim"] = "unknown"
            reason = "not in data form|not present"
        elif fault == "selection":
            if name == "barplot":
                params["top_n"], reason = -1, "top_n"
            elif name == "heatmap":
                params.update(select="label", labels=["unknown"])
                reason = "labels not found"
            else:
                params["groups"], reason = ["invalid"], "groups not found"
        elif fault == "values":
            if name == "barplot":
                forms[0].data[0, 0], reason = -1, "negative"
            elif name == "heatmap":
                forms[0].data[:] = np.nan
                reason = "no finite values"
            else:
                forms[1] = _matrix([[10], [20]], ["001", "other"], "meta", ["batch"], False)
                reason = "only 1 common"
        else:
            params["figure_dpi"], reason = 0, "dimensions and DPI"
        before = [_snapshot(f) for f in forms]
        ctx = _Context(**params)
        ctx.out_dir, ctx.memory = tmp_path, None
        with matplotlib.rc_context(), pytest.raises(ValueError if fault == "size" else StepError, match=reason) as exc:
            step.run(ctx, forms)
        assert not ctx and before == [_snapshot(f) for f in forms]
        assert not any(f.is_file() for f in tmp_path.rglob("*"))
        rejected[fault] = dict(inputs=before, parameters=params, reason=str(exc.value))
    _record(record_property, proof, case="invalid", conclusion="rejected", rejected=rejected)


def test_remainder_rejects_collision_before_writing(tmp_path, record_property):
    forms, params, _, _, _ = _fixture("barplot", "transposed")
    params["other_label"] = "height"
    step, proof = _source("barplot")
    before = [_snapshot(f) for f in forms]
    ctx = _Context(**deepcopy(params))
    ctx.out_dir, ctx.memory = tmp_path, None
    with pytest.raises(StepError, match="other_label conflicts") as exc:
        step.run(ctx, forms)
    assert not ctx and before == [_snapshot(f) for f in forms]
    assert not any(f.is_file() for f in tmp_path.rglob("*"))
    _record(record_property, proof, case="collision", conclusion="rejected", inputs=before,
            parameters=params, rejected=str(exc.value), files={})
