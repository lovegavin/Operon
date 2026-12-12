# 补丁：安装树 verify 等（待合并）

- 状态：**已落地（2026-12-11 12:00 复核）**——`tree-flow` 已交付 `tree verify/install/remove`；本文件保留基线记录
- 依赖：`PATCH-ACTION-CATALOG-2026-12-11.md` 中 blocked 的 `tree install` / `tree removal` / `remote install-tree`；以及尚未合并的 `tree-flow` 工作
- 基线：`docs/patches/PATCH-ASSET-PLAN-2026-12-11.md`（HEAD `05ede99d5`，2026-12-11 10:45）
- 范围：基线之后未提交工作树（本主题无新增代码）

## 1. 动机

1. 安装树（tree）是"把某个版本的应用装进带固定根目录的树、可按树切换/退役/删除"的部署单位。基线之后计划补的是 **`operon tree verify`**：校验树的完整性（指纹、收据、依赖、端点），让运维在切换前能回答"这棵树还能不能用"。
2. 同时需要补齐 `install`/`remove` 的正式语义（当前只有 `forget --delete`），并让 HTTP/UI 能触发校验。
3. 截至本补丁落笔，这些能力**没有进入代码**；为避免文档假装完成，本文件按"待合并"记录证据与缺口。

## 2. 涉及文件（现状）

| 文件 | 类型 | 要点 |
| --- | --- | --- |
| `operon/tree_cli.py` | 既有 108 行 | `main()`（:78）：`prog="operon tree"`，子命令仅 `list` / `install` / `verify` / `remove` / `forget [--delete]`（`activate` / `retire` 已于 2026-12-11 18:00 删除，见文末复核记录） |
| `operon/tree_registry.py` | 既有 | `TreeRegistry`：`add`、`tree`、`trees`、`require`、`set_public_key`、`forget`、`publish`、`unpublish`、`endpoints`、`verify`、`remove`；`set_state` / `current_tree` / `point_current` / `_repoint_current` 已删除，记录里不再有 state/current 字段 |
| `src/web/studio_api.py` | 修改 | 树相关只有文件浏览：`:550` 子项、`:569` 单文件 |
| `frontend/src/StudioConsole.tsx` | 新增 | `TreesPage`（:287）：注册根、列树、懒加载文件 |
| `tests/test_tree_api.py` | 既有 | 基线前测试，本批未改 |
| `docs/design/REPORT-GAP-MATRIX-2026-12-11.md` | 既有 | R03 标 ✗：tree install/remove 未交付 |

## 3. 现状行为（可用的部分）

- `operon tree list`：列已注册树（指纹、名称、版本、端点、按版本分组区间），**没有**状态列。
- ~~`operon tree activate <tree>` / `retire <tree>`~~：**命令与 `tree.state` 动作均已删除**。树无状态、无激活、无 current；同一版本的多棵树平等并存、可同时运行。
- `operon tree forget <tree> [--delete]`：从注册表移除；`--delete` 同时删除磁盘内容（per-tree uninstall 的既有形态，来自基线前 commit `34ab4b56c` "per-tree uninstall, receipt integrity, wheel-only library surface"）。
- Studio 的 `TreesPage` 可注册固定根并浏览树内文件；**没有**"校验/安装/删除"按钮。
- 动作目录把 `tree install`、`tree removal`、`remote install-tree` 标为 blocked（`operon/action_registry.py:497/500/601`），调用返回结构化"未开放"。

## 4. 待合并内容（本补丁的目标，未实现）

1. `operon tree verify <tree>`（或 `--all`）：校验树指纹、收据完整性、版本目录、端点可达性与依赖锁；输出机器可读报告与退出码。
2. `operon tree install <artifact> --root <dir>`：从 wheel/胶囊安装并注册，替代手工 `add`。
3. `operon tree remove <tree> --confirm <tree_fp>`：与 `forget` 分离的显式删除语义（先停进程/租约，再删磁盘，再删注册）。任何树都可删；仍有存活进程/租约/未完成 run 时默认一句话拒绝，`--force` 才删并记警告；不要求 retired，也没有「删完重选 current」。
4. HTTP：`POST /api/studio/trees/{fingerprint}/verify` 等；UI 在 `TreesPage` 增加"校验"与结果面板。
5. 测试：`tests/test_tree_verify.py`（成功/损坏/缺收据/端点不可达四类）与 HTTP 冒烟。

以上均**无代码证据**：全仓库 `grep -rn "def verify" operon/tree_registry.py operon/tree_cli.py` 为空，`tree_cli.py` 的 argparse 子命令列表止于 `forget`。

## 5. 协议与兼容性影响

- 本主题未落地 → 无协议变化；`operon tree` 现有子命令保持不变，新增 `verify/install/remove` 属向后兼容的增量。
- 若 `tree-flow` 以新模块（如 `operon/tree_flow.py`）合并，需同步：动作目录（解除 3 条 blocked）、UI manifest、`docs/design/REPORT-GAP-MATRIX` R03 行、`docs/README.md` 运维页。
- 删除语义要和胶囊/库的删除保持一致（显式确认参数、先停进程/租约），否则会重演 R04 的"删除即丢数据"问题。

## 6. 测试证据

- 本主题**没有新增测试**；`tests/test_tree_api.py` 是基线前文件，本批未执行。
- 证据仅为代码事实：`operon/tree_cli.py:78-95` 的子命令清单、`operon/tree_registry.py` 的方法表、`action_registry.py` 的 blocked 标记、缺口矩阵 R03。
- 结论：**不能**声称"安装树 verify 已完成"。

## 7. 未完成项与缺口

1. `verify` / `install` / `remove` 三个命令全部缺失（R03）。
2. 无 HTTP 面、无 UI 入口（`TreesPage` 只有浏览）。
3. 无测试、无文档页。
4. 与 `remote install-tree`（R26）的接口未定义。
5. `forget --delete` 与未来 `remove --purge` 的语义重叠，需要在合并时统一。

## 8. 复现命令

```bash
python3 -m operon tree --help
python3 -m operon tree list
grep -n "add_parser" operon/tree_cli.py
grep -rn "tree install\|tree verify" operon/action_registry.py docs/design/REPORT-GAP-MATRIX-2026-12-11.md
```


## 复核记录（2026-12-11 12:00）

- `operon tree verify|install|remove` 已实现（`operon/tree_registry.py`、`operon/tree_cli.py`），`tests/test_tree_registry.py` 12 passed；深验 6.0.1-dev 扁平 payload：`tree_fp=tf-dad3ed9fb36fee83d836e8d27ddcc071`，`files_verified=29538`。
- 验收 payload 必须是树根扁平包：`installation.json` + `package-manifest.json` + 入口；带 `Operon Studio/` 前缀的 zip 安装会 `manifest_missing`（`operon/tree_registry.py:519-536`、`_verify_entry:592`）。
- 仍缺：当前 HEAD 的 6.0.2-dev payload 树安装与深验、`tree list --json`、UI 树校验入口。


## 复核记录（2026-12-11 14:10）

- **收据重写修复**：`tree_registry.install()` 以前只在树根没有 `installation.json` 时写收据，payload 若从另一棵树复制而来会带着旧 `payload_sha256`，`tree verify --deep` 因此报 `tree_integrity_failed`（`receipt` 项）。现改为 payload 安装后一律用归档摘要重写收据，并用 `test_payload_install_rewrites_stale_receipt` 覆盖。
- **payload 契约**：验收载荷只包含 flat 应用根、`Operon Studio.exe` 与 `package-manifest.json`；`installation.json` 由安装器生成，不随载荷分发。
- 6.0.3 实测：旧载荷 `tf-366d6f26…` deep verify 仅在 `receipt` 失败；按上述规则重打包后重装复验应全绿（复验结果见 `E2E-ACCEPTANCE-2026-12-11.md` §7.4）。


## 复核记录（2026-12-11 18:15）：树平等模型

用户纠正产品设计后，本主题的"状态机"部分整体作废，改为**树无状态、无激活、无 current**：

- **删除的接口**：`operon tree activate` / `operon tree retire`（argparse 不再接受，直接 `invalid choice`）；`POST /api/v1/trees/{tree_fp}/state`；动作 `tree.state`；注册表方法 `set_state` / `current_tree` / `point_current` / `_repoint_current` 与 `TREE_STATES`；`trees.json` 的 `state` / `current` 字段（旧文件读到即忽略，不迁移、不报错）。
- **保留 / 新增**：`list`（无状态列，多树同版本各自一行）、`install`、`verify`、`remove --confirm <tree_fp> [--force]`、`forget [--delete]`。任意已安装树都能被列出、校验、运行、删除；同版本两棵树同时存在且可同时运行。
- **运行绑定**：`operon run … [--tree <tree_fp>]`；只装一棵可省，装了多棵而未指定报 `tree_required` 并列出可用树；run/heartbeat/回执记录显式带 `tree_fp`。HTTP 运行接口同规则（body `tree_fp`）。
- **运行时隔离**：进程登记 `run/processes/<tree_fp>.json`、租约 `run/trees/<tree_fp>.lock` 按树分开；网关唯一（`pool/`、`pool/gateway.json`），网关内部执行者/租约/工作目录/准入记录按 `(tree_fp, run_id)` 区分。树之间不互连，也不支持绕过网关直连树进程。
- **派发选树**：`target=self` 时网关按能力（槽 ABI、环境/资产就绪）从本根树中选一棵并把 `tree_fp` 写进回执与作业记录；显式 `--tree` 优先。
- **验证**：`tests/test_tree_equality.py`（同版本两树并存、两棵都 verify、运行时目录不同、无 `--tree` 报 `tree_required`、`--tree` 写入 run 记录、在用树被拒与 `--force`）、`tests/test_tree_dispatch.py`（同根 A 无 v2 槽、B 有 v2 槽，自派发选中 B）、重写的 `test_tree_registry/lifecycle/cli/api/versions` 共 80 passed（含 gateway/lease/history/processes 相关文件）。
