# 报告—代码功能缺口矩阵（2026-12-11）

- 规范来源：`docs/OPERON_TECH_REPORT.md`（2026-12-11 16:45 终版重排后 1460 行（已去 v3 兼容叙述与三态标注）；原 4160 行版本对应 HEAD `05ede99d5`）
- 章节锚点按 2026-12-11 终版报告：0 怎么读 / 一 模型与机制（1 对象、2 生命周期 2.1–2.10、3 不变量）/ 十二份协议不再单独成章，以“协议约束”块内联在 §2.1–§2.7（索引见附录 A）/ 附录 B 实现细节、C 代码地图、D 术语与图例；行号一律不再引用（以工作树为准）。旧 §2.11／§2.12／§2.13／§2.16／§2.17 现并入 §2.10，旧 §2.14 并入 §3，旧 §2.15 并入 §2.2，旧 §5.x 并入附录 C.x，旧附录 A.11/A.12 作废。`D` 编号指历史设计决定，原文见 `docs/design/DESIGN-DECISIONS-2026-12-11.md`。
- 代码基线：同 commit 工作区；只读核对 CLI / HTTP / MCP / 模块入口
- 状态口径：✅ 已实现且可调用　◐ 部分实现　✗ 无实现
- 优先级：P0 必须先做（安全、数据损坏、2.6 协议前提）／P1（6.0 宣称范围）／P2（6.1 或文档面）

## 1. 矩阵

| 编号 | 报告章节（行号） | 规范要求（一句话） | 代码现状与证据 | 缺口 | 验收命令／证据方式 | 优先级 | 依赖 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| R01 | §2.1、D39 | 固定根以 `root/` 布局替代 `data/`，由 `layout.json` 描述 | ◐ `operon/installation.py:66` 仍同时嗅探 `operon-install.json`／`installation.json`；`operon/tree_registry.py:33-35` 读 `data/machine_id`；`operon/run_history.py:33` 读 `data/history/runs` | 无 `root/` 骨架、无 `layout.json`、`data/` 未迁移 | `grep -rn "data/" operon/*.py`；`ls root/layout.json` | P1 | R02 |
| R02 | §2.9、D28 | `installation.json` 是唯一安装记录，含 `assets_root` 等字段 | ✗ 全仓无 `installation.json` 读写器；`assets_root` 只作 `operon/assets/plan.py` 函数参数（`:77,604,635`），无记录来源 | 安装记录与资产根无单一事实源 | `grep -rn "installation.json" operon/`；`operon assets plan list` 不传 `--store` 应失败 | P1 | R01 |
| R03 | §2.3、C.3 | 安装更多树须有 `tree install`／`tree remove` 的 CLI 与 HTTP 面 | ✗ `operon/tree_cli.py:82,84,86` 仅有 `list`／`activate`／`retire`／`forget`；CLI 顶层无 `install-tree`（`operon/cli.py` 44 个 parser 中无） | 安装／删除树的入口缺失 | `operon tree install --help`（当前报 unknown command） | P0 | R01 |
| R04 | D41、D42 | 任意非运行树可删、`current` 自动改选、五个名词定名 | ✗ `operon/tree_registry.py:158-215` 要求 `state=="retired"` 且拒绝 `tree_is_current`；无 `elect`／`current` 改写（`publish()` 只写 endpoint） | 删除语义与改选逻辑未落 | `tests/test_tree_registry.py` 增加 current 删除用例 | P1 | R03 |
| R05 | D34、A1 | 卸载按 `tree_fp`／整机显式作用域，且前后各一份树清单快照 | ✗ 全仓无应用级 `uninstall`（只有 `operon/library_install.py:1031,1266` 库级卸载）；无 `/api/v1/uninstall` | 卸载入口与快照缺失 | `operon uninstall --help` | P1 | R04 |
| R06 | §3 | 安装／卸载不得终止运行中的树（不变量） | ✗ 无该检查的实现；`operon/installation_maintenance.py:156` 直接 `shutil.rmtree(target)` | 不变量无守卫 | `grep -rn "running" operon/installation_maintenance.py` | P2 | R01 |
| R07 | §2.2、D33 | 机器身份单点生成，路径固定为 `root/machine_id` | ✗ `operon/tree_registry.py:33-35` 读 `Path(root)/"data"/"machine_id"` | 路径与生成点未统一 | `ls root/machine_id` | P1 | R01 |
| R08 | §2.4、D45 | 胶囊身份前缀（冻结协议定为 `sbx1_`） | —（不采纳：冻结协议 `sbx1_`） | 无（规范=实现） | 无需验收 | n.a. | — |
| R09 | §2.4、3.6 §6 | `run.json` 承载运行身份，胶囊目录只存计划与内容摘要 | ✗ `operon/capsule/build.py:40-60` `build_manifest` 仍写 `capsule:{created_by,created_at,tool_version}`，无 `run.json` | 计划身份与运行身份混淆 | `grep -rn "run.json" operon/capsule/` | P0 | R08 |
| R10 | D43、A14:975 | 无 `identity.ed25519` 时以 `capsule_untrusted` 失败，新增 trust 级 | ✗ `operon/capsule/verify.py:69-72` 缺 identity 时静默跳过并返回 `built-local` 信任 | 失败语义与 trust 级缺失 | `tests/fixtures/protocols/CF-*/` 加负例 | P1 | R09 |
| R11 | §2.4、A5 | 胶囊须可删／可回收，且有只读消费接口 | ✗ 无 `/api/v1/capsules`（全仓 grep 0 命中）；无 `delete_capsule`／`capsule-run` 路由 | 生命周期管理缺失 | `grep -rn "api/v1/capsules" operon/ src/` | P1 | R09 |
| R12 | 3.6 §4 | 归档解压须遵循 safe-extract 规则（禁链接逃逸） | ✗ 无 `operon/capsule/archive.py`；`grep -rn "tarfile\|zipfile\|extractall" operon/capsule/` 零命中 | 传输／导入导出能力缺失 | 同上 grep | P2 | — |
| R13 | 3.6 §2、A6 | 五个 digest（plan／subtree／manifest／sdk／capsule）与优先级固定 | ◐ `operon/capsule/digest.py:90,99` 只有 `plan_digest`／`subtree_digest` | 另 3 个 digest 与优先级表缺失 | `grep -n "def .*digest" operon/capsule/digest.py` | P1 | R09 |
| R14 | D35、A12、C-§3.2 | owner 侧须有 `POST /api/v1/runs` 提交面，回执带 `receipt_url` | ✗ 无 `/api/v1/runs`（grep 0）；仅 `/api/v1/receipts/delta`（`operon/control_api.py:1315,1361`）与 `/receipts/{run_id}`（`:1382`） | 提交面缺失，回执只读 | `grep -rn "api/v1/runs" operon/` | P0 | R15 |
| R15 | 3.6 §3、A8 | 回执哈希链按树分域，`prev` 跨树不串 | ◐ `operon/capsule/receipt.py:107-121` `verify_chain` 以 `origin` 为头表键 → per-origin seq | 链域与写入方不一致 | `tests/test_receipt_chain.py` 加跨树用例 | P0 | — |
| R16 | 3.6 §5 | 租约须含 `fence`／`ttl_s`／心跳，抢占走 CAS | ✗ `operon/run_history.py` `lease(ttl=600)` 只写 `{run_id,holder,epoch,expires_at}`；`release_lease` 无条件 unlink | 抢占与恢复不可验证 | `grep -n "fence" operon/run_history.py` | P0 | R14 |
| R17 | D40 | 运行历史按树分区：`data/history/<tree_fp>/runs` | ✗ `operon/run_history.py:33` 固定 `data/history/runs` | 多树历史互串 | `ls data/history/` | P1 | R07 |
| R18 | 3.6 §4.1、D21a | 回执由 owner 驱动通道回传（不靠树轮询） | ✗ 无实现（`operon/remote/` 无 push 通道，`receipt_url` 恒空） | 通道缺失 | `grep -rn "receipt_url" operon/` | P2 | R14 |
| R19 | 3.6 §4 | 回执写者唯一：单写者校验与越权失败语义 | ◐ 读写经 HTTP（`control_api.py:1315-1400`），但无单写者／owner 校验 | 写者纪律未强制 | `tests/test_receipt_chain.py` 并发用例 | P1 | R15 |
| R20 | D30、3.6 §14#1 | 准入是布尔过滤，排序只用 `compute_score`，删除 `environment_score` | ✗ `operon/scheduling.py:35-67` 仍以 `environment_score` 主导排序，`total_score = readiness + 0.01*compute_score`（`:59`） | 评分模型未换 | `grep -n "environment_score" operon/scheduling.py` | P1 | — |
| R21 | §2.6、D44 | readiness 查询期三档采样，暴露 `/pool/readiness` | ✗ 无 `/api/v1/pool/readiness`（grep 0）；`operon/readiness.py` 是"工作流依赖就绪"，非本义 | 采样面缺失 | `grep -rn "pool/readiness" operon/` | P1 | R20 |
| R22 | D31 | 资源缺失统一为单一错误码 `resource_missing` | ✗ 全仓 grep 0 命中 | 错误码未统一 | `grep -rn "resource_missing" operon/ src/` | P2 | R20 |
| R23 | A10、§2.8 | 执行器预备面 `POST /api/v1/executor/prepare` | ✗ grep 0 命中；`/pool/admit`（`control_api.py:1304`）不覆盖 | 预备／prepare-any 缺失 | `grep -rn "executor/prepare" operon/` | P1 | R21 |
| R24 | D49、C.3 | 池为派发网关：`pool/` 四件套 + `designate` + 单一写者 | ◐ `operon/pool_broker.py` 只拥有 `pool/broker/index.json` 与 `leases.json`；无 `pool/state.json` | 四文件与 designate 缺 | `ls pool/` | P1 | R21 |
| R25 | D49 | 池只做数据面，不执行科学任务 | ✗ `operon/pool_service.py:4-6,102` 仍提交并执行 job（`multi-workspace-job-service`） | 职责越界 | `grep -n "execute" operon/pool_service.py` | P1 | R24 |
| R26 | D47 | 远端须有 `remote install-tree`／`remove-tree` | ✗ `src/web/remote_api.py` 33 条路由、MCP 19 个 remote 工具均无；CLI 无 `remote` 组 | 目标机生命周期缺 | `operon remote install-tree --help` | P1 | R03 |
| R27 | D50、C.3 | 远端 `assets plan import` 与 `remote assets plan publish` | ◐ 本地已实现（`operon assets plan import --from-capsule/--from-library`，`cli.py:379`，2026-12-11）；远端 import/publish 无实现 | 远端清单链路缺（本地导入已通） | `operon assets plan import --help`；`grep -rn "plans/import" operon/remote operon/control_api.py` | P2 | R26 |
| R28 | A18、D47 | 远端写文件须原子（临时名 + rename） | ✗ `operon/remote/provision.py:161-170` `cat staging/* \| base64 -d > target` 原地覆盖 | 失败即损坏目标 | `grep -n "base64 -d >" operon/remote/provision.py` | P2 | R26 |
| R29 | 3.6 §14、C.3 | remote executor 运行时激活等 13 项 2.6 变更须先签版 | ✗ 无运行时激活代码；协议字节仍为 2.5（`freeze.json`/`APPROVAL-2.5.json`） | 13 项多数未实现 | 对照 `freeze.json` 版本 | P2 | R26 |
| R30 | C.3 | 远程回执回传（6.1.0 前 `receipt_url` 为空是已知缺口） | ✗ 无回传实现 | 依赖 R18 | `grep -rn "receipt_url" operon/remote/` | P2 | R18 |
| R31 | A3 | 资产 `gc()` 不得因根被解析为自身而整根删除 | ✗ `operon/assets/store.py:101-124` 仅 `resolved.relative_to(self.root)`，`resolved==root` 时通过并 `rmtree(root)` | 缺 `resolved != root` 守卫 | `tests/test_assets_gc.py` 加 store 根条目用例 | P0 | — |
| R32 | A19、C.3 | manifest `seq` 下界持久化到 `floor.json` | ◐ `operon/assets/manifest.py:159-168` 已支持 `floor_seq` 与 `manifest_stale`／`manifest_replay`，但 floor 由调用方传入 | 无 `floor.json` 读写 | `ls <store>/floor.json` | P1 | R33 |
| R33 | D46、C.3 | 写命令靠 `store.json` 认库，不再显式传 `--store` | ✗ 全仓无 `store.json`；`operon/cli.py:372-385` 每个 plan 子命令都要求 `--store` | 认库机制缺失 | `grep -rn "store.json" operon/` | P1 | R02 |
| R34 | §2.9、D5 | 预装只读、配额 50/60/200GB 与保留策略 | ◐ `store.gc(keep_recent=20)` 有保留策略（`store.py:99`）；无配额执行 | 配额未强制 | `grep -rn "quota" operon/assets/` | P2 | R33 |
| R35 | §2.9 | 资产须有 HTTP 面（列表／删／校验） | ✗ 无 `/api/v1/assets`（grep 0） | REST 面缺失 | `grep -rn "api/v1/assets" operon/ src/` | P2 | R33 |
| R36 | D43、§2.10 | `operon selfcheck [--full] [--repair] [--json]` | ◐ CLI 已实现（`operon selfcheck --json`，`cli.py:201`，2026-12-11）；HTTP 路由与六个触发点仍缺（另见 R37/R38） | CLI 已有，路由/触发点未接 | `operon selfcheck --json` | P0 | — |
| R37 | §2.10 | 六个强制触发点，HTTP 首请求坏根返回 503 `install_root_corrupt` | ✗ 无实现 | 触发点缺失 | `grep -rn "install_root_corrupt" operon/` | P1 | R36 |
| R38 | §2.10 | 结果结构 `findings[]`、退出码 0/1/2、`selfcheck.last.json` 60s 去抖 | ✗ 无实现 | 去抖与结构缺 | `ls <root>/selfcheck.last.json` | P1 | R36 |
| R39 | A2、D48 | `/api/agent/connect` 不得让调用方自选 `scopes`（尤禁 `run`/`plugins`） | ✗ `operon/bridge.py:83-90` 直接接受请求体 `scopes` | 本地提权 | `curl -X POST /api/agent/connect -d '{"scopes":["run"]}'` | P0 | — |
| R40 | A4 | 本地边界按 Host 判定，`/api/v1/` 不得整体免 token | ✗ `src/web/api.py:99-104` 用 `request.url.hostname`；POST token 校验跳过 `/api/agent/` 与 `/api/v1/` 前缀 | 边界可绕过 | `grep -n "startswith((\"/api/agent/\"" src/web/api.py)` | P1 | R39 |
| R41 | A1、D34 | 卸载作用域必须显式（`tree_fp` 或整机），不得默认全删 | ✗ 同 R05，无卸载 | — | 同 R05 | P1 | R05 |
| R42 | D36 | 执行器密钥只从 `root/keys/<fp>.ed25519` 读取并校验摘要 | ◐ 未见摘要校验路径；`tree_registry.set_public_key()` 存 `public_key_b64` | 单点与校验缺 | `grep -rn "keys/.*ed25519" operon/` | P2 | R07 |
| R43 | D38、C.3 | 计数与示例由 `scripts/gen_doc_facts.py` 生成 `generated/counts.md`，测试比对 | ✗ `scripts/` 只有 `check_protocol_status.py`／`export_index_catalog.py`／`guard_api.py`；无 `generated/` | 生成链路缺失 | `ls generated/counts.md` | P0 | — |
| R44 | §2.10、§2.10 | 能力注册 11 键 + `index.schema.json` | ✗ `operon/capabilities/index.json` 仅 5 项、键只有 `{id,kind,command,test}`；无 schema | 注册表未达规范 | `python -c "import json;print(len(json.load(open('operon/capabilities/index.json'))['items']))"` | P1 | R43 |
| R45 | §2.10、C.2 | HTTP 133／MCP 151／CLI 32+1 由生成物校验，禁止手写漂移 | ◐ MCP `operon/mcp_server.py` 实测 151 个唯一工具名；HTTP／CLI 无生成物 | 两侧无自动比对 | `grep -c "operon_" operon/mcp_server.py` | P1 | R43 |
| R46 | B.3 | 按审计缺口新增用例（资产／胶囊／回执／池／自检／能力） | ✗ `tests/` 有 `test_assets_*`／`test_run_history`／`test_tree_*`，无 `test_selfcheck*`／`test_capability_parity.py`／`test_pool_gateway*` | 用例缺 | `ls tests/test_selfcheck* tests/test_capability_parity.py` | P1 | 各 wave |
| R47 | §2.10、B.4 | CF-1…CF-22 每项须有 fixture，否则 `not_run` | ✗ `tests/fixtures/protocols/` 只有 14 个 CF（缺 CF-17、CF-20 等） | fixture 不全 | `ls tests/fixtures/protocols/` | P2 | R46 |
| R48 | A16、§2.2 | 树 API 返回 `tree_fp` 并可 404 未知树 | ✅ `operon/tree_registry.py:trees()` 附 `tree_fp`；`operon/control_api.py:1236-1249` 列表含 `fixed_root`、未知树 `tree_unknown` 404 | 无 | `curl -s /api/v1/trees \| jq '.trees[0].tree_fp'` | P2 | — |
| R49 | D37 | F5 恢复语义：`{library_id,version}` 入参、返回 `base_zip_sha256` | ◐ `/api/v1/libraries/restore`（`control_api.py:346`）存在，但 `library_install.restore_library`（`:626-641`）只是重建 registry，payload 不含 `base_zip_sha256` | 语义不符（仅注册表重建） | `curl -X POST /api/v1/libraries/restore -d '{"library_id":"x"}'` | P2 | — |

## 2. 统计

- 总项数 49：✅ 已实现 1（R48）／◐ 部分实现 12（R01、R13、R15、R19、R24、R27、R32、R34、R36、R42、R45、R49）／✗ 无实现 35；— 不采纳 1（R08）
- 按优先级：P0 9 项（R03、R09、R14、R15、R16、R31、R36、R39、R43；R08 已裁决不采纳）；P1 25 项；P2 14 项（含已完成 R48）
- 覆盖核对：C.3 六条缺口→R43（D38）、R03／R24／R14／R11（实现面）、R26／R27（D50 远端）、R30（远程回执）；§2.10 A14→R10、M5→R26–R30；§14 13 项→R29；D38→R43；D49 池→R24／R25；D44／D45／D28–D41→胶囊／回执／树各条；D50→R27／R33；§4 验收→R46／R47

## 3. 建议实施批次（按依赖排序）

- **Wave 1 安全与生成（P0，5 项）**：R31（gc 根守卫）、R39（connect scopes）、R40（本地边界）、R43（D38 生成器）、R36（selfcheck 骨架）
- **Wave 2 固定根与认库（6 项）**：R01（root/ 布局）、R02（installation.json）、R07（machine_id）、R03（tree install/remove）、R33（store.json）、R32（floor.json）
- **Wave 3 胶囊身份（4 项；R08 已裁决不采纳）**：R09（run.json）、R10（capsule_untrusted）、R11（胶囊管理面）、R13（五 digest）
- **Wave 4 运行与回执（5 项）**：R14（POST /runs）、R15（回执链域）、R16（租约 fence）、R17（history 分区）、R19（单写者）
- **Wave 5 准入与池（6 项）**：R20（compute-only 排序）、R21（readiness 采样）、R22（resource_missing）、R23（executor prepare）、R24（pool 四件套）、R25（池不执行）
- **Wave 6 自检触发与树生命周期（6 项）**：R37（六触发点＋503）、R38（findings／去抖）、R04（D41/D42 删除语义）、R05（卸载）、R41（作用域）、R06（不变量守卫）
- **Wave 7 远端（M5，7 项）**：R26（install-tree）、R27（远端资产清单）、R28（原子写）、R29（13 项激活）、R30（回执回传）、R12（解压规则）、R18（owner 通道）
- **Wave 8 文档与门禁（9 项）**：R34（配额）、R35（资产 HTTP）、R42（执行器密钥）、R44（11 键注册表）、R45（计数比对）、R46（新增用例）、R47（CF fixture）、R49（F5 语义）、R22（错误码）

说明：Wave 2 之后 P0 只剩 R14–R16 链，Wave 4 完成即可解除回执阻塞；Wave 5 与 Wave 7 之间在 `R21→R23→R24` 上是硬依赖。

## 4. 控制面统一（2026-12-11 定调）

R31／R36／R43 等实现必须以 `asset-plan/1` 为输入，不得绕过计划直接操作 lock/catalog；只读查询
（`plan list|show`、`status`、`verify-catalog`）除外。“若无计划则先由 lock/catalog 生成计划”是强制前置：
任何安装、下载、环境组装路径先 `plan build`（或 `plan import`），再 `plan prepare`，最后才
`assets install --plan`。R27 的远端链路只传计划，不传 lock/catalog 直装口令。

## 5. 绕过计划的资产控制路径（代码扫描；只读，未改代码）

| 文件:行 | 现状 | 需改造 |
| --- | --- | --- |
| `operon/assets/download.py:81` | `download(entry, destination, *, manifest=None, url=None)`：按 manifest 条目取 `urls` 下载，无 plan 入参 | 是：入口改收计划条目/`plan_id` |
| `operon/assets/materialize.py:144` | `materialize(entry, archive, store, *, index=None, ...)`：按条目解包安装 | 是：只接受计划条目并登记来源 |
| `operon/assets/store.py:91` | `register(entry, tree_sha256=None)`：从原始条目写索引 | 是：要求 `plan_id` 溯源 |
| `operon/environment_install.py:611` | `plan(root, descriptors, source, alive)`：按 `environments.json` 算环境就绪，另一套“plan” | 是：改为计划 environment 块的投影/状态视图 |
| `operon/environment_install.py:2762` | `install_dependency(name, kind, requirement, ...)`：按单个 requirement 补装 | 是：收敛为计划条目级操作 |
| `operon/environment_install.py:2843` | `prepare(name, ...)`：读 `environments.describe` 直接建 venv | 是：以计划 environment 记录为请求 |
| `operon/application.py:186` | `prepare_isolated_environments` 按 descriptor 调 `environment_install` | 是：先生成/导入计划 |
| `operon/library_install.py:1034` | `install_library` 消费包内 `environments.json` 与 wheels 直接安装 | 是：安装前强制派生/导入计划 |
| `operon/control_api.py:335` | `POST /api/v1/libraries/install` → `install_library`，无 plan 入参/回显 | 是：要求并回显 `plan_id` |
| `src/web/library_api.py:84` | `POST /api/libraries/install`（410 `library_zip_removed` 桩，遗留体不可达） | 是：下线或转计划入口 |

同类远端入口：`operon/remote/server.py:139`（environment plan/prepare）、`:436`（`install_dependency`）。
非绕过（保持）：`operon/assets/plan.py:1028` `execute_assets` 仅实现 `plan` 组；`operon/registry.py:71`
`verify_operator_asset_plan` 在注册时强制计划；`check_legacy_catalog`/`verify-catalog` 只读。
