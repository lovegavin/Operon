"""Woolf homogeneity of odds ratios under docs/protocol/operator.md."""

PARAMETERS = {
    "stratum_dim": {"type": "string", "required": False},
    "feature_dim": {"type": "string", "required": False},
    "a_label": {"type": "string", "required": False},
    "b_label": {"type": "string", "required": False},
    "c_label": {"type": "string", "required": False},
    "d_label": {"type": "string", "required": False},
}
_COLUMNS = (("a_label", "a"), ("b_label", "b"), ("c_label", "c"), ("d_label", "d"))
_TEST = "woolf_test"
_FIELDS = ("statistic", "df", "p", "n_strata", "n_total", "pooled_or")


def _compute(tables, total, params):
    corrected = any(0 in row for row in tables)
    offset = Decimal("0.5") if corrected else Decimal(0)
    odds, weights = [], []
    for row in tables:
        a, b, c, d = (x + offset for x in row)
        odds.append(a*d/(b*c))
        weights.append(1/(1/a + 1/b + 1/c + 1/d))
    logs = [r.ln() for r in odds]
    center = sum(w*x for w, x in zip(weights, logs, strict=True))/sum(weights)
    if min(odds) == max(odds):
        center = logs[0]
    statistic = float(sum(w*(x-center)**2 for w, x in zip(weights, logs, strict=True)))
    k = len(tables)
    values = [statistic, k-1, _chi_tail(statistic, k-1), k, total, float(center.exp())]
    return values, dict(zero_correction=corrected, corrected_total=total + (2*k if corrected else 0),
                        odds_ratios=list(map(float, odds)), weights=list(map(float, weights)))
