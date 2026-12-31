"""Recheck recorded source discrepancies under docs/protocol/operator.md and form-info.md."""

from collections import Counter
from copy import deepcopy
from fractions import Fraction
from hashlib import sha256
from importlib.metadata import version
import json
import math
import os
from pathlib import Path
from platform import python_version
import subprocess
import tarfile
from xml.etree import ElementTree

import numpy as np
import pytest

from scripts.build_official_library import SEED
from src.core import StepError
from test_seed_observation_statistics import _Context
from test_source_file_measurements import _sha, _source
from test_source_partition_measurements import _matrix, _snapshot


SCRIPT = Path(__file__).with_name("stats_difference_reference.R")
ALPHAS = (0.001, 0.01, 0.05, 0.1, 0.5)
MOOD = ("mood_median", "mood_scale")
GRUBBS = "grubbs_test"
MK = "mann_kendall"
RANK = "rank_test"
STRICT = "turning_point_test"
TURN = "turning_point"
TARGET = {GRUBBS: 2, MK: 5, RANK: 5, TURN: 1, STRICT: 1, MOOD[0]: 6, MOOD[1]: 5}
TOL = dict(float64_rtol=2e-9, float64_atol=5e-11, float32_rtol=7e-8, float32_atol=2e-14,
           critical_value_atol=1e-9, positive_probability_atol=0, integer_atol=0)
REPLAY = pytest.mark.skipif(not os.getenv("OPERONSI_STATS_PROGRESS"),
                            reason="Requires a pinned source comparison report and live R references")


def _digest(value):
    return sha256(json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False,
                             separators=(",", ":")).encode()).hexdigest()


def _baseline(path, pin):
    assert _sha(path) == pin
    report = json.loads(path.read_bytes())
    assert report["acceptance"] is False
    selected = [r for r in report["original"]["results"] if r["id"] in TARGET and r["has_difference"]]
    wanted = {(t["xml"], t["test"], t["property"]): (r, t) for r in selected
              for t in r["measurements"] if t["category"] == "difference"}
    assert Counter(r["id"] for r, _ in wanted.values()) == TARGET
    records = {}
    for spec in report["inputs"]["source"]:
        source = Path(spec["path"])
        if source.name not in {key[0] for key in wanted}:
            continue
        assert _sha(source) == spec["sha256"]
        for test in ElementTree.parse(source).iter("testcase"):
            name = test.get("classname") + "::" + test.get("name")
            for prop in test.iter("property"):
                key = source.name, name, prop.get("name")
                if key not in wanted:
                    continue
                entry, evidence = wanted.pop(key)
                assert not any(test.find(k) is not None for k in ("failure", "error", "skipped"))
                raw = prop.get("value")
                assert sha256(raw.encode()).hexdigest() == evidence["sha256"]
                proof = json.loads(raw)
                assert proof["conclusion"] == "discrepancy" and proof["entry_point"] == entry["entry_point"]
                assert proof["protocol_identity"] is None and proof["acceptance"] is False
                assert proof["operator"] == entry["id"] and proof["case"] == evidence["case"]
                assert _sha(SCRIPT.parent / evidence["driver"]) == evidence["test_sha256"] == proof["test_sha256"]
                for helper, expected in evidence["helpers"].items():
                    assert _sha(SCRIPT.parents[1] / helper) == expected
                pair = entry["id"], proof["case"]
                assert pair not in records
                binding = dict(junit=spec, test=name, property=key[2], sha256=evidence["sha256"],
                               definition_sha256=entry["definition_sha256"], issue=proof["issue"],
                               tolerance=proof["tolerance"], versions=proof["versions"])
                if key[2] == "source_weather_r_raw":
                    companion, = [p.get("value") for p in test.iter("property") if p.get("name") == "source_weather"]
                    checked = json.loads(companion)
                    assert checked["conclusion"] == "matched"
                    assert all(checked[k] == proof[k] for k in ("source_sha256", "inputs", "parameters", "case"))
                    binding["full_observation_sha256"] = _digest(checked["observed"])
                records[pair] = proof, binding
    assert not wanted
    return records


def _arms(groups, ids, name):
    values = np.concatenate(groups)
    codes = np.repeat([0, 1], list(map(len, groups)))
    order = np.arange(len(codes))[::-1]
    # mood_median assigns arms by their first appearance in the metadata.
    if name == "mood_median":
        order = np.r_[order[codes[order] == 0], order[codes[order] == 1]]
    forms = [_matrix(values[:, None], ids, "feature", ["measure"], True),
             _matrix(codes[order, None], [ids[i] for i in order], "field", ["arm"], False)]
    params = dict(group_label="arm", alternative="two-sided", output="test")
    if name == "mood_scale":
        params.update(group_a="0", group_b="1")
    return forms, params


def _original(name, case):
    from test_source_classical_tables import _table
    from test_source_dispersion_tied_ranks import _pair
    from test_source_univariate_statistics import _fixture
    from test_source_weather_series import _sample

    if name == GRUBBS:
        form, params, _, data = _fixture(name, case)
        return [form], params, [np.ravel(data)], None
    if name == "mood_scale":
        groups, ids, src = _pair(case)
        forms, params = _arms(groups, ids, name)
        return forms, params, groups, src if "sha256" in src else None
    if name == "mood_median":
        forms, params, x, arms, src = _table(name, case)
        return forms, params, [x[(arms == i) & np.isfinite(x[:, 0]), 0] for i in (0, 1)], src
    forms, params, data, src = _sample(name, case)
    columns = data.T if name == MK else data.T[:1]
    return forms, params, [v[np.isfinite(v)] for v in columns], src


def _extra_cases():
    from field_observations import ID, observations
    from test_source_classical_tables import _table

    # Keep all weather columns in this exploratory screen, including the constant one.
    _, table, fields, _, details = observations("huairou")
    for field in fields:
        values = table[field].to_numpy()
        form = _matrix(values[:, None], table[ID].tolist(), "feature", [field], False)
        finite = values[np.isfinite(values)]
        params = dict(output="result", value_label=field)
        yield RANK, "weather_" + field, ([form], params, [finite], dict(source=details["source"], field=field,
                                                                      removed=len(values)-len(finite)))

    _, _, x, _, source = _table("shapiro", "original")
    values = x[:, source["columns"].index("Volume")]
    form = _matrix(values[:, None], source["row_ids"], "feature", ["Volume"], False)
    yield GRUBBS, "trees_volume", ([form], dict(output="result", value_label="Volume", two_sided=True),
                                  [values], dict(source, selected="Volume"))
    for name, case in ((GRUBBS, "two_high"), (GRUBBS, "two_low"),
                       (RANK, "reverse"), (TURN, "ordered"), (STRICT, "unsupported_ties"),
                       ("mood_median", "untied"), ("mood_scale", "untied")):
        yield name, case, _original(name, case)
    forms, params, samples, source = _original("mood_median", "greater")
    meta = forms[1]
    forms[1] = _matrix(meta.data[::-1], meta.info["origin"][::-1], "field", ["group"], False)
    yield "mood_median", "reversed_metadata", (forms, params, samples[::-1],
                                               dict(source, metadata_group_order=["trt1", "ctrl"]))
    for name in MOOD:
        for tie in (0, 5):
            pooled = np.arange(1., 13.)
            pooled[tie + 1] = pooled[tie]
            groups = [pooled[[0, 1, 2, 3, 4, 11]], pooled[5:11]]
            forms, params = _arms(groups, list(map(str, range(12))), name)
            yield name, f"tie_at_{tie}", (forms, params, groups, None)
        pooled = np.arange(1., 353.)
        groups = [pooled[88:264], np.r_[pooled[:88], pooled[264:]]]
        forms, params = _arms(groups, list(map(str, range(len(pooled)))), name)
        yield name, "small_positive_tail", (forms, params, groups, None)
    for name, case, values in ((GRUBBS, "small_positive_tail", np.r_[np.arange(49.), 5000.]),
                               (RANK, "symmetric_ties", np.r_[np.zeros(30), 1., np.zeros(30)]),
                               (MK, "symmetric_ties", np.r_[np.zeros(30), 1., np.zeros(30)])):
        form = _matrix(values[:, None], list(map(str, range(len(values)))), "feature", ["v"], False)
        params = dict(output="result", time_dim="sample") if name == MK else dict(output="result", value_label="v")
        if name == GRUBBS:
            params["two_sided"] = True
        yield name, case, ([form], params, [values], None)


def _record(name, case, sample, prior=None):
    from jsonschema import validate

    forms, params, groups, src = sample
    step, identity = _source(name)
    step.name = name
    path = SEED / identity["source"]
    validate(params, json.loads((path.parent / step.parameters_file).read_bytes()))
    before = list(map(_snapshot, forms))
    record = dict(identity, definition_sha256=_digest(step.definition), case=case, parameters=params, inputs=before,
                  samples=[list(map(float, x)) for x in groups], provenance=src, prior=None,
                  test_sha256=_sha(Path(__file__)))
    if prior:
        old, binding = prior
        for key in ("entry_point", "version", "source", "source_sha256", "parameters_sha256", "parameters"):
            assert record[key] == old[key], (name, case, key)
        assert record["definition_sha256"] == binding["definition_sha256"]
        assert before == (old["inputs"] if "inputs" in old else [old["input"]])
        if name != GRUBBS:
            assert old["provenance"] == src
        record["prior"] = binding
    ctx = _Context(**deepcopy(params))
    if case == "weather_RAIN":
        assert name == RANK and len(set(record["samples"][0])) == 1
        with pytest.raises(StepError, match="zero variance") as exc:
            step.run(ctx, forms)
        assert not ctx
        record.update(observed={"error": str(exc.value)}, conclusion="rejected_constant_series")
    elif case == "unsupported_ties":
        with pytest.raises(StepError, match="consecutive ties") as exc:
            step.run(ctx, forms)
        assert not ctx and name == STRICT
        record.update(observed={"error": str(exc.value)}, conclusion="rejected_adjacent_ties")
    else:
        step.run(ctx, forms)
        assert list(ctx) == [params["output"]]
        output = _snapshot(ctx[params["output"]])
        log = step.export(ctx)
        record["observed"] = dict(form=output, log=log)
        if prior:
            if "full_observation_sha256" in binding:
                assert _digest(record["observed"]) == binding["full_observation_sha256"]
            if name == "mood_scale":
                assert output == old["observed"] and log == old["observed_log"]
            elif name == "mood_median" or name == GRUBBS:
                assert record["observed"] == old["observed"]
            elif name == MK:
                assert [r[3] for r in output["data"]] == old["observed"]
            else:
                assert [log["p" if name == STRICT else "p_value"]] == old["observed"]
    assert list(map(_snapshot, forms)) == before and ctx.step_params == params and not ctx.metadata
    return record


def _r(records, work):
    from test_source_univariate_statistics import OUTLIERS

    archive = Path(os.environ["OPERONSI_OUTLIERS_SOURCE"])
    runtime = Path(os.environ["OPERONSI_CLASSICAL_R"])
    assert _sha(archive) == OUTLIERS
    with tarfile.open(archive, "r:gz") as tar:
        for name in ("grubbs.test.R", "pgrubbs.R", "qgrubbs.R"):
            (work / name).write_bytes(tar.extractfile("outliers/R/" + name).read())
    lines = []
    for r in records:
        if r["case"] == "weather_RAIN":
            continue
        groups = r["samples"]
        kind = r["operator"]
        tail = r["parameters"].get("alternative", "two-sided")
        chunks = [[s] for s in groups] if kind == MK else [groups]
        for parts in chunks:
            fields = [kind, tail, len(parts[0]), *(x for part in parts for x in part)]
            lines.append(" ".join(map(str, fields)) + "\n")
    run = subprocess.run([str(runtime), "--vanilla", "--slave", "-f", str(SCRIPT), "--args", str(work)],
                         check=True, text=True, input="".join(lines), capture_output=True, timeout=90)
    header, *rows = run.stdout.splitlines()
    versions = dict(zip(("R", "stats", "randtests", "Kendall"), header.split(), strict=True))
    assert len(rows) == len(lines) and versions["stats"] == versions["R"] == "4.3.3"
    rows = iter(rows)
    for r in records:
        if r["case"] == "weather_RAIN":
            r["r_values"] = []
            continue
        n = len(r["samples"]) if r["operator"] == MK else 1
        r["r_values"] = [list(map(float, next(rows).split())) for _ in range(n)]
    return dict(**versions, outliers="0.15", outliers_sha256=OUTLIERS, executable_sha256=_sha(runtime),
                script_sha256=_sha(SCRIPT), stderr=run.stderr, input_sha256=sha256("".join(lines).encode()).hexdigest(),
                output_sha256=sha256(run.stdout.encode()).hexdigest())


def _tail(z, alternative="two-sided"):
    if alternative == "two-sided":
        return math.erfc(abs(z)/math.sqrt(2))
    return math.erfc((z if alternative == "greater" else -z)/math.sqrt(2))/2


def _allocation_moments(x, y):
    # Exact integer counts and first two raw moments over all assignments
    # of m labels. Scores are squared centered ranks, averaged within ties.
    values = [*x, *y]
    size = len(values)
    scores = {}
    offset = 0
    for k, t in sorted(Counter(values).items()):
        block = range(offset+1, offset+t+1)
        numerator = 3 * sum((2*j-size-1)**2 for j in block)
        assert numerator % t == 0
        scores[k] = numerator // t  # units of 1/12
        offset += t
    m = len(x)
    moments = [(1, 0, 0)] + [(0, 0, 0)]*m
    for i, k in enumerate(values, 1):
        score = scores[k]
        for j in range(min(i, m), 0, -1):
            c, a, b = moments[j]
            count, total, square = moments[j-1]
            moments[j] = c+count, a+total+count*score, b+square+2*score*total+count*score**2
    count, total, square = moments[m]
    assert count == math.comb(size, m)
    mean = Fraction(total, count*12)
    variance = Fraction(square, count*144) - mean**2
    observed = Fraction(sum(scores[k] for k in x), 12)
    z = float(observed-mean)/math.sqrt(variance)
    return dict(assignments=count, mean=str(mean), variance=str(variance), score=str(observed), z=z)


def _mood(r):
    from scipy.stats import mood

    x, y = r["samples"]
    method = r["parameters"]["alternative"]
    exact = _allocation_moments(x, y)
    z = exact["z"]
    tail = _tail(z, method)
    reference = mood(x, y, alternative=method)
    np.testing.assert_allclose(reference, [z, tail], rtol=1e-11, atol=0)
    m, n = len(x), len(y)
    size = m+n
    ties = Counter(x+y)
    # Compare the R 4.3.3 correction to the conditional randomization model.
    v0 = Fraction(m*n*(size+1)*(size+2)*(size-2), 180)
    adjustment = sum(t*(t*t-1)*(t*t-4+15*(size-t)**2) for t in ties.values())
    v_r = v0-Fraction(m*n*adjustment, 180*size*(size-1))
    z_r = float(Fraction(exact["score"])-Fraction(exact["mean"]))/math.sqrt(v_r)
    raw, = r["r_values"]
    np.testing.assert_allclose(raw, [z_r, _tail(z_r, method)], rtol=1e-10, atol=1e-14)
    form = r["observed"]["form"]
    assert form["dims"] == ["feature", "statistic"] and form["dtype"] == "float32"
    assert form["labels"]["feature"] == r["inputs"][0]["labels"]["feature"]
    expected_labels = ["Z", "p_value", "n_x", "n_y"] if r["operator"] == "mood_median" else [
        "z", "p", "n_a", "n_b", "ties"]
    assert form["labels"]["statistic"] == {label: i for i, label in enumerate(expected_labels)}
    metadata = {} if r["operator"] == "mood_median" else dict(test="Mood scale", n_features=1, alternative=method)
    assert form["info"] == dict(metadata, missing_code=None) and form["axis_info"] == {}
    observed, = form["data"]
    assert observed[2:4] == [m, n]
    if r["operator"] == "mood_scale":
        assert observed[4:] == [int(len(ties) < size)]
    r["comparison"] = dict(reference="scipy.stats.mood", allocation=exact, R_variance=str(v_r),
                           tied_sizes=[v for v in ties.values() if v>1], scipy=list(reference),
                           z_error=abs(z-observed[0]), probability_error=abs(tail-observed[1]),
                           raw_z_error=abs(raw[0]-observed[0]), raw_probability_error=abs(raw[1]-observed[1]))
    np.testing.assert_allclose(observed[:2], [z, tail], rtol=TOL["float32_rtol"], atol=TOL["float32_atol"])
    assert observed[1] == float(np.float32(tail))
    if r["case"] == "reversed_metadata":
        fixed = mood(y, x, alternative=method)
        r["comparison"].update(fixed_label_scipy=list(fixed), returned_group_labels=r["observed"]["log"]["groups"])
        assert math.isclose(fixed.statistic, -z, rel_tol=1e-11)
        assert abs(fixed.pvalue-observed[1]) > .5
        return "first_seen_group_reverses_one_sided_contrast"
    if observed[1] == 0 < tail:
        return "positive_probability_lost_in_float32"
    if v_r != Fraction(exact["variance"]):
        assert not math.isclose(raw[0], z, rel_tol=1e-7)
        return "tied_rank_variance_convention"
    return "matched"


def _grubbs(r):
    from scipy.stats import t

    values, = r["samples"]
    n = len(values)
    log = r["observed"]["log"]
    g, u, raw, one, capped, *critical = r["r_values"][0]
    np.testing.assert_allclose([log["G"], log["U"]], [g, u], rtol=TOL["float64_rtol"], atol=TOL["float64_atol"])
    assert log["two_sided"] and log["n"] == n and raw == min(one*2, 2-one*2)
    assert math.isclose(log["p"], capped, rel_tol=TOL["float64_rtol"], abs_tol=0)
    # Invert the two-sided critical region from NIST/SEMATECH e-Handbook 1.3.5.17.1.
    checks = []
    for alpha, cutoff in zip(ALPHAS, critical, strict=True):
        quantile = float(t.isf(alpha/(2*n), n-2))
        limit = (n-1)/math.sqrt(n) * quantile/math.sqrt(n-2+quantile**2)
        assert abs(limit-cutoff) < TOL["critical_value_atol"] and (g > limit) == (log["p"] < alpha)
        checks.append(dict(alpha=alpha, critical_R=cutoff, critical_scipy=limit, reject_by_statistic=g>limit,
                           reject_R_probability=raw<alpha, reject_operator=log["p"]<alpha))
    form = r["observed"]["form"]
    p = form["data"][form["labels"]["statistic"]["p"]][0]
    assert form["dtype"] == "float32" and p == float(np.float32(log["p"]))
    assert form["dims"] == ["statistic", "value"] and form["axis_info"] == {}
    assert form["labels"] == dict(statistic=dict(G=0, U=1, p=2, outlier=3, n=4), value={"value": 0})
    assert form["info"] == dict(method="Grubbs extreme studentized deviate", direction=log["direction"],
                                two_sided=True, missing_code=None)
    r["comparison"] = dict(reference="R outliers::grubbs.test type 10 and qgrubbs, stats::pt, scipy.stats.t.isf",
                           critical_formula="https://www.itl.nist.gov/div898/handbook/eda/section3/eda35h1.htm",
                           critical_checks=checks, one_sided_R=one, raw_R=raw, capped_two_sided=capped,
                           log_error=abs(log["p"]-capped), form_error=abs(p-capped), raw_error=abs(raw-log["p"]))
    if p == 0 < capped:
        return "positive_probability_lost_in_float32"
    if one > .5:
        return "two_sided_reflection_vs_cap"
    return "matched"


def _trend(r):
    name = r["operator"]
    if r["case"] == "weather_RAIN":
        return "rejected_constant_series"
    if "error" in r["observed"]:
        assert len(r["samples"][0]) > r["r_values"][0][4]
        return "rejected_adjacent_ties"
    observed = r["observed"]
    form, log = observed["form"], observed["log"]
    assert form["dtype"] == "float64" and form["axis_info"] == {}
    info = {MK: {}, RANK: dict(method=RANK, alternative="two.sided"), TURN: dict(method=TURN),
            STRICT: dict(method=STRICT, alternative="two-sided non-randomness")}
    assert form["info"] == dict(info[name], missing_code=None)
    if name == MK:
        assert form["labels"]["feature"] == r["inputs"][0]["labels"]["feature"]
        assert form["labels"]["statistic"] == dict(S=0, tau=1, z=2, P=3)
    parts = []
    for i, (x, values) in enumerate(zip(r["samples"], r["r_values"], strict=True)):
        if name == MK:
            s, tau_b, variance, raw, z, tail, b = values
            score, tau_a, z_op, p = form["data"][i]
            assert score == s and tau_a == score / math.comb(len(x), 2)
            assert math.isclose(tau_b, b, rel_tol=1e-6)
            detail = dict(reference="Kendall::MannKendall and stats::cor.test with continuity correction",
                          raw_tau_b=tau_b, double_tau_b=b, tau_a=tau_a, score=s, raw_variance=variance,
                          raw_single_precision=True, beyond_ALNORM_boundary=abs(z)>=10)
        else:
            count, z, raw, tail, n, *other = values
            z_op = log["z"] if name == STRICT else log["statistic"]
            p = log["p"] if name == STRICT else log["p_value"]
            assert n == log["n"]
            fields = form["labels"]["statistic" if name == STRICT else "value"]
            assert np.ravel(form["data"]).tolist() == [log[k] for k in sorted(fields, key=fields.get)]
            if name == RANK:
                from scipy.stats import kendalltau

                assert count == log["P"]
                tau, prob = kendalltau(range(len(x)), x, method="asymptotic")
                assert math.isclose(other[1], prob, rel_tol=1e-11, abs_tol=0)
                tie_pairs = sum(math.comb(t, 2) for t in Counter(x).values())
                comparable = math.comb(len(x), 2)-tie_pairs
                detail = dict(reference="randtests::rank.test", strict_increases=count, tied_pairs=tie_pairs,
                              null_mean_package=log["expected"], null_mean_conditional=comparable/2,
                              cor_test_no_continuity_z=other[0], cor_test_no_continuity_p=other[1],
                              scipy_tau_b=float(tau), scipy_asymptotic_p=float(prob),
                              tie_adjustment_changes_decision_005=(other[1] < .05) != (p < .05))
            else:
                assert count == log["turns" if name == STRICT else "turning_points"]
                detail = dict(reference="randtests::turning.point.test", turns=count, removed=len(x)-n)
        assert math.isclose(z, z_op, rel_tol=TOL["float64_rtol"], abs_tol=TOL["float64_atol"])
        direct = _tail(z)
        assert direct > 0 and math.isclose(tail, direct, rel_tol=1e-11, abs_tol=0)
        assert math.isclose(p, direct, rel_tol=TOL["float64_rtol"], abs_tol=TOL["positive_probability_atol"])
        detail.update(z=z, raw_R=raw, direct_R=tail, erfc=direct, operator_probability=p,
                      raw_error=abs(raw-p), raw_probability_lost=raw==0<p, stable_error=abs(p-direct),
                      stable_relative_error=abs(p-direct)/direct)
        parts.append(detail)
    r["comparison"] = parts
    if name == RANK and r["case"].startswith("weather_") and parts[0]["tie_adjustment_changes_decision_005"]:
        assert parts[0]["tied_pairs"]
        return "exploratory_tie_adjustment_changes_decision"
    if name == RANK and r["case"] == "symmetric_ties":
        assert parts[0]["cor_test_no_continuity_p"] == 1 and parts[0]["operator_probability"] < .001
        return "untied_null_on_tied_sample"
    if any(row["raw_probability_lost"] for row in parts):
        return "raw_reference_tail_rounded_to_zero"
    if any(not math.isclose(row["raw_R"], row["erfc"], rel_tol=2e-9) for row in parts):
        return "raw_reference_tail_precision"
    return "matched"


def _prior_raw(r, old):
    name = r["operator"]
    raw = r["r_values"]
    if name in MOOD:
        assert raw[0] == old["expected"][:2]
    elif name == GRUBBS:
        assert raw[0][2] == old["expected"]["log"]["p"]
    else:
        assert [v[3 if name == MK else 2] for v in raw] == old["expected"]


def _measure(path, pin, tmp_path):
    prior = _baseline(path, pin)
    records = [_record(name, case, _original(name, case), proof)
               for (name, case), proof in sorted(prior.items())]
    records.extend(_record(name, case, inputs) for name, case, inputs in _extra_cases())
    runtime = _r(records, tmp_path)
    for r in records:
        name = r["operator"]
        compare = _mood if name in MOOD else _grubbs if name == GRUBBS else _trend
        r["conclusion"] = compare(r)
        if r["prior"]:
            _prior_raw(r, prior[name, r["case"]][0])
            assert r["conclusion"] != "matched"
    positive = {r["case"]: r for r in records if r["operator"] == "mood_median"}
    original, reversed_meta = [positive[k] for k in ("greater", "reversed_metadata")]
    assert original["inputs"][0] == reversed_meta["inputs"][0]
    assert original["parameters"] == reversed_meta["parameters"]
    assert original["samples"] == reversed_meta["samples"][::-1]
    a, b = [r["inputs"][1] for r in (original, reversed_meta)]
    assert a["data"] == b["data"][::-1] and a["info"]["origin"] == b["info"]["origin"][::-1]
    assert original["observed"]["log"] == reversed_meta["observed"]["log"]
    summary = dict(acceptance=False, baseline_sha256=pin, operators=TARGET,
                   prior_discrepancies=Counter(r["conclusion"] for r in records if r["prior"]),
                   additional=Counter(r["conclusion"] for r in records if not r["prior"]),
                   public_derived_prior=sum(bool(r["prior"] and r["provenance"]) for r in records),
                   public_derived_additional=sum(bool(not r["prior"] and r["provenance"]) for r in records),
                   prior_discrepancies_retained=len(prior), metadata_order_effect=dict(
                       fixed_group_order=original["observed"]["form"]["data"][0],
                       reversed_metadata_order=reversed_meta["observed"]["form"]["data"][0]))
    return dict(summary, results=records, R=runtime, tolerance=TOL, python=python_version(),
                versions={k: version(k) for k in ("numpy", "scipy", "pandas", "jsonschema")},
                scope="Source comparisons only. One independent R invocation per batch. Exact conditional moments "
                      "for Mood scores, normal tails only. Kendall tau-a and tau-b are distinct. "
                      "Nonrandom order, missing rows and ties are controlled inputs, not validated model assumptions. "
                      "The all-column weather screen is exploratory without multiplicity adjustment. "
                      "Preserve raw older discrepancies separately from additional probes.")


@pytest.fixture(scope="module")
def measured(tmp_path_factory):
    pin = os.environ["OPERONSI_STATS_PROGRESS_SHA256"]
    return _measure(Path(os.environ["OPERONSI_STATS_PROGRESS"]), pin, tmp_path_factory.mktemp("outliers"))


@REPLAY
def test_statistical_disagreements(measured, record_property):
    report = measured
    path = Path(os.environ["OPERONSI_STATS_DIFFERENCES"])
    payload = json.dumps(report, sort_keys=True, ensure_ascii=False, allow_nan=False)
    with path.open("x", encoding="utf-8") as stream:
        stream.write(payload)
    summary = {k: v for k, v in report.items() if k not in ("results", "scope")}
    record_property("statistical_disagreements", json.dumps(dict(summary, sha256=_sha(path)), sort_keys=True))


@REPLAY
@pytest.mark.parametrize("name", [*MOOD, GRUBBS])
def test_positive_tail_survives_form(name, measured, record_property):
    row, = [r for r in measured["results"] if r["operator"] == name and r["case"] == "small_positive_tail"]
    form = row["observed"]["form"]
    comparison = row["comparison"]
    if name == GRUBBS:
        p, expected = form["data"][2][0], comparison["capped_two_sided"]
    else:
        p, expected = form["data"][0][1], comparison["scipy"][1]
    record_property("positive_tail", json.dumps(dict(operator=name, observed=p, expected=expected,
                                                      dtype=form["dtype"], row_sha256=_digest(row))))
    assert expected > 0 and p > 0, (name, p, expected)
    assert math.isclose(p, expected, rel_tol=TOL["float32_rtol"], abs_tol=0)


def test_exact_mood_moments_depend_on_location_of_ties():
    from itertools import combinations

    for cases in ((1, 1, 3, 4, 5, 6), (1, 2, 3, 3, 5, 6)):
        stats = _allocation_moments(cases[:2], cases[2:])
        scores = [sum(Fraction((2*i-7)**2, 4*cases.count(x)) for i, v in enumerate(cases, 1) if v == x)
                  for x in cases]
        totals = [sum(choice) for choice in combinations(scores, 2)]
        mu = sum(totals)/len(totals)
        assert stats["assignments"] == len(totals)
        assert Fraction(stats["mean"]) == mu
        assert Fraction(stats["variance"]) == sum((v-mu)**2 for v in totals)/len(totals)
