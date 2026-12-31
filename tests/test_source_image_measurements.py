"""Synthetic grayscale comparisons of archived source, separate from docs/protocol/operator.md evidence."""

from copy import deepcopy
from fractions import Fraction
from importlib.metadata import version
import json
from pathlib import Path

import numpy as np
import pytest

from scripts.build_official_library import SEED
from src.core import Form, StepError, ValidationError
from test_seed_observation_statistics import _Context
from test_source_file_measurements import _sha, _source
from test_source_partition_measurements import _snapshot
from test_source_regression_diagnostics import isolated_runtime


BLOB, BLUR, EQUALIZE, OTSU, SOBEL = (
    "image_connected_components", "image_gaussian_blur", "image_histogram_equalization",
    "image_otsu_threshold", "image_sobel_gradient")
METHODS = (BLOB, BLUR, EQUALIZE, OTSU, SOBEL)
CASES = ("rectangle", "transpose", "reverse", "missing", "constant", "single_row", "diagonal", "impulse")
ADDITIONAL = [(BLOB, "filtered"), (BLOB, "empty"), (BLUR, "identity"), (BLUR, "wide"),
              (OTSU, "tiny"), (OTSU, "unscaled"), (OTSU, "tied"), (EQUALIZE, "bin_edges")]
REFERENCES = {
    BLOB: "scipy.ndimage.label, find_objects, center_of_mass and sum_labels, four connected neighbors",
    BLUR: "scipy.ndimage.gaussian_filter with reflect padding and explicit radius",
    EQUALIZE: "scipy.stats.binned_statistic with 256 equal bins and scipy.stats.ecdf of bin IDs",
    OTSU: "Exact rational minimum pooled within-group sum of squares across occupied levels, "
          "independently checked with scipy.ndimage.variance on rescaled levels",
    SOBEL: "scipy.ndimage.sobel on both axes, full interior windows only, zero outside the interior",
}
LIMITS = {BLOB: 1e-12, BLUR: 5.0001e-10, EQUALIZE: 1e-14, OTSU: 1e-12, SOBEL: 1e-12}


def _labels(names):
    return {s: i for i, s in reversed(list(enumerate(names)))}


def _fixture(name, case):
    image = np.array([[0, 1, 1, 0, 0, 1, 0], [0, 1, 0, 1, 0, 0, 0], [0, 0, 0, 1, 1, 0, 0],
                      [1, 1, 0, 0, 0, 0, 1], [1, 0, 1, 0, 1, 1, 1]], dtype=float)
    if name != BLOB:
        image = 4 * image + np.arange(image.size).reshape(image.shape) % 5 - 2
    if case in ("empty", "impulse"):
        image[:] = 0
        if case == "impulse":
            image[0, -1] = 1
    if case == "constant":
        image[:] = 2
    if case == "diagonal":
        image = np.eye(6)
    if case == "single_row":
        image = image[:1, :]
    if case == "missing":
        image[2, 3] = np.nan
    if case == "bin_edges":
        image = np.array([[0., 1, 1.25, 2, 2.5], [0, 255, 255.5, 256, 128]])
    if case in ("unscaled", "tiny", "tied"):
        image = np.tile([0., 1, 2] if case == "tied" else [0., 1, 7, 9], (3, 1))
        if case == "tiny":
            image /= 2**40
    ids = ["001", "1", "A,3", "甲", "last", "6"][:len(image)]
    fields = [f"p{x}" for x in range(image.shape[1])]
    dims = ["row", "field"]
    if case == "reverse":
        image, ids, fields = image[::-1, ::-1], ids[::-1], fields[::-1]
    if case == "transpose":
        image, dims = image.T, dims[::-1]
    form = Form(image.copy(), dims, {"row": _labels(ids), "field": _labels(fields)},
                info={"missing_code": np.nan, "original_id": ids}, axis_info={"row": ["original_id"]})
    p = dict(output="observed", row_dim="row", field_dim="field")
    if name == BLUR:
        p.update(sigma={"wide": 3., "identity": 0.}.get(case, .875), truncate=2.)
    elif name == BLOB:
        p["min_area"] = 3 if case == "filtered" else 1
    return form, p


def _otsu(a):
    from scipy import ndimage

    exact = [Fraction(float(v)) for v in a.flat]
    levels = sorted(set(exact))
    if len(levels) == 1:
        return [float(levels[0]), 0., 0.]
    n = len(exact)
    scaled = (a - a.min()) / np.ptp(a)

    def ss(xs):
        return sum(v*v for v in xs) - sum(xs)**2 / len(xs)

    candidates = []
    for lo, hi in zip(levels, levels[1:]):
        left = [x for x in exact if x <= lo]
        right = [x for x in exact if x >= hi]
        loss = ss(left) + ss(right)
        sizes = [len(left), len(right)]
        grouped = ndimage.variance(scaled, labels=(a > float(lo)).astype(int), index=[0, 1])
        control = float(loss / (levels[-1] - levels[0])**2)
        assert abs(float(np.dot(sizes, grouped)) - control) < 1e-12
        candidates.append((loss, (lo + hi) / 2, Fraction(len(right), n)))
    loss, cutoff, fraction = min(candidates)
    return [float(cutoff), float((ss(exact) - loss) / n), float(fraction)]


def _reference(name, f, p):
    from scipy import ndimage, stats

    a = f.data
    labels, dims = deepcopy(f.labels), list(f.dims)
    if name == BLOB:
        mask = (a if f.dims[0] == p["row_dim"] else a.T) > .5
        ids, n = ndimage.label(mask)
        rows = []
        for index, (ys, xs) in enumerate(ndimage.find_objects(ids), 1):
            area = int(ndimage.sum_labels(mask, ids, index))
            if area >= p["min_area"]:
                rows.append([index, area, *ndimage.center_of_mass(mask, ids, index),
                             ys.start, xs.start, ys.stop - 1, xs.stop - 1])
        assert n >= len(rows)
        # The archived representation uses a single c0 sentinel in an empty table.
        values = np.asarray(rows or [[0] * 8], dtype=float)
        dims = ["component", "statistic"]
        labels = dict(component=_labels([f"c{int(r[0])}" for r in values]),
                      statistic=_labels(["label", "area", "centroid_y", "centroid_x",
                                         "bbox_y0", "bbox_x0", "bbox_y1", "bbox_x1"]))
    elif name == BLUR:
        sigma = p["sigma"]
        radius = max(1, int(p["truncate"] * sigma + .5))
        values = ndimage.gaussian_filter(a, sigma=sigma, radius=radius, mode="reflect")
    elif name == SOBEL:
        values = np.hypot(ndimage.sobel(a, axis=0), ndimage.sobel(a, axis=1))
        values[ndimage.maximum_filter(np.isnan(a), size=3)] = np.nan
        values[[0, -1], :] = 0.
        values[:, [0, -1]] = 0.
    elif name == EQUALIZE:
        if np.ptp(a) == 0:
            values = np.ones_like(a)
        else:
            bins = stats.binned_statistic(a.ravel(), None, statistic="count", bins=256).binnumber
            values = stats.ecdf(bins).cdf.evaluate(bins).reshape(a.shape)
    else:
        assert name == OTSU
        values = np.array([_otsu(a)])
        dims = ["entry", "statistic"]
        labels = dict(entry={"otsu": 0}, statistic=_labels(["threshold", "between_class_variance", "foreground_fraction"]))
    info, axes = dict(missing_code=np.nan), {}
    if name not in (BLOB, OTSU):
        info["original_id"] = f.info["original_id"]
        axes = f.axis_info
    return _snapshot(Form(values, dims, labels, info=info, axis_info=axes))


def _measure(name, expected, observed):
    assert {k: v for k, v in observed.items() if k != "data"} == {k: v for k, v in expected.items() if k != "data"}
    left, right = (np.asarray(item["data"], dtype=float) for item in (expected, observed))
    assert left.shape == right.shape and np.array_equal(np.isnan(left), np.isnan(right))
    if name == BLOB:
        assert np.array_equal(left[:, [0, 1, 4, 5, 6, 7]], right[:, [0, 1, 4, 5, 6, 7]])
    errors = []
    for pos, ref in np.ndenumerate(left):
        if not np.isnan(ref):
            value = right[pos]
            absolute = float(abs(ref - value))
            errors.append(dict(index=pos, absolute=absolute, relative=float(absolute / abs(ref)) if ref else None))
    return dict(values=errors, max_abs=max((v["absolute"] for v in errors), default=None),
                max_relative_nonzero_reference=max((v["relative"] for v in errors if v["relative"] is not None),
                                                   default=None))


@pytest.mark.parametrize(("name", "case"), [(n, c) for n in METHODS for c in CASES] + ADDITIONAL)
def test_historical_grayscale(name, case, isolated_runtime, record_property):
    step, proof = _source(name)
    f, params = _fixture(name, case)
    folder = (SEED / proof["source"]).parent
    helper = "_b84_common.py"
    proof.update(case=case, parameters=deepcopy(params), input=_snapshot(f), test_sha256=_sha(Path(__file__)),
                 provenance="Synthetic two-dimensional intensity arrays, no external inputs",
                 helper_sha256={h: _sha(folder / h) for h in (helper, "_observed_values.py")}, python=isolated_runtime["python"],
                 runtime_sha256=isolated_runtime["asset_sha256"], wheels=isolated_runtime["wheels"],
                 reference=REFERENCES[name], versions={k: version(k) for k in ("numpy", "scipy")},
                 limitations="Archived source only. Summary tables drop pixel annotations, images keep them. "
                             "Component coordinates follow row_dim and field_dim. Empty components use a c0 sentinel. "
                             "No protocol credit or claim for other ranges or image formats.")
    ctx = _Context(**params)
    if case == "missing" and name == OTSU:
        with pytest.raises(StepError, match="finite image") as err:
            step.run(ctx, [f])
        assert not ctx
        proof.update(conclusion="rejected", expected="Reject nonfinite histogram input", observed=str(err.value))
    elif case == "missing" and name == EQUALIZE:
        with pytest.raises(ValueError) as err:
            step.run(ctx, [f])
        assert not ctx
        proof.update(conclusion="rejected", expected="Reject nonfinite histogram input", observed=str(err.value))
    else:
        expected = _reference(name, f, params)
        step.run(ctx, [f])
        assert list(ctx) == ["observed"]
        actual = _snapshot(ctx["observed"])
        errors = _measure(name, expected, actual)
        proof.update(expected=expected, observed=actual, errors=errors, tolerance=LIMITS[name],
                     metric="maximum absolute deviation with exact labels, counts and nulls")
        passed = errors["max_abs"] <= LIMITS[name]
        if name == OTSU:
            mask_a, mask_b = [f.data > item["data"][0][0] for item in (expected, actual)]
            proof["membership_changes"] = int(np.count_nonzero(mask_a != mask_b))
            passed = passed and not proof["membership_changes"]
        proof.update(conclusion="pass" if passed else "discrepancy")
        if case == "tiny":
            # A positive rescaling preserves the minimizing split.
            baseline, _ = _fixture(OTSU, "unscaled")
            assert np.array_equal(f.data * 2**40, baseline.data)
            before = _otsu(baseline.data)
            assert before == [4., 14.0625, .5]
            assert expected["data"] == [[before[0] / 2**40, before[1] / 2**80, before[2]]]
            assert proof["membership_changes"] == 0 and passed
            assert actual["data"] == expected["data"]
            proof.update(baseline=before, scale=2**-40,
                         expected_mask=mask_a.tolist(), observed_mask=mask_b.tolist())
    assert ctx.step_params == proof["parameters"] and _snapshot(f) == proof["input"]
    record_property("source_image", json.dumps(proof, ensure_ascii=False, allow_nan=False, sort_keys=True))
    assert proof["conclusion"] != "discrepancy", (name, case, proof.get("errors"))


@pytest.mark.parametrize("name,fault", [
    *((name, fault) for name in METHODS for fault in ("axis", "repeat", "positions", "infinite", "annotation")),
    (BLOB, "area"), (BLUR, "negative_sigma"), (BLUR, "zero_truncate"), (BLUR, "boolean")])
def test_image_preconditions(name, fault, isolated_runtime, record_property):
    f, p = _fixture(name, "rectangle")
    step, proof = _source(name)
    proof.update(input=_snapshot(f), case=fault, test_sha256=_sha(Path(__file__)),
                 helper_sha256={h: _sha((SEED/proof["source"]).parent/h)
                                for h in ("_b84_common.py", "_observed_values.py")},
                 environment=isolated_runtime, limitations="Synthetic 5 by 7 intensity rectangle.")
    if fault == "axis":
        p["row_dim"] = "absent"
    if fault == "repeat":
        p["field_dim"] = p["row_dim"]
    if fault == "positions":
        f.labels["row"]["extra"] = 0
    if fault == "infinite":
        f.data[0, 1] = np.inf
    if fault == "annotation":
        f.info["original_id"].pop()
    if fault == "area":
        p["min_area"] = 1.25
    if fault in ("negative_sigma", "boolean"):
        p["sigma"] = -1 if fault == "negative_sigma" else True
    if fault == "zero_truncate":
        p["truncate"] = 0
    ctx = _Context(**p)
    with pytest.raises((StepError, ValidationError), match="axes|multiple labels|length|finite|min_area|sigma|truncate") as err:
        step.run(ctx, [f])
    assert not ctx
    proof.update(parameters=p, rejected=dict(mutation=fault, message=str(err.value)), conclusion="rejected")
    record_property("source_image", json.dumps(proof, ensure_ascii=False, sort_keys=True, allow_nan=False))
