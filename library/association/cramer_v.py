METHOD = "cramer_v"
PARAMETERS = {
    "row_key": {"type": "string", "required": True},
}


def association(data, rows, cols, n, params):
    return sqrt(_phi2(data, rows, cols, n) / (min(len(rows), len(cols)) - 1))
