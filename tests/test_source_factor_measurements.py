"""Multivariate references from R for the archived entries. See docs/protocol/operator.md."""

from copy import deepcopy
from functools import lru_cache
import json
import os
from pathlib import Path
import subprocess

import numpy as np
import pandas as pd
import pytest

from field_observations import ID, MASS, PREDICTORS, observations
from scripts.build_official_library import SEED
from src.core import StepError, ValidationError
from test_seed_observation_statistics import _Context
from test_source_file_measurements import _labels, _sha, _source
from test_source_geometry_measurements import _data
from test_source_observation_measurements import _compare, _pack, _snap
from test_source_ordinal_measurements import _scalar
from test_source_partition_measurements import _matrix


KMO, BART, MARDIA = "kmo_test", "bartlett_sphericity", "mardia_test"
CCA, ROT = "canonical_correlation", "varimax_rotation"
METHODS = (KMO, BART, MARDIA, CCA, ROT)
POS = [(name, case) for name in METHODS for case in ("iris", "palmer", "transpose")]
POS += [(name, case) for name in METHODS[:-1] for case in ("marker", "rescale")]
POS += [(CCA, "subset"), (ROT, "unscaled"), (ROT, "tight")]
NEG = [(name, case) for name in METHODS for case in (
    "duplicate", "misaligned", "infinity", "no_marker", "same_dim", "empty", "wrong_axis")]
NEG += [(name, case) for name in METHODS[:-1] for case in ("singular", "few", "constant")]
NEG += [(KMO, "isolated"), (CCA, "dependent_after_centering"), (CCA, "bad_right"), (CCA, "no_shared")]
NEG += [(ROT, case) for case in ("marker_bad", "nan_eps", "negative_eps", "flag", "one_factor", "zero_vector")]
TOL = dict(cell_atol=1e-10, cell_rtol=9e-8, log_atol=2e-9, tail_rtol=2e-8, ss_atol=5e-7)
_R = """
args <- commandArgs(trailingOnly=TRUE)
x <- as.matrix(read.csv(file("stdin"), check.names=FALSE, row.names=1))
n <- nrow(x)
p <- ncol(x)
r <- switch(args[1],
    kmo_test = {
      k <- psych::KMO(cor(x))
      list(msa_overall=k$MSA, msa=unname(k$MSAi))
    },
    bartlett_sphericity = {
      b <- psych::cortest.bartlett(cor(x),n=n)
      list(chisq=b$chisq, df=b$df, p=b$p.value, logdet=log(det(cor(x))))
    },
    mardia_test = {
      m <- psych::mardia(x, plot=FALSE)
      unclass(m)[c("b1p","b2p","skew","small.skew","p.skew","p.small","kurtosis","p.kurt")]
    },
    canonical_correlation = {
      z <- stats::cancor(x[,1:2],x[,3:4])
      list(correlations=z$cor, squared=z$cor^2)
    },
    varimax_rotation = {
      z <- stats::varimax(x, normalize=as.logical(args[2]), eps=as.numeric(args[3]))
      list(rotated=unclass(z$loadings), rotation=z$rotmat, ss=colSums(z$loadings^2))
    })
cat(jsonlite::toJSON(list(result=r, R=R.version.string, psych=as.character(packageVersion("psych")),
  stats=as.character(packageVersion("stats"))), digits=NA, auto_unbox=TRUE))
"""


@lru_cache
def _r(name, raw, options):
    if not os.environ.get("OPERONSI_CLASSICAL_R"):
        pytest.skip("Requires R with psych and jsonlite")
    proc = subprocess.run([os.environ["OPERONSI_CLASSICAL_R"], "--slave", "--vanilla", "-e", _R, "--args",
                           name, *options], input=raw, text=True, capture_output=True, timeout=60)
    assert not proc.returncode, proc.stderr
    return dict(json.loads(proc.stdout), options=options, diagnostics=proc.stderr)


def _prepare(name, case):
    if case in ("palmer", "marker"):
        _, raw, _, _, d = observations("penguins")
        frame = raw.set_index(ID)[[*PREDICTORS, MASS]]
        src = dict(d["source"], key=d["key"])
    else:
        frame, _, _, src = _data(False)
    p = dict(output="checked")
    transposed = case == "transpose"
    if name == ROT:
        selected = frame.dropna()
        scaled = (selected-selected.mean()) / selected.std(ddof=1)
        _, sig, vt = np.linalg.svd(scaled, full_matrices=False)
        components = 1 if case == "one_factor" else 2
        values = (vt.T * sig / np.sqrt(len(scaled)-1))[:, :components]
        frame = pd.DataFrame(values, index=list(selected), columns=["PC1", "PC2"][:components])
        src.update(derived="Leading standardized PCA loadings from NumPy SVD, ddof=1",
                   observations=selected.index.tolist(), components=components)
        if case == "zero_vector":
            frame.iloc[0] = 0.
        if case == "empty":
            frame[:] = 0.
        p.update(normalize="False" if case == "flag" else case != "unscaled",
                 eps={"negative_eps": -1., "nan_eps": np.nan, "tight": 1e-9}.get(case, 1e-5),
                 variable_dim="sample", factor_dim="factor")
    if case == "rescale":
        src.update(unit_multiplier=[1e-18, 1e-10, 1e9, 1e17])
        frame = frame * src["unit_multiplier"]
    if case == "constant":
        frame.iloc[:, 0] = 7.
    if case == "singular":
        frame.iloc[:, 0] = frame.iloc[:, 1]
    if case == "dependent_after_centering":
        frame.iloc[:, 0] = 2*frame.iloc[:, 1]+3.
    if case == "few":
        frame = frame.iloc[:2]
    if case == "empty" and name != ROT:
        frame.iloc[:, 0] = np.nan
    if case == "infinity":
        frame.iloc[1, 1] = np.inf
    if case == "isolated":
        t = np.arange(len(frame))
        frame = pd.DataFrame(dict(a=np.tile([1,-1], len(frame)//2),
                                  b=(t//2)%3, c=(t//2)%5 + (t//2)%3), index=frame.index)
    if name == CCA:
        left, right = frame.iloc[:, :2], frame.iloc[::-1, 2:]
        if case == "subset":
            right = right.iloc[::2]
        if case == "no_shared":
            right = right.add_prefix("!", axis=0)
        fs = [_matrix(tab.to_numpy(), list(tab.index), axis, list(tab), flip)
              for tab, axis, flip in [(left,"x",transposed), (right,"y",not transposed)]]
        frame = left.join(right, how="inner")
    else:
        fs = [_matrix(frame.to_numpy(), list(frame.index), "factor" if name == ROT else "feature",
                      list(frame), transposed)]
    if case in ("same_dim", "wrong_axis"):
        key = "x_dim" if name == CCA else "factor_dim" if name == ROT else "feature_dim"
        p[key] = "sample" if case == "same_dim" else "absent"
    if case in ("duplicate", "bad_right"):
        labels = fs[-1 if case == "bad_right" else 0].labels["sample"]
        labels[next(iter(labels))] = 0
    if case == "misaligned":
        fs[0].info["origin"].pop()
    if case == "no_marker":
        del fs[0].info["missing_code"]
    if case == "marker":
        for f in fs:
            f.data[np.isnan(f.data)] = -999.
            f.info["missing_code"] = -999.
    if case == "marker_bad":
        fs[0].info["missing_code"] = fs[0].data[0, 0].item()
    if name == ROT:
        fs[0].info.update(representation="loadings", transform="scaled", pcs=list(frame), note="test")
        fs[0].axis_info["factor"] = ["pcs"]
    return fs, p, frame.dropna(), src

def _reference(name, data, p, proof):
    opts = (str(p["normalize"]).upper(), str(p["eps"])) if name == ROT else ()
    # Return to measured units independently for the scale-invariance controls.
    if "unit_multiplier" in proof["provenance"]:
        data = data/proof["provenance"]["unit_multiplier"]
    proof["R_reference"] = _r(name, data.to_csv(), opts)
    ref = proof["R_reference"]["result"]
    n, m = data.shape
    names = list(data)
    meta = dict(n_subjects=n, n_variables=m, variables=names)
    if name == KMO:
        item = dict(zip(names, ref["msa"], strict=True))
        row = dict(MSA_overall=ref["msa_overall"], **{"MSA:"+key: value for key, value in item.items()})
        log = dict(meta, msa_overall=ref["msa_overall"], msa=item)
        return _scalar("kmo", row, **log), log, "psych::KMO(cor(x))"
    if name == BART:
        row = dict(chisq=ref["chisq"], df=ref["df"], p=ref["p"], n=n, n_variables=m)
        log = dict(row, variables=names, log_determinant=ref["logdet"])
        return dict(_scalar(name, row, **meta, log_determinant=ref["logdet"]), dtype="float64"), log, (
            "psych::cortest.bartlett(cor(x), nrow(x)) and R log(det(cor(x)))")
    if name == MARDIA:
        row = {key.replace(".", "_"): float(value) for key, value in ref.items()}
        row.update(chi_df=float(m*(m+1)*(m+2)/6), n_samples=float(n), n_features=float(m))
        return dict(_scalar("mardia", row, complete_cases=n), dtype="float64"), row, "psych::mardia(plot=FALSE)"
    if name == CCA:
        log = dict(n_subjects=n, n_x=2, n_y=2, x_columns=names[:2], y_columns=names[2:])
        info = dict(log, missing_code=None, method="qr_svd")
        labels = dict(component={"1": 0, "2": 1}, statistic={"correlation": 0, "squared": 1})
        form = dict(data=np.c_[ref["correlations"], ref["squared"]], labels=labels,
                    dims=list(labels), axis_info={}, info=info, dtype="float32")
        return form, dict(log, **ref), "stats::cancor after matching samples, complete rows"
    assert name == ROT
    labels = dict(sample=_labels(data.index), factor=_labels(data))
    log = dict(rotation=ref["rotation"], ss_loadings=ref["ss"], normalize=p["normalize"])
    info = dict(log, missing_code=None, origin=list(data.index), note="test", eps=p["eps"], converged=True)
    return dict(data=ref["rotated"], dtype="float32", dims=list(labels), labels=labels, info=info,
                axis_info={"sample": ["origin"]}), dict(log, n_variables=n, n_factors=m), "stats::varimax"


def _verify(name, result, observed_log, expected, expected_log, proof):
    result.validate()
    observed = _snap(result)
    actual = _pack(observed_log)
    proof.update(observed=deepcopy(observed), observed_log=deepcopy(actual))
    y = np.array(expected.pop("data"))
    x = np.array(observed.pop("data"))
    assert y.shape == x.shape and np.isfinite(y).all() and np.isfinite(x).all()
    if name == ROT:
        # R does not return the stopping statistic. Check internal consistency separately.
        value = actual.pop("criterion")
        assert value == observed["info"].pop("criterion") and value > 0
        rot = np.asarray(actual["rotation"])
        np.testing.assert_allclose(rot.T @ rot, np.eye(rot.shape[1]), atol=TOL["log_atol"])
        assert observed["info"]["ss_loadings"] == actual["ss_loadings"]
        ss = _compare(expected_log.pop("ss_loadings"), actual.pop("ss_loadings"))
        assert ss < TOL["ss_atol"]
        proof.update(ss_max_abs=ss, criterion_reference=False)
        expected["info"].pop("ss_loadings")
        observed["info"].pop("ss_loadings")
    delta = np.abs(x-y)
    proof["deviation"] = dict(cells=delta.tolist(), maximum=float(delta.max()))
    np.testing.assert_allclose(x, y, atol=TOL["cell_atol"], rtol=TOL["cell_rtol"])
    for key in ("p", "p_skew", "p_small", "p_kurt"):
        if key in expected_log and expected_log[key] > 0:
            rel = abs(x[expected["labels"]["statistic"][key],0] / expected_log[key] - 1)
            proof["deviation"][key+"_relative"] = rel
            assert rel <= TOL["tail_rtol"]
    if name in (BART, MARDIA):
        # Float64 results also satisfy the tail comparison for small nonzero probabilities.
        assert result.data.dtype == np.float64
    error = max(_compare(_pack(expected), observed), _compare(_pack(expected_log), actual))
    proof["deviation"]["metadata_and_log"] = error
    assert error <= TOL["log_atol"]


@pytest.mark.parametrize("name,case", POS+NEG)
def test_factor_references(name, case, record_property):
    step, proof = _source(name)
    fs, p, table, source = _prepare(name, case)
    ctx = _Context(**deepcopy(p))
    folder = (SEED / proof["source"]).parent
    helpers = ["_ext_common", "_observed_values"]
    if name in (BART, KMO, MARDIA):
        helpers.append("_stats20_common")
    if name in (BART, KMO, CCA):
        helpers += ["_stats21_common", "_multivariate35_common" if name == CCA else "_factorability36_common"]
    digests = {k: _sha(folder / (k+".py")) for k in helpers}
    if name == ROT:
        digests["metadata.py"] = _sha(SEED.parents[1] / "src/core/forms/metadata.py")
    proof.update(test_sha256=_sha(Path(__file__)), helper_sha256=digests, inputs=list(map(_snap, fs)),
                 parameters=_pack(p), case=case, provenance=source, complete_ids=table.index.tolist(), tolerance=TOL,
                 versions=dict(numpy=np.__version__, pandas=pd.__version__),
                 metric="absolute plus relative per cell, additional relative p error, exact axes and labels, "
                        "maximum absolute error in metadata and logs",
                 limitations="Historical source only. External comparisons on specified matrices. "
                             "Rotation stopping statistic checked only internally. No distributional or suitability claim.")
    try:
        if (name, case) in NEG:
            with pytest.raises((StepError, ValidationError)) as exc:
                step.run(ctx, fs)
            assert not ctx and not ctx.metadata
            proof.update(conclusion="rejected", rejected=dict(reason=str(exc.value), fault=case))
        else:
            for f in fs:
                f.validate()
            expected, log, method = _reference(name, table, p, proof)
            proof.update(expected=_pack(expected), reference_log=_pack(log), reference=method)
            step.run(ctx, fs)
            assert list(ctx) == ["checked"]
            _verify(name, ctx["checked"], step.export(ctx), expected, log, proof)
            proof.update(conclusion="matched")
        assert list(map(_snap, fs)) == proof["inputs"] and _pack(ctx.step_params) == proof["parameters"]
    except (Exception, pytest.fail.Exception) as exc:
        proof.update(conclusion="failure", issue=str(exc)[:700])
        if "checked" in ctx:
            proof["observed"] = _snap(ctx["checked"])
        raise
    finally:
        record_property("source_factors", json.dumps(_pack(proof), allow_nan=False, ensure_ascii=False, sort_keys=True))
