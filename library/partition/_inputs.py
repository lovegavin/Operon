"""Partition inputs and correspondence under docs/protocol/{operator,form-info}.md."""

from collections import Counter
from math import fsum, log, sqrt

INPUTS = {"left": "form", "right": "form"}
OUTPUTS = {"form": "form", "summary": "json"}
PARAMETERS = {"sample_key": {"type": "string", "required": True}}
_RESERVED = {"missing_code", "encoders", "representation", "transform", "method", "normal_score",
             "lower", "upper", "ploidy", "alphabet"}


def _text(value):
    return isinstance(value, str) and bool(value.strip())


def _integer(x):
    return type(x) in (int, float) and -(2**53) < x < 2**53 and int(x) == x


def _partition(form, key):
    if (not isinstance(form, dict) or form.keys() != {"dims", "labels", "data", "info", "axis_info"}
            or form["dims"] != ["sample", "feature"]):
        raise ValueError("Expected a sample by feature Form")
    rows, labels, axes, info = (form[k] for k in ("data", "labels", "axis_info", "info"))
    if (not isinstance(rows, list) or len(rows) < 2 or
            any(not isinstance(r, list) or len(r) != 1 or not _integer(r[0]) for r in rows)):
        raise ValueError("Expected one complete integer label column with at least two samples")
    if (not isinstance(labels, dict) or labels.keys() != {"sample", "feature"}
            or not isinstance(axes, dict) or not axes.keys() <= labels.keys()
            or not isinstance(info, dict) or info.get("missing_code", False) is not None):
        raise ValueError("Invalid axes or missing marker")
    if info.keys() & (_RESERVED - {"missing_code", "encoders"}):
        raise ValueError("Expected untransformed class labels without conflicting value properties")
    bound = set()
    for dim, size in (("sample", len(rows)), ("feature", 1)):
        index, fields = labels[dim], axes.get(dim, [])
        if (not isinstance(index, dict) or len(index) != size or not isinstance(fields, list)
                or any(not _text(k) or type(i) is not int for k, i in index.items())
                or set(index.values()) != set(range(size))):
            raise ValueError(f"Invalid {dim} positions")
        for name in fields:
            if (not _text(name) or name in bound or name in _RESERVED or not isinstance(info.get(name), list)
                    or len(info[name]) != size or any(isinstance(v, (dict, list)) for v in info[name])):
                raise ValueError("Invalid axis annotation")
            bound.add(name)
    if key not in axes.get("sample", []):
        raise ValueError("Bind the ID column to samples")
    ids = info[key]
    if not all(map(_text, ids)) or len(set(ids)) != len(ids):
        raise ValueError("Expected unique nonempty text IDs")
    codes = [int(r[0]) for r in rows]
    if len(set(codes)) < 2:
        raise ValueError("Each partition must have at least two classes")
    encoders = info.get("encoders", {})
    if (not isinstance(encoders, dict) or not encoders.keys() <= labels.keys()
            or any(not isinstance(mapping, dict) or not mapping.keys() <= labels[dim].keys() | set(axes.get(dim, []))
                   for dim, mapping in encoders.items())):
        raise ValueError("Invalid encoder targets")
    feature, = labels["feature"]
    if feature in encoders.get("feature", {}):
        mapping = encoders["feature"][feature]
        if (not isinstance(mapping, dict) or not all(map(_text, mapping))
                or not all(map(_integer, mapping.values())) or len(set(mapping.values())) != len(mapping)
                or not set(codes) <= set(mapping.values())):
            raise ValueError("Label encoding must cover each class unambiguously")
    return dict(zip(ids, codes, strict=True))


def run(inputs, params):
    if (not isinstance(inputs, dict) or inputs.keys() != INPUTS.keys()
            or not isinstance(params, dict) or params.keys() != PARAMETERS.keys() or not _text(params["sample_key"])):
        raise ValueError("Select both partitions and a sample ID column")
    a, b = (_partition(inputs[k], params["sample_key"]) for k in ("left", "right"))
    if a.keys() != b.keys():
        raise ValueError("Both partitions must contain exactly the same sample IDs")
    left, right = Counter(a.values()), Counter(b.values())
    cells = Counter((v, b[k]) for k, v in a.items())
    values = calculate(len(a), left, right, cells)
    result = dict(dims=["sample", "feature"], data=[list(values.values())],
                  labels={"sample": {"comparison": 0}, "feature": {k: i for i, k in enumerate(values)}},
                  axis_info={}, info={"missing_code": None})
    summary = dict(samples=len(a), left_classes=len(left), right_classes=len(right),
                   right_reordered=list(a) != list(b))
    return {"form": result, "summary": summary}
