"""Restricted mean time under docs/protocol/operator.md and form-info.md."""

from decimal import Decimal, localcontext
from math import isfinite
from statistics import NormalDist

INPUTS = {"form": "form"}
OUTPUTS = {"form": "form", "summary": "json"}
PARAMETERS = {
    "time_label": {"type": "string", "required": True},
    "event_label": {"type": "string", "required": True},
    "group_label": {"type": "string", "required": False},
    "tau": {"type": "number", "required": False},
    "confidence": {"type": "number", "required": False},
    "sample_dim": {"type": "string", "required": False},
    "feature_dim": {"type": "string", "required": False},
}
_GLOBAL = {"missing_code", "representation", "transform", "encoders", "method",
           "normal_score", "lower", "upper", "ploidy", "alphabet"}


def _name(x):
    return type(x) is str and x.strip() and "\0" not in x


def _labels(form, sizes, sample, selected):
    labels, info, axes = form["labels"], form["info"], form["axis_info"]
    if (not isinstance(labels, dict) or labels.keys() != sizes.keys()
            or not isinstance(axes, dict) or not axes.keys() <= sizes.keys()
            or not isinstance(info, dict) or info.get("missing_code", False) is not None):
        raise ValueError("Expected labeled axes and a null missing marker")
    if info.keys() & (_GLOBAL - {"missing_code", "encoders", "representation"}):
        raise ValueError("Supply untransformed nonnegative times and binary event codes")
    if "representation" in info and not _name(info["representation"]):
        raise ValueError("Invalid value representation")
    codecs = info.get("encoders", {})
    if not isinstance(codecs, dict) or not codecs.keys() <= sizes.keys():
        raise ValueError("Invalid encoder axes")
    bound = set()
    for dim, n in sizes.items():
        pos = labels[dim]
        if (not isinstance(pos, dict) or len(pos) != n
                or any(not _name(k) or type(i) is not int for k, i in pos.items())
                or set(pos.values()) != set(range(n))):
            raise ValueError("Each variable and observation needs one distinct label")
        keys = axes.get(dim, [])
        if not isinstance(keys, list):
            raise ValueError("Expected a list of annotation names")
        for key in keys:
            if (not _name(key) or key in bound or key in _GLOBAL or not isinstance(info.get(key), list)
                    or len(info[key]) != n or any(isinstance(v, (list, dict)) for v in info[key])):
                raise ValueError("Misaligned, conflicting or missing annotation")
            bound.add(key)
        targets = codecs.get(dim, {})
        if not isinstance(targets, dict):
            raise ValueError("Expected an encoder mapping")
        for key, mapping in targets.items():
            if (not _name(key) or (key in keys) == (key in pos)
                    or key in pos and (dim == sample or key in selected)):
                raise ValueError("Ambiguous, stale or encoded measurement")
            if (not isinstance(mapping, dict) or not mapping
                    or any(not _name(k) or type(i) is not int for k, i in mapping.items())
                    or len(set(mapping.values())) != len(mapping)):
                raise ValueError("Invalid annotation encoding")
            if key in keys:
                codes = set(mapping.values())
                if any(x is not None and (type(x) is not int or x not in codes) for x in info[key]):
                    raise ValueError("Annotation code absent from its encoder")
    return sorted(labels[sample], key=labels[sample].get)


def _collect(f, p):
    if not isinstance(f, dict) or f.keys() != {"dims", "labels", "data", "info", "axis_info"}:
        raise ValueError("Expected a complete numeric Form")
    sample, feature = p.get("sample_dim", "sample"), p.get("feature_dim", "feature")
    columns = [p.get(k) for k in ("time_label", "event_label")]
    dims, rows = f["dims"], f["data"]
    if (not all(map(_name, (sample, feature, *columns))) or sample == feature or len(set(columns)) != 2
            or dims not in ([sample, feature], [feature, sample])):
        raise ValueError("Select distinct axes and two distinct measurement columns")
    if (not isinstance(rows, list) or not rows or not isinstance(rows[0], list) or not rows[0]
            or any(not isinstance(r, list) or len(r) != len(rows[0]) for r in rows)):
        raise ValueError("Expected a rectangular nonempty matrix")
    ids = _labels(f, {dims[0]: len(rows), dims[1]: len(rows[0])}, sample, columns)
    labels = f["labels"][feature]
    if not set(columns) <= labels.keys():
        raise ValueError("Missing time or event column")

    group = p.get("group_label")
    if "group_label" in p and (not _name(group) or group in columns):
        raise ValueError("Select a distinct grouping field")
    parallel = group in f["axis_info"].get(sample, [])
    column = group in labels
    if group and parallel == column:
        raise ValueError("Missing or ambiguous grouping field")
    target = sample if parallel else feature
    mapping = f["info"].get("encoders", {}).get(target, {}).get(group)
    decode = {v: k for k, v in mapping.items()} if mapping else None
    a, b = [labels[k] for k in columns]
    groups, dropped, kept = {}, [], []
    values = rows if dims[0] == sample else zip(*rows, strict=True)
    for i, (label, row) in enumerate(zip(ids, values, strict=True)):
        if any(x is not None and not _numeric(x) for x in row):
            raise ValueError("Expected finite measurements or null")
        t, status = row[a], row[b]
        if (t is not None and t < 0) or (status is not None and status not in (0, 1)):
            raise ValueError("Expected nonnegative time and binary event status")
        g = "all"
        if group:
            raw = f["info"][group][i] if parallel else row[labels[group]]
            if decode:
                if not _numeric(raw) or raw not in decode:
                    raise ValueError("Unknown group code")
                g = decode[raw]
            elif parallel:
                if not _name(raw):
                    raise ValueError("Group annotations must be nonempty text or encoded")
                g = raw
            else:
                if not _numeric(raw) or int(raw) != raw:
                    raise ValueError("Use integer group codes or a text annotation")
                g = str(int(raw))
        observations = groups.setdefault(g, [])
        if t is None or status is None:
            dropped.append(label)
        else:
            kept.append(label)
            observations.append((t, int(status)))
    if not all(groups.values()):
        raise ValueError("Every group needs a complete observation")
    return groups, kept, dropped


def _numeric(x):
    return ((type(x) is float and isfinite(x))
            or (type(x) is int and abs(x) <= 1.7976931348623157e308 and int(float(x)) == x))


def _estimate(rows, tau, z):
    # Each Greenwood term uses the remaining area under the entire step curve.
    events = {}
    for time, status in rows:
        counts = events.setdefault(time, [0, 0])
        counts[status] += 1
    with localcontext() as context:
        context.prec = 64
        horizon = Decimal(tau)
        risk, alive, previous = len(rows), Decimal(1), Decimal(0)
        terms = []
        for time in sorted(events):
            if time > tau:
                break
            now = Decimal(time)
            censored, d = events[time]
            weight = Decimal(d) / (risk * (risk - d)) if 0 < d < risk else Decimal(0)
            terms.append((alive * (now - previous), weight))
            alive = alive * (risk - d) / risk
            risk -= d + censored
            previous = now
        area = alive * (horizon - previous)
        variance = Decimal(0)
        for block, weight in reversed(terms):
            variance += area * area * weight
            area += block
        se = variance.sqrt()
        width = Decimal(z) * se
        estimates = [_binary64(x) for x in (area, se, area - width, area + width)]
        return estimates + [len(rows), sum(e for _, e in rows)]


def _binary64(value):
    rounded = float(value)
    if not isfinite(rounded) or (value and not rounded):
        raise ValueError("Estimate or confidence bound outside binary64 range. Rescale time and cutoff")
    # Near zero a correctly rounded result can still lose almost all significant digits.
    if abs(Decimal.from_float(rounded) - value) > abs(value) * Decimal("5e-13"):
        raise ValueError("Insufficient binary64 precision. Rescale time and cutoff")
    return rounded


def run(inputs, params):
    if (not isinstance(inputs, dict) or inputs.keys() != {"form"}
            or not isinstance(params, dict) or not params.keys() <= PARAMETERS.keys()):
        raise ValueError("Expected a single Form and declared parameters")
    groups, kept, dropped = _collect(inputs["form"], params)
    common = min(max(t for t, _ in rows) for rows in groups.values())
    tau = params.get("tau", common)
    if not _numeric(tau) or not 0 < tau <= common:
        raise ValueError("Use a positive cutoff within every group's observed follow-up")
    level = params.get("confidence", 0.95)
    if not _numeric(level) or not 0 < level < 1:
        raise ValueError("Expected a confidence level strictly between zero and one")
    z = -NormalDist().inv_cdf((1 - level) / 2)
    if z == 0:
        raise ValueError("Confidence too small to resolve in binary64")
    labels = sorted(groups)
    columns = ["rmst", "se", "ci_low", "ci_high", "n", "n_events"]
    results = [_estimate(groups[g], tau, z) for g in labels]
    form = dict(dims=["group", "statistic"], data=results, axis_info={}, info={"missing_code": None},
                labels={"group": {g: i for i, g in enumerate(labels)},
                        "statistic": {k: i for i, k in enumerate(columns)}})
    log = dict(tau=tau, confidence=level, groups=labels, retained_ids=kept, dropped_ids=dropped,
               rmst={g: row[0] for g, row in zip(labels, results, strict=True)})
    return {"form": form, "summary": log}
