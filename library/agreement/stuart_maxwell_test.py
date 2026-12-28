PAIRED = True
PARAMETERS = {"row_key": {"type": "string", "required": True}}


def calculate(table, params):
    return _homogeneity(table, bhapkar=False)
