# Operon 6.0.0 产品技术报告（算子库与应用全细节）

日期：2026-12-10 · 协议基线：2.5（`check_protocol_status.py` PASS：审批提交与设计提交由门禁按当前 HEAD 实时校验）· 代码基线：本轮 2.5 内容提交（多树并发、per-tree 租约、卸载只删调用树、provider 版本模型）
方法：算子库与应用的每个数量、路径、字段都用命令在当前 checkout 实测；没有实测的能力（例如真实双端 E2E、远端安装）在文中明确标为“未验证”，不把设计目标写成已实现。

---

## 0. 阅读约定

- 本文分两大部分：**第一编 算子库**（数据模型、协议 v3、每个文件形态、索引、Reader、SDK、routes、环境、加载与执行边界、质量流程）；**第二编 应用**（桌面壳、前端、本地服务/API、执行引擎、作业与产物、大资源、远端、集群、MCP、CLI、安装/更新、存储、安全）。
- “算子”指 `Step` 子类（可执行节点）；“Reader”指输入格式读取器；“route”指保存好的工作流模板；“胶囊（capsule）”指 6.0 设计中的可移植执行目录，当前实现进度在本文“已知缺口与风险”一节单独标注。
- 每条关键事实后给出证据（路径/命令），便于复核。

---

# 第一编 算子库

## 1. 算子协议（作者视角，先读这节）

一句话：**一个算子 = 一个 Python 文件 + 一份参数 JSON + 一份 Markdown**，三件同名放在算子目录里；实现 `run(ctx, inputs)`，类里的 `definition` 必须是字面量。没有 manifest、没有注册表要手写、没有额外 SDK 要安装。

### 1.1 必须遵守的 6 条

1. **三个文件放同一目录**：实现 `<id>.py`、参数文件（由类里的 `parameters_file` 指定，通常 `acf.parameters.json`；一个文件多个类时用 `acf.AcfStep.parameters.json` 区分）、文档 `<id>.<Class>.md`。一个类对应一份参数文件；同文件多类时参数文件必须各自独立。
2. **类继承 `Step`**，给出 `definition` 字面量；至少包含 `id`、`version`、`kind`（operator/reader）、`title`、`category`、`contracts.inputs`、`contracts.output`。字面量意味着不能写 `title=make_title()` 这类运行时计算。
3. **`run(self, ctx, inputs) -> None` 是唯一执行入口**。参数从 `ctx.step_params` 读，产物通过 `ctx` 的方法登记；不在模块级做 I/O 或副作用，服务进程也不会 import 你的实现再执行。
4. **参数文件是 JSON Schema**（`additionalProperties: false`），可带 `x-ui-group`/`x-ui-order` 让 Inspector 分组排序；已保存的工作流保留自己的参数值，升级默认值不会静默改写旧工作流。
5. **受控报错用 `StepError`**（Reader 用 `ReaderError`）；不要 `print`、不要 `sys.exit`、不要写未声明的路径。错误类型决定引擎是否重试/是否保留部分产物。
6. **可选能力只在真正使用的那一项上声明**（流式、磁盘、GPU、并行、依赖），不用的字段直接省略——省略就是“不需要”，不会因此失去资格。

### 1.2 最小骨架

```python
from src.core import Form, StepError
from src.task.context import Context
from src.task.step.base import Step


class DemoStep(Step):
    provider = 'operon-core'
    parameters_file = 'demo.DemoStep.parameters.json'
    definition = {
        'protocol_version': 3,
        'id': 'demo', 'version': '1.0.0', 'kind': 'operator',
        'title': 'Demo', 'category': 'Data',
        'contracts': {'version': 1,
                      'inputs': [{'version': 1, 'numeric': False, 'info': {}}],
                      'output': {'mode': 'declare', 'schema': {}}},
    }

    def run(self, ctx: Context, inputs) -> None:
        name = ctx.step_params.get('output', self.name)
        result = Form(...)          # 计算；失败抛 StepError
        ctx[name] = result
```

其余字段（`description`、`dependencies`、`resources`、`supports_streaming` 等）按需追加，完整字段集合见 §4.2。

### 1.3 作者不用写的东西

- **不用写胶囊 manifest / asset lock / 五份摘要**：它们由 `operon capsule build` 从算子源码和参数自动生成，算子作者不接触。
- **不用手写注册表/索引**：`operator_index.json`、`reader_index.json` 由库构建脚本重建，注册时只读源码字节做 AST 校验。
- **不用写安装脚本**：依赖只声明，环境创建时才安装；注册与应用启动都不会装依赖。
- **不用为“扩展麻烦”担心**：新增算子不改引擎、不改协议版本；先按 §1.1 写三件套，再用 §4.4 的快速校验跑一遍即可。

## 2. 可选能力（按需声明，不声明 = 不用）

| 能力 | 字段 | 什么时候才需要 |
| --- | --- | --- |
| 流式输出 | `supports_streaming` / `stream_protocol` | 产出大到不适合整块驻留内存 |
| 磁盘输入 | `supports_disk_read` / `disk_protocol` | 输入是超大文件，需要边读边算 |
| 资源画像 | `resources.memory_modes` / `supports_cuda` / `estimate` | 需要 GPU 或想给调度器更准的内存估计 |
| 并行/标签 | `contracts.inputs[].parallel` / `labels` | 按样本/特征切分或要求标签对齐 |
| 运行依赖 | `dependencies` / `dependency_imports` | 需要第三方包（只声明，不安装） |
| 同包互斥 | `requires_siblings` / `excludes_siblings` | 与同包其他算子不能共存 |
| 最低 SDK | `minimum_sdk` | 用了较新的 SDK 能力 |

这些字段全部可选；内置包当前协议修订为 3.7，新算子通常只需要 `protocol_version: 3`，不必跟着改修订号。

## 3. 注册时自动校验什么（作者不需要手动跑）

`operon_sdk/declarations.py` 是协议 v3 的单一实现点：注册/绑定只做 AST 与字节校验，**只有 `load_class` 会 import 实现代码**。三条硬规则：

1. 每个类有独立参数 JSON；同一文件多个类时参数文件不得复用。
2. `definition` 必须是字面量，不能引用外部变量或调用函数。
3. 旧协议文档必须显式迁移（`operon migrate`），不会隐式升级。

自动检查还包括：未知 `definition` 字段直接报错（防止悄悄新增语义）、参数文件归属冲突、声明哈希/实现哈希/文档哈希漂移。插件安装的其他 provider 走同一套校验，不享有例外。

## 4. 技术要点

### 4.1 规模与文件形态

```text
library/seed/operator_index.json   1073 条算子索引
library/seed/reader_index.json      108 条 Reader 索引
library/seed/src/task/step/steps    1079 个 *.md、1079 个 *.parameters.json、1238 个 *.py
library/seed/src/reader/readers     111 个 *.md、120 个 *.py
library/seed/routes                 79 个模板目录
library/seed/operon/environments.json          20 个命名环境
library/seed/operon/builtin_packages.json      7 个内置包（protocol_version 3）
```

索引条数（1073/108）、Markdown 数（1079/111）和源文件数（1238/120）不是同一口径：索引只收录对外发布的算子/Reader，源码目录还包含 `_` 前缀公共模块（如 `_stats21_common.py`）和同一实现的多份文档。后文“算子数”均指索引口径（1073）；Reader 指 108。

索引按类别分布（43 类，最多 15 类）：Statistics 277、Machine Learning 255、Omics 93、Structure 60、Genome 54、Sequence 43、Quality Control 25、Epigenomics 24、Proteomics 19、Data 17、Population genetics 17、数据整理 16、Phylogenetics 16、Metagenomics 15、analysis 13，其余 28 类合计 129。`status` 分布：`generated` 903、`authored` 170；它只表示文档由生成器还是人工编写，**不是**可信度标记。

### 4.2 `definition` 关键字段

| 字段 | 含义 | 示例/约束 |
| --- | --- | --- |
| `protocol_version` / `protocol_revision` | 协议代与修订 | 必须为 3；内置包当前 revision 3.7 |
| `id` / `version` / `kind` | 身份 | `kind` ∈ operator/reader |
| `contracts` | 输入输出契约 | `version`、`inputs[{ndim,numeric,dims,labels,parallel}]`、`output{mode:declare|propagate, schema}` |
| `resources` | 运行资源 | `memory_modes:["full"]`、`supports_cuda`、`estimate:"estimate_memory"` |
| `dependencies` / `dependency_imports` | 运行依赖与导入名 | 仅声明；注册与应用启动不安装依赖 |
| `supports_streaming`/`stream_protocol`/`disk_protocol`/`supports_disk_read` | 大资源协议 | 由 SDK/引擎消费，见 §4.3 |
| `requires_siblings`/`excludes_siblings` | 同包互斥规则 | 插件/包安装时校验 |
| `minimum_sdk` | 最低 SDK 版本 | 内置包为 3.1.0 |

`contracts.output.mode` 有两类：`declare`（算子声明输出 schema）与 `propagate`（透传上游）。维度用参数名约束（`dims:[{"param":"sample_dim","default":"sample"}]`），因此同一算子可复用到不同维度命名的工作流。

### 4.3 执行边界

- **输入/输出形态**：`Form`（`src/core/forms`）是统一数据容器；Reader 产出 Form，算子消费/产出 Form。`ctx` 提供参数、输入、输出登记、进度与取消。
- **维度语义**：`contracts.inputs[].dims` 把维度映射到参数（如 `sample_dim`/`feature_dim`），引擎在图连接时推导；`labels`、`parallel` 用于标签对齐与并行切分。
- **执行隔离**：应用不会在服务进程 import 算子实现再执行；每个算子调用由 `operon/isolated_worker.py` 在独立依赖进程中完成，服务进程只持有冻结描述符。
- **内存/磁盘**：`resources.memory_modes` 声明可用模式（当前算子普遍为 `full`）；`estimate_memory` 供调度器估算；大文件通过 `supports_disk_read`/`disk_protocol` 走磁盘输入，`supports_streaming`/`stream_protocol` 走流式输出，引擎侧有紧急落盘。
- **错误类型**：`StepError`/`ReaderError` 是暴露给引擎的受控错误；异常分类决定是否可重试、是否产生部分产物。

### 4.4 加一个算子后怎么验证

1. 跑 `python3 scripts/guard_api.py`（路由声明）与 `python3 scripts/guard_release.py`（发布门禁）。
2. 跑 `python3 -m pytest tests/test_registry_fast_check.py -q` 验证注册/声明校验。
3. 需要重建索引时按 §6/§28 的库构建命令执行；不需要改 `operon/` 引擎代码。

## 5. Reader 库

`library/seed/src/reader/readers/` 有 120 个 Python 文件、111 份 Markdown、108 条索引，覆盖：

- 表格/矩阵：CSV/TSV、Excel、MTX/10x、HDF5、Parquet、AnnData 等（`_table_common.py` 统一成 Form）。
- 测序：FASTQ/FASTA、BAM/SAM、CRAM、BED/GFF/GTF、VCF、BigWig、Pairs/HiC（`_sequencing.py`、`_bam_common.py`、`_alignment_common.py`）。
- 结构/质谱/其他：PDB/mmCIF、AB1（Sanger 色谱）、mzML、GSEA 等（`_gsea_common.py`、`_encoder.py`）。

以 AB1 Reader 为例（`ab1_reader.py`）：解析 ABIF 目录项（名称/类型/元素大小/count/data offset），保留主碱基、质量值、峰位置与四条原始 trace，序列额外放入 `info['sequence']`，避免传给数值算子时丢信息；截断/越界用 `ReaderError` 拒绝。

Reader 与算子共享 `Step` 的声明协议（`kind: reader`），区别是 `run`/`read` 的入口签名与 `file_input` 声明。索引里 `kind` 均为 `reader`。

## 6. 加载、注册与插件边界

- **注册表**：`operon/registry.py`（及 `scripts/build_registry` 类工具）扫描源码目录，AST 解析 `definition`，写 `operator_index.json`/`reader_index.json`/`builtin_packages.json`；索引是前端目录、搜索与 MCP 的数据源。
- **绑定**：`operon_sdk.declarations.bind_class` 只做类对象绑定与描述符校验；`load_class` 才 import。`operon/packages.py`、`operon/plugins.py`、`operon/install_targets.py` 都遵循这条边界。
- **插件**：插件安装（`operon/plugins.py`）用 zip + 校验和 + 版本目录，安装成功创建新的“环境代”（generation）；运行中的作业保留原 generation，安装/升级不改变已有运行的可复现性。
- **迁移**：`operon migrate`/`migrate` 子命令做 v3 显式迁移（备份 + 写入），旧 wheel 需重建；`require_current_state` 会拒绝旧协议状态。
- **隔离执行**：`isolated_worker.py` 用 `Wire` 与父进程交换 `request.json`、以 `\x1eOperon:<dir>\x1f` 标记控制流；它先复核隔离实现与冻结描述符的 `id/version/resources` 一致，再执行 `read/read_to_disk/probe/estimate/run`；`disk_admission` 事件把磁盘写入配额回传给父进程。

## 7. routes 模板

`library/seed/routes/` 有 79 个模板目录，每个目录四个文件：

| 文件 | 内容 |
| --- | --- |
| `route.json` | 模板身份（`key`、`name`），例如 `{"key":"atac_qc","name":"ATAC-seq quality control"}` |
| `task.yaml` | 可执行任务：`sources`（输入路径/维度/标签/Reader）、`steps`（节点、算子、输入连接、参数）、`parameters_file` |
| `parameters.json` | 模板参数值与说明 |
| `README.md` | 使用说明 |

`task.yaml` 的 `sources` 明确每个输入的 `path`、`dims`、`labels`、`reader`；`steps` 里每个 step 的 `inputs` 引用上游输出，参数与算子参数 schema 对齐。模板不是“算子集合”，而是**带输入契约的可复现工作流**：打开模板会生成一张图，运行时按图绑定算子与 Reader。

## 8. 环境与依赖集合

`library/seed/operon/environments.json` 有 20 个命名环境；每个环境字段：

```json
"antifold": {
  "title": "AntiFold 抗体设计",
  "python": "3.11",
  "imports": ["antifold", "antifold.main"],
  "requirements": ["torch==2.3.1", ...],
  "no_deps": ["antifold==0.3.1"],
  "weights": [{"path": "antifold/trained_models/model.pt", "url": "..."}],
  "conda_packages": ["numpy=1.26", "scikit-learn=1.6"],
  "pip_wheels": ["biotite==0.38", "torch-geometric==2.4.0"],
  "notes": "AntiFold pins NumPy 1.26 / Torch 2.3.1 ..."
}
```

- `imports` 是做环境自检的导入名；`requirements` 是 pip 需求；`no_deps` 用于禁止解析依赖的包（例如二进制 wheel）。
- `weights` 声明模型权重下载地址；`notes` 记录互斥/已知问题。
- 环境选择在算子 `dependencies` 与 `provider` 之上；作业执行时按绑定的环境名进入对应 isolated 进程，不在共享解释器里混装（对比：无环境声明的算子跑共享 Operon 解释器）。

`builtin_packages.json` 是打包产物：`protocol_version: 3`，7 个包（`operon-core` 等），每个包含 `descriptors[]`（即冻结的算子描述符：id/version/entry_point/code_sha/declaration_sha/documentation/parameters_schema/contracts/resources/dependencies）。应用启动只信任这份冻结描述符，源码变更必须重新构建内置包，否则服务进程加载时 `verify_code` 会报哈希不匹配。

## 9. 算子库的测试与质量

- 单元/契约测试在第 2 代仓库的 `tests/`（协议冻结、路径语法、fixture 契约、SDK slice、版本一致性等）；算子索引/实现的一致性由注册表构建与 `builtin_packages.json` 哈希校验保证。
- `status: generated|authored` 只影响文档来源；`Limitations` 里明确写“生成文档未经独立科学审查”，这是产品必须保留的表述，不能因为功能上线而删除。
- 生态验证（108 个 Reader 的真实格式样例）不在本 checkout 的测试集内，属“未验证”项（见“已知缺口与风险”一节）。

---

# 第二编 应用

## 9.1 两种交付形式：整库 ZIP 与 provider wheel

算子库落地有两种交付物，构建、安装和生效范围不同。**整库**是“集装箱”，**wheel** 是“发行单元”。

**绑定粒度：算子级，不是路线级。** 路线/图里的每个算子步骤独立绑定 `provider` + `operator`
（例如 `acme-sc` 的 `roc-auc`），不同步骤可以来自不同 provider；`version` 必填且必须是 PEP 440 范围（如 `>=0.3,<0.4`，精确锁定时写 `==0.3.1`），
不允许省略；构建或运行时在已安装的 `(name, version)` 中选满足该范围的最高版本，并把解析出的精确版本与内容 digest 记入 capsule/运行元数据。
范围为空或没有满足版本时直接拒绝，不会静默漂移。不存在“整条路线绑定一个算子库”的字段。

**whl 构建前的源码形态（以 `acme-sc` 为例）：**

```
acme-sc/                         # 源码目录；构建后才有 dist/*.whl
├── pyproject.toml               # name = "acme-sc", version = "0.3.1"
└── acme_sc/
    ├── operon.json              # provider 清单（name/version/operators）
    ├── roc_auc.py               # @operon 定义，operator id = "roc-auc"
    └── train.py                 # @operon 定义，operator id = "train"
```

```json
{"schema": "operon.provider/1", "name": "acme-sc", "version": "0.3.1",
 "operators": [
   {"id": "roc-auc", "definition": "acme_sc.roc_auc:roc_auc"},
   {"id": "train",   "definition": "acme_sc.train:train"}]}
```

`operon plugin build acme-sc/` 生成 `dist/acme_sc-0.3.1-py3-none-any.whl`；安装后落在
`providers/acme-sc/0.3.1/`（只读、按 digest 记 generation）。`.oproute` 是同一源码树的
zip + 路线定义，`operators/<id>/operator.json` 逐个带 `provider`/`version`。

| 维度 | 整库 `.operon-library.zip` | provider wheel `.whl` |
| --- | --- | --- |
| 产物 | `library.json` + `wheels/*.whl` + 校验和 | 单个 wheel，内嵌 `operon.json` 清单 |
| 构建 | `registry build` → `python -I scripts/release_library.py --source library/seed --output build/library --tag library-vX.Y.Z` | `operon plugin init` → 实现 → `operon plugin build` |
| 内容 | 整个 catalogue（operators/readers/routes/packages） | 一个或一组 entry point |
| 安装入口 | `POST /api/v1/libraries/install`（path/zip）、`operon plugin install <zip>` | `operon plugin install <whl>`（CLI/本地插件管理器；6.0.0 HTTP 面没有 wheel 路由） |
| 安装语义 | 并列分支（equal-status branches），整库登记；operator/Reader id 全局唯一，与已装库重复抛 `LibraryConflict` 拒绝 | 追加一个 provider generation，可单库 enable/disable/remove |
| 适用 | 部署方自持完整目录（官方库、离线镜像） | 第三方扩展、单算子/Reader 增量 |

### 9.1.1 provider wheel 的构建与安装（推荐给扩展作者）

1. 生成骨架：`operon plugin init my-scale --template operator`（或 `--template reader`）。目录含 `pyproject.toml`（entry-point 指向 `operon.operators` / `operon.readers`）、模块 `__init__.py`（`definition`、`parameters_file`、`localization_file`、`compute()`）、`parameters.json`、`localization.json`、`__init__.md`。
2. 实现 `compute(inputs, params, context)`，参数默认值改 `parameters.json`，文案改 `localization.json`，说明改 `__init__.md`；`definition` 的输入/输出契约就是注册时校验和运行时调度的依据。
3. 静态检查：`operon plugin check <dir>`；跑自带测试：`operon plugin test <dir>`（等价 `pytest tests`）。
4. 出包：`operon plugin build <dir>` → `dist/<package>-<version>-py3-none-any.whl`，同时把 `operon.json` 清单内嵌进 wheel（更新 RECORD 哈希）并在源码目录生成 `operon-plugin.json`。
5. 安装：`operon plugin install dist/<package>-<version>-py3-none-any.whl`；之后 `operon plugin list` / `disable` / `remove` 管理 provider generation。

约束：wheel 的 `dependencies` 必须声明兼容的 `operon-studio` 版本区间；构建用 `python -m build`，不需要安装器。6.0.0 的 HTTP API 只暴露库安装端点，wheel 安装走 CLI/本地插件管理器。

### 9.1.2 整库的构建与安装

1. 在 seed 树准备 `operators/`、`readers/`、`routes/`、`packages/` 与 `library.json`，先跑 `registry build` 生成索引。
2. 用**已安装的正式版本应用**执行 `python -I scripts/release_library.py --source library/seed --output build/library --tag library-vX.Y.Z`；脚本拒绝 editable 安装和不同引擎版本，并校验 `minimum_application` 是已发布版本。
3. 产物经 `scripts/verify_library_release.py` 校验后分发；安装用 `POST /api/v1/libraries/install` 或 `operon plugin install <zip>`。
4. 安装后库作为并列分支登记到 profile 的 library state；`operon plugin list` 可看到分支与来源。第三方整库只有在“自持整个 catalogue”时才建议使用，复用官方 id 会被冲突拒绝。

### 9.1.3 注册进指定库

- 整库：注册发生在**安装**时（整库登记为分支），没有逐算子注册 API；库内 `id` 是全局命名空间，重复即拒绝。
- wheel：注册发生在**安装 wheel** 时，entry point 生成 provider generation；启用/禁用/移除均按 generation 生效。
- 两者都要求 `definition` 通过协议校验（`protocol_version`、`contracts`、`parameters_schema`、资源声明）；不通过则安装失败，不会留下半注册状态。

> 已知文档偏差：`docs/library_extensions.md §7` 仍写“整库替换”，与代码的并列分支 + 冲突拒绝不一致，已列入文档审计修复项。

## 10. 系统总览

```
┌──────────────────────────── Windows 桌面 ────────────────────────────┐
│ OperonStudio.exe (C# WebView2)                                        │
│   ├─ 内嵌前端（React/TS，117 个源文件）                               │
│   └─ 启动/守护 Python 服务（localhost 回环 + 令牌桥）                 │
│         ├─ 本地应用服务（FastAPI，src/web + operon/control_api.py）    │
│         ├─ 执行引擎（operon/engine，状态机 + 事件 + 恢复）              │
│         ├─ 算子执行器（isolated_worker：每个算子/Reader 独立进程）      │
│         └─ 可选：远端服务器（operon/remote/server.py，Linux）           │
│                  └─ 集群调度（operon/cluster，Postgres + daemon）      │
└───────────────────────────────────────────────────────────────────────┘
```

三种运行形态：

1. **桌面**：`OperonStudio.exe` 拉起服务与 WebView2，打开本地 UI；单用户、本机文件、多树租约。
2. **无窗口服务**：`operon serve` 起 API（供 MCP/脚本/远端客户端调用）。
3. **远端服务器**：Linux 主机上 `operon/remote/server.py` 托管工作区与执行；桌面通过 remote client 连接；多工作区集群由 `operon/cluster` 调度。


## 10.1 架构 2.5：固定根、树、回执、评分与池

6.0.0 的执行单元从「一个安装 = 一个进程」改为「固定根（fixed root）+ 多棵树（tree）」。设计
文档 `docs/design/sandbox-capsule.md` §4/§7/§13/§14 与本报告同源；协议 `RECEIPT-STATE-v1`
2.5、`REMOTE-CAPSULE-v1` 2.5 定义线上格式。

固定根布局（同一个用户的数据平面）：

| 路径 | 内容 | 生命周期 |
| --- | --- | --- |
| `versions/<APP_VERSION>-<tree_fp>/` | 一棵树：代码、槽、私有解释器、`.operon-install.json` | 安装新增；永不自动删除 |
| `current` | 指向当前树（junction/switch） | 升级时切换 |
| `trees.json` | 树注册表：tree_fp、version、payload_sha256、install_uuid、state(active/retired/revoked)、exposed_port、capabilities、node_ids、installed_at/last_used_at | 安装器已写 `active`；升级把被替换树标 `retired`（`RegisterTree` 定义 `installer/InstallEngine.cs:1700`，退休循环 `:1724-1736`，调用 `:621`）；`tree forget --delete` 在 `operon/tree_cli.py` |
| `run/<tree_fp>.json` | 运行中树的端点（动态端口、状态、能力、余量） | `TreeRegistry.publish` 写/删（`operon/tree_registry.py:150-175`，`tree_cli.py:55/:59` 调用）；桌面 `serve` 尚未接入 |
| `data/` | 固定根级数据：设置、日志、历史、初始化标记、安装回执 `installation.json` | 跨树共享，升级不变 |
| `assets/` | 资产仓库（解释器、依赖集合、资源、索引） | 跨树共享 |
| `pool/logs/`、`pool/state/` | 池解释器运行日志、环境安装状态/进度 | 设计路径；代码中无写入方 |
| `workspace/` | 用户工作区（sandboxes、`.studio/`） | 不属于任何树 |

`tree_fp = "tf-" + sha256("tree-v1\n" + machine_id + "\n" + install_uuid)[:32]`（install_uuid 每次安装新生成；因此同版本重装也是一棵新树）；
目录名为 `<APP_VERSION>-<tree_fp>`。已提交安装器从**目录名**推导 tree_fp
（`name[(name.IndexOf('-') + 1)..]`，`installer/InstallEngine.cs:1662`），`TreeRegistry.compute_tree_fp`
用另一套 64-hex 公式；两者已统一为 `tf- + sha256("tree-v1\n" + machine_id + "\n" + install_uuid)[:32]`（见下表）。`machine_id` 在固定根创建时生成并跨重装保留。

树的生命周期（设计，D19）：`active`（可运行，发布端点）→ `retired`（升级成功后的旧树；不删、可
re-activate、仍可运行旧沙箱）→ `revoked`（仅显式操作）。`tree forget --delete <tree_fp>` 是
设计上唯一的删除路径，且要求该树无活动租约。安装/升级只新增树，**不删除**任何旧树；卸载只删调用它的那棵树与注册条目，其他树与数据保留。

并发模型已落地：`RegisterTree` 只写新条目 `active`，安装/升级不编辑旧树内容，只把被替换的树标为 `retired`；升级/显式操作可把旧树标
`retired`；`Uninstall` 只删调用它的树并清理该条目，其他树与数据保留；`tree forget --delete` 在
`operon/tree_cli.py`（`tests/test_tree_cli.py` 10 passed）。逐项状态见下表。

回执与执行者（设计）：沙箱回执 `events.log` 只有 executor 树可读写；每行带
`origin/executor/node_id/signature`，链式 `prev_sha256`。owner 树（包括同一固定根下的
另一棵树）不直接读该文件；executor 把回执写进自己应用树的 `data/history/runs/<run_id>/`，owner 只取按沙箱过滤的 `receipt_delta`；
用登记过的 executor 公钥验签，再按 `origin` 过滤、合并进自己的历史。回执字段、状态机、
租约与恢复算法在 `protocols/RECEIPT-STATE-v1.md` §2–§6。
已提交的 `operon/capsule/receipt.py` 实现了 executor-only 读取（`read_executor_receipts`，:82）
与 owner 合并（`owner_merge`，:113），但除测试外没有服务/引擎/远端/CLI 调用方，owner 侧也没有
网络取 `receipt_delta` 的实现。

评分与选择（设计）：`env_score` 不发布、不缓存——owner 在提交时把沙箱的环境需求（平台、解释器、
依赖、资源）通过 `env_score_query` 发给候选 executor，按覆盖度算 0..1；`compute_score` 是
发布时的余量采样 `min(headroom)`（free cpu / free mem / 允许并发），随时变化。排序键为
`env_score` → `compute_score` → 最近成功运行；代理（向应用进程转发算子输入输出、在本机
执行的执行者）必须是真实任务的目标。
已提交的 `operon/scheduling.py` 只有纯函数 `environment_score`(:21)、`rank`(:38)、
`choose_proxy`(:43) 与单测；`env_score_query` 已定义（scheduling.py:99）、暂无运行时调用方，`choose_proxy` 无调用方。

池（`operon/pool_service.py`）是固定根的服务，不是树：它只做下载、准入、出池挑选与环境静态
组装测试，不执行算子本身；运行时把作业分派给 workspace 的 JobService（`pool_service.py:78`
`MultiWorkspaceExecutor`），由外部树的任务触发。`pool/logs/`、`pool/state/` 在代码中没有写入方，
是设计路径。

与 2.4 的差异（迁移时必读）：

| 维度 | 2.4 / 5.x | 2.5 / 6.0.0 |
| --- | --- | --- |
| 安装 | 单树，替换旧版本 | 多树共存，新增树 + 切 current |
| 旧版本 | 升级成功后删除 | 标记 `retired`，永不删除（`RegisterTree` 退休循环，`installer/InstallEngine.cs:1724-1736`） |
| 单实例 | 机器级租约 | 无机器级租约，仅 per-sandbox lease；桌面保留 per-profile 单实例互斥（`desktop/Program.cs:70`），同一固定根并发多树需非桌面 `serve` + 不同端口（未验证） |
| 回执 | owner 与 executor 共读 | executor 私有，owner 走签名流 |
| 评分 | 静态能力 | env 查询 + 动态余量 |
| 池 | 执行者 | 只准入/下载，不执行 |

**2.5 设计 vs 已提交代码（`3a588dc92`）**

| 机制 | 设计（D19） | 已提交代码 | 状态 |
| --- | --- | --- | --- |
| 安装/升级 | 新增树、切 `current`、旧树标 `retired`、永不删除 | `RegisterTree` 写新条目并把被替换的 current 标 `retired`（`installer/InstallEngine.cs:1700/1724-1736`） | 已实现（native 106 PASS） |
| 卸载 | 删被卸载树；其他树与数据全保留；`tree forget --delete` 可删指定树 | `Uninstall` 先迁移环境，再 `RemoveInstalledTree(root, receipt)` 删除 `current` 指向的树并 `UnregisterTree` 从 `trees.json` 移除条目；快捷方式/注册项/uninstaller/locator 清理；`--purge-data` 才删 `data/` | 已实现（native 106 PASS） |
| 回执 | executor 私有，owner 走签名流合并 | `operon/capsule/receipt.py` 有 executor-only 读取与 `owner_merge`；无运行时调用方 | 模块已实现，未接入 |
| 评分 | `env_score_query` + `compute_score` 排序 | `operon/scheduling.py` 纯函数 + 单测；有 `env_score_query`(:99)，无运行时调用方、无 `choose_proxy` 调用方 | 未接入 |
| 端点 | 进程启动写 `run/<tree_fp>.json`、退出删 | `tree_cli activate` 调 `TreeRegistry.publish` 写/删端点；桌面 `serve` 尚未调用 | 部分 |
| 树注册表 | 双读兼容 | 安装器与 Python 都写 `operon-trees/1` 嵌套 map；Python 兼容旧 list/flat map；`tree_fp` 公式一致 | 已统一（写侧 schema 名仍各用各的） |
| `tree` CLI | `tree forget --delete` | `operon/tree_cli.py` 提供 `tree forget --delete`（`tests/test_tree_cli.py` 10 passed） | 已实现 |

## 10.2 树网络：树与树怎么说话（设计 vs 代码）

**地址与身份。** 每棵树安装时得到 `tree_fp`（安装器与 `operon/tree_registry.py` 统一为 `tf-`+`sha256(machine_id+install_uuid)[:32]`；
Python 读安装器的 `operon-trees/1` 与自身 `trees/1` 两种 schema，共用嵌套 map）。树启动时在 `run/<tree_fp>.json` 发布 `{endpoint, pid,
started_at, capabilities, headroom, env_versions}`；owner 通过 `trees.json` + `run/` 发现对端，
不需要中心服务。

**一次执行（模型已实现，HTTP 路由未接线）。** owner：①按沙箱声明的依赖/资源对每棵树调用
`environment_score`（byte 覆盖率）并采样 `compute_score`，`total=env×compute`；②选中的 executor
或其代理收到 `capsule.transfer` 与 `execution.start{origin, executor_tree_fp, node_id?}`；
③executor 用自己槽里的 SDK/解释器跑，事件写自己的 `events.log`（`executed_by`=tree_fp），并推
`receipt_delta{origin, executor, lines, signature}`；④owner 验签、验链、只接受
`origin=自己` 的行并合并到本树历史；⑤代理只做转发，但它自己也执行时同样写自己的回执。

**读隔离。** executor 的 `events.log` 只有 executor 可读（`capsule.receipt.read_executor_receipts`
对非 executor 抛 `receipt_reader_not_executor`）；owner 侧历史来自网络增量，不读对端文件。
同固定根的两棵树因此仍然是网络关系，不是文件共享。

**沙箱服务器 = 执行中的树。** Linux 上同一应用的 `ui:false` 版本：HTTP/MCP、API、算子库、沙箱、
环境、回执、代理、池全部相同，只是无桌面窗口；不存在单独的 server build。

**pool（未实现）。** 固定根下的懒服务：外部任务触发下载/准入，装好环境后写
`pool/state/<env>.json` 与 `pool/logs/<task>.log`，同根各树可读；它从不执行任务。

## 10.3 执行器回执与池互操作（2.5 实现）

- **回执只发本沙箱**：`operon/capsule/receipt.py` 把 `sandbox_id` 纳入签名域；`executor_stream(events, sandbox_id)` 只挑本沙箱的行；`owner_merge(events, origin, keys, sandbox_id=...)` 验签后再次按 `origin` 与 `sandbox_id` 过滤，即使某行签名有效、属于别的沙箱也丢弃。executor 提交时只发送本沙箱的增量行与结果，owner 只读自己的沙箱，不共享执行目录。
- **代理只看算力余量**：`operon/scheduling.py` 的 `compute_score` 由发布时的 `headroom`（空闲 CPU/内存/并发）算成 0..1，`rank` 只按余量排序，`choose_proxy` 跳过余量 0 的树；`environment_score/missing_bytes/env_score_query` 只作为只读信息显示“依赖缺多少、环境几分”，绝不把依赖/资源不足的树选成代理。
- **池可跨树**：`operon/pool_link.py` 允许任一相连的树对 peer 的固定根执行 `prepare`（按缺失组件写 `pool/state/<task>.json` 与 `pool/logs/<task>.log`）和 `status` 查询；池只下载/准入，不执行任务；`tests/test_pool_link.py` 覆盖跨树 prepare/state 与空请求拒绝。
- **状态**：`tests/test_receipt_chain.py`、`test_scheduling.py`、`test_pool_link.py` 共 17 passed；`tree_cli`/`tree_registry` 23 passed。

## 11. 桌面壳

`desktop/` 13 个 C# 文件（不含构建产物）：

| 文件 | 职责 |
| --- | --- |
| `Program.cs` | 入口：解析 `--profile-dir`、多树检查、启动服务、打开窗口 |
| `WebViewBootstrap.cs` | WebView2 初始化、导航、注入桥（`window.__OPERON__` 类似） |
| `ProcessLifetime.cs` | 子进程生命周期/退出清理 |
| `RuntimeLocator.cs` / `RuntimePreferences.cs` / `RuntimeSelectionDialog.cs` | 解释器/运行时定位、偏好与选择对话框 |
| `IsolatedEnvironment.cs` | 隔离环境处理（桌面侧） |
| `Autostart.cs` | 开机自启注册 |
| `ShortcutRepair.cs` | 快捷方式修复 |
| `DesktopLog.cs` | 桌面日志 |
| `OperonStudio.csproj` / `app.manifest` / `operon-desktop.json` | 构建与清单 |

设计要点：桌面壳不承载业务逻辑（业务在 Python 服务），只做窗口、进程与本地化外壳；因此 `operon serve` 与桌面是同一套 API，MCP/脚本/远端共享语义。

## 12. 前端

`frontend/src` 有 117 个 `.ts/.tsx` 源文件、46 个测试文件；技术栈 React + TypeScript + Vite + `@xyflow/react`（画布）+ Vitest + Tailwind 4。

主要能力（按组件名）：

| 领域 | 组件/模块 |
| --- | --- |
| 画布/图 | `App.tsx`、`WorkflowNode.tsx`、`WorkflowEdge.tsx`、`nodeLayout.ts`、`graph.ts`、`editing.ts` |
| 算子/库 | `LibraryCatalog.tsx`、`LibrarySection.tsx`、`AddOperators.tsx`、`OperatorArtwork.tsx`、`operatorCatalog.ts`、`operatorPresentation.ts` |
| 计划/运行 | `PlanPanel.tsx`、`PlanRunResults.tsx`、`planState.ts`、`planTypes.ts`、`execution.ts`、`Results.tsx` |
| 结果查看 | `ResultViewers.tsx`、`FigureOutputs.tsx`、`viewerTypes.ts`、`viewerSettings` |
| 远端 | `RemotePanel.tsx`、`remoteApi.ts`、`RemoteLibraryPanel.tsx` |
| 设置 | `SettingsPage.tsx`、`ConcurrencySettings.tsx`、`ExecutionSettings.tsx`、`Appearance/Language/Viewer/UpdatesSection` |
| Agent/MCP | `AgentPanel.tsx`、`agentBridge.ts`、`agentTransport.ts` |
| 大资源/存储 | `LargeResourceSection.tsx`、`StorageFilePicker.tsx`、`storageTypes.ts`、`largeResources.css` |
| 国际化 | `i18n/`、`localization.test.tsx`、`operatorLocalization.ts` |

前端只调用 `api.ts` 暴露的 HTTP 接口；文件选择、运行、取消、查看产物等都走后端权限 actor 检查（`bridge.actor(request, 'context'|'run')`），UI 不直连文件系统。

## 13. 应用服务与 API

`src/web` 32 个模块、11,832 行（`service.py` 2400、`resource_api.py` 2225、`execution.py` 1335、`remote_service.py` 1252、`environment_api.py` 986…），与 `operon/control_api.py`（`guard_api.py` 计 133 条声明路由）共同构成应用面。

路由分组（`/api/v1/*` 前缀计数，合计 133）：

| 前缀 | 数量 | 作用 |
| --- | ---: | --- |
| `/remotes` | 36 | 远端主机/服务器/库/安装/传输 |
| `/jobs` | 16 | 作业生命周期、事件、日志、产物、查看器 |
| `/workflows` | 9 | 保存/加载工作流 |
| `/large-resources` | 7 | 大资源上传/下载/引用 |
| `/workspace` | 5 | 工作区/会话 |
| `/updates`、`/libraries`、`/routes`、`/plugins` | 4 各 | 更新、库导入/恢复、route 模板、插件 |
| `/environments`、`/operators`、`/scripts` | 3 各 | 环境、算子目录、脚本 |
| `/settings`、`/guides`、`/engine`、`/preferences`、`/library`、`/route-collections`、`/graphs`、`/execution`、`/service` | 2 各 | 配置、指南、引擎、视图、库、集合、图、执行、服务状态 |
| `/capabilities`、`/environment`、`/tasks`、`/openapi.json`、`/resources`、`/version`、`/contracts` | 1 各 | 能力、环境、任务、OpenAPI、资源、版本、契约 |
| `/trees`、`/receipts`、`/pool` | 4、3、3 | 树注册与生命周期（list/show/state/forget）、executor 回执 delta 合并与按 run 查询 |

另有 viewer 专用路由（`operon/viewer_api.py`）：`GET /api/v1/viewers`、`POST /viewers/default`、`POST /viewers/{viewer}/configure`、`GET /jobs/{job}/artifacts/{artifact}/viewers`、`POST .../prepare-viewer`、`POST .../open-viewer`；启动外部查看器需要 run 权限。

本地服务只绑定回环地址，请求经桌面桥/会话令牌进入；MCP 与 CLI 使用同一 HTTP API，不绕过权限。

## 14. 执行引擎

`operon/engine/` 24 个 `.py`（23 个引擎模块 + `__init__.py`）：

| 模块 | 职责 |
| --- | --- |
| `dag.py` | 图结构、拓扑排序、节点/边合法性 |
| `contracts.py` | 计划/绑定/事件的契约模型 |
| `coordinator.py` | 计划协调（提交、派生 attempt） |
| `facade.py` | 对外门面（编译、提交、状态、事件、恢复） |
| `executor.py` | `Executor` 协议（launch/poll/cancel/reconcile）与 `ProcessExecutor` |
| `supervisor.py` | 子进程监督：`LaunchSpec`、`LaunchReceipt`、`StopReceipt`、进程树退出 |
| `state.py` | `StateStore`：事务、epoch CAS、pool/coordinator 租约、提交容量 |
| `recovery.py` | 崩溃恢复：扫描未完成 attempt/锚点，决定重跑/续跑 |
| `resume.py` | 续跑资格：`execution_identity`、`cache_key`、产物校验、`ResumePlanner` |
| `policy.py` | 重试/超时/容量策略 |
| （应用层）`src/web/execution_plan.py` | 图 → 计划（不属于引擎包） |
| `events.py` | 追加事件序列（订阅/回放） |
| `artifacts.py` / `resources.py` / `retention.py` | 产物登记、资源配额、保留策略 |
| `cache_environment.py` / `environment.py` | 环境解析与缓存 |
| `admission_limits.py` / `budget.py` / `telemetry.py` / `control.py` / `channels.py` / `transport.py` / `fs.py` | 准入、预算、遥测、控制面、通道、传输、文件系统抽象 |

执行时序（简化）：

```
图编译 → 计划（plan）→ 绑定（binding：算子描述符 + 环境 + 输入路径）
  → 提交（submit：StateStore 事务建 run/attempt，写事件）
  → 调度（coordinator/scheduler 选执行器）
  → 启动（ProcessExecutor → supervised 子进程 → isolated_worker 内跑算子）
  → 事件/回执 → 成功后登记产物、更新状态；失败按策略重试/标记
  → 崩溃后 RecoveryReport.recover + resume 判定
```

关键属性：

- **状态机 + 事件溯源**：状态变更写事件；UI/MCP/CLI 读事件与快照，不直接读内部内存。
- **租约与 fencing**：`StateStore` 用 epoch CAS、coordinator 租约、heartbeat，避免双主/split-brain（集群模式下更关键）。
- **恢复**：`recovery.py` 启动时 reconcile 未完成 attempt；`resume.py` 仅在产物哈希匹配、身份一致时续跑，否则重跑。
- **隔离**：执行器不 import 算子；isolated worker 独立进程 + 独立环境，stdout 重定向到 stderr，控制流用标记协议。
- **配额**：磁盘/内存准入（`admission_limits`、`budget`）在执行前检查，写盘事件回传（emergency spill）。

## 15. 作业、事件、产物与查看器

- 作业（job/run）由 `/api/v1/jobs/*` 管理：状态、事件分页、attempt 列表、日志（offset/max_bytes）、产物清单、取消、导出。
- 产物由引擎登记（路径/哈希/大小/类型），前端 `Results/ResultViewers` 根据 viewer 注册表选择内置或外部查看器；外部查看器需显式配置路径与 run 权限。
- 大资源（`/api/v1/large-resources`）：上传/下载/引用；支持磁盘模式与流模式；资源不足时引擎做紧急落盘（设计目标；见“已知缺口与风险”一节）。
- 产物绑定到 attempt：同一节点重跑产生新 attempt，旧产物保留到保留策略清理；缓存键包含图/算子/参数/环境/输入哈希。

## 16. 远端

`operon/remote/` 11 个模块、约 4,561 行：

| 模块 | 职责 |
| --- | --- |
| `client.py` | 桌面/客户端：连接、认证、请求远端 API |
| `server.py` | 远端服务器：工作区托管、作业服务、库/传输端点 |
| `handshake.py` | 版本/能力握手（`ManifestHandshake`、`runtime_compatible`） |
| `protocol.py` | 传输协议消息/错误定义 |
| `library.py` | 远端算子库同步/安装 |
| `mirror.py` | 镜像/缓存 |
| `transfers.py` | 分块传输：begin/chunk/token/scan/copy_alias/materialize/dispatch |
| `install_linux.py` | Linux 主机安装/自检 |
| `provision.py` | 远程供给：`Shell`、`locate`、`provision`、`_retire_old_servers` |
| `installation.py` | 安装描述与路径 |
| `__init__.py` | 导出 |

当前远端是“服务器托管工作区 + 传输 + 库同步”的实现；6.0 设计的 capsule/远端执行协议（REMOTE-CAPSULE-v1）在协议层已冻结，但运行时接入按路线图在 6.1.0（见“已知缺口与风险”一节）。

## 17. 集群

`operon/cluster/` 13 个顶层模块、3,117 行；另有 `executors/` 4 个文件，全部 17 个 `.py` / 3,629 行：

- `daemon.py`：集群守护（注册主机、心跳、领取任务）。
- `host.py` / `scheduler.py` / `placement.py`：主机资源、调度、放置策略。
- `postgres.py` / `repository.py` / `migrations/0001_cluster.sql`：Postgres 持久化（作业、主机、租约、回执）。
- `executors/`：执行器封装；`receipts.py` 回执模型；`prepared_bindings.py`/`artifact_bindings.py` 绑定；`invocation.py` 调用；`service.py` 服务入口。
- 集群模式是可选依赖（`psycopg[binary]`、`psycopg-pool`），桌面单机不需要 Postgres。

## 18. MCP 与 Agent

`operon/mcp_server.py` 暴露 151 个 `operon_*` 工具（MCP server），覆盖：

- 入门/上下文：`operon_guide`、`operon_sessions`、`operon_context`、`operon_catalog`。
- 目录/算子：`operon_operator_search`、`operon_operator_describe`、`operon_workflows`、`operon_workflow_save/prepare/check_environment/prepare_environment`。
- 计划/运行：`operon_plan_compile/submit/status/events/attempts/artifacts/logs/cancel/export*`。
- 环境/资源：`operon_environments*`、`operon_environment_*`、资源相关工具。
- 另含 prompt（bootstrap）与 resource（`operon://bootstrap`）。

MCP 与 CLI、前端同用 HTTP API；工具调用带 actor 权限（context/run），不能绕过服务端校验。

## 19. CLI

`operon` 入口（`pyproject` scripts）有 32 个可见子命令（另含隐藏 `tree`；`cli.py:986-988`）：

```text
help/guide  bootstrap  serve  service  migrate  registry  sessions  context  operators  workflow
environment  resources  engine  pool  script  graph  events  run  jobs  artifacts
viewers  servers  storage  plan  plugin  library  routes  schema  browse  mcp  capabilities  canvas
```

CLI 是“无 GUI 的操作面”：`serve` 起服务；`run/plan` 提交作业；`environment` 检查/准备/修复环境；`registry` 建索引；`migrate` 做协议迁移；`mcp` 起 MCP；`storage/viewers` 管理大资源与查看器。所有命令最终调用同一服务层，不单独实现业务。

## 20. 安装、更新与卸载（2.5）

入口：`installer/InstallEngine.cs` 的 `InstallEngine`。安装先从固定根候选（默认
`%LOCALAPPDATA%\Programs\Operon Studio`，`--install-dir` 可改）读取或创建
`data/machine_id`，计算 `tree_fp = "tf-" + sha256("tree-v1\n" + machine_id + "\n" + install_uuid)[:32]`，把 payload
解包到暂存目录、校验 `SHA256SUMS`/包清单，随后写入 `versions/<version>-<tree_fp>/`：

1. 写根回执 `data/installation.json`（`ReceiptPath(root)`，`InstallEngine.cs:106`）与树内
   `.operon-install.json`（`:482`）；回执**不在**版本树内。
2. 补丁/重建 `current` junction（失败回滚旧 current）；首次安装创建稳定 workspace 的兄弟目录并写
   根 locator `operon-install.json`（`:108`）。
3. `RegisterTree`（定义 `:1700`，退休循环 `:1724-1736`）在 `trees.json` 追加一条 `active` 条目（schema
   `operon-trees/1`，字段 tree_fp/version/payload_sha256/install_uuid/app_root/installed_at/
   last_used_at/exposed_port/capabilities/node_ids）；**把被替换的 current 条目标 `retired`**（旧条目保留、可 re-activate）。
4. 注册根卸载器 `%ROOT%\Operon_Uninstall.exe`（`:582`，不是树内）、开始菜单/桌面快捷方式
   （每个快捷方式固定 `--profile-dir`）与卸载注册项。
5. `run/<tree_fp>.json` 由 `TreeRegistry.publish` 在 `tree_cli activate/stop` 写/删；桌面 `serve` 尚未调用（`operon/tree_registry.py:150-175`）
   （`TreeRegistry._publish_endpoint` 只在注册时调用，且无运行时 importer）。
6. 已提交安装器**不删除**任何旧树：升级新增树并切 `current`，被替换的 current 条目标 `retired`；旧树文件保留、可 re-activate。

失败语义：暂存区、半安装树与新增注册项全部回滚；旧树、旧 `current`、旧 locator 保持不变。

卸载（`:815–897`）：停该树进程；先把 library 与 environments 迁到稳定位置（失败即中止）；删快捷
方式、卸载注册项、根卸载器与 locator；只有 `--purge-data` 才删 `data/`。只删调用它的那棵树与 `trees.json` 条目，其他 `versions/` 目录与树条目保留。日志写“用户档案、路线、数据和任务记录均已保留”。设计中的
`tree forget --delete <tree_fp>` 由 `operon/tree_cli.py` 的 `forget` 实现（已提交，`tests/test_tree_cli.py` 10 passed）；

更新走 GitHub Release：`GET /api/v1/updates/check` 读 release 元数据与 `SHA256SUMS`，
`POST /api/v1/updates/apply` 下载、校验、静默运行安装器（同一固定根新增树并切 current）；
代理配置来自 `settings.network`（http/https/no_proxy），下载与更新使用同一出口。

更新走 GitHub Release：`GET /api/v1/updates/check` 读 release 元数据与 `SHA256SUMS`，
`POST /api/v1/updates/apply` 下载、校验、静默运行安装器（同一固定根新增树并切 current）；
代理配置来自 `settings.network`（http/https/no_proxy），下载与更新使用同一出口。

## 21. 存储与配置

- **配置/画像**：profile 目录保存设置、插件、日志与本地状态；`--profile-dir` 可指向显式目录。
- **工作区**：用户数据（工作流、作业、缓存、产物）在 workspace；`.studio/` 保存作业/提交/配置；删除/升级应用不影响 workspace。
- **环境**：每个命名环境独立目录与锁（`environment.lock.json`）；解释器/依赖/资源可复现。
- **数据库**：单机用文件 + SQLite/状态文件；集群用 Postgres（schema `operon/cluster/migrations/0001_cluster.sql`）。
- **日志**：当前已知缺口——作业/环境日志未全部落到 `data/logs`，`/jobs/{job}/logs` 可能返回空（见“已知缺口与风险”一节）。

## 22. 安全模型

- **网络面**：本地服务只绑回环；桌面桥做会话令牌；远端走 TLS/令牌（`remote/transfers.py` 的 token、`handshake` 的能力校验）。
- **权限 actor**：路由声明 `context`/`run` 权限；查看器启动、写文件、提交作业需 run；MCP/CLI 同样受限。
- **路径**：安装/解包/上传都做路径规范化与逃逸拒绝（`operon/capsule/paths.py` 的 V1–V6 语法、`..`/绝对路径/保留名/大小写冲突/长度限制）。
- **代码执行**：算子只在 isolated worker 的独立进程/环境中执行；插件安装有校验和与代际；服务进程不 import 不可信实现。
- **完整性**：协议 v3 描述符冻结（`code_sha`/`declaration_sha`/文档哈希）；协议 2.5 的签名链（继承 2.4 的 Ed25519/JCS）用于胶囊/资产，6.0 代码面以构建期哈希与门禁为主。
- **已知限制**：审批/签名机制在本 checkout 是 owner attestation（无密码学签名）；远端 token 与集群租约的真实攻击面尚未做渗透测试（见“已知缺口与风险”一节）。

---

## 23. 数据契约（跨模块）

| 契约 | 位置 | 用途 |
| --- | --- | --- |
| Protocol v3 描述符 | `operon_sdk/declarations.py`、`builtin_packages.json` | 算子/Reader 的身份、参数 schema、契约、依赖 |
| Form | `src/core/forms` | 引擎内统一数据容器（ndarray/labels/dims/info） |
| 计划/绑定 | `operon/engine/contracts.py`、`src/web/execution_plan.py` | 编译产物，提交/调度输入 |
| 事件 | `operon/engine/events.py` | 追加式运行事件 |
| 回执 | `operon/engine/state.py`、`cluster/receipts.py` | 状态机转换与集群回执 |
| 产物描述 | `operon/engine/artifacts.py`、`viewerTypes` | 结果文件/哈希/类型/查看器选择 |
| 环境锁 | `library/seed/operon/environments.json` + 运行期锁 | 可复现环境 |
| 胶囊清单（6.0 方向） | `docs/design/protocols/CAPSULE-MANIFEST-v1.md`、`operon/capsule/` | 可移植执行目录（M1/M2 已实现构建/校验，运行时接入未完成） |

## 24. 性能与容量

- **并发**：引擎有 pool/worker 准入（`admission_limits`、`pool_api`）；桌面默认按 CPU/内存并发，可在 `ConcurrencySettings` 调整。
- **内存估算**：算子 `estimate_memory` + `resources.memory_modes`；`full` 模式算子仍需声明工作集，调度器据此准入。
- **大文件**：磁盘输入/流式输出、紧急落盘；上传/下载分块（`remote/transfers.py`）。
- **容量结论**：本报告不做账户规模承诺；可验证的是自适应传输阈值（单流 <32 MiB 或带宽 <4 MiB/s 或 RTT >300 ms）与池/队列的准入约束。早期版本引用的账户规模数字没有 Operon 文档来源，已删除；账户规模压测未做（未验证）。

## 25. 测试与质量体系

| 层 | 内容 | 当前证据 |
| --- | --- | --- |
| 单元/契约 | `tests/test_*.py`（协议、路径、CF fixture、SDK slice、版本一致性、libraries restore、archive） | 2026-12-10 17:14 定向套件 **229 passed / 1 failed**（assets/capsule/CF/guards/tree/receipt/run_history/scheduling/pool/lease/plan_contract/version_consistency）（失败项 `tests/test_pool_service.py::test_workspace_restore_infers_version_scoped_library` 是旧断言，已随稳定根语义修正）；2 个 `environment_api` 用例在基线提交上同样失败，属预存在；全树 pytest 需联网依赖，未全量收集 |
| Guard | `scripts/guard_api.py`（133 条声明路由）、`guard_adversarial.py`（CF 夹具/拒绝套件）、`guard_release.py` | 三道 guard PASS |
| 原生 | `tests/native_setup`（安装/升级/卸载检查） | 本报告前复跑：`dotnet run --project tests/native_setup -c Release -- <fresh-dir>` → `PASS: 106 native installer checks` |
| 前端 | 46 个 vitest 测试文件 | 未在本次报告运行（环境依赖 npm） |
| 审计 | doc/plan/test/code 四类子代理审计 + 每轮修复 | r12–r17 共 20 余份（doc/plan/test/code；plan 线 r16 报告缺失，r17 已补齐），全部按「0 P0 且 0 P1」标准判定；r15/r16 的 P1 正在按本报告 §27.1 关闭，报告名见 `docs/coverage/audit-*-r1[2-6]-2026-12-10.md` |
| 变异证据 | 删 `paths.py` 保留名分支 → 路径测试变红；删 restore 路由 → guard_api 变红 | 已执行 |

- 用例口径：`docs/design/test-spec-desktop.md` 126 条 = 114 功能/契约 + 8 E2E（TC-DSK-330..337，§3.24）+ 1 E2E（TC-DSK-338，§3.23.1）+ 3 pool broker（§3.25）；`docs/design/test-spec-sandbox.md` 112 个用例 = 90 功能 + 22 回归/安全。

## 26. 已知缺口与风险（诚实清单）

1. **真实 E2E 未执行**：更新到 6.0.0、代理、算子库安装、MCP 连接、服务器连接、双端环境与真实任务（本地 11 + 远端 20，共 31；≥5GB link、双端运行）都还是测试文档，不是已跑证据；驱动 `scripts/e2e_desktop.py` 尚未实现，`scripts/verify_desktop.py` 只做 Windows 冒烟校验。
2. **日志落盘不完整**：`/jobs/{job}/logs` 依赖 event/log 存储；当前环境准备日志写 `data/logs` 的路径未全覆盖，UI 可能显示空。
3. **胶囊运行时未接入**：`operon/capsule/` 已有构建/校验代码与测试，但执行路径仍走现有 plan/worker；6.0 的 capsule 远端执行是 6.1.0 路线。
4. **文档与实现漂移**：算子索引/描述符哈希、CSV Reader 的 `builtin_packages.json` 在干净 clone 上出现 `CsvReader` 代码哈希不匹配（r11 审计），说明索引需要重建。
5. **远端/集群安全**：token、租约、传输的对抗性测试不足；集群依赖 Postgres，未做大规模压测。
6. **协议审批**：APPROVAL 是 owner attestation，不是密码学签名；审批提交与设计提交分离是门禁保证，不是不可抵赖。
7. **测试数量口径**：索引 1073 vs Markdown 1079、Reader 108 vs 111 的差异说明“目录里还有非索引文件”；如果对外宣称“每个算子都有文档”，需要先统一口径。

8. **`tree_fp`/schema 已统一**：安装器与 `operon/tree_registry.py` 都是
   `tf-`+`sha256("tree-v1" + machine_id + install_uuid)[:32]`；两边统一写
   `operon-trees/1` 嵌套 map；Python 只读时兼容旧 list/flat map，写侧统一 `operon-trees/1`。
9. **安装器卸载保留已验**：已删除 `RemoveManagedVersions` 调用；`dotnet build` 0 警告 0 错误，
   native 106 项 PASS（`PASS: 106 native installer checks`），卸载不再删除 `versions/`、`trees.json`、`data/`。
10. **树间 HTTP 部分接线**：`/api/v1/trees`、`/trees/{fp}`、`/trees/{fp}/state`、
    `/trees/{fp}/forget`、`/receipts/delta`、`/receipts/{run_id}` 已实现并有用例
    （`tests/test_tree_api.py`）；`transfer`、`execution.start`、树间执行、pool 的对外路由仍未接线。
    安装器尚未生成 executor 密钥（`public_key_b64` 由调用方补写），因此真实 `receipt_delta` 链路目前只在
    Python 测试内以夹具密钥验证。

## 27. 路线图（与冻结 D15 一致）

- **6.0.0（当前，截至 `5e389bd5095f` + 本轮树/回执端点）**：现有算子库 + 桌面/服务/引擎/远端/集群/MCP + 安装器。M1 资产仓库、M2 胶囊构建、M2.5 安装器与 2.5 多树并发模型（per-tree 租约、安装/升级不停服务、旧树标 `retired` 永不删除、卸载只删调用树、`tree forget --delete`）已提交于 `8109fbc17`；`receipt_delta` 合并、`env_score_query`、`run/<tree_fp>.json` 端点已接入 Python 侧，HTTP 路由接线见 §26/§10.1。四类审计仍各有 P1 在关闭中（§27.1），E2E 只有本机平台接口取证，九例全部 `not_run`；6.0.0 不能发。
- **6.0.1**：M3 槽运行时/Receipt、M4 能力面（M5 不在 6.0.1 内）。
- **6.1.0**：M5 远端增量（按 D15 拆分）。
- **6.1.0**：远端 capsule 执行、F4/F6 故障注入、双端 E2E 全量。

### 27.1 2026-12-10 16:00 审计与 E2E 实况

- 门禁：`check_protocol_status.py` PASS（2.5；审批/设计提交由门禁实时校验）；`check_version_consistency.py --strict` 一致；`guard_api` PASS（133 条声明路由）；native 安装器 `106 native installer checks` PASS。
- 2.5 并发模型已提交 `545f7a8d0`：`operon/run_lease.py` 为 per-tree 锁（同树重复启动报 `tree_instance_running`）；`scripts/install_maintenance.prune_versions` 只清 `.install-*`/`.prune-*`；安装器 `PrepareReplacement` 对 6.0 直接返回，`RegisterTree` 只把被替换的 current 标 `retired`；卸载只删调用树。
- 审计：r15/r16 的 doc/plan/test/code 四类均判 FAIL（无 P0 或少量 P0）；已在 `545f7a8d0`/`78c594dbf` 修掉 spec 机械损坏、计数 107→112、D19 卸载语义、`slot_state` 发明、SBX-100 路由、产物报告陈旧断言等。
- r17 审计已按当前 HEAD 派发并仍在运行（doc/plan/test/code），本轮修复（树/回执端点、schema 统一、spec 词修复）待其结论后统一提交并复审。
- 新增平台端点（工作树）：`GET /api/v1/trees`、`GET /trees/{tree_fp}`、`POST /trees/{tree_fp}/state`、`POST /trees/{tree_fp}/forget`（delete 需 `confirm==tree_fp`）、`POST /api/v1/receipts/delta`（按 `trees.json` 的 `public_key_b64` 验签、按 origin/sandbox 过滤、anchor 防截断）、`GET /receipts/{run_id}`。
- 真实 E2E 取证（Windows 宿主 `C:\OperonE2E\app`，6.0.0 本地服务）：`GET /api/v1/version` → 6.0.0、routes `adb456a5`；`updates/check` → GitHub 最新 5.13.5（无 v6.0.0 release）；算子库 `main-v2.2.5` 已装（1079 operators/110 readers/19 env，环境全 `missing`）；`PUT /api/v1/settings/network` 保存/回显成功；`ssh srv` 可达（CentOS 7）但无 python3。九例 E2E 仍全部 `not_run`。
- 结论不变：6.0.0 发布前提是四审计 0 P0/0 P1 且九例 E2E 有真实成功记录；当前均未满足，不得包装为已完成。

### 27.2 2026-12-10 17:35 r20 文档同步与代码修复

- 文档同步：HANDOVER §0/§9 更新到 r20，D1–D22、死代码行号、E2E 缺失环境说明修正；PRODUCT 路由表 `/trees` 与 `/pool` 计数修正为 133 的逐行和；中文设计的「升级删旧树」改为 `retired` 永不删除；沙箱 SBX-079 改为「卸载只删调用树」；RECEIPT 控制文件路径补 `.operon/`。
- 代码修复（工作树，待提交）：卸载按调用它的树删除并移除该树 `run/<tree_fp>.json` 端点；pool `admit` 按 content digest 幂等（同 id 不同 digest 报 `pool_asset_conflict`），`gc` 报告受 lease 保护的资产；`RunHistory` anchor 统一写 `capsule_id/epoch/holder`，并新增 `lease.json` 写入/释放。
- 仍需处理：native 套装复跑、审计 r21 复验、E2E 九例的真实环境。


## 28. 附录：证据与复核命令

```bash
cd <repo>
python3 - <<'EOF'
import json
o=json.load(open('library/seed/operator_index.json'))
r=json.load(open('library/seed/reader_index.json'))
print(len(o), len(r), len({x['category'] for x in o}))
EOF
ls library/seed/src/task/step/steps/*.py | wc -l
ls library/seed/routes | wc -l
ls frontend/src/*.tsx frontend/src/*.ts | wc -l
grep -c '@app\.' operon/control_api.py
grep -c '@server.tool' operon/mcp_server.py
python3 -m pytest tests/test_*.py -q      # 需完整 Python 依赖
dotnet build installer/OperonSetup.csproj -c Release
```

模块索引：

- 算子/SDK：`library/seed/src/task/step/steps`、`library/seed/src/reader/readers`、`library/seed/operon/*.json`、`operon_sdk/`
- 应用服务：`src/web/`、`operon/control_api.py`、`operon/cli.py`、`operon/mcp_server.py`
- 引擎：`operon/engine/`
- 远端/集群：`operon/remote/`、`operon/cluster/`
- 桌面/前端：`desktop/`、`frontend/src/`
- 安装器：`installer/`、`tests/native_setup/`
- 设计/协议：`docs/design/`、`docs/design/protocols/`

## 29. 协议冻结、审批与门禁

五份 normatives 在 2.5：`CAPSULE-MANIFEST-v1`（胶囊/身份/五摘要）、`RECEIPT-STATE-v1`
（回执/租约/恢复）、`SLOT-ABI-v1`（槽 ABI 与 SDK 切片）、`REMOTE-CAPSULE-v1`（握手/预留/传输/
查询）、`ASSET-MANIFEST-v1`（签名清单/降级/吊销）。审批记录 `APPROVAL-2.5.json` 保存
design sha256、五协议 sha256、owner/时间与 D15 决策（D19/D20 记录在 HANDOVER §2 与设计 §7.4/§14）；`freeze.json` 保存同一组哈希。

门禁命令（任一失败即不得发布）：

```
python3 scripts/check_protocol_status.py      # PASS protocol status 2.5
python3 scripts/check_version_consistency.py --strict   # 6.0.0 / 2.5 / 槽集合 / 五哈希
python3 -m pytest tests/test_plan_contract.py tests/test_version_consistency.py -q
python3 scripts/guard_api.py                  # API 契约
python3 scripts/guard_adversarial.py          # 对抗性拒绝
python3 scripts/guard_release.py              # 发布流程
```

审批与设计改动必须分属两个提交：`check_protocol_status.py` 校验 approval commit ≠ design
commit，且 approvals 的哈希必须等于当前文件。D15 规定 6.0.0 = M0+M1+M2+M2.5，M3/M4 在
6.0.1 增量、M5 到 6.1.0；D19/D20 规定 2.5 的多树/回执/评分/池语义。

### 29.1 五份 2.5 伴生协议（设计 vs 代码）

| 协议 | 关键内容 | 代码路径 | 状态 |
| --- | --- | --- | --- |
| `CAPSULE-MANIFEST-v1` | 胶囊身份与五摘要（manifest/graph/params/operators/inputs）、路径 V1–V6、编码 | `operon/capsule/`（`build.py`/`identity.py`/`digest.py`/`paths.py`/`verify.py`/`receipt.py`） | 构建/校验已实现，执行链路未接入 |
| `RECEIPT-STATE-v1` | 回执字段、executor-only 日志、租约与恢复状态机 | `operon/capsule/receipt.py`（`read_executor_receipts`:82、`owner_merge`:113） | 模块已实现，无运行时调用方 |
| `SLOT-ABI-v1` | `slots/<slot_abi>/<slot_version>/` 稳定执行接口与 SDK 切片 | 仓库根 `slots/` 为空；槽由安装器 payload 写入；运行时槽执行 M3 | 设计/部分（6.0.1） |
| `REMOTE-CAPSULE-v1` | 握手、预留、传输、查询 | `operon/remote/`（11 模块 / 4,561 行，现有服务器托管与传输） | 协议冻结，胶囊远端执行 6.1.0 |
| `ASSET-MANIFEST-v1` | 签名清单、降级、吊销 | `operon/assets/`（`manifest.py`/`canonical.py`/`index.py`/`download.py`/`materialize.py`/`store.py`） | 清单/下载/物化已实现；固定根装配部分 |

五份协议全文与哈希见 `docs/design/protocols/`、`APPROVAL-2.5.json` 与 `freeze.json`；本表只列实现落点。

## 30. 代码规模与模块清单（实测）

`operon/`：237 个 Python 文件、57,909 行（`find operon -name '*.py' -print0 | xargs -0 cat | wc -l`）。最大的模块：

| 行数 | 文件 | 职责 |
| --- | --- | --- |
| 3,017 | `operon/environment_install.py` | 解释器/依赖集合安装、下载、校验、回滚 |
| 1,979 | `operon/engine/state.py` | 作业状态机、事件、恢复、保留 |
| 1,566 | `operon/remote/server.py` | 远端服务、作业、租约、回执 |
| 1,511 | `operon/mcp_server.py` | MCP stdio 适配器（151 工具） |
| 1,304 | `operon/library_install.py` | 算子库安装/恢复/归档 |
| 1,296 | `operon/pool_service.py` | 池准入、下载、槽位 |
| 1,182 | `operon/control_api.py` | `/api/v1` 路由与兼容层 |
| 1,041 | `operon/cli.py` | 32 个 CLI 子命令（无 `tree`） |
| 911 | `operon/planning/invocation_lowering.py` | 图→调用计划 |
| 879 | `operon/github_release.py` | Release 检查/下载/校验 |

引擎 24 个 `.py`（23 个模块 + `__init__.py`）：`state.py`(1979)、`coordinator.py`(873)、`supervisor.py`(750)、`contracts.py`
(476)、`artifacts.py`(468)、`policy.py`(248)、`recovery.py`(139)、`resume.py`(269)、
`retention.py`(268)、`channels.py`(371)、`executor.py`(355)、`admission_limits.py`(84) 等。
应用层：`src/web/service.py`(2400)、`resource_api.py`(2225)、`execution.py`(1335)、
`remote_service.py`(1252)、`environment_api.py`(986)、`api.py`(611)、`execution_plan.py`(559)、
`admission.py`(366)。桌面壳 C# 13 个文件、`src/web` 32 个（11,832 行）、`frontend/src` 117 个源文件（68 tsx + 49 ts）
（React 19 + Vite 7 + Tailwind 4 + XYFlow），`frontend` 46 个测试。

对外面：`/api/v1` 133 条声明路由；MCP 151 工具；CLI 47 个子命令；算子索引 1,073 个算子、
43 个分类（Statistics 277、Machine Learning 255、Omics 93、Structure 60…）；Reader 索引
108 个；路线模板 79 个；内置环境 20 个；随包算子包 7 个。

## 31. 文档与测试证据

文档：`docs/` 1,379 个 md，其中 `docs/design/` 与 `docs/coverage/` 为主，
`docs/ops-sop/` 52、`docs/releases/` 32、`docs/verification/` 16 个顶层（含 `failure-analysis/` 共 18）、`docs/frontend/` 9。
规范文档：`docs/design/sandbox-capsule.md`（2.5）、五协议、`test-spec-desktop.md`（126 用例）、
`test-spec-sandbox.md`（112 用例）、`HANDOVER-2026-12-10.md`、本报告、
`AUDIT-CLOSURE-2026-12-10.md`。

可执行证据（6.0.0 工作树）：

| 证据 | 命令 | 当前结果 |
| --- | --- | --- |
| 协议冻结 | `python3 scripts/check_protocol_status.py` | PASS 2.5（approval/design 双提交） |
| 版本一致性 | `python3 scripts/check_version_consistency.py --strict` | 6.0.0 / 2.5 / 五哈希 / 槽集合 |
| 单元/契约 | `python3 -m pytest tests/test_assets_*.py tests/test_capsule_*.py tests/test_receipt_chain.py tests/test_scheduling.py tests/test_tree_registry.py tests/test_pool_runtime.py -q` | 目标套件全绿 |
| 安装器 | `dotnet run --project tests/native_setup -c Release -- <fresh-dir>` | PASS 106（`tests/native_setup/last-run.json`，installer_sha256 `5d6402e9…`，2026-12-10T08:29Z） |
| 安装冒烟 | 启动 desktop shell + `/api/v1/version` | 200 / 6.0.0 |
| E2E | 9 例 TC-DSK-330..338（§3.24 的 8 例 + §3.23.1 的 TC-DSK-338） | 驱动未实现，全部 `not_run`；仅本机平台接口取证 |
| Guard | `guard_api.py` / `guard_adversarial.py` / `guard_release.py` | 前两者 PASS；release 需 approval 已提交 |

## 32. 风险登记册（6.0.0 当前）

| ID | 风险 | 影响 | 缓解/状态 |
| --- | --- | --- | --- |
| R1 | 多树回执只走网络流，离线固定根内两树互看需本机回环 | 同根 owner 看不到 executor 回执 | owner 通过 executor HTTP（本机）取 delta；已写入 §7.2/§13.1 |
| R2 | `env_score` 查询需要 executor 在线 | 离线树无法被选中 | 代理/队列保留、失败回退本地 |
| R3 | 安装器/升级故障注入（F1–F3/F2b/F5）尚无 Windows 真机回执 | M2.5 门未完全绿 | `scripts/desktop_fault_harness.py` + 真机执行 |
| R4 | E2E 驱动 `scripts/e2e_desktop.py`/`tests/e2e/` 未实现 | E2E 8 例 + 发布门 1 例 `not_run` | 平台接口驱动，发布前必须落地 |
| R5 | M3 只完成文档与部分代码；6.0.0 不含 | 作业持久化/恢复不完整 | 6.0.1 增量 |
| R6 | F4（远端 6.1.0）与 F6（磁盘满）无 6.0.0 门 | 远端 E2E 依赖 6.1.0 | 保持 red，注明里程碑 |
| R7 | 本机 8765 服务/Windows GUI 在审计环境不可达 | 本地 E2E 证据缺失 | 用安装器 + API 驱动；真机执行 |

## 33. 以本报告为大纲的实施清单

后续工作按本报告章节推进，完成一项即更新对应章节与证据：

| 报告章节 | 工作项 | 状态 |
| --- | --- | --- |
| §10.1 / §20 | 多树安装/回执/评分/池代码与测试 | 设计已落，代码初版 |
| §13 / §14 | 服务与引擎的树上下文、端点发布、租约 | 部分 |
| §16 / §18 | 远端与 MCP 的 tree_fp/回执流/查询 | 协议已定，代码待接 |
| §25 / §31 | E2E 8 例 + 发布门 1 例驱动与证据 | 未开始 |
| §29 | 审批重签、门禁、四审计 PASS | 进行中 |
| §32 | 风险逐项关闭 | 跟踪 |

## 34. 术语

- 固定根：一个用户的应用数据平面，持有版本树、资产、工作区、池状态。
- 树：`versions/<version>-<tree_fp>` 的一份完整应用，自带槽与解释器。
- owner / executor：提交沙箱者 / 实际执行者；同一固定根内也可能是两棵树。
- 胶囊：沙箱的可移植计划树（manifest/graph/params/operators/inputs）。
- 回执：executor 追加、签名的运行日志，owner 通过签名流合并。
- 槽 ABI：树内 `slots/<slot_abi>/<slot_version>/` 的稳定执行接口与 SDK 切片。
- 池：固定根的准入/下载服务，不执行任务。

## 35. 复核命令（本报告数字）

```
ls operon/*.py operon/**/*.py | wc -l        # 237
python3 - <<'PY'  # 代码行数
... 见 scripts 或本报告 §30 的脚本
PY
python3 -c "import json;d=json.load(open('library/seed/operator_index.json'));print(len(d['operators']))"
```

---

## 修订说明（r14）

- 新增 §10.2“树网络”：树地址/身份、一次执行的五步、executor 回执读隔离、`ui:false` 沙箱服务器、
  pool 的懒服务边界；明确“同根两棵树也是网络关系”。
- 修正 §10.1 的 `trees.json` 状态（安装器已写 `active`/`retired`，`forget` 仅在 Python CLI）。
- §25 原生证据改为实测：`PASS: 106 native installer checks`；定向套件 32 passed。
- §26 增补 `tree_fp` 两处公式不一致、卸载保留改动待复验、树间 HTTP 未接线、pool 未实现。
- 全文删除“升级删旧树/单实例锁”残留；平台差异统一为 `ui` 能力位；E2E 仍为 `not_run`。
- 本修订不改变任何可执行事实；审计修复仍在进行，重签审批与四审计 PASS 是后续提交的事。

## 修订说明（r15）

- 2026-12-10 16:20：把树/回执平台端点、`operon-trees/1` 统一 schema、spec 机械损坏修复、159 passed 定向套件与 r17 审计状态写入报告；E2E 九例仍全部 `not_run`，6.0.0 未达发布前提。
