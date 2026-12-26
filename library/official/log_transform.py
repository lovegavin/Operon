"""Logarithmic transform of finite values with a positive pseudocount."""

from fractions import Fraction
from math import e, fsum, isqrt, log, log1p
from statistics import mean, pstdev
from struct import pack, unpack
from sys import float_info


PARAMETERS = {
    "base": {"type": "string", "required": False},
    "pseudocount": {"type": "number", "required": False},
}
OUTPUTS = {"form": "form", "summary": "json"}


def _number(value):
    return type(value) in (int, float) and -float_info.max <= value <= float_info.max


def _matrix(form):
    if not isinstance(form, dict):
        raise ValueError("Expected a numeric matrix Form")
    dims, labels, rows = form.get("dims"), form.get("labels"), form.get("data")
    info, axes = form.get("info", {}), form.get("axis_info", {})
    if (not isinstance(dims, list) or len(dims) != 2 or not all(isinstance(d, str) and d for d in dims)
            or dims[0] == dims[1] or not isinstance(labels, dict) or labels.keys() != set(dims)):
        raise ValueError("Expected two distinct labeled dimensions")
    if (not isinstance(rows, list) or not rows or not isinstance(rows[0], list) or not rows[0]
            or any(not isinstance(row, list) or len(row) != len(rows[0]) for row in rows)):
        raise ValueError("Expected a non-empty rectangular matrix")
    if not isinstance(info, dict) or not isinstance(axes, dict) or not axes.keys() <= set(dims):
        raise ValueError("Invalid Form metadata")
    if info.get("missing_code") is not None or any(x is not None and not _number(x) for row in rows for x in row):
        raise ValueError("Use finite numbers and null for missing values")
    bound = set()
    for dim, size in zip(dims, (len(rows), len(rows[0]))):
        mapping = labels[dim]
        if (not isinstance(mapping, dict) or len(mapping) != size
                or any(type(i) is not int for i in mapping.values()) or set(mapping.values()) != set(range(size))):
            raise ValueError(f"Invalid labels for {dim}")
        fields = axes.get(dim, [])
        if not isinstance(fields, list):
            raise ValueError(f"Invalid axis metadata for {dim}")
        for field in fields:
            if (not isinstance(field, str) or field in bound or not isinstance(info.get(field), list)
                    or len(info[field]) != size or any(isinstance(x, list) for x in info[field])):
                raise ValueError(f"Invalid axis field for {dim}")
            bound.add(field)
    return dims, rows


def _float32(value):
    try:
        result, = unpack("!f", pack("!f", value))
    except OverflowError as error:
        raise ValueError("Result exceeds the finite float32 range") from error
    if not _number(result):
        raise ValueError("Non-finite result")
    return result


def _derived(form, data, **updates):
    axes = form.get("axis_info", {})
    info = dict(form.get("info", {}))
    bound = {field for fields in axes.values() for field in fields}
    reserved = {"ploidy", "alphabet", "representation", "missing_code", "encoders"}
    conflicts = bound & (reserved | updates.keys())
    if conflicts:
        raise ValueError(f"Reserved axis annotations: {sorted(conflicts)}")
    for field in ("representation", "ploidy", "alphabet", "transform", "lower", "upper", "method", "normal_score"):
        if field not in bound:
            info.pop(field, None)
    retained = {}
    encoders = info.pop("encoders", {})
    if not isinstance(encoders, dict):
        raise ValueError("Invalid encoders")
    for dim, fields in encoders.items():
        if not isinstance(fields, dict):
            raise ValueError("Invalid encoders")
        keep = {name: value for name, value in fields.items() if name in axes.get(dim, [])}
        if keep:
            retained[dim] = keep
    if retained:
        info["encoders"] = retained
    info.update(missing_code=None, **updates)
    return dict(form, info=info, data=data)


def _stats(values):
    if not values:
        return dict.fromkeys(("min", "max", "mean", "std", "q25", "q50", "q75"))
    ordered = sorted(values)

    def quartile(k):
        index, remainder = divmod((len(ordered) - 1) * k, 4)
        if not remainder:
            return ordered[index]
        low, high = Fraction(ordered[index]), Fraction(ordered[index + 1])
        value = ((4 - remainder) * low + remainder * high) / 4
        rounded = float(value)
        return value.numerator if value.denominator == 1 and value.numerator != rounded else rounded

    center, spread = mean(values), pstdev(values)
    if abs(center) >= 2**53 or spread >= 2**53:
        # The input denominators are powers of two, so the largest is
        # a common unit for integer arithmetic without rounding any cell.
        unit = max(x.as_integer_ratio()[1] for x in values)
        total = squares = 0
        for x in values:
            n, d = x.as_integer_ratio()
            scaled = n * (unit // d)
            total += scaled
            squares += scaled * scaled
        divisor = unit * len(values)
        whole, remainder = divmod(total, divisor)
        if not remainder and whole != center:
            center = whole
        if spread >= 2**53:
            squared, remainder = divmod(len(values) * squares - total * total, divisor**2)
            root = isqrt(squared)
            if not remainder and root * root == squared and root != spread:
                spread = root
    return {"min": ordered[0], "max": ordered[-1], "mean": center, "std": spread,
            "q25": quartile(1), "q50": quartile(2), "q75": quartile(3)}


def run(inputs, params):
    form = inputs["form"]
    _, rows = _matrix(form)
    base_input = params.get("base", "2")
    pseudocount = params.get("pseudocount", 1.0)
    if base_input not in ("2", "10", "e"):
        raise ValueError("base must be '2', '10' or 'e'")
    if not _number(pseudocount) or pseudocount <= 0:
        raise ValueError("pseudocount must be positive")
    base = e if base_input == "e" else float(base_input)
    log_base = log(base)
    large_offset = type(pseudocount) is int and pseudocount >= 2**53
    data = []
    before, after = [], []
    for row in rows:
        transformed = []
        for x in row:
            if x is None:
                transformed.append(None)
                continue
            before.append(x)
            if x <= -pseudocount:
                transformed.append(None)
                continue
            if pseudocount == 1:
                logarithm = log1p(x)
            else:
                # A large integer must not be rounded before cancellation.
                exact = large_offset or (type(x) is int and abs(x) >= 2**53)
                shifted = Fraction(x) + Fraction(pseudocount) if exact else x + pseudocount
                if shifted > float_info.max:
                    logarithm = log(x / 2 + pseudocount / 2) + log(2)
                elif 0.5 <= shifted <= 1.5:
                    delta = shifted - 1 if exact else fsum((x, pseudocount, -1))
                    logarithm = log1p(delta)
                else:
                    logarithm = log(shifted)
            y = _float32(logarithm / log_base)
            after.append(y)
            transformed.append(y)
        data.append(transformed)
    label = str(pseudocount).removesuffix(".0")
    summary = {"base": base, "base_input": base_input, "pseudocount": pseudocount,
               "formula": f"log_{base:g}(x + {label})",
               "n_valid": len(after), "n_missing": len(rows) * len(rows[0]) - len(after),
               "before": _stats(before), "after": _stats(after)}
    return {"form": _derived(form, data, representation="log_transform"), "summary": summary}
