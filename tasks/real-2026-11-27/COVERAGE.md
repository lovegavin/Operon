# 29 个真实任务的覆盖情况

- 算子：catalog 1074，任务引用并集 1074（100.0%），分配条目 1101
- reader：catalog 110；任务材料中点名 110（T28 逐个验证），其余任务按需引用
- 每任务算子数分布：0 个 0 个任务；1–9 个 6；10–19 个 7；20–49 个 9；50+ 个 7

| 任务 | 标题 | 算子数 | readers |
| --- | --- | --- | --- |
| `T01-IL7Ra` | IL-7Rα 的 de novo minibinder：设计-验证闭环 | 52 | 0 |
| `T02-GLP1R-ACTIVATE-VHH` | GLP-1R 的 de novo minibinder：跨靶标可迁移性 | 27 | 0 |
| `T03-AlphaFold2-pLDDT-confidence` | AlphaFold2 置信度到底能信多少：pLDDT 与实验结构 | 28 | 0 |
| `T04-protein-family-conservation` | 球蛋白与 GPCR 家族的保守性与选择压力 | 47 | 0 |
| `T05-GEO-differential-expression` | 乳腺癌复发与肺腺癌的差异表达：真实 GEO 复现 | 50 | 0 |
| `T06-10x-PBMC-single-cell` | 10x PBMC 单细胞图谱：分群、标记与轨迹 | 26 | 0 |
| `T07-1kGP-GWAS-PRS` | 千人基因组 chr22 与身高 GWAS：QC、LD 与 PRS | 108 | 0 |
| `T08-GM12878-HiC` | GM12878 Hi-C：A/B 区室与 TAD | 16 | 0 |
| `T09-MicrobiomeHD` | MicrobiomeHD：跨研究肠道菌群复现 | 30 | 0 |
| `T10-TMT-proteomics` | 真实 TMT 蛋白质组：谱图质控与鉴定率 | 19 | 0 |
| `T11-ZINC-docking` | ABL 激酶虚拟筛选：ZINC 到对接 | 35 | 0 |
| `T12-brain-MRI-volumetry` | 真实脑 MRI 体积测量 | 9 | 0 |
| `T13-GENCODE-RefSeq-annotation` | GENCODE vs RefSeq：真实注释一致性 | 29 | 0 |
| `T14-research-summary` | 研究汇总：13 个真实任务的可复现研究报告 | 6 | 0 |
| `T15-antibody-engineering` | 抗体工程：真实 IgG 结构的 CDR 编号、可开发性与再设计 | 11 | 0 |
| `T16-genome-assembly-QC` | 基因组组装质控：真实组装体的连续性评估 | 18 | 0 |
| `T17-sequencing-QC-BAM-ATAC` | 测序数据 QC：真实 BAM 与 ATAC/ChIP 峰 | 60 | 0 |
| `T18-methylation-epigenetics` | 表观遗传学：甲基化芯片与差异甲基化 | 7 | 0 |
| `T19-ONT-long-read` | 长读长数据：真实 ONT 读段的组装与注释 | 16 | 0 |
| `T20-AIRR-repertoire` | 免疫组库：真实 AIRR 数据的克隆型与多样性 | 1 | 0 |
| `T21-tabular-ML-benchmark` | 真实表格数据上的机器学习基准 | 69 | 0 |
| `T22-clinical-statistics` | 统计检验与回归在真实临床数据上的适用性 | 145 | 0 |
| `T23-QM9-MD-energetics` | 量子化学与分子动力学：真实 QM9 与蛋白配体能量 | 3 | 0 |
| `T24-FCS-EDF-signals` | 流式细胞术与电生理：真实 FCS/EDF 信号处理 | 14 | 0 |
| `T25-Visium-spatial` | 空间转录组与多组学：真实 10x Visium | 4 | 0 |
| `T26-multi-task-project` | 多任务项目：把 25 个真实任务变成一次可复现的评估 | 195 | 0 |
| `T27-NHANES-XPT-workflow` | NHANES 调查数据的完整统计工作流：从原始 XPT 到可发表表格 | 29 | 0 |
| `T28-reader-consistency` | reader 一致性：110 个真实样例文件的可读性验证 | 15 | 0 |
| `T29-publication-figures` | 出版级图表与表格：从真实结果到论文素材 | 32 | 0 |

## 口径说明

- 算子分配按任务路线（prompt/acceptance/coverage 的路线与算子关键词）人工+关键词归属，每条记录在对应 `coverage.json` 的 `operators.ids`。
- `executed` 段由执行者填写（算子/reader、用途、job id），只有真正跑过并通过验收的任务才算完成。
- `T26` 是多任务汇总任务（覆盖全部 25 个前置任务），算子数偏大属预期；`T14`/`T29` 是汇总与出版图，算子少属预期。
