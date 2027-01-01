"""Unweighted multigroup log-rank comparisons under docs/protocol/form-info.md."""

from fractions import Fraction
from itertools import combinations
import json
import math

INPUTS = {"form": "form"}
OUTPUTS = {"form": "form", "summary": "json"}
PARAMETERS = {
    "time_label": {"type": "string", "required": True},
    "event_label": {"type": "string", "required": True},
    "group_label": {"type": "string", "required": True},
    "group_map": {"type": "string", "required": False},
    "groups": {"type": "string", "required": False},
    "pairwise": {"type": "boolean", "required": False},
    "sample_dim": {"type": "string", "required": False},
    "feature_dim": {"type": "string", "required": False},
}


def _options(params):
    def unique(pairs):
        result = dict(pairs)
        if len(result) != len(pairs):
            raise ValueError("Duplicate group in mapping")
        return result

    def decode(name):
        if not _name(params[name]):
            raise ValueError("Expected JSON text for the group option")
        return json.loads(params[name], object_pairs_hook=unique)

    remap = decode("group_map") if "group_map" in params else {}
    if not isinstance(remap, dict) or any(not _name(k) or not _name(v) for k, v in remap.items()):
        raise ValueError("Supply a JSON object mapping group names to names")
    groups = None
    if "groups" in params:
        groups = decode("groups")
        if (not isinstance(groups, list) or not groups or not all(map(_name, groups))
                or len(set(groups)) != len(groups)):
            raise ValueError("Supply a JSON array of unique nonempty group names")
    pairwise = params.get("pairwise", False)
    if type(pairwise) is not bool:
        raise ValueError("Expected a boolean choice of pairwise tests")
    return remap, groups, pairwise


def _collect(form, params, remap, groups):
    fields = [params.get(key) for key in ("time_label", "event_label", "group_label")]
    data, kept, dropped, excluded = {}, [], [], []
    inverse = None
    for label, (t, e, g) in _selected(form, params, fields):
        if inverse is None:
            feature = params.get("feature_dim", "feature")
            encoding = form["info"].get("encoders", {}).get(feature, {}).get(fields[2], {})
            inverse = {code: key for key, code in encoding.items()}
        if g is not None and inverse and g not in inverse:
            raise ValueError("Unknown group code")
        if None in (t, e, g):
            dropped.append(label)
            continue
        name = inverse[g] if inverse else (str(int(g)) if g == int(g) else str(g))
        name = remap.get(name, name)
        if groups is not None and name not in groups:
            excluded.append(label)
            continue
        data.setdefault(name, []).append((t, int(e)))
        kept.append(label)
    if groups is None:
        groups = sorted(data)
    if len(groups) < 2 or set(groups) != data.keys():
        raise ValueError("Need at least two groups with complete observations in each")
    return groups, data, kept, dropped, excluded


def _test(groups, data):
    # Use the first k-1 components of the zero-sum observed-minus-expected vector.
    df = len(groups) - 1
    at_risk = [len(data[key]) for key in groups]
    by_time = {}
    for i, key in enumerate(groups):
        for t, e in data[key]:
            by_time.setdefault(t, []).append((i, e))
    score = [Fraction() for _ in range(df)]
    cov = [[Fraction() for _ in range(df)] for _ in range(df)]
    for t in sorted(by_time):
        records = by_time[t]
        n = sum(at_risk)
        d = sum(e for _, e in records)
        if 0 < d < n:
            for i, e in records:
                if i < df:
                    score[i] += e
            scale = Fraction(d * (n - d), (n - 1) * n * n)
            for i in range(df):
                score[i] -= Fraction(d * at_risk[i], n)
                for j in range(df):
                    cov[i][j] += scale * at_risk[i] * ((n if i == j else 0) - at_risk[j])
        for i, _ in records:
            at_risk[i] -= 1

    # Accumulate the quadratic form by symmetric elimination with exact pivots.
    statistic = Fraction()
    for i in range(df):
        pivot = cov[i][i]
        if pivot <= 0:
            raise ValueError("No full-rank log-rank contrast for all selected groups")
        statistic += score[i]**2 / pivot
        for j in range(i + 1, df):
            factor = cov[j][i] / pivot
            score[j] -= factor * score[i]
            for k in range(i + 1, df):
                cov[j][k] -= factor * cov[i][k]
    value = float(statistic)
    p = _chi_tail(value, df)
    if not math.isfinite(value) or not 0 <= p <= 1:
        raise ValueError("Invalid test statistic or tail probability")
    return [value, df, p]


def run(inputs, params):
    if not isinstance(inputs, dict) or inputs.keys() != INPUTS.keys():
        raise ValueError("Expected one observation Form")
    if not isinstance(params, dict) or not params.keys() <= PARAMETERS.keys():
        raise ValueError("Unexpected log-rank parameter")
    remap, selected, pairwise = _options(params)
    groups, data, kept, dropped, excluded = _collect(inputs["form"], params, remap, selected)
    comparisons = [("overall", groups)]
    if pairwise and len(groups) > 2:
        comparisons.extend((a + " vs " + b, [a, b]) for a, b in combinations(groups, 2))
    labels = {name: i for i, (name, _) in enumerate(comparisons)}
    if len(labels) != len(comparisons):
        raise ValueError("Ambiguous pairwise comparison labels")
    rows = [_test(group, data) for _, group in comparisons]
    output = dict(dims=["comparison", "statistic"], data=rows, axis_info={},
                  info={"missing_code": None, "representation": "logrank_test"},
                  labels={"comparison": labels, "statistic": {"chi2": 0, "df": 1, "P": 2}})
    details = {g: dict(n=len(data[g]), n_events=sum(e for _, e in data[g])) for g in groups}
    log = dict(groups=groups, groups_summary=details, group_map=remap or None, n_total=len(kept),
               n_events=sum(item["n_events"] for item in details.values()), retained_ids=kept,
               dropped_ids=dropped, excluded_ids=excluded, adjustment="none",
               time_label=params["time_label"], event_label=params["event_label"], group_label=params["group_label"],
               comparisons=[dict(name=label, groups=names, chi2=v[0], df=v[1], P=v[2])
                            for (label, names), v in zip(comparisons, rows, strict=True)])
    return {"form": output, "summary": log}
