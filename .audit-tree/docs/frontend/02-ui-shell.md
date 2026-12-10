# 02 界面结构与交互逻辑

> 前端是单页应用：`main.tsx` → `<Studio/>`（`App.tsx`，1,952 行）→ 所有面板。没有路由（react-router），“页面”是**文档页签**（Graph），不是 URL。样式集中在 `styles.css / workspace.css / execution.css / remote.css / settings.css / planPanel.css / largeResources.css / viewers.css / collaboration.css / tokens.css`。

## 2.1 整体布局（自上而下）

```
studio-shell
├─ header.topbar
│   品牌 | DocumentTabs（页签） | 保存 | 设置 | 文件▾ | Agent | 执行位置▾ | 检查 | 任务 | 执行计划 | 历史 | ▶运行/■停止
├─ div.workspace
│   ├─ aside.library（算子库，可拖宽 200–360）
│   ├─ div.canvas-column
│   │   ├─ main.canvas-area（标题/元信息/工具栏 + ReactFlow + 空画布引导 + HelpTip + 缩放控件 + CollaborationActivity）
│   │   └─ Results（运行结果，可折叠）
│   └─ div.inspector-wrap → Inspector（可拖宽 256–420）
├─ footer.statusbar（保存状态 | 作业状态 | 算子数 | 版本）
├─ 右键菜单 / PortTemplateMenu / EnvironmentMenu
├─ 对话框：RuntimeStatusPanel、PlanPanel、CanvasPlanDialog、PluginPanel、WorkflowPicker、
│           SaveWorkflowDialog、AgentPanel、SettingsPage、RemoteFilePicker、StorageFilePicker
└─ toast（错误 9 s，成功 3.5 s）
```

### 顶栏按钮

| 控件 | 行为 | 实现 |
| --- | --- | --- |
| 保存 | 打开 `SaveWorkflowDialog`（命名 + 版本 + 是否注册路线） | `save()` |
| 设置 | `SettingsPage`（外观/语言/并行/查看器/远端） | `settingsOpen` |
| 文件▾ | 新建/导入/导出 YAML/打开工作流/示例 | `workflowFiles.ts` |
| Agent | `AgentPanel`（协作会话、Agent 安装、上下文复制） | `agentBridge` |
| 执行位置▾ | 整图 local / 某 SSH profile；节点级目标在 Inspector | `withExecution` |
| 检查 | `api.validate` → preflight 结果 | `validate()` |
| 任务 | 打开最近作业/任务列表页签 | `resultsExpanded` |
| 执行计划 | `PlanPanel`（执行单元、传输、告警） | `plan` |
| 历史 | 历史作业列表 | `history` |
| ▶运行 | 有坏输出/未检查时先弹 `CanvasPlanDialog`；确认后提交 | `run()` |
| ■停止 | `api.cancel(job.id)` | `stop()` |

## 2.2 文档/页签模型

- `documents: WorkspaceDocument[]`：每页 `{id, graph, viewport?, workflow_id?, workflow_version?}`。
- 上限 **20 页**；关闭的页进 `closed_documents`（最多 10），可从“打开工作流”恢复。
- `activeId` 指向当前页；`DocumentTabs` 显示标题、未保存圆点、关闭 ×、新建 ＋。
- 每页独立撤销栈 `documentHistory[id] = {past, future, selection}`，主栈各 30；`agentBridge` 接管时撤销走远端。
- 视口（x/y/zoom）随页保存；`onMoveEnd` 写回，切页恢复。
- 重命名：双击页签或 `updateNode` 对 source 标题的联动；标题默认取 `graph.name`。

## 2.3 自动保存与草稿

- 触发：`graph`/`documents`/`activeId`/`panelWidths` 任一变化 → **500 ms 防抖**。
- 写入：`captureWorkspace()` 生成 `{schema_version:1, active_id, documents:[{id,graph,viewport,workflow_id,workflow_version}], closed_documents, panel_widths}` → `api.saveWorkspace`。
- 桌面模式：宿主关窗时发 `prepare-close`，前端 flush 成功后回 `draft-saved`，失败回 `draft-save-failed`（宿主最多等 5 s 再确认强退）。
- 失败提示“未能保存草稿”，`saved=false` 在状态栏显示“未保存”。
- 注意：自动保存写的是**工作区草稿**，与“保存工作流”（正式版本、plugin_lock）是两件事；后者只在 `SaveWorkflowDialog` 确认时发生。

## 2.4 算子库（左栏）

- 数据来源：`librarySource` = `"local"` 或某个远端 profile id；**单选，不做并集**（远端模式下目录来自该服务器的 handshake catalog）。
- 搜索框：按 id/title/别名/描述过滤；`/` 聚焦；大小写不敏感；中英文都匹配（本地化包）。
- 分区（`LibrarySection`，可折叠）：**输入数据**（Readers）、**路线**（Route）、**算子**（按 category 分组）。
- 每个条目：图标/缩略图、标题、端口数；拖拽到画布即创建节点；双击/回车也可插入到视口中心。
- “已删除”开关：`libraryState.disabled/hidden`；删除只是禁用（可恢复），不是卸载。
- `＋ 添加算子` → `AddOperators`（扫描本地源码目录/安装库、拖入脚本、导入 zip）。
- 库管理入口 → `PluginPanel`（管理/依赖/安装/源码目录）。
- 运行状态入口 → `RuntimeStatusPanel`（环境、准备、日志）。
- 宽度拖拽 `PanelResizeHandle`；`resolvePanels` 按窗口宽度给默认值（≤760 用 224；≤1180 用 200；更宽按 8–10% 增长），上限 360；窗口变窄时只压缩显示，不改用户偏好。

## 2.5 画布（ReactFlow）

### 节点类型

| kind | 生成 | 端口 | 说明 |
| --- | --- | --- | --- |
| `source` | Reader 拖入 / 文件拖入 | 无输入，1 输出 | `source:{reader,path,dims,labels,args,location}`；本地文件可上传，远端文件用 `RemoteFilePicker`，大文件用 `StorageFilePicker` |
| `operator` | 算子拖入 | `input_count` 个输入 + 输出 | 多输入算子可在 Inspector 增减输入；端口契约来自 catalog |
| `route` | 路线拖入 | 由 `route.interface` 决定 | 原子执行单元：整条路线只占一个执行目标；内部节点不参与外层调度 |
| `script` | 拖入 .py/.R/.c/.cpp 或粘贴 | 由 `script.inputs/outputs` 决定 | 代码快照 + 参数 schema；`ScriptInspector` 编辑 |

节点显示：标题、算子图标、状态环（running 动画/finished 勾/失败红）、契约冲突角标、远端目标角标、环境缺失角标、输入输出端口的类型/维度标签。

### 连线

1. `onConnect` → 目标端口已有边则拒绝并提示。
2. `wouldCycle` 防环。
3. 取两端 `PortContract` → `api.contracts(candidate)` 做兼容性检查：
   - `compatible`：允许，边上显示转换计划（若代表需要转换）；
   - `incompatible`：拒绝，记录 `invalid` 原因，节点描红；
   - `unknown`：允许但提示“无法静态判定”。
4. 连线后 graph 变化会触发 180 ms 防抖的全图契约检查（`contractSignature` 防陈旧结果）。

### 其它交互

- 框选（Shift）、多选拖动、Delete/Backspace 删除、Space 平移、滚轮缩放（0.2–1.6）、双击空白 `fitView`。
- 拖拽整图快照只在 `onNodeDragStart` 记一次，`onNodeDragStop` 提交一次（一次撤销）。
- 复制/粘贴/副本：fragment JSON 含节点+内部边+相对坐标；`Ctrl+D` 复制选中；`Ctrl+T` 新建页签。
- 端口模板：右键节点 → `PortTemplateMenu`（按 catalog 的 `input_count` 模板增减输入）。
- 文件拖入：`scriptDrop` 识别脚本；其它文件按扩展名匹配 Reader，创建 source 节点并自动读取维度（能读则填，读不到留空待 Reader 解析）。
- 空画布引导：示例图（`bootstrap.demo`）+ “拖入算子/文件”提示 + 快捷键 HelpTip。
- 协作：`CollaborationActivity` 显示远端 Agent 在线状态/最近事件；远端 state 到达时画布被接管（见 2.10）。

## 2.6 检查器（右栏 Inspector，730 行）

三态：无选中 → 图级设置；选中节点 → 节点参数；`settings=true` → 工作流设置。

| 区域 | 内容 |
| --- | --- |
| 头部 | 节点标题（可改）、类型、删除、关闭；script 节点可切“代码/参数” |
| 执行 | 该节点的执行目标（本机/服务器；auto 模式禁用）、文件位置覆盖（`file_locations`） |
| 参数 | 按 `Parameter.group` 分四组：分析参数 / 工具与环境 / 资源与性能 / 高级参数；支持 string/number/integer/choice/boolean/list/json/scalar；`option_labels` 本地化；必填校验；`path_kind` 打开文件选择器 |
| 输入端口 | 每个输入的契约要求（dims/labels/info）与当前来源是否满足；“断开”按钮 |
| 输出 | 输出名、维度、`memory.keep` 勾选（保留到内存，供下游复用） |
| Reader | 文件路径/维度/标签/参数；上传、远端浏览、存储浏览；压缩文件与 companion 文件提示 |
| 脚本 | 语言、文件名、代码、依赖、输入输出文件契约；`api.scriptInspect` 校验参数声明 |
| 路线 | 路线 id/version、输入输出绑定、打开定义 |
| 预检 | `preflight` 结果（ready/blocked + 原因），点击“检查”刷新 |
| 流程设置 | `graph.memory`（启用/自动 spill/预算/进程上限/磁盘上限）、`base_dir`、图名 |

## 2.7 结果面板（Results，645 行）

页签：**运行结果 / 日志 / 任务 / 历史**（`tab` 由外部状态控制）。

- 运行结果：
  - 步骤列表（`job.summary.steps`）：名称、导出路径、图表缩略图；
  - 产物表（`job.report.artifacts`）：形状/dtype/内存估算/磁盘 URI；点击预览（服务端采样，最多 20 行/点）；
  - 预览支持表格/点集/直方图；大数组不整块下载；
  - 下载单文件/全部（`api.downloadArtifact` / `downloadArtifacts`），图表另存（png/pdf/svg）；
  - “查看器”设置（`ResultViewers`）。
- 日志：`consoleText`（SSE 增量，最多保留 5,000 条事件/文本截断标记），自动滚底、复制、清屏。
- 任务：当前作业的节点进度、阶段（准备/上传/连接/运行）、分配、错误、取消。
- 历史：`history`（每 2 s 轮询），按时间倒序，显示状态/耗时/目标；“恢复到此图”把 `job.graph` 载入当前页。
- 折叠：`collapsed` 由底栏/顶栏切换；`stale` 表示当前图与作业图 signature 不同，节点状态不再显示。

## 2.8 对话框与面板

| 组件 | 行数 | 触发 | 职责 |
| --- | --- | --- | --- |
| `RuntimeStatusPanel` | 1,070 | 运行状态/环境菜单 | 环境快照、准备/重试/修复/取消、日志抽屉、资源进度、就绪度汇总；远端环境与本地环境同表 |
| `Inspector` | 730 | 常驻右栏 | 见 2.6 |
| `LargeResourceSection` | 658 | 设置/资源 | 大资源（模型权重/数据库）下载、链接、清理 |
| `Results` | 645 | 常驻底部 | 见 2.7 |
| `PluginPanel` | 174 | 库管理 | 已装包、启用/禁用、依赖检查、安装 zip、源码目录 |
| `RemotePanel` | 211 | 设置→服务器 | profile 列表、连接、安装、刷新、信任指纹、库同步、环境、池 |
| `SettingsPage` | — | 顶栏设置 | 外观/语言/并行/查看器/远端（内嵌 RemotePanel） |
| `PlanPanel` | 181 | 执行计划 | 执行单元、目标、估计字节、传输、告警、导出计划 |
| `CanvasPlanDialog` | 100 | 运行/导出前 | 计划摘要 + “直接运行/高级计划/环境” |
| `WorkflowPicker` | — | 文件▾打开 | 已保存工作流列表、版本、注册状态 |
| `SaveWorkflowDialog` | — | 保存 | 名称、版本、是否注册路线、保存后冻结 plugin_lock |
| `AgentPanel` | — | 顶栏 Agent | 协作会话、Agent 命令、安装、上下文复制 |
| `DocumentTabs` | — | 顶栏 | 页签 |
| `RemoteFilePicker` / `StorageFilePicker` | — | Reader 选择文件 | 远端浏览（分页）/ 存储根浏览 |
| `EnvironmentMenu` | — | 右键节点 | 该节点所属环境的准备/修复入口 |
| `TaskManager` | — | 任务 | 作业/任务列表与取消 |
| `PortTemplateMenu` | — | 右键节点 | 输入端口模板 |

## 2.9 快捷键与剪贴板

| 键 | 行为 |
| --- | --- |
| Ctrl+S | 保存工作流（对话框） |
| Ctrl+Z / Ctrl+Y | 撤销/重做（Agent 接管时走远端） |
| Ctrl+A | 全选节点 |
| Ctrl+C/X/V | 复制/剪切/粘贴 fragment（系统剪贴板优先，失败回退内部） |
| Ctrl+D | 选中节点副本 |
| Ctrl+T | 新建页签 |
| Delete/Backspace | 删除选中（busy 时禁用） |
| Enter | 打开选中节点 Inspector |
| `/` | 聚焦算子搜索 |
| Esc | 关闭菜单/库/Inspector/导出/对话框 |
| Shift+拖拽 | 框选 |
| Space+拖拽 | 平移画布 |

## 2.10 Agent 协作桥（agentBridge.ts）

- `CanvasBridge` 每 **350 ms** tick：读当前 workspace → `presence()` → `receive()`/`notify()`；`start()` 前不发。
- 入站：远端 `state`（workspace）到达 → 用 `recoverWorkspace(base, local, remote)` 合并（远端优先，保留本地未冲突页），`setSaved(true)`，更新 `revision`。
- 出站：本地编辑 → `notify` 事件（带 `seq/revision/actor`）；节流由 tick 控制。
- 高亮：近 10 s 非本地事件 → `agentHighlights` 节点高亮 6 s；`CollaborationActivity` 显示“Agent 正在编辑/最近改动”。
- 安全：桥只在 `bootstrap.desktop` 且宿主提供 `chrome.webview` 时启用；否则纯本地。
- 已知风险：远端 state 覆盖本地未保存页（`recoverWorkspace` 的合并策略），以及 `undo` 走远端时本地栈不同步——见 06。

## 2.11 国际化与外观

- 所有 UI 文本 `t("中文原文")`；`zh-CN.json` 为源，`en.json` 映射；1130 个 key。
- `preferences.language`：system / zh-CN / en；system 跟随 `navigator.language`；切换写回 `api.savePreferences` 并 `document.documentElement.lang`。
- 外观：主题（light/dark/system）、字号/密度、图标的 `OperatorIcon/OperatorArtwork`；存 `preferences.appearance`。
- 面板宽度存 `workspace.panel_widths`（每用户），不是 preferences。

## 2.12 状态与生命周期（速查）

| 状态 | 所有者 | 持久化 | 关键转换 |
| --- | --- | --- | --- |
| 当前文档/页签 | `App.tsx` | workspace.json（500 ms 防抖） | 新建/切换/关闭/恢复 |
| Graph 编辑 | `App.tsx` + undo 栈 | 同上 | commit/patch；busy 时只读 |
| 保存的工作流 | 后端 `workflows/` | `route_<id>.json`/版本 | SaveWorkflowDialog → api.saveWorkflow |
| 路线注册 | 后端 `routes.py` | route file + registry | 保存时注册/库管理注册 |
| 作业 | 后端 JobService | `.studio/jobs/<id>` | 见 04 |
| 远端连接 | RemoteManager | profiles.json + 内存 | 见 04 |
| 环境 | Application/environments | env 目录 + snapshot | 见 04 |
| 算子库目录 | catalog | 磁盘 + 内存 | plugin refresh / install |
| 偏好 | preferences | preferences.json | 设置页即时保存 |
