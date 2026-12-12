# 补丁索引：2026-12-11 基线之前 / 之后

- 目的：把 `docs/patches/PATCH-ASSET-PLAN-2026-12-11.md`（基线）**之后**的改动按主题归档，并给出每份补丁覆盖的 commit / 未提交范围与缺口。
- 生成时间：2026-12-11 11:20（Asia/Shanghai）；**复核 13:05**：§3 状态与 §4 缺口按当前工作树更新
- 基线：`05ede99d5`，`docs/patches/PATCH-ASSET-PLAN-2026-12-11.md`（274 行，26991 B，10:45 定稿）
- 结论：基线之后**没有新 commit**；全部改动都在未提交工作树（109 个已修改文件 + 795 个未跟踪文件）。本索引中的"范围"因此以工作树快照为准。

## 1. 时间线

| 时间 | 事件 | 证据 |
| --- | --- | --- |
| 2026-12-10 22:16 | `030265099`：r22 收尾（per-tree uninstall、receipt integrity、wheel-only library surface 的前序） | `git log` |
| 2026-12-11 08:15 | `671125058` | `git log` |
| 2026-12-11 08:57 | `16332fd20` | `git log` |
| 2026-12-11 10:03 | `e3cb7204e` | `git log` |
| 2026-12-11 10:21 | `a7fd8f24f` | `git log` |
| 2026-12-11 10:36 | `a6bc5c22d` | `git log` |
| 2026-12-11 10:37 | `1f5a779bd` | `git log` |
| 2026-12-11 10:45 | **HEAD `05ede99d5`**；基线补丁定稿（U010 部分、U135/U147 PARTIAL、20/37/41 资产测试） | 基线文档 §10 |
| 10:51–11:13 | 工作树实现 + 测试：36 passed（graph/access/studio）、33 passed/4 failed（capsule+parity） | 本轮实跑 |
| 11:15–11:21 | 本批 7 份主题补丁文档 + 本索引 + `docs/README.md` 第 8 节 | `docs/patches/` |

> 基线文档自身在 10:45 后仍有小改（删除 R29 runtime-receipt 行、补 4 条验证结果），但仍属"基线版本"，未再单独归档。

## 2. 工作树范围

`git status --short`：117 modified + 76 untracked（193 条）；`git diff --stat`：117 files, +6965 / −1342（13:05 快照）。

未跟踪文件按目录粗分：

| 分类 | 数量 | 说明 |
| --- | --- | --- |
| `.tmp-*` 临时产物 | 424 | wheel 试验、解包、构建缓存；**不入库**，不属任何补丁 |
| `library/seed/examples/` | 316 | 86 套示例 × 4 文件（示例图库数据，UI 补丁引用） |
| `docs/` | 10 | 设计/审计文档（REPORT-GAP-MATRIX、E2E-ACCEPTANCE、TECH_REPORT 修订等），补丁引用但不改 |
| `frontend/src/` | 4 | StudioConsole.tsx、studioApi.ts、studioModel.ts、studio.css（UI 补丁） |
| `operon/` | 21 | 图/轮子/胶囊/动作/示例/绑定/远端/自检模块（见 §3） |
| `src/web/` | 6 | access、studio_api、capsule_api、asset_plan_api、examples_api、remote_capsule_api（Access/UI/胶囊补丁） |
| `tests/` | 12 | 10 个新测试文件 + 2 个伴随文件（见 §3） |
| 其他 | 2 | `library/seed/generated/counts.md`、`scripts/gen_doc_facts.py` |

已修改的跟踪文件（109）中，与主题直接相关的核心文件：

- `src/web/api.py`（+62，Access）、`src/web/routes.py`（图回填）、`src/web/library_api.py`（+84，wheel）、`src/web/control_api.py`、`src/web/service.py`（+121）、`operon/cli.py`（+103，action 接线）、`operon/mcp_server.py`（+2）、`operon/application.py`、`operon/headless.py`（+57）、`operon/capsule/{build,errors,receipt}.py`；
- 测试：`tests/test_library_install_500.py`、`test_assets_gc.py`、`test_assets_plan.py`、`test_assets_plan_cli.py`、`test_bridge_remote_resources.py`、`test_environment_agent_permissions.py`、`test_headless_application.py` 等。

## 3. 补丁覆盖矩阵

| 补丁 | 状态 | 主要证据（新文件 / 修改点） | 测试 |
| --- | --- | --- | --- |
| `PATCH-GRAPH-v1-2026-12-11.md` | 已落地（裸 hex 摘要；schema/状态已对齐） | `operon/planning/graph_protocol.py`、`operon/libraries/binding.py`、`operon/examples/build.py`、`operon/capstone` 胶囊 `graph_check`、`src/web/routes.py` 回填 | `tests/test_graph_binding.py`（249 行）✓ |
| `PATCH-LIBRARY-WHEEL-2026-12-11.md` | 已落地 | `operon/library_wheel.py`（1384）、`operon/library_install.py`（wheel-only）、`src/web/library_api.py`、`studio_api.py:444` | `test_library_install_500.py`、`test_wheel_execution.py`、`test_fix_086_wheel_platform.py`、`test_wheel_requirement_name.py`（本批未重跑） |
| `PATCH-CAPSULE-2026-12-11.md` | 已落地（含结果胶囊回传、浮点参数修复）；`cap1_` 不迁移 | `operon/capsule/service.py`（2116）、`cli.py`、`runner.py`、`src/web/capsule_api.py`、`remote_capsule_api.py` | `test_capsule_build/identity/paths` ✓；open/repack/run 未跑 |
| `PATCH-PROCESS-LIFECYCLE-2026-12-11.md` | 已落地 | `operon/processes.py`、`operon/gateway.py`、`operon/service.py`、`operon/pool.py`、`operon/tree_registry.py`、`operon/cli.py` | `test_processes.py`、`test_gateway_auto.py`、`test_gateway.py`、`test_service_processes.py`、`test_gateway_manager_api.py` |
| `PATCH-UI-2026-12-11.md` | 已落地（19 对象页） | `frontend/src/StudioConsole.tsx`（350）、`studioApi.ts`、`Inspector.tsx:595-615`、`PlanPanel.tsx`、`App.tsx`（1976）、`src/web/{studio,asset_plan,examples}_api.py` | `tests/test_studio_api.py` ✓；前端 vitest 未跑 |
| `PATCH-ACTION-CATALOG-2026-12-11.md` | 已落地；parity 绿（385/438） | `operon/action_registry.py`（1057）、`action_cli.py`（396）、`action_mcp.py`（206）、`action_routes_generated.py`（259）、`cli.py:483-1124`、`mcp_server.py:1444-1446` | `tests/test_action_parity.py`（295）4 failed / 33 passed |
| `PATCH-ACCESS-2026-12-11.md` | 已落地（本地）；反代未验证 | `src/web/access.py`（288）、`src/web/api.py:29/40/106-124`、`operon/cli.py --allow-remote` | `tests/test_web_access.py`（196）✓ |
| `PATCH-TREE-2026-12-11.md` | 已落地（verify/install/remove） | `operon/tree_cli.py`（108，仅 list/activate/retire/forget）、`tree_registry.py`（无 verify）、`studio_api.py:550/569` | 无新增；`tests/test_tree_api.py` 基线前，本批未跑 |

## 4. 缺口总表

| # | 缺口 | 归入补丁 | 证据 |
| --- | --- | --- | --- |
| 1 | 图协议：schema 要求 `sha256:` 前缀而实现输出裸 hex；`GRAPH-BINDING` 说明页缺失；`PROTOCOL-STATUS` 未登记 `operon.graph/1` | GRAPH | `GRAPH-v1.md:108/184` + `graph-v1.schema.json:20` vs `graph_protocol.py:87`；`docs/design/GRAPH-BINDING-2026-12-11.md` 不存在 |
| 2 | `cap1_` 前缀迁移：**已裁决不采纳**（2.5 冻结协议 `sbx1_` 优先，R08 改 n.a.） | CAPSULE | `REPORT-GAP-MATRIX:19`、`E2E-ACCEPTANCE:113`、`TECH_REPORT:354/380/770` 已按裁决修订 |
| 3 | 动作生成层 stale；9 条路由未编目；`--check` 退出码 0 | ACTION | 实测 `errors=1` 仍 exit 0；parity 4 failed |
| 4 | 安装树 verify/install/remove 无代码 | TREE | `tree_cli.py:78-95`、3 条 blocked 动作 |
| 5 | 五对象页未兑现（缺算子页、图对象页） | UI | `StudioConsole.tsx` 8 标签，无 operators/graphs 页 |
| 6 | 前端自动化测试未执行 | UI | 无 `pnpm test` 证据 |
| 7 | 胶囊 open/repack/run 与 wheel 全量测试未重跑 | CAPSULE/WHEEL | 本轮只跑 4+4 文件 |
| 8 | 反代 `X-Forwarded-*`、IPv6 环回、限流未覆盖 | ACCESS | 策略无转发头处理 |
| 9 | U010/U135/U147 在基线表仍为 PARTIAL，未回填 | GRAPH/WHEEL/ACCESS | 基线 §9.2（本任务不改基线） |
| 10 | `docs/design/ACTION-CATALOG` 计数过时（335/380/29/8 vs 373/421/5 blocked） | ACTION | 代码 vs 文档 |
| 11 | 本机 `run` 只执行 local；远端提交面已实现（`RemoteOps.submit_capsule` 全链），UI 运行位置与 executor 协商未做 | CAPSULE | 见 `docs/design/CAPSULE-RUN-MODES-2026-12-11.md` §5 |

## 5. 验证方式

```bash
# 本批实际执行
python3 -m pytest tests/test_graph_binding.py tests/test_web_access.py tests/test_studio_api.py -q   # 36 passed
python3 -m pytest tests/test_capsule_build.py tests/test_capsule_identity.py tests/test_capsule_paths.py tests/test_action_parity.py -q  # 33 passed, 4 failed
python3 -m operon.action_registry --check
# 单份补丁的复现命令见各文件末节
```

## 6. 阅读顺序建议

1. 先读基线 `PATCH-ASSET-PLAN-2026-12-11.md` 的 §9（U 清单）与 §10（验证）；
2. 再读 GRAPH → LIBRARY-WHEEL → CAPSULE（数据与身份三层）；
3. 然后 UI → ACTION-CATALOG → ACCESS（交互与适配器）；
4. TREE 单独读，它明确"未落地"，不要把它当作已完成能力；
5. 最后用本索引 §4 确认哪些结论有代码支撑、哪些只是设计目标。
