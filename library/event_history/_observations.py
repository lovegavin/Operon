"""Observation and variable bindings under docs/protocol/form-info.md."""

_GLOBAL = {"missing_code", "representation", "transform", "encoders", "method",
           "normal_score", "lower", "upper", "ploidy", "alphabet"}


def _name(x):
    return (type(x) is str and bool(x.strip()) and "\0" not in x
            and not any(0xD800 <= ord(c) <= 0xDFFF for c in x))


def _labels(form, sizes, feature, fields):
    labels, info, axes = form["labels"], form["info"], form["axis_info"]
    if (not isinstance(labels, dict) or labels.keys() != sizes.keys()
            or not isinstance(axes, dict) or not axes.keys() <= sizes.keys()
            or not isinstance(info, dict) or info.get("missing_code", False) is not None):
        raise ValueError("Expected labeled axes and a null missing marker")
    if info.keys() & {"ploidy", "alphabet"}:
        raise ValueError("Expected numeric follow-up measurements")
    enc = info.get("encoders", {})
    if not isinstance(enc, dict) or not enc.keys() <= sizes.keys():
        raise ValueError("Invalid encoder axes")
    if "representation" in info and not _name(info["representation"]):
        raise ValueError("Invalid value representation")
    if info.keys() & {"transform", "method", "normal_score", "lower", "upper"}:
        raise ValueError("Supply untransformed time and binary status columns")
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
        if not isinstance(targets, dict):
            raise ValueError("Expected encoded labels or axis annotations")
        for target in targets:
            if target in keys and target in pos:
                raise ValueError("Ambiguous annotation and column name")
            if target not in keys and target not in pos:
                raise ValueError("Unknown encoding target")
            if dim == feature and target in fields[:2]:
                raise ValueError("Time and status must be unencoded")
        for codec in targets.values():
            if (not isinstance(codec, dict) or not codec
                    or any(not _name(k) or type(i) is not int for k, i in codec.items())
                    or len(set(codec.values())) != len(codec)):
                raise ValueError("Invalid label or annotation encoding")
    return ordered


def _selected(form, params, fields):
    if not isinstance(form, dict) or form.keys() != {"dims", "data", "labels", "info", "axis_info"}:
        raise ValueError("Expected a complete numeric Form")
    sample = params.get("sample_dim", "sample")
    feature = params.get("feature_dim", "feature")
    dims, rows = form["dims"], form["data"]
    if (not all(map(_name, [sample, feature, *fields])) or sample == feature or len(set(fields)) != len(fields)
            or dims not in ([sample, feature], [feature, sample])):
        raise ValueError("Select distinct dimensions and distinct measurement columns")
    if (not isinstance(rows, list) or not rows or not isinstance(rows[0], list) or not rows[0]
            or any(not isinstance(r, list) or len(r) != len(rows[0]) for r in rows)):
        raise ValueError("Expected a nonempty rectangular matrix")
    ids = _labels(form, {dims[0]: len(rows), dims[1]: len(rows[0])}, feature, fields)[sample]
    positions = form["labels"][feature]
    if not set(fields) <= positions.keys():
        raise ValueError("Selected column not found")
    indices = [positions[k] for k in fields]
    observations = rows if dims[0] == sample else zip(*rows, strict=True)
    for label, row in zip(ids, observations, strict=True):
        if any(x is not None and (type(x) not in (int, float) or not -1.7976931348623157e308 <= x <= 1.7976931348623157e308)
               for x in row):
            raise ValueError("Expected finite numeric measurements or null")
        values = [row[i] for i in indices]
        t, e = values[:2]
        if t is not None and (t < 0 or (type(t) is int and int(float(t)) != t)):
            raise ValueError("Use nonnegative time representable as binary64")
        if e is not None and e not in (0, 1):
            raise ValueError("Event status must be zero or one")
        yield label, values
