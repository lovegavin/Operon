# 补丁：资产计划控制面（D50 / M1c）

状态：本地部分实现完成；集中目录 / 编辑器 / 多传输源 / 本地链接为 2026-12-11 定稿、代码未实现（§8）。
分支 `release/candidate`，不 push。基线：protocol 4.0 / library 3.0.0，1079 个算子随源码带 `<op>.asset-plan.json`，
构建生成库级并集 `library/seed/asset-plan.json`（`asset-plan/1`，`entries` 展平 + `operators` 归属表）。
关联：主设计 `docs/OPERON_TECH_REPORT.md` §2.9.4–§2.9.5.1、§27（D50）、§5.3 缺口 6；可视化编辑器
`docs/design/ASSET-LINK-UI-2026-12-11.md`；24 步验收 `docs/design/E2E-ACCEPTANCE-2026-12-11.md` §3.1/§3.2；
审计 `docs/audits/AUDIT-ASSET-PLAN-2026-12-11.md`。

## 0. 单一模型约束

资产库只有一张控制面：`asset-plan/1`；缺口查询、下载指导、环境组装请求都以计划为输入/输出，
`environment.lock.json` 与旧 catalog 只能派生计划或只读核对。**计划文件夹是接收方唯一的入站面**，来源靠
`origin` 块与文件名区分，接收方只读使用、不得改写。

禁止：

- 按 `environment.lock.json` 直接安装或下载（`assets install --lock`）；
- 按 `resources.json`/`environments.json` 直接填充库或下载；
- 按 manifest id 列表、算子包自带地址临时拼装安装集合；
- 新增与计划并行的“轻量清单 / 环境请求”模型；
- 接收方回写/回调发送方配置，发布失败后重试出站回连。

允许：

- `assets plan build --lock|--from-capsule` 派生计划（lock 只作输入）；
- `assets plan prepare <plan_id>` 按计划校验/下载/组装环境；
- `plan list|show`、`status`、`verify-catalog` 等只读查询（不需要计划）；
- 条目带作者声明 urls 与可选 sha256/size（清单覆盖时以签名清单为准，§2.9.5.1）及 `sources[].kind="local"`（§2.2）。

编辑器边界：只编辑 `kind:"resource"` 条目的 `sources[]`/`urls[]`/`sha256`/`size`/`unpack` 与链接目标；
`dependency-set`/`interpreter` 整行只读，不增删条目、不改 `id/version/platform`；不新增 schema，`plan_id`
由服务端 `finalize_plan` 重算（UI 不自行哈希）；保存/发布都是显式动作，发布前必须 dry-run，编辑器不直接写 store。

## 1. 目标与范围

库 owner 提前下载、校验、解包资产，运行期只读；**计划是唯一控制面**，下载地址只信已签名 `asset-manifest/1`，
计划是本地内容寻址记录、不是信任根。本机已有实体资源用 `sources[].kind="local"` 链接入 store，避免大资源
重复下载；链接不可用才回退复制并记录实际方式。

范围：计划模型、多传输源、本地链接、集中目录、发布/自动注入、编辑器与文件管理器、执行回退、24 步验收对应、
未落地清单；不含安装器/HTTP 路由实现与远端 M5 全链（§8）。

## 2. 计划模型
### 2.1 schema

`asset-plan/1` 顶层：`schema`、`plan_id`、`created_at`、`source{type: capsule|library|operator|lock|manual, ref}`、
`manifest{key_id, seq}`、`origin{kind: capsule|library|manual|external, name, capsule_id?, library_version?,
published_at, publisher}`、`entries[]`、`operators`、`environments`；条目字段 `id/version/kind(resource|dependency-set|interpreter)/
platform/sha256?/size?/unpack/requires[]/sources[]?`。

- `sha256`/`size` 可缺省（作者只给地址，构建/合并接受、下载不校验）；计划只存引用与选择器（`manifest.key_id`/
  `seq`、条目键与摘要），**不存 urls 权威副本**，远程地址仍按 §2.9.4 从签名清单重取。
- 算子/库计划允许 `sha256=null`、`size=0` 表示“下载前未解析”：`build_operator_plan` 自动补齐这两个字段，
  `bytes_total` 只累加已知大小；首次下载回执回填真实摘要/大小，`verification_report` 在回填前把该条目标为
  `unverified` 并要求用户确认（U042）。锁/胶囊计划仍必须声明完整的 `sha256`/`size`。
- `origin` 只在计划进入资产计划文件夹时有意义；`kind=manual|external` 表示编辑器新建/外部导入，`name` 为用户命名。
- `sources[]` 读写口径：规范字段是 `kind`（§2.2 五类）。历史文档/旧计划里的 `sources[].type` 仅作**读取别名**，两者同时出现必须一致（否则 `asset_schema_invalid`）；写入与规范化一律只输出 `kind`。`local` 源带 `mode`（`link|hardlink|copy`，默认 `link`），由 `_validate_source` 补齐，`type` 不再写出。

### 2.2 `sources[]` 五类传输

`sources[]` 是条目的一部分，数组顺序即尝试顺序；源只是取字节的提示，远程字节仍以签名清单为准。

| `kind` | 必填字段 | 语义 |
| --- | --- | --- |
| `http`/`https` | `url` | 单 URL 下载；可带 `sha256`/`size` |
| `rsync` | `url`（`rsync://host/mod/path` 或 `host:path`） | rsync 传输；可带校验值 |
| `scp` | `url`（`user@host:path`） | SSH 复制；可带校验值 |
| `git` | `repo` + `commit`（必填） | 只认固定 `commit`，禁止分支/`HEAD`；可带 `subdir` |
| `local` | `path` + `mode` | 本机实体资源，不发起任何网络请求 |

### 2.3 本地实体资源（`kind:"local"`）

| 字段 | 必填 | 语义 |
| --- | --- | --- |
| `kind` | 是 | 固定 `"local"`；其它值在计划校验期拒绝 |
| `path` | 是 | 本机绝对路径或 `file://` URI；相对路径、`..` 越界、`http(s)`/UNC 拒绝 |
| `mode` | 否 | `"link"`（默认，符号链接优先）、`"hardlink"`、`"copy"` |
| `sha256`/`size` | 否 | 声明才校验；省略不计算、不阻断 |

- **materialize/install**：先把本地资源链接进 store（默认 `link`；同文件系统可 `hardlink`；跨盘 `copy`），再从
  store 链接进目标环境/新树（同样 `link` 优先）；不可用（跨盘、无权限、Windows 未开符号链接权限）按
  `link → hardlink → copy` 回退，记录 `source_path`/`actual_mode`/`link_target`（可选 `sha256`/`size`）到 store 元数据。
- **一致性**：成功链接须满足 `os.path.samefile(声明的 path, store 落点)`；`copy` 回退必须校验声明的 `sha256`。
  源缺失/摘要不符按 `sources[]` 顺序继续下一个源；全部失败才报 `plan_entry_mismatch`，一条源都未声明才
  `plan_missing`（沿用 §5 回退顺序）。
- **安全**：链接目标必须落在 store 或声明根内，`..` 逃逸拒绝（与 `operon/assets/materialize.py` 的
  `asset_link_escape` 一致）；不接受任意上传/拖入。

### 2.4 plan_id 与派生计划

- `plan_id = sha256(JCS(文档去掉 plan_id 与 created_at))`；编辑即重算，同输入重建恒等。
- 派生计划在 `source`/`derived_from` 绑定来源：胶囊 → `plan_sha256`/胶囊目录；算子库 → 库名与版本；lock →
  `environment.lock.json` 摘要。派生只读，编辑器保存生成**新的** `plan_id`，不回写 `library/seed/` 或胶囊内容。
- 落盘 `<plan_id>.json`（0444、原子写、同 id 幂等、`flock` 保护发布/删除）；发布后只读。

## 3. 计划集中存放（资产计划文件夹）

**唯一目录**：`<data_dir>/asset-plans/`。开发态 `data_dir` 指向仓库 `.operon/`，计划落 `.operon/asset-plans/`
（`.operon` 已被 `operon/task_files.py:18` 的 `PROTECTED_ROOTS` 保护，任务脚本误写会被拒）；已安装态落在
profile 数据目录。部署示例 `workspace/data/asset-plans/`（当 `data_dir=workspace/data` 时）；不把 `workspace/`
下的演示数据目录当作计划的固定位置。

- **命名与唯一性**：`<origin.kind>-<origin.name>-<plan_id 前 16 位>.json`（`origin.name` 只留安全字符），
  `plan_id` 仍是唯一 id；目录扫描即列表，同 `plan_id` 幂等跳过，同名不同内容保留两份靠 `origin` 区分、UI 提示。
- **发布 = 注入接收方的资产计划文件夹**（不是只写 store）：`assets plan publish` 把计划写入
  `<data_dir>/asset-plans/`，文件名与计划内 `origin` 块都带来源标志：`origin.kind`（capsule|library|manual）、
  `origin.name`（胶囊名或库名）、`origin.capsule_id|library_version`、`origin.published_at`、`origin.publisher`。
  接收方只读使用，不得改写。
- **单向信道**：发布是发送方推、接收方只收；禁止接收方回写/回调发送方配置；接收方可读回执但不反向控制；
  断网时发布失败即失败，不重试出站回连。

- **允许外部导入计划**：`operon assets plan import <file> [--store]`、UI“导入计划”、`POST /api/v1/assets/plans/import`；
  只接受 `schema:"asset-plan/1"` 校验通过的 JSON（拒未知字段/重复 id），写入 `<data_dir>/asset-plans/`（不是 store），
  文件名带 origin 前缀、`origin.kind="external"`（或 `manual`），`origin.publisher`/`origin.source` 记文件名与来源
  说明（不写回调地址）；同 `plan_id` 幂等、同 origin 不同内容各自保留；导入不下载不触网，与自动注入计划同页展示、可编辑发布。
- **导入/初始化即注入**：`operon library install` 成功后，把库根并集计划与各算子计划的引用/摘要以
  `origin.kind=library`、`origin.name=库名`、`library_version=版本` 注入同一目录；库内计划不一致则整次导入失败
  （沿用 `asset_plan_incomplete`），不落半套。胶囊创建/接收成功后，由 capsule 的 `operators` +
  `environment.lock.json` 派生计划，以 `origin.kind=capsule`、`origin.name=胶囊 name`、`capsule_id` 注入同目录。
  两种注入都幂等（同 `plan_id` 跳过）、不发网络请求，单向规则不变。

## 4. 编辑器与文件管理器（设计定稿，未实现）

交互（详见 `docs/design/ASSET-LINK-UI-2026-12-11.md` §1–§10，含“资产计划集中页”“发布与 dry-run”两节）：

- 两种入口：导入已有计划（store `plans/<plan_id>.json`、算子计划、库级并集）或从来源新建（胶囊目录、
  `library/seed/`）；导入后保存生成用户新计划，不改库。只编辑资源条目（§0 边界），依赖/解释器只读。
- 资源三种来源互斥可切换：使用下载（`urls[]`）、链接到已有文件（本地或远端）、未声明（dry-run 报缺口）。
  选“链接”必须弹文件管理器，手填/粘贴路径也要经选择器确认；本地走目录树+面包屑+过滤，远端从已保存服务器
  连接经 SFTP 列目录（`operon/storage/ssh.py::SFTPConnection.open_sftp()`）。选中写回
  `sources[] += {kind:"local", path, mode, sha256?, size?}`，`mode` 默认 `link`。
- 发布前自动 dry-run：路径存在、可读、类型与 `kind` 相符、`size`/可选 `sha256` 一致；失败逐条给错误码与
  “重选目标”，禁止“忽略并发布”；发布是显式动作，写入接收方 `asset-plans/`（§3）。

API（2026-12-11 已实现写面）：`GET/POST /api/v1/assets/plans`、`GET/PATCH/DELETE .../{plan_id}`、
`POST .../{plan_id}/verify`（预检，返回 U042 校验状态）、`GET .../{plan_id}/download`。写入统一 `assets:write`
（owner/admin），读 `assets:read`（agent 默认），错误体 `{"error":{"code","message"}}`。与草案差异：`PUT` 收敛为
`PATCH`（局部更新后重算 `plan_id`），`preview` 并入 `verify`；`import`/`browse?target=local|remote` 仍待落地（§8）。
发布幂等：同 `plan_id` 返回 `already_published`，0444 只读文件不改写。

## 5. 执行与回退

- 消费方只有 `prepare`/materialize/install；`list/show/status` 等只读查询不需要计划，也不需要本地源存在。
- 逐条校验 store 内容；回退按长度排序：`plan_missing` < `plan_entry_mismatch` < `plan_stale` < `plan_ready`
  （stale 依 `manifest.key_id`/`seq` 与 `published_at`）。链接失败只影响该条，回退顺序见 §2.3。
- 发布原子性：临时文件 + `rename`，失败不落盘、不覆盖旧计划；同 id 幂等；库根 `flock` 串行发布/删除。
- 运行期不下载：缺什么按状态快速失败并给可复制命令，不阻塞、不重试、不偷偷联网。回退到旧版本只需保留旧
  `<plan_id>.json`（发布不删旧计划）；`assets plan remove` 只删指定 id，需显式确认。

## 6. 24 步验收对应

验收链见 `docs/design/E2E-ACCEPTANCE-2026-12-11.md` §3.1；本补丁相关步骤：

| 步 | 动作 | 本补丁对应 |
| --- | --- | --- |
| 4 | 本地发布资产计划 | §3 发布/落盘、`plan_id` 命中、list/show 可读 |
| 5 | 资产下载 | §2.1 条目选择器 + 签名清单取址（当前无实现，G2 blocked） |
| 10/11 | 远端发布/导入 | §3 单向发布到对端 `asset-plans/`（M5） |
| 12/13 | 多树追加/删除 | 计划与树解耦，`--store` 显式库根 |
| 24 | 零下载复跑 | §2.2/§2.3：`sources[]` 顺序、`link→hardlink→copy`、`actual_mode`、零网络 |

**步 24 判据**（全部满足）：网络下载计数 = 0 且下载器日志无该计划触发的请求；每个成功源满足
`os.path.samefile(计划 path, store 落点)`、`actual_mode ∈ {link,hardlink}`（`copy` 回退须声明并校验 sha256）；
尝试记录顺序与 `sources[]` 一致、失败源有原因；胶囊 `capsule_id`/`plan_sha256` 与 identity 一致，回执
`verify_event`/`verify_chain` 通过且 `plan_sha256` 与构建时相同。FAIL：任一网络下载 >0；`link` 不可用却未记录
回退；链接目标 ≠ 计划声明（伪造证据，blocker）。证据目录 `D:/OperonAssetCheck/e2e-chain/24-zero-download-rerun/`，
`result.json` 额外含 `network_downloads`、`links[]`（`source_path`/`actual_mode`/`samefile`）、`receipt_sha256`。

## 7. 与 lock / catalog / 胶囊的关系

- **lock**：环境模型与计划派生输入，不能作为安装/下载请求；`plan build --lock` 只读取它。
- **catalog**：旧发布物（`resources.json`/`environments.json`），只做只读核对（`verify-catalog`），不直装。
- **胶囊**：到达即派生 `cap-<capsule_digest>.json` 并注入 `asset-plans/`（`required_dependencies`/`required_resources`），
  初始化/接收后按 §3 自动注入。结构现状见验收文档 §3.2：plan tree（不可变，`plan_sha256` 只算这棵树，含
  `manifest.json`/`graph.json`/`inputs/**`/`operators`/`params`/`environment.lock.json`）、run tree（`runs/**`、
  `tmp/**`）、控制区（`.operon/control.json`、`.operon/locks/**`，不进摘要）；`identity.json` 不在内容树内。
- **胶囊可命名**：`identity.json` 增可选 `name`（默认取图名，允许与图名不同），命令
  `operon capsule create --name <n>`；名字只作展示与 `origin` 标志，不是身份——身份仍由 `plan_sha256` 派生
  （规范=实现：`sbx1_`；D45 的 `cap1_` 迁移已裁决不采纳）。

## 8. 未落地清单与代码位置

以当前工作树 grep/矩阵为准（2026-12-11）：

| 项 | 现状 | 证据 |
| --- | --- | --- |
| 计划 `sources[]` | 已实现（`kind`+`mode`，`type` 只读别名） | `operon/assets/plan.py::_validate_source` / `source_kind` |
| 本地链接 materialize/install | 未实现 | `operon/assets/materialize.py` 的 `_materialize_link` 只收 store 内相对 `target`、`mode` 仅 symlink/copy，无 local 源与 `actual_mode` |
| `asset-plans/` 目录、`origin` 块、导入/胶囊自动注入 | 已实现（w2 交付） | `publish_plan` 落 `asset-plans/<origin.kind>-<origin.name>-<plan_id[:16]>.json`；`library install` 注入 |
| 编辑器 UI/HTTP API/CLI/MCP | 部分实现 | HTTP 写面 7 路由 + `tests/test_asset_plan_api.py`；编辑器 UI、`operon_assets_*` MCP、`assets plan check` 仍未实现 |
| 库根 `flock`、`assets_root` 记录/读取、`store.json` 认库、`floor.json`、远端 import | 未实现（M2/M5） | `operon/assets/*.py` 无 `FileLock`；CLI `--store` 均 `required=True`（`operon/cli.py:379-396`）；见 §5.3 缺口 6 |

已实现位置：`operon/assets/plan.py`（`finalize_plan` 165、`build_plan_from_lock` 174、`build_plan_from_capsule` 188、
`build_library_plan` 332、`publish_plan` 604、`prepare_plan` 683、`verify_operator_plans` 478）；
`operon/cli.py:365-397`、`scripts/build_builtin_packages.py`、`operon/capsule/build.py:74`。

## 9. 用户动作缺口与补丁（P0 / P1）

口径：本节只列 **P0 与 P1**，编号指回 `docs/design/USER-ACTION-MATRIX-2026-12-11.md`
的动作矩阵（U001–U153；PASS 83 / PARTIAL 35 / MISSING 28 / UNVERIFIED 7）。
"落点"写的是补丁应落到的**文件 / 接口 / UI 页面**，不是已实现事实；标"新增"的是当前不存在、
需要新建的文件。P2 与无缺口项不回写本节，避免与矩阵重复。

### 9.1 P0（阻断主流程或带来数据 / 安全风险，9 条）

| 矩阵 | 缺口（一句话） | 现状 | 补丁落点（文件 / 接口 / UI） | 验法 |
| --- | --- | --- | --- | --- |
| U010 | 导入 whl 时未校验归档成员路径（zip-slip / 符号链接逃逸） | PARTIAL | `src/web/plugin_api.py:137`（入口）→ `operon/plugins.py` 解包实现：成员名归一化、拒绝 `..`/绝对路径/符号链接、条目数与解压体积上限、落点必须在本库根内；新增 `tests/test_plugin_archive_safety.py` | 构造含 `../x.py`、`/abs`、symlink 的 whl，导入返回 4xx，且库根外无新文件 |
| U042 | 已选输入资产不校验内容哈希，换文件后仍可运行 | PARTIAL | `src/web/api.py`（`/api/jobs` 的 inputs 构造）+ `operon/engine/contracts.py`（步输入契约）+ `frontend/src/Inspector.tsx`（"未校验"标记与阻断）；`run.json` 增 `inputs[].sha256` | 提交前篡改已选文件：要么 4xx `input_checksum_mismatch`，要么显式确认后 `run.json` 记新哈希 |
| U060 | 中断恢复无用户入口，只能整单重跑 | PARTIAL | `operon/engine/resume.py`、`operon/engine/recovery.py`（能力已有）+ `operon/cli.py` 顶层 `run --resume <run_id>` + `src/web/execution_api.py` `POST /api/v1/runs/{run_id}/resume` + `frontend/src/TaskManager.tsx`/`Results.tsx`（"从最近检查点续跑"） | 杀进程后重启：任务标 `interrupted`，续跑从检查点继续，已完成步不重复、产物不重写 |
| U088 | 资产计划只读数已有（`GET /api/v1/assets/plans`、`GET .../{identifier}`），但 UI 无法查看 / 改资源行 / 预检 / 发布，`POST` 恒 403 | PARTIAL | `src/web/asset_plan_api.py` 扩为 `GET/POST /api/v1/assets/plans`、`GET/PUT /api/v1/assets/plans/{plan_id}`、`POST …/preview`、`POST …/browse`、`POST …/publish`；`frontend/src/PlanPanel.tsx` + 新增 `frontend/src/AssetPlanPanel.tsx`；`frontend/src/api.ts` | 从算子库导入计划 → 改资源行 → 预检 → 发布；未声明资源在界面显式列出且不可发布 |
| U103 | 无法创建胶囊（`stage_capsule` 无生产调用方） | MISSING | 新增 `operon/capsule/service.py`（包 `operon/capsule/build.py:74`）+ `operon/cli.py` 顶层 `capsule create` + `src/web/execution_api.py`（或新 `src/web/capsule_api.py`）`POST /api/v1/capsules` + `frontend/src/PlanExportPanel.tsx` | 建胶囊后 `<workspace>/.studio/capsules/<sbx1_…>/identity.json` 与 manifest 齐备，`capsule verify` 通过 |
| U104 | 无法运行胶囊（B 机零下载执行无入口） | MISSING | 同 `operon/capsule/service.py`（`run_capsule` 走既有 `service` 执行入口）+ `POST /api/v1/capsules/{capsule_id}/run` + `frontend/src/Results.tsx` | B 机无算子库执行胶囊成功；回执 `plan_sha256` 与构建一致、`network_downloads=0` |
| U105 | 无胶囊导出 / 导入，跨机传递只能手工拷目录 | MISSING | 新增 `operon/capsule/export.py`（`identity.json` + 内容摘要 + 回执打包）+ `GET /api/v1/capsules/{capsule_id}/archive` + CLI `capsule export`/`capsule import` + `operon/exchange.py` | 导出包在离线机导入并运行；篡改包体返回 `capsule_content_violation` |
| U135 | 本地 HTTP 信任边界过宽（回环判定过泛） | PARTIAL | `src/web/api.py:99-107` 的 `_request_local` + `operon/cli.py` serve 增 `--allow-host` 显式允许列表 + `operon/network_settings.py` 落盘 + `docs/agent_operations.md` 部署节 | `Host: evil.test` 或非允许来源请求返回 401；回环直连不受影响 |
| U147 | 可绑定非回环地址而无提示 / 无来源限制 | PARTIAL | 同 U135 的 `--allow-host`；启动横幅打印实际绑定与允许来源；首启要求显式确认 | `--host 0.0.0.0` 且缺 `--allow-host` 时启动即拒绝，并打印可复制的修正命令 |

> 注：本表 U135/U147 两行的 `--allow-host` / `operon/network_settings.py` 草图已被 2026-12-11 的实现取代。实际落点为 `src/web/access.py`（两个应用宿主共用的 Host/Origin/CSRF 准入）、`server.allowed_origins`（环境变量 `OPERON_ALLOWED_ORIGINS` 同名合并）与 `operon/cli.py` serve 的 `--allow-remote`；非白名单 Host/Origin 返回 403（`host_not_allowed` / `origin_not_allowed` / `origin_host_mismatch`），默认仍只信本机。详见 [design/WEB-ACCESS-2026-12-11.md](../design/WEB-ACCESS-2026-12-11.md)。

### 9.2 P1（36 条）

| 矩阵 | 缺口 | 补丁落点（文件 / 接口 / UI） |
| --- | --- | --- |
| U017 | 卸载残留（profile / data）无清单、无清理入口 | `installer/` 卸载流程 + `operon/installation_maintenance.py`；卸载页列出保留项与原因 |
| U033 | 导入低版本库只报错，无迁移 / 降级指引 | `src/web/plugin_api.py`（版本比较返回 `needs_migration` + 下一步）+ `frontend/src/PluginPanel.tsx` |
| U034 | 升级失败无回滚提示，旧环境不可选 | `operon/installation_maintenance.py`、`installer/InstallEngine.cs`（暂存后切换）；`frontend/src/UpdatesSection.tsx` 显示回滚入口 |
| U046 | 换文件后旧哈希不失效、不提示 | 同 U042 落点 + `frontend/src/Inspector.tsx` 显示"内容已变更" |
| U048 | 无法清空已选输入（只能重开） | `frontend/src/Inspector.tsx` 增清空动作；`src/web/api.py` 接受 `inputs: {}` |
| U049 | 跨页 / 多标签未保存无提示，冲突文案不全 | `frontend/src/App.tsx`（`onRestore`/`DocumentTabs.tsx`）+ `src/web/routes.py` 的 revision 冲突文案 |
| U055 | 批量试跑只能一次一个参数组 | `operon/scheduling.py`、`operon/plan_service.py`；CLI `plan submit` 增 `--input-set` |
| U057 | 长任务多标签区分弱（无标题 / 无进度） | `frontend/src/TaskManager.tsx`（分组已有）+ `frontend/src/App.tsx` 标签标题带任务名与进度 |
| U059 | 取消后临时文件 / 半成品不清理 | `src/web/execution_api.py` 取消返回可验收状态；`operon/engine/artifacts.py` 清理 |
| U061 | 进程崩溃后任务停在 running，不自动判失败 | `operon/run_lease.py` + `src/web/service.py` 启动时对 `running` 做 reconcile |
| U067 | 失败原因分散，无聚合视图 | `src/web/execution_api.py` 结构化 `reason` 码 + `frontend/src/Results.tsx` 失败摘要 |
| U079 | 运行 ID 与回执无法对账 | `operon/run_history.py`（run.json 字段）+ `operon/capsule/receipt.py`（run 级 seq） |
| U102 | 第三方包无签名校验入口 | `src/web/plugin_api.py` + 复用 `operon/capsule/receipt.py` 验签；`frontend/src/PluginPanel.tsx` 显示签发者 |
| U106 | 胶囊无身份链与信任展示 | `operon/capsule/identity.py:47-58` 扩为链（`identity-chain.json`）、`operon/library_pins.py`；按 `docs/design/CAPSULE-IMPLEMENTATION-2026-12-11.md` 落地 |
| U107 | 已发布胶囊无法撤回 | `operon/library_catalog.py`（revoke 标记）+ `operon/updates.py`；`GET /api/v1/capsules/updates` |
| U108 | 胶囊升级无差异合并 | `operon/capsule/service.py` + CLI `capsule update`；差异视图复用 `PlanPanel.tsx` |
| U109 | 回执只能本机看，不能交换 | `operon/capsule/receipt.py` 导出/导入 + `operon/exchange.py` + `POST /api/v1/capsules/{capsule_id}/receipts` |
| U110 | 回执无库版本兼容声明，误解签 | `operon/capsule/verify.py` + 协议表（`docs/design/protocols/`）；错误码区分 `identity_mismatch` 与 `unsupported_library_version` |
| U114 | 整库导入失败无回滚、无残留清理 | `src/web/library_api.py:88`、`operon/library_install.py`、`operon/library_wheel.py`（失败即回滚并报告残留） |
| U115 | 库启用 / 禁用缺少可见状态 | `src/web/routes.py` 的 `manage_item`（disable/enable/restore）+ `frontend/src/LibrarySection.tsx` 状态徽标 |
| U120 | 环境准备失败只给一段文字，无逐项原因 | `operon/readiness.py`、`operon/environment_estimates.py`、`src/web/environment_api.py:237` + `frontend/src/ReadinessChecks.tsx` |
| U124 | 产物 / 缓存无按容量清理策略 | `operon/engine/artifacts.py`、`operon/job_paths.py` + `frontend/src/LargeResourceSection.tsx` 清理入口 |
| U125 | 无配额设置（并发 / 磁盘 / 单任务体积） | `operon/engine/admission_limits.py`、`operon/storage/` + `frontend/src/SettingsPage.tsx` |
| U126 | 无审计日志（谁装了什么、谁跑了什么） | 新增 `operon/audit.py` + `GET /api/v1/audit` + `frontend/src/SettingsPage.tsx` 审计页 |
| U127 | 无用户 / 角色概念，多用户同机互相可见 | `src/web/profile.py`、`src/web/api.py` scope 校验；单机多用户需显式声明为不支持 |
| U128 | 升级后协议不兼容无检测与提示 | `operon/desktop_upgrade.py`、`operon/migrate.py`、`operon/updates.py` + `frontend/src/UpdatesSection.tsx` |
| U131 | 远端断线后无自动重连与状态条 | `operon/remote/`、`src/web/remote_service.py` + `frontend/src/RemotePanel.tsx` 连接状态 |
| U133 | 远端执行无法取消 | `src/web/remote_api.py`、`operon/control_api.py`（树 1240-1280）+ 任务卡片取消按钮 |
| U134 | 远端资产同步无进度 / 无续传 | `operon/remote/`、`src/web/remote_service.py` + `frontend/src/RemoteLibraryPanel.tsx` |
| U137 | 离线安装缺 whl 本地源路径说明 | `operon/environment_install.py`、`operon/environments.py`；文档给 `pip --find-links` 与本地目录布局 |
| U139 | 离网运行依赖未预装时失败原因不清 | 同上 + `operon/env_worker.py`；预检阶段给出缺失包清单与离线获取方式 |
| U141 | 离线资产只能 copy，无 link 实体化 | `operon/assets/plan.py`（`sources[].kind="local"`）、`operon/assets/materialize.py`（现仅 store 相对目标） |
| U143 | 内网远端 TLS / 证书与代理无配置面 | `operon/remote/`、`operon/network_settings.py` + `frontend/src/SettingsPage.tsx` |
| U144 | 只读介质 / 只读数据根无法运行 | `operon/storage/`、`operon/storage_api.py`（写点前探测可写性并给替代路径） |
| U148 | 只读共享库（多机共用一份库）无来源标记 | `operon/library_location.py`、`operon/source_library.py`；按报告 D46 落地连接方式即能力 |
| U149 | 磁盘满时无预检与可恢复提示 | `operon/engine/budget.py`、`operon/assets/store.py` 空间预检 + `frontend/src/Results.tsx` 失败文案 |

### 9.3 与本文其他节的关系

- 本节缺口**不改变** §2 的 `asset-plan/1` 契约：U088 / U141 / U148 只补入口与 `sources[].kind="local"` 的落地，不改 schema。
- §6 的 24 步验收仍以 `docs/design/E2E-ACCEPTANCE-2026-12-11.md` 为准；本节 U103 / U104 / U105 正是该文件步 15 / 20 / 21 无入口的根因。
- 报告侧挂接：`docs/OPERON_TECH_REPORT.md` 第四部分 CF 表已加"对应用户动作"列，第五部分 §5.5 新增"用户动作全覆盖"。

### 9.4 库安装与打包（2026-12-11）

- **只允许 whl 导入**：`POST /api/v1/libraries/install` 与 `/api/plugins/install` 均只接受 `.whl`；
  旧 `.operon-library.zip` 返回 422 `wheel_required`，其他非 whl 返回 422 `library_format_unsupported`。
  源码目录与旧 complete-bundle 目录入口保留为 deprecated 兼容路径，UI 不暴露。
- **两种 wheel**：整库 `lib-<name>-<version>-py3-none-any.whl`；单算子 `<id>-<version>-py3-none-any.whl`
  （`operon-library.json` 的 `scope=operator`，只含该算子目录及被引用的 parameters/descriptor/资源清单）。
- **原地打包**：`operon library publish --library-root <root> --output <dir> [--operator <id>]`；
  `POST /api/v1/libraries/package` + `GET /api/v1/libraries/package/jobs/{id}`；Studio 库页同名按钮。
  源目录只读，输出默认 `<data_dir>/studio-wheels` 或显式 `output_dir`。
- **唯一性**：同一 `(library name, library_version)` 内算子名唯一；构建与导入均校验，
  重复返回 `duplicate_operator_in_library`，不产出/不接受 wheel。算子无独立版本。
- **格式 v1**：PEP 427 容器（`py3-none-any`），根布局 `operon_library/<name>/<version>/…` 的
  descriptors/operators/sources/parameters/assets + `operon-library.json`（name/version/scope/
  operator_id/protocol/library_sha256/created_by/tool）+ `METADATA`/`WHEEL`/`RECORD`；
  确定性 zip（固定时间戳/权限/排序），同输入同 sha256；`RECORD` 覆盖全部成员。
- **安全**：`inspect_library_wheel` 校验 RECORD/哈希/名称/版本/协议；`extract_library_wheel` 用
  `operon.capsule.paths` 的 `validate_relative`/`check_collisions` 与链接拒绝防穿越，tmp→`os.replace` 原子。
- 实现：`operon/library_wheel.py`、`operon/library_install.py`（`_install_library_wheel` 复用既有
  install/source identity 登记）、`src/web/library_api.py`、`operon/cli.py` 的 `library publish`；
  测试 `tests/test_library_wheel.py`、`tests/test_library_install_500.py`。U010 的 whl 成员校验随之覆盖
  （路径穿越/链接/上限在 `library_wheel` 与本入口均拒绝）。

## 10. 图协议与图绑定（2026-12-11）

- 协议正文：`docs/design/protocols/GRAPH-v1.md`（`format: "operon.graph/1"`、节点/边/绑定/参数/内存运行字段、canonical JSON、`graph_sha256` 摘要域、版本兼容规则）；机器可读 schema：`docs/design/protocols/graph-v1.schema.json`；状态登记：`docs/design/protocols/PROTOCOL-STATUS.md` 的“Additional protocols”表。
- 绑定契约：每个 `kind:"operator"` 节点显式携带 `library` + `library_version` + `operator`（算子无独立版本）；旧图读取时自动回填唯一可解析的绑定，不回写文件；保存/运行前缺字段 → 422 `graph_binding_required`，库未安装/版本不符默认拒绝，`allow_version_mismatch=true` 放行并标 `binding_override:true`。
- 实现说明（字段表、状态表、错误码、迁移规则、API 片段、调用链行号）：`docs/design/GRAPH-BINDING-2026-12-11.md`；测试：`tests/test_graph_binding.py`、`tests/test_graph_protocol.py`。

## 11. 验证记录

- 既有实现验证（证据链）：计划语义、CLI、资产全量三档 **20/37/41 tests** 全绿；当前 `tests/test_assets_plan.py` 23 个、`tests/test_assets_plan_cli.py` 6 个。
- 实机（Windows，源码 `D:\OperonAssetCheck\src-copy`、运行目录 `D:\OperonAssetCheck`、store `D:/OperonAssetCheck/store`）：
  覆盖 build/publish/import/list/show/remove/prepare（空库判空退出码 3）、`verify-catalog`、URL 篡改拒签、旧 seq 拒签；
  证据 `evidence-2.log`/`evidence-v5.log`/`evidence-v6.log` 与 `e2e-chain/`；HEAD 副本 `05ede99d5`。
- 本轮（2026-12-11）：`sources[].kind` 规范化/`type` 别名/`mode` 默认、算子计划缺 `sha256`/`size` 可建（`tests/test_assets_plan.py` 28 个）、写面 API 200/403/404/409/422 与发布幂等（`tests/test_asset_plan_api.py` 11 个）、U042 未校验降级（`verification_report` + 2 测试）全绿；受影响五套件 69 passed；`scripts/release_gate.py` 新增 `compileall` 与 `pytest --collect-only -q` 预检（全仓 6785 collected，5 个既有收集错误另案）。
- 本地源 materialize/`actual_mode`（§2.2/§2.3）、`import`/`browse` 路由、编辑器 UI 仍待实现，测试待补。
- 文档门禁：`python scripts/build_operator_docs.py --check`、`pytest tests/test_docs_links.py
  tests/test_reference_docs.py -q` 通过（本机 `python3` 为存根改用 `python`；未跑资产代码测试）。


## 10. 胶囊 / 远端实施状态（2026-12-11）

U103/U104/U105 的**后端**已落地（UI 未做，`frontend/src` 未改，不得声称界面完成）：

- 创建：`operon capsule build <源目录> [--overlay DIR] [--created-by WHO] [--keep-results] [--store DIR]`（或 `POST /api/v1/capsules`，body 至少含 `source`）→ `stage_capsule` 写 `plan/`（graph、environment lock、`inputs/**`、`operators/**`、`params/**`、manifest）+ `identity.json`；构建时若显式传入 `asset_plan` 字节则一并写入 `plan/asset-plan.json`，未传则不生成（不伪设计划）。
- 运行：`operon capsule run <id> --execute`（默认 dry-run 只解析；`--remote --connection K` 走远端）或 `POST /api/v1/capsules/{id}/run` → 本地执行，`runs/<run_id>/run.json`（`schema:"capsule.run/1"`）与单链回执 `runs/<run_id>/receipt.jsonl`；plan tree 保持 manifest 精确。
- 导出/导入：`capsule export <id> --output <zip>` / `capsule import <zip> [--source-name S]`（`plan/asset-plan.json` 也被带入）；zip 确定性（`ZIP_STORED`、固定时间戳、`capsule/` 前缀），导入拒绝路径穿越/链接/`..`/大小超限与身份链不符；import 记录 trust=`imported`。
- 接收：`capsule accept <id> [--note]` / `capsule reject <id> [--reason]`（或 `POST /{id}/accept|reject`）记录来源与校验结果；绑定校验 fail-closed（validator 缺失或节点声明了 library 绑定 → `graph_binding_required`）。
- 远端：`operon/remote_ops.py` + `/api/v1/connections*`、`/api/v1/remote/plans*`、`/api/v1/remote/capsules*`；**只传计划 JSON 与哈希，资产下载发生在远端**；提交 = 导出→上传 archive→远端 import→accept→run→回执回传（`RemoteSubmitter`/`RemoteOps.submit_capsule`）。
- 限制：`LocalGatewayTransport` 是进程内桩，不验证真实网络/权限模型与真实远端下载；真远端测试需假传输或本机网关；远端无文件浏览接口（产品约束）。UI 仅需消费上述 HTTP 回执/状态，未改 `frontend/src`。
