"""RNK text to one numeric Form, under docs/protocol/operator.md and form-info.md."""

import json
import math
import re


INPUTS = {"text": "text"}
OUTPUTS = {"form": "form", "summary": "json"}
PARAMETERS = {
    "header": {"type": "boolean", "required": False},
    "comment": {"type": "string", "required": False},
    "gene_column": {"type": "integer", "required": False},
    "score_column": {"type": "integer", "required": False},
    "feature_label": {"type": "string", "required": False},
    "gene_dim": {"type": "string", "required": False},
    "feature_dim": {"type": "string", "required": False},
    "gene_labels": {"type": "string", "required": False},
    "whitespace": {"type": "boolean", "required": False},
}

_SCORE = re.compile(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[Ee][+-]?[0-9]+)?")


def _label(value):
    return type(value) is str and value.strip() and not re.search(
        r"[\x00-\x1f\x7f-\x9f\u2028\u2029\ud800-\udfff\ufeff]", value)


def _number(token):
    if not _SCORE.fullmatch(token):
        raise ValueError("Expected a decimal RNK score")
    value = float(token)
    if not math.isfinite(value) or (not value and re.search("[1-9]", token.lower().partition("e")[0])):
        raise ValueError("RNK score outside the finite numeric range")
    return value


def _labels(text, size):
    if type(text) is not str:
        raise ValueError("Encode labels as a JSON string array")
    try:
        items = json.loads(text)
    except (ValueError, RecursionError) as exc:
        raise ValueError("Invalid label array") from exc
    if (type(items) is not list or len(items) != size or not all(map(_label, items))
            or len(set(items)) != size):
        raise ValueError("Require one unique nonempty label per RNK row")
    return items


def _read(text, columns, header, comment, whitespace):
    if re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f\u2028\u2029\ud800-\udfff\ufeff]", text):
        raise ValueError("Unexpected control character or byte order mark")
    rows = {}
    width = None
    for line in text.splitlines():
        # Tabs separate fields even on a line with no scores.
        if not line.strip(" ") or (comment and line.lstrip(" ").startswith(comment)):
            continue
        # Splitting before trimming keeps an empty leading cell in its original position.
        fields = line.split() if whitespace and "\t" not in line else line.split("\t")
        if width is None:
            width = len(fields)
        if len(fields) != width or width <= max(columns):
            raise ValueError("RNK columns must be present and aligned")
        gene, token = (fields[i].strip() for i in columns)
        if header:
            if not _label(gene) or not _label(token) or gene == token:
                raise ValueError("Require two distinct selected column headers")
            header = False
            continue
        if not _label(gene) or gene in rows:
            raise ValueError("Require one distinct nonempty RNK identifier per row")
        rows[gene] = _number(token)
    if not rows:
        raise ValueError("No RNK records")
    return rows, width


def run(inputs, params):
    if type(inputs) is not dict or inputs.keys() != INPUTS.keys() or type(inputs["text"]) is not str:
        raise ValueError("Expected one RNK text input")
    if type(params) is not dict or not params.keys() <= PARAMETERS.keys():
        raise ValueError("Unknown RNK parameter")
    gene, feature = params.get("gene_dim", "gene"), params.get("feature_dim", "feature")
    label = params.get("feature_label", "score")
    if not all(map(_label, (gene, feature, label))) or gene == feature:
        raise ValueError("Require distinct dimension names and a nonempty feature label")
    columns = [params.get("gene_column", 0), params.get("score_column", 1)]
    if any(type(v) is not int or v < 0 for v in columns) or columns[0] == columns[1]:
        raise ValueError("Select different nonnegative identifier and score column indices")
    header, whitespace = params.get("header", False), params.get("whitespace", False)
    comment = params.get("comment", "#")
    if (type(header) is not bool or type(whitespace) is not bool
            or (comment != "" and (not _label(comment) or comment != comment.strip()))):
        raise ValueError("Invalid header, whitespace mode or comment prefix")
    rows, width = _read(inputs["text"], columns, header, comment, whitespace)
    ids = list(rows)
    info = {"missing_code": None, "format": "RNK", "n_genes": len(rows)}
    axes = {}
    if "gene_labels" in params:
        info["source_id"] = ids
        axes[gene] = ["source_id"]
        ids = _labels(params["gene_labels"], len(rows))
    form = dict(dims=[gene, feature], labels={gene: {k: i for i, k in enumerate(ids)}, feature: {label: 0}},
                data=[[x] for x in rows.values()], info=info, axis_info=axes)
    summary = dict(rows=len(rows), columns=width, gene_column=columns[0], score_column=columns[1],
                   repeated_scores=len(rows)-len(set(rows.values())), header=header, whitespace=whitespace)
    return {"form": form, "summary": summary}
