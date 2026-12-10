# 08 应用与算子库解耦（设计 + 已落地代码）

目标：应用可独立升级、库可独立替换；UI 体验不变；应用侧 SHA 只覆盖应用；
库不一致时允许连接与编辑，但拒绝 validate / prepare / run，并列出差异。

## 1. 三层身份

| 层 | 计算函数 | 材料 | 用途 |
| --- | --- | --- | --- |
| 应用 build | `operon/build_identity.py:build_identity` | `operon/`、`operon_sdk/`、`src/`、根配置与启动脚本的 tar 摘要 | 桌面/服务器版本是否一致 |
| 库 revision | `build_identity.py:library_identity` | 已安装库的 `builtin_packages.json` 声明集合（包名、版本、算子 `code_sha`/`declaration_sha`） | 库是否需要同步 |
| 算子 digest | 目标：`operon/operators/registry.py`（待落地） | 单个算子的代码 + 声明 + 参数 schema + 文档 + 依赖 | run 前逐算子校验 |

关键点：

- `compose_identity()` 的 `build_id` 材料 **只有 application**（`build_identity.py:175-205`）。
  库或环境变化不再改变 `build_id`；库有自己的 `library.id`。
- `source_archive(root, include_library=...)`（`operon/remote/provision.py:61`）用显式
  allowlist 组 tar；`include_library=False` 时剔除所有 `library/**`。
- `matches()` 只比 `build_id + application.source_sha256`；新增
  `library_matches()` 单独比 `bundle_sha256 / descriptor_count / operators_digest`。

## 2. 安装：默认 app-only

- `provision(..., include_library=False)`（`provision.py:493`）默认不打包 `library/`；
  只有显式要求或测试树才带库。
- `operon/remote/install_linux.py` 新增 `--app-only`：跳过 bundle/seed 安装，
  不再因“远端库与桌面不同”而 raise；ready 收据写入 `compose_identity(app, {})`。
- 服务器上已安装的库保存在 workspace 的 `.studio` 插件状态里，**不会**因为
  app-only 重装而被删除；库由下面的同步接口单独管理。
- `src/web/remote_service.py` 的 profile 构建不再把守护进程塞进 `srun`
  （`device['srun']` 已移除），避免连接建立/断开时带走作业。

## 3. 连接门与运行门

- 连接只要求应用一致：`remote_service.py:425` 附近
  `library_sync_required = not same_library`、`replacement_required = not build.matches`。
  应用不一致 → 必须重装；库不一致 → 提示同步，但连接保持。
- 运行前 `RemoteManager.prepare()`（`remote_service.py:735-752`）：
  `replacement_required` → `library_replacement_required`；
  `library_sync_required` → `library_sync_required`，错误里带差异摘要。
- 远端 `/api/remote/{key}/library/{check,plan,status,install,sync}` 已存在
  （`src/web/remote_api.py:62-80`）；`sync` 需要 handshake capability
  `library_sync_v1`，会按本地清单补齐缺失、删除多余并回报进度。

## 4. 逐算子哈希（保持 manifest 与 runtime 同源于一个 scope）

- `library/seed/pyproject.toml` 的 `[tool.operon.hash] scope = "implementation"`
  选择“按实现作用域”哈希；默认仍是旧的 `library` 整树行为。
- `operon_sdk/declarations.py:code_files(entry, root)`：builtin 算子只取
  自身 `.py` + 同目录 `_*.py` + `_*/**/*.py`；`operon/registry.py` 读配置决定 scope；
  构建与运行时必须使用同一 scope，否则仍会 `Implementation code hash mismatch`。
- `library_identity.operators_digest` 由每个 descriptor 的
  `sha256(kind,id,declaration_sha,code_sha)` 汇总，是库 revision 的算子级材料。
- 教训：改过 `operon/**` / `operon_sdk/**` 后必须清 `__pycache__`（或
  `PYTHONDONTWRITEBYTECODE=1`），否则旧 pyc 会让“整树哈希”伪装成 per-op 哈希。

## 5. 待落地（下一阶段）

1. `operon/operators/registry.py`：算子注册表持久化 `{id, digest, source_library}`；
   安装冲突返回 `409 operator_conflict`，支持 `force` 的备份/回滚。
2. run 前 preflight：图节点的 `(id, digest)` 与本地注册表、远端 `library_manifest`
   逐项比对，失败返回 `409 operator_identity_mismatch`（含 node/expected/actual/target）。
3. 卸载按引用计数只删本库独占算子；库安装与卸载都要写审计日志。
4. UI：库同步入口沿用现有对话框，只补“差异清单 + 一键同步”。

## 6. 回归清单

- 改库文件 → 应用 `build_id` 不变、`library_revision` 变。
- 改应用代码 → `build_id` 变、库 revision 不变。
- app-only 安装后：连接成功、库仍可用；库不一致时 validate/run 报
  `library_sync_required` 且带差异。
- `GET /api/routes/invalid` 为空；坏路线文件被跳过而非拖垮服务。
- 迁移/重装后远端 `operon-ready.json` 的 `build_id` 与桌面一致。
