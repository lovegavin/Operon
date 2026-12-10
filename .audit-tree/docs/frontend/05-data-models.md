# 05 数据模型与磁盘布局

## 5.1 Graph（schema_version 2）

```ts
{
  schema_version: 2,
  name: string,                 // 显示名，默认“我的工作流”
  base_dir: string,             // 相对 workspace 的输入根，"." 表示 workspace 根
  params?: Record<string, unknown>,      // 图级参数（MCP/CLI 覆盖用）
  runtime?: {
    execution?: ExecutionConfig,
    execution_parent_id?: string,
    [key: string]: unknown
  },
  manifest_extra?: Record<string, unknown>,
  nodes: GraphNode[],
  edges: GraphEdge[],
  memory: {
    enabled: boolean,
    auto_spill?: boolean,
    budget_mb?: number,          // 注意：保存时可能被裁掉（见 06-C16）
    process_limit_mb?: number,
    disk_limit_mb?: number,
    keep?: string[],             // 需要保留在内存的输出名
    [key: string]: unknown
  },
  interface?: RouteInterface | null,     // 仅路线/注册工作流
  plugin_lock?: Record<string, {package: string; version: string; sha256: string; code_sha?: string; declaration_sha?: string}>
}
```

### Node

```ts
type GraphNode = {
  id: string,                    // page_<uuid> / n_<uuid> / route_<hash> / script_<uuid>
  kind: 'source' | 'operator' | 'route' | 'script',
  title: string,
  position: {x: number, y: number},
  params: Record<string, unknown>,
  input_count: number,           // 可变端口算子的实际输入数（默认 1）
  operator?: string | null,      // kind=operator 时的算子 id
  source?: DataSource | null,    // kind=source
  route?: RouteDefinition | null,// kind=route（保存时整条子图快照）
  script?: ScriptSnapshot | null,// kind=script
  context_params?: Record<string, unknown>
}
```

### DataSource（source 节点）

```ts
{
  reader: string,                // Reader id，如 FastaReader / PdbReader / CsvReader
  path: string,                  // 相对 base_dir 的路径；远端时是远端 workspace 相对路径
  dims: string[],                // 必须与 reader 输出契约一致
  labels: Record<string, unknown>,
  args: Record<string, unknown>, // Reader 参数（分隔符、链选择、压缩方式等）
  location?: TargetRef,          // {kind:'local'} | {kind:'ssh', profile_id, node?}
  storage_ref?: StorageInputRef  // 大文件存储引用（不进 workspace）
}
```

> 历史坑：`dims/labels/args/location` 必须在 `source` 内（顶层会被忽略）；`dims` 必须匹配 Reader 契约，否则执行时 `input file/dimension mismatch`。

### Edge

```ts
{
  id: string,
  source: string, sourceHandle: string,   // 输出端口名
  target: string, targetHandle: string,   // 输入端口名（in_0/in_1/...）
  adaptation?: {mode:'auto'|'disabled'|'fixed', converters: string[]} | null
}
```

`adaptation` 控制是否允许自动插入格式转换器；`fixed` 固定 converters 链，`disabled` 禁止转换（不兼容即失败）。

### ExecutionConfig

```ts
{
  kind: 'local' | 'ssh',
  profile_id?: string,           // kind=ssh
  mode?: 'manual' | 'auto',      // auto：计划器决定放置，节点级选择禁用
  node_targets?: Record<string, TargetRef>,   // 节点级目标
  file_locations?: Record<string, TargetRef>, // 输入文件位置覆盖（key = "<node>.params.<k>" 等）
  eligible_targets?: TargetRef[],
  max_parallel_tasks?: number,   // 0 = 不限制（不要用，admission 会按 CPU 数放大预留）
  node?: string                  // Slurm 节点名（设备=节点）
}
```

## 5.2 Workspace（schema_version 1）

```ts
{
  schema_version: 1,
  active_id: string,
  documents: [{id, graph, viewport?: {x,y,zoom}, workflow_id?, workflow_version?}],
  closed_documents?: [...],      // 最近 10 个
  panel_widths?: {library: number|null, inspector: number|null}
}
```

存储位置：`<data_dir>/workspace.json`（桌面与 headless 共用 `data_dir` 时同一份）。

## 5.3 Job

```ts
{
  id: string,                    // 本地 <uuid>；远端 ssh-<profile>-<remote_id>
  name: string,
  status: 'queued'|'preparing'|'uploading'|'waiting_connection'|'running'
         |'complete'|'failed'|'cancelled'|'interrupted'|'recovery_required',
  created_at, finished_at?,
  error?: string|null,
  graph?: Graph, order?: string[], node_owners?: Record<string,string>,
  allocation?: {budget_bytes, reserved_bytes, cpu_threads, gpu_count, ...},
  execution_plan?: ExecutionPlan,
  admission?: {status, reason?, error?},
  progress?: {phase, completed, total, percent?, bytes_done?, bytes_total?, current?},
  summary?: {steps: [{name, export_path, figures?}], memory_report?, ...},
  report?: {artifacts: Artifact[], budget_bytes, managed_peak_bytes, sampled_rss_peak_bytes, plans: [...]},
  spill_counts?: {planned, emergency, correction, final},
  remote?: {profile_id, job_id, name, workspace},
  children?: unknown[]
}
```

### Artifact

```ts
{
  artifact_id: string,
  name: string,
  kind?: 'form'|'file',
  shape: number[], dtype: string,
  ram_estimate_bytes: number,
  disk_uri: string|null,         // 远端为相对 uri；本地为路径
  source_uri?: string|null,
  storage: string,               // 'managed' | 'linked' | ...
  external_file_bytes?: number
}
```

## 5.4 端口契约（PortContract）

```ts
{
  kind?: 'form' | 'file' | ('form'|'file')[],
  data_format?: {logical_type, representations: string[], metadata?},
  version?: number,
  ndim?: number,
  dims?: string[]|null,          // 维度名，如 ['sample','feature']
  numeric?: boolean,
  info?: Record<string, {type?, items?, const?, enum?, optional?, min?, display?}>,
  labels?: Record<string, string[]|null> | {dim, values, optional?}[],
  labels_any?, labels_axis?,
  parallel?: {dim?, fields, allow_label?}[],
  axis_info?, reader?, info_open?
}
```

兼容性检查（`api.contracts`）返回：

```ts
{nodes: {id: {inputs: (PortContract|null)[], outputs: PortContract[]}},
 edges: [{id, source, target, status:'compatible'|'incompatible'|'unknown',
          reasons: string[], conversion_plan?: ConversionPlan|null,
          format_unresolved?: boolean}]}
```

## 5.5 远端模型

```ts
RemoteProfile = {id?, name, host, port, username, auth:'password'|'key'|'agent',
                 key_path, python, app_dir, workspace, mode:'exec'|'shell',
                 menu_choice, environment?:'managed'|'existing', managed_root?}
RemoteStatus  = {profile, fingerprint?, connected, info?}
RemoteInfo    = {catalog, history?, system, version, python, workspace,
                 automatic_memory_*; handshake?: {version, server_id, catalog_digest,
                 dependency_revision, capabilities[], operator_protocol}}
RemoteLibraryCheck = {error?, local_revision?, remote_revision?, supported?,
                      missing_count?, changed_count?, replacement_required?,
                      build?: {local, remote, matches},
                      packages?: [{name, version, remote_version, missing[], disabled[],
                                   changed?, replaces, selectable, reason?}]}
```

## 5.6 磁盘布局

### 本地 data_dir（默认 `%LOCALAPPDATA%/Operon/studio` 或安装树 `workspace/.studio`）

```
data_dir/
├─ workspace.json            # 页签草稿
├─ preferences.json          # 语言/外观/并行
├─ jobs/<id>/                # job.json, events.jsonl, console.log, parameters.json,
│                            # launcher.events.jsonl, output/, logs/
├─ workflows/route_<12hex>.json   # 已注册路线（启动时全量加载！）
├─ workflows/route_<id>/
├─ library/                  # 插件/库安装、builtin_packages.json
├─ environments/             # env-<hash>/（隔离 Python）
├─ remote/profiles.json      # 服务器配置（密码不落盘）
├─ exchange/<profile>/       # 传输缓存（结果/图表/导出）
├─ submissions/*.json        # MCP/HTTP 提交记录（state/job_id）
├─ instances/*.json          # headless 实例发现
├─ service.log               # headless 启动日志
└─ agent/.headless-owner.lock, agent/.start.lock
```

### workspace（用户数据）

```
workspace/
├─ <task>/in/                # 输入（PDB/FASTA/CSV）
├─ <task>/results/req-<id>/  # 远端作业结果（远端路径；本地镜像待实现）
└─ .studio/                  # 与 data_dir 重叠的运行时状态（桌面常用）
```

### 远端 managed-v1

```
/public/home/<user>/Operon/
├─ managed-v1/
│  ├─ code-<build>/          # 上传的程序（只读）
│  ├─ env-<build>/           # venv + operon_builtin_library
│  ├─ workspace/             # 用户 workspace（输入/结果/路线）
│  └─ readiness.json         # 安装完成标记
```

## 5.7 错误模型

所有 HTTP 错误返回：

```json
{"error": {"code": "...", "message": "...", "details": {...}}}
```

前端 `ApiError`：`message/nodeId/status/code/details`。常见 code：

| code | 场景 | UI 行为 |
| --- | --- | --- |
| `invalid_request` | 参数/图非法 | toast + Inspector 定位 `nodeId` |
| `not_found` | job/route/artifact 不存在 | toast |
| `local_only` | 非 loopback 访问 | 拒绝（桌面/headless 安全边界） |
| `host_key_required` | 首次 SSH，指纹未信任 | 弹指纹确认 |
| `library_conflict` / `library_in_use` | 库安装冲突/被作业占用 | 列出冲突包 |
| `service_start_failed` / `service_start_timeout` | headless 起不来 | 显示 `service.log` 路径 |
| `remote_unavailable` | SSH 断/未连 | 连接面板 |

## 5.8 构建身份

- `application_version`：`pyproject.toml [project].version`（否则 `operon.__version__`）。
- `build_id`：`source_archive()` 的 tar 字节 sha256（排序成员、mtime=SOURCE_EPOCH）。
- `library_release`：`library/registry.json` 的 `{version, sha256, name, descriptors, packages}`。
- `plugin_lock`：保存时冻结“包 + 版本 + 文件 sha + 实现 code_sha + 声明 sha”。
