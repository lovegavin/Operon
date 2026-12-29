"""Independent controls for the analysis graphs under docs/protocol/{operator,form-info}.md."""

from importlib.metadata import version
from itertools import combinations
from pathlib import Path

import numpy as np
import pandas as pd

from field_controls import digest
from field_observations import ID, MASS, PREDICTORS, observations
from field_ratings import public_controls
from field_reference import Case, declared, form


def penguin_pairs():
    from test_binomial_evidence import ATOL, RTOL, _reference
    from test_partial_evidence import ATOL as partial_atol, _reference as partial

    case = Case("penguin_pairs")
    _, table, _, annotations, case.details = observations("penguins")
    # All three branches have the same IDs in different orders, including incomplete rows.
    keys = dict(left=[PREDICTORS[0]], right=[MASS], controls=PREDICTORS[1:])
    orders = dict(left=table, right=table.iloc[::-1], controls=table.sort_values(ID, kind="stable"))
    for key, fields in keys.items():
        case.read(key, orders[key].reset_index(drop=True), fields, annotations)
    inputs = {k: case.expected[k]["form"] for k in keys}
    params = dict(pairing="position", missing="complete", samples="strict", id_column=ID,
                  left_label="exposure", right_label="outcome")
    ref, summary = partial("penguins", inputs, params)
    mask = table[[*PREDICTORS, MASS]].notna().all(axis=1)
    assert summary["sample_ids"] == table.loc[mask, ID].tolist() and summary["n"] == 342
    for key, rows in orders.items():
        assert summary["excluded"][key] == rows.loc[~mask.reindex(rows.index), ID].tolist()
    node = declared("partial.pearson", {k: k + ".form" for k in keys}, **params)
    case.add("partial", node, "statsmodels OLS and scipy pivoted QR, complete cases by ID", ref, summary,
             atol=partial_atol)
    case.expected["partial"]["positive_relative"] = {"p": 5e-10}
    case.write("partial")

    # Treat sex as a binary indicator only for rows with recorded values in the two named categories.
    known = table.Sex.isin(["MALE", "FEMALE"])
    groups = table.loc[known].groupby(["studyName", "Species", "Island"], sort=False)
    block = groups.Sex.agg(males=lambda s: (s == "MALE").sum(), measured="size").reset_index()
    labels = ["studyName", "Species", "Island"]
    block["cohort"] = block[labels].agg("|".join, axis=1)
    assert block.cohort.is_unique and block.measured.sum() == 333
    case.details.update(excluded_sex=table.loc[~known, ID].tolist(),
                        members={"|".join(k): frame[ID].tolist() for k, frame in groups},
                        scope="Numerical checks only. Observed sex composition by study, species and island. "
                              "No sampling, independence, causality or population claim.")
    cols = ["cohort", *labels]
    case.read("cohorts", block, ["males", "measured"], cols, counts=True)
    options = dict(successes="males", trials="measured", confidence=.95, method="clopper_pearson")
    params = dict(options, sample_key="cohort", confirm_binomial=True)
    rows = _reference(case.expected["cohorts"]["form"], params)
    fields = ["successes", "trials", "p_hat", "ci_low", "ci_high"]
    expected = form(pd.concat([block[cols], pd.DataFrame(rows, columns=fields)], axis=1),
                    fields, cols, representation="binomial.interval")
    expected["data"] = rows
    case.add("interval", declared("binomial.interval", dict(form="cohorts.form"), **params),
             "statsmodels proportion_confint(beta) and scipy inverse incomplete beta", expected,
             dict(options, rows=len(block)), atol=ATOL["interval"])
    case.expected["interval"]["positive_relative"] = {k: RTOL for k in ("ci_low", "ci_high")}
    case.write("interval")
    return case


def _experiment(case, name):
    from test_public_case_matrix import DATA_COMMIT, FILES

    base, controls = public_controls()
    key = name + ".csv"
    expected, pin = FILES[name]
    assert controls["inputs"][key] == pin
    data = pd.read_csv(base / key, dtype={"rownames": str})
    assert len(data) == expected and data.rownames.is_unique and not data.isna().any().any()
    case.details = dict(source=dict(file=key, sha256=pin, rows=expected,
                        url=f"https://raw.githubusercontent.com/vincentarelbundock/Rdatasets/{DATA_COMMIT}/csv/datasets/{key}"),
                        external_reference_versions=controls["versions"], generator=controls["generator"],
                        r_script=controls["r_script"])
    return data, controls


def spray_contrasts():
    from test_posthoc_evidence import ATOL, RTOL, _reference

    case = Case("spray_contrasts")
    data, controls = _experiment(case, "InsectSprays")
    ref = controls["sprays"]
    order = ref["order"]
    assert order == list("FEDCBA")
    assert [data.loc[data.spray == k, "count"].tolist() for k in order] == ref["counts"]
    case.details.update(members={k: g.rownames.tolist() for k, g in data.groupby("spray")},
                        scope="Independent spray groups with tied counts. Software comparisons only.")
    case.read("sprays", data, ["count"], ["rownames", "spray"])
    params = dict(sample_key="rownames", group_key="spray", group_order=",".join(order),
                  confirm_independent=True, alternative="two-sided", adjustment="holm",
                  output_labels="variable,first,second")
    control = dict(inputs=ref["counts"], pairs=[list(v) for v in combinations(range(len(order)), 2)],
                   probabilities=ref["p"])
    for name in ["conover", "dunn"]:
        rows, labels, info, columns, summary = _reference(
            name, "sprays", case.expected["sprays"]["form"], params, external=[control])
        out = form(pd.DataFrame(rows, columns=columns).assign(**{k: info[k] for k in labels}),
                   columns, labels, representation="posthoc." + name)
        out["data"] = rows
        assert out["info"] == info and len(rows) == 15
        case.add(name, declared("posthoc." + name, dict(form="sprays.form"), **params),
                 "scikit_posthocs.posthoc_" + name + ", scipy midranks, statsmodels OLS contrasts and Holm",
                 out, summary, atol=ATOL[name])
        case.expected[name]["positive_relative"] = {k: RTOL for k in ("p", "adjusted_p")}
        case.write(name)
    return case


def tooth_probabilities():
    from scipy import stats
    from test_probability_evidence import ATOL, CORRECTION, FISHER, STOREY, _reference

    case = Case("tooth_probabilities")
    teeth, controls = _experiment(case, "ToothGrowth")
    ref = controls["tooth"]
    names = ["dose_0.5", "dose_1", "dose_2"]
    members, observed = {}, []
    for name, (dose, group) in zip(names, teeth.groupby("dose"), strict=True):
        assert name == f"dose_{dose:g}"
        arms = [group.loc[group.supp == key] for key in ("OJ", "VC")]
        assert all(len(g) == 10 for g in arms)
        members[name] = {g.supp.iloc[0]: g.rownames.tolist() for g in arms}
        observed.append(float(stats.ttest_ind(*(g.len for g in arms), equal_var=False).pvalue))
    assert [round(p, 12) for p in observed] == ref["welch"]
    assert len({key for block in members.values() for ids in block.values() for key in ids}) == 60
    case.details.update(members=members, welch_unrounded=observed, reference="R t.test and scipy.stats.ttest_ind",
                        scope="Two-sided OJ vs VC within each distinct dose. Inputs rounded to 12 decimals. "
                              "Fixed-lambda comparison on three tests only. No claim of reliable FDR estimation.")
    p = ref["welch"]
    frame = pd.DataFrame(dict(contrast=names, endpoint="len", raw_p=p))
    case.read("tests", frame, ["raw_p"], ["contrast", "endpoint"])
    combined = pd.DataFrame([p], columns=names).assign(contrast="OJ vs VC", endpoint="len")
    case.read("arms", combined, names, ["contrast", "endpoint"])
    base = dict(column="raw_p", sample_key="contrast", confirm_raw=True)
    for name, key, params in [
        (FISHER, "arms", dict(sample_key="contrast", columns=",".join(names[::-1]), confirm_independent=True)),
        (CORRECTION, "tests", dict(base, method="by", alpha=.05)),
        (STOREY, "tests", {**base, "lambda": .5}),
    ]:
        source = case.expected[key]["form"]
        if name == STOREY:
            tail = sum(v >= .5 for v in p)
            weight = min(1., 2*tail/len(p))
            assert weight == ref["pi0"]
            np.testing.assert_allclose(stats.false_discovery_control(p)*weight, ref["q"], atol=ATOL[name], rtol=0)
            method = "Bioconductor qvalue::qvalue(lambda=.5, lfdr.out=FALSE), scipy BH and fixed tail estimate"
            rows, columns = [[v] for v in ref["q"]], ["qvalue"]
            summary = {"column": "raw_p", "tests": 3, "lambda": .5, "tail": tail, "pi0": weight}
        else:
            rows, columns, summary, _, reference = _reference(name, dict(form=source), params, 0)
            method = reference["implementation"]
        data = combined if name == FISHER else frame
        fields = columns if name == FISHER else ["raw_p", *columns]
        out = form(pd.concat([data, pd.DataFrame(rows, columns=columns)], axis=1), fields,
                   ["contrast", "endpoint"], representation="probability." + name)
        if name == CORRECTION:
            for row, expected in zip(out["data"], rows, strict=True):
                row[-1] = expected[-1]
        case.add(name, declared("probability." + name, dict(form=key + ".form"), **params),
                 method, out, summary, atol=ATOL[name])
        case.expected[name]["positive_relative"] = {k: 5e-13 for k in columns if k != "significant"}
        case.write(name)
    return case


def camera(*, full=False):
    import skimage
    from skimage import data, filters

    case = Case("rejected_camera_size" if full else "camera_otsu")
    path = Path(skimage.__file__).parent / "data" / "camera.png"
    assert digest(path) == "b0793d2adda0fa6ae899c03989482bff9a42d3d5690fc7e3648f2795d730c23a"
    a = data.camera()
    assert a.shape == (512, 512) and a.dtype == np.uint8
    stride = 1 if full else 2
    pixels = a[::stride, ::stride]
    case.details = dict(source=dict(file="skimage/data/camera.png", sha256=digest(path), license="CC0",
                        creator="Lav Varshney", dimensions=list(a.shape)), stride=stride, offset=[0, 0],
                        reference_versions={"scikit-image": version("scikit-image")},
                        scope="Grayscale pixels projected to CSV. Check the mask, not PNG decoding or accuracy "
                              "against human foreground labels. No interpolation.")
    fields = [f"c{i}" for i in range(0, a.shape[1], stride)]
    frame = pd.DataFrame(pixels, columns=fields).assign(scanline=[str(i) for i in range(0, a.shape[0], stride)])
    case.read("image", frame, fields, ["scanline"])
    if full:
        return case, "image", "Input exceeds the tabular Form size limit"
    level = float(filters.threshold_otsu(pixels))
    selected = pixels > level
    mask = form(frame, fields, ["scanline"], transform="grayscale.otsu_mask")
    mask["data"] = selected.astype(int).tolist()
    summary = dict(foreground="bright", threshold=level, pixels=pixels.size, foreground_pixels=int(selected.sum()),
                   foreground_fraction=float(selected.mean()), constant=False)
    case.add("mask", declared("grayscale.otsu_mask", dict(form="image.form"), foreground="bright"),
             "skimage.filters.threshold_otsu on uint8 and numpy greater", mask, summary)
    case.write("mask")
    return case
