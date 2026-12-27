PARAMETERS = {"sample_key": {"type": "string", "required": True},
              "design": {"type": "string", "required": True},
              "alternative": {"type": "string", "required": True}}
DESIGN = "paired_signs"
METHOD = "sign_test"
COLUMNS = ("positive", "negative", "ties")


def probability(row, side):
    positive, negative, _ = row
    return _half(positive, negative, side)
