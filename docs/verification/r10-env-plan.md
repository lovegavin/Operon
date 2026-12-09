# r10 环境验收计划（本地）

- 目标：在 `clean-r10`（端口 53971）上，11 个 supported 环境"ready 或逐条 verbatim 失败分类"，9 个 linux-only 平台环境明确 `unsupported/missing` 并带原因。
- 口径来源：目标 v5（本地完成优先）、guard 对 S4 的裁定（不允许用本机补丁让 S4 假绿；环境失败可按用户裁决记为环境受限）。

## 1. 环境清单与依赖类型

| 环境 | 依赖 | 平台 | 预期 |
| --- | --- | --- | --- |
| core | python 3.11 + pip + pysam/pyBigWig 源码构建 | win | ready |
| antifold | conda + torch 2.3.1+cu121 | win | 需 GPU 轮子（本地 wheelhouse 提供） |
| boltz | torch 2.3.1+cu121 | win | 同上 |
| esm2 | torch 2.6.0+cu124 | win | 同上 |
| esm3 | torch 2.7.0+cu126 | win | 需网络拉取 |
| esmfold | torch 2.3.1+cu121 + openfold | win | 同上 |
| ligandmpnn | torch 2.3.1+cu121 | win | 同上 |
| openfold | openfold + torch | win | 同上 |
| openmm81 | openmm 8.1 | win | ready（有小包） |
| proteinmpnn | torch 2.3.1+cu121 + git | win | 同上 |
| rfdiffusion | torch + dgl | win | 需网络 |

其余 9 个（alphafold2/antismash/colabfold/dssp/genomics/hic/hmmer/rna/vina310）在 Windows 上 `platforms: ['linux']`，按产品语义为 `unsupported`（`platform_supported=false`），不参与 ready 统计。

## 2. 执行顺序（串行队列）

1. `core` 优先（已在 r9 通过，本轮重装）。
2. 其余 10 个一次性提交，串行安装：`antifold → boltz → esm2 → esm3 → esmfold → ligandmpnn → openfold → openmm81 → proteinmpnn → rfdiffusion`。
3. 每个环境完成后记录：status、bytes、duration、`torch.version.cuda` 与 `torch.cuda.is_available()`（GPU 环境必须可验证；若无 GPU 驱动，则 `torch.cuda.is_available()=false` 但 `torch.version.cuda` 非空，记为 GPU 轮子已就位）。

## 3. 失败分类（必须逐条落盘）

- 网络类（timeout/502/Connection reset/SSL）：`environment`，允许重试，不算缺陷；记录 verbatim 错误与重试次数。
- 依赖解析类（conda solve 冲突、pip 找不到版本）：`environment`，需要改 spec，先交 release-guard。
- 平台类（Windows 不支持、CUDA 不可用）：`environment` + `platform_supported=false`。
- 代码/打包缺陷（installer 路径、异常未捕获、状态机错误）：`operator_semantics`/`environment`+defect，必须修并过 guard。

## 4. 关键约束

- 不得使用本机 `WHEELHOUSE_FALLBACK`、`CUDA_INDEX_CATALOG` 改写、环境 JSON 修改等补丁来让 S4 通过。
- 轮内 S1–S8 只能跑一次并保留全部证据；重跑需在 rounds.md 新开一轮。
- 时间预算：11 个环境串行从零安装预计 4–8 小时（受带宽影响）；只允许用平台 API 触发，不允许手工改 staging 目录。

## 5. 完成判据

- 11 个环境：ready 或带 verbatim error 的 blocked（用户书面同意后）；
- 9 个 linux-only：`unsupported` 且 `platform_note` 非空；
- `S4` 断言：core ready、prepare 幂等（`skipped:true`）、ready 环境不产生新 staging、其余按分类结果断言。
