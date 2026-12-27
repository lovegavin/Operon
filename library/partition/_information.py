def _information(n, left, right, cells):
    def entropy(counts):
        return fsum(v * log(n / v) for v in counts.values()) / n

    ha, hb = entropy(left), entropy(right)
    mi = fsum(v * log((v * n) / (left[i] * right[j])) for (i, j), v in cells.items()) / n
    return ha, hb, min(ha, hb, max(0.0, mi))
