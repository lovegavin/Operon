# 补丁：资产安装清单（D50 / M1c）

状态：实现完成，待实机复验（库级并集）与审计。分支 `release/candidate`，不 push。
2026-12-11 基线更新：算术子集进入 protocol 4.0 / library 3.0.0，1079 个算子的
`<op>.asset-plan.json` 已纳入种子库并由 registry/构建强制；构建时生成的
`library/seed/asset-plan.json` 并集计划沿用本补丁的 `asset-plan/1` 格式（`entries` 展平 + `operators` 归属表）。
关联：主设计 `docs/OPERON_TECH_REPORT.md` §2.9.4–§2.9.5.1、§27（D50）、§5.3 缺口 6；
审计报告 `docs/audits/AUDIT-ASSET-PLAN-2026-12-11.md`。

## 1. 目标

库 owner 在目标机提前下载、校验、解包资产，运行期只读；下载地址只信已签名
`asset-manifest/1`，计划文件是本地内容寻址的记录，不是信任根。

## 2. 决策（D50 增补）

- 计划由已签名清单 + `environment-lock/1` 或 capsule 派生，只记
  `id/version/kind/platform/sha256/size/unpack/requires`，**不存 urls**。
- `plan_id = sha256(JCS(plan minus plan_id))`；落盘 `plans/<plan_id>.json`（0444，原子写，同 id 幂等，
  `flock` 保护发布/删除）。
- `prepare` 逐条校验 store 内容；回退按长度排序：`plan_missing` < `plan_entry_mismatch` <
  `plan_stale` < `plan_ready`（stale 依 `manifest.key_id`/`seq` 与 `published_at`）。
- **每个算子四件套**：`<op>.py`、`<op>.<Class>.md`、`<op>.<Class>.parameters.json`、
  `<op>.asset-plan.json`；缺计划不允许出库。
- **库构建即并集**：`verify_operator_plans` 不过则构建失败（`asset_plan_incomplete`）；同名 id
  声明冲突构建立即失败（`asset_plan_conflict`）。
- 写命令必须显式给 `--store`（`installation.json.assets_root` 记录/读取器未落地，见 §6）。

## 3. 实现位置

| 文件 | 内容 |
| --- | --- |
| `operon/assets/plan.py` | schema 校验、`build_plan_from_lock`、`build_plan_from_capsule`、`finalize_plan`、`publish_plan`、`load_plan`、`prepare_plan`、`check_legacy_catalog`、`library_operator_plans`、`build_library_plan`、`write_library_plan`、`operator_plan_path`、`scaffold_operator_plan`、`sync_operator_plans`、`verify_operator_plans` |
| `operon/assets/__init__.py` | 公开导出 |
| `operon/cli.py` | `assets plan build/publish/import/list/show/remove/prepare/verify-catalog/sync/union`；`prepare --lock/--from-capsule/--store/--check`；`--platform` 缺省取宿主平台（Windows `win-x64`） |
| `scripts/build_builtin_packages.py` | `refresh()`/`--library-version` 前置 `verify_operator_plans` + `write_library_plan` |
| `library/seed/<op>.asset-plan.json` | 算子声明骨架（`source.type=operator`，带 environment 块） |
| `library/seed/asset-plan.json` | 库级并集（`source.type=library`）：`operators`、`environments`、去重后 `entries` |
| `tests/test_assets_plan.py`、`tests/test_assets_plan_cli.py` | 计划语义与 CLI 契约 |

## 4. 验证

- 本地：`pytest tests/test_assets_plan*.py` 全部通过；`build_operator_docs --check` 无错误。
- 实机（Windows，源码在 `D:\OperonAssetCheck\src-copy`，运行目录 `D:\OperonAssetCheck`）：见
  `evidence-3.log`、`evidence-4.log` 与 `SHA256SUMS.txt`；覆盖 build/publish/import/list/show/
  remove/prepare（空库判空退出码 3）、verify-catalog、URL 篡改拒签、旧 seq 拒签。
- 库级并集实机复验：`sync`/`union` 新增后需重跑（见 §5）。

## 5. 审计修正

- `undigested=0` 不再被解读为“全部资产已核对”：缺清单条目直接跳过，报告改为“清单外/缺失”计数。
- `manifest-old.json` 必须用旧 key 签名才能触发 `plan_stale`；日志补该样本。
- 文档 §5.1 明示 `assets install` 与资源清单发布流水线尚未落地。
- 并集实现后需复核：缺计划/冲突确实让构建失败、并集可被 `prepare` 消费、UI 只读一个文件。

## 6. 未落地（后续版本）

`installation.json.assets_root` 读取器、`store.json` 认库、`floor.json` 持久化、远端
`assets plan import`/`remote assets plan publish`（M5/6.1.0）、资产下载安装器
（`assets install`，当前只做本地校验与解包）。

- **作者声明可省校验值**：`sha256`/`size` 省略 = 只给地址，合并取已声明一方、下载不校验。
