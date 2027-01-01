"""Write one numeric Form as delimited text under docs/protocol/operator.md."""

import csv
import io
import sys


INPUTS = {"form": "form"}
OUTPUTS = {"text": "text", "summary": "json"}
PARAMETERS = {
    "format": {"type": "string", "required": False},
    "missing": {"type": "string", "required": False},
    "row_key": {"type": "string", "required": False},
    "include_labels": {"type": "boolean", "required": False},
}
_GLOBAL = {"missing_code", "representation", "transform", "encoders", "method",
           "normal_score", "lower", "upper", "ploidy", "alphabet"}


def _name(value):
    if type(value) is not str or not value.strip() or "\0" in value:
        return False
    try:
        value.encode("utf-8")
    except UnicodeError:
        return False
    return True


def _ordered(index, size):
    if (not isinstance(index, dict) or len(index) != size
            or any(not _name(k) or type(v) is not int for k, v in index.items())
            or set(index.values()) != set(range(size))):
        raise ValueError("Each position must have one unique nonempty label")
    return sorted(index, key=index.get)


def _matrix(form):
    if not isinstance(form, dict) or form.keys() != {"dims", "data", "labels", "info", "axis_info"}:
        raise ValueError("Expected a numeric matrix Form")
    dims, rows, labels = form["dims"], form["data"], form["labels"]
    info, axes = form["info"], form["axis_info"]
    if (not isinstance(dims, list) or len(dims) != 2 or not all(map(_name, dims)) or dims[0] == dims[1]
            or not isinstance(labels, dict) or set(labels) != set(dims)
            or not isinstance(axes, dict) or not axes.keys() <= labels.keys()
            or not isinstance(info, dict) or info.get("missing_code", False) is not None):
        raise ValueError("Invalid Form axes or missing marker")
    if not isinstance(rows, list) or not rows or not isinstance(rows[0], list) or not rows[0]:
        raise ValueError("Expected a nonempty matrix")
    width = len(rows[0])
    seen = set()
    for dim, size in zip(dims, (len(rows), width), strict=True):
        keys = axes.get(dim, [])
        if not isinstance(keys, list):
            raise ValueError("Expected annotation names")
        for key in keys:
            if (not _name(key) or key in seen or key in _GLOBAL
                    or not isinstance(info.get(key), list) or len(info[key]) != size
                    or any(isinstance(v, (dict, list)) for v in info[key])):
                raise ValueError("Conflicting or misaligned axis annotation")
            seen.add(key)
    names = _ordered(labels[dims[0]], len(rows))
    columns = _ordered(labels[dims[1]], width)
    return dims, rows, names, columns


def run(inputs, params):
    if not isinstance(inputs, dict) or inputs.keys() != INPUTS.keys():
        raise ValueError("Expected one Form")
    if not isinstance(params, dict) or not params.keys() <= PARAMETERS.keys():
        raise ValueError("Unexpected parameter")
    fmt = params.get("format", "auto")
    include = params.get("include_labels", True)
    if not isinstance(fmt, str) or type(include) is not bool:
        raise ValueError("Invalid table option")
    fmt = fmt.lower().removeprefix(".")
    if fmt == "auto":
        fmt = "csv"
    if fmt not in ("csv", "tsv"):
        raise ValueError("Choose CSV, TSV or auto")
    form = inputs["form"]
    dims, rows, names, columns = _matrix(form)
    missing_style = params.get("missing", "nan")
    if missing_style not in ("nan", "empty"):
        raise ValueError("Use nan or empty for missing cells")
    token = "" if missing_style == "empty" else "nan"
    heading = dims[0]
    selected = "row_key" in params
    if selected:
        heading = params["row_key"]
        if (not include or not _name(heading) or heading != heading.strip()
                or heading not in form["axis_info"].get(dims[0], []) or heading in columns):
            raise ValueError("Select a row annotation with a distinct header and include labels")
        names = form["info"][heading]
        if not all(map(_name, names)) or len(set(names)) != len(names):
            raise ValueError("Row identifiers must be distinct nonempty text")
        encoders = form["info"].get("encoders", {})
        if (not isinstance(encoders, dict) or not isinstance(encoders.get(dims[0], {}), dict)
                or heading in encoders.get(dims[0], {})):
            raise ValueError("Require literal row identifiers without category encoding")
    stream = io.StringIO(newline="")
    writer = csv.writer(stream, delimiter="\t" if fmt == "tsv" else ",", lineterminator="\r\n")
    if include:
        if heading.startswith("\ufeff"):
            raise ValueError("Leading byte order mark would obscure the first axis name")
        writer.writerow([heading, *columns])
    missing = 0
    for i, row in enumerate(rows):
        if (not isinstance(row, list) or len(row) != len(columns)
                or any(v is not None and (type(v) not in (int, float)
                       or not -sys.float_info.max <= v <= sys.float_info.max) for v in row)):
            raise ValueError("Expected rectangular finite numeric data or null")
        missing += row.count(None)
        # Keep integer spelling and the shortest round-trip binary64 representation.
        writer.writerow(([names[i]] if include else []) + [token if v is None else v for v in row])
    log = dict(format=fmt, rows=len(rows), columns=len(columns), missing=missing, missing_token=token,
               labels_included=include, omitted_dimensions=dims[1:] if include else dims[:],
               omitted_info=sorted(form["info"]), omitted_axis_info={k: v[:] for k, v in form["axis_info"].items()})
    if selected:
        # The first column now carries the selected annotation in place of positional labels.
        log.update(row_key=heading, omitted_dimensions=dims[:], omitted_labels=[dims[0]])
        log["omitted_info"].remove(heading)
        omitted = log["omitted_axis_info"]
        omitted[dims[0]].remove(heading)
        if not omitted[dims[0]]:
            del omitted[dims[0]]
    return {"text": stream.getvalue(), "summary": log}
