# 真实任务评估集（29 个任务）

T01–T29 共 29 个真实任务，**任务工作目录在 `workspace/<TASK>/`**，本目录只保留索引。

## 目录约定

- `workspace/T01-IL7Ra` … `workspace/T29-publication-figures`
- 每个任务目录包含：`README.md`、`prompt.txt`（本任务角色与交付）、`acceptance.md`（**本任务验收标准**）、`datasets.json`、`fetch_data.py`、`gen_inputs.py`、`operators.txt`、`graphs/`、`expected/`、`input/`、`logs/`，执行后产生 `results/`、`figures/`、`tables/`、`papers/`、`evidence/`。
- 安装版副本（供执行对话使用）：`D:\Operon Studio\Operon\workspace\<TASK>\`，通常只放 `prompt.txt` 与 `input/`。

## 执行方式

1. 安装 `D:\download` 里最新的 `Operon_Setup-*.exe`。
2. 每个对话负责 **3 个任务**，分组见 `/home/gavin/Operon/tmp/REAL-TEST-PLAN-3tasks.md`。
3. 任务是否合格，一律按任务目录下的 `acceptance.md` 逐条核对。
4. 结果回填到仓库 `workspace/<TASK>/` 对应子目录，并更新 `coverage.json` 的 `executed`。

## 任务清单

| 任务 | 目录 | 主题 |
| --- | --- | --- |
| T01 | `workspace/T01-IL7Ra` | IL7Rα 小 binder 设计（RFdiffusion + ProteinMPNN + ColabFold） |
| T02 | `workspace/T02-GLP1R-ACTIVATE-VHH` | GLP-1R 拮抗 VHH 设计（nanobody + 复合物折叠） |
| T03 | `workspace/T03-AlphaFold2-pLDDT-confidence` | 结构预测置信度校准 |
| T04 | `workspace/T04-protein-family-conservation` | 蛋白家族保守性与系统发育 |
| T05 | `workspace/T05-GEO-differential-expression` | GEO 差异表达与富集 |
| T06 | `workspace/T06-10x-PBMC-single-cell` | 10x PBMC 单细胞 |
| T07 | `workspace/T07-1kGP-GWAS-PRS` | 千人基因组 GWAS/PRS |
| T08 | `workspace/T08-GM12878-HiC` | GM12878 Hi-C 区室与 TAD |
| T09 | `workspace/T09-MicrobiomeHD` | MicrobiomeHD 跨研究复现 |
| T10 | `workspace/T10-TMT-proteomics` | TMT 蛋白组定量 |
| T11 | `workspace/T11-ZINC-docking` | ZINC 对接虚拟筛选 |
| T12 | `workspace/T12-brain-MRI-volumetry` | 脑 MRI 体积测量 |
| T13 | `workspace/T13-GENCODE-RefSeq-annotation` | GENCODE/RefSeq 注释一致性 |
| T14 | `workspace/T14-research-summary` | 研究汇总报告 |
| T15 | `workspace/T15-antibody-engineering` | 抗体工程与可开发性 |
| T16 | `workspace/T16-genome-assembly-QC` | 基因组组装 QC |
| T17 | `workspace/T17-sequencing-QC-BAM-ATAC` | 测序 QC 与 ATAC 峰 |
| T18 | `workspace/T18-methylation-epigenetics` | 甲基化与表观遗传 |
| T19 | `workspace/T19-ONT-long-read` | ONT 长读长组装 |
| T20 | `workspace/T20-AIRR-repertoire` | AIRR 免疫组库 |
| T21 | `workspace/T21-tabular-ML-benchmark` | 表格 ML 基准 |
| T22 | `workspace/T22-clinical-statistics` | 临床统计 |
| T23 | `workspace/T23-QM9-MD-energetics` | QM9 与 MD 能量 |
| T24 | `workspace/T24-FCS-EDF-signals` | FCS/EDF 信号处理 |
| T25 | `workspace/T25-Visium-spatial` | Visium 空间转录组 |
| T26 | `workspace/T26-multi-task-project` | 多任务项目汇总 |
| T27 | `workspace/T27-NHANES-XPT-workflow` | NHANES XPT 工作流 |
| T28 | `workspace/T28-reader-consistency` | reader 一致性矩阵 |
| T29 | `workspace/T29-publication-figures` | 出版级图表 |
