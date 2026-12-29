"""Real label and score comparisons for docs/protocol/{operator,form-info}.md."""

import numpy as np
import pandas as pd

from field_observations import ID, PREDICTORS, observations, predictions
from field_reference import Case, form
from scripts import build_classification_library as binary, build_partition_library as partition


def published(module, name, inputs, **params):
    library = module.LIBRARY
    return dict(operator=dict(library_id=library["name"], library_version=library["version"], operator_id=name),
                inputs=inputs, params=params)


def penguin_partitions():
    from test_partition_evidence import PAIR, TOLERANCE, reference

    case = Case("penguin_partitions")
    _, table, _, _, case.details = observations("penguins")
    case.details.update(scope="Two observed partitions of all records by species and island. "
                              "Agreement does not demonstrate clustering accuracy.", coding={})
    annotations = [ID, "Individual ID", "studyName"]
    for key, group in [("left", "Species"), ("right", "Island")]:
        codes = {v: i for i, v in enumerate(sorted(table[group].unique()))}
        case.details["coding"][group] = codes
        table[key] = table[group].map(codes)
        ordered = table if key == "left" else table.iloc[::-1].reset_index(drop=True)
        case.read(key, ordered[[key, group, *annotations]], [key], [group, *annotations])
    summary = dict(samples=len(table), left_classes=table.left.nunique(), right_classes=table.right.nunique(),
                   right_reordered=True)
    for name in sorted(partition.TITLES):
        ref, expected = reference(name, table.left, table.right)
        output = form(pd.DataFrame([expected], index=["comparison"]), list(expected), [])
        output["data"] = [list(expected.values())]
        if name == PAIR:
            assert sum(expected.values()) == len(table)*(len(table)-1)
        ports = dict(left="left.form", right="right.form")
        case.add(name, published(partition, "partition." + name, ports, sample_key=ID),
                 ref["implementation"], output, summary, atol=0. if name == PAIR else TOLERANCE)
        case.write(name)
    return case


def penguin_scores():
    from sklearn.linear_model import LogisticRegression
    from sklearn.preprocessing import StandardScaler
    from test_classification_evidence import ATOL, _REFERENCES, align, params, reference

    case = Case("penguin_scores")
    _, source, _, annotations, case.details = observations("penguins")
    scores, split = predictions(source)
    case.details.update(split=split, second_score="sklearn logistic regression with flipper length alone. "
                        "Same training split and preprocessing, C=1, tol=1e-10, scores rounded to eight decimals.",
                        scope="Recorded sex on the held-out rows. Software comparison only, no decision recommendation.")
    column = [PREDICTORS[-1]]
    train = source.set_index(ID, verify_integrity=True).loc[split["training"]]
    assert not train.index.intersection(scores[ID]).size
    scale = StandardScaler().fit(train[column])
    model = LogisticRegression(solver="lbfgs", tol=1e-10, max_iter=1000)
    model.fit(scale.transform(train[column]), train.Sex.eq("MALE").astype(int))
    assert model.classes_.tolist() == [0, 1] and model.n_iter_.max() < 1000
    scores["flipper_only"] = np.round(model.predict_proba(scale.transform(scores[column]))[:, 1], 8)
    case.read("labels", scores[["male", "probability_male", *annotations]], ["male", "probability_male"], annotations)
    for key, field, data in [("scores", "probability_male", scores.iloc[::-1]),
                             ("scores_b", "flipper_only", scores.sort_values(ID, kind="stable"))]:
        case.read(key, data[[field, *annotations]].reset_index(drop=True), [field], annotations)
    expected_ids = sorted(scores.loc[scores.male.notna(), ID])
    assert len(expected_ids) == 168
    case.details.update(included=expected_ids, excluded=scores.loc[scores.male.isna(), ID].tolist())
    for name in sorted(binary.TITLES):
        settings = dict(params(name), sample_key=ID, target_label="male", score_label="probability_male")
        ports = ["labels"]
        if name != "decision_curve":
            ports.append("scores")
        if name == "roc_comparison":
            settings["score_b"] = "flipper_only"
            ports.append("scores_b")
        inputs = {k: case.expected[k]["form"] for k in ports}
        matched = align(inputs, settings)
        assert matched[0] == expected_ids and matched[-1]["missing_excluded"] == 9
        columns, rows, extra = reference(name, matched, settings)
        expected = form(pd.DataFrame(rows, columns=columns), columns, [])
        expected["data"] = rows
        method = _REFERENCES.get(name, "roc_auc_score, NumPy case-control covariance and scipy.stats.norm")
        operator = published(binary, "classification." + name, {k: k + ".form" for k in ports}, **settings)
        case.add(name, operator, "sklearn.metrics." + method, expected, {**matched[-1], **extra}, atol=ATOL)
        if name in binary.AUC:
            case.expected[name]["positive_relative"] = {"P": 1e-9}
        case.write(name)
    return case
