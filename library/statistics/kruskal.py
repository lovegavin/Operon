PARAMETERS = {
    "sample_key": {"type": "string", "required": True},
    "output_key": {"type": "string", "required": True},
    "design": {"type": "string", "required": True},
    "group_key": {"type": "string", "required": True},
}
DESIGN = "independent"
METHOD = "kruskal"
STATISTIC = "H"
MIN_GROUPS = 2


def calculate(groups, params):
    if min(map(len, groups)) < 5:
        raise ValueError("The chi-square approximation requires at least five observations per group")
    ranks, ties = _ranks([v for g in groups for v in g])
    n = len(ranks)
    if ties == n**3 - n:
        raise ValueError("All observations are tied")
    start, terms = 0, []
    for group in groups:
        size = len(group)
        terms.append((fsum(ranks[start:start+size]) - size*(n+1)/2)**2/size)
        start += size
    h = 12 * fsum(terms) / (n*(n+1)) / (1 - ties/(n**3-n))
    return h, _chi_tail(h, len(groups)-1)
