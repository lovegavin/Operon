"""Align two measurement tables under docs/protocol/{operator,form-info}.md."""

from sys import float_info


INPUTS = {"left": "form", "right": "form"}
OUTPUTS = {"form": "form", "summary": "json"}
PARAMETERS = {
    "left_key": {"type": "string", "required": True},
    "right_key": {"type": "string", "required": True},
    "how": {"type": "string", "required": True},
    "prefix": {"type": "string", "required": False},
}
_VALUE_KEYS = {"transform", "method", "lower", "upper", "normal_score", "ploidy", "alphabet"}
_RESERVED = _VALUE_KEYS | {"missing_code", "encoders", "representation"}


def _text(value):
    return isinstance(value, str) and bool(value.strip())


def _number(value):
    return type(value) in (int, float) and -float_info.max <= value <= float_info.max


def _table(f, key):
    if (not isinstance(f, dict) or f.keys() != {"dims", "labels", "info", "axis_info", "data"}
            or f["dims"] not in (["sample", "feature"], ["feature", "sample"])):
        raise ValueError("Expected a sample and feature matrix")
    data, info, axes, labels = (f[k] for k in ("data", "info", "axis_info", "labels"))
    if not isinstance(info, dict) or info.get("missing_code", False) is not None:
        raise ValueError("Require missing_code=null")
    if "representation" in info and not _text(info["representation"]):
        raise ValueError("Invalid representation")
    if (not isinstance(data, list) or not data or not isinstance(data[0], list) or not data[0]
            or any(not isinstance(row, list) or len(row) != len(data[0]) for row in data)):
        raise ValueError("Expected a nonempty rectangular matrix")
    if any(v is not None and not _number(v) for row in data for v in row):
        raise ValueError("Expected finite numbers or null")
    if info.get("representation") == "counts" and ("transform" in info or any(
            v is not None and (v < 0 or int(v) != v) for row in data for v in row)):
        raise ValueError("Invalid source counts")
    codes = info.get("encoders", {})
    if (not isinstance(labels, dict) or labels.keys() != {"sample", "feature"}
            or not isinstance(axes, dict) or not axes.keys() <= labels.keys()
            or not isinstance(codes, dict) or not codes.keys() <= labels.keys()):
        raise ValueError("Invalid axis mappings")
    bound = set()
    ordered = {}
    for dim, size in zip(f["dims"], (len(data), len(data[0])), strict=True):
        index, fields = labels[dim], axes.get(dim, [])
        if (not isinstance(index, dict) or len(index) != size or not isinstance(fields, list)
                or any(not _text(k) or type(v) is not int for k, v in index.items())
                or set(index.values()) != set(range(size))):
            raise ValueError("Invalid label positions")
        ordered[dim] = sorted(index, key=index.get)
        for field in fields:
            if (not _text(field) or field in bound or field in _RESERVED
                    or not isinstance(info.get(field), list) or len(info[field]) != size
                    or any(v is not None and not isinstance(v, str) and not _number(v) for v in info[field])):
                raise ValueError("Invalid axis annotation")
            bound.add(field)
        enc = codes.get(dim, {})
        if not isinstance(enc, dict) or not enc.keys() <= set(fields) or enc.keys() & index.keys():
            raise ValueError("Only unambiguous annotation encoders are supported")
    if key not in axes.get("sample", []) or key in codes.get("sample", {}):
        raise ValueError("Read the ID as an unencoded sample annotation")
    ids = info[key]
    if not all(map(_text, ids)) or len(set(ids)) != len(ids):
        raise ValueError("Require distinct nonempty text IDs on both sides")
    rows = data if f["dims"][0] == "sample" else list(zip(*data, strict=True))
    return dict(ids=ids, rows=rows, labels=ordered, axes=axes, info=info, codes=codes)


def _annotations(left, right, pairs, labels, right_key):
    axes, info, codes = {}, {"missing_code": None}, {}
    representation = left["info"].get("representation")
    if (representation and representation == right["info"].get("representation")
            and not any(_VALUE_KEYS & t["info"].keys() for t in (left, right))):
        info["representation"] = representation
    for dim in ("sample", "feature"):
        a = left["axes"].get(dim, [])
        b = [k for k in right["axes"].get(dim, []) if dim != "sample" or k != right_key]
        names = list(dict.fromkeys(a + b))
        if not names:
            continue
        if info.keys() & set(names):
            raise ValueError("Annotation bound to different axes")
        axes[dim] = names
        ca = left["codes"].get(dim, {})
        cb = right["codes"].get(dim, {})
        a, b = set(a), set(b)
        for k in names:
            if k in a and k in b and ((k in ca) != (k in cb) or ca.get(k) != cb.get(k)):
                raise ValueError(f"Conflicting encoders for {k}")
            encoder = ca if k in a else cb
            if k in encoder:
                if k in labels[dim]:
                    raise ValueError(f"Ambiguous output encoder for {k}")
                codes.setdefault(dim, {})[k] = encoder[k]
            if dim == "feature":
                info[k] = []
                for t, fields in ((left, a), (right, b)):
                    info[k].extend(t["info"][k] if k in fields else [None] * len(t["labels"]["feature"]))
            elif k in a:
                values = left["info"][k]
                if k in b:
                    other = right["info"][k]
                    if any(j is not None and (type(values[i]) is not type(other[j]) or values[i] != other[j])
                           for i, j in pairs):
                        raise ValueError(f"Conflicting sample annotations for {k}")
                info[k] = [values[i] for i, _ in pairs]
            else:
                values = right["info"][k]
                info[k] = [None if j is None else values[j] for _, j in pairs]
    if codes:
        info["encoders"] = codes
    return axes, info


def run(inputs, params):
    if (not isinstance(inputs, dict) or inputs.keys() != INPUTS.keys() or not isinstance(params, dict)
            or not {"left_key", "right_key", "how"} <= params.keys() <= PARAMETERS.keys()
            or not all(_text(v) for v in params.values())):
        raise ValueError("Supply both tables, their ID columns and the join parameters")
    how, prefix = params["how"], params.get("prefix", "")
    if how not in ("exact", "inner", "left"):
        raise ValueError("Choose exact, inner or left")
    left = _table(inputs["left"], params["left_key"])
    right = _table(inputs["right"], params["right_key"])
    index = {key: j for j, key in enumerate(right["ids"])}
    if how == "exact" and set(left["ids"]) != index.keys():
        raise ValueError("Exact join requires identical ID sets")
    pairs = [(i, index.get(key)) for i, key in enumerate(left["ids"]) if how != "inner" or key in index]
    if not pairs:
        raise ValueError("No matching IDs for inner join")
    a, b = left["labels"]["feature"], right["labels"]["feature"]
    # Bound expansion before allocating unmatched rows, annotations or prefixed names.
    width = len(a) + len(b)
    if (len(pairs) * width > 200000 or len(prefix) * len(b) > 1000000
            or any(n * len(set(left["axes"].get(d, [])) | set(right["axes"].get(d, []))) > 200000
                   for d, n in (("feature", width), ("sample", len(pairs))))):
        raise ValueError("Joined table exceeds the size limit")
    columns = a + [prefix + name for name in b]
    if len(set(columns)) != width:
        raise ValueError("Duplicate output feature. Set a prefix for right features")
    labels = dict(feature={key: i for i, key in enumerate(columns)},
                  sample={left["labels"]["sample"][i]: n for n, (i, _) in enumerate(pairs)})
    axes, info = _annotations(left, right, pairs, labels, params["right_key"])
    if labels["feature"].keys() & set(axes["sample"]):
        raise ValueError("Feature name conflicts with a sample annotation")
    data = [list(left["rows"][i]) + (list(right["rows"][j]) if j is not None else [None] * len(b))
            for i, j in pairs]
    matched = sum(j is not None for _, j in pairs)
    summary = dict(how=how, matched=matched, left_only=len(left["ids"]) - matched,
                   right_only=len(index) - matched, rows=len(data), features=width)
    return dict(form=dict(dims=["sample", "feature"], labels=labels, data=data, axis_info=axes, info=info),
                summary=summary)
