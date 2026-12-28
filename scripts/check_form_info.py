"""Developer checks for the vocabulary in docs/protocol/form-info.md."""

from operon._form_info import catalog

_KEYS = catalog()
_RESERVED = frozenset(key for key, definition in _KEYS.items() if definition["axis"] is None)
_RANK = ("method", "normal_score")
_PERCENTILES = ("lower", "upper")
_PARAMETERS = _RANK + _PERCENTILES


def check_output(form):
    """Review the shared properties of an official numeric Form during development."""
    info, labels, axes = form["info"], form["labels"], form["axis_info"]
    bound = {key for names in axes.values() for key in names}
    conflicts = _RESERVED.intersection(bound)
    if conflicts:
        raise ValueError(f"Reserved Form axis annotations: {sorted(conflicts)}")
    if "missing_code" not in info or info["missing_code"] is not None:
        raise ValueError("Expected info.missing_code to be null")
    for name in ("representation", "transform", "alphabet"):
        if name in info and (not isinstance(info[name], str) or not info[name].strip()):
            raise ValueError(f"Expected a nonempty string in info.{name}")
    if info.get("representation") == "counts":
        if "transform" in info:
            raise ValueError("Source counts in info.representation conflict with info.transform")
        for row in form["data"]:
            for value in row:
                if value is not None and (type(value) not in (int, float) or value < 0
                                          or type(value) is float and not value.is_integer()):
                    raise ValueError("Expected nonnegative integer values for info.representation=counts")
    if "ploidy" in info and (type(info["ploidy"]) is not int or info["ploidy"] <= 0):
        raise ValueError("Expected a positive integer in info.ploidy")

    encoders = info.get("encoders", {})
    if not isinstance(encoders, dict):
        raise ValueError("Expected a dimension mapping in info.encoders")
    for dim, mapping in encoders.items():
        if dim not in labels or not isinstance(mapping, dict):
            raise ValueError("Invalid info.encoders dimension")
        annotations = set(axes.get(dim, ()))
        if any(key not in labels[dim] and key not in annotations for key in mapping):
            raise ValueError("Unknown info.encoders target on dimension " + dim)

    transform = info.get("transform")
    expected = {"rank": _RANK, "winsorize": _PERCENTILES}.get(transform, ())
    if (info.keys() & _PARAMETERS) != set(expected):
        raise ValueError("Form info parameters do not match info.transform")
    if transform == "rank":
        if info["method"] not in ("average", "min", "max", "dense", "ordinal"):
            raise ValueError("Invalid rank info.method")
        if type(info["normal_score"]) is not bool:
            raise ValueError("Expected a boolean in info.normal_score")
    if transform == "winsorize":
        low, high = info["lower"], info["upper"]
        if type(low) not in (int, float) or type(high) not in (int, float) or not 0 <= low < high <= 100:
            raise ValueError("Expected percentiles 0 <= info.lower < info.upper <= 100")


def _check_sample_values(info, keys, bound, size):
    """Check only annotations used with the meanings in docs/protocol/form-info.md."""
    for first, second in (("row", "col"), ("x", "y")):
        if {first, second} & keys and not {first, second} <= bound:
            raise ValueError(f"Pair info.{first} and info.{second} on the sample axis")
    for key in keys:
        values = info[key]
        if not isinstance(values, list) or len(values) != size:
            raise ValueError(f"Expected one info.{key} value per sample")
        if key == "spot":
            if (any(not isinstance(v, str) or not v.strip() for v in values)
                    or len(set(values)) != size):
                raise ValueError("Expected distinct nonempty text in info.spot")
        elif key in {"row", "col", "x", "y", "total"}:
            for value in values:
                if type(value) is int:
                    valid = value > 0 if key == "total" else value >= 0
                else:
                    valid = (isinstance(value, str) and value.isascii() and value.isdecimal()
                             and (key != "total" or bool(value.strip("0"))))
                if not valid:
                    raise ValueError(f"Invalid integer annotation in info.{key}")


def check_writes(form, *, inherited=(), selected=()):
    """Check official writes without claiming user columns or upstream properties."""
    check_output(form)
    axes = {key: dim for dim, fields in form["axis_info"].items() for key in fields}
    written = form["info"].keys() - set(inherited)
    for key in written:
        if key in selected and key in axes:
            continue
        if key not in _KEYS:
            raise ValueError(f"Undocumented official write to info.{key}")
        if axes.get(key) != _KEYS[key]["axis"]:
            raise ValueError(f"Wrong axis for info.{key}")
    samples = set(form["axis_info"].get("sample", ()))
    semantic = (samples & written) - set(selected)
    if semantic:
        _check_sample_values(form["info"], semantic, samples, len(form["labels"]["sample"]))


def review_keywords(operators, definitions):
    """Index exact bindings. Only computation operators determine membership."""
    from operon import form_info_help
    from operon.graphs.bindings import form_counts

    forward, reverse, formats = {}, {}, {}
    for op in operators:
        binding = tuple(op[field] for field in ("library_id", "library_version", "operator_id"))
        identity = "{}@{}:{}".format(*binding)
        if identity in forward or identity in formats:
            raise ValueError(f"Duplicate official operator {identity}")
        uses = form_info_help.usage(binding)
        has_form = "form" in (*op["inputs"].values(), *op["outputs"].values())
        if has_form != (uses is not None) or has_form and not any(uses.values()):
            raise ValueError(f"Check Form keyword review for {identity}")
        if 0 in form_counts(op).values():
            formats[identity] = {action: sorted(fields) for action, fields in uses.items()}
            continue
        forward[identity] = {}
        for action, fields in (uses or {}).items():
            forward[identity][action] = sorted(fields)
            for field in sorted(fields):
                reverse.setdefault(field, {}).setdefault(identity, []).append(action)
    missing = reverse.keys() - definitions.keys()
    unused = definitions.keys() - reverse.keys()
    if missing or unused:
        raise ValueError(f"Undefined Form keywords {sorted(missing)}, unused definitions {sorted(unused)}")
    return {"by_operator": forward, "by_keyword": reverse, "readers_and_writers": formats}


def official_review():
    """Check real releases from this checkout, independent of any user's installed catalog."""
    import tempfile
    from pathlib import Path

    from operon import analysis
    from operon.libraries import install_library
    from scripts import build_matrix_library, build_official_library, build_spatial_library, build_statistics_library
    from scripts import build_classification_library, build_influence_library, build_partition_library
    from scripts import build_association_library, build_twosample_library

    with tempfile.TemporaryDirectory() as root:
        folder = Path(root)
        for library in (build_official_library, build_spatial_library, build_matrix_library, build_statistics_library,
                        build_partition_library, build_classification_library, build_influence_library,
                        build_twosample_library, build_association_library):
            install_library(folder / "data", library.build(folder / "wheels"))
        listing = analysis.discover(data=folder / "data")
        tables = listing["table_library"]
        if (tables["state"] != "ready" or listing.get("unsupported_operators") or listing.get("ambiguous_operators")
                or set(tables["operators"]) != {p.parent.name for p in analysis.TABLES.glob("*/operator.json")}):
            raise ValueError("Incomplete or unverified official catalog")
        return review_keywords(listing["operators"], catalog())


if __name__ == "__main__":
    import json
    print(json.dumps(official_review(), sort_keys=True, ensure_ascii=False, indent=2))
