# 06 代码打架清单（证据 / 影响 / 修法）

> 每一条都来自本次排查的真实代码路径或实测现象。等级：P0=会让服务起不来/丢作业；P1=产生错误结果或长时间卡住；P2=体验/维护性问题。

## C1 [P0] 一条坏路线让整个服务起不来

- 证据：`src/web/routes.py:306` 的 `RouteLibrary._reload` 对任一文件解析失败 `raise ValueError("无法读取保存的路线，原文件已保留：…")`；`JobService.__init__`（`src/web/service.py:173`）直接调用它。
- 现象：`operon ... servers list` 报 `service_start_failed`；桌面上仍能起 UI，但远端连接/作业接口不可用，表现为“正在连接或准备环境”。
- 修法：`_reload` 改为逐文件 try/except，坏文件收集到 `self.invalid[]`，`/api/routes` 返回 `invalid` 列表并在 UI 标红；只在“显式打开该路线”时报错。加单测：放一个坏 JSON，服务必须能起。
- 验收：坏文件存在时 `GET /ready` 200，`GET /api/routes` 返回 200 且含 `invalid`。

## C2 [P0] `__pycache__` 过期导致“源码改了、行为没变”

- 证据：`runtime/python/Lib/site-packages/operon/planning/__pycache__/graph_models.cpython-311.pyc`（源 mtime 2026-11-27 22:54，pyc 16:20）未失效；import 出的 `ExecutionTarget` 只有 `kind/profile_id`，源文件其实已有 `node`。
- 现象：`SavedWorkflow` 读回 `source.location.node` 报 `Extra inputs are not permitted` → `RouteLibrary` 抛错 → C1 连锁。
- 修法：安装/升级脚本在复制源码后清 `__pycache__`；`operon` 启动时对比源 mtime 与 pyc，或统一 `PYTHONDONTWRITEBYTECODE=1`（桌面已 `-B`，但安装树预编译的 pyc 仍会被 import）。
- 验收：改 `graph_models.py` 后无需手工删 pyc，行为立即生效。

## C3 [P0] 服务重启 reconcile 打断所有在跑作业

- 证据：`src/web/service.py:552-560`（preparing + owner 死 → `interrupted`）、`:611-613`（running + worker 停 → `interrupted`，文案“本地服务重启，之前的任务未完成。”）。
- 现象：桌面重启/第二个实例启动/headless 实例启动，都把另一个实例的作业标 interrupted；远端 worker 可能还在跑（状态与真实执行分叉）。
- 修法：作业归属加 `service_instance_id`；reconcile 只处理“本实例创建且 owner 心跳超时”的作业；跨实例的作业标 `orphaned`（不写 interrupted），由新实例接管轮询；或彻底禁止共用 `data_dir`（启动时检测并拒绝）。
- 验收：A 实例跑作业时启动 B 实例，A 的作业状态不变；A 被杀后 B 能接管而非误判。

## C4 [P1] 安装 worker 占锁 + 文案误导

- 证据：`RemoteManager.connect` 在 `self.connecting[key]` 有事件时抛 `此服务器正在连接或准备环境。`；`start_install` 已有 worker 时返回 `{started:false, running:true}`；安装线程常停在 `正在连接 SSH`。
- 现象：用户点“连接”永远同一句；没有阶段/进度/取消入口；反复重启桌面又触发新安装。
- 修法：`connecting` 改为可查询的阶段对象（`phase/progress/started_at/error`），`GET /api/remote/<key>/setup` 返回它；`connect` 在 installing 时返回 409 + 阶段，而不是笼统报错；UI 显示阶段与“取消安装”。
- 验收：安装中调用 connect 得到明确阶段；UI 能看到“上传/装依赖/准备环境”。

## C5 [P1] 两套提交入口语义不同

- 证据：HTTP `POST /api/jobs` 只收 `graph`（`src/web/api.py`），MCP `operon_submit` 支持 `workflow_id + expected_version + request_id + max_parallel_tasks`；`/api/v1/jobs` 在部分文档/客户端被当别名但服务端以 `/api/jobs` 为准。
- 现象：`POST /api/v1/jobs` 会被路由到别处/404；MCP 与手写 HTTP 的 `request_id` 幂等、`max_parallel_tasks` 行为不一致。
- 修法：统一成一个 `submit(graph|workflow_id, request_id, max_parallel_tasks)` 服务函数；HTTP/MCP 只做参数映射；`/api/v1/jobs` 显式 308 到 `/api/jobs` 或实现别名。
- 验收：同一图从 HTTP/MCP 提交，job 字段、幂等、并行度一致。

## C6 [P1] `validate` 与 `contracts` 两套校验

- 证据：`/api/validate`（`api.py`）跑完整 compile；`/api/contracts` 只算端口契约；前端每次图变 180 ms 调 contracts，点“检查”再调 validate。
- 现象：两边结论可能不同（contracts 说 compatible，validate 说 blocked），UI 同时显示两种红/绿；大图频繁 contracts 请求。
- 修法：contracts 复用 compile 的中间结果并缓存（按 graph signature）；validate 返回后把 `contracts` 一并带回；前端只保留一个“检查”状态源。
- 验收：同一图两接口结论一致；图编辑 1 分钟内请求数下降。

## C7 [P1] 作业状态与远端真实状态分叉

- 证据：本地 `job.json` 的 `status` 由桌面 reconcile/轮询写；远端 `req-*/job.json` 由 remote server 写；两者没有强制对账（`RemoteManager.job()` 只在被调用时刷新）。
- 现象：桌面显示 `interrupted`，远端 `squeue` 仍在跑；或反之显示 running，远端已 failed。
- 修法：以远端为准的 `authoritative_status` 字段；桌面标 interrupted 前先 `remote job` 查询；SSE 事件带 `source=local|remote`。
- 验收：杀桌面后远端作业继续跑，重连后状态自动纠正而不是永久 interrupted。

## C8 [P1] 结果不回传：远端只是暂存，本地没有镜像

- 证据：`RemoteManager` 只有 `preview/artifact/artifact_file/export_file/figure_file/result_files/result_file`（按需），作业终态没有“下载整目录”的钩子；本地 `jobs/<id>/output` 只对本地作业有内容。
- 现象（用户实测）：远端 `results/req-42c328.../artifacts/exports/...` 有 15 个 FASTA，桌面结果面板只能逐个预览/下载，task 文件夹里没有；用户不得不手工 scp。
- 修法（建议）：作业进入终态（complete/failed）后，后台任务调用 `result_files` → 逐个 `output_file` 下载到 `<本地 workspace>/<base_dir>/results/<job_id>/`（保留相对路径），写 `job.sync = {status,path,files,bytes,error}` 并推送事件；大文件用已有 `TransferClient` 断点续传；提供 `POST /api/jobs/{id}/sync` 手动重试与 `sync=false` 关闭。
- 验收：远端作业完成后 30 s 内本地 task 目录出现完整结果；断网重试可续传；UI 显示同步进度。

## C9 [P2] `/api/jobs` GET+POST 同路径、返回体巨大

- 证据：同一路径既列表又创建；MCP `operon_jobs` 曾返回 4.5 MB（全部历史 + 每 job 的 graph/events）。
- 修法：GET 增加 `summary=true` 默认、分页（`limit/cursor`）、不返回 `graph`；创建改 `POST /api/jobs` 保留但文档标注；MCP 默认 brief。
- 验收：100 个历史作业时 GET < 1 MB。

## C10 [P2] 库/插件三套命名

- 证据：`/api/library/state|manage|install`（单数，内置库状态）与 `/api/libraries`（复数，安装记录/删除）并存；`/api/plugins/*` 又是插件包管理；前端 `PluginPanel` 同时调两套。
- 修法：文档明确三者边界（builtin state / library records / plugin packages），或合并成 `/api/packages` 一套。
- 验收：新同事只看文档能选对端点。

## C11 [P2] 环境端点别名与动词不一致

- 证据：`/api/v1/nodes`、`/api/v1/environments/*` 与无版本别名重复；`/api/remote/{key}/library/check` 是 POST，`plan/status` 是 GET。
- 修法：保留 v1 作为唯一版本前缀或全部去版本；统一动词（查询 GET、变更 POST）。
- 验收：OpenAPI/文档只出现一套。

## C12 [P1] 库哈希覆盖全库，单文件改动让全部实现失效

- 证据：`operon_sdk/declarations.py:106-112` `code_files()` 对 `src/task/step/steps/**` + `src/reader/readers/**` 全部 `.py` 取并集；`:115-121` 哈希 relative path+文本。
- 现象：改一个算子（甚至换行符）→ 所有算子/Reader 的 `code_hash` 变 → 远端 `Implementation code hash mismatch`。
- 修法：按“包/目录”分桶哈希（每个算子只哈希自己文件 + 声明），或 manifest 记录 per-file sha 并在校验时只查该算子文件；过渡期在 CI 里强制 LF。
- 验收：改 A 算子不影响 B 算子的校验。

## C13 [P1] seed 与 pinned 双树 + 构建脚本顺序坑

- 证据：`t_rebuild.py` 在 `-I` 下 build 从 site-packages 解析 root（写 pinned manifest），随后又 `copyfile(SEED, PIN)` 用旧 seed 覆盖；正确是 build 后 `PIN → SEED`。
- 现象：manifest code_sha 永远是旧的，改库不生效；本次已用 `t_rebuild2.py` 修复。
- 修法：把“build + 同步”收敛为一个 `operon registry build --sync-seed` 命令；CI 校验 seed/pinned 逐字节一致 + manifest 与树一致。
- 验收：build 后 `PdbReader.code_sha` 与实测一致，无需手工脚本。

## C14 [P2] 构建身份包含 library，却排除 frontend

- 证据：`provision.py:61-99` allowlist 含 `library/seed/**`，不含 `frontend/`。
- 现象：改前端不会触发远端重装（好），但改 `docs/` 也不影响 build（好）；改 `library/seed` 却要全量重装（代价大）。
- 修法：库版本与 app 版本分离（已有 `library_release`），远端 code 与 library 分目录安装，库变更只换 library 层。
- 验收：改算子只需传 library zip，不重装 venv。

## C15 [P2] i18n key = 中文原文

- 证据：`frontend/src/i18n/index.ts` + `zh-CN.json`（1130 key）。
- 现象：改中文文案即改 key，英文映射容易漏；动态拼接的句子无法翻译。
- 修法：长期改语义 key（`node.save.title`），短期加 lint 检查 `t()` 字面量与 json key 一致。
- 验收：`npm run lint:i18n` 零缺失。

## C16 [P2] `memory.budget_mb` 保存时被裁掉

- 证据：实测 graph 的 `memory.budget_mb` 在 workflow save 后消失；只有 `runtime.execution.max_parallel_tasks` 生效。
- 现象：用户设置了预算但执行不用；admission 用 `reserved = budget/slots` 计算，`max_parallel_tasks=0` 时 slots=CPU 数 → 单作业预留被放大 → `Worker tree RSS exceeds reservation`。
- 修法：保存时保留 `memory` 全字段（或迁到 `runtime.memory`）；admission 显式读取并 clamp 到 [最小, 物理内存]；文档写清 `max_parallel_tasks` 语义。
- 验收：设置 8 GB 预算后 `job.allocation.budget_bytes` 等于 8 GB。

## C17 [P2] `GET /api/remote/<key>/setup` 既是状态又是轮询

- 现象：前端每 2 s 拉一次；安装期间该端点本身可能被 install 线程的锁阻塞（曾 60 s 超时）。
- 修法：状态查询走无锁快照（内存 dict），安装日志单独 `GET .../setup/log` 分页。
- 验收：安装中状态查询 < 100 ms。

## C18 [P2] 复制/粘贴双通道

- 证据：`App.tsx` 同时监听 `keydown` 的 Ctrl+C/V 与原生 `copy/cut/paste` 事件；两条路径都调 `copyFragment/pasteFragment`。
- 现象：某些浏览器/WebView 下会双写剪贴板或双粘贴。
- 修法：只保留原生事件（或只保留 keydown），另一条加 `preventDefault` 互斥。
- 验收：复制一次、粘贴一次。

## C19 [P2] 远端 state 覆盖本地草稿

- 证据：`agentBridge.recoverWorkspace(base, local, remote)` 以 remote 优先；收到远端 state 后 `setSaved(true)`。
- 现象：Agent 推送旧快照会覆盖用户未保存编辑，且不提示。
- 修法：三方合并（base/local/remote），冲突页保留本地并提示“远端有更新”；`setSaved` 只在远端 version > 本地时。
- 验收：本地未保存编辑不丢失。

## C20 [P2] 状态枚举前端/后端不一致

- 证据：前端 `Job.status` 8 态，后端出现 `recovery_required`；`Results.statusLabel` 未覆盖 → 显示原始英文或空白。
- 修法：共享一份 schema（生成 TS 类型），前端加 fallback 文案。
- 验收：任何后端状态都有中文标签。

## C21 [P1] 桌面与 headless 共用 data_dir 的实例治理缺失

- 证据：mutex 只约束桌面；headless `ensure_service` 只看 `instances/*.json` 与 api_version，不区分“桌面实例”与“headless 实例”。
- 现象：`operon service start` 可能复用桌面实例（好）或另起一个（坏），随后 C3 触发。
- 修法：实例描述加 `kind: desktop|headless` 与 `capabilities`；`ensure_service` 优先复用 desktop；桌面启动时若发现 headless 占用则接管或提示。
- 验收：任意时刻同一 data_dir 只有一个“作业所有者”。
