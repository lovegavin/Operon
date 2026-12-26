"""Log-normalize a count panel against full sample totals, not the panel subtotal."""

from math import isfinite, log1p


INPUTS = {"form": "form"}
PARAMETERS = {"target": {"type": "integer", "required": True}}
OUTPUTS = {"form": "form", "summary": "json"}


def run(inputs, params):
    form, target = inputs["form"], params["target"]
    if type(target) is not int or not 1 <= target <= 10**9:
        raise ValueError("Expected a positive integer scale up to one billion")
    if form["dims"] != ["sample", "feature"] or "total" not in form["axis_info"].get("sample", []):
        raise ValueError("Attach the full count total to each sample")
    info = dict(form["info"])
    if "transform" in info or any(key in info for key in ("method", "normal_score", "lower", "upper")):
        raise ValueError("Expected source counts without info.transform or its parameters")
    if info.get("representation") != "counts":
        raise ValueError("Requires info.representation=counts and no info.transform. "
                         "Confirm the source before setting representation=counts in the reader")
    del info["representation"]
    rows, totals = [], []
    for row, raw in zip(form["data"], form["info"]["total"], strict=True):
        if isinstance(raw, str) and raw.isascii() and raw.isdecimal() and len(raw) <= 16:
            raw = int(raw)
        if type(raw) is not int or not 0 < raw <= 2**53 - 1:
            raise ValueError("Invalid sample total")
        if any(type(v) not in (int, float) or not 0 <= v <= raw
               or not isfinite(v) or int(v) != v for v in row) or sum(map(int, row)) > raw:
            raise ValueError("Expected nonnegative counts within the full sample total")
        totals.append(raw)
        rows.append([round(log1p(target * int(value) / raw), 8) for value in row])
    # Keep only encodings of unchanged annotations (docs/protocol/form-info.md).
    encoders = {}
    mappings = info.pop("encoders", {})
    if not isinstance(mappings, dict) or any(not isinstance(v, dict) for v in mappings.values()):
        raise ValueError("Invalid info.encoders")
    for dim, entries in mappings.items():
        names = set(form["axis_info"].get(dim, ()))
        retained = {key: value for key, value in entries.items() if key in names}
        if retained:
            encoders[dim] = retained
    if encoders:
        info["encoders"] = encoders
    for key in ("alphabet", "ploidy"):
        info.pop(key, None)
    info["transform"] = "spatial.normalize"
    return {"form": dict(form, data=rows, info=info),
            "summary": {"scale": target, "samples": len(rows), "features": len(rows[0]),
                        "min_total": min(totals), "max_total": max(totals)}}
