# Operon workspace 用法

**适合谁读**：要在 Operon 里建任务、交接任务、找产物、清磁盘，或者被「东西到底存哪了」卡住的人。

**读完能做什么**：知道默认 workspace 在哪、`--workspace` 与 profile 的关系、任务目录该怎么摆、产物怎么被 UI / CLI / MCP 发现、怎么归档和清理、大文件怎么进去。

## 1. workspace 是什么

workspace 是服务端的工作目录：画布文档、保存的路线、算子库状态、作业记录、上传的输入、下载的产物，全都落在里面。

- 每个 workspace 自带一个隐藏目录 `.studio/`，那是它的数据目录（`data_dir`）。
- 一个 workspace 可以被桌面 UI、CLI、MCP 同时打开；它们看到的是同一份状态。
- 任务（一次科学问题的一份交付）通常是 workspace 下的**一个顶层子目录**，例如 `T01-IL7Ra/`、`T35-NHANES-distribution-tests/`。

`.studio/` 实测子项（5.12.11）：

```text
.studio/
├─ agent/          桥接与客户端注册信息
├─ executions/     作业记录（每次提交一个 exec-* 目录）
├─ results/        产物镜像（远端作业为 ssh-<profile>-req-<hash>/）
├─ workflows/      保存的路线与 registry
├─ canvas-plans/   执行计划快照
├─ plugins/        插件与算子库安装状态
├─ submissions/    request_id → 作业的提交索引
├─ staging/ exchange jobs/ assets/ remote/ plan-ui/
├─ config.json config.lock operators.json
└─ service.log service.headless.log
```

**注意**：`.studio/` 归服务端所有。不要手工编辑里面的 JSON，也不要把自己的中间文件丢进去——它会被迁移、备份、清理流程当成平台状态。

## 2. 默认路径

默认值取决于你**怎么启动**，不是固定常量：

| 启动方式 | workspace | data_dir（`.studio`） |
| --- | --- | --- |
| 桌面 `Operon Studio.exe` / 安装版 `bin/operon.cmd` | `D:/Operon Studio/Operon/workspace` | `D:/Operon Studio/Operon/workspace/.studio` |
| 源码仓库里 `python -m operon`（未加 `-I`） | `~/.operon/studio/workspace`（Windows 即 `C:/Users/<你>/.operon/studio/workspace`） | 同目录下 `.studio` |
| 显式 `--workspace <dir>` | 你给的那个目录 | `<dir>/.studio` |

安装版之所以落到 `D:/…/workspace`，是因为安装标记 `current/operon-install.json` 里写了 `"workspace": "workspace"`（相对安装根解析）；启动器 `bin/operon.cmd` 用 `python -I -m operon`，`-I` 隔离了工作目录，所以不会误用源码包。

**唯一可信的确认办法**是让程序自己报：

```bash
"bin/operon.cmd" environment status
```

关键字段：

```json
{
  "version": "5.12.11",
  "workspace": "D:\\Operon Studio\\Operon\\workspace",
  "data_dir": "D:\\Operon Studio\\Operon\\workspace\\.studio",
  "application_root": "D:\\Operon Studio\\Operon\\versions\\5.12.11-f5a2a5342b83",
  "environment_root": "D:\\Operon Studio\\Operon\\versions\\5.12.11-f5a2a5342b83\\library\\environments",
  "dependency_policy": "explicit-route-preparation"
}
```

## 3. 解析规则与互斥

- `--workspace <dir>`：显式指定工作区，`data_dir` 默认 `<dir>/.studio`。
- `--data-dir <dir>`：必须是 `--workspace` 内部的路径，否则报 `--data-dir 必须位于 --workspace 内。`
- `--profile-dir <dir>`：换一个共享 profile，等价于环境变量 `OPERON_STUDIO_HOME`；不能和 `--workspace` 同时用，否则报 `--workspace 与 --profile-dir 不能同时使用。`
- `OPERON_STUDIO_DATA`：只在显式 workspace 模式生效；单独用会报 `OPERON_STUDIO_DATA / --data-dir requires --workspace; use OPERON_STUDIO_HOME / --profile-dir for a shared profile.`
- `OPERON_STUDIO_MAX_UPLOAD_MB`：非负整数（MiB），给上传设上限；不设或设 0 表示不限制。

**注意**：桌面应用的 `workspace/.studio/config.json` 存的是语言、主题、查看器偏好，属于「这个工作区的界面设置」；它和命令行 `--data-dir` 指向的是同一个 `.studio`。换工作区＝换一套界面偏好，不是仅换文件目录。

## 4. 任务目录规范

一次交付一个顶层目录。实测在用的形状（可裁剪，但语义不要混）：

```text
<workspace>/T35-NHANES-distribution-tests/
├─ TASK-PROMPT.md        派工单：目标、约束、验收判据、禁止事项
├─ input/                真实输入数据
│  ├─ README.md          数据来源、字段、已知坑
│  ├─ acceptance.md      验收判据（唯一通过标准，只读）
│  └─ target_ops.txt     目标算子清单 id | title | 参数签名
├─ graphs/               可复现的图 JSON
│  └─ graph_manifest.json  每张图的 file/title/nodes/edges/valid/job_ids/status
├─ results/
│  ├─ MANIFEST.md        job → request → 产物字节的人工交付清单
│  ├─ PROVENANCE.json    数据与产物的血缘
│  └─ <产物子目录>/       引擎保留的输出
├─ tables/               *_crosscheck.csv、*_verdicts.csv 等可核对表
├─ figures/              *.png（交付图 300 dpi）
├─ evidence/report.md    跑了什么、什么失败（逐字错误）、意味着什么
├─ deliverables/         paper.md、technical_summary.md、receipt.json、PDF
├─ coverage.json         算子覆盖与 verdict
└─ datasets.json         真实数据清单
```

各文件的作用：

- `TASK-PROMPT.md`：给「下一个接手的 agent 或人」看的。写清目标、硬约束、允许用的工具、验收判据文件名。老任务里可能叫 `prompt.txt`，语义相同。
- `coverage.json`：`executed` 是 `[{"op": "<operator id>", "verdict": "ok|algorithm_limit|defect|input_limited"}]`；上面通常还有 `task` / `title` / `question` / `datasets`。
- `datasets.json`：数组，每项至少 `name`、`url`、`format`、`size`、`license`，能补 `citation` 就补；本地派生的文件用 `{format, filename, url, note}` 形式。
- `graphs/graph_manifest.json`：数组，一项对应一张图，字段实测为 `file`、`title`、`nodes`、`edges`、`valid`、`order_steps`、`job_ids`、`status`、`note`。
- `results/MANIFEST.md`：把 job id、request id、产物相对路径与字节数写成表，交接时最有用。

**注意**：`coverage.json` 与 `datasets.json` 是**交付契约**的一部分（见 `operon_guide("bootstrap")` 第 4 节），不是可选的记录。没有它们，验收无从谈起。

## 5. 命名约定

- 任务目录：`T<两位序号>-<主题>`，例如 `T01-IL7Ra`、`T35-NHANES-distribution-tests`；重跑同一任务用后缀 `b`（`T36b-dunn-recheck`）。
- 图文件：说明意图而不是编号，例如 `design-4x2.json`、`g_s5c_ecto_fold.json`；一次性探针图用 `_probe_*.json` 前缀，便于区分「未提交」的图。
- 产物表：`<主题>_<指标>.csv`，例如 `t01_interface.csv`、`t01_instability8.csv`；核对表用 `_crosscheck.csv` / `_verdicts.csv` 后缀。
- 算子实例的 `params.output` **必须唯一**，同一张图里两个算子写同一个名字会直接校验失败。

## 6. 产物如何被 UI / CLI / MCP 发现

三种入口读的是**同一套记录**，不是各自扫目录：

- 作业记录在 `.studio/executions/<exec-id>/`：`job.json`（含 `id`、`name`、`status`、`created_at`、`finished_at`、`error`、完整 `graph`）、`console.log`、`events.jsonl`、`workflow.operon`、`stage_1/`。
- 产物索引在 `.studio/results/`；远端作业是 `ssh-<profile>-req-<hash>/`。
- UI「结果」面板、CLI `operon artifacts list <job>`、MCP `operon_artifacts(job_id)` 都按 job id 查这份索引。
- `graphs/graph_manifest.json` 和 `results/MANIFEST.md` 是**人写的**索引，平台不读；它们只为人服务，但交接时价值最高。

**注意**：job id 属于**某个 workspace**。在源码仓库里跑 `operon jobs get exec-…` 会得到 `unknown_job`，因为那一刻解析到的是 `~/.operon/studio` 而不是安装版 workspace。先 `environment status` 确认，再 `--workspace` 指定。

## 7. 归档与清理

- 任务完成后，整个任务目录可以打包搬走；搬走前确认 `graphs/`、`results/MANIFEST.md`、`deliverables/receipt.json` 齐全——这三样决定了别人能不能复现。
- `.studio/executions/` 会随作业数量增长，且是唯一能回答「这个 job 当时到底传了什么」的地方。清理前先导出 `job.json` 与你需要的 `console.log`。
- 一次性脚本、安装日志、临时下载放 `_archive/` 或 `tmp/`，不要散在 workspace 根目录——根目录的整洁度直接决定别人能不能一眼看懂。
- **不要**删除 `.studio/config.lock`、`.studio/environment-gate.lock` 之类的锁文件；服务运行时会自己处理。

## 8. 大文件与上传

- 首选把大文件放到任务目录的 `input/` 下，用**路径**引用（`"location": {"kind": "local"}`），而不是先上传再引用。
- 走 MCP 上传时用 `operon_upload_file`（流式，不经 base64）；`operon_write_binary` 有 50 MiB 上限。
- 需要设上限时用 `OPERON_STUDIO_MAX_UPLOAD_MB`，例如 `OPERON_STUDIO_MAX_UPLOAD_MB=2048`。
- 远端执行（`"kind": "ssh"`）由平台负责上传到服务器工作区；慢链路上**按方差裁剪输入**，不要只按字节裁剪——保留能区分样本的那几列，比删掉一半行更有用。

## 9. 与 `--workspace`、`operon browse` 的关系

`operon browse` 是给 agent 选路径用的目录列举器，从文件系统根开始：

```bash
operon browse --path "D:/Operon Studio/Operon/workspace" --no-files
```

返回 `{path, parent, roots, entries:[{name, path, directory, bytes}]}`，`roots` 是可用盘符。它**不改变**当前 workspace，只是看目录；真正决定 workspace 的仍然是启动参数或 profile。

**注意**：`--no-files` 仍会返回子目录条目（只隐藏文件），别指望它只给一个空壳。

## 10. 开新任务的最小检查清单

1. `operon environment status` 确认 `workspace` 是你想放的那个。
2. 建目录：`input/ graphs/ results/ tables/ figures/ evidence/ deliverables/`。
3. 写 `TASK-PROMPT.md`（目标、约束、验收判据路径、禁止事项）与 `input/acceptance.md`。
4. 建两个空壳：`coverage.json`（`task`、`title`、`question`、`datasets`、`executed: []`）与 `datasets.json`（`[]`）。
5. 跑完一个作业就往 `results/MANIFEST.md` 追加一行，别攒到最后。
