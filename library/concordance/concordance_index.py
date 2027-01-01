"""Right-censored rank concordance under docs/protocol/operator.md and form-info.md."""

INPUTS = {"form": "form"}
OUTPUTS = {"form": "form", "summary": "json"}
PARAMETERS = {
    "time_label": {"type": "string", "required": True},
    "event_label": {"type": "string", "required": True},
    "risk_label": {"type": "string", "required": True},
    "sample_dim": {"type": "string", "required": False},
    "feature_dim": {"type": "string", "required": False},
}
_GLOBAL = {"missing_code", "representation", "transform", "encoders", "method",
           "normal_score", "lower", "upper", "ploidy", "alphabet"}


def _name(x):
    return type(x) is str and x.strip() and "\0" not in x


def _labels(form, sizes, sample, selected):
    labels, info, axes = form["labels"], form["info"], form["axis_info"]
    if (not isinstance(labels, dict) or labels.keys() != sizes.keys()
            or not isinstance(axes, dict) or not axes.keys() <= sizes.keys()
            or not isinstance(info, dict) or info.get("missing_code", False) is not None):
        raise ValueError("Expected labeled axes and a null missing marker")
    if info.keys() & (_GLOBAL - {"missing_code", "encoders", "representation"}):
        raise ValueError("Supply numeric follow-up times, binary event codes and ordered risk scores")
    if "representation" in info and not _name(info["representation"]):
        raise ValueError("Invalid value representation")
    codecs = info.get("encoders", {})
    if not isinstance(codecs, dict) or not codecs.keys() <= sizes.keys():
        raise ValueError("Invalid encoder axes")
    bound = set()
    for dim, n in sizes.items():
        pos = labels[dim]
        if (not isinstance(pos, dict) or len(pos) != n
                or any(not _name(k) or type(i) is not int for k, i in pos.items())
                or set(pos.values()) != set(range(n))):
            raise ValueError("Each variable and observation needs one distinct label")
        keys = axes.get(dim, [])
        if not isinstance(keys, list):
            raise ValueError("Expected a list of annotation names")
        for key in keys:
            if (not _name(key) or key in bound or key in _GLOBAL or not isinstance(info.get(key), list)
                    or len(info[key]) != n or any(isinstance(v, (list, dict)) for v in info[key])):
                raise ValueError("Misaligned, conflicting or missing annotation")
            bound.add(key)
        targets = codecs.get(dim, {})
        if not isinstance(targets, dict):
            raise ValueError("Expected an encoder mapping")
        for key, mapping in targets.items():
            if (not _name(key) or (key in keys) == (key in pos)
                    or key in pos and (dim == sample or key in selected)):
                raise ValueError("Ambiguous, stale or encoded measurement")
            if (not isinstance(mapping, dict) or not mapping
                    or any(not _name(k) or type(i) is not int for k, i in mapping.items())
                    or len(set(mapping.values())) != len(mapping)):
                raise ValueError("Invalid annotation encoding")
            if key in keys:
                codes = set(mapping.values())
                if any(x is not None and (type(x) is not int or x not in codes) for x in info[key]):
                    raise ValueError("Annotation code absent from its encoder")
    return sorted(labels[sample], key=labels[sample].get)


def _collect(f, p):
    if not isinstance(f, dict) or f.keys() != {"dims", "labels", "data", "info", "axis_info"}:
        raise ValueError("Expected a complete numeric Form")
    sample, feature = p.get("sample_dim", "sample"), p.get("feature_dim", "feature")
    columns = [p.get(k) for k in ("time_label", "event_label", "risk_label")]
    dims, rows = f["dims"], f["data"]
    if (not all(map(_name, (sample, feature, *columns))) or sample == feature or len(set(columns)) != 3
            or dims not in ([sample, feature], [feature, sample])):
        raise ValueError("Select distinct axes and three distinct measurement columns")
    if (not isinstance(rows, list) or not rows or not isinstance(rows[0], list) or not rows[0]
            or any(not isinstance(r, list) or len(r) != len(rows[0]) for r in rows)):
        raise ValueError("Expected a rectangular nonempty matrix")
    ids = _labels(f, {dims[0]: len(rows), dims[1]: len(rows[0])}, sample, columns)
    labels = f["labels"][feature]
    if not set(columns) <= labels.keys():
        raise ValueError("Missing time, event or risk column")
    indices = [labels[k] for k in columns]
    values = rows if dims[0] == sample else zip(*rows, strict=True)
    kept, skipped, observations = [], [], []
    for label, row in zip(ids, values, strict=True):
        if any(x is not None and (type(x) not in (int, float) or not -1.7976931348623157e308 <= x <= 1.7976931348623157e308)
               for x in row):
            raise ValueError("Expected finite measurements or null")
        t, e, r = (row[i] for i in indices)
        if (t is not None and t <= 0) or (e is not None and e not in (0, 1)):
            raise ValueError("Time must be positive and event must be 0 or 1")
        if any(type(x) is int and int(float(x)) != x for x in (t, r)):
            raise ValueError("Time and risk must be exactly representable as binary64")
        if None in (t, e, r):
            skipped.append(label)
        else:
            kept.append(label)
            observations.append((t, int(e), r))
    if len(kept) < 4:
        raise ValueError("At least four complete observations required")
    return observations, kept, skipped


def _pairs(observations):
    # The Fenwick tree holds later observations and same-time censored rows.
    ranks = {r: i for i, r in enumerate(sorted({r for _, _, r in observations}), 1)}
    tree = [0] * (len(ranks) + 1)

    def add(i):
        while i < len(tree):
            tree[i] += 1
            i += i & -i

    def prefix(i):
        n = 0
        while i:
            n += tree[i]
            i -= i & -i
        return n

    groups = {}
    for t, event, risk in observations:
        groups.setdefault(t, ([], []))[event].append(ranks[risk])
    n = concordant = discordant = tied_risk = tied_time = tied_both = 0
    for t in sorted(groups, reverse=True):
        censored, events = groups[t]
        for i in censored:
            add(i)
        n += len(censored)
        same = {}
        for j, i in enumerate(events):
            below, through = prefix(i - 1), prefix(i)
            concordant += below
            discordant += n - through
            tied_risk += through - below
            both = same.get(i, 0)
            tied_both += both
            tied_time += j - both
            same[i] = both + 1
        for i in events:
            add(i)
        n += len(events)
    return concordant, discordant, tied_risk, tied_time, tied_both


def run(inputs, params):
    if (not isinstance(inputs, dict) or inputs.keys() != {"form"}
            or not isinstance(params, dict) or not params.keys() <= PARAMETERS.keys()):
        raise ValueError("Expected a single Form and declared parameters")
    rows, kept, skipped = _collect(inputs["form"], params)
    a, b, c, d, e = _pairs(rows)
    denominator = a + b + c
    if not denominator:
        raise ValueError("No comparable observation pairs")
    score = (2 * a + c) / (2 * denominator)
    events = sum(event for _, event, _ in rows)
    form = dict(dims=["metric", "value"], data=[[score], [len(rows)], [events]],
                labels={"metric": {"C-index": 0, "n": 1, "events": 2}, "value": {"value": 0}},
                info={"missing_code": None}, axis_info={})
    log = dict(c_index=score, n_samples=len(rows), n_events=events, retained_ids=kept, dropped_ids=skipped,
               comparable=denominator, concordant=a, discordant=b, tied_risk=c, tied_time=d, tied_both=e)
    return {"form": form, "summary": log}
