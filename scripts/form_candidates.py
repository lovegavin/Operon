"""Prepare standalone candidate modules per docs/protocol/operator-library.md."""

import ast
from copy import deepcopy
import inspect

from operonsi.capsules import interpreter
from operonsi.capsules.sources import check_imports
from operonsi.graphs.bindings import validate_declaration


VERSIONS = {
    ("operonsi-seed", "2.7.1"): "2.7.2-rc.1",
    ("operonsi-spatial", "1.4.1"): "1.4.2-rc.1",
    ("tables", "1.4.2"): "1.4.3-rc.1",
}


def _check_matrix_input(form):
    from sys import float_info

    if not isinstance(form, dict) or form.keys() != {"dims", "data", "labels", "info", "axis_info"}:
        raise ValueError("Expected a numeric matrix Form")
    dims, data, labels = form["dims"], form["data"], form["labels"]
    info, axes = form["info"], form["axis_info"]
    if (not isinstance(dims, list) or len(dims) != 2 or not all(isinstance(d, str) and d for d in dims)
            or dims[0] == dims[1] or not isinstance(labels, dict) or labels.keys() != set(dims)
            or not isinstance(axes, dict) or not axes.keys() <= set(dims)):
        raise ValueError("Invalid Form axes")
    if not isinstance(info, dict) or info.get("missing_code", False) is not None:
        raise ValueError("Expected info.missing_code=null")
    if not isinstance(data, list) or not data or not isinstance(data[0], list) or not data[0]:
        raise ValueError("Expected a nonempty numeric matrix")
    width = len(data[0])
    for row in data:
        if not isinstance(row, list) or len(row) != width:
            raise ValueError("Inconsistent row width")
        for x in row:
            if x is not None and (type(x) not in (int, float) or not -float_info.max <= x <= float_info.max):
                raise ValueError("Expected finite numbers or null")
    bound = set()
    for axis, size in zip(dims, (len(data), width), strict=True):
        index = labels[axis]
        if (not isinstance(index, dict) or len(index) != size
                or not all(isinstance(k, str) and type(i) is int for k, i in index.items())
                or set(index.values()) != set(range(size))):
            raise ValueError("Invalid label positions")
        names = axes.get(axis, [])
        if not isinstance(names, list):
            raise ValueError("Expected a list of axis annotations")
        for name in names:
            if (not isinstance(name, str) or name in bound or not isinstance(info.get(name), list)
                    or len(info[name]) != size or any(isinstance(x, (dict, list)) for x in info[name])):
                raise ValueError("Invalid axis annotation")
            bound.add(name)


def candidate(key, pair):
    """Derive a new identity from an exact approved base without changing runtime trust."""
    interpreter.check_trusted({key: pair})
    metadata, source = pair
    new = key[0], VERSIONS[key[:2]], key[2]
    if interpreter.has_approved_identity(new):
        raise ValueError("A reviewed identity cannot be regenerated as a candidate")
    fields = dict(deepcopy(metadata), library_version=new[1])
    validate_declaration(fields)
    ports = sorted(k for k, v in fields["inputs"].items() if v == "form")
    if ports:
        tree = ast.parse(source)
        entry, = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "run"]
        if (entry.args.args[0].arg != "inputs" or entry.decorator_list or "_check_matrix_input" in source
                or entry.body[0].lineno <= entry.lineno):
            raise ValueError("Unexpected entry module")
        lines = source.splitlines(keepends=True)
        calls = "".join(f"    _check_matrix_input(inputs.get({port!r}))\n" for port in ports)
        lines.insert(entry.body[0].lineno - 1, calls)
        source = "".join(lines).rstrip() + "\n\n\n" + inspect.getsource(_check_matrix_input)
    check_imports(ast.parse(source), assets=fields["assets"])
    return new, (fields, source)
