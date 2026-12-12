# S1 本地根初始化与账号（CLI 演练证据）

- 日期：2026-12-12（Asia/Shanghai）；环境：WSL Ubuntu-24.04，Python 3.12。
- 运行根：`/home/gavin/e2e-root`（开发根，不是安装器安装的 Windows 根；安装器 UI 路径仍待 S1 补测）。
- 步骤与结果（完整日志 `S1-local-cli.log`）：
  1. `python3 -m operon.root_cli --root /home/gavin/e2e-root --json account bootstrap --user admin`
     → `password_delivery: stderr`，一次性密码只打印一次：`one-time password for admin: <pw>`；随后用该密码 `login --password-stdin` 成功：`logged_in: true, role: admin`。
  2. `profile` → 显示 `session_path=data/root/session.json`、`role: admin`、`status: active`。
  3. `logout` 后用保底密码 `[legacy fallback password]` 登录管理员 → `logged_in: true`，说明保底密码对管理员生效。
  4. `account list` → 仅 `admin`（active）；错误密码登录 → `invalid_credentials`，`attempts: 1, retry_after: 1`。
- 口径：本证据只覆盖 CLI；S1 的 UI、MCP 与“安装器生成随机管理员密码”仍待用安装后的 Windows 根复跑。
