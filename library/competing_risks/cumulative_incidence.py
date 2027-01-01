"""Cumulative incidence for competing risks under docs/protocol/operator.md and form-info.md."""

from decimal import Decimal, localcontext
from math import isfinite
import json

INPUTS = {"form": "form"}
OUTPUTS = {"form": "form", "summary": "json"}
PARAMETERS = {
    "time_label": {"type": "string", "required": True},
    "event_label": {"type": "string", "required": True},
    "group_label": {"type": "string", "required": False},
    "event_of_interest": {"type": "integer", "required": False},
    "competing_event": {"type": "integer", "required": False},
    "groups": {"type": "string", "required": False},
    "horizon": {"type": "number", "required": False},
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
        raise ValueError("Supply untransformed positive times and integer event codes")
    if "representation" in info and info["representation"] not in ("raw", "table"):
        raise ValueError("Use literal event codes and durations. A supplied representation must be raw or table")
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


def _collect(f, p, codes):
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
    groups, dropped, complete = {}, [], []
    values = rows if dims[0] == sample else zip(*rows, strict=True)
    for i, (label, row) in enumerate(zip(ids, values, strict=True)):
        if any(x is not None and not _numeric(x) for x in row):
            raise ValueError("Expected finite measurements or null")
        t, status = row[a], row[b]
        if (t is not None and t <= 0) or (status is not None and status not in codes):
            raise ValueError("Expected positive time and a declared cause or censoring code")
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
            complete.append((label, g))
            observations.append((float(t), int(status)))
    if not all(groups.values()):
        raise ValueError("Every group needs a complete observation")
    return groups, complete, dropped


def _numeric(x):
    return ((type(x) is float and isfinite(x))
            or (type(x) is int and abs(x) <= 1.7976931348623157e308 and int(float(x)) == x))


def _selection(groups, params):
    if "groups" not in params:
        return sorted(groups)
    text = params["groups"]
    if not _name(text):
        raise ValueError("Expected ordered group names as a JSON array of strings")
    try:
        names = json.loads(text)
    except (ValueError, RecursionError) as exc:
        raise ValueError("Invalid JSON for groups") from exc
    if (type(names) is not list or not names or not all(map(_name, names))
            or len(set(names)) != len(names) or not set(names) <= groups.keys()):
        raise ValueError("Select distinct existing groups")
    return names


def _curve(rows, interest, horizon):
    counts = {}
    for t, cause in rows:
        if horizon is None or t <= horizon:
            block = counts.setdefault(t, [0, 0, 0])
            block[0 if not cause else 1 if cause == interest else 2] += 1
    with localcontext() as ctx:
        ctx.prec = 50
        risk = len(rows)
        survival, incidence = Decimal(1), Decimal(0)
        points = {}
        for t in sorted(counts):
            censored, first, second = counts[t]
            deaths = first + second
            if deaths:
                # Both transitions have the same risk set and pre-event survival.
                incidence += survival * first / risk
                survival = survival * (risk - deaths) / risk
                points[t] = float(incidence)
            risk -= deaths + censored
    return points, bool(survival)


def _label(t):
    return str(int(t)) if t.is_integer() and t <= 2**53 else repr(t)


def run(inputs, params):
    if (not isinstance(inputs, dict) or inputs.keys() != {"form"}
            or not isinstance(params, dict) or not params.keys() <= PARAMETERS.keys()):
        raise ValueError("Expected a single Form and declared parameters")
    interest = params.get("event_of_interest", 1)
    competing = params.get("competing_event", 2)
    if (any(type(x) is not int or not _numeric(x) or not x for x in (interest, competing))
            or interest == competing):
        raise ValueError("Use two distinct nonzero integer event codes")
    horizon = params.get("horizon")
    if "horizon" in params and (not _numeric(horizon) or horizon <= 0):
        raise ValueError("Use a positive finite horizon")
    groups, complete, dropped = _collect(inputs["form"], params, {0, interest, competing})
    labels = _selection(groups, params)
    curves = {g: _curve(groups[g], interest, horizon) for g in labels}
    followup = {g: max(t for t, _ in groups[g]) for g in labels}
    times = sorted({0.0}.union(*(curve for curve, _ in curves.values())))
    current = dict.fromkeys(labels, 0.0)
    data = []
    for t in times:
        row = []
        for g in labels:
            curve, unfinished = curves[g]
            current[g] = curve.get(t, current[g])
            row.append(None if unfinished and t > followup[g] else current[g])
        data.append(row)
    form = dict(dims=["time", "group"], data=data, axis_info={}, info={"missing_code": None},
                labels={"time": {_label(t): i for i, t in enumerate(times)},
                        "group": {g: i for i, g in enumerate(labels)}})
    log = dict(event_of_interest=interest, competing_event=competing, groups=labels, times=times,
               horizon=horizon, n_samples=len(complete), n_times=len(times), followup=followup,
               retained_ids=[k for k, g in complete if g in curves], dropped_ids=dropped,
               unselected_ids=[k for k, g in complete if g not in curves])
    return {"form": form, "summary": log}
