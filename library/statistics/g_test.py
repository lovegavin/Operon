PARAMETERS = {
    "sample_key": {"type": "string", "required": True},
    "design": {"type": "string", "required": True},
}
METHOD = "g_test"
STATISTIC = "G2"


def statistic(row, products, n, params):
    # Work from the integer margins to avoid cancellation near independence.
    with localcontext() as ctx:
        ctx.prec = 36
        return float(2 * sum(x * (Decimal(x * n) / y).ln()
                             for x, y in zip(row, products, strict=True) if x))
