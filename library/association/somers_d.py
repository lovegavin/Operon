METHOD = "somers_d"
PARAMETERS = {
    "row_key": {"type": "string", "required": True},
    "order": {"type": "string", "required": True},
    "dependent": {"type": "string", "required": True},
}


def association(data, rows, cols, n, params):
    diff, by_row, by_column = _pairs(data, rows, cols, n, params)
    if params["dependent"] not in ("row", "column"):
        raise ValueError("Select row or column as the dependent variable")
    return diff / (by_row if params["dependent"] == "column" else by_column)
