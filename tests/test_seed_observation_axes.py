"""Legacy numeric units only. Capsule execution follows docs/protocol/capsule-run.md."""

from decimal import Decimal, localcontext
from hashlib import sha256
from importlib import import_module
import inspect
import json
from pathlib import Path
from statistics import median

import pytest

from test_seed_observation_transforms import DATA, FIELDS, ROOT, _Context, _mismatches


CLASSES = {"transpose": "TransposeStep", "scale_features": "ScaleFeaturesStep", "impute": "ImputeStep"}
CASES = [("transpose", "swap"), ("scale_features", "population"), ("scale_features", "clip"),
         ("impute", "mean"), ("impute", "median"), ("impute", "empty_column")]
SENTINEL = -999


def _reference(values, case, dims, shape, evidence):
    if case == "swap":
        export = dict(input_dims=dims, output_dims=dims[::-1], input_shape=shape, output_shape=shape[::-1])
        return dict(order=dims[::-1]), values, export

    if case in ("population", "clip"):
        limit = 1 if case == "clip" else None
        target = []
        clipped = 0
        for column in zip(*values, strict=True):
            n = len(column)
            center = sum(column) / n
            std = (sum((v - center) ** 2 for v in column) / n).sqrt()
            scores = [(v - center) / std for v in column]
            if limit:
                clipped += sum(abs(v) > limit for v in scores)
                scores = [min(limit, max(-limit, v)) for v in scores]
            target.append(scores)
        params = dict(dim="sample", max_value=limit)
        export = dict(params, shape=shape, n_missing_in=0, n_values_clipped=clipped)
        return params, list(zip(*target, strict=True)), export

    mask = {(0, 0), (54, 1), (101, 2), (148, 3)}
    if case == "empty_column":
        mask.update((i, 0) for i in range(len(values)))
    evidence.update(mask_sample_feature_0_based=sorted(mask), missing_code=SENTINEL)
    method = "mean" if case == "mean" else "median"
    observed = [[v for i, v in enumerate(col) if (i, j) not in mask]
                for j, col in enumerate(zip(*values, strict=True))]
    pooled = [v for col in observed for v in col]
    fills = [sum(col) / len(col) if method == "mean" else median(col or pooled) for col in observed]
    target = [[fills[j] if (i, j) in mask else v for j, v in enumerate(row)] for i, row in enumerate(values)]
    params = dict(dim="feature", method=method)
    export = dict(params, min_scale=None, fill_value=None, n_total=600, n_missing_before=len(mask), n_imputed=len(mask),
                  per_feature_fill=dict(zip(FIELDS, map(float, fills), strict=True)),
                  all_missing_features=[FIELDS[j] for j, col in enumerate(observed) if not col])
    return params, target, export


def _invoke(cls, form, params):
    step, ctx = cls(), _Context(params)
    step.run(ctx, [form])
    return ctx["out"], step.export(ctx)


@pytest.mark.parametrize("name,case", CASES)
@pytest.mark.parametrize("transposed", [False, True], ids=["declared", "transposed_probe"])
def test_seed_observation_axes(name, case, transposed, request):
    source = ROOT / "library/seed/src/task/step/steps" / (name + ".py")
    dims = ["feature", "sample"] if transposed else ["sample", "feature"]
    shape = [4, 150] if transposed else [150, 4]
    probe = "transposed_probe" if transposed else "declared"
    evidence = dict(operator=name, version="1.0.0", case=f"{case}_{probe}", field=list(FIELDS), input=DATA.name,
                    source=source.relative_to(ROOT).as_posix(), scope="legacy_seed_numeric_unit",
                    input_dims=dims, input_shape=shape, value_layout="sample_feature",
                    tolerance="exact_binary32", export_status="unchecked", failure=None,
                    acceptance=False, biological_validation=False)
    try:
        import numpy as np
        from src.core import Form

        raw = DATA.read_bytes()
        spec = json.loads(DATA.with_name("expected.json").read_bytes())["iris"]
        evidence.update(input_sha256=sha256(raw).hexdigest(), source_sha256=sha256(source.read_bytes()).hexdigest(),
                        doi=spec["doi"], input_units=spec["units"])
        assert evidence["input_sha256"] == spec["sha256"]
        assert spec["sha256"] == "36f668d1cbc29a8c2c1128c5d2f0d400fa04ed4dc62d12246f44ce9360360cc0"
        rows = [line.split(",") for line in raw.decode("ascii").splitlines()]
        assert len(rows) == 150 and spec["fields"] == [*FIELDS, "species"]
        labels = {"sample": {f"{i + 1}:{r[4]}": i for i, r in enumerate(rows)},
                  "feature": {v: i for i, v in enumerate(FIELDS)}}
        evidence["original"] = [r[:4] for r in rows]
        values = [[Decimal(v) for v in row] for row in evidence["original"]]
        with localcontext() as ctx:
            ctx.prec = 60
            params, target, expected = _reference(values, case, dims, shape, evidence)
        params["output"] = "out"
        evidence.update(params=params, expected_export=expected, reference=[[str(v) for v in row] for row in target])
        data = np.asarray(values, dtype=np.float64)
        for i, j in evidence.get("mask_sample_feature_0_based", []):
            data[i, j] = SENTINEL
        form = Form(data=data.T if transposed else data, dims=dims.copy(), labels={k: labels[k].copy() for k in dims},
                    info={"missing_code": SENTINEL})
        cls = getattr(import_module("src.task.step.steps." + name), CLASSES[name])
        assert Path(inspect.getfile(cls)).resolve() == source
        assert (cls.definition["id"], cls.definition["version"]) == (name, "1.0.0")
        out, export = _invoke(cls, form, params)
        order = dims[::-1] if name == "transpose" else dims
        evidence.update(dims=out.dims, shape=list(out.data.shape), labels=out.labels, export=export)
        assert out.dims == order and out.labels == labels
        assert list(out.data.shape) == (shape[::-1] if name == "transpose" else shape)
        assert out.data.dtype == np.float32 and np.isfinite(out.data).all()
        actual = (out.data.T if order[0] == "feature" else out.data).tolist()
        errors = _mismatches(actual, target)
        controls = dict(row_swap=len(_mismatches([actual[1], actual[0], *actual[2:]], target)),
                        reverse_columns=len(_mismatches([row[::-1] for row in actual], target)))
        evidence.update(actual=actual, out_of_tolerance=errors, controls=controls)
        assert not errors and all(controls.values())
        if name == "impute":
            evidence["fill_relative_tolerance"] = 2e-14
            expected = dict(expected, per_feature_fill=pytest.approx(expected["per_feature_fill"], rel=2e-14, abs=0))
        evidence["export_status"] = "matched" if export == expected else "mismatched"
        assert export == expected
        if name == "transpose":
            back, reverse = _invoke(cls, out, dict(order=dims.copy(), output="out"))
            evidence["reverse"] = dict(export=reverse, dims=back.dims, shape=list(back.data.shape), labels=back.labels)
            assert reverse == dict(input_dims=order, output_dims=dims, input_shape=shape[::-1], output_shape=shape)
            assert back.dims == dims and back.labels == labels and list(back.data.shape) == shape
            assert back.data.dtype == np.float32
            restored = (back.data.T if transposed else back.data).tolist()
            evidence["reverse"]["actual"] = restored
            evidence["reverse"]["out_of_tolerance"] = _mismatches(restored, target)
            assert not evidence["reverse"]["out_of_tolerance"]
        assert sha256(source.read_bytes()).hexdigest() == evidence["source_sha256"]
    except Exception as error:
        evidence["failure"] = type(error).__name__
        raise
    finally:
        request.node.user_properties.append(("seed_observation", json.dumps(evidence, sort_keys=True, allow_nan=False)))
