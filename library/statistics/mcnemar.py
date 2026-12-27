PARAMETERS = {"sample_key": {"type": "string", "required": True},
              "design": {"type": "string", "required": True}}
DESIGN = "paired_binary"
METHOD = "mcnemar"
COLUMNS = ("n00", "n01", "n10", "n11")


def probability(row, side):
    return _half(row[1], row[2], side)
