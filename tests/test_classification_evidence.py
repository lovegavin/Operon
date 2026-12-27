"""Binary score comparisons, including matched omissions, per docs/protocol/operator.md."""

from copy import deepcopy
from hashlib import sha256
from importlib.metadata import version
import json
import math
import os
from pathlib import Path
import subprocess

import pytest

from operon.capsules import interpreter, python_runtime, validation, wheels
from operon.libraries.manifest import operator_declaration
from runtime_assets import install
from scripts import build_classification_library as library
from scripts.check_form_info import check_writes


IDS = ["001", "1", "０１", "a,b", "甲", "s5", "s6", "s7", "s8", "s9", "s10", "s11"]
TRUTH = [0, 1, 1, 0, 0, 1, 0, 1, 0, 1, 1, 0]
A = [v/8 for v in [4, 7, 5, 6, 1, 1, 2, 7, 2, 4, 5, 1]]
B = [v/8 for v in [0, 6, 2, 7, 2, 3, 7, 5, 4, 5, 3, 1]]
CASES = ("ordered", "missing", "transposed", "subset", "constant")
ATOL = 5e-12


def matrix(ids, fields, flip=False):
    rows = [list(r) for r in zip(*fields.values(), strict=True)]
    dims = ["sample", "feature"]
    if flip:
        dims.reverse()
        rows = [list(r) for r in zip(*rows, strict=True)]
    return dict(dims=dims, data=rows, axis_info=dict(sample=["sid", "batch"]),
                labels=dict(sample={str(i): i for i in range(len(ids))},
                            feature={k: i for i, k in enumerate(fields)}),
                info=dict(missing_code=None, sid=ids.copy(), batch=["X"]*len(ids), other="unrelated"))


def params(name):
    p = dict(sample_key="sid", positive_label="1", target_label="truth", score_label="a")
    if name in library.AUC:
        p["confidence"] = .9
    if name == "roc_comparison":
        p["score_b"] = "b"
    if name == "decision_curve":
        p["thresholds"] = "0.75, 0.25, 0.5"
    if name == "classification_metrics":
        p["threshold"] = .625
    return p


def fixture(name, case):
    y, a, b = TRUTH.copy(), A.copy(), B.copy()
    p = params(name)
    flip = case == "transposed"
    if case in ("missing", "subset"):
        y[3] = None
    if case == "subset":
        a[6], b[9] = None, None
    if flip:
        p["positive_label"] = "甲类"
        a, b = [1-x for x in a], [1-x for x in b]
    if case == "constant":
        a = b = [.5]*len(y)
    one = name == "decision_curve"
    forms = {"labels": matrix(IDS, {"a" if one else "unused": a if one else [-1]*len(y), "truth": y}, flip)}
    if flip:
        forms["labels"]["info"]["encoders"] = {"feature": {"truth": {"甲类": 0, "乙类": 1}}}
    if not one:
        for port, field, vals in (("scores", "a", a), ("scores_b", "b", b)):
            order = list(reversed(range(len(y)))) if field == "a" else list(range(3, len(y))) + [0, 1, 2]
            ids = [IDS[i] for i in order]
            if case == "subset":
                ids[-1] = "unused-" + field
            forms[port] = matrix(ids, {field: [vals[i] for i in order], "other": [-2]*len(order)}, flip and field == "a")
            if name != "roc_comparison":
                break
    return forms, p


def align(inputs, p):
    import numpy as np

    def series(port, column):
        form = inputs[port]
        raw = np.array(form["data"], dtype=object)
        if form["dims"][1] == "sample":
            raw = raw.T
        values = raw[:, form["labels"]["feature"][column]]
        return dict(zip(form["info"][p["sample_key"]], values, strict=True))

    truth = series("labels", p["target_label"])
    first = series("scores" if "scores" in inputs else "labels", p["score_label"])
    second = series("scores_b", p["score_b"]) if "scores_b" in inputs else first
    common = set(truth) & set(first) & set(second)
    ids = sorted(k for k in common if None not in (truth[k], first[k], second[k]))
    mapping = inputs["labels"]["info"].get("encoders", {}).get("feature", {}).get(p["target_label"])
    positive = mapping[p["positive_label"]] if mapping else int(p["positive_label"])
    y = np.array([int(truth[k] == positive) for k in ids])
    counts = {k: len(f["labels"]["sample"]) - len(common) for k, f in inputs.items()}
    classes = sorted(mapping) if mapping else sorted({str(int(truth[k])) for k in ids})
    summary = dict(classes=classes, n_samples=len(ids), n_pos=int(y.sum()), n_neg=int(len(y)-y.sum()),
                   unmatched_by_port=counts, missing_excluded=len(common)-len(ids), parameters=p)
    return ids, y, np.array([first[k] for k in ids]), np.array([second[k] for k in ids]), summary


def _auc(name, y, a, b, p):
    import numpy as np
    from scipy.stats import norm
    from sklearn.metrics import roc_auc_score

    paired = name == "roc_comparison"

    def estimate(indices):
        first = roc_auc_score(y[indices], a[indices])
        return first - roc_auc_score(y[indices], b[indices]) if paired else first

    theta = float(estimate(slice(None)))
    variance = 0.
    if len(y) <= 128:
        # Independently recompute the scalar rank metric after each within-class deletion.
        for cls in (0, 1):
            sub = [estimate(np.arange(len(y)) != i) for i in np.flatnonzero(y == cls)]
            variance += float(np.var(sub)) * (len(sub) - 1)
    else:
        # Direct case-control comparisons avoid thousands of separate sklearn fits.
        def contributions(scores):
            assert len(y) <= 4177
            ranks = np.sign(np.subtract.outer(scores[y == 1], scores[y == 0]))
            return [(ranks.mean(axis=axis)+1)/2 for axis in (0, 1)]

        groups = contributions(a)
        if paired:
            groups = [u-v for u, v in zip(groups, contributions(b), strict=True)]
        for values in groups:
            assert abs(float(values.mean()) - theta) <= ATOL
            variance += float(np.var(values, ddof=1)) / len(values)
    se = math.sqrt(variance)
    if se < 1e-14:  # roundoff on the constant-score fixtures
        se = 0.
    width = float(norm.isf((1-p["confidence"])/2)) * se
    z = (theta - (0 if paired else .5))/se if se else None
    prob = float(2 * norm.sf(abs(z))) if se else None
    fields = (dict(AUC_a=float(roc_auc_score(y, a)), AUC_b=float(roc_auc_score(y, b)), difference=theta)
              if paired else dict(AUC=theta))
    fields.update(SE=se, CI_low=max(-1. if paired else 0., theta-width), CI_high=min(1., theta+width),
                  z=z, P=prob, n_pos=int(y.sum()), n_neg=int(len(y)-y.sum()))
    return list(fields), [list(fields.values())], dict(z_test_defined=bool(se))


def reference(name, aligned, p):
    from sklearn import metrics

    ids, y, a, b, _ = aligned
    if name in library.AUC:
        return _auc(name, y, a, b, p)
    if name == "classification_metrics":
        pred = a >= p["threshold"]
        tn, fp, fn, tp = metrics.confusion_matrix(y, pred, labels=[0, 1]).ravel().tolist()
        row = [float(fn_(y, scores)) for fn_, scores in (
            (metrics.roc_auc_score, a), (metrics.average_precision_score, a), (metrics.accuracy_score, pred),
            (metrics.f1_score, pred), (metrics.matthews_corrcoef, pred))]
        return ["ROCAUC", "average_precision", "accuracy", "F1", "MCC", "n"], [row+[len(y)]], dict(
            tp=tp, fp=fp, tn=tn, fn=fn)
    if name == "decision_curve":
        rows = []
        for t in sorted(map(float, p["thresholds"].split(","))):
            tn, fp, fn, tp = metrics.confusion_matrix(y, a >= t, labels=[0, 1]).ravel().tolist()
            cost = t / (1-t)
            rows.append([t, tp/len(y) - fp/len(y)*cost, (tp+fn)/len(y) - (fp+tn)/len(y)*cost, 0., tp+fp, tp, fp])
        fields = ["threshold", "net_benefit", "treat_all", "treat_none", "n_treat", "true_positive", "false_positive"]
        return fields, rows, dict(prevalence=float(y.mean()))
    if name == "precision_recall_curve":
        precision, recall, t = metrics.precision_recall_curve(y, a, drop_intermediate=False)
        rows = [list(x) for x in zip(precision.tolist(), recall.tolist(), t.tolist()+[None], strict=True)]
        return ["precision", "recall", "threshold"], rows, dict(
            null_threshold="endpoint", average_precision=float(metrics.average_precision_score(y, a)))
    if name == "roc_curve":
        fp, tp, t = metrics.roc_curve(y, a, drop_intermediate=False)
        assert math.isinf(t[0]) and t[0] > 0
        rows = [list(x) for x in zip(fp.tolist(), tp.tolist(), [None]+t[1:].tolist(), strict=True)]
        return ["fpr", "tpr", "threshold"], rows, dict(null_threshold="above_all_scores")
    assert name == "youden_index"
    candidates = []
    for t in [None, *sorted(set(a.tolist()), reverse=True)]:
        tn, fp, fn, tp = metrics.confusion_matrix(y, a >= (math.inf if t is None else t), labels=[0, 1]).ravel().tolist()
        candidates.append([t, tp/(tp+fn), tn/(tn+fp), tp/(tp+fn)-fp/(fp+tn), tp+fn, fp+tn])
    high = max(row[3] for row in candidates)
    best = next(row for row in candidates if high - row[3] < 1e-14)
    fields = ["threshold", "sensitivity", "specificity", "youden_index", "n_pos", "n_neg"]
    return fields, [best], dict(null_threshold="above_all_scores")


_REFERENCES = {
    "roc_curve": "roc_curve with drop_intermediate=False",
    "precision_recall_curve": "precision_recall_curve and average_precision_score",
    "youden_index": "confusion_matrix for all distinct thresholds and the all-negative boundary",
    "classification_metrics": "roc_auc_score, average_precision_score, accuracy_score, f1_score and matthews_corrcoef",
    "decision_curve": "confusion_matrix at each probability threshold, weighting false positives by t/(1-t)",
}


def verify(name, inputs, p, result, case, *, provenance=None):
    aligned = align(inputs, p)
    ids, y, a, b, summary = aligned
    fields, expected, extra = reference(name, aligned, p)
    summary.update(extra)
    assert result.keys() == {"form", "summary"}
    form, log = result["form"], result["summary"]
    check_writes(form)
    assert form == dict(data=form["data"], dims=["sample", "feature"], axis_info={}, info={"missing_code": None},
                        labels=dict(sample={str(i): i for i in range(len(expected))},
                                    feature={k: i for i, k in enumerate(fields)}))
    assert log.keys() == summary.keys()
    numbers = sorted(k for k, v in summary.items() if type(v) in (int, float))
    for key, value in summary.items():
        if type(value) is not float:
            assert validation.canonical(log[key]) == validation.canonical(value)
    observed = form["data"]
    missing = [[i, j] for i, row in enumerate(expected) for j, v in enumerate(row) if v is None]
    assert missing == [[i, j] for i, row in enumerate(observed) for j, v in enumerate(row) if v is None]

    def project(rows, details):
        return [[v for row in rows for v in row if v is not None], [details[k] for k in numbers]]

    for r, s in zip(expected, observed, strict=True):
        assert len(r) == len(s) == len(fields)
    left, right = project(expected, summary), project(observed, log)
    deviation = validation._difference(left, right)
    assert deviation <= ATOL
    method = _REFERENCES.get(name, "roc_auc_score with stratified delete-one jackknife and scipy.stats.norm")
    software = "scikit-learn " + version("scikit-learn")
    if name in library.AUC:
        software += ", SciPy " + version("scipy")
        if len(y) > 128:
            method = "roc_auc_score with NumPy all-pairs case-control covariance and scipy.stats.norm"
            software += ", NumPy " + version("numpy")
    layout = dict(features=fields, rows=len(expected), null_positions=missing, numeric_summary=numbers,
                  exact_summary={k: v for k, v in summary.items() if k not in numbers})
    source = provenance or "Synthetic binary classes and scores with named sample IDs. Use the intersection of complete rows."
    return dict(reference=dict(implementation="sklearn.metrics." + method, version=software),
                input=dict(source=source, case=case, included_ids=ids, layout=layout, **inputs),
                parameters=p, expected=left, observed=right, metric="max_abs", tolerance=ATOL,
                deviation=deviation, conclusion="pass",
                scope="First vector contains non-null cells in row-major order. Second contains numeric log values. "
                      "Check labels, metadata, counts, zero-based null positions and other log entries exactly.",
                limitations="Unweighted binary examples only. No inference about calibration, generalization, "
                            "independence, sampling bias or suitability for a particular application.")


def measurement(name, source, run):
    cases = []
    for case in CASES:
        inputs, p = fixture(name, case)
        before = deepcopy((inputs, p))
        out = run(inputs, p)
        assert before == (inputs, p)
        cases.append(verify(name, inputs, p, out, case))
    return dict(source_sha256=sha256(source).hexdigest(), cases=cases)


def prepare(name, root):
    root.mkdir()
    install(root)
    meta = operator_declaration(library.declaration(name, root, root), library.LIBRARY)
    source = library.source(name)
    key = (meta["library_id"], meta["library_version"], meta["operator_id"])
    pair = meta, source.decode()
    interpreter.check_trusted({key: pair})
    folder = root / "cache"
    env = interpreter._prepare(folder, meta, root)
    release, modules, missing = python_runtime.prepare(meta, env, pair[1], 30)
    wheels.validate_environment(folder, interpreter._wheels(meta), meta["assets"], pair[1],
                                python_version=release, stdlib_names=modules, missing_stdlib=missing)
    assert meta["python_runtime"]["version"] == ".".join(map(str, release))
    assert meta["environment"] == [meta["python_runtime"]["asset"]] and len(meta["assets"]) == 1
    return meta, source, lambda inputs, params: interpreter._run(env, pair, inputs, params)


@pytest.fixture(scope="module", params=sorted(library.TITLES))
def operator(request, tmp_path_factory):
    name = request.param
    return name, *prepare(name, tmp_path_factory.mktemp("scores") / name)


def test_recorded_classification_comparisons(operator, record_property):
    from test_packaged_scientific_replay import _compare

    name, meta, source, run = operator
    result = measurement(name, source, run)
    raw = (library.SOURCES / (name + ".validation.json")).read_bytes()
    validation.bind(meta, source.decode(), raw)
    saved = json.loads(raw)
    assert result["source_sha256"] == saved["source_sha256"]
    for old, new in zip(saved["cases"], result["cases"], strict=True):
        _compare(meta, old, new)
    record_property("classification", validation.canonical(dict(operator=name, **result)).decode())


def test_invalid_binary_inputs(operator, record_property):
    name, _, _, run = operator
    rejected = {}

    def reject(reason, mutate, match):
        forms, p = fixture(name, "ordered")
        labels = forms["labels"]
        mutate(labels, forms, p)
        with pytest.raises(ValueError, match=match) as err:
            run(forms, p)
        rejected[reason] = str(err.value).splitlines()[-1]

    reject("single", lambda f, *_: [r.__setitem__(1, 1) for r in f["data"]], "two observed")
    reject("third", lambda f, *_: f["data"][0].__setitem__(1, 2), "two observed")
    reject("fractional", lambda f, *_: f["data"][0].__setitem__(1, 0.6), "integers")
    reject("absent", lambda f, s, p: p.update(positive_label="absent"), "positive label")
    reject("duplicate", lambda f, *_: f["info"]["sid"].__setitem__(1, "001"), "unique")
    reject("blank", lambda f, *_: f["info"]["sid"].__setitem__(1, " "), "unique")
    reject("short", lambda f, *_: [r.__setitem__(1, None) for r in f["data"][3:]], "four complete")
    reject("axis", lambda f, *_: f["info"]["batch"].pop(), "annotation")
    reject("shape", lambda f, *_: f["data"][0].pop(), "rectangular")
    reject("labels", lambda f, *_: f["labels"]["feature"].update(truth=0), "positions")
    reject("marker", lambda f, *_: f["info"].pop("missing_code"), "missing marker")
    reject("sentinel", lambda f, *_: f["info"].update(missing_code=-1), "missing marker")
    reject("encoder", lambda f, *_: f["info"].update(encoders={"feature": {"truth": {"no": 0, "yes": 0}}}),
           "unambiguous")
    reject("encoded_id", lambda f, *_: f["info"].update(encoders={"sample": {"sid": {}}}), "unencoded")
    reject("encoded_score", lambda f, s, p: s.get("scores", f)["info"].update(encoders={"feature": {"a": {}}}),
           "unencoded")
    reject("missing_name", lambda f, s, p: p.update(score_label="no"), "Missing feature")
    reject("wrong_key", lambda f, s, p: p.update(sample_key="other"), "sample ID")
    reject("extra", lambda f, s, p: p.update(extra=True), "parameters")
    reject("missing_parameter", lambda f, s, p: p.pop("positive_label"), "parameters")
    for field in ("representation", "transform", "method", "normal_score", "lower", "upper", "ploidy", "alphabet"):
        reject(field, lambda f, *_: f["info"].update({field: "x"}), "Conflicting")
    if name in library.AUC:
        for level in (0, 1, 1.1, -1):
            reject("confidence_" + str(level), lambda f, s, p: p.update(confidence=level), "Confidence")
        reject("singleton", lambda f, *_: [r.__setitem__(1, 0) for r in f["data"][2:]], "two complete")
    if name == "roc_comparison":
        reject("second", lambda f, s, p: s["scores_b"]["info"]["sid"].__setitem__(1, IDS[3]), "unique")
    if name == "decision_curve":
        reject("risk", lambda f, *_: f["data"][0].__setitem__(0, 1.1), "probabilities")
        for value in ("0,.5", ".75,1", ".5", ".2,.2", ".1,nan", "inf,.5"):
            reject(value, lambda f, s, p: p.update(thresholds=value), "thresholds")
    for value in (math.nan, math.inf, -math.inf):
        forms, p = fixture(name, "ordered")
        forms["labels"]["data"][0][1] = value
        with pytest.raises(ValueError, match="JSON|finite") as error:
            run(forms, p)
        rejected[str(value)] = str(error.value).splitlines()[-1]
    record_property("classification_rejections", validation.canonical(dict(operator=name, rejected=rejected)).decode())


_PROC = """
suppressPackageStartupMessages(library(pROC))
x <- jsonlite::fromJSON(file('stdin'), simplifyVector=TRUE)
curve <- function(s) roc(x$y, s, direction='<', levels=c(0,1), quiet=TRUE)
a <- curve(x$a)
if (x$paired) {
    b <- curve(x$b)
    test <- roc.test(a,b,method='delong',paired=TRUE,conf.level=x$confidence)
    se <- sqrt(var(a,method='delong')+var(b,method='delong')-2*cov(a,b,method='delong'))
    theta <- as.numeric(auc(a))-as.numeric(auc(b))
    interval <- pmax(-1,pmin(1,as.numeric(test$conf.int)))
    result <- c(as.numeric(auc(a)),as.numeric(auc(b)),theta,se,interval,as.numeric(test$statistic),test$p.value)
} else {
    se <- sqrt(var(a,method='delong'))
    ci <- ci.auc(a,method='delong',conf.level=x$confidence)
    stat <- (as.numeric(auc(a))-.5)/se
    result <- c(as.numeric(auc(a)),se,as.numeric(ci[c(1,3)]),stat,2*pnorm(-abs(stat)))
}
cat(jsonlite::toJSON(list(R=R.version.string,pROC=as.character(packageVersion('pROC')),
                          result=unname(result)),digits=NA,auto_unbox=TRUE))
"""


def proc_reference(request):
    proc = subprocess.run([os.environ["OP_RSCRIPT"], "--vanilla", "-e", _PROC], input=validation.canonical(request),
                          capture_output=True, timeout=45)
    assert proc.returncode == 0, proc.stderr
    return json.loads(proc.stdout)


@pytest.mark.skipif(not os.getenv("OP_RSCRIPT"), reason="Requires independent R pROC and jsonlite")
@pytest.mark.parametrize("name", sorted(library.AUC))
def test_delong_matches_proc(name, tmp_path, record_property):
    _, source, run = prepare(name, tmp_path / name)
    records = []
    for case in CASES[:-1]:
        forms, p = fixture(name, case)
        if case == "ordered":
            p["confidence"] = .99
        ids, y, a, b, _ = align(forms, p)
        request = dict(y=y.tolist(), a=a.tolist(), b=b.tolist(), confidence=p["confidence"], paired="score_b" in p)
        report = proc_reference(request)
        observed = run(forms, p)["form"]["data"][0][:-2]
        deviation = validation._difference(report["result"], observed)
        assert deviation <= ATOL
        records.append(dict(case=case, ids=ids, request=request, reference=report, observed=observed,
                            tolerance=ATOL, deviation=deviation))
    record_property("proc", validation.canonical(dict(operator=name, source_sha256=sha256(source).hexdigest(),
                                                      comparisons=records)).decode())


@pytest.mark.parametrize("name", sorted(library.TITLES))
def test_binary_boundaries_and_ties(name, tmp_path, record_property):
    _, source, run = prepare(name, tmp_path / name)
    records = []
    for case in ("perfect", "reversed", "near_tie", "unbalanced", "tied_maxima"):
        forms, p = fixture(name, "ordered")
        y = TRUTH if case != "unbalanced" else [0]*10 + [1, 1]
        a = {"perfect": y, "reversed": [1-v for v in y], "near_tie": [math.nextafter(.5, 1) if v > .5 else .5 for v in A],
             "unbalanced": A, "tied_maxima": [5, 7, 4, 6, 3, 5, 3, 2, 2, 1, 1, 0]}[case]
        if case == "tied_maxima":
            a = [v/8 for v in a]
        forms["labels"] = matrix(IDS, {"truth": y, "a": a})
        if "scores" in forms:
            forms["scores"] = matrix(IDS, {"a": a})
        if name == "roc_comparison" and case in ("perfect", "near_tie"):
            forms["scores_b"] = matrix(IDS, {"b": a})
        result = run(forms, p)
        rows = result["form"]["data"]
        if name in ("roc_curve", "precision_recall_curve"):
            i = 0 if name == "roc_curve" else -1
            assert rows[i][2] is None and len(rows) == len(set(a))+1
            points = [r[2] for r in rows if r[2] is not None]
            assert points == sorted(set(a), reverse=i == 0)
        if name in library.AUC and case == "perfect":
            assert rows[0][-4:-2] == [None, None] and result["summary"]["z_test_defined"] is False
        records.append(verify(name, forms, p, result, case))
    record_property("classification_boundaries", validation.canonical(dict(operator=name,
                    source_sha256=sha256(source).hexdigest(), cases=records)).decode())
