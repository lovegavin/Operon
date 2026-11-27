# T12 真实脑 MRI 体积测量 验收标准（本任务专用）

> 主智能体提示词只给指引；真正判定本任务是否完成，用本文件与同目录 `route.json`。路由是**固定**的：reader、算子、参数、输入文件、断言都不得替换、删减或换数据；任一步做不到就记 blocked 并贴原始错误，不许换数据集或算子绕过去。

## 0. 数据门槛
- 输入必须来自 `datasets.json` 列出的真实数据源，由 `python fetch_data.py` 下载到 `input/`；禁止合成、随机或占位数据。
- 本任务路由只读下列文件，文件名必须逐字一致：

| 文件 | reader |
| --- | --- |
| `tpl-MNI152NLin2009cAsym_res-02_T1w.nii.gz` | `NiftiReader` |
| `tpl-MNI152NLin2009cAsym_res-02_atlas-Schaefer2018_desc-100Parcels17Networks_dseg.nii.gz` | `NiftiReader` |
| `tpl-MNI152NLin2009cAsym_atlas-Schaefer2018_desc-100Parcels17Networks_dseg.tsv` | `TsvReader` |

- `input/` 里每个被路由引用的文件都要能被对应 reader 打开；打开失败贴原文错误。
- 记录下载后文件大小；与 `datasets.json` 声明的量级不符时在报告里写明原因。

## 1. 固定线路（不得改动）

1. 读入 `tpl-MNI152NLin2009cAsym_res-02_T1w.nii.gz` → `NiftiReader` → 变量 `t1`（文件必须来自 `input/`，不得替换）
2. 读入 `tpl-MNI152NLin2009cAsym_res-02_atlas-Schaefer2018_desc-100Parcels17Networks_dseg.nii.gz` → `NiftiReader` → 变量 `schaefer`（文件必须来自 `input/`，不得替换）
3. 读入 `tpl-MNI152NLin2009cAsym_atlas-Schaefer2018_desc-100Parcels17Networks_dseg.tsv` → `TsvReader` → 变量 `labels`（文件必须来自 `input/`，不得替换）
4. `image_gaussian_blur` 输入 `t1`，参数 `{"sigma": 1.0}`，输出 `smooth`；断言：输出与输入同形状，非零体素数不变
5. `image_otsu_threshold` 输入 `smooth`，参数 `{}`，输出 `mask`；断言：返回阈值 ∈ [0,1]，掩膜占体素 20%–60%
6. `image_connected_components` 输入 `mask`，参数 `{"connectivity": 1}`，输出 `cc`；断言：最大连通域占比 > 80%
7. `variation_of_information` 输入 `cc`、`schaefer`，参数 `{}`，输出 `vi`；断言：VI ∈ [0, log2(N)]
8. `correlation` 输入 `per_region_volume`、`atlas_volume`，参数 `{}`，输出 `corr`；断言：给出 r 与 p；分区体积与图谱体积正相关
9. `anova` 输入 `per_region_volume_by_threshold`，参数 `{}`，输出 `anova`；断言：不同阈值下体积差异给出 F 与 p

允许的偏差只有两种：①同一算子的可选参数按 `route.json` 给出值使用；②某步在远端环境缺少依赖时，记为 `blocked` 并贴原始错误，等主控修复后重跑同一线路。**不得**换算子、换文件、换阈值、跳过步骤。

判定指标（必须逐条给出数值与来源 job id）：

- `mask_fraction`：`0.2 <= mask_fraction <= 0.6`
- `volume_corr`：`r_volume >= 0.8`
- `vi_bounded`：`0.0 <= vi <= log2(100)`

## 2. 交付门槛
图（2 张，缺一不可）：
- 原始/直方图/阈值切片
- 分割标签与体积条形图

表（1 张）：
- 体积统计与文献对照

报告与论文：
- `evidence/report.md`：数据来源、方法、结果、限制，每个数字可追溯到 job id。
- Methods（数据/重采样/分割）· Results（体积比/误差）· Discussion（单受试者偏差）

## 3. 覆盖门槛
- 主链算子 6 个必须全部真实调用（见上表）；本任务共分配 32 个算子，其余算子可在覆盖时登记，但**不得替换主链算子**。
- 在 `coverage.json` 的 `executed` 段登记每个实际调用（算子/reader、job id、用途、成功或失败）。

## 4. 任务特异门槛
- 真实脑 MRI（NIfTI）至少 1 例，报体素尺寸与维度。
- 体积测量：至少 3 个 ROI（例如灰质/白质/脑室），给绝对体积与占颅内比例。
- 与公开参考值对照，偏差 > 20% 必须解释。

## 5. 回报格式
1. 结论（3 句内回答科学问题）
2. 数据与方法（来源、样本量、关键参数）
3. 结果（关键数字 → 图表编号 → job id）
4. 未完成项与原因（只列真实原因）

## 6. 已知缺口（写报告时必须照抄进限制一节）
- catalog 中没有脑影像分割/配准专用算子：本线路用 NiftiReader + image_* 通用影像算子 + 统计比较，不声称复现 FreeSurfer/FMRIPrep 级别的分割。
