METHOD = "tschuprow_t"
PARAMETERS = {
    "row_key": {"type": "string", "required": True},
}


def association(data, rows, cols, n, params):
    return sqrt(_phi2(data, rows, cols, n) / sqrt((len(rows) - 1) * (len(cols) - 1)))
