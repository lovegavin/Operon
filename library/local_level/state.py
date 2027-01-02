"""Scalar local level recursions. Forms follow docs/protocol/form-info.md."""

from decimal import Decimal, localcontext
from math import isfinite, log, pi

INPUTS = {"form": "form"}
OUTPUTS = {"form": "form", "summary": "json"}
_COMMON = {"row_dim", "field_dim", "value_label", "initial_mean", "initial_variance"}
_RESERVED = {"missing_code", "encoders", "representation", "transform", "method", "normal_score",
             "lower", "upper", "alphabet", "ploidy"}


def _text(value):
    return type(value) is str and value.strip() and "\0" not in value


def _number(value):
    if type(value) is int:
        return abs(value) <= 1.7976931348623157e308 and int(float(value)) == value
    return type(value) is float and isfinite(value)


def _check_axes(form, lengths, row, field, selected):
    labels, info, axes = form["labels"], form["info"], form["axis_info"]
    if (not isinstance(labels, dict) or labels.keys() != lengths.keys()
            or not isinstance(info, dict) or info.get("missing_code", False) is not None
            or not isinstance(axes, dict) or not axes.keys() <= lengths.keys()):
        raise ValueError("Expected labeled numeric axes with a null missing marker")
    if (info.keys() & (_RESERVED - {"missing_code", "encoders", "representation"})
            or "representation" in info and info["representation"] not in ("raw", "table", "counts")):
        raise ValueError("Use direct numeric levels without transformation metadata")
    codecs = info.get("encoders", {})
    if not isinstance(codecs, dict) or not codecs.keys() <= lengths.keys():
        raise ValueError("Invalid encoder axes")
    attached = set()
    for axis, length in lengths.items():
        index = labels[axis]
        if (not isinstance(index, dict) or len(index) != length
                or any(not _text(k) or type(i) is not int for k, i in index.items())
                or set(index.values()) != set(range(length))):
            raise ValueError("Expected one distinct label per position")
        names = axes.get(axis, [])
        if not isinstance(names, list):
            raise ValueError("Expected annotation names by axis")
        for name in names:
            values = info.get(name) if _text(name) else None
            if (not isinstance(values, list) or len(values) != length or name in attached
                    or name in _RESERVED or any(x is not None and not isinstance(x, (str, bool))
                                                and not _number(x) for x in values)):
                raise ValueError("Misaligned or conflicting axis annotation")
            attached.add(name)
        targets = codecs.get(axis, {})
        if not isinstance(targets, dict):
            raise ValueError("Expected encoder mappings")
        for key, mapping in targets.items():
            if (not _text(key) or (key in index) == (key in names)
                    or not isinstance(mapping, dict) or not mapping
                    or any(not _text(k) or type(v) is not int for k, v in mapping.items())
                    or len(set(mapping.values())) != len(mapping)):
                raise ValueError("Invalid, ambiguous or stale encoder")
            if key in index:
                if axis == row or key == selected or selected is None and length == 1:
                    raise ValueError("Selected observations must be numeric levels")
                j = index[key]
                data = form["data"]
                cells = data[j] if form["dims"][0] == field else (r[j] for r in data)
                valid = set(mapping.values())
                if any(x is not None and x not in valid for x in cells):
                    raise ValueError("Unknown code in an encoded column")
            else:
                valid = set(mapping.values())
                if any(x is not None and (type(x) is not int or x not in valid) for x in info[key]):
                    raise ValueError("Unknown annotation code")
    if selected is None:
        if lengths[field] != 1:
            raise ValueError("Select one value_label for multiple columns")
        selected = next(iter(labels[field]))
    if selected not in labels[field]:
        raise ValueError("No such measurement column")
    return selected


def _series(form, options):
    row, field = options.get("row_dim", "row"), options.get("field_dim", "field")
    if (not isinstance(form, dict) or form.keys() != {"dims", "labels", "axis_info", "data", "info"}
            or not _text(row) or not _text(field) or row == field
            or form["dims"] not in ([row, field], [field, row])
            or "value_label" in options and not _text(options["value_label"])):
        raise ValueError("Expected distinct row and field axes and one series")
    data = form["data"]
    if (not isinstance(data, list) or not data or not isinstance(data[0], list) or not data[0]
            or any(not isinstance(r, list) or len(r) != len(data[0])
                   or any(x is not None and not _number(x) for x in r) for r in data)):
        raise ValueError("Expected a nonempty rectangular numeric matrix with finite values or null")
    lengths = dict(zip(form["dims"], (len(data), len(data[0])), strict=True))
    label = _check_axes(form, lengths, row, field, options.get("value_label"))
    j = form["labels"][field][label]
    seq = [r[j] for r in data] if form["dims"][0] == row else list(data[j])
    if all(x is None for x in seq):
        raise ValueError("At least one observation is required")
    return row, field, label, seq


def _output(value):
    result = float(value)
    if not isfinite(result) or (abs(result) < 1e-307 and value
                                and abs(Decimal(result) - value) > abs(value) * Decimal("1e-15")):
        raise ValueError("A nonzero state, variance or score is outside binary64 range")
    return result


def _estimate(seq, q, r, m, p, smooth, known):
    filtered = []
    diagnostics = []
    score = Decimal(0)
    constant = Decimal(log(2 * pi))
    for index, value in enumerate(seq):
        if index:
            p += q
        if value is None:
            if not smooth:
                diagnostics.append((None, 0.0))
        else:
            y = Decimal(value)
            innovation = y - m
            total = p + r
            gain = p / total
            if index or known:
                if Decimal("1e-300") < total < Decimal("1e300"):
                    logvar = Decimal(log(float(total)))
                else:
                    with localcontext() as log_context:
                        log_context.prec = 48
                        logvar = total.ln()
                score -= (constant + logvar + innovation * innovation / total) / 2
            # Positive variance products avoid cancellation for gains close to one.
            if innovation:
                m = (r * m + p * y) / total
            p = r * gain
            if not smooth:
                diagnostics.append((_output(innovation), _output(gain)))
        filtered.append((m, p))
    if smooth:
        results = [None] * len(seq)
        for i in range(len(seq) - 1, -1, -1):
            a, b = filtered[i]
            if i < len(seq) - 1:
                weight = b / (b + q)
                if a != m:
                    m = (q * a + b * m) / (b + q)
                p = q * weight + weight * weight * p
            results[i] = [seq[i], _output(a), _output(b), _output(m), _output(p)]
    else:
        results = [[i, seq[i], _output(a), _output(b), *diagnostics[i]]
                   for i, (a, b) in enumerate(filtered)]
    return results, _output(score)


def _run(inputs, params, smooth):
    q_key, r_key = ("process_var", "obs_var") if smooth else ("process_variance", "observation_variance")
    if (not isinstance(inputs, dict) or inputs.keys() != {"form"} or not isinstance(params, dict)
            or not params.keys() <= _COMMON | {q_key, r_key}):
        raise ValueError("Expected one Form and declared parameters")
    f = inputs["form"]
    row, field, label, seq = _series(f, params)
    q, r = params.get(q_key, 1.0), params.get(r_key, 1.0)
    if any(not _number(v) or v <= 0 for v in (q, r)):
        raise ValueError("Both variances must be finite and positive")
    known = "initial_mean" in params or "initial_variance" in params
    with localcontext() as ctx:
        # Preserve small updates on a large baseline and after long gaps. With
        # binary64 inputs the largest and smallest decimal orders are 308 and -324.
        magnitudes = [q, r]
        if known:
            for k in ("initial_mean", "initial_variance"):
                if not _number(params.get(k)):
                    raise ValueError("Provide both initial mean and a positive prior variance at time zero")
                magnitudes.append(params[k])
        extent = max((abs(Decimal(v).adjusted()) for values in (magnitudes, seq)
                      for v in values if v), default=0)
        ctx.prec = 80 if extent <= 16 else 80 + 2 * extent
        if known:
            m, p = params.get("initial_mean"), params.get("initial_variance")
            if p <= 0:
                raise ValueError("Provide both initial mean and a positive prior variance at time zero")
            m, p = Decimal(m), Decimal(p)
        else:
            if seq[0] is None:
                raise ValueError("A missing first observation requires an explicit prior")
            m = Decimal(seq[0])
            p = Decimal(r) if smooth else 1 + Decimal(q)
        values, score = _estimate(seq, Decimal(q), Decimal(r), m, p, smooth, known)
    columns = (["observed", "filtered_mean", "filtered_var", "smoothed_mean", "smoothed_var"] if smooth
               else ["time", "observed", "filtered_mean", "filtered_variance", "innovation", "gain"])
    keep = f["axis_info"].get(row, [])
    info = {"missing_code": None, **{key: list(f["info"][key]) for key in keep}}
    codecs = f["info"].get("encoders", {}).get(row)
    if codecs:
        info["encoders"] = {row: {k: dict(v) for k, v in codecs.items()}}
    form = dict(dims=[row, field], data=values, info=info, axis_info={row: list(keep)} if keep else {},
                labels={row: dict(f["labels"][row]), field: {k: i for i, k in enumerate(columns)}})
    summary = dict(value_label=label, process_variance=q, observation_variance=r, initial_mean=_output(m),
                   initial_variance=_output(p), explicit_prior=known, observed=len(seq) - seq.count(None),
                   missing=seq.count(None), scored=len(seq) - seq.count(None) - int(not known),
                   log_likelihood=score)
    return {"form": form, "summary": summary}
