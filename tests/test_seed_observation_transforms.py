"""Legacy numerical units only. Capsule execution follows docs/protocol/capsule-run.md."""

from decimal import Decimal, localcontext
from hashlib import sha256
from importlib import import_module
import inspect
import json
from pathlib import Path
import struct

import pytest


ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "tests/fixtures/observations/bezdekIris.data"
FIELDS = ("sepal_length", "sepal_width", "petal_length", "petal_width")
AXIS_STEPS = ("min_max_scale", "robust_scale", "softmax", "zscore")
STEPS = {
    "min_max_scale": ("MinMaxScaleStep", {"dim": "sample"}),
    "robust_scale": ("RobustScaleStep", {"dim": "sample"}),
    "zscore": ("ZscoreStep", {"dim": "sample"}),
    "winsorize": ("WinsorizeStep", {"lower": 5.0, "upper": 95.0}),
    "rank_transform": ("RankTransformStep", {"method": "average", "normal_score": False}),
    "softmax": ("SoftmaxStep", {"dim": "sample"}),
}


class _Context(dict):
    def __init__(self, params):
        super().__init__()
        self.step_params = params.copy()
        self.metadata = {}


def _column(name, x):
    ordered = sorted(x)
    n = len(x)

    def percentile(p):
        i, rem = divmod((n - 1) * p, 100)
        return (ordered[i] * (100 - rem) + ordered[i + 1] * rem) / 100

    if name == "min_max_scale":
        lo, hi = ordered[0], ordered[-1]
        return [(v - lo) / (hi - lo) for v in x]
    if name == "robust_scale":
        middle, width = percentile(50), percentile(75) - percentile(25)
        return [(v - middle) / width for v in x]
    if name == "zscore":
        mean = sum(x) / n
        std = ((sum(v * v for v in x) - sum(x) ** 2 / n) / (n - 1)).sqrt()
        return [(v - mean) / std for v in x]
    if name == "winsorize":
        lo, hi = percentile(5), percentile(95)
        return [min(hi, max(lo, v)) for v in x]
    if name == "rank_transform":
        return [sum(u < v for u in x) + Decimal(x.count(v) + 1) / 2 for v in x]
    assert name == "softmax"
    weights = [v.exp() for v in x]
    total = sum(weights)
    return [v / total for v in weights]


def _binary32(x):
    return struct.unpack("!f", struct.pack("!f", float(x)))[0]


def _mismatches(actual, target):
    return [[i, j] for i, (row, ref) in enumerate(zip(actual, target, strict=True))
            for j, (v, t) in enumerate(zip(row, ref, strict=True)) if v != _binary32(t)]


@pytest.mark.parametrize("name", STEPS)
@pytest.mark.parametrize("case", ["declared", "transposed_probe"])
def test_seed_observation_transforms(name, case, request):
    transpose = case == "transposed_probe"
    source = ROOT / "library/seed/src/task/step/steps" / (name + ".py")
    cls_name, options = STEPS[name]
    params = dict(sample_dim="sample", feature_dim="feature", output="out", **options)
    version = "1.0.1" if name in AXIS_STEPS else "1.0.0"
    evidence = dict(operator=name, version=version, field=list(FIELDS), case=case, input=DATA.name,
                    scope="legacy_seed_numeric_unit", acceptance=False, biological_validation=False,
                    source=source.relative_to(ROOT).as_posix(), params=params, failure=None, actual=None,
                    tolerance="exact_binary32", value_layout="sample_feature", export_status="unchecked")
    try:
        raw = DATA.read_bytes()
        evidence.update(source_sha256=sha256(source.read_bytes()).hexdigest(), input_sha256=sha256(raw).hexdigest())
        assert evidence["input_sha256"] == "36f668d1cbc29a8c2c1128c5d2f0d400fa04ed4dc62d12246f44ce9360360cc0"
        rows = [s.split(",") for s in raw.decode("ascii").splitlines()]
        assert len(rows) == 150 and all(len(r) == 5 for r in rows)
        labels = {"sample": {f"{i + 1}:{r[4]}": i for i, r in enumerate(rows)},
                  "feature": {v: i for i, v in enumerate(FIELDS)}}
        matrix = [[Decimal(v) for v in r[:4]] for r in rows]
        with localcontext() as ctx:
            ctx.prec = 60
            cols = [_column(name, x) for x in zip(*matrix, strict=True)]
            target = list(zip(*cols, strict=True))
            wrong_axis = [[_binary32(v) for v in _column(name, row)] for row in matrix]
        evidence["reference"] = [[str(t) for t in row] for row in target]
        cls = getattr(import_module("src.task.step.steps." + name), cls_name)
        assert Path(inspect.getfile(cls)).resolve() == source
        assert (cls.definition["id"], cls.definition["version"]) == (name, version)
        import numpy as np
        from src.core import Form

        dims = ["feature", "sample"] if transpose else ["sample", "feature"]
        data = np.asarray(matrix, dtype=np.float64)
        shape = (4, 150) if transpose else (150, 4)
        form = Form(data=data.T if transpose else data, dims=dims.copy(),
                    labels={k: labels[k].copy() for k in dims})
        step, context = cls(), _Context(params)
        step.run(context, [form])
        out, export = context["out"], step.export(context)
        expected = dict(n_samples=150, n_features=4, **options)
        matched = export == expected
        evidence.update(dims=out.dims, shape=list(out.data.shape), labels=out.labels, export=export,
                        expected_export=expected, export_status="matched" if matched else "mismatched")
        assert out.dims == dims and out.labels == labels and out.data.shape == shape
        assert out.data.dtype == np.float32 and np.isfinite(out.data).all()
        actual = (out.data.T if transpose else out.data).tolist()
        errors = _mismatches(actual, target)
        controls = {"row_swap": len(_mismatches([actual[1], actual[0], *actual[2:]], target)),
                    "wrong_axis": len(_mismatches(wrong_axis, target))}
        evidence.update(actual=actual, out_of_tolerance=errors, controls=controls,
                        max_absolute_error=max(abs(v - float(t)) for row, ref in zip(actual, target, strict=True)
                                               for v, t in zip(row, ref, strict=True)))
        assert not errors and all(controls.values())
        assert export == expected
        assert sha256(source.read_bytes()).hexdigest() == evidence["source_sha256"]
    except Exception as error:
        evidence["failure"] = type(error).__name__
        raise
    finally:
        request.node.user_properties.append(("seed_observation", json.dumps(evidence, sort_keys=True, allow_nan=False)))


def _axis_case(name, dims, sample, feature, dim):
    import numpy as np
    from src.core import Form

    cls_name, _ = STEPS[name]
    step = getattr(import_module("src.task.step.steps." + name), cls_name)()
    ctx = _Context(dict(sample_dim=sample, feature_dim=feature, dim=dim, output="out"))
    data = np.arange(15, dtype=np.float64).reshape(3, 5)
    labels = {key: {str(i): i for i in range(n)} for key, n in zip(dims, data.shape, strict=True)}
    return step, ctx, Form(data=data, dims=list(dims), labels=labels)


@pytest.mark.parametrize("name", AXIS_STEPS)
@pytest.mark.parametrize("dims,sample,feature,dim,n_samples,n_features", [
    (("feature", "sample"), "sample", "feature", "feature", 5, 3),
    (("sample", "feature"), "feature", "sample", "sample", 5, 3),
    (("sample", "feature"), "feature", "sample", "feature", 5, 3),
    (("sample", "column"), "sample", "column", "sample", 3, 5),
    (("feature", "row"), "row", "feature", "feature", 5, 3),
])
def test_export_counts_follow_declared_roles(name, dims, sample, feature, dim, n_samples, n_features):
    step, ctx, form = _axis_case(name, dims, sample, feature, dim)
    step.run(ctx, [form])
    out = ctx["out"]
    assert out.dims == list(dims) and out.labels == form.labels and out.data.shape == (3, 5)
    assert step.export(ctx) == dict(dim=dim, n_samples=n_samples, n_features=n_features)


@pytest.mark.parametrize("name", AXIS_STEPS)
@pytest.mark.parametrize("sample,feature", [
    ("sample", "sample"), ("feature", "feature"), ("absent", "feature"), ("sample", "absent"),
])
def test_invalid_export_roles_fail_before_output(name, sample, feature):
    from src.core import StepError

    step, ctx, form = _axis_case(name, ("sample", "feature"), sample, feature, "sample")
    with pytest.raises(StepError):
        step.run(ctx, [form])
    assert "out" not in ctx
