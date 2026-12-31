"""Direct checks of the DeLong interval and probability, docs/protocol/operator.md."""

import math

import pytest

from operonsi.capsules.validation import canonical
from test_classification_evidence import library, matrix, params, prepare


@pytest.mark.parametrize("name", sorted(library.AUC))
def test_analytic_delong_tails(name, tmp_path, record_property):
    import mpmath as mp

    _, _, run = prepare(name, tmp_path / name)
    paired = name == "roc_comparison"
    abs_tol, rel_tol = 5e-14, 5e-12
    cases = []
    with mp.workdps(90):
        for m, confidence in ((4, .5), (11, .9), (24, .95), (48, .999), (70, math.nextafter(1., 0.))):
            ids = [str(i) for i in range(2*m)]
            y = [1]*m + [0]*m
            # One positive ranks last and every other positive ranks above every negative.
            scores = [-1] + [1]*(m-1) + [0]*m
            forms = dict(labels=matrix(ids, dict(truth=y)), scores=matrix(ids, dict(a=scores)))
            if paired:
                forms["scores_b"] = matrix(ids, dict(b=[0]*len(y)))
            p = dict(params(name), confidence=confidence)
            result = run(forms, p)
            row, = result["form"]["data"]
            theta = mp.mpf(m-1)/m
            se = mp.mpf(1)/m
            z = mp.mpf(m-2)/2
            prob = mp.erfc(z/mp.sqrt(2))
            width = mp.sqrt(2)*mp.erfinv(confidence)*se
            expected = [theta]
            if paired:
                theta -= mp.mpf(".5")
                expected.extend([.5, theta])
            expected.extend([se, max(-1 if paired else 0, theta-width), min(1, theta+width), z, prob, m, m])
            expected = list(map(float, expected))
            error = max(abs(x-y) for x, y in zip(expected, row, strict=True))
            relative = abs(row[-3]/float(prob) - 1)
            assert error <= abs_tol and relative <= rel_tol and row[-3] > 0
            cases.append(dict(inputs=forms, parameters=p, observed=row, expected=expected,
                              max_abs=error, relative_p=relative))
    assert 0 < cases[-1]["observed"][-3] < 1e-250
    record_property("classification_tails", canonical(dict(operator=name, mpmath=mp.__version__, digits=90,
                    absolute_tolerance=abs_tol, relative_p_tolerance=rel_tol, cases=cases)).decode())
