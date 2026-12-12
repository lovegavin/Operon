# S2 服务器根 CLI 证据

- 日期：2026-12-12；主机 `master`（172.22.148.93），根目录 `/public/home/lihj/Operon600/root`。
- 连接方式：本地 WSL → iOA WFP 代理（`nc -X connect -x 127.0.0.1:12639`）→ SSH；服务器侧直接 `ssh localhost` 登录，无 `--host`。
- 命令与结果（完整日志 `S2-server-cli.log`）：
  - `root status`：`mode=loopback`、`module_count=9`、`pending_modules=0`、`mailbox_pending=0`、`version=6.0.0`。
  - `profile`：会话为安装演练遗留的登录态，返回管理员账号（`role=admin`、`session_path=root/data/root/session.json`、`expires_at` 当日 19:28 UTC）。
  - `account list`：仅 `admin`（active）。
- 说明：本证据只覆盖 CLI 的只读面；S2 的登录/改密、模块邮箱操作、UI、MCP 仍待补测。
