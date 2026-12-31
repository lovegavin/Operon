"""Independent source-only measurements, separate from validation under docs/protocol/operator.md."""

from importlib.metadata import version
import json
import math
from pathlib import Path
from statistics import NormalDist, fmean

import numpy as np
import pytest

from scripts.build_official_library import SEED
from src.core import StepError
from test_seed_observation_statistics import _Context
from test_source_file_measurements import _sha, _source
from test_source_partition_measurements import _matrix, _snapshot


CURVES = ("precision_recall_curve", "roc_curve", "youden_index")
AUC = ("delong_auc", "roc_comparison")
NAMES = (*CURVES, *AUC, "decision_curve", "classification_metrics")
IDS = ["001", "1", "０１", "a,b", "甲", "s5", "s6", "s7", "s8", "s9", "s10", "s11"]
TRUTH = [0, 1, 1, 0, 0, 1, 0, 1, 0, 1, 1, 0]
A = [4, 7, 5, 6, 1, 1, 2, 7, 2, 4, 5, 1]
B = [0, 6, 2, 7, 2, 3, 7, 5, 4, 5, 3, 1]
FORM_ATOL = 3e-7
LOG_ATOL = 5e-12


def _fixture(name, case):
    flip = case == "transposed"
    positive = "0" if flip else "1"
    p = dict(output="result", positive_label=positive)
    y = list(TRUTH)
    if case == "multiclass":
        y[2] = 2
    if case == "missing":
        y[3] = np.nan
    if case == "short":
        y = y[:3]
    ids = IDS[:len(y)]
    scores = [[(8 - v if flip else v) / 8 for v in seq[:len(y)]] for seq in (A, B)]
    if name == "decision_curve":
        p.update(outcome_label="truth", risk_label="a", thresholds=[.75, .25, .5])
        rows = [[s, -9, t] for s, t in zip(scores[0], y, strict=True)]
        if case == "subset":
            rows = rows[:-1]
            ids = ids[:-1]
        forms = [_matrix(rows, ids, "feature", ["a", "unused", "truth"], flip)]
    else:
        p.update(target_label="truth")
        forms = [_matrix([[-1, t] for t in y], ids, "label", ["unused", "truth"], flip)]
        if name == "roc_comparison":
            p.update(score_a="a", score_b="b")
        else:
            p.update(score_label="a")
        if name in AUC:
            p["confidence"] = .9
        if name == "classification_metrics":
            p["threshold"] = .625
        for j, col in enumerate(("a", "b") if name == "roc_comparison" else ("a",)):
            order = list(range(len(ids)))
            if case == "subset" and not j:
                order[-1] = -1
            if j:
                order = order[3:] + order[:3]
            else:
                order.reverse()
            keys = [ids[i] if i >= 0 else "unknown" for i in order]
            rows = [[scores[j][i] if i >= 0 else .99, -5] for i in order]
            forms.append(_matrix(rows, keys, "score", [col, "other"], flip))
    if case == "bad_field":
        p["risk_label" if name == "decision_curve" else "target_label"] = "not_present"
    return forms, p


def _aligned(forms, p):
    # Reconstruct columns by identifiers independently of the source wrappers.
    def column(form, field):
        axis, = set(form.dims) - {"sample"}
        z = form.data if form.dims[0] == "sample" else form.data.T
        return {k: z[i, form.labels[axis][field]] for k, i in form.labels["sample"].items()}

    actual = column(forms[0], "truth")
    a = column(forms[1 if len(forms) > 1 else 0], "a")
    b = column(forms[-1], "b") if len(forms) == 3 else a
    order = sorted(forms[0].labels["sample"], key=forms[0].labels["sample"].get)
    ids = [s for s in order if s in actual and s in a and s in b and
           np.isfinite([actual[s], a[s], b[s]]).all()]
    truth = np.array([int(actual[s] == int(p["positive_label"])) for s in ids])
    return ids, truth, np.array([a[s] for s in ids]), np.array([b[s] for s in ids])


def _auc_reference(metrics, paired, y, a, b, params):
    # Stratified delete-one jackknife of the scalar AUC or paired difference.
    def estimate(keep):
        value = metrics.roc_auc_score(y[keep], a[keep])
        if paired:
            value -= metrics.roc_auc_score(y[keep], b[keep])
        return float(value)

    auc = estimate(slice(None))
    variance = 0.
    for cls in (0, 1):
        sub = [estimate(np.arange(len(y)) != i) for i in np.flatnonzero(y == cls)]
        center = fmean(sub)
        variance += (len(sub) - 1) / len(sub) * sum((v - center) ** 2 for v in sub)
    se = math.sqrt(variance)
    z = auc / se if paired else (auc - .5) / se
    prob = math.erfc(abs(z) / math.sqrt(2))
    half = NormalDist().inv_cdf((1 + params["confidence"]) / 2) * se
    low, high = max(-1. if paired else 0., auc - half), min(1., auc + half)
    m, n = int(y.sum()), int((1-y).sum())
    row = dict(positive_label=params["positive_label"], n_pos=m, n_neg=n, se=se, ci_low=low, ci_high=high, p=prob)
    if paired:
        first, second = float(metrics.roc_auc_score(y, a)), float(metrics.roc_auc_score(y, b))
        row.update(auc_a=first, auc_b=second, difference=auc, z=z)
        fields = {"AUC_a": first, "AUC_b": second, "difference": auc}
    else:
        row["auc"] = auc
        fields = {"AUC": auc}
    fields.update(SE=se, CI_low=low, CI_high=high, z=z, P=prob, n_pos=m, n_neg=n)
    return fields, row


def _reference(name, aligned, p):
    from sklearn import metrics

    ids, y, a, b = aligned
    info = dict(positive_label=p["positive_label"], classes=["0", "1"])
    rows = []
    if name in AUC:
        fields, log = _auc_reference(metrics, name == "roc_comparison", y, a, b, p)
        info.update(method="delong_paired" if name == "roc_comparison" else "delong", confidence=p["confidence"])
    elif name == "classification_metrics":
        pred = a >= p["threshold"]
        fields = dict(ROCAUC=metrics.roc_auc_score(y, a), PRAUC=metrics.average_precision_score(y, a),
                      accuracy=metrics.accuracy_score(y, pred), F1=metrics.f1_score(y, pred),
                      MCC=metrics.matthews_corrcoef(y, pred), n=len(ids))
        log = dict(info, n_samples=len(ids), threshold=p["threshold"])
        info = {}
    elif name == "decision_curve":
        for threshold in sorted(p["thresholds"]):
            tn, fp, fn, tp = metrics.confusion_matrix(y, a >= threshold, labels=[0, 1]).ravel().tolist()
            odds = threshold / (1 - threshold)
            rows.append([threshold, (tp - fp * odds) / len(y), (tp + fn - (fp + tn) * odds) / len(y),
                         0., tp + fp, tp, fp])
        keys = ["threshold", "net_benefit", "treat_all", "treat_none", "n_treat", "true_positive", "false_positive"]
        info.update(prevalence=fmean(y.tolist()), n=len(y))
        log = dict(n=len(y), prevalence=info["prevalence"], positive_label=p["positive_label"],
                   n_thresholds=len(rows), max_net_benefit=max(r[1] for r in rows))
    elif name == "precision_recall_curve":
        precision, recall, thresholds = metrics.precision_recall_curve(y, a, drop_intermediate=False)
        rows = np.column_stack([precision, recall, [*thresholds, np.nan]]).tolist()
        keys = ["precision", "recall", "threshold"]
        info["average_precision"] = float(metrics.average_precision_score(y, a))
        log = dict(n_samples=len(ids), n_points=len(rows), positive_label=p["positive_label"],
                   average_precision=info["average_precision"])
    elif name == "roc_curve":
        rows = np.column_stack(metrics.roc_curve(y, a, drop_intermediate=False)).tolist()
        keys = ["fpr", "tpr", "threshold"]
        log = dict(n_samples=len(ids), n_points=len(rows), positive_label=p["positive_label"])
    else:
        assert name == "youden_index"
        candidates = []
        for t in [math.inf, *sorted(set(a), reverse=True)]:
            tn, fp, fn, tp = metrics.confusion_matrix(y, a >= t, labels=[0, 1]).ravel().tolist()
            sensitivity, specificity = tp / (tp + fn), tn / (tn + fp)
            candidates.append(dict(threshold=float(t), sensitivity=sensitivity, specificity=specificity,
                                   youden_index=sensitivity + specificity - 1, n_pos=tp + fn, n_neg=tn + fp))
        log = max(candidates, key=lambda c: c["youden_index"])
        keys, rows = list(log), [list(log.values())]
    if not rows:
        dims, keys, names = ["metric", "value"], ["value"], list(fields)
        rows = [[float(v)] for v in fields.values()]
    elif name == "youden_index":
        dims, names = ["metric", "statistic"], [name]
    else:
        axis = "point" if name == "precision_recall_curve" else "threshold"
        dims, names = [axis, "statistic"], [axis[0] + str(i) for i in range(len(rows))]
    labels = {axis: {k: i for i, k in enumerate(items)} for axis, items in zip(dims, [names, keys], strict=True)}
    return dict(data=rows, dims=dims, labels=labels, axis_info={}, info=dict(info, missing_code=None),
                dtype="float64" if name in ("youden_index", "delong_auc") else "float32"), log


def _plain(x):
    if isinstance(x, dict):
        return {k: _plain(v) for k, v in x.items()}
    if isinstance(x, list):
        return [_plain(v) for v in x]
    if isinstance(x, float) and not math.isfinite(x):
        return None if math.isnan(x) else ("+Infinity" if x > 0 else "-Infinity")
    return x


def _compare(out, log, expected, expected_log):
    assert {k: v for k, v in out.items() if k != "data"} == {k: v for k, v in expected.items() if k != "data"}
    a, b = [np.asarray(r["data"], dtype=float) for r in (out, expected)]
    assert a.shape == b.shape
    for predicate in (np.isnan, np.isposinf, np.isneginf):
        assert np.array_equal(predicate(a), predicate(b))
    finite = np.isfinite(b)
    deviation = float(np.max(np.abs(a[finite] - b[finite])))
    assert deviation <= FORM_ATOL
    assert log.keys() == expected_log.keys()
    error = 0.
    for key, v in expected_log.items():
        if isinstance(v, float):
            assert math.isfinite(log[key]) and math.isfinite(v)
            error = max(error, abs(log[key] - v))
        else:
            assert log[key] == v
    assert error <= LOG_ATOL
    return dict(form_max_abs=deviation, log_max_abs=error, form_atol=FORM_ATOL, log_atol=LOG_ATOL,
                infinite_cells=int(np.isinf(b).sum()), missing_cells=int(np.isnan(b).sum()))


def _record(record_property, proof, **fields):
    parent = SEED / Path(proof["source"]).parent
    value = dict(proof, test_sha256=_sha(Path(__file__)), helper_sha256=_sha(parent / "_metric_common.py"),
                 versions={k: version(k) for k in ("numpy", "scikit-learn", "scipy")}, **fields)
    record_property("source_classifier", json.dumps(_plain(value), sort_keys=True, ensure_ascii=False, allow_nan=False))


@pytest.mark.parametrize("case", ("ordered", "transposed", "subset", "missing"))
@pytest.mark.parametrize("name", NAMES)
def test_original_score_values_by_identifier(name, case, record_property):
    pytest.importorskip("sklearn.metrics")
    forms, p = _fixture(name, case)
    _check_scores(name, case, forms, p, record_property)


@pytest.mark.parametrize("name", NAMES)
def test_penguin_scores_against_sklearn(name, record_property):
    from field_observations import ID, MASS, observations, predictions

    _, table, _, _, source = observations("penguins")
    frame, split = predictions(table)
    ids, truth = frame[ID].tolist(), frame.male.to_numpy()
    a = frame.probability_male.to_numpy()
    # A distinct second ranking on the same subjects, with no additional model fitted.
    b = frame[MASS].to_numpy()
    assert len(ids) == 177 and np.isnan(truth).sum() == 9
    _, p = _fixture(name, "ordered")
    if name == "decision_curve":
        forms = [_matrix(np.column_stack((a, truth)), ids, "feature", ["a", "truth"], True)]
    else:
        forms = [_matrix(truth[:, None], ids, "label", ["truth"], False),
                 _matrix(a[::-1, None], ids[::-1], "score", ["a"], True)]
        if name == "roc_comparison":
            forms.append(_matrix(b[:, None], ids, "score", ["b"], False))
    provenance = dict(source["source"], split=split, secondary_score=MASS if len(forms) == 3 else None,
                      selection="Non-training rows in recorded order, including nine unknown sex labels.")
    _check_scores(name, "penguins", forms, p, record_property, provenance)


def _check_scores(name, case, forms, p, record_property, provenance=None):
    before = list(map(_snapshot, forms))
    aligned = _aligned(forms, p)
    if provenance:
        assert len(aligned[0]) == 168 and not set(aligned[0]) & set(provenance["split"]["training"])
    expected, expected_log = _reference(name, aligned, p)
    step, proof = _source(name)
    if provenance:
        proof.update(provenance=provenance, limitations="Fixed non-training score comparison only. ROC includes "
                     "an infinite threshold sentinel in the historical array, outside numeric JSON Forms.")
    ctx = _Context(**p)
    step.run(ctx, forms)
    assert set(ctx) == {"result"} and before == list(map(_snapshot, forms)) and ctx.step_params == p
    out = _snapshot(ctx["result"])
    log = step.export(ctx)
    measured = _compare(out, log, expected, expected_log)
    if case == "missing":
        assert IDS[3] not in aligned[0]
    reference = {"decision_curve": "sklearn.metrics.confusion_matrix at each threshold",
                 "youden_index": "sklearn.metrics.confusion_matrix across all thresholds",
                 "roc_curve": "sklearn.metrics.roc_curve",
                 "precision_recall_curve": "sklearn.metrics.precision_recall_curve and average_precision_score",
                 "classification_metrics": "sklearn.metrics ROC AUC, average precision, accuracy, F1 and MCC"}
    _record(record_property, proof, case=case, inputs=before, parameters=p,
            reference=reference.get(name, "stratified jackknife on sklearn.metrics.roc_auc_score"),
            aligned_ids=aligned[0], expected=expected, expected_log=expected_log, observed=out, observed_log=log,
            comparison_basis="complete_cases", differences=measured, conclusion="matched")


@pytest.mark.parametrize("case", ("bad_field", "multiclass", "short"))
@pytest.mark.parametrize("name", NAMES)
def test_original_score_rejections(name, case, record_property):
    pytest.importorskip("sklearn.metrics")
    step, proof = _source(name)
    forms, p = _fixture(name, case)
    before = list(map(_snapshot, forms))
    ctx = _Context(**p)
    message = {"bad_field": "not_present|target_label missing", "multiclass": "two classes", "short": "fewer than four"}
    with pytest.raises(StepError, match=message[case]) as err:
        step.run(ctx, forms)
    assert not ctx and list(map(_snapshot, forms)) == before
    _record(record_property, proof, case=case, parameters=p, inputs=before,
            conclusion="rejection", error=str(err.value), outputs=[])
