PARAMETERS = {"sample_key": {"type": "string", "required": True},
              "design": {"type": "string", "required": True},
              "alternative": {"type": "string", "required": True}}
DESIGN = "independent"
METHOD = "fisher_exact"
COLUMNS = ("n00", "n01", "n10", "n11")


def probability(row, side):
    a, b, c, d = row
    n, first, second, column = sum(row), a + b, c + d, a + c
    if min(first, second, column, n - column) == 0:
        raise ValueError("Fisher's exact test requires positive row and column margins")
    # All tables have denominator C(n, column). Compare integer masses to include ties exactly.
    observed = comb(first, a) * comb(second, c)
    start, stop = max(0, column - second), min(first, column)
    weight = comb(first, start) * comb(second, column - start)
    tail = 0
    for x in range(start, stop + 1):
        if ((side == "two-sided" and weight <= observed)
                or (side == "less" and x <= a) or (side == "greater" and x >= a)):
            tail += weight
        if x < stop:
            weight = weight * (first - x) * (column - x) // ((x + 1) * (second - column + x + 1))
    return tail / comb(n, column)
