"""Read-only comparisons of verified run records under docs/protocol/capsule-run.md."""

from collections import Counter
from fractions import Fraction
from math import comb
import math
from sys import float_info

from .analysis import _encode, _revision_changes
from .graphs.bindings import _identity
from .capsules.interpreter import port_digests


def _partition(before, after):
    # Count co-membership discrepancies without choosing a numbering for the clusters.
    def pairs(items):
        return sum(comb(n, 2) for n in Counter(items).values())

    left, right = pairs(before), pairs(after)
    both = pairs(zip(before, after, strict=True))
    total = comb(len(before), 2)
    numerator = 2 * (both * total - left * right)
    denominator = (left + right) * total - 2 * left * right
    return dict(adjusted_rand_index=numerator / denominator if denominator else 1.0,
                changed_pairs=left + right - 2 * both, total_pairs=total,
                changed_labels=sum(a != b for a, b in zip(before, after, strict=True)))


def _difference(number):
    # Keep whole differences exact even when the nearest double is a different integer.
    if number.denominator == 1 and number >= 2**53:
        return number.numerator if number <= float_info.max else str(number)
    # A valid pair of finite JSON numbers can have a difference beyond binary64.
    try:
        value = float(number)
    except OverflowError:
        return str(number)
    return value if math.isfinite(value) else str(number)


def _coordinates(form, annotation):
    if not isinstance(form, dict) or form.get("dims") != ["sample", "feature"]:
        return None
    data, labels = form["data"], form["labels"]
    columns = labels.get("feature", {})
    if annotation is not None:
        if annotation not in form["axis_info"].get("sample", ()):
            return None
        ids = form["info"].get(annotation)
        if not isinstance(ids, list) or not all(isinstance(key, str) and key.strip() for key in ids):
            return None
        rows = {name: i for i, name in enumerate(ids)}
        if len(rows) != len(ids):
            return None
    else:
        rows = labels.get("sample", {})
    if (not rows or not columns or set(rows.values()) != set(range(len(data))) or len(rows) != len(data)
            or set(columns.values()) != set(range(len(columns)))
            or any(not isinstance(row, list) or len(row) != len(columns) for row in data)):
        return None
    return rows, columns


def _aligned_metadata(form, rows, columns):
    info = dict(form["info"])
    for axis, labels in (("sample", rows), ("feature", columns)):
        order = [labels[k] for k in sorted(labels)]
        for name in form["axis_info"].get(axis, ()):
            info[name] = [info[name][i] for i in order]
    return info


def _sample_first(form):
    if form["dims"] == ["feature", "sample"]:
        return dict(form, dims=["sample", "feature"], data=[list(row) for row in zip(*form["data"], strict=True)])
    return form


def _audit(before, after, *, partition=False, sample_key=None):
    """Align by spot, a specified sample annotation or the Form's actual axis labels."""
    if before is None or after is None:
        return {"state": "not_retained"}
    spots = partition or any("spot" in f.get("axis_info", {}).get("sample", ()) for f in (before, after))
    key = "spot" if spots else sample_key
    transposed = before["dims"] != after["dims"]
    before, after = _sample_first(before), _sample_first(after)
    axes = [_coordinates(f, key) for f in (before, after)]
    if not all(axes):
        return {"state": "unaligned", "annotation": key}
    (old, a), (new, b) = axes
    result = dict(row_key="spot" if spots else "annotation" if sample_key else "sample_label",
                  annotation=key, transposed=transposed,
                  samples_added=len(new.keys() - old.keys()), samples_removed=len(old.keys() - new.keys()),
                  features_added=len(b.keys() - a.keys()), features_removed=len(a.keys() - b.keys()))
    if old.keys() != new.keys() or a.keys() != b.keys():
        return dict(result, state="different_axes")
    result.update(state="aligned", samples_reordered=old != new, features_reordered=a != b,
                  cells=len(old) * len(a))
    x_info, y_info = _aligned_metadata(before, old, a), _aligned_metadata(after, new, b)
    result["binding_changes"] = before["axis_info"] != after["axis_info"]
    result["metadata_changes"] = [k for k in sorted(x_info.keys() | y_info.keys())
                                  if k not in x_info or k not in y_info or _encode(x_info[k]) != _encode(y_info[k])]
    if partition and a == b == {"cluster": 0}:
        left = [before["data"][old[k]][0] for k in old]
        right = [after["data"][new[k]][0] for k in old]
        if all(type(v) is int and v >= 0 for v in left + right):
            return dict(result, partition=_partition(left, right))
        return dict(result, state="invalid_partition")
    missing = different = compared = nonzero = 0
    largest = relative = 0
    for key, i in old.items():
        x, y = before["data"][i], after["data"][new[key]]
        for field, j in a.items():
            left, right = x[j], y[b[field]]
            if left is None or right is None:
                missing += left is not right
                continue
            if type(left) not in (float, int) or type(right) not in (float, int):
                return dict(result, state="non_numeric")
            compared += 1
            nonzero += bool(left)
            if left != right:
                different += 1
                delta = abs(Fraction(left) - Fraction(right))
                largest = max(largest, delta)
                if left:
                    relative = max(relative, delta / abs(Fraction(left)))
    return dict(result, compared=compared, missingness_changes=missing, different_values=different,
                max_abs=_difference(largest), max_relative_nonzero_base=_difference(relative) if nonzero else None)


def _header(record):
    return dict(capsule_id=record["capsule_id"], run_id=record["run_id"], revision=record["revision"],
                retain_forms=record.get("retain_forms", False), reused_steps=record.get("reused_steps", 0),
                result_sha256=record["result_sha256"])


def snapshot(graph, raw, operators, record):
    types = {(n["id"], port): kind for n in graph["nodes"]
             for port, kind in operators[_identity(n["operator"])][0]["outputs"].items()}
    return graph, raw, record, types


def trace(baseline, selected, *, sample_key=None):
    """Compare like-named ports. Trace only connections carrying a changed digest."""
    base_graph, base_raw, base_record, base_types = baseline
    graph, raw, record, types = selected
    changes = _revision_changes(base_graph, graph)
    raw_changes = {name for name in base_raw.keys() | raw.keys() if base_raw.get(name) != raw.get(name)}
    old = {step["id"]: step for step in base_record["steps"]}
    new = {step["id"]: step for step in record["steps"]}
    old_nodes, nodes = ({n["id"]: n for n in g["nodes"]} for g in (base_graph, graph))
    changed, rows = set(), []
    for name in dict.fromkeys([*new, *old]):
        a, b = old.get(name), new.get(name)
        before, after = (port_digests(step) if step else {} for step in (a, b))
        differences = []
        for port in sorted(before.keys() | after.keys()):
            first, last = before.get(port), after.get(port)
            if first == last:
                continue
            changed.add(name + "." + port)
            detail = dict(port=port, before_sha256=first, after_sha256=last,
                          before_type=base_types.get((name, port)), after_type=types.get((name, port)))
            if base_types.get((name, port)) == types.get((name, port)) == "form":
                op = b["operator"]
                partition = (op == a["operator"] and op["library_id"] == "operonsi-spatial"
                             and op["operator_id"] == "spatial.partition" and port == "assignments")
                if op != a["operator"]:
                    detail["audit"] = {"state": "different_operators"}
                elif op["library_id"] == "operonsi-spatial" and op["operator_id"] == "spatial.neighbors":
                    detail["audit"] = {"state": "index_references"}
                else:
                    detail["audit"] = _audit(a["outputs"].get(port), b["outputs"].get(port),
                                             partition=partition, sample_key=sample_key)
            differences.append(detail)
        rows.append(dict(id=name, presence="both" if a and b else "added" if b else "removed",
                         binding_changed=not a or not b or any(
                             a[k] != b[k] for k in ("operator", "metadata_sha256", "source_sha256")),
                         ports=differences))
    first_steps = []
    for row in rows:
        # Follow the selected DAG; use the original DAG for deleted nodes.
        name = row["id"]
        node = nodes[name] if name in nodes else old_nodes[name]
        refs = set(node["inputs"].values())
        row["upstream"] = sorted(refs & changed)
        row["raw_inputs"] = sorted(key for key in raw_changes if "input." + key in refs)
        if row["ports"] and not row["upstream"]:
            first_steps.append(row["id"])
    left, right = base_record["result"], record["result"]
    files = sorted(name for name in left.keys() | right.keys()
                   if name not in left or name not in right or _encode(left[name]) != _encode(right[name]))
    return dict(base=_header(base_record), selected=_header(record), changes=changes, sample_key=sample_key,
                raw_input_changes=sorted(raw_changes), steps=rows, first_steps=first_steps,
                changed_results=files, result_match=base_record["result_sha256"] == record["result_sha256"])
