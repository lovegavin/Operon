"""Check reviewed encoder handling against the operators, per docs/protocol/form-info.md."""

from copy import deepcopy
import runpy

import pytest

from operonsi.form_info_help import usage
from scripts import build_official_library as seed, build_spatial_library as spatial


PARAMS = {
    "missing": {"dim": "sample", "threshold": 0},
    "impute": {"dim": "feature", "method": "mean"},
    "normalize": {"target": 100},
    "smooth": {"rounds": 1},
}


@pytest.fixture(params=[*PARAMS, "log_transform", "min_max_scale", "rank_transform", "robust_scale",
                        "scale_features", "softmax", "winsorize", "zscore"])
def operator(request):
    name = request.param
    library = spatial if name in ("normalize", "smooth") else seed
    prefix = "spatial." if library is spatial else "operonsi-seed."
    binding = (library.LIBRARY["name"], library.LIBRARY["version"], prefix + name)
    run = runpy.run_path(str(library.SOURCES / (name + ".py")))["run"]

    def apply(**extra):
        info = dict(missing_code=None, spot=["A", "B", "C"], row=[0, 0, 0], col=[0, 2, 4],
                    total=[10, 20, 30], unit=["u", "v"], **extra)
        form = dict(dims=["sample", "feature"], data=[[1, 2], [4, 6], [9, 7]],
                    labels={"sample": {"s0": 0, "s1": 1, "s2": 2}, "feature": {"a": 0, "b": 1}},
                    info=info, axis_info={"sample": ["spot", "row", "col", "total"], "feature": ["unit"]})
        inputs = {"form": form}
        if name == "normalize":
            info["representation"] = "counts"
        if name == "missing":
            form["data"][1][0] = None
        if name == "smooth":
            neighbors = runpy.run_path(str(spatial.SOURCES / "neighbors.py"))["run"]
            inputs["graph"] = neighbors({"form": form}, {})["graph"]
        before = deepcopy(inputs)
        result = run(inputs, PARAMS.get(name, {}))["form"]
        assert inputs == before
        return result

    return name, binding, apply


def test_encoders_are_checked_but_optional(operator):
    _, binding, apply = operator
    assert "encoders" not in apply()["info"]
    actions = usage(binding)
    assert {action for action, fields in actions.items() if "encoders" in fields} == {"depends", "updates", "removes"}


@pytest.mark.parametrize("bad", [None, [], {"feature": []}])
def test_invalid_encoder_mapping_is_rejected(operator, bad):
    _, _, apply = operator
    with pytest.raises(ValueError, match="encoders"):
        apply(encoders=bad)


def test_encoders_follow_surviving_targets_on_each_axis(operator):
    name, _, apply = operator
    sample = {"spot": {"A": 1, "B": 2, "C": 3}}
    feature = {"unit": {"u": 1, "v": 2}}
    result = apply(encoders={"sample": {**sample, "s0": {}, "s1": {}}, "feature": {**feature, "a": {}}})
    keep = [0, 2] if name == "missing" else [0, 1, 2]
    assert result["labels"]["sample"] == {f"s{i}": j for j, i in enumerate(keep)}
    assert result["axis_info"] == {"sample": ["spot", "row", "col", "total"], "feature": ["unit"]}
    assert result["info"]["spot"] == (["A", "C"] if name == "missing" else ["A", "B", "C"])
    assert result["info"]["total"] == ([10, 30] if name == "missing" else [10, 20, 30])
    assert result["info"]["unit"] == ["u", "v"]
    if name == "missing":
        sample["s0"] = {}
        feature["a"] = {}
    assert result["info"]["encoders"] == {"sample": sample, "feature": feature}
    assert "encoders" not in apply(encoders={"sample": {"s1": {}}})["info"]
