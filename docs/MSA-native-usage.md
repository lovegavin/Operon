# 原生 MSA 使用手册（Operon 5.11.4+）

本手册只讲一件事：**怎么给蛋白结构预测算子拿到真实 MSA**，以及为什么 5.11.4 之后主推“原生 MSA（AF2 搜索）+ a3m 直通”，不再建议在 ColabFold 资源目录里自建 MMseqs2 索引。

## 1. 名词边界（先对齐，避免“pLDDT 是谁的”这类混乱）

| 名词 | 指的是 | 在 Operon 里的入口 |
| --- | --- | --- |
| AF2 原生 MSA 搜索 | AlphaFold2 自带的 jackhmmer/hmmsearch/hmmbuild/hhblits + kalign 流程，输出 a3m | 算子 `alphafold2_msa_search`，环境 `alphafold2` |
| ColabFold 搜索 | ColabFold 的 MMseqs2 流程（`colabfold_search`），输出 a3m | `colabfold_predict(msa_mode="mmseqs2_uniref_env")` 会调用同目录的 `colabfold_search` |
| ColabFold 结构预测 | ColabFold 的 AF2 变体，读 a3m 出 PDB + pLDDT | 算子 `colabfold_predict` |
| AlphaFold2 结构预测 | DeepMind 官方 AF2，读 a3m/FASTA + 权重出结构 | 算子 `alphafold2_predict`，环境 `alphafold2` |
| MMseqs2 索引 | 给 `colabfold_search` 加速的 `.idx` 文件 | **本手册不建议自建**，见第 4 节 |

**pLDDT 是“谁”的**：pLDDT 是模型自身的置信度，由结构预测算子（`colabfold_predict` / `alphafold2_predict`）输出；MSA 只影响它的高低，不产生 pLDDT。单序列模式（`single_sequence`）下 pLDDT 高往往只说明模型对低复杂度序列“自信”，**不能当精度用**。

## 2. 三条可用路线

### 路线 A（推荐）：原生 MSA → a3m → ColabFold 直通
1. `alphafold2_msa_search`：输入 FASTA/序列，输出 a3m（`--output-dir` 下 `*.a3m`）。
2. `colabfold_predict(msa_a3m="<上一步的 a3m>")`：**直接**把 a3m 当输入，跳过 ColabFold 自己的搜索、不传 `--msa-mode`。

优点：a3m 可检查、可复用、可离线；MSA 深度与来源（uniref90/bfd/mgnify/hhblits）清晰。

### 路线 B：ColabFold 本地搜索 → a3m
`colabfold_predict(msa_mode="mmseqs2_uniref_env", msa_databases="<uniref30 根>")`（可加 `msa_db1`/`msa_db2` 覆盖）。要求：
- `uniref30_2302_db.dbtype` 与 `.index` 存在（缺了会报 `has no .dbtype or .index file`）；
- envdb 只有在 `.dbtype`/`.index` 都存在时才启用；
- 远端 `colabfold_msa` 资源里的 `uniref30_2302` 若是指向 swissprot 的软链，**不能用**（缺 `_seq/_aln.dbtype`）。

### 路线 C：远程 ColabFold API（最快）
`colabfold_predict(msa_mode="mmseqs2_uniref_env", msa_host="https://api.colabfold.com")`。实测 58 aa 单链约 2 分钟、可取到 1000+ 条 a3m。要求能出网；内网封锁时退回 A/B。

## 3. 环境准备（原生 MSA 的前置）

`alphafold2` 是独立隔离环境，依赖（conda 为主）：
`python=3.11`、`hmmer=3.4`、`hhsuite=3.3.0`、`kalign2=2.04`、`openmm=8.2`、`pdbfixer=1.11`，binaries `jackhmmer/hmmsearch/hmmbuild/hhblits/hhsearch/kalign`。

准备方式（两种都行，二选一）：
- MCP：`operon_environments_prepare(names=["alphafold2"])`（需要 `--allow-plugins` 与用户授权）；
- CLI：`operon environments prepare alphafold2`。

准备完成用 `operon_environments` 确认 `status: ready`。**没有这个环境时**，`alphafold2_msa_search` 会报 `isolated environment 'alphafold2' is not installed`，这是环境问题，不是数据问题。

## 4. 为什么不再自建 MMseqs2 索引（血泪记录）

- `mmseqs indexdb <db> <db>`（输入输出同路径）会**自我追加**：实测写到 **884 GB** 仍在增长，永不收敛。
- `mmseqs createindex --search-type 2` 单分片也增长到 **181 GB** 仍未完成。
- 共享盘剩余 1.4 TB 被吃掉大半，删除后磁盘回到 1.6 TB。
- 结论：索引收益（搜索快几分钟）远低于成本；用路线 A/C 即可。

## 5. `colabfold_predict` 参数（含 5.11.4 新增 `msa_a3m`）

| 参数 | 类型 | 默认 | 说明 |
| --- | --- | --- | --- |
| `sequence` / 上游序列端口 | string | — | 单条氨基酸序列；`sequence_index` 从 FASTA 多序列里选第 N 条 |
| `sequence_index` | integer | 0 | 选 FASTA 的第几条；越界报错 |
| `msa_a3m` | string | "" | **已有 a3m 的路径**；设置后跳过搜索与 `--msa-mode` |
| `msa_mode` | string | `mmseqs2_uniref_env` | 仅在没有 `msa_a3m` 时生效 |
| `msa_host` | string | "" | 远程 ColabFold 服务地址，如 `https://api.colabfold.com` |
| `msa_databases` | string | "" | 本地库根（含 `uniref30_2302_db.*`） |
| `msa_db1` / `msa_db2` | string | "" | 覆盖单个库路径 |
| `num_models` | integer | 5 | 每个序列的模型数 |
| `num_recycles` | integer | 3 | 循环数 |
| `device` | string | `gpu` | `gpu` / `cpu` |
| `timeout_seconds` | integer | 3600 | 单次折叠超时 |

`msa_a3m` 的语义：**不搜索、不传 `--msa-mode`**，直接把 a3m 交给 `colabfold_batch`；文件不存在时显式报
`colabfold_predict: msa_a3m '<path>' does not exist; point it at an a3m file produced by an MSA step such as alphafold2_msa_search`。

## 6. 用法示例（MCP）

```json
{
  "graph": {
    "schema_version": 2,
    "nodes": [
      {"id": "msa", "kind": "operator", "operator": "alphafold2_msa_search",
       "params": {"sequence": "MKTAYIAKQRQISFVKSHFSRQLEERLGLIEVQ", "output": "msa"},
       "context_params": {"output_dir": "work/msa"}},
      {"id": "fold", "kind": "operator", "operator": "colabfold_predict",
       "params": {"msa_a3m": "work/msa/query.a3m", "num_models": 1, "num_recycles": 3},
       "context_params": {"output": "folded"}}
    ],
    "edges": [{"source": "msa", "target": "fold", "source_port": "a3m", "target_port": "sequence"}]
  },
  "request_id": "msa-a3m-demo"
}
```

## 7. 常见错误对照

| 错误文本 | 原因 | 处理 |
| --- | --- | --- |
| `msa_a3m '<path>' does not exist` | 路径错/上游没产出 | 检查上游 job 的 artifacts，或改成绝对路径 |
| `isolated environment 'alphafold2' is not installed` | 环境未准备 | 第 3 节准备环境 |
| `... has no .dbtype or .index file` | 本地库没建索引/是软链 | 换路线 A/C，或换完整库 |
| `colabfold_batch: error: unrecognized arguments: --db1` | 老版本算子把 db 参数传给了 batch | 升级到 2.1.5+（5.11.4 已修） |
| `expected exactly one sequence` | 传了多序列 FASTA 给 ColabFold | 设 `sequence_index` 或写单序列文件 |
| `输出名称重复` | `export_results` 的 `native_results` 与其它导出同名 | 改输出名 |
| 单序列 pLDDT > 90 但序列是 poly-A/EK | 低复杂度假象 | 用真实 MSA（路线 A/B/C）复测 |

## 8. 结果与验收

- `colabfold_predict` 产物：`prediction.pdb`（结构）、`scores.json`（pLDDT/PAE）、`plddt_*.csv`（逐残基）。
- 验收口径：**先确认 MSA 真实存在**（a3m 条数 > 1），再看 pLDDT；无 MSA 时 pLDDT 只能当“模型自洽度”，不能当精度。
- 建议对比表：单序列 vs MSA 的 pLDDT 差值、按残基分布、与实验结构 RMSD（若可用）。

## 9. 最小复现

```bash
# 1) 准备环境（一次）
operon environments prepare alphafold2

# 2) 取一条真实序列（例如 IL7RA 胞外域）
cat > /tmp/q.fasta <<'FA'
>il7ra
MKTAYIAKQRQISFVKSHFSRQLEERLGLIEVQV
FA

# 3) 原生 MSA
operon run --graph graphs/msa.json --workspace ./ws

# 4) 折叠（读 a3m）
operon run --graph graphs/fold-a3m.json --workspace ./ws
```
