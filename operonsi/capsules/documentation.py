"""Freeze and inspect operator.md entries under docs/protocol/capsule.md."""

from __future__ import annotations

import csv
import io
import re

from ..graphs.bindings import reference_key


_USAGE = "## 用途与用法 / Purpose and usage"
_INFO = "## Form.info"
_HEADER = "| Key | Axis | Meaning and use | 含义与用法 |"
_DIVIDER = "| --- | --- | --- | --- |"
_NONE = "无适用关键字。 / No Form.info keywords apply."
_ROW = re.compile(r"\| `([a-z][a-z0-9_]*)` \| (-|[a-z][a-z0-9_]*) \| ([^|\n]+) \| ([^|\n]+) \|")
_ACTIONS = {"depends": "依赖或检查 / Depends on or checks", "writes": "写入 / Writes",
            "updates": "更新 / Updates", "removes": "失效时移除 / Removes when obsolete"}


def _mentioned(text):
    return set(re.findall(r"(?<![\w.])info\.([a-z][a-z0-9_]*)", text))


def _heading(key):
    library, release, name = key
    return f"# `{library}@{release}:{name}`"


def _has_form(metadata):
    return any("form" in metadata[side].values() for side in ("inputs", "outputs"))


def _ports(ports):
    return ", ".join(f"`{name}` ({kind})" for name, kind in sorted(ports.items())) or "—"


def _usage(metadata, hints):
    from ..graphs.bindings import form_counts

    counts = form_counts(metadata)
    yield f"- Form 输入 / Form inputs — {counts['inputs']}"
    yield f"- Form 输出 / Form outputs — {counts['outputs']}"
    yield "- 输入 / Inputs — " + _ports(metadata["inputs"])
    yield "- 输出 / Outputs — " + _ports(metadata["outputs"])
    for name, spec in sorted(metadata["parameters"].items()):
        status = "必填 / required" if spec["required"] else "选填 / optional"
        yield f"- `{name}` ({spec['type']}, {status})"
        if hint := hints.get(name):
            yield "  " + hint["zh"] + " " + hint["en"]
            if choices := hint.get("choices"):
                yield "  " + ", ".join(f"`{choice['value']}`" for choice in choices)


def _annotations(params, catalog):
    # A matching spelling is a reference for review, never evidence of a unit.
    value = params.get("info_columns")
    if not isinstance(value, str):
        return set()
    try:
        rows = csv.reader(io.StringIO(value.strip(), newline=""), skipinitialspace=True, strict=True)
        fields = next(rows, [])
        if next(rows, None) is not None:
            return set()
    except csv.Error:
        return set()  # Malformed selections are diagnosed by the frozen reader.
    return {field.strip() for field in fields if catalog.get(field.strip(), {}).get("axis") == "sample"}


def _context(graph, operators, actions, catalog):
    """Follow Form ports, including multiple inputs and outputs with arbitrary names."""
    def ports(node, key, side):
        for port, kind in operators[key][0][side].items():
            if kind == "form":
                yield node["inputs"][port] if side == "inputs" else node["id"] + "." + port

    required = {}
    for node in reversed(graph["nodes"]):
        key = reference_key(node["operator"])
        use = actions[key]
        if not use:
            continue
        needed = use["depends"].copy()
        for port in ports(node, key, "outputs"):
            needed.update(required.get(port, set()) - use["writes"])
        for source in ports(node, key, "inputs"):
            required.setdefault(source, set()).update(needed)

    carried, uses = {}, {}
    for node in graph["nodes"]:
        key = reference_key(node["operator"])
        use = actions[key]
        if not use:
            continue
        name = key[2]
        keys = set()
        for source in ports(node, key, "inputs"):
            keys.update(carried.get(source, ()))
        if name in ("spatial.partition", "spatial.agreement", "spatial.neighbors"):
            keys = use["depends"]
        for port in ports(node, key, "outputs"):
            if name == "operonsi-seed.read_table":
                keys = _annotations(node["params"], catalog) & required.get(port, set())
            if name in ("spatial.partition", "spatial.agreement", "spatial.neighbors", "operonsi-seed.describe"):
                carried[port] = use["writes"].copy()
            else:
                carried[port] = (keys - use["removes"]) | use["writes"]
            if name == "operonsi-seed.read_table" and node["params"].get("representation") != "counts":
                carried[port].discard("representation")
        uses.setdefault(key, set()).update(keys)
    return uses


def _markdown(key, metadata, help_text, actions, context, catalog):
    purpose, behavior, hints = help_text
    lines = [_heading(key), "", _USAGE, ""]
    if purpose:
        lines.extend([purpose["zh"], "", purpose["en"]])
    else:
        lines.extend(["按以下声明连接输入、设置参数并选择输出。具体计算行为未经核对。",
                      "Connect inputs, set parameters and select outputs as declared below. "
                      "The computation has not been reviewed."])
    lines.extend(["", *_usage(metadata, hints), "", _INFO, ""])
    if not _has_form(metadata):
        lines.append(_NONE)
    else:
        if behavior:
            lines.extend([behavior["zh"], "", behavior["en"]])
            names = set().union(*actions.values())
            lines.append("")
            for action, label in _ACTIONS.items():
                if fields := actions[action]:
                    lines.append("- " + label + " — " + ", ".join(f"`info.{k}`" for k in sorted(fields)))
            related = context | _mentioned(behavior["zh"]) | _mentioned(behavior["en"])
            if extra := related - names:
                lines.append("- 图中传递或说明举例 / Context and examples — " +
                             ", ".join(f"`info.{k}`" for k in sorted(extra)))
            names |= related
        else:
            names = set(catalog)
            lines.extend(["此算子的关键字用法未经核对。下表仅供查阅。",
                          "Keyword usage has not been reviewed for this operator. The table is for reference only."])
        lines.extend(["", "整表属性以 `-` 表示。列名本身不能证明含义或单位。",
                      "A dash denotes a Form-wide property. A column name alone proves neither meaning nor unit.",
                      "", _HEADER, _DIVIDER])
        if not names or not names <= catalog.keys():
            raise ValueError("Missing operator keyword definition")
        for name in sorted(names):
            row = catalog[name]
            lines.append(f"| `{name}` | {row['axis'] or '-'} | {row['en']} | {row['zh']} |")
    return "\n".join([*lines, ""])


def build(graph, operators, *, originals=None):
    # Only the builder consults the reviewed descriptions and the official table.
    from .. import _form_info, form_info_help, operator_help
    from .interpreter import check_trusted

    reviewed = {}
    for key, pair in operators.items():
        try:
            check_trusted({key: pair})
        except ValueError:
            reviewed[key] = None, None, {}
        else:
            reviewed[key] = operator_help.reviewed(key)
    catalog = {}
    if any(_has_form(pair[0]) for pair in operators.values()):
        catalog = _form_info.catalog()
        # Older, explicitly selected releases can still name a retired property.
        if hasattr(_form_info, "retired"):
            catalog.update(_form_info.retired())
    actions = {key: form_info_help.usage(key) if help_text[1] else None for key, help_text in reviewed.items()}
    context = _context(graph, operators, actions, catalog)
    documents = {}
    for key, (metadata, _) in operators.items():
        text = (originals or {}).get(key)
        if text is None:
            text = _markdown(key, metadata, reviewed[key], actions[key], context.get(key, set()), catalog)
        elif actions[key]:
            # Keep the delivered explanation and add only the definitions needed in this graph.
            check(key, metadata, text, {})
            heading = "\n\n" + _HEADER + "\n" + _DIVIDER + "\n"
            body, _, rows = text.partition(heading)
            names = {line.split("`")[1] for line in rows.splitlines()}
            extra = context.get(key, set()) - names
            if extra:
                body += "\n- 图中传递 / Graph context — " + ", ".join(f"`info.{k}`" for k in sorted(extra))
            if not names | extra <= catalog.keys():
                raise ValueError("Missing operator keyword definition")
            text = body + heading + "".join(
                f"| `{name}` | {catalog[name]['axis'] or '-'} | {catalog[name]['en']} | {catalog[name]['zh']} |\n"
                for name in sorted(names | extra))
        documents[key] = text
    return documents


def check(key, metadata, text, definitions):
    """Check structure and agreement inside this plan, independent of today's definitions."""
    if type(text) is not str or "\x00" in text or "\r" in text or not text.endswith("\n"):
        raise ValueError("Invalid operator description")
    heading = _heading(key) + "\n\n" + _USAGE + "\n\n"
    usage, section, info = text.partition("\n\n" + _INFO + "\n\n")
    if not section or not usage.startswith(heading) or not usage[len(heading):].strip():
        raise ValueError("Missing or mismatched operator description")
    if not _has_form(metadata):
        if info != _NONE + "\n":
            raise ValueError("Unexpected Form keywords")
        return
    behavior, table, rows = info.partition("\n\n" + _HEADER + "\n" + _DIVIDER + "\n")
    if not behavior.strip() or not table or not rows:
        raise ValueError("Missing Form keyword excerpt")
    seen = set()
    for line in rows.removesuffix("\n").split("\n"):
        row = _ROW.fullmatch(line)
        if not row or not all(value.strip() for value in row.groups()):
            raise ValueError("Invalid Form keyword definition")
        name, *meaning = row.groups()
        if name in seen or definitions.setdefault(name, meaning) != meaning:
            raise ValueError("Duplicate or inconsistent Form keyword definition")
        seen.add(name)
    if not _mentioned(behavior) <= seen:
        raise ValueError("Missing referenced Form keyword definition")
