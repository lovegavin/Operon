PARAMETERS = {
    "sample_key": {"type": "string", "required": True},
    "design": {"type": "string", "required": True},
    "correction": {"type": "boolean", "required": True},
}
METHOD = "chi_square"
STATISTIC = "Pearson X2"


def statistic(row, products, n, params):
    # All four residuals have the same magnitude. Cap Yates' shift at that magnitude.
    a, b, c, d = row
    twice = 2 * abs(a * d - b * c)
    if params["correction"]:
        twice = max(0, twice - n)
    return n * twice * twice / (4 * products[0] * products[3])
