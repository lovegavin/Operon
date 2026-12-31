"""Otsu reference measurements under docs/protocol/operator.md, independent of operator execution."""

from copy import deepcopy
from fractions import Fraction
from hashlib import sha256
from importlib.metadata import version
import json

import numpy as np
import pytest

from operonsi.capsules import interpreter, validation
from operonsi.libraries.manifest import operator_declaration
from runtime_assets import install
from scripts import build_grayscale_library as library
from scripts.check_form_info import check_writes


NAME = "otsu_mask"
CASES = ("unscaled", "tiny", "dark", "transpose", "reverse", "tied", "constant", "single_row",
         "impulse", "rectangle", "negative", "fractional")
ATOL = 0


def fixture(name, case, *, seed=None):
    assert name == NAME
    a = np.tile([0., 1., 7., 9.], (3, 1))
    if case == "tiny":
        a /= 2**40
    if case == "tied":
        a = np.tile([0., 1., 2.], (3, 1))
    if case == "constant":
        a[:] = -2.
    if case == "single_row":
        a = a[:1]
    if case == "impulse":
        a[:] = 0
        a[0, -1] = 1.
    if case in ("rectangle", "missing"):
        pixels = np.array([[0, 1, 1, 0, 0, 1, 0], [0, 1, 0, 1, 0, 0, 0], [0, 0, 0, 1, 1, 0, 0],
                           [1, 1, 0, 0, 0, 0, 1], [1, 0, 1, 0, 1, 1, 1]], dtype=float)
        a = 4 * pixels + np.arange(pixels.size).reshape(pixels.shape) % 5 - 2
    if case == "negative":
        a -= 5
    if case == "fractional":
        a = np.array([[-.75, -.125, .125], [.375, .625, 1.]])
    if seed is not None:
        rng = np.random.default_rng(seed)
        a = rng.integers(-17, 101, size=(5, 7)).astype(float)
        a = np.ldexp(a, [-900, -40, 0, 900][seed % 4])
    rows = ["001", "1", "A,3", "甲", "last"][:len(a)]
    cols = ["p" + str(i) for i in range(a.shape[1])]
    dims = ["sample", "feature"]
    if case == "reverse":
        a, rows, cols = a[::-1, ::-1], rows[::-1], cols[::-1]
    if case == "transpose":
        a, dims = a.T, dims[::-1]
    data = a.tolist()
    if case == "missing":
        data[2][3] = None
    labels = dict(sample={str(i): i for i in range(len(rows))},
                  feature={key: i for i, key in reversed(list(enumerate(cols)))})
    form = dict(dims=dims, data=data, labels=labels, axis_info={"sample": ["sid", "site"], "feature": ["column_id"]},
                info=dict(missing_code=None, sid=rows, site=["lab"]*len(rows), column_id=cols, unrelated="optional",
                          encoders={"sample": {"site": {"lab": 0}}}))
    return {"form": form}, {"foreground": "dark" if case == "dark" else "bright"}


def _reference(a):
    from skimage.filters import threshold_otsu

    levels, counts = np.unique(a, return_counts=True)
    if len(levels) == 1:
        return float(threshold_otsu(a))
    # A positive power-of-two scaling keeps the occupied histogram and avoids over/underflow
    # in the independent reference for the extreme, uniformly scaled test planes.
    _, exponent = np.frexp(abs(a).max())
    normalized = np.ldexp(levels, -exponent)
    split = threshold_otsu(hist=(counts, normalized))
    cutoff = float(levels[np.flatnonzero(normalized == split).item()])
    pixels = sorted(map(Fraction, a.ravel().tolist()))

    def loss(part):
        return sum(v*v for v in part) - sum(part)**2 / len(part)

    # Independent second check using exact within-class residual sums of squares.
    _, exact = min((loss(pixels[:j])+loss(pixels[j:]), pixels[j-1]) for j in range(1, len(pixels))
                   if pixels[j-1] < pixels[j])
    assert cutoff == float(exact)
    return cutoff


def verify(name, case, inputs, params, result):
    assert name == NAME
    form = inputs["form"]
    a = np.asarray(form["data"], dtype=float)
    level = _reference(a)
    constant = bool(np.all(a == a.flat[0]))
    selected = (a > level) if params["foreground"] == "bright" else (a <= level)
    if constant:
        selected[:] = False
    count = int(np.count_nonzero(selected))
    log = dict(foreground=params["foreground"], threshold=level, pixels=a.size, foreground_pixels=count,
               foreground_fraction=float(selected.mean()), constant=constant)
    info = {key: form["info"][key] for fields in form["axis_info"].values() for key in fields}
    info.update(missing_code=None, transform="grayscale.otsu_mask")
    if "encoders" in form["info"]:
        info["encoders"] = form["info"]["encoders"]
    output = dict(form, data=selected.astype(int).tolist(), info=info)
    reference = dict(form=output, summary=log)
    assert validation.canonical(result) == validation.canonical(reference), (name, case, result, reference)
    check_writes(result["form"], inherited=form["info"].keys() - {"missing_code"})

    def values(reply):
        return [reply["form"]["data"], [reply["summary"][k] for k in
                ("threshold", "pixels", "foreground_pixels", "foreground_fraction")]]

    expected, observed = values(reference), values(result)
    return dict(input=dict(source="Synthetic two-dimensional intensities, " + case, form=form, log=log,
                           output_labels=output["labels"], output_axes=output["axis_info"], output_info=info,
                           summary_fields=["threshold", "pixels", "foreground_pixels", "foreground_fraction"]),
                parameters=params, expected=expected, observed=observed, metric="exact", tolerance=ATOL,
                deviation=int(expected != observed), conclusion="pass",
                reference=dict(implementation="skimage.filters.threshold_otsu, occupied histogram scaled by a "
                               "power of two (direct image for constants), exact rational within-class SSE check "
                               "for nonconstant planes", version="scikit-image " + version("scikit-image")
                               + ", numpy " + version("numpy")),
                scope="One complete finite grayscale matrix. Compare every mask pixel, cutoff, counts, fraction, "
                      "foreground convention, axes, labels, annotations and retained encoders. First maximum wins.",
                limitations="Small synthetic planes. No missing pixels, file decoding, multichannel images, spatial "
                            "calibration or assessment of segmentation quality on real images. A constant plane "
                            "is assigned to background.")


def measurement(name, source, run):
    cases = []
    for case in CASES:
        inputs, params = fixture(name, case)
        before = deepcopy((inputs, params))
        result = run(inputs, params)
        assert (inputs, params) == before
        cases.append(verify(name, case, inputs, params, result))
    assert cases[0]["observed"][0] == cases[1]["observed"][0] == [[0, 0, 1, 1]] * 3
    assert cases[1]["observed"][1] == [2**-40, 12, 6, .5]
    assert cases[5]["observed"][1] == [0., 9, 6, 6/9]
    return dict(source_sha256=sha256(source).hexdigest(), cases=cases)


def invalid_inputs(name, run):
    rejected = {}

    def reject(label, message, change, case="unscaled"):
        inputs, params = fixture(name, case)
        f = inputs["form"]
        change(f, f["info"], f["data"], params)
        with pytest.raises(ValueError, match=message) as exc:
            run(inputs, params)
        rejected[label] = str(exc.value)

    reject("missing", "Missing grayscale pixel", lambda *args: None, "missing")
    reject("shape", "rectangular", lambda f, i, d, p: d[1].pop())
    reject("empty", "rectangular", lambda f, i, d, p: d.clear())
    reject("dimension", "axes", lambda f, i, d, p: f.update(dims=["sample", "sample"]))
    reject("label_position", "labels", lambda f, i, d, p: f["labels"]["feature"].update(p1=0))
    reject("empty_label", "labels", lambda f, i, d, p: f["labels"]["sample"].update({"": 0}))
    reject("bad_axis", "annotation", lambda f, i, d, p: i["sid"].pop())
    reject("duplicate_binding", "annotation", lambda f, i, d, p: f["axis_info"]["sample"].append("sid"))
    reject("no_marker", "missing_code", lambda f, i, d, p: i.pop("missing_code"))
    reject("marker", "missing_code", lambda f, i, d, p: i.update(missing_code=-1))
    reject("encoded_pixels", "annotation encoders", lambda f, i, d, p: i["encoders"].update(feature={"p0": {}}))
    reject("unknown_encoding", "annotation encoders", lambda f, i, d, p: i["encoders"]["sample"].update(k={}))
    reject("encoder_dimension", "encoder dimensions", lambda f, i, d, p: i["encoders"].update(k={}))
    reject("encoded_label", "annotation encoders", lambda f, i, d, p:
           f["labels"]["sample"].update(site=f["labels"]["sample"].pop("0")))
    reject("boolean", "finite pixels", lambda f, i, d, p: d[1].__setitem__(1, True))
    reject("integer", "finite pixels", lambda f, i, d, p: d[0].__setitem__(0, 2**53))
    reject("string", "finite pixels", lambda f, i, d, p: d[2].__setitem__(1, "3"))
    reject("foreground", "bright or dark", lambda f, i, d, p: p.update(foreground="unknown"))
    reject("undeclared", "bright or dark", lambda f, i, d, p: p.update(threshold=1))
    reject("no_parameter", "bright or dark", lambda f, i, d, p: p.clear())
    for key in ("representation", "transform", "method", "normal_score", "lower", "upper", "alphabet", "ploidy"):
        reject(key, "Conflicting", lambda f, i, d, p: i.update({key: "unknown"}))
    return rejected


@pytest.fixture
def isolated(tmp_path):
    stage, data = tmp_path / "stage", tmp_path / "data"
    stage.mkdir()
    data.mkdir()
    meta = operator_declaration(library.declaration(NAME, stage), library.LIBRARY)
    source = (stage / NAME / "operator.py").read_bytes()
    assert source == library.source(NAME)
    pair = meta, source.decode()
    interpreter.check_trusted({("operonsi-grayscale", "1.0.0", "grayscale.otsu_mask"): pair})
    receipt = install(data)
    assert meta["environment"] == [meta["python_runtime"]["asset"]] and len(meta["assets"]) == 1
    assert meta["assets"][0]["selector"]["sha256"] == receipt["sha256"]
    env = interpreter._prepare(tmp_path / "cache", meta, data)
    assert tuple(interpreter._verify_environment(env, meta, pair[1], 30)) == (3, 12, 16)
    return meta, source, lambda inputs, params: interpreter._run(env, pair, inputs, params)


def test_otsu_reference(isolated, record_property):
    pytest.importorskip("skimage.filters")
    meta, source, run = isolated
    check = measurement(NAME, source, run)
    saved = json.loads((library.SOURCES / (NAME + ".validation.json")).read_bytes())
    assert check["source_sha256"] == saved["source_sha256"]
    for old, new in zip(saved["cases"], check["cases"], strict=True):
        validation._case(new, meta)
        assert validation.canonical(dict(old, reference=new["reference"])) == validation.canonical(new)
        assert old["reference"]["implementation"] == new["reference"]["implementation"]
    record_property("grayscale", validation.canonical(check).decode())


def test_otsu_rejects_invalid_inputs(isolated, record_property):
    _, _, run = isolated
    record_property("grayscale_rejections", json.dumps(invalid_inputs(NAME, run), sort_keys=True))


def test_otsu_scales_and_orientations(isolated, record_property):
    pytest.importorskip("skimage.filters")
    _, source, run = isolated
    checks = []
    for seed in range(1720, 1744):
        case = ("dark", "reverse", "transpose", "unscaled")[seed // 4 % 4]
        inputs, params = fixture(NAME, case, seed=seed)
        result = run(inputs, params)
        checks.append(verify(NAME, f"{case} seed {seed}", inputs, params, result))
    record_property("grayscale_additional", validation.canonical(dict(
        source_sha256=sha256(source).hexdigest(), cases=checks, acceptance=False)).decode())
