# T03 AlphaFold2 置信度到底能信多少：pLDDT 与实验结构 验收标准（本任务专用）

> 主智能体提示词只给指引；真正判定本任务是否完成，用本文件。每一条都要有证据（文件路径、job id、数字）。

## 0. 数据门槛
- 输入必须来自 `datasets.json` 列出的真实数据源，由 `python fetch_data.py` 下载到 `input/`；禁止合成、随机或占位数据。
- `input/` 里的每个文件都要能被对应的 reader 打开；打开失败要贴原文错误。
- 记录下载后文件大小；与 `datasets.json` 声明的量级不符时在报告里写明原因。

## 1. 分析门槛
分析路线（来自本任务规格）：
- 1. 读三个实验结构
- 2. colabfold_predict(single_sequence 与 msa_host)
- 3. superpose/RMSD/TM-score 与实验比较
- 4. pLDDT/PAE 与 B-factor 对照
- 5. MD stability+rmsf
- 6. 统计：相关与误差分布

- 每一段路线都要落到真实的算子或 reader 调用上，参数写进报告；跳过某段必须写明理由。
- 所有 job 用 MCP（`operon_submit` / `operon_job`）提交，作业 id 必须写进 `evidence/report.md`。
- 失败只记录原始错误（算子名、步骤、错误文本），不要用别的数据绕过。

## 2. 交付门槛
图（4 张，缺一不可）：
- 逐残基 pLDDT vs B-factor
- 预测-实验叠合与 RMSD/TM
- 单序列 vs MSA
- MD RMSD/Rg/RMSF

表（2 张）：
- 结构基准表（RMSD/TM/pLDDT/PAE）
- MD 与柔性残基表

报告与论文：
- `evidence/report.md`：数据来源、方法、结果、限制，每个数字可追溯到 job id。
- Methods（预测/评估/MD）· Results（置信度-精度）· Discussion（pLDDT 不是结合判据）

## 3. 覆盖门槛
- 在 `coverage.json` 的 `executed` 段登记本任务实际调用的算子与 reader（含未成功的调用），并写一句用途。
- 本任务规格列出的算子共 28 个；至少覆盖其中 14 个，或在报告里说明为什么用不到。

## 4. 任务特异门槛
- 至少 3 个实验结构（1UBQ/1L2Y/3DI3）与预测结构各做一次 RMSD/TM 比较，RMSD 用 Cα。
- 逐残基 pLDDT 与 B-factor 的相关性必须给出（Spearman ρ 与 p 值、n 残基数），并说明符号与强度。
- 单序列 vs MSA 两种模式的 pLDDT 差值要成表；MD 至少 1 条轨迹（≥ 50 帧）给出 RMSD/Rg/RMSF。

## 5. 回报格式
1. 结论（3 句内回答科学问题）
2. 数据与方法（来源、样本量、关键参数）
3. 结果（关键数字 → 图表编号 → job id）
4. 未完成项与原因（只列真实原因）
