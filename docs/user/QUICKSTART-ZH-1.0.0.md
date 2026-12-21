# Operon 1.0.0 试用快速手册（Windows 中文版）

> 完整英文手册：`<安装目录>\docs\user\TRIAL-GUIDE-1.0.0.md`。
> 本手册对应安装包 build 63 及以后；build 63 起安装器会直接创建管理员账号并安装桌面程序。

> **Linux（build 76 起；build 77 起兼容 glibc 2.17）**：`operon-1.0.0-<build>-linux-x86_64.tar.gz` 同样自带 CPython 3.12、Studio 和文档（build 77 的 runtime 已在 CentOS 7.5 验证）。解压后执行 `operon-<build>/install.sh <安装目录>`，无需系统预装 Python；终端会询问管理员账号和密码。根目录布局与 Windows 一致（`bin/`、`python/`、`releases/`、`studio/`、`docs/`、`data/`），入口是 `bin/operon`（不是 `.cmd`），卸载用 `<安装目录>/uninstall.sh`。build 76 起 Windows 根目录只带 `.cmd` 入口、不再带 `.sh`，Linux 包只带 `.sh`、不再带 `.cmd`。

## 1. 安装（约 1 分钟）

1. 双击 `operon-1.0.0-<build>-windows-x64-setup.exe`。
2. 若提示“Windows 已保护你的电脑”：点 **更多信息** → **仍要运行**（安装包暂无代码签名）。
3. 弹出 UAC 授权框：点 **是**（安装器需要管理员权限写入安装目录）。
4. 安装目录建议用 **纯英文、无空格** 的路径，例如 `D:\Operon`（默认 `C:\Operon`）。
5. 点 **安装**，等进度条走完。
6. 安装成功后会自动出现 **管理员账号设置**：
   - 管理员 id 默认 `admin`（可改成别的）；
   - 输入两次你自己的登录密码（至少 8 位，长期有效，不会被强制修改）；
   - 点 **创建账号并完成**。
7. 完成后桌面会出现 **Operon Studio** 快捷方式，双击即可打开桌面窗口。

安装器自带 Python 3.12，**不需要**系统预装 Python。完成后目录里有：

```
D:\Operon\
  Operon Studio.exe          桌面应用（双击直接打开 Studio）
  Operon 卸载.exe            卸载（保留数据，双击即可）
  bin\operon.cmd             命令行入口（不在 PATH 上，必须写全路径）
  docs\user\                 手册
  data\                      运行数据（含 accounts\accounts.json）
  python\                    内置 Python 运行时
  releases\<build>\          当前版本
```

> 桌面快捷方式指向 `Operon Studio.exe`；如果手动删除了快捷方式，直接双击安装目录里的 exe 也一样。

## 2. 账号与密码

账号和密码就是你在安装时设置的那一组，**不会生成一次性密码，也不会自动删除或强制修改**。

- 正常登录：打开 Studio，输入管理员 id 和密码。
- 修改密码（需要旧密码）：

  ```bat
  cd /d D:\Operon
  bin\operon.cmd account password --user admin
  ```

- 忘记密码：用安装时没提供恢复码的话，需要在同一台机器上以数据目录管理员身份重置：

  ```bat
  bin\operon.cmd account reset --user admin
  ```

  该命令会打印新的随机密码；也可以先 `account recover-token` 再用恢复码走 `account recover`。

- 重新安装 / 升级到同一目录：安装器检测到已有管理员账号时会跳过账号设置，不会覆盖你的密码。

## 3. 启动 Studio

**方式一（推荐）**：双击桌面“Operon Studio”快捷方式，或安装目录里的 `Operon Studio.exe`。
程序会自己启动本地服务并显示窗口；关闭窗口即停止服务。

**方式二（命令行 + 浏览器）**：

```bat
cd /d D:\Operon
bin\operon.cmd host serve --open
```

浏览器会打开 `http://127.0.0.1:8765`，用 §2 的账号登录。想换端口：

```bat
bin\operon.cmd host serve --port 8790 --open
```

- 关闭那个命令行窗口即停止服务；窗口里的日志就是排错的第一手信息。
- 当前构建没有做单实例复用：重复双击 `Operon Studio.exe` 可能因端口占用而打不开新窗口，关掉旧窗口再开即可。

## 4. 第一次进来会看到什么

- **Agents**：可以直接和助手对话。
- **Canvas / Graphs**：拖节点、连线、保存流程。
- **Operators 为空或显示 readiness 缺项**：正常现象——算子库是独立产品，不随安装包分发（见 §5）。
- 数据在 `<安装目录>\data\`；升级和卸载默认都保留数据。

## 5. 安装种子算子库（Operators 非空的前提）

算子库需要一次性签名票据（这是安全设计，不是 bug）。在仓库侧构建 wheel 后安装：

```bat
:: 构建（只做一次，需要仓库环境）
library-build build --source library/seed --out library/dist

:: 安装到根
bin\operon.cmd library-installer install --file <wheel 路径> --ticket <TOKEN>
```

没有票据就先跳过：Studio 其余功能（Agents、图编辑、账户）都可正常试用。

数据库资产（AlphaFold 等，计划 20 条 / 456.6GB）默认不下载；算子执行时若缺文件会明确列出缺哪个。

## 6. 停止 / 卸载 / 升级

| 操作 | 做法 |
|---|---|
| 停止 | 关闭 Studio 窗口（或命令行窗口） |
| 卸载（保留数据） | 双击安装目录里的 `Operon 卸载.exe` |
| 卸载并删数据 | 在命令后加 `--purge-data` |
| 升级 | 运行新 build 的 setup，选择同一安装目录；账号与数据保留 |

## 7. 常见问题

| 现象 | 处理 |
|---|---|
| 双击 exe 无反应或报错 | 右键 →“以管理员身份运行”；安装日志在 `%TEMP%\operon-setup.log` |
| SmartScreen 拦截 | 更多信息 → 仍要运行（无签名，属预期） |
| 安装后没弹出账号设置 | 说明检测到该目录已有管理员账号（升级/重装），直接用原密码登录；或安装失败，看日志 |
| 打不开 127.0.0.1:8765 | 确认 `Operon Studio.exe` 或命令行窗口仍在、无报错；换端口 `--port 8790` |
| 提示“找不到 operon 命令” | 用完整路径 `D:\Operon\bin\operon.cmd`，它不在 PATH 上 |
| 杀毒软件报警 | 安装器要释放内置 Python 运行时，属误报，可加白名单 |
