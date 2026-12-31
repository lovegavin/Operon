"""Field statistics and independent reference values under docs/protocol/operator.md."""

from itertools import combinations
import json
import os
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from scipy import stats

from field_analysis import _experiment
from field_classification import published
from field_controls import digest
from field_observations import BASE, ID, MASS, PREDICTORS, observations
from field_ratings import _ratings
from field_reference import Case, form
from scripts import build_statistics_library as statistics, build_twosample_library as two
import test_statistics_contingency_evidence as contingency
import test_statistics_exact_evidence as exact
import test_statistics_normality_evidence as normal
import test_statistics_observation_evidence as samples
import test_statistics_validation_evidence as correction
import test_twosample_evidence as twosample


def _add(case, name, key, opts, method, out, summary, tolerance, relative, *, module=statistics):
    prefix = module.LIBRARY["name"].removeprefix("operonsi-")
    node = published(module, prefix + "." + name, dict(form=key + ".form"), **opts)
    case.add(name, node, method, out, summary, atol=tolerance)
    case.expected[name].update(positive_relative={name + "_p": relative}, numeric_lists=["summary/values"])
    case.write(name)


def _test(case, key, name, params, method, statistic, labels, sizes, rows, *, module=statistics):
    source = case.expected[key]["form"]
    fields = sorted(source["labels"]["feature"], key=source["labels"]["feature"].get)
    label = name + "_p"
    frame = pd.DataFrame({label: [float(row[1]) for row in rows], "test_id": fields})
    assert frame[label].between(0, 1, inclusive="right").all()
    out = form(frame, [label], ["test_id"], representation="pvalue")
    log = dict(test=name, parameters=params, groups=labels, sizes=sizes, features=fields, statistic=statistic,
               values=[float(row[0]) for row in rows], p_value_column=label)
    _add(case, name, key, params, method, out, log, samples.ABS_TOL, samples.REL_TOL, module=module)


def _measures(case, key, data, fields, methods, *, identifier, group=None, pair=None, first=None):
    for name in methods:
        params = dict(sample_key=identifier, output_key="test_id", design="one_sample")
        labels = []
        if group is not None:
            params.update(group_key=group, design="independent")
            labels = sorted(data[group].unique())
        if first is not None:
            params["first"] = first
            labels.sort(key=lambda v: v != first)
        if pair:
            params.update(pair_key=pair, design="paired")
        module = two if name in two.METHODS else statistics
        if module is two:
            method, statistic = twosample.REFERENCES[name]
        else:
            method, _, statistic = samples.METHODS[name]
        if (first is not None and name != "mood_median_test") or name == "ttest_one_sample":
            params["alternative"] = "two-sided"
        params.update({
            "levene": dict(center="median"), "ttest_independent": dict(equal_var=False),
            "mood_median_test": dict(ties="below", correction=True),
            "yuen_test": dict(trim=.2), "ttest_one_sample": dict(popmean=3700.),
        }.get(name, {}))
        opts = {k: v for k, v in params.items() if k in ("center", "alternative", "equal_var", "trim",
                                                         "ties", "correction", "popmean")}
        if name in ("anova", "welch_anova", "yuen_test"):
            opts["equal_var"] = name == "anova"
        if name == "mann_whitney":
            opts.update(method="asymptotic", use_continuity=True)
        results = []
        for field in fields:
            if pair:
                pivot = data.pivot(index=pair, columns=group, values=field)
                assert not pivot.isna().any().any()
                arrays = [pivot[label].to_numpy(dtype=float) for label in labels]
            elif group is not None:
                arrays = [data.loc[data[group] == label, field].to_numpy(dtype=float) for label in labels]
            else:
                arrays = [data[field].to_numpy()]
            if name == "var_test":
                x, y = arrays
                ratio = np.var(x, ddof=1) / np.var(y, ddof=1)
                dist = stats.f(len(x)-1, len(y)-1)
                results.append((ratio, 2*min(dist.sf(ratio), dist.cdf(ratio))))
            else:
                ref = getattr(stats, method)(*arrays, **opts)
                results.append((ref.statistic, ref.pvalue))
        _test(case, key, name, params, "scipy.stats." + method + " " + json.dumps(opts, sort_keys=True),
              statistic, labels, list(map(len, arrays)), results, module=module)


def penguin_groups():
    case = Case("penguin_groups")
    _, table, _, annotations, case.details = observations("penguins")
    fields = [*PREDICTORS, MASS]
    included = table.Species.str.startswith("Adelie ") & table.Sex.isin(["FEMALE", "MALE"])
    data = table.loc[included].reset_index(drop=True)
    assert len(data) == 146 and data[fields].notna().all().all()
    case.details.update(excluded=table.loc[~included, ID].tolist(),
                        scope="Adelie with recorded sex. Compare computations across traits. "
                              "Observed nest pairing and sex differences preclude general inference on scale.")
    case.read("traits", data, fields, annotations)
    _measures(case, "traits", data, fields, ["ttest_independent", "var_test", "mann_whitney", *two.METHODS],
              identifier=ID, group="Sex", first="MALE")
    for name in correction.METHODS:
        p = [row[0] for row in case.expected["ttest_independent"]["form"]["data"]]
        method, rule, expected = correction.reference(name, p)
        label = name + "_p"
        out = form(pd.DataFrame({label: expected, "test_id": fields}), [label], ["test_id"], transform=name)
        log = dict(tests=len(p), adjustment=name, source_column="ttest_independent_p", adjusted_column=label)
        # The upstream t distribution is independently evaluated. Test the adjustment again on the exact
        # OperonSI values below to distinguish upstream rounding from adjustment error.
        _add(case, name, "ttest_independent", correction.PARAMS, method["implementation"] + " " + rule,
             out, log, correction.LIMIT, samples.REL_TOL)
        case.expected[name]["recheck_adjustment"] = True
    case.read("mass", data[[MASS, ID, "Sex"]], [MASS], [ID, "Sex"])
    _measures(case, "mass", data, [MASS], ["ttest_one_sample"], identifier=ID)
    return case


def spray_groups():
    case = Case("spray_groups")
    data, _ = _experiment(case, "InsectSprays")
    case.details.update(scope="Six independent spray groups. Compare classical and unequal-variance methods "
                              "on counts with ties. No claim of normality, equal variance or treatment efficacy.")
    case.read("sprays", data, ["count"], ["rownames", "spray"])
    _measures(case, "sprays", data, ["count"], ["anova", "welch_anova", "bartlett", "levene", "kruskal"],
              identifier="rownames", group="spray")
    return case


def chick_blocks():
    from test_public_case_matrix import DATA_COMMIT, FILES

    case = Case("chick_blocks")
    if not (folder := os.getenv("OPERONSI_PUBLIC_INPUTS")):
        pytest.skip("Set OPERONSI_PUBLIC_INPUTS to the pinned public data")
    path = Path(folder) / "ChickWeight.csv"
    count, pin = FILES["ChickWeight"]
    assert digest(path) == pin
    data = pd.read_csv(path, dtype=str)
    data.weight = data.weight.astype(int)
    assert len(data) == count and data.rownames.is_unique and not data.duplicated(["Chick", "Time"]).any()
    complete = data.groupby("Chick").Time.transform("nunique") == data.Time.nunique()
    block = data.loc[complete].reset_index(drop=True)
    assert block.shape[0] == 45*12
    paired = block.loc[block.Time.isin(["0", "2"])].iloc[::-1].reset_index(drop=True)
    case.details = dict(source=dict(file=path.name, rows=count, sha256=pin,
                        url=f"https://raw.githubusercontent.com/vincentarelbundock/Rdatasets/{DATA_COMMIT}/csv/datasets/{path.name}"),
                        incomplete=data.loc[~complete, "Chick"].unique().tolist(), unit="g", time="days",
                        scope="Complete 12-visit blocks only. Compare first two visits on the same complete cohort. "
                              "No dropout correction or causal interpretation.")
    for key, frame, method, first in [("visits", block, "friedman", None), ("first_two", paired, "ttest_paired", "2")]:
        case.read(key, frame, ["weight"], ["rownames", "Chick", "Time", "Diet"])
        _measures(case, key, frame, ["weight"], [method], identifier="rownames", group="Time", pair="Chick",
                  first=first)
    return case


def abalone_moments(*, extreme=False):
    case = Case("rejected_abalone_tail" if extreme else "abalone_moments")
    source = json.loads((BASE / "expected.json").read_bytes())["abalone"]
    path = BASE / source["file"]
    assert digest(path) == source["sha256"]
    data = pd.read_csv(path, header=None, names=source["fields"], float_precision="round_trip")
    data[ID] = (data.index + 1).astype(str)
    assert len(data) == 4177 and data.category.value_counts().sort_index().tolist() == source["counts"]
    case.details = dict(source=source, identifier="One-based physical record number",
                        scope="Use all observations in original order. Test representable and underflowing tails.")
    fields = ["height"] if extreme else ["length", "diameter", "whole", "shell"]
    case.read("abalone", data, fields, [ID, "category"])
    for name in (["jarque_bera"] if extreme else normal.METHODS):
        opts = dict(next(normal.settings(name)), sample_key=ID)
        ref, _, groups, sizes, values = normal.reference(name, case.expected["abalone"]["form"], opts)
        if extreme:
            assert values[0][1] == 0. and values[0][0] > 1e6
            case.details.update(reference=ref, statistic=values[0][0], scipy_underflow=True)
            node = published(statistics, "statistics." + name, dict(form="abalone.form"), **opts)
            case.graph["nodes"].append(dict(node, id=name))
            case.write(name)
            return case, name, "Statistic or tail probability outside the supported range"
        _test(case, "abalone", name, opts, ref["implementation"], normal.METHODS[name][2], groups, sizes, values)
    return case


def _tables(case, key, columns, frame, methods):
    annotations = ["test_id", "contrast"]
    case.read(key, frame, columns, annotations, counts=True)
    counts = frame[columns].to_numpy().tolist()
    for name in methods:
        column = name + "_p"
        summary = dict(test=name, tests=len(frame), count_columns=columns, p_value_column=column)
        if name in contingency.METHODS:
            params = contingency.parameters(name)
            ref, options, expected = contingency.reference(name, counts, params)
            method = ref["implementation"] + " " + json.dumps(options)
            cells = [row[2:] for row in expected]
            sparse = [k for k, values in zip(frame.test_id, cells, strict=True) if min(values) < 5]
            summary.update(parameters=params, expected=cells, expected_below_five=sparse, degrees_of_freedom=1,
                           statistic=contingency.METHODS[name][0], values=[row[0] for row in expected])
            probabilities = [row[1] for row in expected]
            tolerance = contingency.TOLERANCE
        else:
            params = exact.params(name, "two-sided")
            results = [exact.reference(name, row, "two-sided") for row in counts]
            method = results[0][0]["implementation"]
            probabilities = [p for _, p in results]
            summary.update(design=exact.DESIGN[name], alternative="two-sided")
            tolerance = exact.ABS_TOL
        out = form(frame.assign(**{column: probabilities}), [column], annotations, representation="pvalue")
        _add(case, name, key, params, method, out, summary, tolerance, exact.REL_TOL)


def tooth_tables():
    case = Case("tooth_tables")
    data, _ = _experiment(case, "ToothGrowth")
    rows, members = [], {}
    for dose, frame in data.groupby("dose"):
        table = pd.crosstab(frame.supp, frame.len.ge(20)).reindex(index=["OJ", "VC"], columns=[False, True])
        key = f"dose_{dose:g}"
        members[key] = frame.rownames.tolist()
        assert table.to_numpy().sum() == 20
        rows.append([key, "OJ vs VC", *table.to_numpy().ravel().tolist()])
    case.details.update(members=members, cutoff=20, rows=["OJ", "VC"], columns=["len < 20", "len >= 20"],
                        scope="Fixed numerical cut within dose. Record sparse expected cells. "
                              "Agreement with a calculation is no evidence of asymptotic suitability.")
    counts = pd.DataFrame(rows, columns=["test_id", "contrast", *exact.TABLE])
    _tables(case, "independent", exact.TABLE, counts, ["fisher_exact", "chi_square", "g_test"])
    return case


def matched_tables():
    case = Case("matched_tables")
    data = _ratings(case, "SC_test")
    case.details.update(scope="Matched pairs among the first three experts, same 34 observations. "
                              "Positive rating vs nonpositive for binary tables. First minus second for the signs.")
    binary, signs = [], []
    for a, b in combinations(["E1", "E2", "E3"], 2):
        key = a + "_" + b
        table = pd.crosstab(data[a].gt(0), data[b].gt(0)).reindex(index=[False, True], columns=[False, True])
        diff = data[a] - data[b]
        binary.append([key, a + " vs " + b, *table.to_numpy().ravel().tolist()])
        signs.append([key, a + " vs " + b, int((diff > 0).sum()), int((diff < 0).sum()), int((diff == 0).sum())])
    for key, rows, fields, name in [("paired", binary, exact.TABLE, "mcnemar"),
                                     ("signs", signs, exact.SIGNS, "sign_test")]:
        frame = pd.DataFrame(rows, columns=["test_id", "contrast", *fields])
        assert (frame[fields].sum(axis=1) == len(data)).all()
        _tables(case, key, fields, frame, [name])
    return case
