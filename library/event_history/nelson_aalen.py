"""Sequential tied-event cumulative hazard under docs/protocol/form-info.md."""

from itertools import chain
import math

INPUTS = {"form": "form"}
OUTPUTS = {"form": "form", "summary": "json"}
PARAMETERS = {
    "time_label": {"type": "string", "required": True},
    "event_label": {"type": "string", "required": True},
    "sample_dim": {"type": "string", "required": False},
    "feature_dim": {"type": "string", "required": False},
}


def _collect(form, params):
    fields = [params.get(key) for key in ("time_label", "event_label")]
    counts, kept, dropped = {}, [], []
    for label, (t, e) in _selected(form, params, fields):
        if t is None or e is None:
            dropped.append(label)
            continue
        kept.append(label)
        group = counts.setdefault(float(t) if t else 0.0, [0, 0])
        group[int(e)] += 1
    if not kept or not any(e for _, e in counts.values()):
        raise ValueError("At least one observed event is required")
    return counts, kept, dropped


def _time_text(t):
    # Never merge adjacent binary64 times in the output index.
    return str(int(t)) if t.is_integer() and t < 1e16 else repr(t)


def run(inputs, params):
    if not isinstance(inputs, dict) or inputs.keys() != INPUTS.keys():
        raise ValueError("Expected one observation Form")
    if not isinstance(params, dict) or not params.keys() <= PARAMETERS.keys():
        raise ValueError("Unexpected event history parameter")
    counts, kept, dropped = _collect(inputs["form"], params)
    ordered = sorted(counts)
    at_risk, rows, total_events = len(kept), [], 0
    hazard, variance = 0.0, 0.0
    for time in ordered:
        censored, events = counts[time]
        # Within a tie follow the sequential risk sets, then remove censored observations.
        if events:
            risk_sets = range(at_risk, at_risk-events, -1)
            hazard = math.fsum(chain([hazard], (1/r for r in risk_sets)))
            variance = math.fsum(chain([variance], (1/r**2 for r in risk_sets)))
        rows.append([at_risk, events, hazard, math.sqrt(variance)])
        total_events += events
        at_risk -= events + censored
    labels = {_time_text(x): i for i, x in enumerate(ordered)}
    if len(labels) != len(ordered):
        raise ValueError("Ambiguous time labels")
    output = dict(dims=["time", "statistic"], data=rows, info={"missing_code": None}, axis_info={},
                  labels={"time": labels, "statistic": {"n_risk": 0, "n_event": 1, "cumhaz": 2, "se": 3}})
    log = dict(n=len(kept), n_events=total_events, n_times=len(ordered), times=ordered,
               cumhaz=[r[2] for r in rows], retained_ids=kept, dropped_ids=dropped,
               time_label=params["time_label"], event_label=params["event_label"], ties="sequential")
    return {"form": output, "summary": log}
