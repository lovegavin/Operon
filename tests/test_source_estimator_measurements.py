"""Direct estimator calls for original wrappers, scoped by docs/protocol/operator.md."""

from copy import deepcopy
from importlib import import_module
from importlib.metadata import version
from inspect import signature
import json
from math import isfinite, sqrt
from pathlib import Path
from statistics import mean, pstdev

import numpy as np
import pytest

from src.core import StepError
from test_seed_observation_statistics import _Context
from test_source_file_measurements import _sha, _source
from test_source_partition_measurements import _matrix, _snapshot


# Each mapping names the external class and explicit user settings to compare.
MODELS = {
    "ada_boost_classifier": ("ensemble.AdaBoostClassifier", dict(n_estimators=11, learning_rate=.7)),
    "ada_boost_regressor": ("ensemble.AdaBoostRegressor", dict(n_estimators=13, learning_rate=.8, loss="square")),
    "bayesian_ridge_regressor": ("linear_model.BayesianRidge", dict(alpha_1=.002, lambda_2=.001)),
    "complement_nb_classifier": ("naive_bayes.ComplementNB", dict(alpha=.4, norm=True)),
    "decision_tree_classifier": ("tree.DecisionTreeClassifier", dict(max_depth=3, criterion="entropy")),
    "decision_tree_regressor": ("tree.DecisionTreeRegressor", dict(max_depth=4, min_samples_leaf=2)),
    "elastic_net_regressor": ("linear_model.ElasticNet", dict(alpha=.02, l1_ratio=.3, max_iter=2500)),
    "extra_trees_classifier": ("ensemble.ExtraTreesClassifier", dict(n_estimators=13, max_depth=4)),
    "extra_trees_regressor": ("ensemble.ExtraTreesRegressor", dict(n_estimators=11, max_depth=3)),
    "gradient_boosting_classifier": ("ensemble.GradientBoostingClassifier", dict(n_estimators=12, max_depth=2)),
    "gradient_boosting_regressor": ("ensemble.GradientBoostingRegressor", dict(n_estimators=13, max_depth=2)),
    "huber_regressor": ("linear_model.HuberRegressor", dict(epsilon=1.7, max_iter=300)),
    "lasso_regression": ("linear_model.Lasso", dict(alpha=.02)),
    "lda_classifier": ("discriminant_analysis.LinearDiscriminantAnalysis", dict(tol=.0002)),
    "linear_regression": ("linear_model.LinearRegression", dict(fit_intercept=False)),
    "logistic_regression": ("linear_model.LogisticRegression", dict(C=.7, penalty="l2")),
    "multinomial_nb_classifier": ("naive_bayes.MultinomialNB", dict(alpha=.5, fit_prior=False)),
    "pls_regression": ("cross_decomposition.PLSRegression", dict(n_components=2, tol=1e-7)),
    "quantile_regression": ("linear_model.QuantileRegressor", dict(quantile=.4, alpha=.04)),
    "random_forest_classifier": ("ensemble.RandomForestClassifier", dict(n_estimators=13, max_depth=4)),
    "random_forest_regressor": ("ensemble.RandomForestRegressor", dict(n_estimators=11, max_depth=4)),
    "ridge_regression": ("linear_model.Ridge", dict(alpha=.7)),
    "sgd_classifier": ("linear_model.SGDClassifier", dict(loss="log_loss", alpha=.006, max_iter=3000)),
    "sgd_regressor": ("linear_model.SGDRegressor", dict(alpha=.003, max_iter=3000)),
    "svm_classifier": ("svm.SVC", dict(C=.7)),
    "svm_regressor": ("svm.SVR", dict(C=1.1, epsilon=.2)),
    "theil_sen_regressor": ("linear_model.TheilSenRegressor", dict(max_subpopulation=120, max_iter=400)),
}
EXTRA = {
    "lasso_regression": dict(max_iter=10000),
    "logistic_regression": dict(max_iter=2000),
    "pls_regression": dict(scale=False),
    "svm_classifier": dict(kernel="linear", probability=True),
    "svm_regressor": dict(kernel="linear"),
}
SEEDED = {"ada_boost", "decision_tree", "extra_trees", "gradient_boosting", "random_forest", "sgd",
          "svm_classifier", "logistic_regression", "elastic_net_regressor", "theil_sen_regressor"}
ATOL = 2e-9
FORM_ATOL = 2e-6
FEATURES = ["001", "1", "height", "width"]
CASES = ("ordered", "realigned", "missing")


def _classifier(name):
    return name.endswith("_classifier") or name == "logistic_regression"


def _fixture(name, case):
    ids = ["001", "1"] + [f"row-{i:02d}" for i in range(2, 40)]
    columns = FEATURES.copy()
    rows = [[(i * 7 + 3) % 19 / 4, (i * 13 + 1) % 23 / 4, (i * i + i + 3) % 17 / 4,
             ((i ** 3 + 3) % 29) / 8] for i in range(len(ids))]
    y = {}
    for i, (sample, (a, b, c, d)) in enumerate(zip(ids, rows, strict=True)):
        if _classifier(name):
            y[sample] = 10 if a + b / 2 - d + (i % 3) / 3 > 2.5 else 2
        else:
            y[sample] = .75 * a - b / 2 + c * d / 4 + (i % 3) / 8
    if case == "realigned":
        ids.reverse()
        rows = [row[::-1] for row in rows[::-1]]
        columns.reverse()
        del y["row-18"]
        y["unshared"] = 10
    if case == "missing":
        rows[1][0] = np.nan
        rows[5][1] = np.nan
        rows[21][2] = np.nan
        y["row-33"] = np.nan
    label_ids = list(y)
    if case != "ordered":
        label_ids = label_ids[7:] + label_ids[:7]
    x = _matrix(rows, ids, "feature", columns, False)
    targets = _matrix([[-7, y[k]] for k in label_ids], label_ids, "label", ["unused", "target"], False)
    # The sample map is deliberately in reverse insertion order. Positions determine row order.
    params = dict(target_label="target", sample_dim="sample", feature_dim="feature", label_dim="label",
                  cv_folds=3, test_size=.25, random_state=17, output="scores",
                  scale="_nb_" not in name and case != "realigned", **MODELS[name][1])
    if case == "realigned" and _classifier(name):
        params["valid_labels"] = ["2", "10"]
    return [x, targets], params, ids, rows, y, columns


def _penguins(name, reverse):
    from field_observations import ID, MASS, PREDICTORS, observations

    _, frame, _, _, design = observations("penguins")
    # Keep real text annotations on the original sample axis. The returned scores refer to features.
    classification = _classifier(name)
    response = frame.Sex.map({"FEMALE": 2, "MALE": 10}) if classification else frame[MASS] / 1000.
    complete = frame[PREDICTORS].notna().all(axis=1) & response.notna()
    data = frame.loc[complete]
    ids = data[ID].tolist()
    rows = data[PREDICTORS].to_numpy().tolist()
    y = dict(zip(ids, response[complete].tolist(), strict=True))
    labels = ids[::-1] if reverse else ids
    x = _matrix(rows, ids, "feature", PREDICTORS, False)
    x.labels["sample"] = dict(zip(ids, range(len(ids)), strict=True))
    for key in ("Island", "Species", "Individual ID"):
        x.info[key] = data[key].tolist()
        x.axis_info["sample"].append(key)
    target = _matrix([[y[k]] for k in labels], labels, "label", ["target"], False)
    params = dict(target_label="target", sample_dim="sample", feature_dim="feature", label_dim="label",
                  cv_folds=3, test_size=.25, random_state=17, output="scores",
                  scale="_nb_" not in name, **MODELS[name][1])
    design.update(excluded=frame.loc[~complete, ID].tolist(), reversed_targets=reverse,
                  target={"FEMALE": 2, "MALE": 10} if classification else "Body Mass (g) / 1000, kg",
                  predictors=PREDICTORS, n=len(ids))
    assert len(ids) == (333 if classification else 342)
    return ([x, target], params, ids, rows, y, PREDICTORS), design


def _reference_class(name, params):
    spec, options = MODELS[name]
    namespace, key = spec.split(".")
    estimator = getattr(import_module("sklearn." + namespace), key)
    kw = {**options, **EXTRA.get(name, {})}
    if name == "logistic_regression":
        penalty = params["penalty"]
        kw["solver"] = "saga" if penalty == "l1" else "lbfgs"
        if "penalty" not in signature(estimator).parameters:
            kw.pop("penalty")
            kw["l1_ratio"] = 1.0 if penalty == "l1" else 0.0
        else:
            kw["penalty"] = penalty
    if name in SEEDED or name.rsplit("_", 1)[0] in SEEDED:
        kw["random_state"] = params["random_state"]
    return estimator, kw


def _arrays(name, ids, rows, y):
    aligned = [(key, row) for key, row in zip(ids, rows, strict=True) if key in y]
    fill = [mean(v for v in column if isfinite(v)) for column in zip(*(r for _, r in aligned), strict=True)]
    valid = [k for k, _ in aligned if isfinite(y[k])]
    x = [r for k, r in aligned if isfinite(y[k])]
    target = [y[k] for k in valid]
    if _classifier(name):
        assert set(target) == {2, 10}
        target = [0 if n == 10 else 1 for n in target]
    return valid, np.array(x, dtype=np.float64), np.array(target), fill


def _split(name, p, x, y):
    from sklearn.model_selection import ShuffleSplit, StratifiedShuffleSplit

    method = StratifiedShuffleSplit if _classifier(name) else ShuffleSplit
    return next(method(n_splits=1, test_size=p["test_size"], random_state=p["random_state"]).split(x, y))


def _direct(name, p, ids, rows, y, columns):
    from sklearn.metrics import accuracy_score, confusion_matrix, precision_recall_fscore_support, roc_auc_score
    from sklearn.model_selection import KFold, StratifiedKFold
    from sklearn.preprocessing import StandardScaler

    cls, kw = _reference_class(name, p)
    valid, x, target, fill = _arrays(name, ids, rows, y)
    train, test = _split(name, p, x, target)
    classification = _classifier(name)

    imputation = []

    def evaluate(tr, te):
        a, b = x[tr], x[te]
        # Independent column means, without using the wrapper's fitted pipeline.
        means = np.array([mean(finite) if (finite := col[np.isfinite(col)].tolist()) else 0.
                          for col in a.T])
        imputation.append(means.tolist())
        a = np.where(np.isnan(a), means, a)
        b = np.where(np.isnan(b), means, b)
        if p["scale"]:
            scaler = StandardScaler().fit(a)
            a, b = scaler.transform(a), scaler.transform(b)
        fitted = cls(**kw).fit(a, target[tr])
        pred = np.asarray(fitted.predict(b)).ravel()
        truth = target[te]
        if classification:
            score = float(accuracy_score(truth, pred))
        else:
            sse = sum((u - v) ** 2 for u, v in zip(truth, pred, strict=True))
            score = float(1 - sse / sum((u - mean(truth)) ** 2 for u in truth))
        return fitted, truth, pred, b, score

    model, truth, pred, features, score = evaluate(train, test)
    splitter = StratifiedKFold if classification else KFold
    cv = splitter(n_splits=p["cv_folds"], shuffle=True, random_state=p["random_state"])
    fold_scores, folds = [], []
    for a, b in cv.split(x[train], target[train]):
        fold_scores.append(evaluate(train[a], train[b])[-1])
        folds.append([valid[j] for j in train[b]])
    if "_nb_" in name:
        signed = np.mean(model.feature_log_prob_, axis=0)
    elif hasattr(model, "coef_"):
        signed = np.asarray(model.coef_).ravel()
    else:
        signed = np.zeros(len(columns))
    assert len(signed) == len(columns)
    if hasattr(model, "feature_importances_"):
        values = model.feature_importances_
    else:
        values = np.abs(signed)
    top = {k: dict(importance=float(v), signed_score=float(sign))
           for k, v, sign in zip(columns, values, signed, strict=True)}
    metrics = dict(n_samples=len(valid), n_features=len(columns), n_test=len(test), n_train=len(train),
                   cv_folds=len(fold_scores), cv_scores=fold_scores, cv_mean=mean(fold_scores), cv_std=pstdev(fold_scores),
                   random_state=p["random_state"], test_size=p["test_size"], scale=p["scale"], target_label="target",
                   top_features=top)
    if classification:
        precision, recall, f1, _ = precision_recall_fscore_support(truth, pred, average="macro", zero_division=0)
        prob = model.predict_proba(features)[:, 1]
        metrics.update(classes=["10", "2"], valid_labels=p.get("valid_labels"), confusion_matrix=confusion_matrix(
            truth, pred).tolist(), test_accuracy=score, test_f1_macro=float(f1), test_recall_macro=float(recall),
            test_precision_macro=float(precision), test_auc=float(roc_auc_score(truth, prob)))
    else:
        errors = [float(abs(a - b)) for a, b in zip(truth, pred, strict=True)]
        metrics.update(test_r2=score, test_mae=mean(errors), test_rmse=sqrt(mean(e * e for e in errors)))
    conditions = dict(train=[valid[i] for i in train], test=[valid[i] for i in test], fold_validation=folds,
                      test_predictions=pred.tolist(), test_targets=truth.tolist(), aligned_column_means=fill,
                      training_column_means=imputation[0], fold_column_means=imputation[1:])
    return [[float(a), float(b)] for a, b in zip(values, signed, strict=True)], metrics, conditions


def _delta(a, b):
    if isinstance(a, dict):
        assert a.keys() == b.keys()
        return max((_delta(a[k], b[k]) for k in a), default=0)
    if isinstance(a, list):
        return max((_delta(x, y) for x, y in zip(a, b, strict=True)), default=0)
    if type(a) in (int, float):
        assert isfinite(a) and isfinite(b)
        return abs(a - b)
    assert a == b
    return 0


def _record(record_property, proof, **data):
    folder = Path(__file__).resolve().parents[1] / "library/seed" / Path(proof["source"]).parent
    modules = ["_ml_common.py"]
    if "_nb_" in proof["operator"]:
        modules.append("_nb_common.py")
    record = dict(proof, versions={lib: version(lib) for lib in ("numpy", "scipy", "scikit-learn")},
                  implementation_helpers={k: _sha(folder / k) for k in modules},
                  test_sha256=_sha(Path(__file__)), **data)
    record_property("source_estimator", json.dumps(record, ensure_ascii=False, sort_keys=True, allow_nan=False))


@pytest.mark.parametrize("name", MODELS)
@pytest.mark.parametrize("case", CASES)
def test_original_estimator_and_form_against_direct_fits(name, case, record_property):
    _compare_fit(name, case, _fixture(name, case), record_property)


@pytest.mark.parametrize("name", MODELS)
@pytest.mark.parametrize("reverse", [False, True], ids=["original", "reversed_targets"])
def test_penguin_estimator_against_direct_fits(name, reverse, record_property):
    fixture, design = _penguins(name, reverse)
    _compare_fit(name, "penguins", fixture, record_property, design)


def _compare_fit(name, case, fixture, record_property, design=None):
    step, proof = _source(name)
    forms, p, ids, rows, y, columns = fixture
    before = [_snapshot(f) for f in forms]
    ctx = _Context(**deepcopy(p))
    cls, kw = _reference_class(name, p)
    config = dict(case=case, inputs=before, parameters=p, reference="sklearn." + MODELS[name][0],
                  reference_options=kw, target_kind="classification" if _classifier(name) else "regression",
                  limitations="Synthetic split and training-fold imputation comparison only. No generalization claim.")
    if design:
        config.update(provenance=design, limitations="Complete-case wrapper comparison on Palmer penguins. "
                      "Row splits may share individuals. No predictive validity or missing-data claim. "
                      "Feature scores drop all sample annotations.")
    expected, expected_metrics, conditions = _direct(name, p, ids, rows, y, columns)
    step.run(ctx, forms)
    assert list(ctx) == ["scores"] and [_snapshot(f) for f in forms] == before
    output = _snapshot(ctx["scores"])
    assert output["labels"] == {"feature": {k: i for i, k in enumerate(columns)},
                                "statistic": {"importance": 0, "signed_score": 1}}
    assert output["dims"] == ["feature", "statistic"] and output["info"] == {"missing_code": None}
    assert not output["axis_info"] and output["dtype"] == "float32"
    raw_metrics = deepcopy(step.export(ctx))
    # The source class has no loader binding in a direct call.
    runtime_name = raw_metrics.pop("name")
    assert runtime_name == step.name and runtime_name in {"unnamed", name}
    top = raw_metrics.pop("top_features")
    assert len(top) == len(columns) and [v["importance"] for v in top] == sorted(
        [v["importance"] for v in top], reverse=True)
    actual = {r["feature"]: dict(importance=r["importance"], signed_score=r["signed_score"]) for r in top}
    metrics = dict(raw_metrics, top_features=actual)
    form_delta = _delta(expected, output["data"])
    log_delta = _delta(expected_metrics, metrics)
    assert form_delta <= FORM_ATOL and log_delta <= ATOL, (form_delta, log_delta)
    _record(record_property, proof, **config, conclusion="matched", conditions=conditions, runtime_name=runtime_name,
            metric="maximum_absolute_difference", expected=expected, output=output, deviation=form_delta,
            tolerance=FORM_ATOL, expected_metrics=expected_metrics, observed_metrics=metrics,
            metrics_deviation=log_delta, metrics_tolerance=ATOL)


@pytest.mark.parametrize("name", MODELS)
def test_invalid_estimator_inputs_rejected_before_fit(name, record_property):
    cases = {}
    for fault, reason in (("dimension", "first axis"), ("target", "target_label"), ("size", "test_size"),
                          ("folds", "cv_folds"), ("overlap", "shared samples"), ("missing", "only 0")):
        step, proof = _source(name)
        forms, params, ids, values, y, columns = _fixture(name, "ordered")
        if fault == "dimension":
            forms[0] = _matrix(values, ids, "feature", columns, True)
        elif fault == "target":
            params["target_label"] = "wrong"
        elif fault == "size":
            params["test_size"] = 1
        elif fault == "folds":
            params["cv_folds"] = 1
        elif fault == "overlap":
            forms[1] = _matrix([[y[k]] for k in ids[:7]], ids[:7], "label", ["target"], False)
        else:
            forms[1].data[:, 1] = np.nan
        before = [_snapshot(f) for f in forms]
        ctx = _Context(**params)
        with pytest.raises(StepError, match=reason) as exc:
            step.run(ctx, forms)
        assert not ctx and before == [_snapshot(f) for f in forms]
        cases[fault] = dict(inputs=before, parameters=params, reason=str(exc.value))
    _record(record_property, proof, case="invalid", conclusion="rejected", rejected=cases)


@pytest.mark.parametrize("name", ["linear_regression", "ridge_regression", "lda_classifier"])
def test_held_out_value_cannot_change_training_coefficients(name, record_property):
    """Changing one held-out value must leave training-only imputation and coefficients unchanged."""
    from sklearn.impute import SimpleImputer
    from sklearn.preprocessing import StandardScaler

    forms, p, ids, rows, y, columns = _fixture(name, "ordered")
    valid, x, target, _ = _arrays(name, ids, rows, y)
    train, test = _split(name, p, x, target)
    assert valid == ids and not set(train).intersection(test)
    missing_row, changed_row = int(train[0]), int(test[0])
    cls, kw = _reference_class(name, p)
    pairs = []
    for shift in (0, 400):
        values = deepcopy(rows)
        values[missing_row][0] = np.nan
        values[changed_row][0] += shift
        forms[0] = _matrix(values, ids, "feature", columns, False)
        forms[0].labels["sample"] = {k: i for i, k in enumerate(ids)}
        before = [_snapshot(f) for f in forms]
        a = np.asarray(values, dtype=float)[train]
        imputer = SimpleImputer(strategy="mean").fit(a)
        clean = StandardScaler().fit_transform(imputer.transform(a))
        fitted = cls(**kw).fit(clean, target[train])
        expected = np.asarray(fitted.coef_).ravel().tolist()
        matched, _, conditions = _direct(name, p, ids, values, y, columns)
        assert conditions["train"] == [valid[i] for i in train] and conditions["test"] == [valid[i] for i in test]
        step, proof = _source(name)
        ctx = _Context(**deepcopy(p))
        step.run(ctx, forms)
        assert before == [_snapshot(f) for f in forms] and list(ctx) == ["scores"]
        output = _snapshot(ctx["scores"])
        assert output["labels"]["feature"] == dict(zip(columns, range(len(columns)), strict=True))
        observed = [row[1] for row in output["data"]]
        gap = _delta(matched, output["data"])
        assert gap <= FORM_ATOL
        pairs.append(dict(inputs=before, shift=shift, training_mean=float(imputer.statistics_[0]),
                          shared_mean=conditions["aligned_column_means"][0], training_only=expected,
                          fold_local_fit=matched, observed=observed, output=output, matched_deviation=gap))
    baseline, changed = pairs
    assert baseline["training_mean"] == changed["training_mean"] and baseline["shared_mean"] != changed["shared_mean"]
    expected_change = _delta(baseline["training_only"], changed["training_only"])
    observed_change = _delta(baseline["observed"], changed["observed"])
    assert expected_change == 0 and observed_change == 0
    _record(record_property, proof, case="holdout", conclusion="matched", comparisons=pairs, parameters=p,
            reference="sklearn.impute.SimpleImputer on training rows, StandardScaler and sklearn." + MODELS[name][0],
            reference_options=kw, train=conditions["train"], test=conditions["test"], missing_id=ids[missing_row],
            changed_id=ids[changed_row], changed_feature=columns[0], metric="max_abs_coefficient_change",
            expected=expected_change, deviation=observed_change, tolerance=FORM_ATOL,
            limitations="Paired synthetic example for a missing training cell and a held-out feature. "
                        "Only one test-set perturbation is checked.")


def test_logistic_l1_penguins(record_property):
    fixture, design = _penguins("logistic_regression", True)
    fixture[1]["penalty"] = "l1"
    _compare_fit("logistic_regression", "penguins_l1", fixture, record_property, design)


def test_unusable_cross_validation_cannot_be_reported_as_success():
    step, _ = _source("linear_regression")
    forms, params, *_ = _fixture("linear_regression", "ordered")
    ctx = _Context(**dict(params, cv_folds=50))
    with pytest.raises(StepError, match="cross-validation failed"):
        step.run(ctx, forms)
    assert not ctx
