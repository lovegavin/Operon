# 5.12.78 完整目标计划（交付前收官）

生成时间：2026-12-08 07:40（Asia/Shanghai）　对应 goal rev 5 / Round 5–6

## 1. 目标（不变）

- 交付一个既有产品 + 算子库 + 安装器/载荷的 5.12.78 版本，经**全新安装、完全隔离、API-only** 的端到端轮次验证，找不到需要再改代码的卡点。
- 本地（Windows）与远端（Linux srv-171）各自从零安装同一载荷，按 S1–S8 验收，证据落盘可复查。
- 代码改动先经 release-guard 审；每轮只许一个结论：全绿 / 带缺陷清单的 blocked。

## 2. 完成定义（DoD）

| 编号 | 验收项 | 判定 |
|---|---|---|
| L-S1–S8 | 本地 clean-r8 全新安装跑 S1–S8 | 全绿（见 §3 证据） |
| R-S1/S2/S3 | 远端同载荷安装后 health/build、库 check、prepare | 全绿 |
| R-S5/S8 | 远端资源矩阵、下载取消 | 全绿（以远端清单口径） |
| R-S4 | 远端 20 环境矩阵 | 终态：ready 或带 verbatim error 的 blocked |
| R-S7 | 远端真实作业 | core 就绪后可跑，否则 blocked 记录 |
| ENV | 本地 11 个 supported 环境 | ready，或平台/网络限制以 unsupported/verbatim error 记录 |
| RES | 本地 20 资源 | ok/linked/partial(有 named gap)/unsupported；无自相矛盾状态 |
| DOC | rounds.md + 四份交接文档 + 本计划 | 落盘 |

## 3. 本地现状（Round 5，已完成）

- 载荷：`Operon-Studio-v5.12.78-Windows-x64.zip` sha256 `19fdcd04f75bdc08b85a675d91da780b5c0b432facdabfe9d726223964b240f6`；
  安装器 `Operon-Setup-5.12.78-r8.exe` sha256 `96ae59e6db16405b87dd92df22ce30431cc146076a5ff7b6044a50f3e0b6df3d`。
- 库 `main-v2.6.24` bundle sha256 `c3545862472138eca7c55c859880d22718bc67b1e2ebd0400fbe33949beb8a03`（LF 构建两次一致；bundle_format=1；1190 descriptors）。
- 安装：`D:\OperonBuild\clean-r8`，版本 `5.12.78-19fdcd04f75b`，profile `67d921e9980341b1833c44e67fcd5ed9`，隔离 HOME `D:\OperonBuild\iso-r8\home`，端口 53969。

| 步骤 | 结果 | 证据 |
|---|---|---|
| S1 | 7/7 | `evidence-2642/e2e-r8-S1236.json` |
| S2 | 7/7（idempotent 安装、sha/1079/111） | `e2e-r8-S2.json` |
| S3 | 2/2 | `e2e-r8-S1236.json` |
| S4 | 7/7（prepare-on-ready skipped、started_at 不变） | `e2e-r8-S4.json` |
| S5 | 6/6（vina unsupported 唯一） | `e2e-r8-S5.json` |
| S6 | PASS，147 MCP tools | `e2e-r8-S1236.json` |
| S7 | 3/3（真作业 + 工件 + numpy 对账） | `e2e-r8-S7.json` |
| S8 | 4/4（下载取消） | `e2e-r8-S1236.json` |

S1 的“空实例”断言只在首启瞬间有效；对同一实例重跑合并脚本会出现 S1 两项时序假红（36/38），分步证据保留。

## 4. 剩余步骤与预计

| 步骤 | 内容 | 预计 | 依赖 |
|---|---|---|---|
| R1 | 远端 r8 安装完成（micromamba 建 python + 装包） | 20–60 分钟 | 已在跑 |
| R2 | connect + library check（name/version/逐包 digest/1079/111） | 10 分钟 | R1 |
| R3 | 远端 S1/S2/S3（health、库、prepare） | 10 分钟 | R2 |
| R4 | 远端 S5/S8（资源 + 取消） | 10–20 分钟 | R2 |
| R5 | 远端 core 环境（约 1–2 h，串行）；S7/S4 以 core 为界 | 1–2 h | R1 |
| R6 | 远端其余 19 环境 | 数小时（网络/镜像） | R1 |
| D1 | 更新 rounds.md Round 6 + 四份交接文档 | 1 h | R3/R4 |

## 5. 裁决点

1. **远端 20 环境**：今晚不可能全 ready（服务器从零 micromamba 逐个装）。建议本轮远端按“core ready + 其余以 verbatim 进度/错误记录”收口，S4 断言“20 项全部被枚举且终态明确”，不阻塞发布；剩余环境列为 Round 7 项。
2. **本地 11 supported 环境**：core 已 ready；antifold/esm2 等在下载 torch。受 403/CUDA 限制的 6 个已按 unsupported 或 incomplete 记录，是否符合“全 ready”口径需确认。
3. **四份交接文档**（release notes / operator knowledge / API reference / upgrade guide）尚未写，需在 R3/R4 后补。

## 6. 交付物

- 安装器+载荷（sha 见 §3）、库包 c354、rounds.md、本计划、四份交接文档、`evidence-2642/` 全部 JSON 与日志。
