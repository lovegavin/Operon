"""Multivariate sample diagnostics under docs/protocol/form-info.md."""

from decimal import Decimal, localcontext
from fractions import Fraction
from itertools import combinations_with_replacement
import math

INPUTS = {"form": "form"}
OUTPUTS = {"form": "form", "summary": "json"}
PARAMETERS = {
    "sample_dim": {"type": "string", "required": False},
    "feature_dim": {"type": "string", "required": False},
}
_GLOBAL = {"missing_code", "representation", "transform", "encoders", "method",
           "normal_score", "lower", "upper", "ploidy", "alphabet"}


def _name(x):
    return type(x) is str and x.strip() and "\0" not in x and not any(0xD800 <= ord(c) <= 0xDFFF for c in x)


def _labels(form, sizes):
    labels, info, axes = form["labels"], form["info"], form["axis_info"]
    if (not isinstance(labels, dict) or labels.keys() != sizes.keys()
            or not isinstance(axes, dict) or not axes.keys() <= sizes.keys()
            or not isinstance(info, dict) or info.get("missing_code", False) is not None):
        raise ValueError("Expected labeled axes and a null missing marker")
    if info.keys() & {"ploidy", "alphabet"}:
        raise ValueError("Expected numeric scores without allele or sequence semantics")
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
            raise ValueError("Each variable and sample needs one distinct label")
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
            raise ValueError("Use numeric scores without variable or sample coding")
        for codec in targets.values():
            if (not isinstance(codec, dict) or not codec
                    or any(not _name(k) or type(i) is not int for k, i in codec.items())
                    or len(set(codec.values())) != len(codec)):
                raise ValueError("Invalid encoding of annotations")
    return ordered


def _complete(form, params):
    if not isinstance(form, dict) or form.keys() != {"dims", "labels", "data", "axis_info", "info"}:
        raise ValueError("Expected one numeric matrix Form")
    samples, variables = params.get("sample_dim", "sample"), params.get("feature_dim", "feature")
    dims, data = form["dims"], form["data"]
    if (not _name(samples) or not _name(variables) or samples == variables
            or dims not in ([samples, variables], [variables, samples])):
        raise ValueError("Select separate sample and variable dimensions")
    if (not isinstance(data, list) or not data or not isinstance(data[0], list) or not data[0]
            or any(not isinstance(r, list) or len(r) != len(data[0]) for r in data)):
        raise ValueError("Expected a nonempty rectangular matrix")
    ordered = _labels(form, {dims[0]: len(data), dims[1]: len(data[0])})
    names, ids = ordered[variables], ordered[samples]
    if len(names) < 2:
        raise ValueError("At least two variables are required")
    rows = data if dims[0] == samples else zip(*data, strict=True)
    kept, matrix = [], []
    for label, row in zip(ids, rows, strict=True):
        if any(x is not None and (type(x) not in (int, float) or not -1.7976931348623157e308 <= x <= 1.7976931348623157e308)
               for x in row):
            raise ValueError("Only finite numeric measurements or null are supported")
        if None not in row:
            kept.append(label)
            matrix.append(row)
    if len(kept) <= len(names):
        raise ValueError("Need more complete observations than variables")
    selected = set(kept)
    return names, kept, matrix, [key for key in ids if key not in selected]


def _center(matrix):
    # A single denominator preserves relative column scales for the covariance test.
    n = len(matrix)
    denominator = max(x.as_integer_ratio()[1] for row in matrix for x in row)
    columns = []
    for row in zip(*matrix, strict=True):
        integers = [a * (denominator // b) for a, b in (x.as_integer_ratio() for x in row)]
        total = sum(integers)
        centered = [n * x - total for x in integers]
        if not any(centered):
            raise ValueError("Constant measurement column")
        columns.append(centered)
    return columns


def _dot(a, b):
    return sum(x*y for x, y in zip(a, b, strict=True))


def _eliminate(columns, invert):
    # Fraction-free elimination of the positive semidefinite cross-product matrix.
    p = len(columns)
    matrix = [[_dot(x, y) for y in columns] for x in columns]
    trace = sum(matrix[i][i] for i in range(p))
    if invert:
        for i, row in enumerate(matrix):
            row.extend(int(i == j) for j in range(p))
    previous = 1
    for i in range(p):
        pivot = matrix[i][i]
        if pivot <= 0:
            raise ValueError("Singular covariance matrix")
        for j in range(0 if invert else i+1, p):
            if j != i:
                multiple = matrix[j][i]
                matrix[j] = [(x*pivot - y*multiple)//previous
                             for x, y in zip(matrix[j], matrix[i], strict=True)]
        previous = pivot
    return previous, trace, [row[p:] for row in matrix] if invert else None


def run(inputs, params):
    if not isinstance(inputs, dict) or inputs.keys() != INPUTS.keys():
        raise ValueError("Expected a single observation Form")
    if not isinstance(params, dict) or not params.keys() <= PARAMETERS.keys():
        raise ValueError("Unknown multivariate test parameter")
    names, ids, rows, excluded = _complete(inputs["form"], params)
    values = _compute(rows, excluded)
    if not all(math.isfinite(x) for x in values):
        raise ValueError("Statistic outside binary64 range")
    output = dict(dims=["statistic", "value"], labels={"statistic": {k: i for i, k in enumerate(_FIELDS)},
                  "value": {"value": 0}}, info={"missing_code": None}, axis_info={}, data=[[x] for x in values])
    log = dict(method=_TEST, retained_ids=ids, dropped_ids=excluded, variables=names,
               statistics=dict(zip(_FIELDS, values, strict=True)))
    return {"form": output, "summary": log}
