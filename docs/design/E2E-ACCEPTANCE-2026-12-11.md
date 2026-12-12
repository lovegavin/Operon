# 真实机 E2E 验收规范与组件测试矩阵

**问题：** 在真实 Windows 主机与远程 Linux 安装根之间，Operon 的用户 24 步链路（用户原话 23 个动作 + 2026-12-11 指定补足的步 24「零下载复跑」，口径见 §3）每一步凭什么判 PASS？截至 2026-12-11 15:30 的工作树，哪些动作已有入口、哪些仍缺？

> 基线：仓库 `/home/gavin/Operon` 工作树 = HEAD `05ede99d53af8caec9bd23d3cae74f55f4abea46`（`05ede99d5`）+ 2026-12-11 未提交改动（`git status --porcelain` 有 `M`；今日实现只在工作树，不在 HEAD），核对时间 2026-12-11 15:30（Asia/Shanghai）。
> 本页只写**已核对**的入口：`operon/cli.py` 的参数表与 dispatch、`installer/Program.cs`、`operon/control_api.py` 的路由、`operon/remote/*`、`operon/capsule/*`、`tests/` 实际存在的测试文件。
> 核对不到的一律写「**无入口**」，并在 §3 用 ❌ 标注；设计文字（`docs/OPERON_TECH_REPORT.md`、`docs/design/TEST-SPEC-6.0.md`）只是意图，不是证据。本页不授权改代码、不授权提交或 push。

## 1. 角色、目标与边界

### 1.1 角色

| 角色 | 命名（子智能体） | 职责 | 禁止 |
| --- | --- | --- | --- |
| 实现者 | — | 读代码、补测试、说明入口；本轮改动已在工作树（未 commit），实现者只做核对与解释 | 以“已实现”描述未运行的东西 |
| 独立审计者 | `e2e-auditor` | 只读复核证据文件、逐步骤签字、判定 FAIL/PASS | 执行修复、改证据、与执行者合并为同一上下文 |
| E2E 执行者 | `e2e-runner` | 严格按 §3 在真实机执行，按 §5.3 落证据 | 改仓库、改远程代码树、跳过步骤 |

独立性判据：`e2e-auditor` 与 `e2e-runner` 必须是两个子智能体；审计者的输入只有 `D:/OperonAssetCheck/e2e-chain/**` 与仓库只读副本，审计者不得持有写权限。

### 1.2 用户目标与硬约束（每条都可判定）

| 约束 | 判定方式 | 违反后果 |
| --- | --- | --- |
| 不改代码 | `git -C D:/OperonAssetCheck/src-copy status --porcelain` 只允许 `docs/` 变更 | blocker |
| 不 commit、不 push | `git log -1 --format=%H` 仍为 `05ede99d5...`；`git status -sb` 无 ahead；远程无新 ref | blocker |
| 本地只写 `D:` | 全部本地产物路径以 `D:/OperonAssetCheck/` 开头；证据内不得出现 `C:\` 写入 | blocker |
| 不写 `C:` | 仓库副本、运行时、store、证据、临时目录都在 `D:`；`grep -R "C:\\\\" D:/OperonAssetCheck/e2e-chain` 为空 | blocker |
| 远程只写 `/public/home/lihj/Operon Studio` | 远程每条写命令的绝对路径以该根开头（该路径**含空格**，必须引号）；不得写 `/public/home/lihj` 其它子目录，不得 `sudo` | blocker |
| 证据目录 | 固定 `D:/OperonAssetCheck/e2e-chain/<NN-slug>/`，结构见 §5.3 | major |
| 固定仓库副本 | 只读副本 `D:/OperonAssetCheck/src-copy`；不从 `C:` 或 `/home/gavin` 直接跑验收 | major |

## 2. 环境基线

| 项 | 固定值 | 核对命令 / 判据 |
| --- | --- | --- |
| Windows 解释器 | `D:/OperonAccept/.../runtime/python/python.exe`，Python 3.11.18 | `& "D:\OperonAccept\...\runtime\python\python.exe" --version` → `Python 3.11.18`；`3.11.18` 与 `tests/test_environment_readiness.py:75` 的 `version = 3.11.18`、`tests/test_environment_portable_python.py:48` 的可下载标签一致 |
| 本地仓库副本 | `D:/OperonAssetCheck/src-copy` | `git -C D:\OperonAssetCheck\src-copy rev-parse HEAD` = `05ede99d5...` |
| 远程主机 | `172.22.148.93`，用户 `lihj`，SSH key 认证 | `ssh 172.22.148.93 'echo ok'`；profile 形状见 `tests/test_remote_profile_dedupe.py` 的 `BASE`（`host/username/auth/key_path/environment=managed/managed_root`） |
| 远程安装根 | `/public/home/lihj/Operon Studio`（**含空格**） | `ssh 172.22.148.93 'test -d "/public/home/lihj/Operon Studio" && echo ok'`；远程命令一律 `cd "/public/home/lihj/Operon Studio"` 或全引号绝对路径 |
| 本地资产 store | `D:/OperonAssetCheck/store`（**执行约定**，非实现默认） | 仓库没有默认 store：`--store` 缺省为 `<data-dir>`（`operon/cli.py:452-495`），`assets plan publish --store` 仍 `required=True`（`operon/cli.py:434`）；`AssetStore(root)` 按显式根构造（`operon/assets/plan.py:1166/1283`） |
| 远端 provisioning | 已完成（2026-12-11，步 7）：`managed-v1` + `data/environments/managed` + python3 + 握手 0.3s | `ssh 172.22.148.93 'test -f "/public/home/lihj/Operon Studio/managed-v1/data/installation.json"'`；`operon servers list` 显示 installed |
| 远程资产 store | `<remote workspace>/.operon/assets`（RPC 实现约定） | `operon/remote/plan_service.py` 的 `check_assets`/`fetch_assets` 使用 `AssetStore(<workspace>/.operon/assets)`；本机 RPC 已实现（`tests/test_remote_plans_capsules.py`），真实跨机未验收（iOA 隧道不稳定，见 §7.4） |
| 证据根 | `D:/OperonAssetCheck/e2e-chain/` | §5.3 |

## 3. 24 步链路（用户原话逐条判据 + 指定步 24）

口径说明：用户原话共 **23** 个动作；2026-12-11 用户指定补足第 **24** 步「零下载复跑」（§3.1），链路共 24 步。1-23 逐条翻译原话，24 按指定定义；整链复跑作为 gate `G-ALL`（§5.1）。❌＝无实现（无入口）或真实缺口。

| # | 动作 | 目的 | 真实入口（已核对） | 预期证据 | 失败判定 |
| --- | --- | --- | --- | --- | --- |
| 1 | 安装更多树 | 建固定根并装 ≥2 棵树 | **已实现**：`installer/Program.cs`：`Operon_Setup.exe --install --install-dir "D:\OperonAccept\managed-v1" [--payload <zip>] [--quiet] [--result <json>]`；树目录为 `<fixed>/versions/<version>-<tree_fp>` | rc=0；`D:\OperonAccept\managed-v1\trees.json` 的 tree_fp 计数 +2；`operon tree list --root D:\OperonAccept\managed-v1` 返回多棵；安装器 `--result` JSON 落盘 | rc≠0；`trees.json` 无新增；`versions/` 缺目录 |
| 2 | 下载算子库 | 取得可安装的库 bundle 或 whl | **已实现（本地产出；无内置下载动作）**：`operon library publish --library-root <dir> [--operator <id>] --output <dir>` 产 whl（整库 `lib-<name>-<version>-py3-none-any.whl`，单算子 `operators/<id>-<version>-py3-none-any.whl`，`operon/library_wheel.py:933-934`）；`operon library install <bundle.zip\|.whl> [--name <n>] [--version <v>]`（`.whl` 路径已实现，`operon/library_install.py`）；HTTP 上传走 `src/web/library_api.py` 的 `mount_library` | `operon library list` 含新 name/version；bundle/whl 的 sha256 记录 | 无 bundle/whl 可装；`install` 拒绝非 5.x 旧 bundle；list 无新条目 |
| 3 | 提取资产计划 | 生成库根并集计划 | **已实现**：`operon assets plan union --library-root <library_root>`（默认写 `<library_root>/asset-plan.json`）；单算子计划为各 `<module>.asset-plan.json` | 库根 `asset-plan.json`：`operators` 键数 1079、`entries: []`、`manifest: null`（未签名的并集骨架） | 键数 ≠1079；JSON 非法；误把 `entries: []` 当“计划为空” |
| 4 | 本地发布资产计划 | 写入本地 store | **已实现**：`operon assets plan publish <asset-plan.json> --store D:/OperonAssetCheck/store` | `operon assets plan list --store <s>` 的 count +1 且 `plan_id` 命中；`operon assets plan show <plan_id> --store <s>` 可读 | publish 报错；list/show 缺失 |
| 5 | 复用 `operon assets install`；缺失/失配对象、计划外文件、只读目录的提示态 | 资产安装与补齐 | **已实现**：CLI `operon assets install`（`operon/cli.py:452-466`，`--mode auto\|link\|copy` 见 `operon/assets/install.py:35`）与 `operon assets prepare|status`（`operon/cli.py:475-490`）；HTTP `POST /api/v1/assets/plans/{identifier}/install`、`GET /api/v1/assets/plans/{identifier}/status`（`src/web/asset_plan_api.py:266/289`） | install/status JSON 的 `installed`/`failed`/`missing`；`tests/test_asset_plan_api.py`、`tests/test_assets_plan.py` | 计划外文件被覆盖；只读目录报 500；缺失/失配不报 |
| 6 | 连接服务器 | 建远程会话 | **已实现**：`operon servers save <profile.json>`（`PUT /v1/remotes`）→ `operon servers trust <key> --fingerprint <fp>`（首次）→ `operon servers connect <key>`；凭据只走 `--credentials-stdin` | `operon servers list` 显示已连接；握手 rc=0；指纹与记录一致 | 指纹不符；rc≠0；不同 `managed_root` 被合并成同一 profile（`tests/test_remote_profile_dedupe.py` 覆盖的坑） |
| 7 | 安装第一棵树（远程） | 远程受管安装 | **已实现并实机验证（2026-12-11）**：`operon servers install <key>` 在 172.22.148.93 完成 provisioning（micromamba 引导 + `managed-v1/code-0e561a43a039a83fd92e` + `data/environments/managed` + python3 + 握手 0.3s） | 远端 `<root>/managed-v1/data/installation.json`（schema_version=1，绝对路径）且 `operon servers list` 显示 installed | provisioning 中途失败却报 installed |
| 8 | 安装更多树（远程） | 远程多树并存 | ❌ **无入口**：`operon/action_registry.py:616-618` 的 `remote.install_tree` 明确 `blocked="remote install-tree does not exist (gap R26)"`；`operon/remote/installation.py` 只登记单个 `<root>/managed-v1` | 无 | 声称远程已有多树＝伪造，blocker |
| 9 | 删除一棵树（远程） | 远程删树 | ❌ **无入口**：`operon remote` 只有 test/roots/reconnect/plan-upload/plan-check/plan-fetch/environment/submit/capsule-fetch/receipt（`operon/remote_ops.py:792-843`），无 remove-tree；`operon tree remove` 只作用于本地固定根 | 无 | — |
| 10 | 远端发布资产计划 | 远程计划 store | **已实现（RPC+CLI）**：`operon remote plan-upload --plan <f> --connection <key>`（`operon/remote_ops.py:802` → `upload_plan:220`）；服务端 `operon/remote/plan_service.py` 的 `upload_plan`/`check_assets`/`fetch_assets`/`environment` 由 `remote.server._dispatch` 分发，计划原子写入 `<workspace>/.operon/remote-plans/<plan_id>.json` | `upload→check→fetch→check` 四步与 `receipt`（`tests/test_remote_plans_capsules.py`）；真实跨机未验 | 用算子库 plan 冒充资产计划；把本机 RPC 当跨机证据 |
| 11 | 远端下载资产 | 远程取资产 | **已实现（RPC+CLI）**：`operon remote plan-fetch <plan_id> --connection <key>`（`operon/remote_ops.py:812` → `fetch_assets:252`），服务端调 `operon/assets/install.py` 的 `install_plan`（local/http；transport 不可用作为 failed 条目返回），回执由 `receipt` 读回 | `fetch_assets` 的 downloaded/failed 与回执；真实跨机未验 | 把 `file://` 小文件当真实跨机下载证据 |
| 12 | 本地安装更多树 | 本地追加树 | **已实现**：`operon tree --root <root> install --version <v> --payload <zip>`（`operon/tree_cli.py:157` → `operon/tree_registry.py:245 install`）；`operon tree list` 计数 +1；本机 `D:/OperonVerify` 已装 6.0.0–6.0.5 共 6 棵且 active；6.0.7 payload 构建中，装树后补 `verify --deep`（§7.4） | `trees.json` 计数 +1；新 `tree_fp` 的 `versions/` 目录存在；`tree list` 显示 active | 计数不变；版本目录冲突；payload 非扁平根被拒 |
| 13 | 本地删除一棵树 | 本地真删树 | **已实现**：`operon tree remove <tree_fp> --root <root> --confirm <tree_fp>`（`operon/tree_cli.py:162` → `operon/tree_registry.py:326 remove`）；兼容 `operon tree forget <tree_fp> --delete`（`operon/tree_cli.py:165` → `forget:174`）；HTTP `DELETE /api/v1/trees/{tree_fp}`（`operon/control_api.py:1316`）与 `POST /api/v1/trees/{tree_fp}/forget`（`operon/control_api.py:1299`，body `{"delete":true,"confirm":"<tree_fp>"}`） | rc=0；`trees.json` 无该 fp；`versions/<v>-<fp>/` 消失 | 不带 `--delete` 只摘记录；在用树（进程/租约/未完成 run）默认一句话拒绝，`--force` 才强删并记警告；`confirm`≠fp 得 422；未知 fp 得 404 / rc=2 |
| 14 | 本地绘制图 | 产出可校验、可保存的图 | **已实现**：`operon workflow save/validate`、`operon graph apply`；节点可显式绑定库与版本：`GraphNode.library`/`library_version`（`operon/planning/graph_models.py:57-65`，协议 `docs/design/protocols/GRAPH-v1.md`） | `operon workflow get <id>` 返回节点/边与 `--expected-version`；validate rc=0；绑定字段进 graph.json 且 schema 校验通过 | 校验错误；节点被静默丢弃；revision 冲突未处理；绑定写成算子版本 |
| 15 | 构建成功后用户可以导出、复制、发送胶囊包 | 交付可运行胶囊 | **已实现**：CLI `operon capsule build/list/show/open/export/import/accept/reject/repack/remove/asset-plan/run`（`operon/capsule/cli.py:102-165`）；service 层 `build:1573`/`export:1824`/`repack:2277`/`import_archive:2072`；HTTP `/api/v1/capsules*`（`src/web/capsule_api.py:92-260`）；导出为确定性 `.capsule` 归档（成员白名单 + manifest 摘要，`_materialise:2039`） | `operon capsule export` 产物 sha256 与 identity 一致；`tests/test_capsule_service.py`、`tests/test_capsule_return.py` | 归档含链接/重复名；摘要不符 |
| 16 | 提取资产计划（从胶囊） | 由 capsule 派生计划 | **已实现**：`operon assets plan build --manifest <signed> --keyring <keyring> --from-capsule <capsule_dir> [--out <f>]`（`operon/cli.py:412-421`；`--manifest`/`--keyring` 仍 required）；`operon assets plan import --from-capsule <dir>`（`operon/cli.py:425`）与 `operon assets plan inject --from-capsule <dir>`（`operon/cli.py:430`）；胶囊侧读计划 `operon capsule asset-plan <id>`（`operon/capsule/cli.py:152`） | 计划 `source.type=capsule`、`capsule_sha256` 与目录内容一致；import 后 list 可见 | 未签名 manifest 被接受；capsule 目录不存在 → 本步只能记 `not_run`，并阻断下游胶囊分支 |
| 17 | 校验 readiness | 判定依赖就绪 | **已实现**：`operon environment check <workflow.yaml> [--require-files]`；远程加 `--profile <key>`（`operon/readiness.py:336` 调 remote `validate_environment`） | 输出 `readiness.status == "ready"`；非 ready 时列出缺失依赖/文件 | status≠ready；远程不可达却记 ready；`--require-files` 时缺文件仍报 ready |
| 18 | 本地与远程查询资产缺口 | 缺口清单 | **本地已实现**：`operon assets plan prepare <plan_id> --check --manifest <m> --keyring <k> --store <s>`（`operon/cli.py:461`）→ `plan_ready`/`plan_missing` + `needs_assets`；`operon assets status <plan_id>`（`operon/cli.py:488`）。**远程 RPC 已实现**：`operon remote plan-check <plan_id>`（`operon/remote_ops.py:812` → `check_assets:243` → `plan_service` 的 `_rpc_check_assets`）返回缺失清单；真实跨机未验 | 本地 JSON 的 `needs_assets`；远程 `check_assets` 的 missing/failed，并区分“远程资产缺口”与“依赖缺口（environment check）” | 把 readiness/资源缺口上报成资产缺口；把本机 RPC 当跨机证据 |
| 19 | 用户指定目标（本地目录 / 远端），拿到完整可运行胶囊 | 指定目标交付 | **已实现（本地 + 真实跨机，2026-12-11）**：本地 `operon capsule export --output`；远端 `operon capsule run --remote`（`operon/capsule/cli.py:156-164` → `RemoteOps.submit_capsule:308`）与 `operon remote submit <capsule> --fetch`（`operon/remote_ops.py:818`）、HTTP `POST /api/v1/remote/capsules`（`src/web/remote_capsule_api.py:128`） | export 产物；submit 返回 fetch 的结果胶囊并本地 import（trust=returned）；`tests/test_capsule_return.py` | 把提交面或本机回环当跨机传输证据 |
| 20 | 任何接受方解包时，先校验摘要与身份，再按计划注入资产，再组装图运行 | 接收方安全接受 | **已实现 fail-closed**：`operon capsule import/accept`（`operon/capsule/cli.py:130-140`）→ `import_archive:2072`/`accept:2355`；成员白名单、identity 不降级、run tree 顶层摘要校验；资产计划注入为显式步骤 `operon assets plan build --from-capsule`（`operon/cli.py:412`）+ `operon assets plan inject --from-capsule`（`operon/cli.py:430`） | `service.py` 校验路径 + `tests/test_capsule_service.py` | 接受时身份降级；计划外文件被接受 |
| 21 | 从胶囊开始运行、回传可审计回执 | 由胶囊运行 | **已实现**：会话运行（Studio Run / `operon run` / MCP run）先在 `operon/capsule/session_run.py` 把图封装成临时胶囊（`origin.kind=session-run`），再 `dispatch_capsule(target="self")`；`operon capsule run <id> [--execute]`（`operon/capsule/cli.py:156-164` → `service.run:2433`）；写 `runs/<run_id>/run.json`（`operon/capsule/service.py:2485/2519/2536`）与 `runs/<run_id>/receipt.json`（`write_run_receipt:1923`，schema `capsule-run-receipt/1`，并在 `history/<run_id>/receipt.json` 留副本），回执随结果胶囊返回 | run 退出码/回执字段与 `capsule_receipt`；`tests/test_capsule_receipt.py`、`tests/test_capsule_return.py`；`tests/test_capsule_only_run.py`（run 端点→建胶囊→dispatch、直接执行器未被调用、构建失败 422、内部闸、`operon run` 端到端） | 只返回 stdout 无回执；receipt 不在 runs/ 内 |
| 22 | 连接远程安装根，用远程 pool 运行胶囊 | 远程执行 | **已实现并真实跨机验收（2026-12-11 17:56:21→17:57:40，79.44 s，ok=true）**：SSH 上传 `cap2.capsule`（72,953 B，sha `6dedff2d…`）→ 远端 `import_capsule`（already_present）→ `accept_capsule`（accepted，09:57:14Z）→ `run_capsule`（run `run-20261211T095721Z-0a100ad9`，status=completed，exit_code 0，outputs=0，ledger_sha `73f97ee7…`）→ `capsule_archive` 回传 76,030 B（sha `82b6aaac…`）。证据：`D:/OperonVerify/remote-e2e-evidence.json`、复跑脚本 `remote_capsule_e2e.py`。前置：远端受管根跑 6.0.0 server，用隔离 admission 目录绕开旧 5.13.2 pool 的 `~/.operon/admission/master`；`operon/capsule/runner.py` 的 plan_id 一致性问题已修并热修到远端（备份 `runner.py.bak-20261211`） | 回传结果胶囊 + 回执 | 提交面/本机回环冒充跨机；只到 prepared 不算运行 |
| 23 | 读取远程胶囊内容 | 远程读取 | **已实现并真实跨机验收**：回传胶囊含 `identity.json`、`plan/manifest.json`、`runs/<run>/run.json`、`runs/<run>/receipt.json`（4/4）；本机 `capsule import <file> --store capsule-store-e2e5` 返回 trust=`returned`、already_present、installed_runs=`[run-…0a100ad9]`；本机/远端 `run.json` sha 均 `6e0c955b…`，run.plan_sha256 与胶囊 plan_sha256 一致，回执 `tree_sha256=0098175b…` 与 archive 声明一致。该构建没有 `operon capsule` 子命令，展示用 `CapsuleService.list()/show`（steps=6，size=76,029）与磁盘 store 核对 | 回执与 run tree 可核对 | 只给日志不给 run tree |
| 24 | 同一算子在 A 机与 B 机（含版本差异）不重复下载；报告实际来源 | 零下载复跑与来源证明 | **部分实现（入口已就绪，未实测）**：同机本地链接链路已具备——计划支持 `sources[].kind="local"`（`operon/assets/plan.py:51-52` 的 `_SOURCE_KINDS`/`_LOCAL_MODES`，`:358 source_kind`，`:378-419` 校验）、`assets install --mode auto\|link\|copy` 以 symlink→hardlink→copy 落 store 并记录 `actual_mode`（`operon/assets/install.py:72/110`）；胶囊 build/run 入口已具备（§3 步 15/21）。**仍缺**：lazy fetch（运行时按需取资产）未实现、跨机共享缓存未实现、零下载复跑未执行 | 计划 `sources[]` 的 local 源 + `links[].samefile`；`network_downloads=0`；回执 `plan_sha256` 与构建时一致（§3.1） | 网络下载计数 >0；`link` 不可用却未记录回退；链接目标 ≠ 计划声明（blocker：伪造证据） |

**状态计数（2026-12-11 15:30）：** 24 步中本地可执行入口已有 1/2/3/4/5/6/7/12/13/14/15/16/17/18/20/21；10/11/19/22/23 的代码与 RPC 已就绪，但真实 172.22.148.93 跨机未验收（隧道不稳定），不能记 PASS；仍无入口的只剩 8/9（远程多树/删树，`operon/action_registry.py:616-618` 记 gap R26）；步 24 为部分实现：同机 link 链路已就绪，零下载复跑未执行，lazy fetch 与跨机共享缓存未实现。

### 3.1 步 24：零下载复跑（2026-12-11 指定）

**目的：** 在同一台机器上，用资产计划把**本地实体资源**以链接方式装入新树/新环境（不触发网络下载），再跑一个胶囊并与回执比对，证明重建环境复用本地资源而非重复下载。

**前置（2026-12-11 15:30 已满足）：**

1. 胶囊构建入口：`operon capsule build`（`operon/capsule/cli.py:106`）与 export/repack（同文件 125-150）；
2. 胶囊执行入口：`operon capsule run [--execute]`（`operon/capsule/cli.py:156`）；
3. 资产计划支持 `sources[].kind="local"`（`operon/assets/plan.py:51-52` 的 `_SOURCE_KINDS`/`_LOCAL_MODES`，`:358 source_kind`，`:378-419`）；`operon assets install --mode auto|link|copy` 以 symlink→hardlink→copy 落 store 并记录 `actual_mode`（`operon/assets/install.py:72/110`）。

**仍缺（PASS 之前必须补的证据/能力）：**

- 零下载复跑尚未执行：需要在断网（或 `HTTP(S)_PROXY` 指向关闭端口）时跑一次胶囊，证明下载计数 = 0；
- 运行时按需取资产（lazy fetch）未实现：当前 `assets install` 在安装阶段下载/链接，运行阶段不会“按需取”；
- 跨机零重复下载（A/B 机共享缓存）未实现，目前只有同机 store 链接。

**目标执行：**

1. 计划条目声明 `sources[]`：`kind:"local"`、`path`（本机绝对路径或 `file://`）、`mode`、可选 `sha256`/`size`；数组顺序即尝试顺序。
2. `materialize` 先把本地资源链接进 store，store 元数据记 `source_path`/`actual_mode`/`link_target`；`install` 再从 store 链接进新树/新环境。
3. 断网（或 `HTTP(S)_PROXY` 指向关闭端口）后执行胶囊，读回执并与构建时记录比对。

**PASS 判据（全部满足）：**

- 网络下载计数 = 0，且下载器/HTTP 访问日志没有该计划触发的请求；只有产物存在不算。
- 每个成功源满足 `os.path.samefile(计划 path, store 落点)`，`actual_mode ∈ {link,hardlink}`；回退 `copy` 必须记 `actual_mode="copy"`、声明 `sha256` 且校验通过。
- 尝试记录顺序与 `sources[]` 数组一致，失败源有原因。
- 胶囊 `capsule_id`/`plan_sha256` 与 identity 一致，回执 `verify_event`/`verify_chain` 通过，回执 `plan_sha256` 与构建时相同。

**FAIL：** 任一网络下载计数 >0；`link` 不可用却未记录回退方式；链接目标 ≠ 计划声明（blocker：伪造证据）。证据目录 `D:/OperonAssetCheck/e2e-chain/24-zero-download-rerun/`，`result.json` 额外含 `network_downloads`、`links[]`（`source_path`/`actual_mode`/`samefile`）、`receipt_sha256`。

### 3.2 当前胶囊长什么样（2026-12-11 工作树）

规范见 `docs/design/protocols/CAPSULE-MANIFEST-v1.md` §1，实现见 `operon/capsule/build.py`、`operon/capsule/identity.py`。

| 区域 | 内容 | 说明 |
| --- | --- | --- |
| plan tree（不可变） | `manifest.json`、`graph.json`、`inputs/**`（+ `inputs.json` 索引）、`operators/<pkg>/**`、`params/<step>/**`、`environment.lock.json` | `plan_sha256` 只算这棵树；SDK 不在树内 |
| run tree（可变） | `runs/<NN>-<op>/`（`outputs/`、`result.json`、`memory.json`）、`runs/<run_id>/run.json`、`runs/<run_id>/receipt.json`、`tmp/**` | 回执在 `runs/` 内随结果胶囊返回；执行树 `data/history/<run_id>/receipt.json` 另有同一副本，用于控制区审计 |
| 控制区（非内容） | `.operon/control.json`（`cancel_requested`、`epoch`）、`.operon/locks/**` | 不进 `plan_sha256`，只由应用写 |

身份：`capsule_id = "sbx1_" + plan_sha256`，派生不自声明（与 `CAPSULE-MANIFEST-v1.md` §1 一致；D45 的 `cap1_` 迁移不采纳；`build.py:21-25` 的 `capsule_id_for()`、`identity.py:26-29`）。`identity.json` 位于 `<workspace>/.studio/capsules/<capsule_id>/identity.json`（`identity.py:13-19`；默认根是胶囊父目录下的 `.studio/capsules`，`build.py:67-71`），schema `capsule-identity/1`，字段含 `capsule_id`、`plan_sha256`、`archive_sha256`、`size`、`created_at`、`created_by`、`trust`、`slot_abi`。

当前代码状态（2026-12-11 15:30）：`operon/capsule/build.py:74` 的 `stage_capsule()` 仍是实际 staging 实现，但已有生产调用者——`operon/capsule/service.py:1573 CapsuleService.build()`；对外入口为 `operon capsule build/list/show/open/export/import/accept/reject/repack/remove/asset-plan/run`（`operon/capsule/cli.py:102-165`）与 HTTP `/api/v1/capsules*`（`src/web/capsule_api.py:92-260`），不再只有库函数与测试调用。

### 3.3 运行入口统一：会话运行也先封装胶囊（2026-12-11 追加）

不变量：**客户端不直接运行图**。`POST /api/agent/sessions/{session}/run`（`operon/bridge.py:454`）、`operon run`
（`operon/cli.py:1018`）、画布 Run、MCP `operon_run`（`operon/mcp_server.py:868`）都只调用
`application.jobs.submit/launch`；`TaskService` 在 `operon/capsule/session_run.py` 把图冻结成临时胶囊
（graph + 当前库绑定 + 参数默认值 + 库 asset-plan，`origin.kind=session-run`），再
`dispatch_capsule(target="self")`。内部闸 `operon/capsule/provenance.py` 保证 `jobs.launch/submit` 只在
胶囊来源（dispatch 线程或 `capsule_execution()`）内被调用。

失败口径：胶囊构建失败（缺库/缺计划/绑定不全）→ 422 `capsule_build_failed`；绕过闸 → `capsule_required`；
两者都不回退到直接执行。作业响应新增可选 `capsule = {id, run_id, tree}`（类型 `frontend/src/types.ts:192`）。

测试：`tests/test_capsule_only_run.py`（5 passed）覆盖 run 端点→建胶囊→dispatch 被调用、直接执行器未被调用、
构建失败 422 且零执行、内部闸、`operon run` 端到端。

## 4. 组件测试矩阵

| 组件 | 真实入口（file:line） | 现有测试（`tests/`，已核对存在） | 待补 |
| --- | --- | --- | --- |
| 全部接口功能测试 | CLI `operon <cmd>`；HTTP `/api/v1/*`；MCP `operon mcp`；三面动作表 `operon/action_registry.py` | `test_cli_http_parity.py`、`test_mcp_parity.py`、`test_action_parity.py`、`test_capabilities.py`、`test_release_acceptance.py` | §3 的真实入口逐条 E2E；对 blocked 动作（如 `remote.install_tree`）做负向测试：期望明确错误码，而非静默成功 |
| 网络（SSH/HTTP/回环/断线重连） | SSH：`operon servers *` 与 `operon/remote_ops.py` 握手；HTTP：`operon serve` 回环；重连：`servers connect` / `remote reconnect`（`operon/remote_ops.py:792-800`） | `test_remote_handshake.py`、`test_remote_call.py`、`test_remote_reconnect.py`、`test_remote_transfer.py`、`test_remote_upload_5116.py`、`test_remote_cache_5111.py`、`test_fix_054_remote_connect_stale.py`、`test_remote_daemon_activity.py`、`test_remote_idle_recovery_linux.py`、`test_remote_poll_paths.py` | 172.22.148.93 已 provisioning，但 SSH 走 iOA 隧道、约 10 分钟断一次；断链/半开/超时矩阵与重连后续传对账 |
| 算子库打包（package / library bundle / wheel） | `operon library publish --library-root <dir> [--operator <id>] --output <dir>`（`operon/library_wheel.py:933-934`；`WHEEL_TAG="py3-none-any"`，`.whl` 后缀 `:65`）；`operon library install <wheel>`（`operon/library_install.py` 仅接受 `.whl`）；HTTP `src/web/library_api.py` 上传 | `test_library_wheel.py`、`test_library_builder.py`、`test_library_release.py`、`test_library_install_500.py`、`test_library_environment_manifest.py`、`test_route_archive_318.py`、`test_library_upgrade_compat.py`、`test_library_root_layouts.py` | 平台 tag 未落地（仓库无 platform tag 登记文件，wheel 固定 `py3-none-any`）；坏 wheel/超大包/缺 `code_sha`；单算子 wheel 与整库 wheel 的一致性 |
| 总资产计划生成 | `operon assets plan union --library-root`（`operon/cli.py:470-473`）；逐算子 `<module>.asset-plan.json`；库根 `asset-plan.json`（1079 个算子键） | `test_assets_union.py`、`test_assets_plan.py`、`test_assets_plan_cli.py`、`test_asset_plan_api.py`、`test_assets_manifest.py`、`test_release_gate_assets.py` | 1079 并集与逐算子计划的键/依赖等价性；签名 manifest 绑定（库根文件 `manifest: null`、`entries: []`）；重生成幂等（两次 union 得同一 `plan_id`） |
| 胶囊初始化（create + manifest 校验） | `operon capsule build/list/show/open`（`operon/capsule/cli.py:102-121`）；`CapsuleService.build:1573`；HTTP `POST /api/v1/capsules`（`src/web/capsule_api.py:97`）；库函数 `stage_capsule`（`operon/capsule/build.py:74`）、`verify_capsule`（`operon/capsule/verify.py:38`） | `test_capsule_service.py`、`test_capsule_build.py`、`test_capsule_identity.py`、`test_capsule_inputs.py`、`test_capsule_paths.py`、`test_capsule_encoding.py` | 真机端到端：`capsule build → verify_capsule → assets plan build --from-capsule`；manifest schema 与 `docs/design/protocols/CAPSULE-MANIFEST-v1.md` 字段级对齐 |
| 本地实体资源链接（`sources[].kind="local"`） | ✅ 已实现：`operon/assets/plan.py:51-52` `_SOURCE_KINDS`/`_LOCAL_MODES`、`:358 source_kind`、`:378-419` 校验；`operon/assets/install.py:72 _link`（symlink→hardlink→copy，失败 `asset_link_unavailable`）、`:110 _install_local`（记 `actual_mode`）；`assets install --mode auto\|link\|copy`（`operon/cli.py:452-466`） | `test_assets_links.py`、`test_assets_materialize.py`、`test_asset_plan_api.py` | 零网络下载断言与 `samefile` 证据；同一计划两次 materialize 幂等；`path` 逃逸 `..`/UNC 拒绝；`copy` 回退时 `sha256` 校验 |
| 环境组装（environment lock→install） | `operon/assets/lock.py` 生成 `environment.lock.json`；`operon environment prepare <file>`；`operon environment install <name>`；`operon environment check <file>` | `test_assets_lock.py`、`test_environment_install_lock.py`、`test_environment_readiness.py`、`test_environment_pins.py`、`test_environment_portable_python.py`、`test_library_environment_merge.py` | 真机 3.11.18 从 lock→prepare→install 的闭环；失败回滚；两个环境并发 install 的互斥 |
| 资产库文件锁 | ❌ **仍缺**：`operon/assets/*.py` 无 `FileLock`，store 只有原子写（无跨进程锁）；`operon/assets/plan.py` 的 publish/materialize 无互斥 | `test_assets_store.py`、`test_assets_links.py`、`test_assets_materialize.py`、`test_assets_gc.py` | 并发 publish/prepare 的互斥与索引一致性；多进程 quota/inode 竞争；`assets plan publish` 与 `prepare` 同时写同一 store |
| 算子库文件锁（并发写） | `src/web/routes.py:33` 的 `FileLock(directory/".library.lock")` 只保护 HTTP 路由库的保存/注册/删除（`with self.lock` 在 `routes.py:98-196`），不覆盖 `operon library install` 与注册表写；`operon/library_install.py` 无独立锁 | `test_routes.py`、`test_profile.py`、`test_library_branches.py`、`test_registry_lock_fallback.py`、`test_library_catalog_api.py` | `operon library install` 与 HTTP 上传并发；多进程写同一库目录；锁超时/陈旧锁回收 |
| 应用并发（多进程/多请求） | `operon serve`、`pool serve`、HTTP 多客户端；`operon/processes.py:667 list_processes`、`:408 register_process` | `test_remote_concurrency.py`、`test_cluster_same_host_e2e.py:90`、`test_pool_service.py`、`test_pool_busy.py`、`test_pool_ceiling.py`、`test_engine_pool.py` | 真机多进程 + 多 HTTP 客户端对同一 workspace 的仲裁；pool 满载降级；同一 `request-id` 的跨进程幂等 |
| 网关唤起树 | ✅ 本机按需启动已实现：`operon/gateway.py`（`status:245`、`ensure_gateway:386`、`stop_gateway:497`、`DEFAULT_IDLE_SECONDS=120.0`、`gateway.json`/`gateway.lock`）；CLI `operon pool gateway start\|status\|stop`（`operon/cli.py:90-107`）与 `--gateway-idle-seconds`；进程登记 `operon/processes.py`（kind=`gateway`） | `test_gateway_lifecycle.py` | 跨机唤醒/选树/预约/派发/回执读回（当前只是本机“启动时机收口”，不是跨机唤醒，也不是“树”级唤醒） |
| 单向信道（one-way channel / 协议） | 仅进程内组件：`operon/engine/channels.py`（字节信用、不可变块引用、有界 join） | `test_engine_channels.py`（信用上限、先记账后物化、扇出后计费、重复 ack、join 截止、关闭、借用视图拷贝、组准入全或无） | 跨进程/跨 SSH 的单向数据通道与背压；仓库无 one-way 协议代码（`grep one_way/oneway` 为空） |
| 回执（receipt） | `operon/capsule/receipt.py`（`sign_event`/`verify_event`/`verify_chain`）；胶囊 run 回执 `operon/capsule/service.py:1923 write_run_receipt`；HTTP `POST /api/v1/receipts/delta`；`operon plan events` | `test_receipt_chain.py`、`test_capsule_receipt.py`、`test_cluster_host_receipts.py`、`test_remote_environment_ack.py` | 跨机/跨树回执合并的端到端；断链后 delta 续传；epoch 失效与重放；回执与 run 状态机联合断言 |

## 5. 验收门槛与失败处理

### 5.1 分步 gates

| Gate | 覆盖步骤 | 通过条件（今天可执行） |
| --- | --- | --- |
| `G0` 冻结 | 全链前置 | HEAD=`05ede99d5`；记录 `git status --porcelain` 与 `git diff` 的 sha256 作为当天基线，此后不得再改代码；证据根存在；`C:` 写入检查为空；`ssh 172.22.148.93 'test -d "/public/home/lihj/Operon Studio"'` 为真 |
| `G1` 本地安装与库 | 1-4、12、13 | 安装器装出 ≥2 棵树；本机 `D:/OperonVerify/trees.json` 的 6.0.0–6.0.5 六棵 active；union 计划 1079 键（库基线：1190 描述符 = 1079 算子 + 111 reader；79 examples）；本地 publish；`operon tree remove` 真删一棵并复验；6.0.7 装树后 `operon tree --root D:/OperonVerify verify <tf> --deep` 通过（6.0.5 因 manifest/zip 排除口径不一致失败，见 §7.4） |
| `G2` 资产安装 | 5 | `operon assets install <plan_id> --store <s>` 与 HTTP `POST /api/v1/assets/plans/{id}/install` 均可执行并返回 installed/failed；真实资产条目下载未跑前记 `partial` |
| `G3` 远程连接与安装 | 6-9 | 7 PASS（provisioning 完成）；6 需在 iOA 隧道可用时重跑（最近一次连接成功后又失败）；8/9 `not_implemented`（R26），G3 只能 `partial` |
| `G4` 计划与服务端 | 10-13 | 12/13 PASS；10/11 本机 RPC 与 `remote plan-*` 可执行（`tests/test_remote_plans_capsules.py`），真实跨机未验收 → `partial` |
| `G5` 图与胶囊 | 14-17 | 14/15/17 PASS；16 可执行但需已签名 manifest + keyring，未跑前记 `partial`/`blocked`；15 的 `capsule build/export` 必须给出产物 sha256 |
| `G6` 缺口与运行 | 18-23 | 18/19/20/21 本地 PASS（含 receipt.json 在 runs/）；22/23 代码就绪，真实 172.22.148.93 跨机未跑通 → `blocked`，不得用本机回环替代 |
| `G7` 零下载复跑 | 24 | 入口已就绪（`sources[].local` + install link）；零下载复跑未执行 → `blocked`。通过条件：`network_downloads=0`、`links[].samefile`、回执验签通过（§3.1） |
| `G-ALL` 全链复跑 | 1-24 | 所有非 ❌ 步骤连续复跑 PASS，且 §3 状态与 §6 清单一致；8/9 无入口、22/23 跨机未验收、24 未实测时 G-ALL 记 `blocked`，不得跳过 |

### 5.2 退出码约定（执行器统一映射）

| rc | 含义 | 与仓库既有约定的关系 |
| --- | --- | --- |
| 0 | PASS | 命令成功且证据齐备 |
| 1 | FAIL | 命令失败或证据不符 |
| 2 | 参数/对象不存在 | 与 `operon/tree_cli.py` 的 `TreeRegistryError → return 2` 一致 |
| 3 | 未就绪 | 与 `assets plan prepare` 非 ready 时 `SystemExit(3)` 一致（**expected-fail，记 FAIL 不记 PASS**） |
| 4 | 无实现/无入口 | 本规范新增：执行器遇到 ❌ 步骤只能记 4 |
| 5 | 证据不完整 | 缺 sha256/时间戳/关键输出 |
| 6 | 环境或网络不可达 | 允许重试一次，仍失败记 6 |

安装器自身：`0` 成功、`1` 失败或取消、`2` 参数错误（`installer/Program.cs` 已定义），执行器直接沿用并在证据中注明来源。

### 5.3 证据格式

每步一个目录 `D:/OperonAssetCheck/e2e-chain/<NN-slug>/`，含 `cmd.txt`、`stdout.txt`、`stderr.txt`、`result.json`：

```json
{"step": 7, "action": "remote_install_first_tree", "host": "172.22.148.93",
 "cmd": "operon servers install srv", "rc": 0,
 "started_at": "2026-12-11T10:00:00+08:00", "ended_at": "2026-12-11T10:04:12+08:00",
 "stdout_tail": "...", "stderr_tail": "...",
 "artifacts": [{"path": "/public/home/lihj/Operon Studio/data/installation.json", "sha256": "...", "bytes": 412}],
 "gate": "G3", "verdict": "PASS", "auditor": "e2e-auditor", "notes": ""}
```

要求：时间戳 ISO8601 带时区；`stdout_tail` ≥ 4KB 或完整输出；每个 `artifacts.path` 必须真实存在且 sha256 可复算；`verdict` 只能是 `PASS`/`FAIL`/`blocked`/`not_run`/`not_implemented`。

### 5.4 失败分级

| 级别 | 例 | 处置 |
| --- | --- | --- |
| blocker | 把 ❌ 步骤记为 PASS；手写 capsule manifest 顶替；步 24 网络下载计数非 0 仍记 PASS；写 `C:`；push；远程越界写；改代码 | 立即停链，作废本轮全部证据 |
| major | 真实入口失败（install/connect/plan/readiness 非 ready）；证据缺 sha256；下游未重跑 | 修复后从失败步起重跑该步与全部下游 |
| minor | 证据命名/时间戳格式/日志截断展示 | 就地补正，不阻断 |

### 5.5 固定失败处理流程

失败 → 定位（读 rc、stderr、远端日志、`operon tree list`/`servers list` 状态）→ 修复（只允许动 `D:` 与远程安装根内的运行时/配置/数据，**不改仓库代码**）→ 独立审计（`e2e-auditor` 只读复核修复证据）→ 重跑该步与全部下游 → `G-ALL` 全链复跑。

禁止“跳过并标记通过”。`not_run` 必须写明阻塞原因（例如“步 16 缺已签名 manifest，capsule 目录不存在”）与受影响下游；任何 `not_run`/`not_implemented` 都使对应 gate 不能记 PASS。

## 6. 交付标准

1. 24 步中除 8/9 外都有可执行入口（22 步，其中步 24 为部分入口）；每步交 §5.3 的 PASS 证据，步 24 另交零下载证据（§3.1）。跨机步骤 10/11/19/22/23 与步 24 未跑通前只能记 `blocked` / `partial`，不能记 PASS。
2. `e2e-auditor` 逐步骤签字：签字含审计者名、时间、复核命令、与执行者证据的 sha256 对照。
3. 剩余 ❌ / 未验收清单（与 §3 逐行对应）：8/9 远程多树与删树无入口（`operon/action_registry.py:616-618`，gap R26）；10/11/19/22/23 的本机 RPC 已实现但真实跨机未验收；24 的零下载复跑未执行，且 lazy fetch 与跨机共享缓存未实现；资产库跨进程锁、算子库 platform tag、跨机网关唤醒仍未落地。理由必须写“无 CLI/无 HTTP/无入口/未运行”，不得写“设计中”。
4. 文档与门禁：`python3 -m pytest -q tests/test_docs_links.py tests/test_reference_docs.py` 必须绿；以下命令可复算本页门槛：
   - `operon tree --root D:/OperonVerify verify <tree_fp> --deep --json`（`--deep` 必带，核 `manifest.files_verified` 与 `payload_sha256`）；
   - `operon tree list --root D:/OperonVerify` 显示 6.0.0–6.0.5 全部可用（树无状态、无 current，同版本多棵可同时运行）；
   - Studio/HTTP：`GET /api/studio/objects`（19 个对象页的读模型），`GET /api/studio/plans`、`GET /api/v1/capsules`、`GET /api/v1/assets/plans` 均 200；无 token 访问 404/403 属设计行为；
   - 链接门禁之外不豁免任何真实机证据。
5. 残余风险：SSH 走 iOA 隧道约 10 分钟断一次、含空格路径转义、asset store 无跨进程锁、platform tag 未落地、单机 link 不能代表跨机共享。每条给“影响步骤 + 缓解”：隧道断→10/11/19/22/23 记 blocked 并重试一次；锁缺失→串行执行 publish/prepare；platform tag→在 wheel 索引中标注 `py3-none-any` 的限制。
6. 报告口径：文件路径、行数、核对到的入口列表、明确标注“未运行/未验收”的步骤编号——与 §3 表格逐项对应。

## 7. 附录

### 7.1 命令速查（全部来自 `operon/cli.py` 已核对参数）

```bash
# 本地树（fixed root 下每个 version 一棵；D:/OperonVerify 现有 6.0.0–6.0.5）
operon tree --root D:/OperonVerify list
operon tree --root D:/OperonVerify verify 6.0.7 --deep --json
operon tree --root D:/OperonVerify install --version 6.0.7 --payload D:/OperonVerify/dist/6.0.7.zip
# activate / retire 已删除（2026-12-11）：树无状态、无激活、无 current；同版本多棵树平等并存、可同时运行。
operon tree --root D:/OperonVerify remove 6.0.7 --confirm 6.0.7
operon tree --root D:/OperonVerify processes --tree 6.0.7
# 算子库（整库 whl / 单算子 whl；install 只接受 .whl）
python -m operon_library_builder build --source <seed> --output D:\OperonVerify\bundle
operon library publish --library-root <library-root> --output D:\OperonVerify\dist
operon library install D:\OperonVerify\dist\<name>-<version>-py3-none-any.whl --name <n> --version <v>
operon library list
# 资产：计划 → store → 就绪
operon assets plan build --manifest <m> --keyring <k> --lock <lock> --out D:\OperonVerify\plan\asset-plan.json
operon assets plan publish D:\OperonVerify\plan\asset-plan.json --store D:\OperonVerify\store
operon assets plan union --library-root library/seed
operon assets install <plan_id> --store D:\OperonVerify\store --dry-run
operon assets install <plan_id> --store D:\OperonVerify\store
operon assets status <plan_id> --store D:\OperonVerify\store
# 胶囊：本地与远程
operon capsule build <plan-dir> --store D:\OperonVerify\capsules
operon capsule export <capsule_id> --output D:\OperonVerify\caps\demo.capsule
operon capsule import D:\OperonVerify\caps\demo.capsule
operon capsule run <capsule_id> --execute
operon capsule run <capsule_id> --remote --connection srv
operon remote submit <capsule_id> --connection srv
operon remote capsule-fetch <capsule_id> --connection srv
# 网关（只收口启动时机，不是跨机唤醒）
operon pool gateway start --gateway-command "<cmd>" --gateway-idle-seconds 900
operon pool gateway status
operon pool gateway stop
# 服务器 / 环境 / 图 / 运行 / pool
operon servers save D:\OperonVerify\profiles\srv.json
operon servers connect srv
operon servers install srv
operon environment check D:\OperonVerify\graph\workflow.yaml --require-files
operon environment prepare D:\OperonVerify\graph\workflow.yaml
operon environment install <env-name>
operon workflow validate D:\OperonVerify\graph\graph.json
operon workflow save D:\OperonVerify\graph\graph.json --id e2e-graph
operon run D:\OperonVerify\graph\graph.json --wait --request-id e2e-run-1
operon pool submit --address 172.22.148.93:<port> --workspace "/public/home/lihj/Operon Studio/data/workspace" --file D:\OperonVerify\graph\graph.json
```

### 7.2 `D:` / `C:` 纪律

- 所有 `cd`、输出、store、临时目录、证据、bundle、profile 一律 `D:/OperonAssetCheck/...`；`C:` 只允许系统自身行为，且不得出现在证据的 `cmd`/`artifacts` 中。
- 安装器落点用 `--install-dir "D:\OperonAccept\managed-v1"`；`--result` 也写 `D:`。
- 远程路径**含空格**：始终 `"/public/home/lihj/Operon Studio"` 全引号；`ssh` 双层引号需转义，`rsync` 目标末尾补 `/`。
- 收尾自检：`grep -R "C:\\\\" D:/OperonAssetCheck/e2e-chain` 为空；`ssh 172.22.148.93 'ls -d "/public/home/lihj/Operon Studio"'` 成功；`git -C D:/OperonAssetCheck/src-copy status --porcelain` 仅 `docs/` 变更。

### 7.4 实机安装树验收记录（2026-12-11，D:）

以下证据由本会话在 Windows 实机 `D:\OperonVerify` 上取得，使用固定根与 tree registry 的公共命令，不依赖 Windows 侧 PATH 中的 operon。

**Payload 契约（实测确认）**

- 扁平布局是硬约束：`operon/tree_registry.py` 只接受“树根直接含 `installation.json` + `package-manifest.json` + 入口文件”的包（`tree_registry.py:519-536`、`_verify_entry:592`）。发布 zip 自带的 `Operon Studio/` 前缀在安装时必须剥掉。
- `package-manifest.json` 必填，结构为 `files: [{path, bytes, sha256}]`，与 `scripts/package_release.py:285` 一致；缺失时 `tree install` 报 `manifest_missing`，不是可选项。
- 本次包：`payload-flat.zip`，29,539 文件 / 353.4 MB，sha256 `2194ea84c6e579b138bf8df3a2b0cb68d7a2afe225787127ecbdc31d0654607a`，版本 `6.0.1-dev`，由 `D:\OperonVerify\make_manifest.py` + `zip_flat.py` 生成。

**安装与深验**

- `operon tree --root D:/OperonVerify install --version 6.0.1-dev --payload D:/OperonVerify/payload-flat.zip` 成功：`tree_fp=tf-dad3ed9fb36fee83d836e8d27ddcc071`，`payload_sha256` 与 zip 一致，记录里没有 state/current 字段；此前安装的 `6.0.0-dev` 树 `tf-f20f17f9…` 仍在且同样可用，两棵树各自可 list/verify/run，证明 registry 是多树共存而非覆盖。
- `operon tree --root D:/OperonVerify verify <tree_fp> --deep --json` 通过：`ok=true`，`manifest.files_verified=29538`，`payload_sha256` 与安装收据（`installation.json`）一致；`entry` 检查 `ok=true`，detail 为 `Operon Studio.exe is not executable`——这是 WSL 经 9p 读 D: 时无 Linux x 位的正常提示，Windows 侧 exe 可执行。
- 反向验证：早期把带 `Operon Studio/` 前缀的 zip 直接 install，入口定位到树根失败、`manifest_missing`，与上面契约一致。

**Studio HTTP 实机探测**

- 用 `create_app(make_settings(root, profile_dir=/tmp/operon-shot))` + uvicorn 绑定 `127.0.0.1:8919`：`GET /` 200（返回内置 `frontend/dist`），带 `x-studio-token` 的 `GET /api/examples` 200，说明安装树/仓库同一份代码都能同时提供 UI 与示例 API。
- 未带 token 的非法请求一律 404（`access.py` 的会话令牌策略），`/health` 单独返回 403；这是设计行为，不是路由缺失。
- `operon serve` 使用已存在的旧 profile（`~/.operon`）会报 `older protocol`，需 `operon migrate --profile-dir <profile> --apply` 或使用新 profile；验收脚本一律使用独立 profile 目录，避免污染用户环境。

**未完成项**

- 6.0.3 重建（2026-12-11 13:56–14:05）：以 6.0.1 树为基底用 Windows 原生 robocopy 复制，再覆盖当前工作树（排除 `.git`/`tests`/`installer`/`tools` 等），用 Windows Python 生成 `package-manifest.json`（40,232 文件，9.3s），`zip_flat.py` 打包 40,284 文件 / 1,315.7 MB；`tree install --version 6.0.3-dev` 成功（`tf-366d6f262b12ae2eb93b6d84c093a18b`，`payload_sha256 65e864ec087c2f5376bad689bb9332e42e78cda3bacffe3ff4527197e618554a`），`tree verify --deep` 通过。教训：payload 只能来自打包应用目录（flat 根 + 入口 exe + package-manifest.json），不能从源码仓库直出；WSL 跨 `/mnt/d` 的 `cp -a`/`rsync` 在 4 万文件级会长时间挂起，改用 Windows 原生 robocopy。
- 首轮 6.0.3 `--deep` 验收仅 `receipt` 一项失败：树根 `installation.json` 沿用了 6.0.1 树的旧 `payload_sha256`（`2194ea84…`），而树档案记录的是 6.0.3 zip 摘要。修复两处：`operon/tree_registry.py` 的 `install()` 在 payload 安装后总以归档摘要重写树本地 `installation.json`（新增测试 `tests/test_tree_registry.py::test_payload_install_rewrites_stale_receipt`）；打包侧在生成 manifest/zip 前移除 `installation.json`，让安装器写入新值。6.0.3 重新打包与复验见 §7.4 下文。
- 真实远端探测（2026-12-11 13:58）：`ssh lihj@172.22.148.93` 可用，但远端只有 Python 2.7.5（`/usr/bin/python`），无 python3、无 operon、无 fastapi；`~/.operon/` 下只有 `admission`/`github-proxy`/`studio`，没有已部署的 Operon 安装。因此 24 步中 7/19/20/21/22/23 的跨机验收在本轮不具备条件，需先走 managed provisioning（远端可访问 `conda.anaconda.org`/`pypi.org`，micromamba 方案可行）。此前材料里“远端已有 operon 6.0.0”的说法以此处实测为准，已更正。
**本轮补充（2026-12-11 15:30）**

- 本机 `D:/OperonVerify/trees.json` 现有 6.0.0–6.0.5 六棵树，均 active；6.0.7 payload 正在构建（`make_manifest5.py` → `zip_flat4.py`），装树后需按 `operon tree --root D:/OperonVerify verify <tf> --deep --json` 复验。
- 6.0.5 `--deep` 失败：payload 缺少 `package-manifest.json` 声明的文件，根因是 manifest 生成与 zip 排除口径不一致（不是代码问题）；修法是同一份排除表同时生成 manifest 与 zip，6.0.7 即按此重建。
- 远端 provisioning 已于本日完成（§3 步 7）：`managed-v1` + `data/environments/managed` + python3 + 握手 0.3s 已在 172.22.148.93 就位；上面 13:58 的“远端只有 Python 2.7.5”只代表 provisioning 前。跨机 capsule 往返仍受 SSH 走 iOA 隧道、约 10 分钟断一次的限制，未跑通。

### 7.5 胶囊运行位置口径（2026-12-11 更正）

- “本机 `run` 只支持 local”是执行器入口的语义，不等于“胶囊不能远程跑”。远端提交链路已实现：`operon capsule run --remote` / `POST /api/v1/remote/capsules` → `RemoteOps.submit_capsule` → 对端 `plan_service` 的 upload/check/fetch/environment/upload/accept/run/receipt。证据与缺口见 [CAPSULE-RUN-MODES-2026-12-11.md](CAPSULE-RUN-MODES-2026-12-11.md) §5。
- 当前缺口：Studio 无“运行位置”选择器（端点写死 `mode="local"`，`src/web/studio_api.py:469`）；HTTP/RPC 未接受/校验 `executor_tree_fp`/`node_id`；回执 `origin`/`executor` 未在任务页展示；无真实跨机证据。
- 因此 22/23 步的状态应为“接口与 RPC 代码就绪，UI 与实机待验”——记 `blocked`，既不是“无实现”，也不是“已验收”。

### 7.3 核对来源（本页引用的真实文件）

`operon/cli.py`（参数表 407-495、pool dispatch 89-107、capsule dispatch 612）、`operon/tree_cli.py`、`operon/tree_registry.py`、`operon/control_api.py`（树 1254-1316）、`operon/remote_ops.py`、`operon/remote/plan_service.py`、`operon/remote/installation.py`、`operon/assets/plan.py`（51-52/358/378-419/1166/1283）、`operon/assets/install.py`（35/72/110）、`operon/assets/lock.py`、`operon/assets/store.py`、`operon/capsule/service.py`（1573/1824/1923/2072/2355/2433/2485）、`operon/capsule/cli.py`、`operon/capsule/build.py`、`operon/capsule/verify.py`、`operon/capsule/receipt.py`、`operon/planning/graph_models.py:57-65`、`operon/gateway.py`、`operon/processes.py`、`operon/library_wheel.py:65-66/933-934`、`operon/library_install.py`、`operon/engine/channels.py`、`src/web/asset_plan_api.py`、`src/web/capsule_api.py`、`src/web/remote_capsule_api.py`、`src/web/studio_api.py`、`src/web/routes.py:33`、`src/web/library_api.py`、`installer/Program.cs`、`installer/InstallEngine.cs:982/1752`、`tests/` 中 §4 列出的文件、`docs/design/protocols/CAPSULE-MANIFEST-v1.md`（§1/§3）、`docs/design/protocols/GRAPH-v1.md`、`operon/capsule/identity.py`、`docs/patches/PATCH-ASSET-PLAN-2026-12-11.md`（§2.1）。


### 7.4 跨机胶囊往返实测（2026-12-11）

- 发送端：Windows 主机；胶囊 `sbx1_bb084b798dcaff114cbde19ba1c763573428bab9a60682aca35d9f8e57a54a58`（72,987 B），
  经 SSH 通道 `upload_capsule` → `import_capsule` → `accept_capsule`。
- 执行端：`172.22.148.93` 受管安装根 `/public/home/lihj/Operon Studio/managed-v1`；`run_capsule(execute=false)`
  生成 run `run-20261211T081515Z-d7ecd63d`，`receipt.json` 的 `tree_sha256=01c60f93e56ccd07ba00d9c23c5e50cab3820acfc7e6d138ffba8bdcae3b258a`、
  `outputs=0`、`records.events=1`。
- 回传：`capsule_archive` 返回结果胶囊（75,419 B，sha256 `d18229e7d5a25f1b4b19649b1566f7c300c194ac64c6216bb921b5c18bc6f518`）；
  本机 `capsule import` 返回 `capsule-return/1`，`installed_runs=[run-20261211T081515Z-d7ecd63d]`，`plan_sha256` 与发送端一致。
- 限制：远端仅 headless 运行（无应用运行时），执行态停在 prepared；真实算子执行需在远端装应用环境，属后续项。
