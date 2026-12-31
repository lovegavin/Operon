"""Read original writer files independently as required by docs/protocol/operator.md."""

from copy import deepcopy
from importlib.metadata import version
import json
import math
import os
from pathlib import Path
import re
from statistics import mean, pstdev
from xml.etree import ElementTree as ET

import numpy as np
import pytest

from field_observations import ID, observations
from src.core import StepError
from test_seed_observation_statistics import _Context
from test_source_file_measurements import _sha, _source
from test_source_partition_measurements import _matrix, _snapshot


WRITERS = ("line", "histogram", "scatter")
CASES = ("ordered", "transposed", "missing", "reversed")
VECTOR_ATOL = 2e-6
RASTER_ATOL = 1.5
SCALE = 96 / 72


def _fixture(name, case):
    values = [[6, 5], [1, 2], [2, 1], [3, 4], [4, 3], [8, 7], [5, 1.5], [7, 2.5]]
    ids = ["001", "1", "A3", "D4", "E5", "G6", "B7", "F8"]
    if case == "missing":
        values[0][0] = math.nan
        values[3][1] = math.nan
    if case == "reversed":
        ids.reverse()
        values.reverse()
    f = _matrix(values, ids, "feature", ["time", "height"], case == "transposed")
    suffix = ("svg", "png", "pdf", "svg")[CASES.index(case)]
    params = dict(dim="feature", title="Seasonal observations", filename=name + "." + suffix,
                  figure_width_mm=127, figure_height_mm=101.6, figure_dpi=96)
    if name == "histogram":
        params.update(value_label="height", bins=4 if case == "reversed" else 3, xlabel="Height (mm)", ylabel="Count")
    else:
        params.update(x_label="time", y_label="height", xlabel="Time (h)", ylabel="Height (mm)")
        if name == "line":
            params.update(sort=case != "reversed")
    return f, params, values


def _weather(name):
    _, frame, _, _, details = observations("huairou")
    stride = {"line": 3, "scatter": 8, "histogram": 1}[name]
    rows = frame.iloc[::stride]
    values = [[int(i), float(x)] for i, x in rows["TEMP"].items()]
    ids = rows[ID].tolist()
    _, params, _ = _fixture(name, "ordered")
    params["title"] = "Huairou, March 2013"
    if name == "histogram":
        params.update(value_label="TEMP", bins=7, xlabel="Temperature (deg C)")
    else:
        params.update(x_label="elapsed", y_label="TEMP", xlabel="Elapsed hours", ylabel="Temperature (deg C)")
    form = _matrix(values, ids, "feature", ["elapsed", "TEMP"], False)
    source = dict(details["source"], stride_hours=stride, selection="Zero-based hour and temperature",
                  sample_key=details["key"], selected_ids=ids)
    return form, params, values, source


def _reference(name, p, values):
    if name == "histogram":
        samples = [y for _, y in values if math.isfinite(y)]
        n = p["bins"]
        edges = [min(samples) + k * (max(samples) - min(samples)) / n for k in range(n + 1)]
        bars = [[a, b, sum(a <= y < b or y == b == edges[-1] for y in samples)] for a, b in zip(edges, edges[1:])]
        assert sum(row[2] for row in bars) == len(samples)
        return bars, dict(n_valid=len(samples), value_label=p["value_label"], bins=n, min=min(samples), max=max(samples),
                          mean=mean(samples), std=pstdev(samples))
    points = [[x, y] for x, y in values if math.isfinite(x) and math.isfinite(y)]
    stats = dict(n_points=len(points), x_label=p["x_label"], y_label=p["y_label"])
    if name == "line":
        stats["sorted"] = p["sort"]
    else:
        stats["color_label"] = None
    if name == "scatter" or p.get("sort"):
        points.sort()
    return points, stats


def _axis(svg, axis):
    ticks = []
    for group in svg.findall(".//{*}g"):
        if not group.get("id", "").startswith(axis + "tick_"):
            continue
        text, = group.findall(".//{*}text")
        location, = group.findall(".//{*}use")
        ticks.append([float(text.text.replace("−", "-")), float(location.get(axis))])
    assert len(ticks) >= 3
    (v0, a), (v1, b) = ticks[0], ticks[-1]
    delta = (b - a) / (v1 - v0)
    offset = a - delta * v0
    assert all(abs(delta * v + offset - mark) < VECTOR_ATOL for v, mark in ticks)
    return delta, offset


def _vertices(path):
    assert not path.get("transform")
    pairs = re.findall(r"[ML]\s+([0-9.]+)\s+([0-9.]+)", path.get("d"))
    return [(float(x), float(y)) for x, y in pairs]


def _points(mask):
    from scipy.ndimage import center_of_mass, label

    groups, count = label(mask, np.ones((3, 3)))
    centers = center_of_mass(mask, groups, list(range(1, count + 1)))
    return sorted([[float(col + .5), float(row + .5)] for row, col in centers])


def _readback(path, name, p, expected):
    from PIL import Image

    svg = ET.parse(path.with_suffix(".svg"))
    assert svg.getroot().get("viewBox") == "0 0 360 288"
    text = [t.text for t in svg.findall(".//{*}text")]
    assert all(p[k] in text for k in ("xlabel", "ylabel", "title"))
    assert not set(text).intersection({"001", "A3", "D4", "E5", "G6", "B7", "F8"})
    sx, ox = _axis(svg, "x")
    sy, oy = _axis(svg, "y")
    assert sx > 0 and sy < 0
    with Image.open(path.with_suffix(".png")) as image:
        assert image.size == (480, 384) and image.format == "PNG"
        rgb = np.array(image.convert("RGB"), dtype=np.int16)
    mask = rgb[:, :, 2] - rgb[:, :, 0] > 70
    assert mask.any()
    pdf = path.with_suffix(".pdf").read_bytes()
    assert pdf.startswith(b"%PDF-") and pdf.rstrip().endswith(b"%%EOF")
    box, = re.findall(rb"/MediaBox\s*\[([^\]]+)\]", pdf)
    assert list(map(float, box.split())) == [0, 0, 360, 288]
    shapes = [s for s in svg.findall(".//{*}path") if "#0072b2" in s.get("style", "").lower()]
    pixel_checks = []
    if name == "line":
        path_data, = shapes
        observed = [[(x - ox) / sx, (y - oy) / sy] for x, y in _vertices(path_data)]
        pixel_checks = [(x, y) for x, y in expected]
    elif name == "histogram":
        observed = []
        for shape in shapes:
            (xl, bottom), (xr, base), (right, top), (left, cap) = _vertices(shape)
            assert xl == left and xr == right and top == cap and base == bottom
            assert abs(bottom - oy) < VECTOR_ATOL
            observed.append([(xl - ox) / sx, (xr - ox) / sx, (top - oy) / sy])
        pixel_checks = [((l + r) / 2, count / 2) for l, r, count in expected]
    else:
        assert not shapes and len(svg.findall(".//{*}image")) == 1
        observed = _points(mask)
        expected = [[(sx * x + ox) * SCALE, (sy * y + oy) * SCALE] for x, y in expected]
    for x, y in pixel_checks:
        i, j = int((sy * y + oy) * SCALE), int((sx * x + ox) * SCALE)
        assert mask[i - 2:i + 3, j - 2:j + 3].any()
    assert np.shape(observed) == np.shape(expected)
    delta = np.abs(np.asarray(observed) - np.asarray(expected))
    tol = RASTER_ATOL if name == "scatter" else VECTOR_ATOL
    assert np.max(delta) <= tol
    return dict(observed=observed, expected=expected, axes=dict(x=[sx, ox], y=[sy, oy]), tolerance=tol,
                metric="max_abs_pixels" if name == "scatter" else "max_abs_data_units",
                absolute_error=delta.tolist(), deviation=float(np.max(delta)), png_blue_pixels=int(mask.sum()))


def _record(record_property, proof, **kwargs):
    tools = {k: version(k) for k in ("matplotlib", "numpy", "pillow", "scipy")}
    data = dict(proof, versions=tools, **kwargs)
    data["test_sha256"] = _sha(Path(__file__))
    helper = Path(__file__).resolve().parents[1] / "library/seed" / Path(proof["source"]).parent / "_plot_helpers.py"
    data["plot_helper_sha256"] = _sha(helper)
    record_property("source_plot", json.dumps(data, allow_nan=False, sort_keys=True))


@pytest.mark.parametrize("name", WRITERS)
@pytest.mark.parametrize("case", (*CASES, "weather"))
def test_read_back_original_plot_geometry(name, case, tmp_path, record_property):
    import matplotlib

    folder = tmp_path
    if root := os.getenv("OPERONSI_TEST_PLOT_OUTPUT"):
        folder = Path(root) / (name + "-" + case)
        folder.mkdir()
    step, proof = _source(name)
    if case == "weather":
        f, params, values, source = _weather(name)
    else:
        f, params, values = _fixture(name, case)
        source = None
    before = _snapshot(f)
    expected, stats = _reference(name, params, values)
    ctx = _Context(**deepcopy(params))
    ctx.out_dir, ctx.memory = folder, None
    with matplotlib.rc_context():
        step.run(ctx, [f])
        report = step.export(ctx)
    assert _snapshot(f) == before and not ctx
    path = folder / "figures" / params["filename"]
    assert Path(report["path"]) == path and report["filename"] == path.name and report["kind"] == name
    for key, value in stats.items():
        if isinstance(value, float):
            assert abs(report[key] - value) < 1e-12
        else:
            assert report[key] == value
    files = report["figures"]
    assert files == json.loads(path.with_suffix(".figure.json").read_bytes())
    assert len(files) == 3 and {item["format"] for item in files} == {"svg", "pdf", "png"}
    for item in files:
        assert Path(item["path"]) == path.with_suffix("." + item["format"])
        assert item["filename"] == Path(item["path"]).name and item["title"] == params["title"]
        assert (item["dpi"], item["width_mm"], item["height_mm"]) == (96, 127, 101.6)
    digests = {x.name: _sha(x) for x in path.parent.iterdir()}
    assert set(digests) == {name + "." + suffix for suffix in ["figure.json", "svg", "pdf", "png"]}
    readback = _readback(path, name, params, expected)
    _record(record_property, proof, case=case, conclusion="matched", inputs=[before], parameters=params,
            expected_data=expected, expected_stats=stats, observed_stats={k: report[k] for k in stats},
            reference="Python arithmetic, SVG tick calibration with ElementTree, Pillow PNG and SciPy components",
            limitations="Linear axes and distinct x. Row identity and original precision are lost. PDF page box only.",
            files=digests, provenance=source, lost=["row identifiers", "source precision", "axis annotations"],
            **readback)


@pytest.mark.parametrize("name", WRITERS)
def test_invalid_plot_inputs_produce_no_files(name, tmp_path, record_property):
    import matplotlib

    rejected = {}
    for fault, reason in (("axis", "not present"), ("column", "not in dim"), ("empty", "no finite"),
                          ("size", "dimensions and DPI")):
        step, proof = _source(name)
        f, params, _ = _fixture(name, "ordered")
        if fault == "axis":
            params["dim"] = "other"
        elif fault == "column":
            params["value_label" if name == "histogram" else "x_label"] = "unknown"
        elif fault == "empty":
            f.data[:, 1] = np.nan
        else:
            params["figure_dpi"] = 0
        before = _snapshot(f)
        ctx = _Context(**params)
        ctx.out_dir, ctx.memory = tmp_path, None
        with matplotlib.rc_context(), pytest.raises(ValueError if fault == "size" else StepError, match=reason) as err:
            step.run(ctx, [f])
        assert _snapshot(f) == before and not ctx and not any(p.is_file() for p in tmp_path.rglob("*"))
        rejected[fault] = dict(inputs=[before], parameters=params, reason=str(err.value))
    _record(record_property, proof, case="invalid", conclusion="rejected", rejected=rejected)
