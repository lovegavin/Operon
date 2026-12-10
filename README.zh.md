# Operon

**契约优先的生物信息学工作流 —— 可视化、可脚本化、可由智能体驱动。**

用自然语言描述分析意图；智能体从已校验算子中组合流程，Operon 在运行前完成检查，
同一引擎记录每个结果的来源。上下文只进入当前步骤，不进入整个算子目录。

[English](README.md) · [English quick start](QUICKSTART.md) · [中文快速开始](QUICKSTART.zh.md) · [文档](docs/README.md) · [发布记录](https://github.com/lovegavin/Operon/releases) · [许可证](LICENSE)

---

## 为什么需要 Operon

生物信息分析通常由 shell 脚本、notebook 和一次性 Python 拼成，一旦需要一年后重跑、
交给协作者，或向审稿人解释某个图来自哪个工具版本，问题就暴露了。Operon 把分析当作
**数据而不是代码**：工作流是带类型的步骤图，显式声明输入、输出、参数与运行要求，
每个步骤都是经过校验的算子，其契约在建库时检查。可复现来自图本身，不需要信任模型
生成的代码，所有界面驱动同一引擎，智能体只为当前步骤支付上下文。

## 提供什么

| 领域 | 能力 |
| --- | --- |
| **可视化画布** | 连接算子卡片组合流程；编辑参数、查看 schema、保存版本，整张画布作为一次可撤销事务。 |
| **算子库** | 覆盖统计、机器学习、序列与组学、结构、基因组、质量控制、系统发育、蛋白组、单细胞、Hi-C、微生物组、对接与可视化的已校验算子与 Reader。 |
| **流程模板** | 现成路线模板（比对质控、ATAC/ChIP、组装质控、密码子设计、注释、机器学习基线等），可打开、改编并保存。 |
| **执行** | 本地环境、显式依赖准备、内存准入、磁盘/流协议、可恢复传输、SSH 与 Slurm。 |
| **结果与自动化** | 运行历史、保留的输出表、原生查看器与发表级图；版本化 HTTP API、CLI、MCP 工具，以及冻结运行计划的可移植导出。 |

## 四个界面，一个服务

| 界面 | 入口 | 适合 |
| --- | --- | --- |
| 桌面 Studio | Windows 安装包或浏览器中的 `operon serve` | 搭建、检查与调试分析 |
| 命令行 | `python -m operon …` | 批处理、服务器、可复现命令 |
| HTTP API | `operon serve`，`/api/v1/openapi.json` | Web 前端、LIMS、流水线集成 |
| MCP | `operon mcp` | 组合并运行工作流的智能体 |

MCP 只是协议桥，不是模型提供方：Operon 从不调用模型。只在需要执行时授予
`--allow-run`，纯检查会话使用 `--read-only`。发现分三层且有界：`operon_guide`
返回一个带缓存的专题，`operon_operator_search` 返回摘要，`operon_operator_describe`
返回当前算子的 schema。

## 安装

| 目标 | 方式 |
| --- | --- |
| Windows 桌面 | 运行 `Operon_Setup.exe`：自带可迁移 CPython 运行时，隔离应用配置，使用签名校验的 WebView2 引导程序。 |
| Linux / 无头服务器 | 解压 `Operon-<version>-Server.zip` 后运行 `install.sh --prefix <dir>`，或 `pip install . ./library`。 |
| 源码检出 | `python -m pip install -e ".[agent]"`（Python 3.11+），`agent` extra 启用 MCP。 |
| 智能体客户端 | 在 MCP 客户端配置中启动 `operon mcp`。 |

```text
operon --version        # 已安装应用版本
operon capabilities     # API 版本、协议版本与能力列表
operon registry check   # 当前库的算子、Reader、包与路线数量
```

Windows 的工作区位于安装目录，共享配置位于 `%USERPROFILE%\.operon`；Linux 与 macOS
使用 `~/.operon`。模型权重、数据库与外部工具按需准备，安装程序从不隐含安装它们。

## 第一次运行

打开画布，拖入 Reader（如 `CsvReader`，指定矩阵文件与 `sample,feature` 维度），连接
如 `PCA` 的算子，检查环境后运行，再查看结果查看器与运行历史。查看器在
**设置 → 输出与查看器** 中配置；子图可折叠、单个算子可旁路，整张画布的编辑是一次可
撤销事务。

```text
python -m pip install . ./library
operon serve --port 8765              # 无头模式：随后打开 http://127.0.0.1:8765
operon environment check examples/workflows/script_pipeline/workflow.yaml --require-files
operon run examples/workflows/script_pipeline/workflow.yaml --progress --request-id demo-001
```

`environment check` 校验声明与输入文件；`environment prepare` 才显式授权安装，两者都
不会静默安装。

## 算子库

算子库与应用分离版本；本仓库包含应用源码与库的出厂种子。算子与 Reader 使用
**SDK 协议 v3**：字面量类声明、独立参数 schema、相邻 Markdown 文档、声明的端口与
内容哈希实现。注册表拒绝无法编译的声明、读取未声明参数的声明，以及引用缺失算子的
路线。

```text
operon registry check
operon operators list --kind reader
python scripts/check_protocol_status.py   # 输出 PASS protocol status 2.5
```

第三方算子以包形式存在：`operon plugin init/check/test/build`、在
**库管理 → 刷新库** 中热加载，或用 `operon library install` 安装签名库。

## 仓库结构

| 路径 | 内容 |
| --- | --- |
| `operon/` | 应用：服务、CLI、HTTP API、MCP、执行引擎、环境、远程协调、存储与池。 |
| `operon_sdk/` | 协议 v3 Step 与 Reader 的公共 SDK。 |
| `src/` | 内置库导入的实现包：`src/task/step/steps/`、`src/reader/readers/`、`src/core/`、`src/web/`。 |
| `library/seed/` | 生成库：注册表索引、算子文档、路线模板与包清单。 |
| `frontend/` | React 19 + Vite 画布界面。 |
| `desktop/`、`installer/` | Windows 桌面宿主与安装程序。 |
| `docs/` | 文档，从 [docs/README.md](docs/README.md) 开始。 |
| `examples/` | 协议 v3 示例与示例工作流。 |
| `tests/`、`scripts/` | 测试套件、构建与发布工具。 |

## 开发

打包后的应用不需要 Node.js、.NET 或 Python 安装；Node.js 只用于从源码构建画布
（安装程序**不会**安装它，请自备 Node.js 20 LTS 或更新版本）：

```text
python -m pip install -e ".[dev]"
python -m pytest -q                          # 全量测试
cd frontend && npm ci && npm run build       # 画布构建
python -m operon registry build              # 元数据变更后重建注册表
python scripts/build_operator_docs.py        # 重新生成算子文档
```

纯文档修改不得改变执行标识，也不得强迫用户重新固定工作流。产品路径保持可移植，技术
文档使用英文。

## 发布模型

`main` 同时集成应用与内置库，两者按独立语义版本发布：应用 `v<major>.<minor>.<patch>`，
库 `library-v<major>.<minor>.<patch>`。每次应用发布记录其构建所用的确切库源码，每个库
声明可加载它的最低应用版本。已发布的标签与安装包不可变，应用修复不会静默改写种子。

## 状态

Operon 以验收证据而非宣传口径发布：测试标准、验收审计与当前交接记录都列在
[docs/README.md](docs/README.md)。数量、平台支持与覆盖率随版本和所安装的库变化；
`operon registry check` 与 `operon capabilities` 才是当前环境的真实结果。

## 开源

Operon 以 [Apache License 2.0](LICENSE) 发布，Copyright 2026 Haojian Li。分发时保留
`LICENSE` 与 `NOTICE`，并阅读 [THIRD_PARTY_NOTICES](THIRD_PARTY_NOTICES)。欢迎贡献，
见 [CONTRIBUTING.md](CONTRIBUTING.md)。
