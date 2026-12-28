METHOD = "kendall_tau_b"
PARAMETERS = {
    "row_key": {"type": "string", "required": True},
    "order": {"type": "string", "required": True},
}


def association(data, rows, cols, n, params):
    diff, by_row, by_column = _pairs(data, rows, cols, n, params)
    return diff / sqrt(by_row * by_column)
