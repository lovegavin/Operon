PARAMETERS = {
    "sample_key": {"type": "string", "required": True},
    "output_key": {"type": "string", "required": True},
    "design": {"type": "string", "required": True},
    "popmean": {"type": "number", "required": True},
    "alternative": {"type": "string", "required": True},
}
DESIGN = "one_sample"
METHOD = "ttest_one_sample"
STATISTIC = "t"


def calculate(groups, params):
    center = params["popmean"]
    if not _number(center):
        raise ValueError("Expected a finite population mean")
    values = [v-center for v in groups[0]]
    n = len(values)
    t = fsum(values) / n / sqrt(_variance(values) / n)
    return _student(t, n-1, params["alternative"])
