# T01 IL-7Rα 的 de novo minibinder：设计-验证闭环 验收标准（本任务专用）

> 主智能体提示词只给指引；真正判定本任务是否完成，用本文件。每一条都要有证据（文件路径、job id、数字）。

## 0. 数据门槛
- 输入必须来自 `datasets.json` 列出的真实数据源，由 `python fetch_data.py` 下载到 `input/`；禁止合成、随机或占位数据。
- `input/` 里的每个文件都要能被对应的 reader 打开；打开失败要贴原文错误。
- 记录下载后文件大小；与 `datasets.json` 声明的量级不符时在报告里写明原因。

## 1. 分析门槛
分析路线（来自本任务规格）：
- 1. MmcifReader 读 3DI3
- 2. structure_extract_chain 取链 B（校验坐标离散度）
- 3. rfdiffusion_design contig B21-213/0 58，4 设计
- 4. proteinmpnn_design 每设计 2 序列
- 5. colabfold_predict 单序列 + 真实 MSA 两条件
- 6. protein_properties / protein_instability / 界面指标
- 7. structure_openmm_md_stability 5000 步
- 8. export_results 导出

- 每一段路线都要落到真实的算子或 reader 调用上，参数写进报告；跳过某段必须写明理由。
- 所有 job 用 MCP（`operon_submit` / `operon_job`）提交，作业 id 必须写进 `evidence/report.md`。
- 失败只记录原始错误（算子名、步骤、错误文本），不要用别的数据绕过。

## 2. 交付门槛
图（4 张，缺一不可）：
- 设计几何：binder-靶标最小距离、Rg、端到端距离（修复前后）
- 序列复杂度与 MPNN score
- pLDDT×界面×instability 排序散点
- MD RMSD/Rg 轨迹

表（2 张）：
- 候选表（design/seq、min-distance、Rg、pLDDT、界面、GRAVY、instability）
- 缺陷对照表（坐标坍缩/MPNN 退化/单序列 vs MSA）

报告与论文：
- `evidence/report.md`：数据来源、方法、结果、限制，每个数字可追溯到 job id。
- Methods（配方与判废阈值）· Results（几何-序列-置信度三层筛选）· Discussion（单链 pLDDT 的局限）

## 3. 覆盖门槛
- 在 `coverage.json` 的 `executed` 段登记本任务实际调用的算子与 reader（含未成功的调用），并写一句用途。
- 本任务规格列出的算子共 52 个；至少覆盖其中 26 个，或在报告里说明为什么用不到。

## 4. 任务特异门槛
- 至少 4 条设计序列不是低复杂度同聚物（用 `sequence_complexity` 或等价指标，熵 > 2.5 bit）。
- 至少 2 条设计的 binder–靶标最小原子距离 < 6 Å（用 `interface_contact_map` 或 `analyze_contacts`）。
- 至少 1 个折叠的 pLDDT ≥ 70；若全部低于 70，报告必须给出原因（例如 MSA 缺失）。

## 5. 回报格式
1. 结论（3 句内回答科学问题）
2. 数据与方法（来源、样本量、关键参数）
3. 结果（关键数字 → 图表编号 → job id）
4. 未完成项与原因（只列真实原因）
