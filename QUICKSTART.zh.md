# 快速开始（1.0.0）

本页是从零到"跑通一条链路"的最短路径；完整分步走查与预期输出见
[试用指南](docs/user/TRIAL-GUIDE-1.0.0.md)，命令全集见
[命令目录](docs/design/COMMAND-CATALOG.md)。

## 1. 拿到构建

已有 `.release/` 产物时，安装根产品：

```bat
python scripts\install_server.py install --source .release\operon-1.0.0-128.zip --install-root D:\\Operon
D:\\Operon\\bin\\operon.cmd version --json
```

`version --json` 会输出产品名、build 号、18 个协议（全部 `…/1`）和数据 schema
`data/1`。从源码运行时，以下命令里的 `operon` 换成
`python -m operon.root_cli --root <数据目录>`。

## 2. 引导与登录

```bat
:: 首次引导：一次性 token 由安装器生成，默认在 <数据目录>\root\bootstrap-token
operon account bootstrap --user admin --token-file <数据目录>\root\bootstrap-token
operon login --user admin
operon auth profile --json          :: 角色应为 owner
```

引导成功后 token 立即作废，不再有默认口令；忘记密码只能靠引导时保存的
恢复秘密（`account recover --set`）。

## 3. 建账号与一次性票据

```bat
operon account create bob --role agent
operon elevated issue --purpose account.create --password-stdin   :: 读密码后输出 ele1_…
operon account create carol --role agent --ticket ele1_…
```

危险命令（建/删/停用账号、槽与库的安装卸载、根更新等）都要一张绑定单条命令的
票据，10 分钟内一次性使用；重放会被拒绝并写进回执。

## 4. 槽、图与胶囊

```bat
operon slot-build build --source <槽源码目录> --out <产物目录>
operon slot-installer install --file <产物目录>\<name>-<version>.opslot
operon slot-installer list
operon graph save --id demo --file <图JSON>
operon capsule build --graph demo
```

槽是独立安装产品，胶囊只声明对槽/库的要求；`capsule build --graph demo` 会把图
冻结成内容寻址的 `cap1_<sha256>`（空图产出 0 步胶囊，只作冒烟）。

## 5. 邮箱、回执与审计

```bat
operon mailbox put --module version --file <档案.JSON>
operon mailbox ls
operon receipt ls
operon receipt show <rcp1_…>
operon root audit --limit 5 --verify
```

每次变更都产生一条 `receipt/1` 回执，回执构成链，`root audit --verify` 校验链
完整；被拒绝的命令同样留痕（`denied`）。

## 6. 远程与 MCP

```bat
operon remote add lab --host 10.0.0.5 --port 8443 --fingerprint <对端 root_id>
operon remote login lab --password-stdin
operon mcp-token issue --account bob --scope "run:*" --expires-in 7d
```

MCP token 由人签发、可撤销、默认 7 天；MCP 调用走同一命令目录与同一门禁。

## 已知边界

- 桌面壳（Tauri）、Studio 与根进程的联调、中文界面文案尚未接线；
- 旧版 CLI/MCP 代码（C1.6）与旧测试仍在仓库中，发行口径以聚焦套件与
  `scripts/e2e_0_0_0.py` 为准；
- 根产品在 Windows 用 `bin\operon.cmd`，POSIX 包装脚本需要 `python3` 在 PATH 上。
