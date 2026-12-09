# Operon MCP 教程：把平台交给 AI agent

**适合谁读**：想让 Claude Desktop / Claude Code / Cursor / Codex / VS Code+Cline / DSH 之类的客户端直接操作 Operon 的人，以及要给 agent 写提示词、排查 agent「调不动」的人。

**读完能做什么**：把 Operon 接进任意支持 MCP 的客户端；知道服务端会主动塞给 agent 哪份引导；看懂 147 个 `operon_*` 工具怎么分组；照着一次完整示例跑通「查状态→搜算子→建图→校验→提交→轮询→取产物」；遇到超时、环境不可用、上传慢时有对应处置。

## 1. MCP 是什么，Operon 在其中的角色

MCP（Model Context Protocol）是「客户端 ↔ 工具服务端」的协议。Operon 扮演**服务端**：它把平台能力（算子目录、图校验、作业执行、产物、环境、远程主机、画布）暴露成一组成员工具，由客户端里的 AI agent 调用。

- Operon **不提供 AI 模型**，只提供工具和状态。模型来自你的客户端。
- 一个 MCP 连接对应**一个 workspace**；换 workspace 等于换一份状态。
- 服务端进程由客户端按需拉起，通常是 stdio 方式：客户端启动 `operon mcp …`，然后一直复用这个进程。
- 默认给的是 **context（读上下文）+ edit（改画布）** 权限；提交运行、安装依赖是**另外的开关**。

## 2. 三种获取引导的方式（同一份文本）

服务端会在你还没调任何工具之前，就把操作规则推过去。三条通道等价，任取其一即可：

| 通道 | 客户端怎么拿到 | 适用 |
| --- | --- | --- |
| `initialize.instructions` | 连接握手时服务端在 `instructions` 里返回引导全文 | 绝大多数客户端会自动塞进系统提示或首条上下文 |
| MCP prompt `bootstrap` | `prompts/get`，`name="bootstrap"` | 客户端丢掉了 `instructions`，或会话中途想重读 |
| MCP resource `operon://bootstrap` | `resources/read`，`uri="operon://bootstrap"`（`text/markdown`） | 支持 resources 的客户端 |

引导正文的权威来源是 `operon/guides/bootstrap.md`；`operon/guidance.py` 把同一份内容注册成 `bootstrap` topic；`operon/mcp_server.py` 另外注册了 prompt 与 resource。命令行也能直接打印：

```bash
operon bootstrap          # 输出 Markdown 原文
operon help bootstrap     # 同上，走 guide 通道（JSON 包装）
```

**注意**：如果客户端只实现了 tools（不读 `instructions`、不支持 prompts/resources），让 agent 在会话第一句手动调 `operon_guide("bootstrap")`，效果一样。

## 3. 启动方式与权限

CLI 里的入口是 `operon mcp`：

```bash
operon mcp                       # 只读上下文 + 可编辑画布
operon mcp --allow-run           # 允许提交/取消作业、执行画布计划
operon mcp --allow-plugins       # 允许装/修算子库与环境（显式授权）
operon mcp --read-only           # 禁止任何编辑
```

权限语义（实测自 `operon guide start` 与 `docs/mcp_bootstrap.md`）：

- 默认：可读状态、可改画布（编辑走事务与 revision 校验）。
- `--allow-run`：才允许 `operon_submit` / `operon_run` / `operon_cancel`。
- `--allow-plugins`：才允许 `operon_library_install`、`operon_environments_prepare`、`operon_plugin_install` 等改环境的动作。
- `--read-only`：连画布编辑也关掉，适合「只让 agent 看」的场景。

桌面端的「Agent」面板会直接生成一份可复制的配置，默认参数就是 `["mcp", "--allow-run"]`；勾选「允许 Agent 安装或修复算子包与运行环境」才会追加 `--allow-plugins`。

## 4. 客户端配置

通用 stdio 形状（把路径换成你自己的安装位置）：

```json
{
  "mcpServers": {
    "operon": {
      "command": "D:\\Operon Studio\\Operon\\current\\runtime\\python\\python.exe",
      "args": [
        "-m", "operon",
        "--workspace", "D:\\Operon Studio\\Operon\\workspace",
        "--data-dir", "D:\\Operon Studio\\Operon\\workspace\\.studio",
        "mcp",
        "--allow-run"
      ]
    }
  }
}
```

如果 `operon` 已在 `PATH` 里，可以更短：

```json
{ "mcpServers": { "operon": { "command": "operon", "args": ["mcp", "--allow-run"] } } }
```

各客户端放哪（与 workspace 里的 `prompt/MCP-CLIENT-SETUP.md` 一致）：

| 客户端 | 位置 |
| --- | --- |
| Claude Desktop | `%APPDATA%\Claude\claude_desktop_config.json` 的 `mcpServers` |
| Claude Code | `claude mcp add operon -- <command> <args…>`，或项目 `.mcp.json` |
| Cursor | `%USERPROFILE%\.cursor\mcp.json`，或项目 `.cursor/mcp.json` |
| Codex CLI | `~/.codex/config.toml` 的 `[mcp_servers.operon]`（`command` + `args`） |
| VS Code / Continue / Cline | 各自 MCP 设置里的 stdio server 条目，字段相同 |
| DSH | `profiles/<name>/cordis.patch.yml` 的 `mcp-operon` 条目 |

**注意**：桌面生成的配置里带的是**当时的真实 runtime 路径与 workspace**。移动安装目录或换 workspace 后要重新生成，否则客户端拉起的还是旧路径。

## 5. 工具分类清单

`operon/mcp_server.py` 里注册的 `operon_*` 名称共 **147 个**（按 5.12.11 统计）。日常只需要记住 `bootstrap` 引导里的核心分组；引导文本明确写着「If a capability is not in this list, do not invent a tool name」——**不要自造工具名**，缺能力就去 `operon_guide("index")` 与 `operon_capabilities` 查。

**状态与文档**

- `operon_status`：连接、scopes、版本、当前画布会话/文档
- `operon_version`、`operon_capabilities`
- `operon_guide(topic, if_sha256)`：一次取一个 topic；`if_sha256` 命中则省略正文
- `operon_operator_search(query, kind, category, limit)`、`operon_operator_describe(ids, view, sections)`、`operon_operator_source(identifier)`

**图组装与校验**

- `operon_validate(graph)`、`operon_contracts(graph)`
- `operon_workflow_prepare(graph)`、`operon_workflow_check_environment(graph)`、`operon_workflow_prepare_environment(graph)`（唯一会装依赖的那个）
- `operon_execution_plan(graph)`、`operon_execution_resources()`

**提交与观测**

- `operon_submit(graph, request_id)`、`operon_submit_many(graphs, request_ids)`
- `operon_job(job_id, wait_seconds)`、`operon_jobs_many(job_ids)`
- `operon_logs(job_id, offset, limit)`、`operon_cancel(job_id)`
- `operon_engine_status()`、`operon_engine_events(after)`

**产物**

- `operon_result_files(job_id)`、`operon_artifacts(job_id, artifact_id, preview)`
- `operon_artifact_table(job_id, artifact_id, limit, offset)`
- `operon_download_result` / `operon_download_results` / `operon_download_report` / `operon_download_artifact`
- `operon_job_export(index)`、`operon_job_figure(index, figure_id, format)`、`operon_job_parameters(job_id)`
- `operon_viewers()`、`operon_viewer(...)`、`operon_viewer_prepare(...)`

**库 / 环境 / 资源**

- `operon_library_list` / `install` / `remove` / `state` / `manage`
- `operon_plugins()`、`operon_plugins_refresh()`
- `operon_environments()`、`operon_environments_prepare(names)`、`operon_environment_status()`、`operon_environment_log(name)`
- `operon_resources()`、`operon_resource_download(name)`、`operon_resource_link(...)`

**远端与画布**

- `operon_remote_status(brief=true)`、`operon_remote_connect`、`operon_remote_library_plan/sync/status`、`operon_remote_install_status`
- `operon_sessions()`、`operon_context(scope)`、`operon_graph(session_id)`
- `operon_apply(...)`、`operon_open(...)`、`operon_set_execution(...)`、`operon_undo(...)`、`operon_run(...)`

**文件工具**

- 工作区文本：`ops_read_files`、`ops_write_file`、`ops_edit_file`、`ops_glob`、`ops_grep`、`ops_stat`、`ops_copy`、`ops_move`、`ops_remove`
- 表格与文档：`ops_read_table`、`ops_read_docx`、`ops_read_pdf`
- 执行：`ops_bash`；另有 `read` / `write` / `edit`

**注意**：`operon_plugins` 与 `operon_remote_library_check` 可能返回数 MB，只解析顶层字段；`operon_jobs()`（无参）会返回 workspace 里所有图，用 `operon_jobs_many([...])` 替代。

## 6. 一次完整示例

目标：对一张数值矩阵做主成分分析，拿到分数表。

下面的返回只保留关键字段，用来说明形状；真实字段以调用结果为准。

**① 确认状态与权限**

```text
operon_status()
→ { "version": "5.12.11", "scopes": ["context", "edit", "run"], "sessions": [] }
```

**② 取引导（客户端没自动注入时才需要）**

```text
operon_guide("start")
→ { "topic": "start", "version": "5.12.11", "sha256": "941c885e…", "content": "# Operon operating rules…" }
```

**③ 搜算子**

```text
operon_operator_search(query="pca", limit=3)
→ { "items": [
     { "id": "pca", "kind": "operator", "title": "PCA", "category": "统计分析",
       "documentation_status": "authored", "summary": "Summarize variation in a two-dimensional numeric matrix…" },
     … ] }
```

**④ 读参数 schema（唯一真相）**

```text
operon_operator_describe(ids=["pca"], view="schema")
→ { "id": "pca", "version": "1.0.0",
    "parameters_schema": { "properties": {
        "dim":          { "title": "压缩维度", "type": "string", "x-ui-default": "feature" },
        "n_components": { "title": "主成分数量", "type": "integer", "minimum": 1, "default": 10 } },
      "required": ["dim"] } }
```

**⑤ 建图**

```json
{
  "schema_version": 2,
  "name": "t35_pca",
  "base_dir": "D:/Operon Studio/Operon/workspace/T35-NHANES-distribution-tests",
  "nodes": [
    {"id": "src1", "kind": "source",
     "source": {"reader": "CsvReader", "path": "input/matrix.csv",
                "dims": ["sample", "feature"], "labels": {"sample": "sample"},
                "args": {"header": true},
                "location": {"kind": "local"}}},
    {"id": "op1", "kind": "operator", "operator": "pca",
     "params": {"dim": "feature", "n_components": 2, "output": "pca_scores"}}
  ],
  "edges": [{"id": "e1", "source": "src1", "sourceHandle": "out",
             "target": "op1", "targetHandle": "in-0"}]
}
```

**⑥ 校验，再提交**

```text
operon_validate(graph)          # 契约、文件、环境
operon_workflow_prepare(graph)  # 冻结默认值、报告 readiness
operon_submit(graph, request_id="t35-pca-001")
→ { "job_id": "exec-…", "status": "queued", "request_id": "t35-pca-001" }
```

**⑦ 轮询到终态**

```text
operon_job(job_id="exec-…", wait_seconds=30)
→ { "status": "complete", "steps": … }
```

**⑧ 取产物**

```text
operon_artifacts(job_id="exec-…")
operon_download_result(job_id="exec-…", path="pca_scores/pca_scores.csv")
```

**⑨ 验收**

把产物写进任务的 `tables/`、`figures/`，在 `results/MANIFEST.md` 追加一行（job → request → 字节数），在 `coverage.json` 的 `executed` 里登记 `{"op": "pca", "verdict": "ok"}`。verdict 四值：`ok` / `algorithm_limit` / `defect` / `input_limited`。

## 7. 图契约要点

- 节点用 `kind`（`source` | `operator`），不是 `type`。
- source 节点把 reader 声明**嵌套**在 `source` 对象里；本地文件必须写 `"location": {"kind": "local"}`。
- edge 必须有 `id`，且用 camelCase 的 `sourceHandle` / `targetHandle`：生产者 `"out"`，消费者 `"in-0"`、`"in-1"`…
- 多输入算子要写 `"input_count": 2`，并给每个输入一条 `in-N` 边。
- `base_dir` 是绝对任务目录；图里的 `path` 相对于它。
- 每个算子实例的 `params.output` 必须唯一。
- `export_results` 只接受 `format`、`filename`、`include_labels`；一维结果用 `"format": "npy"`。
- 执行设置写 `{"kind": "ssh", "profile_id": "<profile>", "max_parallel_tasks": 2}`；**不要**加 `node` 字段。

## 8. 错误排查

**超时**：先确认请求有没有落地，不要直接换新 `request_id` 重投。

```text
operon_job(job_id=…)                     # 拿不到 job 就按 request_id 找
ls "<workspace>/results/req-*"           # 或看 results 目录
```

同一次提交重试要复用**同一个** `request_id`；改了图或参数才用新 ID。

**`selected environment is unavailable.`**：`runtime.execution` 里多写了 `node`。删掉它，只保留 `kind` / `profile_id` / `max_parallel_tasks`。

**上传很慢**：慢链路上传是主要成本。按方差筛列、按样本抽样，别按字节截断；能本地跑就别为了「统一」上远端。

**`unknown_job` / 作业列表是空的**：你连的 workspace 不是作业所在的那个。`operon_status` 看不到路径时，用 CLI `operon environment status` 确认，再用 `--workspace` 明确指定。

**提交被拒但不知道原因**：看 `operon_logs(job_id)` 与验证结果里的 `blocked` 条目；`operon_workflow_prepare` 会逐条列出缺文件和缺依赖。

**`--read-only` 下编辑报权限**：这是预期行为，不是 bug。去掉 `--read-only` 重连。

**Windows 上 `python3` 没输出**：`python3` 可能是 Store 占位程序，用 `python`。

**注意**：`submitted` 不等于 `completed`。提交成功只说明请求进了队列，判定要看终态的 `status` 与产物是否真的落盘。
