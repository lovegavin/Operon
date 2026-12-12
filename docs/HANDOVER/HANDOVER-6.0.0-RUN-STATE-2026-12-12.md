# Operon 6.0.0 — 运行态交接（2026-12-12 04:15）

## 已完成并有证据
- 单元：216 项根/模块/文档测试通过（root_cli、root_loop、root_modules、accounts、mailbox、module_cli、module_mcp、root_remote、root_grants、capsule_service、tree_registry、ui_auth）。
- 本机根 `/mnt/d/OperonVerify/e2e600root`：bootstrap → login → 图保存 → 整库 wheel 安装 → 最小槽安装（tf-6cab3fa45e8cdaa91beb5f872d9f1bca）→ 胶囊构建 `sbx1_215ab8a0…f8740`。
- `run` 计划 execute=false 走邮箱 → root_loop → receipt `ok`，run_id `run-20261211T200327Z-0a846619`。
- Windows 安装器：`D:\OperonBuild\Setup600c.exe`（312 MB）安装到 `D:\OperonVerify\app600c`，版本 6.0.0；`operon version` 正常。
- 服务器：`/public/home/lihj/Operon600` 根已装、登录通；remote add/connect 曾成功（root_id `root:c06b52…`），SSH 回环已通。

## 未完成（阻塞后续 25 步验收）
1. 槽 runner：`run` 的 execute=true 需要槽自带应用引擎 runner；当前最小槽无运行时入口，`execute=true` 返回 capsule_run_failed。需实现“槽进程执行胶囊计划”的 runner，再补真实运行证据。
2. 三接口实机：CLI 25 步、UI 25 步、MCP 25 步均未系统执行；UI 登录与页面路径未做 E2E。
3. 安装器重打：app600c 仍是旧代码；需把本轮修复（login fallback、module CLI、MCP 聚合、UI auth、root fallback）打进 Setup 并复装。
4. 服务器同步与 25 步：服务器源码多轮补丁需同步；尚未跑验收。
5. 发行物：README 三产品版本与 manifest 已定义，但 Windows/macOS/Linux 产物未统一构建；协议冻结仍需 owner 签署（5 处漂移）。

## 禁止项
- 不写 C:；不 push。
