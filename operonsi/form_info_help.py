"""Display behavior of reviewed bindings under docs/protocol/form-info.md."""


_EXACT = {"statistics.fisher_exact", "statistics.mcnemar", "statistics.sign_test"}
_CONTINGENCY = {"statistics.chi_square", "statistics.g_test"}
_OBSERVATIONS = {"statistics." + name for name in (
    "ttest_one_sample", "ttest_paired", "ttest_independent", "anova", "welch_anova", "levene", "bartlett",
    "var_test", "kruskal", "friedman", "mann_whitney",
)}
_TWO_SAMPLE = {"twosample." + name for name in ("ansari_bradley", "mood_scale", "mood_median_test", "yuen_test")}
_NORMALITY = {
    "statistics.agostino_test": 8,
    "statistics.anscombe_test": 21,
    "statistics.normaltest": 21,
    "statistics.jarque_bera": 2001,
}
_MINIMUM = {
    "ansari_bradley": ("至少一组须超过 55 条，使用正态近似。", "Normal approximation only. One group must exceed 55 observations."),
    "mood_scale": ("按并列区间平均平方秩距，使用正态近似。", "Use tie-averaged squared rank distances and a normal approximation."),
    "mood_median_test": ("中位数分割后行列边际均须为正。", "Require positive margins after splitting at the pooled median."),
    "yuen_test": ("每组截尾后至少保留两条。", "Keep at least two observations per group after trimming."),
    "kruskal": ("每组至少 5 条。", "At least five observations per group."),
    "mann_whitney": ("每组至少 9 条。", "At least nine observations per group."),
    "friedman": ("须有 7 到 100 组，至少 11 个完整区组。", "Use 7 to 100 groups and at least 11 complete blocks."),
}


_MATRIX = {
    "read_table": (
        "写入 info.missing_code=null。info_columns 指定的列按原名写入 info，绑定 axis_info.sample。空注释与 JSON null 都写为空文本。不推断处理状态。",
        "Writes info.missing_code=null. Columns selected by info_columns keep their names in info and bind to axis_info.sample. Blank annotations and JSON null become empty text. No processing state is inferred."),
    "to_csv": (
        "按特征名写数值，缺失值留空。写出 axis_info.sample 绑定的注释。样本标签 labels.sample（含组名）、特征注释和整表属性（含 info.transform）不会写入 CSV。输入不变。",
        "Writes measurements under feature names, blanks for missing cells and annotations bound to axis_info.sample. CSV omits sample labels (labels.sample, including group names), feature annotations and Form-wide properties including info.transform. Input is unchanged."),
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
    if version in ("1.2.0", "1.3.0"):
        if name == "spatial.read_reference":
            return ("CSV 需有两列表头 spot,label，最多 10,000 个互不重复的点位，非空标签共 1 至 10 类。"
                    "按原序写入样本轴 info.spot。用 info.encoders.feature.label 将参考标签编码为数字，空标签使用 info.missing_code=null。",
                    "Requires the two-column CSV header spot,label, up to 10,000 unique spots and 1 to 10 distinct "
                    "nonempty labels. Writes info.spot on the sample axis in file order. Encodes reference labels using "
                    "info.encoders.feature.label and uses info.missing_code=null for empty labels.")
        if name == "spatial.neighbors":
            return ("样本轴需要唯一的 info.spot 和网格坐标 info.row、info.col。邻居行号矩阵按原序保留这三项，缺位使用 info.missing_code=null。",
                    "Requires unique info.spot and lattice coordinates info.row and info.col on the sample axis. "
                    "The neighbor index Form keeps these three in order and uses info.missing_code=null for empty slots.")
        if name == "spatial.agreement":
            return ("按样本轴 info.spot 对齐。比较矩阵保留分区的 info.spot、info.x、info.y 与参考标签的 info.encoders.feature.label 和 info.missing_code。",
                    "Aligns on sample-axis info.spot. The comparison Form keeps info.spot, info.x and info.y from the "
                    "partition and info.encoders.feature.label and info.missing_code from the reference.")
    if name in _SPATIAL:
        return _SPATIAL[name]
    if name not in ("spatial.normalize", "spatial.smooth"):
        return None
    normalize = name == "spatial.normalize"
    zh, en = _NORMALIZE if normalize else _SMOOTH
    if not normalize and version in ("1.2.0", "1.3.0"):
        zh = ("两个 Form 的样本轴必须按相同顺序记录 info.spot、info.row 和 info.col。"
              "网格坐标须为非负整数，可用十进制文本表示，位置唯一且行列之和同奇偶。保留特征 Form 的原始坐标写法。")
        en = ("Both Forms must agree in order on sample-axis info.spot, info.row and info.col. "
              "Coordinates must be nonnegative integers, optionally in decimal text, with distinct positions "
              "and a common row-plus-column parity. Keeps original coordinate spelling from the feature Form. ")
    if version == "1.0.1":
        return (zh + "此版本原样传递 info，已有的 info.transform 等属性可能失效。",
                en + "This version copies info unchanged. Previous properties such as info.transform may be stale.")
    if normalize and version in ("1.1.0", "1.2.0", "1.3.0"):
        return zh + _COUNTS[0], en + _COUNTS[1]
    if normalize:
        zh += "拒绝带 info.transform 的输入，若提供 info.representation 则只接受 counts。CSV 重读会丢失处理标记，请核实计数来源。"
        en += ("Rejects info.transform and accepts only counts if info.representation is set. "
               "Check the origin of counts after a CSV round trip because processing markers are lost. ")
    update = _derived(("info.transform=" + name,))
    return zh + update[0], en + update[1]


def _updates(version, name):
    fields = _UPDATES[name]
    if not fields and version in ("2.3.3", "2.4.0", "2.4.1", "2.5.0", "2.6.0"):
        return ("info.transform=" + name,)
    return fields


_SAME_FORM_BEHAVIOR = {
    ("operonsi-association", "1.0.1"): "1.0.0",
    ("operonsi-classification", "1.0.2"): "1.0.1",
    ("operonsi-influence", "1.0.1"): "1.0.0",
    ("operonsi-matrix", "1.3.2"): "1.2.0",
    ("operonsi-matrix", "1.3.1"): "1.2.0",
    ("operonsi-partition", "1.1.1"): "1.0.0",
    ("operonsi-seed", "2.7.1"): "2.6.0",
    ("operonsi-spatial", "1.4.1"): "1.3.0",
    ("operonsi-statistics", "1.5.1"): "1.4.0",
    ("operonsi-twosample", "1.0.1"): "1.0.0",
    ("tables", "1.4.2"): "1.3.0",
    ("tables", "1.4.1"): "1.3.0",
    ("operonsi-seed", "2.7.0"): "2.6.0",
    ("operonsi-matrix", "1.3.0"): "1.2.0",
    ("operonsi-spatial", "1.4.0"): "1.3.0",
    ("operonsi-partition", "1.1.0"): "1.0.0",
    ("operonsi-statistics", "1.5.0"): "1.4.0",
    ("tables", "1.4.0"): "1.3.0",
}


def description_key(binding):
    """Shared parameter and port descriptions. Release-specific behavior uses the full binding."""
    library, version, name = binding
    return library, _SAME_FORM_BEHAVIOR.get((library, version), version), name


def description(binding):
    library, version, operator = description_key(binding)
    if library == "operonsi-seed" and version in ("2.3.2", "2.3.3", "2.4.0", "2.4.1", "2.5.0", "2.6.0") and operator.startswith("operonsi-seed."):
        name = operator.removeprefix("operonsi-seed.")
        if name in _UPDATES:
            pair = _derived(_updates(version, name))
        else:
            pair = _MATRIX.get(name)
        if name == "read_table" and version in ("2.4.0", "2.4.1", "2.5.0", "2.6.0"):
            pair = pair[0] + _READ_COUNTS[0], pair[1] + _READ_COUNTS[1]
        if name == "to_csv" and version in ("2.4.0", "2.4.1", "2.5.0", "2.6.0"):
            pair = (pair[0] + "CSV 也不保留 info.representation，重读时无法据此确认原始计数。",
                    pair[1] + " CSV also loses info.representation. A reread cannot establish source counts.")
        if name == "read_table" and version in ("2.4.1", "2.5.0", "2.6.0"):
            pair = (pair[0] + "保留长文本注释。确认原始计数后，以精确整数保存可能被浮点简写改变的计数。",
                    pair[1] + " Keeps long text annotations and preserves confirmed counts as exact integers when "
                              "short float notation would change their decimal value.")
        if name == "to_csv" and version in ("2.4.1", "2.5.0", "2.6.0"):
            pair = (pair[0] + "浮点简写会改变整数值时，写出该数值的完整十进制整数。",
                    pair[1] + " Writes the full decimal integer when short float notation would change its value.")
        if name == "describe" and version in ("2.5.0", "2.6.0"):
            pair = ("汇总矩阵仅写入 info.missing_code=null。输入的 info 和 axis_info 原样记入 JSON 摘要。",
                    "The summary matrix writes only info.missing_code=null. The JSON log copies input info and axis_info.")
    elif library == "tables" and version in ("1.2.0", "1.3.0"):
        if operator in ("table.group", "table.m49_region"):
            pair = ("组名作为样本标签，特征为计数、总和与均值。仅写入 info.missing_code=null。",
                    "Uses group names as sample labels and count, sum and mean as features. Writes only info.missing_code=null.")
        elif operator == "chart.bar":
            pair = ("按样本标签和 mean 列的有限数值绘图。长标签可能截短，完整名称见 SVG 标题。"
                    "图中和标题中的小数可能舍入到 12 位有效数字，极小的非零值可能显示为零宽条。"
                    "使用分组读取器时，可在 JSON 日志的 groups 中核对均值。省略其他列、注释和属性。输入不变。",
                    "Plots sample labels and finite means from the mean column. Long labels may be truncated. "
                    "SVG titles keep the full names. Values in the plot and titles may be rounded to 12 significant digits. "
                    "Bars for small nonzero values may have zero width. For grouped data, check the reader's groups "
                    "entry in the JSON log. Omits other columns, annotations and properties. Input is unchanged.")
        elif operator == "report.summary":
            pair = ("按样本标签与 count、sum、mean 列写出报告。count 必须是正整数，不接受浮点数 1.0。"
                    "sum、mean 必须是有限数值，小数可能舍入到 12 位有效数字。"
                    "使用 table.group 或 table.m49_region 时，可在 JSON 日志的 groups 中核对数值。"
                    "省略其他列、注释和属性。输入不变。",
                    "Reports sample labels, count, sum and mean. The count must be a positive integer. "
                    "A float such as 1.0 is invalid. The sum and mean must be finite and may be rounded to "
                    "12 significant digits. For table.group or table.m49_region, check groups in the JSON log. "
                    "Omits other columns, annotations and properties. Input is unchanged.")
        else:
            return None
    elif library == "operonsi-diagnostics" and version == "1.0.0":
        from .operator_help import _DIAGNOSTICS

        if operator not in _DIAGNOSTICS:
            return None
        pair = ("使用含截距的普通最小二乘回归。sample 与 feature 轴可互换。先剔除含空值的行，日志列出保留和剔除的样本标识。"
                "完整样本数须比含截距的系数数目至少多二。各模型须满秩，残差方差和剩余自由度须足够。"
                "拒绝用 info.encoders 编码的数值列和样本标识，以及带有 info.representation、info.transform、"
                "info.method、info.normal_score、info.lower、info.upper、info.ploidy 或 info.alphabet 的输入。"
                "输出单行统计量，写入 info.missing_code=null，移除全部编码和轴注释。",
                "Fit ordinary least squares with an intercept on sample and feature axes in either order. "
                "Exclude incomplete rows first and log retained and excluded IDs. Require at least two more complete "
                "rows than coefficients including the intercept, full rank, sufficient residual variance and degrees "
                "of freedom in each model. Reject IDs or measurements with info.encoders and inputs with "
                "info.representation, info.transform, info.method, info.normal_score, info.lower, info.upper, "
                "info.ploidy or info.alphabet. Return one summary row with info.missing_code=null, dropping all "
                "encodings and axis annotations.")
    elif library == "operonsi-influence" and version == "1.0.0":
        from .operator_help import _INFLUENCE

        if operator not in _INFLUENCE:
            return None
        aggregate = operator == "influence.press"
        deleted = operator.split(".")[1] in ("dfbetas", "dffits", "covratio", "studentized_residuals")
        internal = operator.split(".")[1] in ("cooks_distance", "standardized_residuals")
        pair = ("普通最小二乘法，允许 sample 和 feature 轴互换。剔除有空值的样本并记录标识。"
                "设计矩阵需满秩，完整样本数须比含截距的系数数目至少多二。"
                + ("要求整体及逐样本删除后的残差方差均足够大。" if deleted else "")
                + ("要求整体残差方差足够大。" if internal else "")
                + "拒绝 info.encoders 编码的数值列及样本标识，拒绝 info.representation、info.transform、"
                "info.method、info.normal_score、info.lower、info.upper、info.ploidy 和 info.alphabet。"
                "写入 info.missing_code=null，移除编码。"
                + ("汇总行移除全部注释。" if aggregate else "只保留入选样本的标识注释，顺序不变。"),
                "Fit ordinary least squares on sample and feature axes in either order. Log and exclude incomplete rows. "
                "Require full rank and at least two more observations than coefficients including the intercept. "
                + ("Require sufficient residual variance in the full and deleted fits. " if deleted else "")
                + ("Require sufficient residual variance in the full fit. " if internal else "")
                + "Reject numeric columns and IDs with info.encoders, and inputs with info.representation, info.transform, "
                "info.method, info.normal_score, info.lower, info.upper, info.ploidy or info.alphabet. "
                "Write info.missing_code=null and remove encodings. "
                + ("Drop all annotations in the summary." if aggregate else "Keep only the retained ID annotation in input order."))
    elif library == "operonsi-classification" and version == "1.0.1":
        from .operator_help import _CLASSIFICATION

        if operator not in _CLASSIFICATION:
            return None
        pair = ("允许 sample 与 feature 轴互换。按唯一文本标识取交集，剔除真值或任一所需分数为空的样本，日志分别计数。"
                "至少四条完整记录，须含两类。真值为绝对值小于 2^53 的整数，可用一一对应的 info.encoders 指明类名。"
                "标识和分数不得编码。拒绝带 info.representation、info.transform、info.method、info.normal_score、"
                "info.lower、info.upper、info.ploidy 或 info.alphabet 的输入。"
                "汇总行只写 info.missing_code=null，不保留样本注释和编码。",
                "Accept sample and feature axes in either order. Intersect distinct text IDs and exclude records "
                "missing a label or any required score. Log both counts separately. Require four or more complete "
                "records spanning two classes. Class codes are integers of magnitude below 2^53. Optional one-to-one "
                "info.encoders can name classes. IDs and scores must be unencoded. Reject info.representation, "
                "info.transform, info.method, info.normal_score, info.lower, info.upper, info.ploidy and info.alphabet. "
                "Summary rows write only info.missing_code=null and drop input annotations and encodings.")
    elif library == "operonsi-partition" and version == "1.0.0":
        from .operator_help import _PARTITIONS

        if operator not in _PARTITIONS:
            return None
        pair = ("两侧各需一个完整的整数分类列，至少两类，绝对值小于 2^53。按样本标识精确对应。"
                "若有分类列的 info.encoders，编码须一一对应并覆盖观测。拒绝携带 info.representation、"
                "info.transform、info.method、info.normal_score、info.lower、info.upper、info.ploidy 或 "
                "info.alphabet 的值。结果是单行汇总，只写入 info.missing_code=null，不保留输入注释和编码。",
                "Each side needs a complete integer column with at least two classes and absolute values below 2^53. "
                "Match sample IDs exactly. If present, class info.encoders must be injective and cover all codes. "
                "Reject info.representation, info.transform, info.method, info.normal_score, info.lower, info.upper, "
                "info.ploidy and info.alphabet. The one-row summary writes only info.missing_code=null and drops "
                "all input annotations and encodings.")
    elif library == "operonsi-statistics" and version in ("1.3.0", "1.4.0") and operator in _NORMALITY:
        name, minimum = operator.split(".")[1], _NORMALITY[operator]
        pair = (f"每列至少 {minimum} 条独立、完整且非常量的定量观测。样本轴用唯一文本标识。"
                "拒绝缺失值、测量或标识的 info.encoders，以及冲突的 info.representation、info.transform、"
                "info.method、info.normal_score、info.lower、info.upper、info.alphabet 和 info.ploidy。"
                f"原列名按顺序绑定到新样本轴的 output_key 注释。输出 {name}_p，写入 info.representation=pvalue。"
                "不保留原注释、编码或单位。统计量按列序记录。近似超出适用范围或概率下溢时停止。",
                f"Each nonconstant quantitative column needs at least {minimum} independent complete observations "
                "with unique text sample IDs. Reject missing values, info.encoders on measurements or IDs and "
                "conflicting info.representation, info.transform, info.method, info.normal_score, info.lower, "
                "info.upper, info.alphabet or info.ploidy. Bind column names in order to output_key on the new "
                f"sample axis. Write {name}_p with info.representation=pvalue. Drop original annotations, encodings "
                "and units. Log statistics in column order. Stop on an invalid approximation or probability underflow.")
    elif library == "operonsi-bivariate" and version == "1.0.0":
        from .operator_help import _BIVARIATE

        if operator not in _BIVARIATE:
            return None
        pair = ("按位置读取 sample 和 feature 轴，允许转置。两列须各有变化，至少保留三对完整观测。"
                "拒绝编号和所选列的 info.encoders 以及整表的 info.representation、info.transform、"
                "info.method、info.normal_score、info.lower、info.upper、info.ploidy 和 info.alphabet。"
                "日志按输入顺序列出保留和排除的编号。单行结果含有效对数 n 和点估计，仅写入缺失标记。"
                "CSV 不保留原编号、注释、编码和单位。结果不含显著性检验或置信区间。",
                "Use sample and feature positions in either orientation. Both columns must vary across at least "
                "three complete pairs. Reject info.encoders on IDs or selected measurements and table properties "
                "info.representation, info.transform, info.method, info.normal_score, info.lower, info.upper, "
                "info.ploidy and info.alphabet. Log retained and excluded IDs in input order. The single result "
                "row gives n and point estimates with only the missing marker. CSV omits IDs, annotations, "
                "encodings and units. No significance test or confidence interval is returned.")
    elif library == "operonsi-forecast" and version == "1.0.0":
        from .operator_help import _FORECAST

        if operator not in _FORECAST:
            return None
        pair = ("按 sample 和 feature 标签位置读表，支持转置。拒绝 info.encoders 编码的编号和数值列，"
                "以及带 info.representation、info.transform、info.method、info.normal_score、info.lower、"
                "info.upper、info.ploidy 或 info.alphabet 的表。仅保留输出行对应的样本标签与 sample_key 文本编号。"
                "区间与预测集只输出预测行，变点表以各段首行标识该段。写入缺失标记，移除其余注释和编码。"
                "CSV 保留数值和编号列，缺失值写空，标签位置和其他元信息不随文件导出。",
                "Read sample and feature by label position in either orientation. Reject info.encoders on IDs "
                "or measurements and tables with info.representation, info.transform, info.method, info.normal_score, "
                "info.lower, info.upper, info.ploidy or info.alphabet. Retain sample labels and sample_key text IDs "
                "for output rows only. Conformal outputs select test rows. Each segment uses its first row ID. "
                "Write the missing marker and drop other annotations and encodings. CSV retains numbers and IDs, "
                "with blanks for missing cells. Label positions and other metadata are lost on export.")
    elif library == "operonsi-glm" and version == "1.0.0":
        from .operator_help import _GLM

        if operator not in _GLM:
            return None
        pair = ("允许 sample 和 feature 互换，要求 info.missing_code=null。拒绝用 info.encoders 编码的数值列或编号，"
                "以及带有 info.representation、info.transform、info.method、info.normal_score、info.lower、"
                "info.upper、info.alphabet 或 info.ploidy 的表。先核对所有非空响应。剔除缺失行后才确定分类水平并检验秩。"
                "使用含截距、无权重且无偏置项的满秩模型。最多 64 项，完整行数须比项数至少多 2。"
                "按项输出系数、标准误、z、双侧 p、自然对数 log_p、置信区间及指数系数。p 下溢时留空并在日志列明，保留 log_p。"
                "移除输入注释和编码。写入缺失标记和新样本轴上的 output_key 文本，CSV 保留该列和数值。",
                "Use sample and feature in either order with info.missing_code=null. Reject info.encoders on IDs "
                "or measurements and tables with info.representation, info.transform, info.method, info.normal_score, "
                "info.lower, info.upper, info.alphabet or info.ploidy. Check every nonmissing response. Drop incomplete "
                "rows before determining levels and rank. Fit a full-rank model with intercept, no weights or offsets. "
                "Allow up to 64 terms and require at least two more complete rows than terms. Report coefficients, "
                "standard errors, z, two-sided p, natural log_p, confidence bounds and exponentiated coefficients. "
                "On underflow leave p blank, identify the term in the log and keep log_p. Drop original annotations "
                "and encodings. Write the missing marker and bind output_key to the new sample axis. CSV retains "
                "that annotation and the numbers.")
    elif (library, version, operator) == ("operonsi-annotation", "1.0.0", "annotation.expand"):
        pair = ("按原轴序拆分 sample 或 feature 的文本注释，逐项复制对应数值和其他注释，保留整表属性。"
                "原标签用于首个保留项，后续追加 #2、#3 等，跳过已有标签和注释名。日志的 source_index 和 item_index 均从零开始。"
                "同步复制 info.encoders 的标签编码，保留其他有效编码，移除失效目标。拒绝歧义编码、已编码的目标列及空输出。"
                "不得拆分样本轴的 spot、row、col、x、y 或 total，也不得产生重复 spot。"
                "输出数值和两轴注释各限 20 万格，复制的标签、编码和其他注释合计限 800 万个 JSON 转义字符。"
                "CSV 只写样本行、特征列形式的数值和样本注释。特征注释、样本标签和编码会丢失，空文本与空值均写为空单元格。",
                "Split sample or feature text in axis order. Repeat corresponding measurements and annotations, "
                "retaining table properties. Keep the original label for the first retained item. Append #2, #3 etc. "
                "to later labels, skipping existing labels and annotation names. The log uses zero-based source_index "
                "and item_index. Copy label encodings in info.encoders and keep other valid targets. Drop stale ones. "
                "Reject ambiguous encodings, encoded targets and empty results. Never split sample spot, row, col, x, y "
                "or total, or duplicate a spot. Limit measurements and each axis of annotations to 200,000 cells each "
                "and repeated labels, encodings and annotations to 8 million JSON-escaped characters. CSV requires "
                "sample rows and feature columns. It keeps measurements and sample annotations, losing sample labels, "
                "feature annotations and encodings. Both empty text and null write as empty cells.")
    elif (library, version, operator) == ("operonsi-alignment", "1.0.0", "alignment.join"):
        pair = ("输入需要 sample 和 feature 两轴，顺序不限，info.missing_code=null。以未编码的唯一文本注释匹配行。"
                "输出按左表顺序保留样本标签、编号及注释，追加右表数值列和编号以外的样本注释。"
                "同名样本注释在匹配行须一致。特征注释依次拼接，缺少的位置和未匹配的右表字段填 null。"
                "info.encoders 仅支持无歧义的注释编码，同名编码须一致。"
                "两表的 info.representation 相同且均无 info.transform、变换参数、info.ploidy 和 info.alphabet 时才保留。"
                "移除其余整表属性。仅接受未编码的数值列。数值和每个轴的注释分别限 20 万个单元格，右列前缀合计限 100 万字符。"
                "CSV 仅保留数值和样本注释，空文本与空值写出后无法区分。",
                "Use sample and feature axes in either order with info.missing_code=null. Match unique unencoded text IDs. "
                "Keep left sample labels, IDs and annotations in left order. Append right measurements and non-ID "
                "sample annotations. Shared sample fields must agree on matched rows. Concatenate feature annotations. "
                "Fill absent annotations and unmatched right fields with null. Allow info.encoders only for unambiguous "
                "annotations with consistent encodings. Retain matching info.representation only if neither input has "
                "info.transform, transform parameters, info.ploidy or info.alphabet. Drop remaining table properties. "
                "Use unencoded measurements. Limit values and annotations on each axis separately to 200,000 cells "
                "and total added prefix text to 1,000,000 characters. CSV keeps measurements and sample annotations. "
                "Empty strings and nulls both become empty cells.")
    elif library == "operonsi-binomial" and version == "1.0.0":
        pair = ("要求 sample 和 feature 两轴，轴可互换，info.missing_code=null 且 info.representation=counts。"
                "选择两列未编码原始计数和一个样本轴上的唯一文本标识列。拒绝缺失计数、编码标识和 info.transform 等冲突属性。"
                "按原样本顺序输出成功次数、试验次数、比例和两端点。保留样本标签、注释和相关 info.encoders。"
                "移除原特征、特征编码和其他全表属性。写入缺失标记和 info.representation=binomial.interval。"
                "CSV 保留标识、数值和样本注释，省略矩阵属性与编码。",
                "Require sample and feature axes in either order, info.missing_code=null and info.representation=counts. "
                "Select two unencoded count columns and a unique text ID on the sample axis. Reject missing counts, "
                "encoded IDs and conflicting properties such as info.transform. Return counts, proportion and "
                "two endpoints in sample order. Keep sample labels, annotations and related info.encoders. "
                "Drop original features, feature encoders and other matrix properties. Write the missing marker "
                "and info.representation=binomial.interval. CSV keeps values and sample annotations, including IDs, "
                "and omits encodings and matrix properties.")
    elif library == "operonsi-posthoc" and version == "1.0.0":
        pair = ("输入为 sample 和 feature 两轴的完整数值矩阵，轴可互换，要求 info.missing_code=null。"
                "样本标识和分组须为样本轴上的未编码文本，组数为 2 至 100。整数绝对值须小于 2^53。"
                "拒绝测量值编码以及 info.representation、info.transform 等冲突属性。"
                "按特征、组对顺序输出两组样本数、平均秩、前组减后组的秩差、统计量、原始和校正概率。"
                "用指定的三列样本注释标识特征和组对。移除原轴注释、info.encoders 和其余全表属性。"
                f"写入 info.representation={operator} 和缺失标记。CSV 保留三列标识，省略矩阵属性。",
                "Use complete sample and feature axes in either order with info.missing_code=null. "
                "Use unencoded text IDs and groups on the sample axis, 2 to 100 groups and integer magnitudes "
                "below 2^53. Reject encoded measurements and conflicting info.representation or info.transform. "
                "For each feature then pair, report sizes, mean ranks, first minus second, statistic, raw and "
                "adjusted p-values. Three selected sample annotations identify each feature and pair. Remove "
                "input annotations, info.encoders and remaining matrix properties. "
                f"Write info.representation={operator} and the missing marker. CSV keeps all three labels "
                "and omits matrix properties.")
    elif library == "operonsi-probability" and version == "1.0.0":
        combine = operator == "probability.fisher_combined"
        pair = ("输入为 sample 和 feature 两轴的数值矩阵，轴可互换。要求 info.missing_code=null。"
                "整数绝对值须小于 2^53。拒绝数值或标识编码、info.transform 等冲突属性。"
                "原始 p 值需经确认，可带 info.representation=pvalue。"
                + ("移除原特征列、特征注释和对应编码。" if combine else
                   "也可选择偏相关或 Fisher 合并结果中的 p 列。保留原特征，新增列的特征注释补空值。"
                   "新增列名不得与保留的特征注释编码同名。")
                + "输出按样本行、特征列排列，保留样本标识、注释和有效的 info.encoders。"
                f"写入 info.representation={operator} 和缺失标记。其余全表属性移除。CSV 省略特征注释和矩阵属性。",
                "Use sample and feature axes in either order with info.missing_code=null and integer magnitudes "
                "below 2^53. Reject encoded measurements or IDs and conflicting properties such as info.transform. "
                "Confirm raw p-values, optionally marked info.representation=pvalue. "
                + ("Remove original features, their annotations and associated codes. " if combine else
                   "Also accept the p column from partial correlation or Fisher combination. "
                   "Keep original features and pad feature annotations with null for new columns. "
                   "New column names must not collide with retained feature annotation encoders. ")
                + "Return samples by features with sample IDs, annotations and applicable info.encoders. "
                f"Write info.representation={operator} and the missing marker. Remove other matrix properties. "
                "CSV omits feature annotations and matrix properties.")
    elif (library, version, operator) == ("operonsi-partial", "1.0.0", "partial.pearson"):
        pair = ("三个输入均为 sample 与 feature 两轴的数值矩阵，轴可互换，要求 info.missing_code=null。"
                "整数绝对值小于 2^53。拒绝编码的数值、编码的样本标识或含 info.transform、info.representation 等值属性的输入。"
                "输出每行一对特征，按所填列名写入左右特征名作为 sample 轴注释。移除原注释和 info.encoders，"
                "写入 info.representation=partial.pearson 及缺失标记。CSV 保留统计量和两列特征名，省略矩阵属性。"
                "日志记录实际样本、排除项、填补数、协变量名与设计矩阵秩。",
                "Use three numeric matrices on sample and feature axes in either order with info.missing_code=null. "
                "Integer magnitudes must be below 2^53. Reject encoded values or IDs and value properties "
                "such as info.transform and info.representation. Output one row per feature pair. "
                "Write both names as user-named sample annotations. Drop original annotations and info.encoders. "
                "Set info.representation=partial.pearson and the missing marker. CSV retains the statistics and "
                "both feature names but drops matrix properties. Log included and excluded IDs, imputation count, "
                "control names and design rank.")
    elif (library, version, operator) == ("operonsi-similarity", "1.0.0", "similarity.sample_matrix"):
        pair = ("输入至少两个样本的数值矩阵，sample 和 feature 可互换，要求 info.missing_code=null。"
                "整数绝对值小于 2^53。拒绝数值编码，保留样本注释及其 info.encoders。"
                "用样本标签或指定的未编码标识列命名两轴，标识不能与样本注释列名冲突。"
                "移除原特征轴、特征注释及原值属性，包括 info.transform 和相关参数。"
                "写入 info.representation=similarity.pearson、similarity.spearman 或 similarity.cosine。"
                "CSV 保留列名和样本注释，省略编码、表示属性和独立的行标签。",
                "Provide at least two samples on sample and feature axes in either order with info.missing_code=null. "
                "Integer magnitudes must be below 2^53. Reject encoded measurements. Keep sample annotations and "
                "their info.encoders. Use sample labels or an unencoded ID column on both axes. "
                "IDs cannot collide with sample annotation names. Drop the old feature axis, feature annotations "
                "and value properties including info.transform and its parameters. Set info.representation to "
                "similarity.pearson, similarity.spearman or similarity.cosine. CSV keeps column names and sample "
                "annotations but omits encoders, the representation and separate row labels.")
    elif (library, version, operator) == ("operonsi-grayscale", "1.0.0", "grayscale.otsu_mask"):
        pair = ("仅输入完整的有限灰度矩阵，整数绝对值须小于 2^53。将行标识等非像素列放入 info_columns。"
                "sample 和 feature 两轴可互换。保留标签、轴注释及仅针对注释的 info.encoders。"
                "拒绝灰度编码及冲突的 info.representation、info.transform、info.ploidy、info.alphabet、"
                "info.method、info.normal_score、info.lower 和 info.upper。写入 info.missing_code=null 及 "
                "info.transform=grayscale.otsu_mask，舍弃其余整表属性。CSV 导出不携带变换标记和特征注释。",
                "Supply a complete finite grayscale matrix with integer magnitudes below 2^53. "
                "Put row IDs and other nonpixel fields in info_columns. Use sample and feature axes in either order. "
                "Keep labels, axis annotations and annotation-only info.encoders. Reject encoded intensities and "
                "conflicting info.representation, info.transform, info.ploidy, info.alphabet, info.method, "
                "info.normal_score, info.lower and info.upper. Write info.missing_code=null and "
                "info.transform=grayscale.otsu_mask. Drop other Form-wide properties. "
                "CSV export omits the transformation and feature annotations.")
    elif library == "operonsi-calibration" and version == "1.0.0":
        from .operator_help import _CALIBRATION

        if operator not in _CALIBRATION:
            return None
        pair = ("读取表格时将唯一文本样本标识列加入 info_columns。sample 和 feature 轴可互换。"
                "选择不同的 0/1 结果列和预测概率列。拒绝标识或所选列的 info.encoders 及冲突的 info.representation、"
                "info.transform、info.ploidy、info.alphabet、info.method、info.normal_score、info.lower 和 info.upper。"
                "仅剔除所选列含缺失值的行，至少保留四对完整观测，须同时包含两类结果。"
                "日志记录保留和排除的标识，分组时列出各组成员。输出仅保留 info.missing_code=null，移除轴注释和编码。",
                "Include the unique text sample ID in info_columns. Use sample and feature axes in either order. "
                "Select distinct 0/1 outcome and predicted probability columns. Reject info.encoders on IDs or "
                "selected columns and conflicting info.representation, info.transform, info.ploidy, info.alphabet, "
                "info.method, info.normal_score, info.lower or info.upper. Exclude missing selected pairs only. "
                "Require four or more complete pairs and both outcomes. Log included and excluded IDs and group "
                "membership where applicable. Output retains only info.missing_code=null, dropping annotations and encodings.")
    elif library == "operonsi-agreement" and version == "1.0.0":
        from .operator_help import _AGREEMENT

        if operator not in _AGREEMENT:
            return None
        pair = ("读取表格时将行标识列加入 info_columns，选择原始计数 info.representation=counts。"
                "sample、feature 轴可互换。至少两行两列，要求完整的非负整数，总数小于 2^53。"
                "拒绝行标识或数值的 info.encoders 及冲突的 info.transform、info.ploidy、info.alphabet、"
                "info.method、info.normal_score、info.lower、info.upper。日志保留输入行序、计算行序、列名和边际合计。"
                "输出单行统计量，仅保留 info.missing_code=null，移除计数属性、编码和轴注释。",
                "In the table reader, include the row ID column in info_columns and set info.representation=counts. "
                "Use sample and feature axes in either order. Require at least two rows and columns of complete "
                "nonnegative integers with total below 2^53. Reject info.encoders on IDs or values and conflicting "
                "info.transform, info.ploidy, info.alphabet, info.method, info.normal_score, info.lower or info.upper. "
                "Log original and aligned row order, columns and margins. Return one summary row with only "
                "info.missing_code=null, dropping count properties, encodings and axis annotations.")
    elif library == "operonsi-association" and version == "1.0.0":
        from .operator_help import _ASSOCIATION

        if operator not in _ASSOCIATION:
            return None
        pair = ("整张表计算一个关联系数，不计算显著性。要求 info.representation=counts。"
                "样本轴上由 row_key 指定的唯一文本标识代表行类别，特征按位置代表列类别。至少两行两列，"
                "仅接受完整非负整数频数，边际合计均为正，表格总数小于 2^53。拒绝行标识或数值的 info.encoders "
                "以及冲突的 info.transform、info.ploidy、info.alphabet、info.method、info.normal_score、info.lower、info.upper。"
                "系数写入单格 Form，只保留 info.missing_code=null。原注释、计数属性、编码和单位均移除。"
                "行列类别、边际合计和总数写入日志。",
                "Compute one coefficient for the entire table without a significance test. Require info.representation=counts. "
                "Use unique text IDs from the row_key sample annotation as rows and feature labels in positional order as columns. "
                "Require at least two rows and columns, complete nonnegative integer counts, positive margins and total below 2^53. "
                "Reject info.encoders on IDs or values and conflicting info.transform, info.ploidy, info.alphabet, info.method, "
                "info.normal_score, info.lower and info.upper. The one-cell Form carries only info.missing_code=null. Drop all "
                "source annotations, count properties, encodings and units. Log category labels, margins and total.")
    elif ((library == "operonsi-statistics" and version in ("1.2.0", "1.3.0", "1.4.0") and operator in _OBSERVATIONS)
          or (library == "operonsi-twosample" and version == "1.0.0" and operator in _TWO_SAMPLE)):
        name = operator.split(".")[1]
        pair = ("每列一个检验，每组至少两条完整观测。使用样本轴上的文本标识与分组列，不按行号配对。"
                "仅接受确认适用的定量数据。拒绝缺失值、测量和分组的 info.encoders 及冲突的 info.representation、"
                "info.transform、info.method、info.normal_score、info.lower、info.upper、info.alphabet、info.ploidy。"
                f"原特征名按列序写入新样本轴上由 output_key 指定的注释。输出列 {name}_p，写入 info.representation=pvalue。"
                "不继承原观测、注释、编码或单位。统计量按相同顺序写入 JSON 日志。" + _MINIMUM.get(name, ("", ""))[0],
                "Test each quantitative column with at least two complete observations per group. Use sample annotations "
                "for IDs, group and block membership. Reject missing data, info.encoders on measurements or keys and "
                "conflicting info.representation, info.transform, info.method, info.normal_score, info.lower, info.upper, "
                "info.alphabet and info.ploidy. Feature names bind to output_key on the new sample axis in column "
                f"order. Write raw {name}_p with info.representation=pvalue. Drop old observations, annotations, encodings "
                "and units. Log the statistic in feature order. " + _MINIMUM.get(name, ("", ""))[1])
    elif library == "operonsi-statistics" and (
            (version in ("1.1.0", "1.2.0", "1.3.0", "1.4.0") and operator in _EXACT)
            or (version == "1.4.0" and operator in _CONTINGENCY)):
        name = operator.split(".")[1]
        shape = "positive, negative, ties" if name == "sign_test" else "n00, n01, n10, n11"
        pair = (f"每行一个检验，用唯一文本标识对应。要求 info.representation=counts，按列名 {shape} 匹配。"
                "每行非负整数合计不超过 1000。拒绝空值、数值列编码以及冲突的 info.transform、info.method、"
                "info.normal_score、info.lower、info.upper、info.alphabet 和 info.ploidy。"
                "保留样本顺序、标签、样本轴注释及其 info.encoders，移除源特征和其余整表属性。"
                f"输出原始 p 值列 {name}_p 并写入 info.representation=pvalue。计数本身不能证明研究设计。",
                f"Use one unique text ID per test row. Require info.representation=counts and named columns {shape}. "
                "Supply complete nonnegative integers with a row total at most 1000. Rejects encoded counts and "
                "conflicting info.transform, info.method, info.normal_score, info.lower, info.upper, info.alphabet "
                "and info.ploidy. Keeps sample order, labels, sample annotations and their info.encoders. "
                f"Drops old features and other Form properties. Returns raw p-values as {name}_p with "
                "info.representation=pvalue. Counts alone cannot establish the study design.")
        if operator in _CONTINGENCY:
            pair = (pair[0] + "行列边际和必须为正，检验编号不能编码。日志按行列出统计量和四格期望频数，"
                    "列出任一格期望频数小于 5 的检验编号。自由度为 1，稀疏表的渐近 p 值可能不可靠。",
                    pair[1] + " Require positive margins and unencoded test IDs. The log includes the statistic, "
                    "four expected counts in row-major order and IDs with any expected cell below five. "
                    "Use one degree of freedom. Asymptotic p-values may be unreliable for sparse tables.")
    elif library == "operonsi-statistics" and version in ("1.0.0", "1.1.0", "1.2.0", "1.3.0", "1.4.0") and operator in (
            "statistics.bh_adjust", "statistics.by_adjust", "statistics.holm_adjust", "statistics.bonferroni"):
        name = operator.split(".")[1]
        pair = ("每行一个检验，单列 p 值须完整且在 [0, 1] 内。须明确确认原始值。若有 info.representation，"
                "仅接受 pvalue。拒绝 info.transform、info.method、info.normal_score、info.lower、info.upper、"
                "info.alphabet、info.ploidy 和已编码的数值列。保留样本标签、顺序、样本轴注释和注释的 info.encoders。"
                f"舍弃原特征注释和其他整表属性。输出列为 {name}_p，写入 info.transform={name}，"
                "原列名保存在摘要中。仅计算校正值，不判定显著性。",
                "Supply one complete column of confirmed raw p-values in [0, 1] with one test per row. "
                "If present, info.representation must be pvalue. Rejects info.transform, info.method, "
                "info.normal_score, info.lower, info.upper, info.alphabet, info.ploidy and encoded values. "
                "Keeps sample order, labels, sample annotations and their info.encoders. "
                "Drops input feature annotations and other Form-wide properties. "
                f"Writes {name}_p with info.transform={name}. Logs the original column name. "
                "Returns adjusted values without a significance threshold.")
    elif library == "operonsi-matrix" and version in ("1.0.0", "1.1.0", "1.2.0"):
        if version == "1.2.0" and operator == "matrix.read_mtx":
            if binding[1] == "1.3.2":
                return {"zh": "使用唯一标识对齐矩阵与注释，保留额外的特征和样本注释。写入 info.missing_code=null。"
                              "仅按参数设置 info.representation，确认完整计数后写入样本轴 info.total。",
                        "en": "Align unique IDs and preserve extra feature and sample annotations. Set info.missing_code=null. "
                              "Set info.representation only when supplied and info.total only for confirmed complete counts."}
            pair = ("读取未压缩的 Matrix Market 坐标整数通用矩阵，按特征行和样本列解码，未列值为零。"
                    "同时传入无表头的特征 TSV（标识、可选名称与类型）和单列条码 TSV。要求标识和矩阵坐标分别唯一。"
                    "输出样本行、特征列，样本注释 barcode，特征注释可含 feature_name 和 feature_type。"
                    "写入 info.missing_code=null。仅按参数填写 info.representation，留空表示未知。"
                    "只在明确确认完整原始计数时按列求和，写入样本轴 info.total。各轴最多 50000 项，矩阵最多 200000 格。"
                    "单元值与总量上限为 2^53−1，完整计数各样本总量须为正。",
                    "Read uncompressed Matrix Market coordinate integer general with feature rows and sample columns. "
                    "Omitted entries are zero. Supply headerless feature TSV (ID, optional name and type) and a one-column "
                    "barcode TSV. IDs and coordinates must be unique. Returns sample rows and feature columns with "
                    "sample annotation barcode and optional feature_name and feature_type annotations. "
                    "Sets info.missing_code=null. Omitted info.representation is unknown. Only confirmed complete counts "
                    "produce sample-bound info.total from column sums. At most 50000 entries per axis and 200000 cells. "
                    "Values and totals are bounded by 2^53−1. Confirmed totals must be positive.")
        elif version == "1.2.0" and operator == "matrix.to_mtx":
            if binding[1] == "1.3.2":
                return {"zh": "要求 info.missing_code=null 且无缺失，info.representation 为 counts 或 copy_number。"
                              "拒绝含 info.transform、info.method、info.normal_score、info.lower 或 info.upper 的矩阵。"
                              "保留特征注释和所选样本标识，不能用 info.total 作标识。选择 barcode 时一并保留条码附加注释。"
                              "重读时须重新确认计量性质和完整性。",
                        "en": "Require info.missing_code=null, no missing values and info.representation set to counts "
                              "or copy_number. Reject info.transform, info.method, info.normal_score, info.lower or info.upper. "
                              "Keep feature annotations and selected sample IDs. The ID cannot be info.total. Selecting "
                              "barcode also preserves its extra annotations. Reconfirm units and completeness on reread."}
            pair = ("要求 info.representation 为 counts 或 copy_number，数值为不超过 2^53−1 的非负整数且无缺失。"
                    "拒绝 info.transform 或残留的 info.method、info.normal_score、info.lower、info.upper。"
                    "各轴最多 50000 项，矩阵最多 200000 格。写出特征行、样本列的 Matrix Market 整数坐标文件、"
                    "条码 TSV 和特征 TSV。保留选定的唯一样本标识、特征标识及已绑定的 feature_name 和 feature_type。"
                    "不写出 info.total、计量性质或其他注释。重读时须重新确认计量性质与完整性。输入保持不变。",
                    "Requires info.representation counts or copy_number and complete nonnegative integers up to 2^53−1. "
                    "Rejects info.transform and stale info.method, info.normal_score, info.lower or info.upper. "
                    "At most 50000 entries per axis and 200000 cells. Writes Matrix Market integer coordinates with feature "
                    "rows and sample columns, barcode TSV and feature TSV. Keeps the chosen distinct sample IDs, feature "
                    "IDs and bound feature_name and feature_type. Omits info.total, units and all other annotations. "
                    "Confirm units and completeness again on reread. Leaves the input unchanged.")
        elif version in ("1.1.0", "1.2.0") and operator == "matrix.cpm":
            pair = ("要求 info.representation=counts、唯一文本样本标识及绑定在样本轴的 info.total。"
                    "每格乘以一百万再除以完整原始总量，筛选特征后仍用原总量。拒绝缺失、负数、非整数及超出总量的计数。"
                    "总量为不超过 2^53−1 的正整数或其十进制文本。拒绝已有 info.transform 或残留的 "
                    "info.method、info.normal_score、info.lower、info.upper。保留标签、轴注释及其 info.encoders，"
                    "移除数值编码、info.representation、info.alphabet 和 info.ploidy，写入 info.transform=cpm。"
                    "请另行核实计量性质和总量来源，CSV 不保留处理标记。",
                    "Requires info.representation=counts, unique text sample IDs and sample-bound info.total. "
                    "Multiply each cell by one million and divide by the full source total even after feature selection. "
                    "Rejects missing, negative or fractional counts and sums above the total. Totals are positive integers "
                    "up to 2^53−1 or their decimal text. Rejects existing info.transform or stale info.method, "
                    "info.normal_score, info.lower and info.upper. Keeps labels, axis annotations and their info.encoders. "
                    "Drops value encodings, info.representation, info.alphabet and info.ploidy. Sets info.transform=cpm. "
                    "Verify units and total provenance separately. CSV loses the processing state.")
        elif operator == "matrix.select":
            pair = ("输入维度依次为 sample 和 feature。按所选顺序同步筛选标签与轴注释。保持数值和整表属性，移除 info.encoders 中失效的目标。",
                    "Requires sample rows and feature columns. Reorders and subsets labels and axis annotations together. "
                    "Keeps values and Form-wide properties, dropping obsolete targets from info.encoders.")
        elif operator == "matrix.score_difference":
            pair = ("两侧的样本标识和特征名集合须一致。分别核对 info.representation=scaled 或 info.transform=zscore，"
                    "拒绝缺失或冲突的处理标记及残留的 info.method、info.normal_score、info.lower、info.upper。"
                    "任一侧缺失则该格为空。按左侧顺序返回，保留左侧标签、轴注释及其 info.encoders，"
                    "舍弃右侧注释、旧数值编码和其他整表属性。写入 info.transform=score_difference。处理标记不能证明两侧缩放维度相同。",
                    "Requires identical sets of sample IDs and feature names. Checks info.representation=scaled or "
                    "info.transform=zscore on each branch. Rejects missing or conflicting states and stale info.method, "
                    "info.normal_score, info.lower or info.upper. A missing value on either side gives null. Keeps left "
                    "order, labels, axis annotations and their info.encoders. Drops right annotations, value encodings and "
                    "other Form-wide properties. Sets info.transform=score_difference. State markers cannot prove identical scaling axes.")
        else:
            return None
    elif library == "operonsi-spatial" and version in ("1.0.1", "1.0.2", "1.1.0", "1.2.0", "1.3.0"):
        pair = _spatial(version, operator)
    else:
        return None
    if pair:
        if operator not in ("operonsi-seed.read_table", "spatial.read_reference", "table.group", "table.m49_region",
                            "matrix.read_mtx"):
            return {"zh": "输入矩阵使用 info.missing_code=null。" + pair[0],
                    "en": "Input matrices use info.missing_code=null. " + pair[1].strip()}
        return {"zh": pair[0], "en": pair[1].strip()}


# These are the obsolete value properties explicitly cleared by the reviewed
# implementations. Inferring them from the catalog would hide unused entries.
_CLEARED = frozenset(("representation", "transform", "ploidy", "alphabet",
                      "method", "normal_score", "lower", "upper"))


def usage(binding):
    """Reviewed semantic uses for docs/protocol/form-info.md, independent of the table."""
    library, version, name = description_key(binding)
    if description(binding) is None:
        return None
    depends, writes, updates, removes = set(), set(), set(), set()
    if library == "operonsi-seed":
        local = name.removeprefix("operonsi-seed.")
        if local == "read_table":
            # Rejecting column-name collisions is independent of reading a property.
            writes.add("missing_code")
            if version in ("2.4.0", "2.4.1", "2.5.0", "2.6.0"):
                writes.add("representation")
        else:
            depends.add("missing_code")
        if local == "describe" and version in ("2.5.0", "2.6.0"):
            writes.add("missing_code")
        if local == "missing" or local in _UPDATES:
            depends.add("encoders")
            updates.add("encoders")
            removes.add("encoders")
        if local in _UPDATES:
            removes.update(_CLEARED)
            writes.update(field.split("=")[0].removeprefix("info.") for field in _updates(version, local))
            if writes:
                writes.add("missing_code")
    elif library in ("operonsi-partition", "operonsi-classification", "operonsi-influence", "operonsi-diagnostics",
                     "operonsi-calibration", "operonsi-glm", "operonsi-forecast", "operonsi-bivariate"):
        depends.update(_CLEARED | {"missing_code", "encoders"})
        writes.add("missing_code")
        removes.add("encoders")
    elif library == "operonsi-annotation":
        depends.update(_CLEARED | {"missing_code", "encoders", "spot", "row", "col", "x", "y", "total"})
        updates.add("encoders")
        removes.add("encoders")
    elif library == "operonsi-alignment":
        depends.update(_CLEARED | {"missing_code", "encoders"})
        writes.add("missing_code")
        updates.update(("encoders", "representation"))
        removes.update(_CLEARED)
    elif library in ("operonsi-probability", "operonsi-binomial"):
        depends.update(_CLEARED | {"missing_code", "encoders"})
        writes.update(("missing_code", "representation"))
        updates.add("encoders")
        if name in ("probability.fisher_combined", "binomial.interval"):
            removes.add("encoders")
    elif library in ("operonsi-partial", "operonsi-posthoc"):
        depends.update(_CLEARED | {"missing_code", "encoders"})
        writes.update(("missing_code", "representation"))
        removes.add("encoders")
    elif library == "operonsi-similarity":
        depends.update(_CLEARED | {"missing_code", "encoders"})
        writes.update(("missing_code", "representation"))
        updates.add("encoders")
        removes.update((_CLEARED - {"representation"}) | {"encoders"})
    elif library == "operonsi-grayscale":
        depends.update(_CLEARED | {"missing_code", "encoders"})
        writes.update(("missing_code", "transform"))
    elif library in ("operonsi-association", "operonsi-agreement"):
        depends.update(_CLEARED | {"missing_code", "encoders"})
        writes.add("missing_code")
        removes.update(("encoders", "representation"))
    elif library == "operonsi-twosample":
        depends.update(_CLEARED | {"missing_code", "encoders"})
        writes.update(("missing_code", "representation"))
        removes.add("encoders")
    elif library == "operonsi-statistics":
        depends.update(_CLEARED | {"missing_code", "encoders"})
        writes.add("missing_code")
        if name not in _OBSERVATIONS and name not in _NORMALITY:
            updates.add("encoders")
        removes.add("encoders")
        if name in _OBSERVATIONS or name in _NORMALITY or name in _EXACT or name in _CONTINGENCY:
            writes.add("representation")
        else:
            writes.add("transform")
            removes.add("representation")
    elif library == "operonsi-matrix" and name == "matrix.read_mtx":
        writes.update(("missing_code", "representation", "total"))
    elif library == "operonsi-matrix" and name == "matrix.to_mtx":
        depends.update(("missing_code", "representation", "transform", "method", "normal_score", "lower", "upper", "total"))
    elif library == "operonsi-matrix":
        depends.update(("missing_code", "encoders"))
        updates.add("encoders")
        removes.add("encoders")
        if name == "matrix.cpm":
            depends.add("total")
            removes.update(("ploidy", "alphabet"))
        if name in ("matrix.score_difference", "matrix.cpm"):
            depends.update(("representation", "transform", "method", "normal_score", "lower", "upper"))
            writes.add("transform")
            if name == "matrix.score_difference":
                writes.add("missing_code")
            removes.add("representation")
    elif library == "tables":
        if name in ("table.group", "table.m49_region"):
            writes.add("missing_code")
        else:
            depends.add("missing_code")
    elif name == "spatial.read_reference":
        writes.update(("spot", "missing_code", "encoders"))
    elif name in ("spatial.partition", "spatial.agreement"):
        depends.update(("spot", "x", "y"))
        if name == "spatial.partition":
            writes.update(depends | {"missing_code"})
        else:
            depends.add("missing_code")
            if version in ("1.2.0", "1.3.0"):
                depends.add("encoders")
                writes.update(depends)
    else:
        if version in ("1.2.0", "1.3.0") and name == "spatial.neighbors":
            writes.update(("spot", "row", "col", "missing_code"))
        if version in ("1.2.0", "1.3.0") and name == "spatial.smooth":
            depends.add("missing_code")
        depends.update({"total"} if name == "spatial.normalize" else {"spot", "row", "col"})
        if version in ("1.0.2", "1.1.0", "1.2.0", "1.3.0") and name in ("spatial.normalize", "spatial.smooth"):
            depends.add("encoders")
            updates.add("encoders")
            removes.update((_CLEARED - {"transform"}) | {"encoders"})
            writes.add("transform")
            if name == "spatial.normalize":
                depends.update(("representation", "transform"))
                if version in ("1.1.0", "1.2.0", "1.3.0"):
                    parameters = {"method", "normal_score", "lower", "upper"}
                    depends.update(parameters)
                    removes.difference_update(parameters)
            else:
                updates.add("transform")
    return {"depends": depends, "writes": writes, "updates": updates, "removes": removes}
