METHOD = "pearson_contingency"
PARAMETERS = {
    "row_key": {"type": "string", "required": True},
}


def association(data, rows, cols, n, params):
    phi2 = _phi2(data, rows, cols, n)
    return sqrt(phi2 / (1 + phi2))
