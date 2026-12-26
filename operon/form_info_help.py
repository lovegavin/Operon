"""Display behavior of reviewed bindings under docs/protocol/form-info.md."""


_MATRIX = {
    "read_table": (
        "写入 info.missing_code=null。info_columns 指定的列按原名写入 info，绑定 axis_info.sample。空注释与 JSON null 都写为空文本。不推断处理状态。",
        "Writes info.missing_code=null. Columns selected by info_columns keep their names in info and bind to axis_info.sample. Blank annotations and JSON null become empty text. No processing state is inferred."),
    "to_csv": (
        "按特征名写数值，缺失值留空。写出 axis_info.sample 绑定的注释。隐式行标签、特征注释和整表属性（含 info.transform）不会写入 CSV。输入不变。",
        "Writes measurements under feature names, blanks for missing cells and annotations bound to axis_info.sample. CSV omits implicit row labels, feature annotations and Form-wide properties including info.transform. Input is unchanged."),
    "describe": (
        "将 info 和 axis_info 原样复制到 JSON 摘要，不产生新 Form。",
        "Copies info and axis_info into the JSON summary without producing another Form."),
    "missing": (
        "按保留位置同步筛选对应轴注释和 info.encoders 中的编码目标。保留其余属性。",
        "Subsets annotations and info.encoders targets on the filtered axis. Retains other properties."),
    "transpose": (
        "维度换序，info 和 axis_info 仍按维度名绑定。标签、注释和属性不变。",
        "Reorders dimensions. Bindings in info and axis_info follow dimension names. Labels, annotations and properties stay unchanged."),
}

_UPDATES = {
    "impute": ("info.representation=impute",),
    "log_transform": ("info.representation=log_transform",),
    "scale_features": ("info.representation=scaled",),
    "robust_scale": ("info.transform=robust_scale",),
    "rank_transform": ("info.transform=rank", "info.method", "info.normal_score"),
    "winsorize": ("info.transform=winsorize", "info.lower", "info.upper"),
    "min_max_scale": (),
    "softmax": (),
    "zscore": (),
}

_SPATIAL = {
    "spatial.neighbors": (
        "样本轴需要唯一的 info.spot 和网格坐标 info.row、info.col。按样本顺序写入邻接图，不产生新 Form。",
        "Requires unique info.spot and lattice coordinates info.row and info.col on the sample axis. Copies them in order to the graph. No Form output."),
    "spatial.partition": (
        "样本轴需要唯一的 info.spot 和像素坐标 info.x、info.y。分区 Form 只保留这三项和 info.missing_code，坐标转为整数。",
        "Requires unique info.spot and pixel coordinates info.x and info.y on the sample axis. The assignments Form keeps only these three and info.missing_code, with integer coordinates."),
    "spatial.agreement": (
        "分区样本轴需要唯一的 info.spot 和整数像素坐标 info.x、info.y。按点位匹配参考标签，输出 JSON，不产生新 Form。",
        "Requires unique info.spot and integer pixel coordinates info.x and info.y on the assignments sample axis. Matches reference labels by spot ID. Outputs JSON only."),
}

_NORMALIZE = (
    "样本轴需要 info.total，表示完整总计数。核对非负整数计数和总量。",
    "Requires info.total on the sample axis for full original totals. Checks nonnegative integer counts against those totals. ")
_COUNTS = (
    "须明确提供 info.representation=counts，缺失时无法确认原始计数。拒绝带 info.transform 或其参数的输入。"
    "保留轴注释及其 info.encoders，清除旧的数值编码、info.ploidy、info.alphabet 和 info.representation，写入 info.transform=spatial.normalize。",
    "Requires explicit info.representation=counts. A missing representation is unknown. "
    "Rejects info.transform or any associated parameters. Keeps axis annotations and their info.encoders. "
    "Clears old value encodings, info.ploidy, info.alphabet and info.representation. Writes info.transform=spatial.normalize.")
_READ_COUNTS = (
    "仅在参数 representation=counts 时写入 info.representation=counts，并检查非缺失测量值均为非负整数。未指定时保持未知。",
    " Writes info.representation=counts only for explicit representation=counts and checks all observed measurements "
    "are nonnegative integers. Otherwise the representation remains unknown.")
_SMOOTH = (
    "样本轴的 info.spot、info.row、info.col 必须与邻接图逐项同序。",
    "Sample annotations info.spot, info.row and info.col must match the graph in order. ")
_DERIVED = (
    "保留轴注释及其 info.encoders。清除旧的数值编码、info.ploidy、info.alphabet、info.representation、info.transform 及关联参数。",
    "Keeps axis annotations and their info.encoders. Clears old value encodings, info.ploidy, info.alphabet, info.representation, info.transform and its parameters. ")


def _derived(fields):
    if fields:
        return _DERIVED[0] + "写入 " + "、".join(fields) + "。", _DERIVED[1] + "Writes " + ", ".join(fields) + "."
    return (_DERIVED[0] + "不写新的表示或变换标记。",
            _DERIVED[1] + "Does not set a new representation or transformation.")


def _spatial(version, name):
    if name in _SPATIAL:
        return _SPATIAL[name]
    if name not in ("spatial.normalize", "spatial.smooth"):
        return None
    normalize = name == "spatial.normalize"
    zh, en = _NORMALIZE if normalize else _SMOOTH
    if version == "1.0.1":
        return (zh + "此版本原样传递 info，已有的 info.transform 等属性可能失效。",
                en + "This version copies info unchanged. Previous properties such as info.transform may be stale.")
    if normalize and version == "1.1.0":
        return zh + _COUNTS[0], en + _COUNTS[1]
    if normalize:
        zh += "拒绝带 info.transform 的输入，若提供 info.representation 则只接受 counts。CSV 重读会丢失处理标记，请核实计数来源。"
        en += ("Rejects info.transform and accepts only counts if info.representation is set. "
               "Check the origin of counts after a CSV round trip because processing markers are lost. ")
    update = _derived(("info.transform=" + name,))
    return zh + update[0], en + update[1]


def _updates(version, name):
    fields = _UPDATES[name]
    if not fields and version in ("2.3.3", "2.4.0", "2.4.1"):
        return ("info.transform=" + name,)
    return fields


def description(binding):
    library, version, operator = binding
    if library == "operon-seed" and version in ("2.3.2", "2.3.3", "2.4.0", "2.4.1") and operator.startswith("operon-seed."):
        name = operator.removeprefix("operon-seed.")
        if name in _UPDATES:
            pair = _derived(_updates(version, name))
        else:
            pair = _MATRIX.get(name)
        if name == "read_table" and version in ("2.4.0", "2.4.1"):
            pair = pair[0] + _READ_COUNTS[0], pair[1] + _READ_COUNTS[1]
        if name == "to_csv" and version in ("2.4.0", "2.4.1"):
            pair = (pair[0] + "CSV 也不保留 info.representation，重读时无法据此确认原始计数。",
                    pair[1] + " CSV also loses info.representation. A reread cannot establish source counts.")
        if name == "read_table" and version == "2.4.1":
            pair = (pair[0] + "保留长文本注释。确认原始计数后，以精确整数保存可能被浮点简写改变的计数。",
                    pair[1] + " Keeps long text annotations and preserves confirmed counts as exact integers when "
                              "short float notation would change their decimal value.")
        if name == "to_csv" and version == "2.4.1":
            pair = (pair[0] + "浮点简写会改变整数值时，写出该数值的完整十进制整数。",
                    pair[1] + " Writes the full decimal integer when short float notation would change its value.")
    elif library == "operon-spatial" and version in ("1.0.1", "1.0.2", "1.1.0"):
        pair = _spatial(version, operator)
    else:
        return None
    if pair:
        if operator != "operon-seed.read_table":
            return {"zh": "输入矩阵使用 info.missing_code=null。" + pair[0],
                    "en": "Input matrices use info.missing_code=null. " + pair[1].strip()}
        return {"zh": pair[0], "en": pair[1].strip()}


# These are the obsolete value properties explicitly cleared by the reviewed
# implementations. Inferring them from the catalog would hide unused entries.
_CLEARED = frozenset(("representation", "transform", "ploidy", "alphabet",
                      "method", "normal_score", "lower", "upper"))


def usage(binding):
    """Reviewed semantic uses for docs/protocol/form-info.md, independent of the table."""
    library, version, name = binding
    if description(binding) is None:
        return None
    depends, writes, updates, removes = set(), set(), set(), set()
    if library == "operon-seed":
        local = name.removeprefix("operon-seed.")
        if local == "read_table":
            # Rejecting column-name collisions is independent of reading a property.
            writes.add("missing_code")
            if version in ("2.4.0", "2.4.1"):
                writes.add("representation")
        else:
            depends.add("missing_code")
        if local == "missing" or local in _UPDATES:
            depends.add("encoders")
            updates.add("encoders")
            removes.add("encoders")
        if local in _UPDATES:
            removes.update(_CLEARED)
            writes.update(field.split("=")[0].removeprefix("info.") for field in _updates(version, local))
            if writes:
                writes.add("missing_code")
    elif name in ("spatial.partition", "spatial.agreement"):
        depends.update(("spot", "x", "y"))
        if name == "spatial.partition":
            writes.update(depends | {"missing_code"})
        else:
            depends.add("missing_code")
    else:
        depends.update({"total"} if name == "spatial.normalize" else {"spot", "row", "col"})
        if version in ("1.0.2", "1.1.0") and name in ("spatial.normalize", "spatial.smooth"):
            depends.add("encoders")
            updates.add("encoders")
            removes.update((_CLEARED - {"transform"}) | {"encoders"})
            writes.add("transform")
            if name == "spatial.normalize":
                depends.update(("representation", "transform"))
                if version == "1.1.0":
                    parameters = {"method", "normal_score", "lower", "upper"}
                    depends.update(parameters)
                    removes.difference_update(parameters)
            else:
                updates.add("transform")
    return {"depends": depends, "writes": writes, "updates": updates, "removes": removes}
