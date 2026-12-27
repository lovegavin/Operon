def _pairs(n, left, right, cells):
    def within(counts):
        return sum(v * (v - 1) for v in counts.values())

    total = n * (n - 1)
    a, b, both = within(left), within(right), within(cells)
    return total - a - b + both, b - both, a - both, both
