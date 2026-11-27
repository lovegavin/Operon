# T24 流式细胞术与电生理：真实 FCS/EDF 信号处理 验收标准（本任务专用）

> 主智能体提示词只给指引；真正判定本任务是否完成，用本文件与同目录 `route.json`。路由是**固定**的：reader、算子、参数、输入文件、断言都不得替换、删减或换数据；任一步做不到就记 blocked 并贴原始错误，不许换数据集或算子绕过去。

## 0. 数据门槛
- 输入必须来自 `datasets.json` 列出的真实数据源，由 `python fetch_data.py` 下载到 `input/`；禁止合成、随机或占位数据。
- 本任务路由只读下列文件，文件名必须逐字一致：

| 文件 | reader |
| --- | --- |
| `0877408774_B08.fcs` | `FcsReader` |
| `S001R01.edf` | `FileReader` |
| `RECORDS` | `TxtReader` |

- `input/` 里每个被路由引用的文件都要能被对应 reader 打开；打开失败贴原文错误。
- 记录下载后文件大小；与 `datasets.json` 声明的量级不符时在报告里写明原因。

## 1. 固定线路（不得改动）

1. 读入 `0877408774_B08.fcs` → `FcsReader` → 变量 `fcs`（文件必须来自 `input/`，不得替换）
2. 读入 `S001R01.edf` → `FileReader` → 变量 `edf`（文件必须来自 `input/`，不得替换）
3. 读入 `RECORDS` → `TxtReader` → 变量 `records`（文件必须来自 `input/`，不得替换）
4. `flow_compensate` 输入 `fcs`，参数 `{"matrix": "auto"}`，输出 `compensated`；断言：补偿后通道相关下降，负值比例 < 5%
5. `flow_gate` 输入 `compensated`，参数 `{"gate": "lymphocyte"}`，输出 `gates`；断言：给出各门比例，合计 ≤ 1
6. `flow_transform` 输入 `compensated`，参数 `{"method": "logicle"}`，输出 `transformed`；断言：变换后数值范围对称
7. `ica` 输入 `edf`，参数 `{"n_components": 5}`，输出 `components`；断言：给出 5 个独立成分与解释方差
8. `seasonal_decompose` 输入 `edf_series`，参数 `{"period": 100}`，输出 `decomp`；断言：趋势/季节/残差三分量齐全
9. `granger_causality` 输入 `channel_a`、`channel_b`，参数 `{"maxlag": 10}`，输出 `granger`；断言：给出 F 与 p

允许的偏差只有两种：①同一算子的可选参数按 `route.json` 给出值使用；②某步在远端环境缺少依赖时，记为 `blocked` 并贴原始错误，等主控修复后重跑同一线路。**不得**换算子、换文件、换阈值、跳过步骤。

判定指标（必须逐条给出数值与来源 job id）：

- `gated_fraction`：`sum(gate_fractions) <= 1.0`
- `compensation_ok`：`negative_fraction < 0.05`
- `ica_components`：`n_components == 5`

## 2. 交付门槛
图（2 张，缺一不可）：
- FSC/SSC 门控图
- EEG 功率谱/事件检测

表（2 张）：
- 门控统计表
- 信号 QC 表

报告与论文：
- `evidence/report.md`：数据来源、方法、结果、限制，每个数字可追溯到 job id。
- Methods（门控/滤波）· Results（分群/事件）· Discussion（阈值敏感）

## 3. 覆盖门槛
- 主链算子 6 个必须全部真实调用（见上表）；本任务共分配 33 个算子，其余算子可在覆盖时登记，但**不得替换主链算子**。
- 在 `coverage.json` 的 `executed` 段登记每个实际调用（算子/reader、job id、用途、成功或失败）。

## 4. 任务特异门槛
- 真实 FCS（.fcs）与 EDF（.edf）文件各 ≥ 1 个，报事件数/采样率。
- 信号处理：门控或滤波后的统计量（均值、方差、峰数）要报。
- 至少 2 张信号图（原始 vs 处理后）。

## 5. 回报格式
1. 结论（3 句内回答科学问题）
2. 数据与方法（来源、样本量、关键参数）
3. 结果（关键数字 → 图表编号 → job id）
4. 未完成项与原因（只列真实原因）

## 6. 已知缺口（写报告时必须照抄进限制一节）
- catalog 中没有 EDF/EEG 专用算子：EDF 用 FileReader 读出后走通用时序算子（ICA、分解、Granger）；在 route.json 中显式声明该缺口。
