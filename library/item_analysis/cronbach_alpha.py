"""Scale reliability on complete selected rows under docs/protocol/form-info.md."""

from decimal import Decimal, localcontext
from fractions import Fraction
import json
import math

INPUTS = {"form": "form"}
OUTPUTS = {"form": "form", "summary": "json"}
PARAMETERS = {
    "sample_dim": {"type": "string", "required": False},
    "feature_dim": {"type": "string", "required": False},
    "items": {"type": "string", "required": False},
}
_GLOBAL = {"missing_code", "representation", "transform", "encoders", "method",
           "normal_score", "lower", "upper", "ploidy", "alphabet"}


def _name(x):
    return type(x) is str and x.strip() and "\0" not in x


def _labels(form, sizes):
    labels, info, axes = form["labels"], form["info"], form["axis_info"]
    if (not isinstance(labels, dict) or labels.keys() != sizes.keys()
            or not isinstance(axes, dict) or not axes.keys() <= sizes.keys()
            or not isinstance(info, dict) or info.get("missing_code", False) is not None):
        raise ValueError("Expected labeled axes and a null missing marker")
    enc = info.get("encoders", {})
    if not isinstance(enc, dict) or not enc.keys() <= sizes.keys():
        raise ValueError("Invalid encoder axes")
    if "representation" in info and not _name(info["representation"]):
        raise ValueError("Invalid value representation")
    transform = info.get("transform")
    if "transform" in info and not _name(transform):
        raise ValueError("Invalid transformation")
    if transform == "rank":
        if (info.get("method") not in ("min", "max", "average", "dense", "ordinal")
                or type(info.get("normal_score")) is not bool):
            raise ValueError("Incomplete rank metadata")
    elif info.keys() & {"method", "normal_score"}:
        raise ValueError("Unexpected rank properties")
    if transform == "winsorize":
        low, high = info.get("lower"), info.get("upper")
        if type(low) not in (int, float) or type(high) not in (int, float) or not 0 <= low < high <= 100:
            raise ValueError("Invalid winsorization percentiles")
    elif info.keys() & {"lower", "upper"}:
        raise ValueError("Unexpected winsorization properties")
    ordered, bound = {}, set()
    for dim, n in sizes.items():
        pos = labels[dim]
        if (not isinstance(pos, dict) or len(pos) != n
                or any(not _name(k) or type(i) is not int for k, i in pos.items())
                or set(pos.values()) != set(range(n))):
            raise ValueError("Each item and subject needs one distinct label")
        ordered[dim] = sorted(pos, key=pos.get)
        keys = axes.get(dim, [])
        if not isinstance(keys, list):
            raise ValueError("Missing axis annotation names")
        for key in keys:
            if (not _name(key) or key in bound or key in _GLOBAL or not isinstance(info.get(key), list)
                    or len(info[key]) != n or any(isinstance(v, (list, dict)) for v in info[key])):
                raise ValueError("Misaligned, conflicting or missing annotation")
            bound.add(key)
        targets = enc.get(dim, {})
        if (not isinstance(targets, dict) or not targets.keys() <= set(keys)
                or targets.keys() & pos.keys()):
            raise ValueError("Use numeric scores without item or subject coding")
        for codec in targets.values():
            if (not isinstance(codec, dict) or not codec
                    or any(not _name(k) or type(i) is not int for k, i in codec.items())
                    or len(set(codec.values())) != len(codec)):
                raise ValueError("Invalid encoding of annotations")
    return ordered


def _select(form, params):
    if not isinstance(form, dict) or form.keys() != {"dims", "labels", "data", "axis_info", "info"}:
        raise ValueError("Expected a complete numeric Form")
    dim, axis = params.get("sample_dim", "sample"), params.get("feature_dim", "item")
    dims, rows = form["dims"], form["data"]
    if not _name(dim) or not _name(axis) or dim == axis or dims not in ([dim, axis], [axis, dim]):
        raise ValueError("Select distinct subject and item axes")
    if (not isinstance(rows, list) or not rows or not isinstance(rows[0], list) or not rows[0]
            or any(not isinstance(r, list) or len(r) != len(rows[0]) for r in rows)):
        raise ValueError("Expected a rectangular score matrix")
    ordered = _labels(form, {dims[0]: len(rows), dims[1]: len(rows[0])})
    raw = params.get("items", "[]")
    if not isinstance(raw, str):
        raise ValueError("Use a JSON array string for items")
    try:
        items = json.loads(raw)
    except (ValueError, RecursionError) as error:
        raise ValueError("Invalid JSON item selection") from error
    if not isinstance(items, list) or not all(_name(s) for s in items):
        raise ValueError("Use a JSON array of item labels")
    items = items or ordered[axis]
    pos = form["labels"][axis]
    if len(items) < 2 or len(set(items)) != len(items) or any(s not in pos for s in items):
        raise ValueError("Select two or more distinct existing items")
    selected, names = [], []
    matrix = rows if dims[0] == dim else zip(*rows, strict=True)
    for name, row in zip(ordered[dim], matrix, strict=True):
        if any(x is not None and (type(x) not in (int, float) or not -1.7976931348623157e308 <= x <= 1.7976931348623157e308)
               for x in row):
            raise ValueError("Item scores must be finite numbers or null")
        values = [row[pos[s]] for s in items]
        if None not in values:
            selected.append(values)
            names.append(name)
    if len(selected) < 3:
        raise ValueError("At least three complete subjects required")
    return selected, items, names, len(ordered[dim]) - len(names)


def _alpha(rows):
    n, k = len(rows), len(rows[0])
    # Binary64 and integer scores share an exact power-of-two denominator.
    denominator = max(v.as_integer_ratio()[1] for row in rows for v in row)
    totals = [0] * n
    item_ss = 0
    # A zero standardized total can occur even if the raw total is variable.
    with localcontext() as context:
        context.prec = 80
        standardized = [Decimal(0)] * n
        for column in zip(*rows, strict=True):
            values = [p * (denominator // q) for p, q in (x.as_integer_ratio() for x in column)]
            s = sum(values)
            centered = [n * v - s for v in values]
            ss = sum(v * v for v in centered)
            if not ss:
                raise ValueError("Constant item on the retained subjects")
            item_ss += ss
            length = Decimal(ss).sqrt()
            for i, v in enumerate(centered):
                totals[i] += v
                standardized[i] += Decimal(v) / length
        total_ss = sum(t * t for t in totals)
        if not total_ss:
            raise ValueError("Total score variance is zero")
        # This squared norm is the sum of the correlation matrix, including the diagonal.
        norm = sum(x * x for x in standardized)
        if norm <= Decimal(k).scaleb(-context.prec):
            raise ValueError("Standardized total is constant or numerically unresolved")
        average_r = (norm - k) / (k * (k - 1))
        std = Decimal(k) * (norm - k) / ((k - 1) * norm)
        raw = Fraction(k * (total_ss - item_ss), (k - 1) * total_ss)
        try:
            result = [float(raw), float(std), float(average_r)]
        except OverflowError as error:
            raise ValueError("Alpha outside finite output range") from error
        if not all(map(math.isfinite, result)):
            raise ValueError("Alpha outside finite output range")
        return result


def run(inputs, params):
    if not isinstance(inputs, dict) or inputs.keys() != INPUTS.keys():
        raise ValueError("Expected one score Form")
    if not isinstance(params, dict) or not params.keys() <= PARAMETERS.keys():
        raise ValueError("Unexpected alpha parameter")
    rows, items, names, dropped = _select(inputs["form"], params)
    fields = ("raw_alpha", "std_alpha", "average_r", "n_items", "n_subjects")
    values = [*_alpha(rows), len(items), len(names)]
    form = {"dims": ["statistic", "value"], "axis_info": {}, "info": {"missing_code": None},
            "labels": {"statistic": {s: i for i, s in enumerate(fields)}, "value": {"value": 0}},
            "data": [[x] for x in values]}
    summary = dict(zip(fields, values, strict=True))
    summary.update(method="cronbach_alpha", items=items, retained_ids=names, dropped=dropped)
    return {"form": form, "summary": summary}
