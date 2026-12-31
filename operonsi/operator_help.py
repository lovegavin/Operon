"""Display descriptions shared by discovery and construction under docs/protocol/capsule.md."""

from . import form_info_help


_TABLE_VERSION = '1.4.2'
_FORM_TABLE_RELEASES = ('1.2.0', '1.3.0', '1.4.0', '1.4.1', _TABLE_VERSION)
_TABLE_RELEASES = ('1.0.2', '1.1.0', *_FORM_TABLE_RELEASES)
_REGION = 'table.m49_region'
_SPATIAL_DESCRIPTIONS = {
    'spatial.read_reference': ('读取空间点位与参考标签，未标注值保留为空。', 'Read spot IDs and reference labels, preserving missing labels.'),
    'spatial.normalize': ('按样本总计数归一化并取对数。', 'Log-normalize counts by full sample totals.'),
    'spatial.neighbors': ('按六角网格构建空间邻接图。', 'Build a six-neighbor spatial graph on a hexagonal grid.'),
    'spatial.smooth': ('按空间邻接图平滑特征，保留中心点。', 'Smooth features over spatial neighbors including self.'),
    'spatial.partition': ('用固定随机种子的 K 均值聚类划分样本。', 'Partition features by seeded k-means clustering.'),
    'spatial.agreement': ('按点位标识对齐分区和参考标签，计算调整兰德指数 ARI。',
                          'Compare assignments by spot ID with reference labels using adjusted Rand index (ARI).'),
}
_LAYOUT_RELEASES = ('2.1.0', '2.2.0', '2.3.0', '2.3.1', '2.3.2', '2.3.3', '2.4.0', '2.4.1', '2.5.0', '2.6.0', '2.7.0', '2.7.1')
_MATRIX_RELEASES = ('2.0.0', '2.0.1', '2.0.2', '2.0.3', *_LAYOUT_RELEASES)
_TABLE_READERS = tuple(('operonsi-seed', v, 'operonsi-seed.read_table') for v in _LAYOUT_RELEASES)
_CSV_WRITERS = {('operonsi-seed', version, 'operonsi-seed.to_csv') for version in _MATRIX_RELEASES}
_READER_HELP = {
    'format': {
        'zh': '确认首行是否为表头。JSON 支持记录数组或按列存放的对象。',
        'en': 'Confirm whether the first row is a header. JSON accepts records or columns.',
        'choices': [
            {'value': 'csv_header', 'zh': 'CSV · 有表头', 'en': 'CSV · With header'},
            {'value': 'csv_no_header', 'zh': 'CSV · 无表头', 'en': 'CSV · No header'},
            {'value': 'tsv_header', 'zh': 'TSV · 有表头', 'en': 'TSV · With header'},
            {'value': 'tsv_no_header', 'zh': 'TSV · 无表头', 'en': 'TSV · No header'},
            {'value': 'json', 'zh': 'JSON', 'en': 'JSON'},
        ],
    },
    'column_names': {
        'zh': '仅用于无表头文件。按原顺序用逗号分隔全部列名，未指定时使用 column_1、column_2 等。',
        'en': 'Only for files without headers. List all names in order, separated by commas. '
              'Omit for column_1, column_2, etc.',
    },
    'columns': {
        'zh': '数值测量列，用逗号分隔。未指定时读取所有非注释列。指定后只保留选中的测量列和注释列。',
        'en': 'Comma-separated numeric measurements. Omit to read all non-annotation columns. '
              'A selection keeps only these measurements and the annotations.',
    },
    'info_columns': {
        'zh': '填写标识、分组和类别列名，例如 id,batch。保留 001 和 1 的区别。',
        'en': 'List identifiers, groups and categories here, e.g. id,batch. Keeps 001 distinct from 1.',
    },
}


_EXACT_READER_HELP = {
    **_READER_HELP,
    'column_names': {
        'zh': _READER_HELP['column_names']['zh'] + '列名中有逗号时用双引号括起，例如 "样本,编号",x。',
        'en': _READER_HELP['column_names']['en'] + ' Quote names containing commas, e.g. "sample,id",x.',
    },
    'columns': {
        'zh': _READER_HELP['columns']['zh'] + '显式选择测量列可精确保留大整数。含逗号的列名用双引号括起。',
        'en': _READER_HELP['columns']['en'] + ' Select measurements explicitly to keep large integers exact. '
              'Quote names containing commas.',
    },
    'info_columns': {
        'zh': _READER_HELP['info_columns']['zh'] + '含逗号的列名用双引号括起。',
        'en': _READER_HELP['info_columns']['en'] + ' Quote names containing commas.',
    },
}
_TRANSFORM_HELP = {
    'dim': {
        'zh': '沿哪个维度计算。对于样本为行、特征为列的矩阵，默认 feature 按行计算。填写 sample 可按列计算。',
        'en': 'Dimension to operate along. For a sample-by-feature matrix, feature (default) works '
              'row by row and sample works column by column.',
    },
    'sample_dim': {'zh': '样本维度名称，默认为 sample。', 'en': 'Sample dimension name, default sample.'},
    'feature_dim': {'zh': '特征维度名称，默认为 feature。也用于 dim 的默认值。',
                    'en': 'Feature dimension name, default feature. Also the default for dim.'},
}
_IMPUTE_HELP = {
    'method': {
        'zh': '若一整列或一整行均缺失，均值和中位数改用全表统计值，并在摘要中列出对应标签。',
        'en': 'For an entirely missing group, mean and median use the full matrix statistic '
              'and report that label in the summary.',
        'choices': [
            {'value': 'median', 'zh': '中位数', 'en': 'Median'},
            {'value': 'mean', 'zh': '均值', 'en': 'Mean'},
            {'value': 'min', 'zh': '全表最小值乘以倍率', 'en': 'Global minimum times scale'},
        ],
    },
    'dim': {'zh': '填写 feature 按特征填补，或 sample 按样本填补。最小值始终取自全表。',
            'en': 'Use feature to fill per feature or sample to fill per sample. The minimum is always global.'},
    'min_scale': {'zh': '仅用于最小值法。填写正数，默认为 1。',
                  'en': 'Positive multiplier for the minimum method, default 1.'},
}
_SAMPLE_ID = {
    'zh': '样本轴上记录唯一非空文本标识的注释列名。读取表格时请用 info_columns 指定该列。',
    'en': 'Sample annotation containing unique nonempty text IDs. When reading a table, include it in info_columns.',
}
_SCORE_STATE = {
    'zh': '预期的标准化状态。比较前请核对计算维度、样本范围及截断设置。',
    'en': 'Expected score state. Check the scaling dimension, sample population and clipping before comparing.',
    'choices': [{'value': 'scaled', 'zh': '总体标准差缩放', 'en': 'Population scaling'},
                {'value': 'zscore', 'zh': '样本标准差缩放', 'en': 'Sample z-score'}],
}
_ADJUSTMENTS = {
    'statistics.bh_adjust': ('使用 Benjamini-Hochberg 法校正一组 p 值，适用于独立或满足相应正相关条件的检验。',
                             'Adjust p-values with Benjamini-Hochberg for independent tests or suitable positive dependence.'),
    'statistics.by_adjust': ('使用 Benjamini-Yekutieli 法校正一组 p 值，允许检验之间有任意依赖关系。',
                             'Adjust p-values with Benjamini-Yekutieli under arbitrary dependence.'),
    'statistics.bonferroni': ('使用 Bonferroni 法校正一组 p 值，控制族错误率。',
                              'Apply the Bonferroni correction for family-wise error control.'),
    'statistics.holm_adjust': ('使用 Holm 逐步法校正一组 p 值，控制族错误率。',
                               'Apply the Holm step-down procedure for family-wise error control.'),
}
_ADJUSTMENT_HELP = {
    'sample_key': {'zh': '样本轴上标识每个检验的唯一文本列，如 test_id。请在读取时将其选为注释列。',
                   'en': 'Sample annotation with a unique text ID per test. Read it as an annotation, e.g. test_id.'},
    'confirm_raw': {'zh': '仅在确认单个数值列为同一检验族的全部原始 p 值后勾选。不可先剔除不显著的检验。',
                    'en': 'Confirm that the single column holds all raw p-values in one family. '
                          'Include nonsignificant tests.'},
}
_CONTINGENCY = {
    'statistics.chi_square': ('对 2×2 独立样本列联表做 Pearson 卡方检验。可选 Yates 连续性校正。',
                              'Pearson chi-square test of independence for 2×2 tables with optional Yates correction.'),
    'statistics.g_test': ('对 2×2 独立样本列联表做似然比 G 检验，使用未校正的卡方近似。',
                          'Likelihood-ratio G test for independent samples in 2×2 tables, using the uncorrected chi-square approximation.'),
}
_EXACT_TESTS = {
    'statistics.fisher_exact': ('对独立样本的 2×2 列联表做 Fisher 精确检验。列顺序由 n00、n01、n10、n11 的名称确定。',
                                'Run Fisher’s exact test on independent samples. Use n00, n01, n10 and n11 for the 2×2 table.'),
    'statistics.mcnemar': ('对同一批对象的配对二元结果做双侧 McNemar 精确检验，使用不一致的 n01 和 n10。',
                           'Run the two-sided exact McNemar test on paired binary outcomes using discordant counts n01 and n10.'),
    'statistics.sign_test': ('对配对差值的正负次数做精确符号检验。positive 为正，negative 为负，ties 为零且不参与检验。',
                             'Run the exact sign test on positive and negative paired differences. Supply ties separately.'),
}
_OBSERVATIONS = {
    'statistics.ttest_one_sample': ('单样本 t 检验。',
                                    'One-sample t-test.'),
    'statistics.ttest_paired': ('配对 t 检验。',
                                'Paired t-test.'),
    'statistics.ttest_independent': ('独立双样本 t 检验，可选等方差或 Welch 方法。',
                                     'Student or Welch independent two-sample t-test.'),
    'statistics.anova': ('等方差独立组单因素方差分析。',
                         'One-way ANOVA for independent groups with equal variances.'),
    'statistics.welch_anova': ('Welch 单因素方差分析，适用于独立组。',
                               'Welch one-way ANOVA for independent groups.'),
    'statistics.levene': ('Levene 方差齐性检验。',
                          'Levene test of equal group variances.'),
    'statistics.bartlett': ('正态独立组 Bartlett 方差齐性检验。',
                            'Bartlett test of equal variances for independent normal groups.'),
    'statistics.var_test': ('两独立正态总体的方差比 F 检验。',
                            'F-test of the ratio of two independent normal population variances.'),
    'statistics.kruskal': ('Kruskal-Wallis 秩检验，校正并列秩并用卡方近似。',
                           'Kruskal-Wallis rank test with tie correction and chi-square approximation.'),
    'statistics.friedman': ('完整区组 Friedman 秩检验，校正并列秩并用卡方近似。',
                            'Friedman rank test for complete blocks with tie correction and chi-square approximation.'),
    'statistics.mann_whitney': ('Mann-Whitney U 检验，使用并列秩校正、正态近似和连续性校正。',
                                'Mann-Whitney U test with tie correction, normal approximation and continuity correction.'),
}
_NORMALITY = {
    'statistics.agostino_test': ("D’Agostino 偏度检验。偏度为零时 Z 为零。",
                                 "D’Agostino skewness test. Zero skewness gives Z = 0."),
    'statistics.anscombe_test': ('Anscombe-Glynn 峰度检验。超出单调变换范围时停止。',
                                 'Anscombe-Glynn kurtosis test. Requires the monotone branch of the transform.'),
    'statistics.normaltest': ('D’Agostino-Pearson 正态性综合检验。K² 合并偏度与峰度的 Z 值平方。偏度为零时该项为零。',
                              'D’Agostino-Pearson normality test. K² sums squared skewness and kurtosis Z scores. '
                              'Zero skewness contributes zero.'),
    'statistics.jarque_bera': ('Jarque-Bera 大样本正态性检验。用偏度和超额峰度计算 JB 统计量。',
                               'Large-sample Jarque-Bera normality test using skewness and excess kurtosis.'),
}
_TEST_SIDE = {
    'choices': [{'value': 'two-sided', 'zh': '双侧', 'en': 'Two-sided'},
                {'value': 'less', 'zh': '较小', 'en': 'Less'},
                {'value': 'greater', 'zh': '较大', 'en': 'Greater'}],
}
_TEST_ID = _ADJUSTMENT_HELP['sample_key']
_PARAMETER_HELP = {
    **{('operonsi-statistics', version, name): _ADJUSTMENT_HELP
       for version in ('1.0.0', '1.1.0') for name in _ADJUSTMENTS},
    ('operonsi-statistics', '1.1.0', 'statistics.fisher_exact'): {
        'sample_key': _TEST_ID,
        'design': {'zh': '仅在确认两组相互独立时填 independent。行列边际和均须为正。',
                   'en': 'Enter independent for two independent groups. All row and column margins must be positive.'},
        'alternative': {**_TEST_SIDE, 'zh': '以优势比 n00×n11 / (n01×n10) 相对于 1 的方向为准。双侧累加概率不高于观测表的各表。',
                        'en': 'Compare the odds ratio n00×n11 / (n01×n10) with 1. Two-sided includes tables no more probable than observed.'},
    },
    ('operonsi-statistics', '1.1.0', 'statistics.mcnemar'): {
        'sample_key': _TEST_ID,
        'design': {'zh': '确认配对后填 paired_binary。列名为 n00、n01、n10、n11，前后两位表示两次观测。至少有一对不一致。',
                   'en': 'Enter paired_binary for paired observations. Use n00, n01, n10 and n11, one digit per observation. At least one pair must disagree.'},
    },
    ('operonsi-statistics', '1.1.0', 'statistics.sign_test'): {
        'sample_key': _TEST_ID,
        'design': {'zh': '确认配对及差值方向后填 paired_signs。须有非零差值。',
                   'en': 'Enter paired_signs after confirming pairing and the order of subtraction. At least one difference must be nonzero.'},
        'alternative': {**_TEST_SIDE, 'zh': '比较非零差值中正号的概率与 0.5。',
                        'en': 'Compare the probability of a positive sign among nonzero differences with 0.5.'},
    },
    ('operonsi-matrix', '1.2.0', 'matrix.read_mtx'): {
        'representation': {
            'zh': '仅依据数据来源确认计量性质。留空表示未知。',
            'en': 'Confirm units from the source. Omit for unknown measurements.',
            'choices': [{'value': 'counts', 'zh': '原始计数', 'en': 'Source counts'},
                        {'value': 'copy_number', 'zh': '拷贝数', 'en': 'Copy number'}],
        },
        'complete_counts': {
            'zh': '仅在所有样本的完整原始计数均包含在矩阵中时勾选。不可用于筛选过的特征子集。',
            'en': 'Select only for complete source counts. Do not select for a filtered feature panel.',
        },
    },
    ('operonsi-matrix', '1.2.0', 'matrix.to_mtx'): {'sample_key': _SAMPLE_ID},
    ('operonsi-matrix', '1.1.0', 'matrix.cpm'): {'sample_key': _SAMPLE_ID},
    ('operonsi-matrix', '1.0.0', 'matrix.select'): {
        'sample_key': _SAMPLE_ID,
        'samples': {'zh': '按顺序填写样本标识 JSON 数组，如 ["001","1"]。留空保留全部。',
                    'en': 'Ordered JSON array of sample IDs, such as ["001","1"]. Omit to keep all samples.'},
        'features': {'zh': '按顺序填写特征名 JSON 数组，如 ["x","y"]。留空保留全部。',
                     'en': 'Ordered JSON array of feature names, such as ["x","y"]. Omit to keep all features.'},
    },
    ('operonsi-matrix', '1.0.0', 'matrix.score_difference'): {
        'sample_key': _SAMPLE_ID, 'left_state': _SCORE_STATE, 'right_state': _SCORE_STATE,
    },
    **dict.fromkeys(_TABLE_READERS, _READER_HELP),
    **{('operonsi-seed', version, 'operonsi-seed.read_table'): _EXACT_READER_HELP
       for version in ('2.3.0', '2.3.1', '2.3.2', '2.3.3')},
    **{('operonsi-seed', version, 'operonsi-seed.' + name): hints
       for version in ('2.2.0', '2.3.0', '2.3.1', '2.3.2', '2.3.3', '2.4.0', '2.4.1', '2.5.0', '2.6.0')
       for name, hints in (('impute', _IMPUTE_HELP), ('min_max_scale', _TRANSFORM_HELP),
                           ('softmax', _TRANSFORM_HELP))},
    **{('operonsi-seed', version, 'operonsi-seed.read_table'): {
        **_EXACT_READER_HELP,
        'representation': {
            'zh': '留空表示未知。仅在已核实所选测量值为原始计数时确认。整数外观和总数列都不能证明这一点。',
            'en': 'Leave unset if unknown. Confirm only when the selected measurements are verified source counts. '
                  'Integer values and a total column alone cannot establish this.',
            'choices': [{'value': 'counts', 'zh': '确认是原始计数', 'en': 'Confirmed source counts'}],
        },
    } for version in ('2.4.0', '2.4.1', '2.5.0', '2.6.0')},
}


_MATRIX_DESCRIPTIONS = {
    'read_table': ('表格读取器。CSV 和 TSV 首行必须是表头。数字标识和分组列须用 info_columns 保留原文。支持 JSON。',
                   'Table reader. CSV and TSV require a header. Set info_columns for identifiers and groups. Also reads JSON.'),
    'to_csv': ('CSV 写出器。将数值 Form 和样本注释写成 CSV。写出的文件可直接预览和下载。',
               'CSV writer. Encode a numeric Form and sample annotations as CSV. The file can be previewed and downloaded.'),
    'describe': ('数据概览：描述形状、缺失值和总体统计量。', 'Describe shape, missing values and global statistics.'),
    'missing': ('按缺失率上限筛选样本或特征。', 'Filter samples or features by maximum missing fraction.'),
    'impute': ('填补缺失值，保留原有观测值。可选均值、中位数或全表最小值。',
               'Impute missing values with the mean, median or global minimum. Preserve observed values.'),
    'min_max_scale': ('最小最大缩放到 0 至 1。缺失值和常量序列置零。',
                      'Min-max scaling to [0, 1]. Set missing values and constant vectors to zero.'),
    'softmax': ('沿指定维度计算 Softmax 概率。缺失值按零参与计算。',
                'Compute softmax probabilities along one dimension. Treat missing inputs as zero.'),
    'scale_features': ('按总体标准差标准化，可限制绝对值。', 'Standardize by population deviation, with optional clipping.'),
    'zscore': ('用样本标准差计算 Z 分数，缺失得分置零。', 'Compute sample z-scores and set missing scores to zero.'),
    'robust_scale': ('用中位数和四分位距进行稳健标准化。', 'Scale by the median and interquartile range.'),
    'winsorize': ('按百分位数对各特征缩尾。', 'Winsorize each feature at selected percentiles.'),
    'rank_transform': ('秩变换，可转换为正态分数。', 'Transform ranks, optionally to normal scores.'),
    'log_transform': ('加伪计数后做对数变换。', 'Apply a logarithm after adding a pseudocount.'),
    'transpose': ('转置矩阵，保留各轴标签与注释。', 'Transpose a matrix, retaining axis labels and annotations.'),
}
_READER_DESCRIPTIONS = {
    ('operonsi-seed', version, 'operonsi-seed.read_table'): (
        '表格读取器。读取 CSV、TSV 或 JSON 为数值 Form。请选择表头格式，用 info_columns 保留标识和分组。',
        'Table reader. Read CSV, TSV or JSON into a numeric Form. Select the header layout and use '
        'info_columns for identifiers and groups.',
    ) if version in _LAYOUT_RELEASES else _MATRIX_DESCRIPTIONS['read_table']
    for version in _MATRIX_RELEASES
}
_DESCRIPTIONS = {
    'table.group': {
        'en': 'Read CSV as a grouped Form with count, sum and mean of nonblank measurements.',
        'zh': '按指定分组列读取 CSV，生成含有效值数量、合计和均值的 Form。',
    },
    'chart.bar': {
        'en': 'Draw an SVG bar chart of the mean for each group.',
        'zh': '将各组均值绘制成 SVG 条形图。',
    },
    'report.summary': {
        'en': 'Write a plain text report of grouped counts, sums and means.',
        'zh': '生成各组计数、合计和均值的纯文本汇总报告。',
    },
    _REGION: {
        'en': 'Read CSV by three-digit UN M49 region code and summarize each region in a Form. '
              'Requires m49-regions.csv in the local asset library. Country codes are unsupported.',
        'zh': '按 CSV 中的联合国 M49 三位地区代码读取分组统计 Form。需要本地资产库中的 '
              'm49-regions.csv，不支持国家代码。',
    },
}


_OBSERVATION_HINTS = {
    'output_key': {'zh': '指定新表保存原特征名的注释列，如 test_id。后续校正用该列识别检验。',
                   'en': 'Choose an annotation for feature names, e.g. test_id. Use this column for p-value adjustment.'},
    'sample_key': {'zh': '指定样本轴上每行唯一的文本标识列。', 'en': 'Sample annotation with a unique text ID per row.'},
    'group_key': {'zh': '分组列须为文本。独立组使用 2 到 100 组，双组检验仅用两组。',
                  'en': 'Text sample annotation for 2 to 100 groups. Two-sample tests require exactly two.'},
    'pair_key': {'zh': '按文本标识匹配同一对象。每组须有且仅有一行。',
                 'en': 'Text block ID. Each block must have exactly one observation in each group.'},
    'first': {'zh': '填写第一组名称。计算第一组减第二组、第一组与第二组的方差比或第一组的 U。',
              'en': 'First group for the difference, variance ratio numerator or U statistic.'},
    'alternative': {**_TEST_SIDE, 'zh': '选择双侧、较小或较大。均值与指定值比较，方差比与 1 比较，秩检验按第一组方向。',
                    'en': 'Compare means with the null value, variance ratios with one, or ranks in the first group.'},
    'popmean': {'zh': '原假设均值，须与所有测量列单位一致。', 'en': 'Null mean in the units of all input columns.'},
    'equal_var': {'zh': '等方差时合并方差，否则用 Welch 检验。', 'en': 'Pool equal variances or use Welch’s test if false.'},
    'center': {'zh': '选择均值或中位数计算组内绝对偏差。', 'en': 'Center for the absolute deviations in each group.',
               'choices': [{'value': 'mean', 'zh': '均值', 'en': 'Mean'}, {'value': 'median', 'zh': '中位数', 'en': 'Median'}]},
}
_OBSERVATION_PARAMETERS = {
    'statistics.ttest_one_sample': ('one_sample', 'popmean alternative'),
    'statistics.ttest_paired': ('paired', 'group_key pair_key first alternative'),
    'statistics.ttest_independent': ('independent', 'group_key first equal_var alternative'),
    'statistics.anova': ('independent', 'group_key'),
    'statistics.welch_anova': ('independent', 'group_key'),
    'statistics.levene': ('independent', 'group_key center'),
    'statistics.bartlett': ('independent', 'group_key'),
    'statistics.var_test': ('independent', 'group_key first alternative'),
    'statistics.kruskal': ('independent', 'group_key'),
    'statistics.friedman': ('paired', 'group_key pair_key'),
    'statistics.mann_whitney': ('independent', 'group_key first alternative'),
}
for _name, (_design, _parameters) in _OBSERVATION_PARAMETERS.items():
    _PARAMETER_HELP['operonsi-statistics', '1.2.0', _name] = {
        'design': {'zh': f'确认定量数据适合本检验，研究设计填写 {_design}。',
                   'en': f'Confirm suitable quantitative measurements and enter {_design} for the study design.'},
        **{key: _OBSERVATION_HINTS[key] for key in ['sample_key', 'output_key', *_parameters.split()]},
    }
for _name in (*_ADJUSTMENTS, *_EXACT_TESTS):
    _PARAMETER_HELP['operonsi-statistics', '1.2.0', _name] = _PARAMETER_HELP['operonsi-statistics', '1.1.0', _name]

for _name in (*_ADJUSTMENTS, *_EXACT_TESTS, *_OBSERVATIONS):
    _PARAMETER_HELP['operonsi-statistics', '1.3.0', _name] = _PARAMETER_HELP['operonsi-statistics', '1.2.0', _name]
for _name in _NORMALITY:
    _PARAMETER_HELP['operonsi-statistics', '1.3.0', _name] = {
        'design': {'zh': '确认一组独立定量观测后填 one_sample。',
                   'en': 'Enter one_sample to confirm independent quantitative observations from one sample.'},
        **{key: _OBSERVATION_HINTS[key] for key in ('sample_key', 'output_key')},
    }
    if _name in ('statistics.agostino_test', 'statistics.anscombe_test'):
        _PARAMETER_HELP['operonsi-statistics', '1.3.0', _name]['alternative'] = {
            **_TEST_SIDE,
            'zh': '与正态分布的偏度或峰度比较。less 取左尾，greater 取右尾，two-sided 检验双侧。',
            'en': 'Compare with normal skewness or kurtosis. Use less for the lower tail, greater for the upper '
                  'tail or two-sided for either direction.',
        }

for _name in (*_ADJUSTMENTS, *_EXACT_TESTS, *_OBSERVATIONS, *_NORMALITY):
    _PARAMETER_HELP['operonsi-statistics', '1.4.0', _name] = _PARAMETER_HELP['operonsi-statistics', '1.3.0', _name]
for _name in _CONTINGENCY:
    _PARAMETER_HELP['operonsi-statistics', '1.4.0', _name] = {
        'sample_key': _TEST_ID,
        'design': {'zh': '确认样本独立后填 independent。列为 n00、n01、n10、n11。期望频数低于 5 时请检查近似条件。',
                   'en': 'Enter independent for independent samples. Use n00, n01, n10 and n11. '
                         'Check the approximation if any expected count is below five.'},
    }
_PARAMETER_HELP['operonsi-statistics', '1.4.0', 'statistics.chi_square']['correction'] = {
    'zh': '勾选后将每格观测频数向期望频数移动至多 0.5。取消勾选计算未校正的 Pearson 统计量。',
    'en': 'Move each observed cell toward its expected count by up to 0.5. Leave unchecked for uncorrected Pearson X².',
}

for _operator in ('matrix.select', 'matrix.score_difference'):
    _PARAMETER_HELP['operonsi-matrix', '1.1.0', _operator] = _PARAMETER_HELP['operonsi-matrix', '1.0.0', _operator]
for _operator in ('matrix.select', 'matrix.score_difference', 'matrix.cpm'):
    _PARAMETER_HELP['operonsi-matrix', '1.2.0', _operator] = _PARAMETER_HELP['operonsi-matrix', '1.1.0', _operator]


_PARTITIONS = {
    'partition.pair_confusion_matrix': ('按左右分区分别统计同组和异组的有序样本对，排除自身。',
                                        'Count ordered pairs of distinct samples by different or same class on each side.'),
    'partition.rand_index': ('计算 Rand 指数，即两侧判断一致的样本对比例。',
                             'Compute the fraction of pairs on which both partitions agree.'),
    'partition.adjusted_rand_index': ('计算随机校正后的 Rand 指数。', 'Compute the chance-adjusted Rand index.'),
    'partition.fowlkes_mallows': ('计算 Fowlkes-Mallows 指数。没有共同同组对时返回零。',
                                  'Compute the Fowlkes-Mallows index. Return zero if no pair is together on both sides.'),
    'partition.mutual_info_score': ('按自然对数计算两个分区之间的互信息。', 'Compute mutual information in nats.'),
    'partition.normalized_mutual_info': ('按两侧熵的算术平均值归一化互信息。',
                                         'Normalize mutual information by the arithmetic mean of both entropies.'),
    'partition.homogeneity_completeness_v_measure': ('以左侧为真值，计算同质性、完整性和等权 V 值。',
                                                     'Use the left side as truth for homogeneity, completeness and V at beta 1.'),
    'partition.variation_of_information': ('以自然对数计算信息变差及其与联合熵的比值。',
                                           'Compute variation of information in nats and its ratio to joint entropy.'),
}
for _name in _PARTITIONS:
    _PARAMETER_HELP['operonsi-partition', '1.0.0', _name] = {
        'sample_key': {'zh': '两侧样本轴上同名的文本标识列，必须唯一且完整对应。',
                       'en': 'Sample annotation with distinct text IDs and the same name and ID set on both sides.'},
    }


_CLASSIFICATION = {
    'classification.roc_curve': ('按分数降序列出所有 ROC 点。首行阈值为空，表示没有样本判为正类。',
                                 'List all ROC points in descending score order. The first null threshold predicts no positives.'),
    'classification.precision_recall_curve': ('按阈值升序列出精确率和召回率。末点没有阈值，平均精确率写入日志。',
                                              'List precision and recall in ascending threshold order. The last point has no '
                                              'threshold. The log includes non-interpolated average precision.'),
    'classification.youden_index': ('计算灵敏度与特异度之和减一。并列取最高阈值，空阈值表示全判负类。',
                                    'Maximize sensitivity plus specificity minus one. Ties select the highest threshold. '
                                    'A null threshold predicts no positives.'),
    'classification.delong_auc': ('用 DeLong 法估计 ROC 曲线下面积的标准误和置信区间，双侧检验面积是否等于 0.5。',
                                  'Estimate ROC area, DeLong standard error and interval. Test an area of 0.5 against a two-sided alternative.'),
    'classification.roc_comparison': ('在相同样本上比较两个 ROC 曲线下面积，计算第一项减第二项的配对 DeLong 区间和双侧检验。',
                                      'Compare ROC areas on the same samples. Report the paired DeLong interval and two-sided '
                                      'test of the first area minus the second.'),
    'classification.classification_metrics': ('计算 ROC 曲线下面积、平均精确率、准确率、F1 和 MCC。预测全为一类时 MCC 记零。',
                                               'Report ROC area, average precision, accuracy, F1 and MCC. MCC is zero for constant predictions.'),
    'classification.decision_curve': ('从 labels 读取真值和正类概率，按阈值比较模型、全选和全不选的净收益。',
                                      'Read truth and positive-class probabilities from labels. Compare net benefits for '
                                      'the model, selecting all and selecting none at each threshold.'),
}
for _name in _CLASSIFICATION:
    _fields = {
        'sample_key': {'zh': '各输入样本轴上同名的唯一文本标识列。用读入算子的 info_columns 选取。',
                       'en': 'Unique text ID annotation on every sample axis. Select it using the reader’s info_columns.'},
        'target_label': {'zh': 'labels 输入中的二分类真值列名。', 'en': 'Binary target column in labels.'},
        'positive_label': {'zh': '正类名称。未编码时填整数字符串，如 1。', 'en': 'Positive class name or integer text such as 1 for unencoded classes.'},
        'score_label': {'zh': '正类分数列名。分数越高越可能为正类。', 'en': 'Score column. Higher scores favor the positive class.'},
    }
    if _name == 'classification.roc_comparison':
        _fields['score_b'] = {'zh': 'scores_b 输入中第二组正类分数的列名。', 'en': 'Second score column in scores_b.'}
    if _name in ('classification.roc_comparison', 'classification.delong_auc'):
        _fields['confidence'] = {
            'zh': '置信水平介于 0 与 1 之间，如 0.95。每类至少两个样本。正态近似区间截于可行范围。标准误为零时 z 和 P 留空。',
            'en': 'Confidence in (0, 1), e.g. 0.95. Use at least two samples per class. Clip the normal interval '
                  'to the feasible range. At zero standard error z and P are null.'}
    if _name == 'classification.classification_metrics':
        _fields['threshold'] = {'zh': '分数大于或等于阈值时判为正类。', 'en': 'Predict positive at or above this threshold.'}
    if _name == 'classification.decision_curve':
        _fields['thresholds'] = {
            'zh': '用逗号分隔至少两个不同的阈值，均大于 0 且小于 1。概率等于阈值时选中。',
            'en': 'At least two distinct comma-separated thresholds in (0, 1). Include probabilities equal to the threshold.'}
    _PARAMETER_HELP['operonsi-classification', '1.0.1', _name] = _fields


_ASSOCIATION = {
    'association.somers_d': ('计算 Somers’ D。按表中顺序比较等级，分母排除自变量并列的观测对。',
                             'Compute Somers’ D using the supplied ordering. Exclude pairs tied on the predictor from the denominator.'),
    'association.kendall_tau_b': ('按行列的现有等级顺序计算 Kendall τ-b，校正两轴的并列等级。',
                                  'Compute Kendall’s tau-b in the given category order, correcting for ties on both axes.'),
    'association.cramer_v': ('根据未校正的 Pearson 卡方统计量和较小的维度计算 Cramér V。',
                             'Compute Cramér’s V from uncorrected Pearson chi-square and the smaller dimension.'),
    'association.tschuprow_t': ('使用行、列自由度的几何平均数计算 Tschuprow T。',
                                'Compute Tschuprow’s T with the geometric mean of the row and column degrees of freedom.'),
    'association.pearson_contingency': ('计算 Pearson 列联系数。可达到的最大值与表格维度有关。',
                                        'Compute Pearson’s contingency coefficient. Its maximum depends on table dimensions.'),
}
for _name in _ASSOCIATION:
    _hints = {'row_key': {'zh': '填写样本轴上保存行类别的注释名。每个类别必须是唯一的非空文本。',
                          'en': 'Name the sample annotation with one unique nonempty text category per row.'}}
    if _name in ('association.somers_d', 'association.kendall_tau_b'):
        _hints['order'] = {'zh': '确认行、列均已按等级排列后填写 as_supplied。不会按标签重排。',
                           'en': 'Enter as_supplied after checking the rank order on both axes. Labels are never sorted.'}
    if _name == 'association.somers_d':
        _hints['dependent'] = {
            'zh': '选择因变量所在轴。另一轴作为自变量。',
            'en': 'Select the response axis. The other axis is the predictor.',
            'choices': [{'value': 'row', 'zh': '行类别', 'en': 'Row category'},
                        {'value': 'column', 'zh': '列类别', 'en': 'Column category'}]}
    _PARAMETER_HELP['operonsi-association', '1.0.0', _name] = _hints


_TWO_SAMPLE = {
    'twosample.ansari_bradley': ('用 Ansari-Bradley 对称秩检验比较两个独立组的尺度，记录第一组的 AB 统计量。',
                                 'Compare scales in two independent groups with symmetric ranks. Log AB for the first group.'),
    'twosample.mood_scale': ('用 Mood 检验比较两个独立组的尺度。并列值共用所占秩位的平均平方秩距。',
                             'Compare scales with Mood’s test. Ties share the average squared rank distance.'),
    'twosample.mood_median_test': ('按合并中位数分割两组观测，使用卡方近似检验。请核对各格期望频数。',
                                   'Split both groups at their pooled median. Check expected counts for the chi-square approximation.'),
    'twosample.yuen_test': ('用 Yuen 检验比较两个独立组的截尾均值。按保留边界缩尾估计方差，允许方差不等。',
                            'Compare trimmed means with Yuen’s test using separate Winsorized variances at retained boundaries.'),
}
for _name in _TWO_SAMPLE:
    _hints = {
        **{key: _OBSERVATION_HINTS[key] for key in ('sample_key', 'output_key', 'group_key')},
        'first': {'zh': '填写两组中第一组的名称，决定比较方向和日志顺序。',
                  'en': 'Name the first of two groups to set the comparison direction and log order.'},
        'design': {'zh': '确认两组相互独立后填 independent。', 'en': 'Enter independent to confirm two independent groups.'},
    }
    if _name == 'twosample.mood_median_test':
        _hints.update(
            ties={'zh': '等于合并中位数的观测归入下组、上组，或忽略。', 'en': 'Assign ties at the pooled median or leave them out.',
                  'choices': [{'value': 'below', 'zh': '归入下组', 'en': 'Below'},
                              {'value': 'above', 'zh': '归入上组', 'en': 'Above'},
                              {'value': 'ignore', 'zh': '忽略', 'en': 'Ignore'}]},
            correction={'zh': '勾选后使用 Yates 连续性校正。', 'en': 'Apply Yates’ continuity correction.'})
    elif _name == 'twosample.yuen_test':
        _hints.update(
            trim={'zh': '每端截去的比例，须大于等于 0 且小于 0.5。人数按组分别向下取整。',
                  'en': 'Proportion removed from each tail, from 0 up to but excluding 0.5. Round counts down per group.'},
            alternative={**_TEST_SIDE, 'zh': '比较第一组与第二组的截尾均值。', 'en': 'Compare the first trimmed mean to the second.'})
    else:
        _hints['alternative'] = {
            **_TEST_SIDE, 'zh': '比较第一组与第二组的尺度。请确认两组位置和分布形状可比。',
            'en': 'Compare the first scale to the second. Check that locations and distribution shapes are comparable.'}
    _PARAMETER_HELP['operonsi-twosample', '1.0.0', _name] = _hints


_INFLUENCE = {
    'influence.cooks_distance': ('计算逐样本 Cook 距离，衡量删去该样本对全部拟合值的影响。',
                                 "Compute Cook's distance to measure how deleting each sample changes the fitted values."),
    'influence.covratio': ('计算删去每个样本后与原拟合的系数协方差行列式之比。',
                           'Divide the coefficient covariance determinant after each deletion by the full-fit value.'),
    'influence.dfbetas': ('计算删去单个样本前后的标准化系数差。首列为截距，其余列按预测变量顺序排列。',
                          'Report standardized coefficient changes after each deletion, intercept first and slopes in input order.'),
    'influence.dffits': ('计算单个样本对其自身拟合值的标准化影响 DFFITS。',
                         'Report each observation’s standardized effect on its own fitted value (DFFITS).'),
    'influence.leverage': ('计算帽子矩阵的对角元，衡量各样本在预测变量空间中的杠杆值。',
                           'Return the diagonal of the hat matrix to measure leverage in predictor space.'),
    'influence.press': ('汇总留一预测残差平方和、均方根误差、样本数和含截距的系数个数。',
                        'Summarize leave-one-out squared prediction error, RMSE, sample count and coefficient count including the intercept.'),
    'influence.standardized_residuals': ('用全部样本估计残差方差，计算内部学生化残差。',
                                        'Compute internally studentized residuals using the full-fit residual variance.'),
    'influence.studentized_residuals': ('逐样本剔除后估计残差方差，计算外部学生化残差。',
                                       'Compute externally studentized residuals using the variance after each deletion.'),
}
for _name in _INFLUENCE:
    _PARAMETER_HELP['operonsi-influence', '1.0.0', _name] = {
        'response': {'zh': '连续响应变量的列名。其余数值列全部作为预测变量，自动添加截距。',
                     'en': 'Continuous response column. Use all other numeric columns as predictors and add an intercept.'},
        'sample_key': {'zh': '样本轴上未编码的唯一文本标识列。用读入算子的 info_columns 指定。',
                       'en': 'Unique unencoded text ID annotation on the sample axis. Select it with the reader’s info_columns.'},
    }


_DIAGNOSTICS = {
    'diagnostics.breusch_godfrey': (
        '用 Breusch–Godfrey 检验残差序列相关性。请先按时间排列样本。剔除缺失行后按保留顺序计算滞后，序列开头补零。',
        'Test residual serial correlation with Breusch–Godfrey. Supply time-ordered rows. Lags use consecutive retained observations after exclusions, with zero padding at the start.'),
    'diagnostics.breusch_pagan': (
        '用 Koenker 版 Breusch–Pagan 检验异方差。将残差平方对全部预测变量回归，输出 LM、F 统计量及各自的 p 值。',
        'Test for heteroskedasticity with the Koenker variant of Breusch–Pagan. Regress squared residuals on all predictors and report LM and F statistics with p-values.'),
    'diagnostics.reset_test': (
        '用 Ramsey RESET 检验回归函数形式。加入拟合值的高次项，以 F 检验评估新增项的联合贡献。',
        'Check functional form with Ramsey RESET. Use an F test for the joint contribution of higher powers of fitted values.'),
    'diagnostics.white_test': (
        '用 White 检验异方差。辅助回归包含预测变量、平方项和两两交互项。重复项会导致秩亏，请先排查二元或冗余列。',
        'Test for heteroskedasticity with White’s test. The auxiliary regression includes predictors, squares and pairwise products. Check for binary or redundant predictors that cause rank deficiency.'),
}
for _name in _DIAGNOSTICS:
    _hints = dict(_PARAMETER_HELP['operonsi-influence', '1.0.0', 'influence.press'])
    if _name == 'diagnostics.breusch_godfrey':
        _hints['lags'] = {'zh': '滞后阶数。输入正整数，须小于剔除缺失行后的残差自由度。',
                          'en': 'Number of lags. Enter a positive integer below the residual degrees of freedom after exclusions.'}
    if _name == 'diagnostics.reset_test':
        _hints['power'] = {'zh': '最高次数。填 2 加入平方项，填 3 同时加入平方和立方项。',
                           'en': 'Highest power. Enter 2 for the square or 3 for both the square and cube.'}
    _PARAMETER_HELP['operonsi-diagnostics', '1.0.0', _name] = _hints


_AGREEMENT = {
    'agreement.cohens_kappa': (
        '计算两名评分者的 Cohen κ。输入配对计数方阵，行类别按名称对齐列类别。加权时以列顺序为等级顺序。输出 κ、总数和类别数。',
        'Compute Cohen’s kappa for two raters. Match row categories to columns by name in a square table of paired counts. '
        'Column order defines the rank order for weighting. Return kappa, total count and category count.'),
    'agreement.fleiss_kappa': (
        '按对象比较多名评分者的一致性。每列是一个类别，每格是该对象获此评级的次数。各行总数必须相等且至少为 2。所有列都计入类别数。',
        'Measure agreement among raters. Enter one subject per row and vote counts per category in columns. '
        'Every row must have the same total of at least two ratings. All columns count as categories.'),
    'agreement.cochran_q': (
        '用 Cochran Q 检验同一批对象在至少三种条件下的阳性比例是否相同。每行一个对象，各列填 0 或 1。须有对象在不同条件下取值不同。输出 Q、自由度和近似 p 值。',
        'Use Cochran’s Q to compare positive rates under at least three conditions. Each row holds paired 0/1 counts '
        'for one subject. At least one row must vary. Report Q, degrees of freedom and the asymptotic p-value.'),
    'agreement.stuart_maxwell_test': (
        '用 Stuart–Maxwell 检验配对分类的边际分布是否相同。输入 2 到 64 个类别的计数方阵，按名称对齐两轴。拒绝奇异协方差。输出卡方统计量、自由度和近似 p 值。',
        'Test marginal homogeneity with Stuart–Maxwell. Match axes by category name in a square table of paired counts '
        'with 2 to 64 categories. Reject singular covariance. Report chi-square, degrees of freedom and the asymptotic p-value.'),
    'agreement.bhapkar_test': (
        '用 Bhapkar 检验配对分类的边际分布是否相同。输入 2 到 64 个类别的计数方阵，按名称对齐两轴。拒绝校正后协方差奇异的表。输出卡方统计量、自由度和近似 p 值。',
        'Test marginal homogeneity with Bhapkar. Match axes by category name in a square table of paired counts '
        'with 2 to 64 categories. Reject singular corrected covariance. Report chi-square, degrees of freedom and the asymptotic p-value.'),
}
for _name in _AGREEMENT:
    _hints = {'row_key': {
        'zh': '填写保存行标识的 sample 轴注释名，例如 sid。每行须有唯一非空文本标识。方阵检验要求这些标识与列名集合相同。',
        'en': 'Name the sample annotation containing unique text row IDs, for example sid. '
              'For paired category tables these IDs must match the set of column names.'}}
    if _name == 'agreement.cohens_kappa':
        _hints['weights'] = {
            'zh': '选择分歧权重。无序类别选不加权。线性和二次权重按列位置之差计算，请先确认等级顺序。',
            'en': 'Choose disagreement weights. Use no weighting for nominal categories. '
                  'Check column order before choosing linear or quadratic distances.',
            'choices': [{'value': 'none', 'zh': '不加权', 'en': 'Unweighted'},
                        {'value': 'linear', 'zh': '线性', 'en': 'Linear'},
                        {'value': 'quadratic', 'zh': '二次', 'en': 'Quadratic'}]}
    if _name == 'agreement.fleiss_kappa':
        _hints['method'] = {
            'zh': '选择机会一致率的计算方法。Fleiss 使用总体类别频率，Randolph 假设各类别等概率。',
            'en': 'Choose how to estimate chance agreement. Fleiss uses pooled category frequencies. '
                  'Randolph assumes equally likely categories.',
            'choices': [{'value': 'fleiss', 'zh': 'Fleiss（总体频率）', 'en': 'Fleiss (pooled)'},
                        {'value': 'randolph', 'zh': 'Randolph（等概率）', 'en': 'Randolph (uniform)'}]}
    _PARAMETER_HELP['operonsi-agreement', '1.0.0', _name] = _hints


_CALIBRATION = {
    'calibration.calibration_curve': (
        '绘制校准曲线所需的分箱表。按预测概率从低到高列出区间、平均预测概率、实际发生比例和样本数。相同概率归入同一箱，省略空箱。',
        'Build a calibration curve table. Each populated bin gives its bounds, mean predicted probability, '
        'observed fraction and sample size. Tied probabilities stay together.'),
    'calibration.calibration_slope': (
        '估计校准截距、斜率及各自的标准误。截距模型将预测对数几率作为偏置项，斜率模型另拟合截距。概率必须严格介于 0 与 1 之间。拒绝常数预测、分离和不收敛的拟合。',
        'Estimate calibration intercept and slope with standard errors. Fit the intercept with predicted log odds '
        'as an offset. Estimate the slope with a separate free intercept. Require probabilities strictly between '
        '0 and 1. Reject constant predictions, separation and failed fits.'),
    'calibration.hosmer_lemeshow': (
        '按概率分位数分组比较实际和预期频数。输出 Hosmer–Lemeshow 统计量、自由度、近似 p 值、非空组数和样本数。'
        '自由度等于非空组数减二。拒绝零期望频数。日志标出期望频数低于 5 的组，此时近似结果需谨慎解读。',
        'Compare observed and expected counts in probability quantile groups. Return the Hosmer–Lemeshow statistic, '
        'degrees of freedom (populated groups minus two), approximate p-value, populated groups and sample size. '
        'Reject zero expected counts. Interpret the approximation with caution for expected counts below five, '
        'flagged by zero-based group index in the log.'),
}
for _name in _CALIBRATION:
    _hints = {
        'sample_key': {'zh': '填写保存唯一文本样本标识的 sample 轴注释名，例如 sid。读取表格时将该列加入 info_columns。',
                       'en': 'Name the sample annotation with unique text IDs, for example sid. Include that column '
                             'in info_columns when reading the table.'},
        'outcome': {'zh': '填写实际结果列名。用 1 表示事件发生，0 表示未发生。',
                    'en': 'Name the observed outcome column. Use 1 for the event and 0 otherwise.'},
        'probability': {'zh': '填写预测概率列名，数值表示同一行事件发生的概率。请使用 0 到 1 的概率值，斜率拟合须排除两个端点。',
                        'en': 'Name the predicted probability column for outcome 1 in the same row. '
                              'Use probabilities between 0 and 1. The slope fit excludes both endpoints.'},
    }
    if _name == 'calibration.calibration_curve':
        _hints['bins'] = {'zh': '填写 2 到 50 之间的整数。返回的行数等于非空箱数。',
                          'en': 'Choose 2 to 50 bins. The table contains one row per populated bin.'}
        _hints['strategy'] = {
            'zh': '选择分箱方式。等宽按概率范围切分，分位数按样本分布切分。边界值归入左侧箱，首箱包含零。',
            'en': 'Choose a binning strategy. Uniform bins have equal width. Quantile bins follow the sample '
                  'distribution. Intervals include their right edge and the first includes zero.',
            'choices': [{'value': 'uniform', 'zh': '等宽', 'en': 'Uniform'},
                        {'value': 'quantile', 'zh': '分位数', 'en': 'Quantile'}]}
    if _name == 'calibration.hosmer_lemeshow':
        _hints['groups'] = {'zh': '填写 3 到 50 之间的分组数，最多等于完整样本对数。相同概率归在一起，合并后至少需要三组有数据。',
                            'en': 'Choose 3 to 50 groups, at most the complete sample size. '
                                  'Ties stay together. At least three populated groups must remain.'}
    _PARAMETER_HELP['operonsi-calibration', '1.0.0', _name] = _hints


_PARAMETER_HELP['operonsi-grayscale', '1.0.0', 'grayscale.otsu_mask'] = {
    'foreground': {
        'zh': '选择前景。亮区取大于阈值的像素，暗区取小于或等于阈值的像素。灰度相同时全部归入背景。',
        'en': 'Select the foreground. Bright selects pixels above the threshold. Dark selects those at or below it. '
              'A constant image is all background.',
        'choices': [{'value': 'bright', 'zh': '亮区', 'en': 'Bright'},
                    {'value': 'dark', 'zh': '暗区', 'en': 'Dark'}],
    }
}


_PARAMETER_HELP['operonsi-similarity', '1.0.0', 'similarity.sample_matrix'] = {
    'metric': {
        'zh': '选择相似度。Pearson 衡量线性相关，Spearman 按并列平均秩计算，余弦比较向量方向。',
        'en': 'Select a similarity measure. Pearson measures linear association, Spearman uses average ranks '
              'for ties, and cosine compares vector directions.',
        'choices': [{'value': 'pearson', 'zh': 'Pearson 相关', 'en': 'Pearson correlation'},
                    {'value': 'spearman', 'zh': 'Spearman 秩相关', 'en': 'Spearman rank correlation'},
                    {'value': 'cosine', 'zh': '余弦相似度', 'en': 'Cosine similarity'}],
    },
    'id_column': {
        'zh': '可选。填入样本注释列名，如 sid。该列须为不重复的非空文本，用作结果行列标识。留空时使用样本轴标签。',
        'en': 'Optional sample annotation such as sid. Its distinct nonempty text values label both output axes. '
              'Leave blank to use the sample axis labels.',
    },
    'min_valid': {
        'zh': '每对样本至少需要多少个共同非缺失特征。默认 3，最小 2，最大为特征总数。',
        'en': 'Minimum number of features observed in both samples. Defaults to 3. '
              'Choose a value from 2 through the feature count.',
    },
}


_PARAMETER_HELP['operonsi-partial', '1.0.0', 'partial.pearson'] = {
    'id_column': {
        'zh': '填入三张表共有的样本标识列名，如 sid。标识须为唯一非空文本。留空时用样本轴标签，自动编号不能识别换行顺序。',
        'en': 'Name the unique text sample ID annotation in all three tables, such as sid. '
              'If blank, use sample axis labels. Automatic row numbers cannot detect a reorder.',
    },
    'pairing': {
        'zh': '默认按特征名配对并按左表顺序输出。仅在两表列顺序相互对应时选择按位置配对。',
        'en': 'Match features by name in left-table order by default. Choose position only for corresponding columns.',
        'choices': [{'value': 'label', 'zh': '按特征名', 'en': 'By feature name'},
                    {'value': 'position', 'zh': '按列位置', 'en': 'By column position'}],
    },
    'samples': {
        'zh': '默认要求三表样本集合相同，允许顺序不同。也可仅保留三表共有的样本。',
        'en': 'Require the same sample IDs in any order by default. Alternatively keep the intersection.',
        'choices': [{'value': 'strict', 'zh': '相同集合', 'en': 'Same IDs'},
                    {'value': 'shared', 'zh': '仅共有样本', 'en': 'Shared IDs only'}],
    },
    'missing': {
        'zh': '默认拒绝匹配样本中的缺失值。可删除任一列缺失的样本，或按匹配前各原表列均值填补。填补会影响推断。',
        'en': 'Reject missing matched values by default. Omit incomplete samples across all columns or fill '
              'from each original column mean before matching. Imputation can bias inference.',
        'choices': [{'value': 'reject', 'zh': '拒绝缺失值', 'en': 'Reject missing values'},
                    {'value': 'complete', 'zh': '仅完整样本', 'en': 'Complete samples only'},
                    {'value': 'mean', 'zh': '原列均值填补', 'en': 'Original column means'}],
    },
    'left_label': {
        'zh': '指定记录左表特征名的输出列名，如 left_id。不能与统计量、右表标签列或保留名称重名。',
        'en': 'Output column for left feature names, e.g. left_id. Avoid statistics, the other ID and reserved names.',
    },
    'right_label': {
        'zh': '指定记录右表特征名的输出列名，如 right_id。不能与统计量、左表标签列或保留名称重名。',
        'en': 'Output column for right feature names, e.g. right_id. Avoid statistics, the other ID and reserved names.',
    },
}


_TEST_ID = {
    'zh': '填写样本轴上标识每项检验的注释列名，如 test_id。每项标识须为未编码、非空且唯一的文本。',
    'en': 'Name the sample annotation containing a distinct, unencoded text ID per test, e.g. test_id.',
}
_FAMILY = {
    'sample_key': _TEST_ID,
    'column': {
        'zh': '多列结果表须填写原始 p 值列名，如 p。只有一列时可留空。偏相关和 Fisher 合并结果都选 p。',
        'en': 'Name the unadjusted p-value column. Omit only for a single column. '
              'Use p after partial correlation or Fisher combination.',
    },
    'confirm_raw': {
        'zh': '仅在确认所选列为同一检验族的原始 p 值时勾选。请勿重复校正。',
        'en': 'Confirm that the selected column contains raw p-values from one test family. Avoid repeated adjustment.',
    },
}
_PARAMETER_HELP['operonsi-probability', '1.0.0', 'probability.correction'] = {
    **_FAMILY,
    'method': {
        'zh': 'BH 和 BY 控制错误发现率。BH 适用于独立或满足正相关条件的检验，BY 允许任意依赖。Holm 和 Bonferroni 控制族错误率。',
        'en': 'BH and BY target the false discovery rate. BH assumes independence or suitable positive dependence. '
              'BY allows arbitrary dependence. Holm and Bonferroni target family-wise error.',
        'choices': [{'value': name, 'zh': title, 'en': title} for name, title in (
            ('bh', 'Benjamini–Hochberg'), ('by', 'Benjamini–Yekutieli'),
            ('holm', 'Holm'), ('bonferroni', 'Bonferroni'))],
    },
    'alpha': {
        'zh': '显著性阈值须在 0 与 1 之间，默认 0.05。校正值严格小于阈值时才标记为 1。',
        'en': 'Choose a threshold strictly between 0 and 1. Default 0.05. Only values strictly below it receive 1.',
    },
    'missing': {
        'zh': '默认拒绝缺失。若有依据排除缺失项，可选择仅校正观测值。排除项的校正值和显著性均留空。',
        'en': 'Reject missing values by default. If exclusion is justified, adjust observed tests only. '
              'Both added fields stay blank for excluded rows.',
        'choices': [{'value': 'reject', 'zh': '拒绝缺失', 'en': 'Reject missing values'},
                    {'value': 'omit', 'zh': '仅校正观测值', 'en': 'Adjust observed tests only'}],
    },
}
_PARAMETER_HELP['operonsi-probability', '1.0.0', 'probability.storey_qvalue'] = {
    **_FAMILY,
    'lambda': {
        'zh': '固定阈值，默认 0.5，须满足 0 ≤ λ < 1。用 p ≥ λ 的比例除以 1 − λ 估计零假设占比，上限为 1。',
        'en': 'Fixed threshold with 0 ≤ λ < 1. Default 0.5. Estimate the null fraction from the share '
              'with p ≥ λ divided by 1 − λ, capped at 1.',
    },
}
_PARAMETER_HELP['operonsi-probability', '1.0.0', 'probability.fisher_combined'] = {
    'sample_key': _TEST_ID,
    'columns': {
        'zh': '输入至少两个不同的 p 值列名，用英文逗号分隔，如 p1,p2。列名中含逗号时用双引号括起。',
        'en': 'List at least two distinct p-value columns, e.g. p1,p2. Double-quote names containing commas.',
    },
    'confirm_independent': {
        'zh': '仅在确认同一行内各检验相互独立，且原始 p 值在零假设下服从连续均匀分布时勾选。',
        'en': 'Confirm independent tests within each row with continuous uniform raw p-values under the null.',
    },
}


_POSTHOC = {
    'sample_key': {
        'zh': '在读表时将样本和分组两列设为注释，如 sid,arm。在此填写唯一文本样本标识列名 sid。',
        'en': 'Read both ID and group as annotations, e.g. sid,arm. Enter the unique text ID column here, e.g. sid.',
    },
    'group_key': {
        'zh': '填写同一张表中的文本分组列名，如 arm。每组至少两个独立样本。',
        'en': 'Name the text group column in the same table, e.g. arm. Each group needs at least two observations.',
    },
    'group_order': {
        'zh': '依次列出全部组名，如 A,B,C。将按 A 对 B、A 对 C、B 对 C 比较，方向为前组减后组。含逗号的组名用双引号括起。',
        'en': 'List all groups in order. A,B,C compares A to B, A to C, then B to C. '
              'Use first minus second. Double-quote names containing commas.',
    },
    'confirm_independent': {
        'zh': '仅在确认各观测相互独立时勾选。配对样本或重复测量不适用。',
        'en': 'Confirm independent observations. Exclude paired samples and repeated measurements.',
    },
    'alternative': {
        'zh': '按事先指定的方向检验平均秩差。单侧检验随组序改变方向。',
        'en': 'Choose a prespecified direction for the difference in mean ranks. One-sided tests depend on order.',
        'choices': [
            {'value': 'two-sided', 'zh': '双侧', 'en': 'Two-sided'},
            {'value': 'less', 'zh': '前组更小', 'en': 'First lower'},
            {'value': 'greater', 'zh': '前组更大', 'en': 'First higher'},
        ],
    },
    'adjustment': {
        'zh': '每个特征的全部组对为一个检验族。Holm 或 Bonferroni 控制族错误率。选不校正时 adjusted_p 与 p 相同。',
        'en': 'Adjust all pairs within each feature. Holm and Bonferroni target family-wise error. '
              'With no adjustment, adjusted_p equals p.',
        'choices': [
            {'value': 'holm', 'zh': 'Holm', 'en': 'Holm'},
            {'value': 'bonferroni', 'zh': 'Bonferroni', 'en': 'Bonferroni'},
            {'value': 'none', 'zh': '不校正', 'en': 'No adjustment'},
        ],
    },
    'output_labels': {
        'zh': '给输出中的特征名、前组、后组三列命名，如 variable,first,second。请用三个不同且未保留的名称。',
        'en': 'Name the feature, first group and second group columns, e.g. variable,first,second. '
              'Use three distinct non-reserved names.',
    },
}
for _method in ('conover', 'dunn'):
    _PARAMETER_HELP['operonsi-posthoc', '1.0.0', 'posthoc.' + _method] = _POSTHOC


_PARAMETER_HELP['operonsi-binomial', '1.0.0', 'binomial.interval'] = {
    'sample_key': {
        'zh': '读表时将标识列设为注释，如 sid。这里填写该列名。每行用唯一的非空文本标识。',
        'en': 'Read the ID column as an annotation, e.g. sid. Enter its name here. Use a unique text ID per row.',
    },
    'successes': {
        'zh': '选择成功次数列，如 hits。填写不超过试验次数的非负整数。两列都不能有缺失值。',
        'en': 'Name the success count column, e.g. hits. Use integers from zero to the trial count. '
              'Both selected columns must be complete.',
    },
    'trials': {
        'zh': '选择总试验次数列，如 attempts。每行可取 1 至 1,000,000。读表时把数据表示设为 counts。',
        'en': 'Name a separate trial count column, e.g. attempts. Use 1 to 1,000,000 trials per row. '
              'Set representation to counts in the reader.',
    },
    'confirm_binomial': {
        'zh': '请确认每行包含固定次数的独立二元试验，且该行每次试验的成功概率相同。',
        'en': 'Confirm a fixed number of independent binary trials with a common success probability within each row.',
    },
    'method': {
        'zh': '每行计算双侧区间。Wilson 用得分法，Clopper–Pearson 用精确法，Agresti–Coull 用调整后的计数。'
              'Jeffreys 给出等尾后验区间。Wald 在全成功或全失败时会退化为一个点。',
        'en': 'Choose a two-sided interval. Wilson uses a score test, Clopper–Pearson is exact and '
              'Agresti–Coull adjusts counts. Jeffreys gives an equal-tail posterior interval. '
              'Wald collapses to a point at zero or all successes.',
        'choices': [
            {'value': 'wilson', 'zh': 'Wilson 得分区间', 'en': 'Wilson score'},
            {'value': 'clopper_pearson', 'zh': 'Clopper–Pearson 精确区间', 'en': 'Clopper–Pearson exact'},
            {'value': 'agresti_coull', 'zh': 'Agresti–Coull 调整区间', 'en': 'Agresti–Coull adjusted'},
            {'value': 'jeffreys', 'zh': 'Jeffreys 后验区间', 'en': 'Jeffreys posterior'},
            {'value': 'wald', 'zh': 'Wald 正态近似', 'en': 'Wald normal approximation'},
        ],
    },
    'confidence': {
        'zh': '输入大于 0 且小于 1 的水平，如 0.95 表示 95%。两尾均分剩余概率。过小而无法与 0 区分的水平会被拒绝。',
        'en': 'Use a level between 0 and 1, e.g. 0.95 for 95%. Divide the remaining probability equally '
              'between tails. Reject levels for which 1 minus the level rounds to 1.',
    },
}


_PARAMETER_HELP['operonsi-alignment', '1.0.0', 'alignment.join'] = {
    'left_key': {
        'zh': '左表的编号列名，如 sid。读表时把它选为文本注释。每行编号都要唯一且非空，输出按左表行序排列。',
        'en': 'Enter the left ID column, e.g. sid. Read it as a text annotation with unique, nonempty IDs. '
              'The result follows left row order.',
    },
    'right_key': {
        'zh': '右表的编号列名，可以和左表不同。也要选为文本注释。原文精确匹配，001 和 1 是不同编号，空格也保留。',
        'en': 'Enter the right ID column. It may have a different name. Read it as a text annotation too. '
              'Matching preserves spaces and distinguishes 001 from 1.',
    },
    'how': {
        'zh': '编号应当一一对应时，选“编号集合一致”。只看两表共有编号时，选“仅保留共有行”。'
              '保留左表全部行时，右表未匹配的值留空。日志列出匹配数和两侧各自多出的行数。',
        'en': 'Require identical ID sets for complete pairing. Choose common rows to keep matches only. '
              'Keep all left rows to leave unmatched right values blank. The log counts matches and IDs unique to each side.',
        'choices': [
            {'value': 'exact', 'zh': '编号集合一致', 'en': 'Require identical ID sets'},
            {'value': 'inner', 'zh': '仅保留共有行', 'en': 'Keep common rows only'},
            {'value': 'left', 'zh': '保留左表全部行', 'en': 'Keep all left rows'},
        ],
    },
    'prefix': {
        'zh': '可选。两表有同名数值列时，输入 R. 可将右表的 score 改为 R.score。前缀应用到右表的所有数值列，注释列名保持原样。',
        'en': 'Optional. If both tables have a score column, enter R. to rename the right one R.score. '
              'This prefix applies to all right measurements. Annotation names stay unchanged.',
    },
}


_PARAMETER_HELP['operonsi-annotation', '1.0.0', 'annotation.expand'] = {
    'axis': {
        'zh': '读表时选作文本注释的列属于样本轴。拆分样本会重复行，拆分特征会重复列。转置后仍按轴名选择。',
        'en': 'Text annotations from the table reader belong to samples. Split samples to repeat rows or '
              'features to repeat columns. Use the same axis name after transposing.',
        'choices': [
            {'value': 'sample', 'zh': '样本', 'en': 'Samples'},
            {'value': 'feature', 'zh': '特征', 'en': 'Features'},
        ],
    },
    'field': {
        'zh': '填写未编码的文本注释列名，如 tags。每个拆分项留在原列。建议另选 sid 等编号列作为注释，便于在 CSV 中追溯来源。',
        'en': 'Enter an unencoded text annotation such as tags. Each item stays in that column. '
              'Include a separate ID annotation such as sid to track the source in CSV.',
    },
    'separator': {
        'zh': '填写非空分隔符，如 | 或两个连续的竖线 ||。按原文拆分，保留顺序、重复值、空格和前导零。'
              '字段内部的引号不会阻止拆分。',
        'en': 'Enter a literal separator such as | or two bars ||. Order, duplicates, spaces and leading zeros '
              'are preserved. Quotes inside the field do not escape the separator.',
    },
    'empty': {
        'zh': '例如 A||B 按 | 拆分，保留空项得到三项，跳过空项得到两项。跳过时也会去掉缺失值。只含空格的项始终保留。',
        'en': 'Splitting A||B on | gives three items if you keep empty items and two if you drop them. '
              'Dropping also skips nulls. Items containing only spaces always remain.',
        'choices': [
            {'value': 'keep', 'zh': '保留空项', 'en': 'Keep empty items'},
            {'value': 'drop', 'zh': '跳过空项', 'en': 'Drop empty items'},
        ],
    },
}


_GLM = {
    'glm.poisson': (
        '泊松回归。对独立、等暴露量的计数拟合对数均值。假设方差等于均值，离散参数固定为 1。',
        'Poisson regression for independent counts with equal exposure. Model the log mean with variance equal '
        'to the mean and dispersion fixed at 1.'),
    'glm.negative_binomial': (
        '负二项回归。用于独立、等暴露量且过度离散的计数。按 NB2 极大似然估计系数和离散参数 α，方差为 μ + αμ²。'
        '要求 1/α 严格介于 1e-7 和 1e6 之间，使用联合观测信息矩阵计算标准误。',
        'Negative binomial regression for independent overdispersed counts with equal exposure. Fit the log mean '
        'and dispersion alpha by NB2 maximum likelihood. Variance is mu + alpha times mu squared. Require '
        '1/alpha strictly between 1e-7 and 1e6. Standard errors use joint observed information.'),
    'glm.gamma': (
        '伽马回归。为独立的严格正值拟合对数均值。假设方差与均值的平方成正比，按 Pearson 残差估计离散参数。',
        'Gamma regression for independent positive values. Model the log mean with variance proportional to the '
        'squared mean. Estimate dispersion from Pearson residuals.'),
    'glm.inverse_gaussian': (
        '逆高斯回归。为独立的严格正值拟合对数均值。假设方差与均值的立方成正比，按 Pearson 残差估计离散参数。',
        'Inverse Gaussian regression for independent positive values. Model the log mean with variance '
        'proportional to the cubed mean. Estimate dispersion from Pearson residuals.'),
}
for _name in _GLM:
    _counts = _name in ('glm.poisson', 'glm.negative_binomial')
    _PARAMETER_HELP['operonsi-glm', '1.0.0', _name] = {
        'sample_key': {
            'zh': '用读表的 info_columns 把 sid 等唯一编号列选为文本注释，在这里填列名。日志列出保留和剔除的编号。',
            'en': 'Use info_columns in the reader to keep unique IDs such as sid as text. Enter that column name. '
                  'The log lists included and excluded IDs.',
        },
        'response': {
            'zh': ('填写原始非负整数计数列名，值须小于 2^53。' if _counts else '填写严格正值的响应列名。')
                  + '其他数值列都作预测变量。读表时仅选择建模需要的列。',
            'en': ('Name a raw nonnegative integer count column below 2^53. ' if _counts else
                   'Name a strictly positive response column. ')
                  + 'All other numeric columns are predictors. Select only the model columns when reading.',
        },
        'categorical': {
            'zh': '可选。指定一个整数分类列，完整行中最小的编码作参照。留空时所有预测变量均按连续数值处理。',
            'en': 'Optional integer factor column. The lowest code among complete rows is the reference. '
                  'Leave blank to treat all predictors as continuous.',
        },
        'confidence': {
            'zh': 'Wald 置信水平，填 0 到 1 之间的小数，默认 0.95。区间两端使用系数的原始尺度。',
            'en': 'Wald confidence level strictly between 0 and 1. The default is 0.95. Limits are on the coefficient scale.',
        },
        'max_iter': {
            'zh': '正整数，默认 200。未收敛时停止，不输出系数表。请检查共线性、稀疏分组和模型假设。',
            'en': 'Positive iteration limit. The default is 200. An unconverged fit stops before writing coefficients. '
                  'Check collinearity, sparse groups and model assumptions.',
        },
        'output_key': {
            'zh': '填写结果中存放回归项名称的注释列名，如 term。导出 CSV 时会同时保存此列。',
            'en': 'Name the output annotation for term labels, for example term. The CSV writer includes this column.',
        },
    }


_BIVARIATE = {
    'bivariate.pearson_r': ('计算 Pearson 线性相关系数。', 'Compute Pearson linear correlation.'),
    'bivariate.spearman_rho': ('对两列分别取平均秩，计算 Spearman 秩相关系数。',
                               'Compute Spearman correlation using average ranks for ties.'),
    'bivariate.kendall': ('计算校正并列的 Kendall τ-b，最多 512 对完整观测。',
                          'Compute tie-adjusted Kendall tau-b for at most 512 complete pairs.'),
    'bivariate.ols': ('以 x 预测 y，返回含截距的一元最小二乘斜率和截距。',
                      'Return the least-squares slope and intercept for y on x.'),
    'bivariate.theil_sen': ('取不同 x 的两点斜率中位数，截距为 y 中位数减去斜率乘 x 中位数。最多 512 对完整观测。',
                            'Use the median slope over pairs with distinct x and the separate intercept '
                            'median(y) minus slope times median(x). At most 512 complete pairs.'),
    'bivariate.siegel': ('对每个点取不同 x 的两点斜率中位数，再取中位数。截距取残差中位数。最多 512 对完整观测。',
                         'Take the median of per-point median slopes, excluding ties in x. The intercept is '
                         'the median of y minus slope times x. At most 512 complete pairs.'),
}
for _name in _BIVARIATE:
    _PARAMETER_HELP['operonsi-bivariate', '1.0.0', _name] = {
        'sample_key': {'zh': '样本轴上的唯一文本编号列。', 'en': 'Unique text ID annotation on the sample axis.'},
        'x_column': {'zh': '第一列测量值，拟合时用作自变量。', 'en': 'First measurement, the predictor in a fit.'},
        'y_column': {'zh': '第二列测量值，拟合时用作响应。', 'en': 'Second measurement, the response in a fit.'},
        'missing': {'zh': '缺失时停止或按对剔除。', 'en': 'Reject missing pairs or omit them.',
                    'choices': [{'value': 'reject', 'zh': '停止', 'en': 'Reject'},
                                {'value': 'omit', 'zh': '按对剔除', 'en': 'Omit pair'}]},
    }


_FORECAST = {
    'forecast.interval': (
        '分割共形预测区间。用独立校准行的绝对残差确定半宽。输出上下限、宽度及是否覆盖真值。'
        '预测模型须在校准前固定，校准行与预测行须可交换。',
        'Split conformal intervals. Use absolute calibration residuals for the half-width. Read the bounds, '
        'width and coverage indicator per test row. Fix the model before calibration and use exchangeable rows.'),
    'forecast.binary_set': (
        '二分类共形预测集。用真实类别的 1 减概率作为校准分数。include_0、include_1 分别表示是否纳入该类，'
        '可同时为 0 或 1。预测模型须在校准前固定，校准行与预测行须可交换。',
        'Binary conformal sets. Calibrate on one minus the probability of the true class. include_0 and include_1 '
        'show membership, including empty and two-class sets. Fix the model before calibration and use exchangeable rows.'),
    'forecast.local_level': (
        '局部水平卡尔曼滤波。先按等时间间隔排序。假设状态按随机游走变化，两类噪声独立。'
        '每行先预测再更新。缺测时只预测，增益为 0，观测和新息留空。输出滤波均值与方差。',
        'Local level Kalman filter. Order equally spaced observations before reading. Assume a random walk and '
        'independent noises. Predict before each update. Missing observations skip the update with zero gain and '
        'blank observation and innovation. Read the filtered mean and variance per row.'),
    'forecast.changepoints': (
        '均值变点检测。按行序最小化段内平方误差之和与变点惩罚之和。并列时优先分段少、最后一处分界较早的解。'
        '输出从 0 开始、含起点不含终点的区间、长度、均值和总体标准差。日志保留各段全部编号。',
        'Detect changes in mean in row order. Minimize within-segment squared error plus a penalty per change. '
        'Break ties by fewer segments then earlier last cuts. Report zero-based start, exclusive end, length, '
        'mean and population standard deviation. The log lists all IDs in each segment.'),
    'forecast.viterbi': (
        '离散隐马尔可夫模型的维特比解码。把观测、转移矩阵、发射矩阵分别接到 form、transition、emission。'
        '矩阵行按状态编号对齐。转移列名为状态编号，列序决定从 0 起的状态码。发射列名为 0、1 等连续符号。'
        '概率行和须在 1±1e-12 内。初态均匀，平局从末端起优先较小状态码。日志提供状态码表和路径对数概率。',
        'Decode a categorical hidden Markov model. Connect observations to form and matrices to transition and '
        'emission. Align rows by state ID. Name transition columns by state ID in code order starting at zero. '
        'Name emission columns 0, 1 and so on. Each row must sum to one within 1e-12. Use a uniform prior. '
        'Prefer lower codes on ties, starting at the end. The log gives the state lookup and log path probability.'),
}
_FORECAST_FIELDS = {
    'sample_key': ('读表时在 info_columns 选取唯一文本编号列，如 sid。在这里填写同一列名，各输入均须有此列。',
                   'Select unique text IDs such as sid in the reader’s info_columns. Enter that column name here '
                   'and use it on every input.'),
    'response': ('真值列。校准行必须填写。预测行可留空，此时 covered 也留空。二分类仅用 0 或 1。',
                 'True outcome column. Required for calibration. A missing test outcome leaves covered blank. '
                 'Use 0 or 1 for binary outcomes.'),
    'phase': ('分组列。用 0 标记至少两行独立校准数据，用 1 标记需要预测的行。',
              'Split column. Use 0 for at least two independent calibration rows and 1 for test rows.'),
    'alpha': ('误覆盖率，介于 0 和 1。按 ceil((n+1)(1−α)) 取第几小的分数，边界计入。'
              '例如 α=0.1 至少需要 9 行校准数据，否则停止。',
              'Miscoverage between 0 and 1. Use ascending rank ceil((n+1)(1−α)) and include ties. '
              'For example, alpha 0.1 requires at least 9 calibration rows for a finite cutoff.'),
    'value': ('数值列名。按输入行顺序处理，请先排列好观测顺序。', 'Numeric column name. Order rows before reading.'),
    'min_size': ('每段最少观测数，填正整数。完整序列须足以分两段。长序列在最坏情况下耗时随长度平方增长。',
                 'Positive minimum segment length. Supply a complete series long enough for two segments. '
                 'Worst-case time is quadratic in series length.'),
    'penalty': ('每增加一个变点的正惩罚，单位是观测值单位的平方。较大值倾向于更少的分段。',
                'Positive penalty per change, in squared measurement units. Larger values favor fewer segments.'),
    'symbol': ('观测表中的符号列名。每行须有从 0 起的整数，对应发射矩阵列名。',
               'Observation column of zero-based integer symbols matching the emission column names.'),
    'process_variance': ('每步状态增量的方差，须大于 0。', 'Positive variance of the state increment per step.'),
    'observation_variance': ('测量误差的方差，须大于 0。', 'Positive measurement error variance.'),
    'initial_mean': ('可选。默认用首个观测值初始化，首行也参与更新。首行缺测时必须指定。',
                     'Defaults to the first observation, which also enters the first update. '
                     'Required when the first observation is missing.'),
    'initial_variance': ('首次预测前的正方差，默认 1。首次预测时再加过程方差。',
                         'Positive prior variance, default 1. Add process variance at the first prediction.'),
}
for _name, _fields in {
    'forecast.interval': 'response phase alpha',
    'forecast.binary_set': 'response phase alpha',
    'forecast.local_level': 'value process_variance observation_variance initial_mean initial_variance',
    'forecast.changepoints': 'value min_size penalty',
    'forecast.viterbi': 'symbol',
}.items():
    _hints = {k: dict(zip(('zh', 'en'), _FORECAST_FIELDS[k], strict=True)) for k in ['sample_key', *_fields.split()]}
    if _name == 'forecast.interval':
        _hints['prediction'] = {'zh': '完整的点预测列名。', 'en': 'Column of complete point predictions.'}
    if _name == 'forecast.binary_set':
        _hints['prediction'] = {'zh': '类别 1 的预测概率列名，所有值须在 [0, 1] 内。',
                                'en': 'Column of class 1 probabilities, all in [0, 1].'}
    _PARAMETER_HELP['operonsi-forecast', '1.0.0', _name] = _hints


def reviewed(key):
    """Call only for a verified declaration and source."""
    # The runtime-only releases retain the reviewed usage and Form annotations.
    binding = key
    key = form_info_help.description_key(key)
    library, version, name = key
    if library == 'tables' and version in _TABLE_RELEASES:
        description = _DESCRIPTIONS.get(name)
    else:
        labels = None
        if key in _READER_DESCRIPTIONS:
            labels = _READER_DESCRIPTIONS[key]
        elif library == 'operonsi-partition' and version == '1.0.0':
            labels = _PARTITIONS.get(name)
        elif library == 'operonsi-classification' and version == '1.0.1':
            labels = _CLASSIFICATION.get(name)
        elif library == 'operonsi-association' and version == '1.0.0':
            labels = _ASSOCIATION.get(name)
        elif library == 'operonsi-twosample' and version == '1.0.0':
            labels = _TWO_SAMPLE.get(name)
        elif library == 'operonsi-diagnostics' and version == '1.0.0':
            labels = _DIAGNOSTICS.get(name)
        elif library == 'operonsi-bivariate' and version == '1.0.0':
            labels = _BIVARIATE.get(name)
        elif library == 'operonsi-forecast' and version == '1.0.0':
            labels = _FORECAST.get(name)
        elif library == 'operonsi-glm' and version == '1.0.0':
            labels = _GLM.get(name)
        elif key == ('operonsi-annotation', '1.0.0', 'annotation.expand'):
            labels = ('拆分多值注释。读表时将编号和多值列选为文本注释。例如将红|蓝拆成两行，原始测量值随行重复。'
                      '请勿将重复行当作独立观测。日志可查每项的来源位置。',
                      'Split a multi-value annotation. Read IDs and lists as text annotations. '
                      'For example, split red|blue into two rows with the same measurements. '
                      'Repeated rows are not independent observations. The log records the source positions.')
        elif key == ('operonsi-alignment', '1.0.0', 'alignment.join'):
            labels = ('按编号连接两张表。把两次读表的结果分别接到 left 和 right，将两边的编号列都选为文本注释。'
                      '保留左表行序，把右表数值列接在后面。重复或空白编号会中止连接。',
                      'Join tables by sample ID. Connect a reader to each of left and right. '
                      'Select both ID columns as text annotations. Append the right measurements in left row order. '
                      'Duplicate or blank IDs stop the join.')
        elif library == 'operonsi-binomial' and version == '1.0.0':
            labels = {
                'binomial.interval': (
                    '二项比例区间。按行输入成功次数和试验次数，输出比例 p_hat、下限 ci_low 和上限 ci_high。'
                    '每行单独计算，不控制多行同时覆盖率。Jeffreys 保留原始后验端点。',
                    'Binomial proportion intervals from success and trial counts. Read p_hat, ci_low and ci_high '
                    'per row. No simultaneous coverage adjustment. Jeffreys keeps the original posterior endpoints.'),
            }.get(name)
        elif library == 'operonsi-posthoc' and version == '1.0.0':
            labels = {
                'posthoc.conover': (
                    'Conover 组间秩比较。按特征合并排名，并列取平均秩。用组内秩变异计算有符号 t 值，'
                    '自由度为样本数减组数。组内无变异时停止。请先检查总体检验结果和事后比较的适用性。',
                    'Conover comparisons on pooled midranks per feature. Use within-group variation for signed t '
                    'with sample count minus group count degrees of freedom. Reject zero residual variance. '
                    'Check the omnibus test and the suitability of post hoc comparisons first.'),
                'posthoc.dunn': (
                    'Dunn 组间秩比较。按特征合并排名，并列取平均秩。用校正并列后的总体秩样本方差计算有符号 z 值，'
                    '按正态近似计算概率。全列相同时停止。小样本或大量并列时近似可能不可靠。',
                    'Dunn comparisons on pooled midranks per feature. Use the tie-corrected rank variance for '
                    'signed z and a normal approximation. Reject constant columns. Small samples or many ties '
                    'can make this approximation unreliable.'),
            }.get(name)
        elif library == 'operonsi-probability' and version == '1.0.0':
            labels = {
                'probability.correction': (
                    '多重检验校正。保留原统计量，追加校正值 adjusted_p 和显著性标记 significant。'
                    '按原行顺序输出，日志记录纳入、排除和显著的检验数。',
                    'Adjust a family of tests. Keep the original statistics and append adjusted_p and significant '
                    'in input order. Log included, omitted and significant test counts.'),
                'probability.storey_qvalue': (
                    'Storey q 值。用固定阈值估计零假设占比，逐行追加 qvalue。要求完整检验族。'
                    '若没有 p 值达到阈值，停止估计。小样本的占比估计可能不稳定。',
                    'Append Storey qvalue using a fixed threshold to estimate the null fraction. Require a complete '
                    'family. Stop if no p-value reaches the threshold. Small samples may give unstable estimates.'),
                'probability.fisher_combined': (
                    'Fisher 概率合并。对每行计算卡方统计量 chi2 和合并 p 值 p。所选列必须完整且满足 0 < p ≤ 1。'
                    '每列贡献两个自由度。合并概率下溢时停止。',
                    'Combine independent probabilities within each row into chi2 and p. Require complete selected '
                    'columns with 0 < p ≤ 1. Each contributes two degrees of freedom. Stop on probability underflow.'),
            }.get(name)
        elif key == ('operonsi-partial', '1.0.0', 'partial.pearson'):
            labels = ('偏相关分析。将左表、右表和协变量表分别接到 left、right 和 controls。'
                      '对每对特征计算控制线性效应后的 Pearson 相关系数、t 值、未校正双侧 p 值和自由度。'
                      '自由度等于样本数减去含截距的协变量矩阵秩再减一。拒绝近共线、无残差变异或残差近完全相关的输入。'
                      '检验假设观测独立，误差服从同方差正态分布。',
                      'Connect paired measurements to left and right, and covariates to controls. '
                      'Compute partial Pearson r, t, unadjusted two-sided p and df for each feature pair. '
                      'Subtract the rank of the controls including the intercept and one more from the sample size. '
                      'Reject near dependence, no residual variation and near-perfect residual correlations. '
                      'Inference assumes independent observations and Gaussian errors with equal variance.')
        elif key == ('operonsi-similarity', '1.0.0', 'similarity.sample_matrix'):
            labels = ('逐对计算样本相似度并返回对称矩阵。仅使用两行共同有值的特征。'
                      '有效特征不足、相关系数遇到常量行、余弦遇到零向量时返回缺失值，对角线同样适用。'
                      '日志按无序样本对计数，排除对角线。',
                      'Return a symmetric sample similarity matrix using features observed in both rows. '
                      'Insufficient overlap, a constant row for correlation or a zero vector for cosine gives '
                      'a missing value, including on the diagonal. Log unordered pair counts excluding the diagonal.')
        elif key == ('operonsi-grayscale', '1.0.0', 'grayscale.otsu_mask'):
            labels = ('用 Otsu 法将单张灰度矩阵分为前景 1 和背景 0。按实际灰度级计算，若多个阈值并列则取最小值。'
                      '日志记录阈值、像素总数、前景数及占比。',
                      'Return a binary Otsu mask for one grayscale plane, with 1 for foreground and 0 for background. '
                      'Use occupied intensity levels, choosing the lowest threshold on ties. '
                      'Log the threshold, pixel count, foreground count and fraction.')
        elif library == 'operonsi-calibration' and version == '1.0.0':
            labels = _CALIBRATION.get(name)
        elif library == 'operonsi-agreement' and version == '1.0.0':
            labels = _AGREEMENT.get(name)
        elif library == 'operonsi-influence' and version == '1.0.0':
            labels = _INFLUENCE.get(name)
        elif library == 'operonsi-statistics' and key in _PARAMETER_HELP:
            labels = next((group[name] for group in (_ADJUSTMENTS, _EXACT_TESTS, _OBSERVATIONS, _NORMALITY, _CONTINGENCY)
                           if name in group), None)
        elif library == 'operonsi-matrix' and version in ('1.0.0', '1.1.0', '1.2.0'):
            labels = {
                'matrix.select': ('按样本标识和特征名筛选并重排矩阵。', 'Select and reorder matrix rows and columns by ID.'),
                'matrix.score_difference': ('按样本标识和特征名对齐，逐格计算左侧标准分减右侧标准分。',
                                            'Align by sample ID and feature name. Subtract right standardized scores from left.'),
            }.get(name)
            if version == '1.2.0' and name == 'matrix.read_mtx':
                labels = ('读取 Matrix Market 整数坐标矩阵、特征表和样本条码表。',
                          'Read a Matrix Market integer coordinate matrix, features and barcodes.')
            if version == '1.2.0' and name == 'matrix.to_mtx':
                labels = ('写出 Matrix Market 整数坐标矩阵、特征表和样本条码表。',
                          'Write a Matrix Market integer coordinate matrix, features and barcodes.')
            if version in ('1.1.0', '1.2.0') and name == 'matrix.cpm':
                labels = ('按各样本的原始总计数换算每百万计数（CPM），不取对数。',
                          'Compute counts per million (CPM) using full source totals, without a log transform.')
        elif library == 'operonsi-seed' and version in _MATRIX_RELEASES:
            labels = _MATRIX_DESCRIPTIONS.get(name.removeprefix('operonsi-seed.'))
        elif library == 'operonsi-spatial' and version in ('1.0.0', '1.0.1', '1.0.2', '1.1.0', '1.2.0', '1.3.0'):
            labels = _SPATIAL_DESCRIPTIONS.get(name)
            if version in ('1.2.0', '1.3.0') and name == 'spatial.neighbors':
                labels = ('按六角网格生成六列邻居行号 Form，缺位留空。',
                          'Build a six-column Form of neighbor row indices on a hexagonal grid, leaving missing slots empty.')
            if version in ('1.2.0', '1.3.0') and name == 'spatial.smooth':
                labels = ('用六列邻居行号 Form 平滑特征，均值包含中心点。',
                          'Smooth features with a six-column neighbor index Form, including each spot in its own mean.')
        description = {'zh': labels[0], 'en': labels[1]} if labels else None
    return description, form_info_help.description(binding), _PARAMETER_HELP.get(key, {})
