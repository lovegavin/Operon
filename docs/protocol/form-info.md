# OperonSI Form info keywords

OperonSI maintainers own this single, case-sensitive vocabulary for all operator
libraries. Readers, computation operators and writers share its meanings under
the [operator protocol](operator.md). The table is a development agreement.
It is never selected, loaded or negotiated by a running capsule.

## Maintenance

The current entries in this one table are exactly the union of the keys
that current official computation operators specifically check or act on
by meaning. This includes dependencies, writes, updates, selective retention
and removal. Passing through arbitrary fields, aligning annotations by
position, parameter names and examples alone do not establish such use.

Readers, computation operators and writers all follow the existing definitions.
Readers and writers may preserve original metadata outside the table.
Reading or writing a format alone never adds a key. Register the meaning
when an official computation operator first needs it.

Check both directions before merging. Every such use by a computation
operator must have a current definition. Each current definition must be
traceable to at least one such operator. Review affected readers, computation
operators and writers when a definition changes. When the last computation
use ends, strike through the key in its existing row and retain the original
definition and binding. Exclude retired keys from the current set and never
reuse their names. Frozen capsules keep their own definitions.

Before adding a key, look for the same meaning, unit and binding in this table.
Reuse the spelling when the meaning matches. Keep the meaning of an existing
key stable. Resolve conflicting proposals against the current official table
before merging branches. Give distinct concepts distinct names. A branch or
an installed library cannot change the official vocabulary.

When accepting or updating an official computation operator, register any new
key in the same change as its first use. Review its spelling,
type, unit, binding, source and validity conditions with the maintainers.
Update affected operator descriptions and tests together. Check for duplicate
names, synonyms and conflicts with existing annotations. User-selected column
names do not by themselves introduce new shared meanings.

## Global table

An empty axis (shown as a dash) means one property of the Form. A named axis
means one value per position, bound by `axis_info` and stored in `info`.
Only `missing_code` is required on every numeric matrix. Form-wide names
cannot be used for ordinary axis annotations. Data labels and parameter names
are independent. A column name alone never proves a property or its unit.

| Key | Axis | Meaning and use | 含义与用法 |
| --- | --- | --- | --- |
| `missing_code` | - | Missing value marker. Use JSON null for the marker and missing numeric cells. | 缺失值标记。数值矩阵中，标记和缺失单元格均为 JSON null。 |
| `encoders` | - | Object mapping dimensions to encodings for existing labels or annotations on that axis. Drop obsolete targets. | 按维度记录标签或轴注释的编码映射。移除失效的编码。 |
| `representation` | - | Nonempty string describing the current values, such as counts for source counts, scaled, impute or log_transform. Replace when invalid. | 非空字符串，说明当前数值的表示方式，如原始计数 counts、scaled、impute 或 log_transform。失效时更新或移除。 |
| `transform` | - | Nonempty string naming a current transformation. Examples include rank, winsorize, robust_scale, min_max_scale, softmax, zscore, spatial.normalize and spatial.smooth. | 非空字符串，记录对当前值仍成立的变换，如 rank、winsorize、robust_scale、min_max_scale、softmax、zscore、spatial.normalize 或 spatial.smooth。 |
| `ploidy` | - | Positive integer giving the number of chromosome sets when one value applies to the data. | 正整数，表示染色体组数。仅在一个值适用于整份数据时填写。 |
| `alphabet` | - | Nonempty string identifying the symbol alphabet applicable to the data. | 非空字符串，标明当前数据使用的符号集。 |
| `method` | - | Tie rule for rank only. Use average, min, max, dense or ordinal. | 仅随 rank 写入的并列秩处理方法，可取 average、min、max、dense 或 ordinal。 |
| `normal_score` | - | Boolean indicating whether rank produced normal scores. Required with method for rank only. | 布尔值，表示秩是否转为正态分数。仅随 rank 与 method 一起写入。 |
| `lower` | - | Lower percentile in percent, required with upper for winsorize only. | 缩尾下百分位，以百分数表示。仅随 winsorize 与 upper 一起写入。 |
| `upper` | - | Upper percentile in percent for winsorize only. Require 0 ≤ lower < upper ≤ 100. | 缩尾上百分位，以百分数表示。仅用于 winsorize，须满足 0 ≤ lower < upper ≤ 100。 |
| `spot` | sample | Distinct nonempty text ID for a spatial observation. Preserve its spelling and order. | 空间点位的唯一非空文本标识。保留原文并与样本顺序对齐。 |
| `row` | sample | Nonnegative integer row on the spatial lattice, paired with col. | 空间网格行号，非负整数，与 col 配对。 |
| `col` | sample | Nonnegative integer column on the doubled-column hexagonal lattice, paired with row. | 六角网格的双列坐标，非负整数，与 row 配对。 |
| `x` | sample | Nonnegative integer horizontal pixel coordinate, paired with y. | 水平方向像素坐标，非负整数，与 y 配对。 |
| `y` | sample | Nonnegative integer vertical pixel coordinate, paired with x. | 垂直方向像素坐标，非负整数，与 x 配对。 |
| `total` | sample | Positive integer full source count for the sample, independent of the selected feature subset. | 样本在原始数据中的完整总计数，正整数，选取部分特征后仍指原始总数。 |

## Interoperability

Keep axis annotations aligned through filtering, reordering and transposition.
Remove obsolete encodings and value properties when values change. Replace a
transformation and its associated parameters together. Preserve annotations
that still apply. State which annotations survive a change of output scope.
An external format may represent integer annotations as decimal text. Consumers
check the actual values and units they require before use.

Test existing consumers with new outputs and new consumers with existing
outputs. Unrelated additional keys do not make an input invalid. A missing
property is unknown and never implies raw data. If a required condition cannot
be established, the consumer reports it before computing. Test missing and
conflicting inputs and the losses on write and reread. Verify that frozen
plans and prior records remain usable. Implementation changes follow the
[operator library protocol](operator-library.md).
