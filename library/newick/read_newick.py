"""Read one Newick tree into a numeric Form under docs/protocol/operator.md."""

import math
import re


INPUTS = {"text": "text"}
OUTPUTS = {"form": "form", "summary": "json"}
PARAMETERS = {
    "node_dim": {"type": "string", "required": False},
    "field_dim": {"type": "string", "required": False},
}

_LENGTH = re.compile(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?")
_PUNCTUATION = "(),:;"
_FIELDS = ["parent", "branch_length", "depth", "is_leaf"]


def _tokens(text, comments):
    i = 0
    while i < len(text):
        start = i
        c = text[i]
        i += 1
        if c in " \t\r\n":
            continue
        if c in _PUNCTUATION:
            yield c, None
        elif c == "[":
            depth = 1
            while i < len(text) and depth:
                if text[i] == "[":
                    depth += 1
                elif text[i] == "]":
                    depth -= 1
                i += 1
            if depth:
                raise ValueError("Unclosed Newick comment")
            comments.append([start, text[start:i]])
        elif c == "'":
            label = []
            while i < len(text):
                x = text[i]
                i += 1
                if x == "'":
                    if i == len(text) or text[i] != "'":
                        break
                    i += 1
                if not x.isprintable():
                    raise ValueError("Nonprinting character in quoted label")
                label.append(x)
            else:
                raise ValueError("Unclosed quoted label")
            yield "quoted", "".join(label)
        elif c == "]":
            raise ValueError("Unmatched comment delimiter")
        else:
            while i < len(text) and text[i] not in _PUNCTUATION+"[]' \t\r\n":
                i += 1
            value = text[start:i]
            if not value.isprintable():
                raise ValueError("Nonprinting character in label")
            yield "word", value
    yield "end", None


def _read(text):
    # A frame holds completed children whose parent's postorder index is still unknown.
    comments, nodes, groups = [], [], []
    stream = _tokens(text, comments)
    kind, token = next(stream)
    if kind != "(":
        raise ValueError("Expected a Newick descendant list")
    seen = set()
    while True:
        if kind == "(":
            groups.append([])
            kind, token = next(stream)
            continue
        children = []
        if kind == ")":
            if not groups or not groups[-1] or groups[-1][-1] is None:
                raise ValueError("Missing child or unmatched closing parenthesis")
            children = groups.pop()
            kind, token = next(stream)
        name = None
        if kind in ("word", "quoted"):
            name = token.replace("_", " ") if kind == "word" else token
            if not name.strip() or name in seen:
                raise ValueError("Require distinct nonblank node labels")
            seen.add(name)
            kind, token = next(stream)
        elif not children:
            raise ValueError("Expected a named leaf")
        length = None
        if kind == ":":
            kind, token = next(stream)
            if kind != "word" or not _LENGTH.fullmatch(token):
                raise ValueError("Expected decimal branch length")
            length = float(token)
            if not math.isfinite(length) or (length == 0 and re.search("[1-9]", token.lower().split("e")[0])):
                raise ValueError("Branch length outside finite binary64 range")
            kind, token = next(stream)
        index = len(nodes)
        nodes.append([name, None, length, len(groups), int(not children)])
        for child in children:
            nodes[child][1] = index
        if not groups:
            if kind != ";" or next(stream)[0] != "end":
                raise ValueError("Expected one complete tree ending in a semicolon")
            break
        pending = groups[-1]
        if pending and pending[-1] is None:
            pending[-1] = index
        else:
            pending.append(index)
        if kind == ",":
            pending.append(None)
            kind, token = next(stream)
        elif kind != ")":
            raise ValueError("Expected comma or closing parenthesis")

    generated = []
    for index, node in enumerate(nodes):
        if node[0] is None:
            name = "Internal"+str(index)
            while name in seen:
                name += "#"
            seen.add(name)
            generated.append(name)
            node[0] = name
    return nodes, generated, comments


def run(inputs, params):
    if (not isinstance(inputs, dict) or inputs.keys() != INPUTS.keys() or type(inputs["text"]) is not str
            or not isinstance(params, dict) or not params.keys() <= PARAMETERS.keys()):
        raise ValueError("Expected one text input and declared dimension options")
    a, b = params.get("node_dim", "node"), params.get("field_dim", "field")
    if any(type(x) is not str or not x.strip() or not x.isprintable() for x in (a, b)) or a == b:
        raise ValueError("Expected two distinct nonempty dimension names")
    text = inputs["text"]
    if "\0" in text or any(0xD800 <= ord(c) <= 0xDFFF for c in text):
        raise ValueError("Invalid text for Newick")
    nodes, generated, comments = _read(text)
    positions = {node[0]: i for i, node in enumerate(nodes)}
    codes = {}
    matrix = []
    for name, parent, length, depth, leaf in nodes:
        code = None
        if parent is not None:
            key = nodes[parent][0]
            code = codes.setdefault(key, len(codes))
        matrix.append([code, length, depth, leaf])
    form = dict(dims=[a, b], labels={a: positions, b: {x: i for i, x in enumerate(_FIELDS)}},
                data=matrix, info={"missing_code": None, "encoders": {b: {"parent": codes}}}, axis_info={})
    log = dict(nodes=len(nodes), leaves=sum(n[4] for n in nodes), root=nodes[-1][0], generated=generated,
               missing_lengths=sum(n[2] is None for n in nodes), negative_lengths=sum((n[2] or 0) < 0 for n in nodes),
               max_depth=max(n[3] for n in nodes), comments=comments)
    return {"form": form, "summary": log}
