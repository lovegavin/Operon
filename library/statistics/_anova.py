def _anova(groups):
    n = sum(map(len, groups))
    k = len(groups)
    origin = groups[0][0]
    centered = [[v-origin for v in group] for group in groups]
    center = fsum(x for row in centered for x in row) / n
    means = [fsum(row)/len(row) for row in centered]
    model = fsum(len(row)*(m-center)**2 for row, m in zip(centered, means, strict=True))
    residual = fsum((v-m)**2 for row, m in zip(centered, means, strict=True) for v in row)
    if residual <= 0 or all(min(g) == max(g) for g in groups):
        raise ValueError("No within-group variation")
    f = (model / (k-1)) / (residual / (n-k))
    return f, _f_tails(f, k-1, n-k)[1]
