# Operon CLI 教程

**适合谁读**：要在终端里复现、批处理、写脚本或接 CI 的人；以及 agent 在 MCP 不可用时想用命令行顶上的场景。

**读完能做什么**：知道 `operon` 的 33 个子命令各自管什么、关键参数是什么、输出长什么样；能串起「查算子→验图→提交→轮询→取产物」；遇到 `unknown_job`、作业列表卡住、路径不对时知道怎么定位。

## 1. 三种调用方式（结果会不一样）

```bash
# ① 安装版启动器（推荐）：内部是 python -I -m operon，工作区=安装版 workspace
"D:/Operon Studio/Operon/bin/operon.cmd" environment status

# ② 直接用安装版解释器（等价，便于写进脚本）
"D:/Operon Studio/Operon/current/runtime/python/python.exe" -m operon environment status

# ③ 在源码仓库根直接跑源码（会解析到 ~/.operon/studio 这个 profile）
cd <repo> && python -m operon environment status
```

差别只有一个但很关键：`-I` 会把当前目录排除出 `sys.path`，于是用的是安装目录里的包；不加 `-I` 且当前目录有 `operon/` 包时，用的是源码包。两者 `--version` 可能都是 `Operon 5.12.11`，但 **workspace 不同**：

| 方式 | workspace |
| --- | --- |
| ① / ② | `D:/Operon Studio/Operon/workspace` |
| ③（仓库根） | `C:/Users/<你>/.operon/studio/workspace` |

**注意**：这篇文章里的示例默认走 ①/②。如果你在仓库里跑 ③，作业和产物都会落在另一个目录，`jobs get` 很可能报 `unknown_job`。

## 2. 全局选项

```text
operon [-h] [--version] [--profile-dir PROFILE_DIR] [--workspace WORKSPACE]
       [--data-dir DATA_DIR] [--instance INSTANCE] [--session SESSION]
       [--json] [--compact] {help,guide,bootstrap,…}
```

| 选项 | 作用 |
| --- | --- |
| `--workspace DIR` | 显式指定工作区；`data_dir` 默认 `<DIR>/.studio` |
| `--data-dir DIR` | 工作区内的数据目录，必须是 `--workspace` 的子路径 |
| `--profile-dir DIR` | 换共享 profile（等价 `OPERON_STUDIO_HOME`），不能与 `--workspace` 同用 |
| `--instance ID` | 指定服务实例（多窗口/多服务时） |
| `--session ID` | 指定画布会话 |
| `--json` | 默认行为：stdout 输出 JSON |
| `--compact` | 不缩进，便于管道处理 |

输出约定：**结果 JSON 走 stdout，诊断信息走 stderr**。错误以 `{"error": {"code", "message", "details"}}` 返回，脚本里要检查这个字段。

## 3. 命令速查

| 子命令 | 一句话 | 动作 |
| --- | --- | --- |
| `help` / `guide` | 读内置引导 | `help [topic] [--if-sha256]` |
| `bootstrap` | 打印 MCP 引导原文（Markdown） | — |
| `capabilities` | 能力与协议版本 | — |
| `schema` | 打印数据模型 JSON Schema | `operator/package/graph/workspace/workflow` |
| `serve` | 只跑 HTTP API，不开桌面窗口 | `--port` |
| `service` | 管理本地服务实例 | `start/status/stop` |
| `mcp` | 跑 MCP stdio 服务端 | `--allow-run/--read-only/--allow-plugins` |
| `pool` | 多工作区资源池 | `serve/status/stop/submit/cancel/stop-workspace` |
| `engine` | 引擎状态与事件 | `status/events` |
| `sessions` | 列出画布窗口 | `list` |
| `context` | 读选区/文档上下文 | `get --scope` |
| `graph` | 读/改服务端画布 | `get/validate/open/apply/undo/redo/diff` |
| `events` | 画布变更事件 | `watch/get` |
| `canvas` | 画布计划（编译/执行/导出） | `prepare/status/cancel/execute/history/outcome` |
| `operators` | 算子目录 | `list/search/describe` |
| `workflow` | 保存的路线 | `init/lint/format/list/get/save/prepare/prepare-environment/validate/export` |
| `run` | 提交一次运行 | `[file] --workflow --wait` |
| `jobs` | 作业 | `list/get/cancel/logs/wait/parameters` |
| `artifacts` | 产物 | `list/get/preview/copy/report/figure/viewers/open/prepare-viewer` |
| `viewers` | 结果查看器 | `list/configure/default` |
| `environment` | 隔离环境与依赖 | `status/check/prepare/list/install/cancel/dependency/log/retry/repair` |
| `resources` | 大资源（权重/数据库） | `list/download/link/unlink/cancel/log/limits` |
| `script` | 脚本算子 | `inspect/parameters/extract/package` |
| `plugin` | 插件包开发与安装 | `init/check/test/build/export-library/install/list/…` |
| `library` | 算子库分支 | `install/list/remove` |
| `routes` | 路线集合 | `import` |
| `servers` | 远程服务器 | `list/save/connect/trust/install/setup` |
| `storage` | 存储根浏览 | `browse/stat/preview/status/roots/close` |
| `browse` | 列目录，帮 agent 选路径 | `--path --no-files` |
| `plan` | 冻结执行计划 | `compile/submit/details/cancel/export/…` |
| `migrate` | 旧格式迁移 | `[path] --apply` |
| `registry` | 静态注册表 | `discover/check/build/formats` |

## 4. 入口与自检

### help / guide

`help` 与 `guide` 是同一个命令（usage 完全相同）。默认 topic 是 `start`；可用 topic：`start`、`operators`、`canvas`、`workflow`、`jobs`、`results`、`api`、`bootstrap`。

```bash
operon help jobs
```

```json
{
  "topic": "jobs",
  "title": "Monitor and recover jobs",
  "version": "5.12.11",
  "sha256": "f3044597…",
  "content": "# Wait and recover without repeated model turns\n…"
}
```

`--if-sha256 <hash>` 命中时省略 `content`，适合反复轮询同一 topic 省 token。

### bootstrap

不打 JSON，直接输出 Markdown 原文（工具清单 + 图契约 + 交付契约 + 判定口径 + 已知坑）：

```bash
operon bootstrap | head -20
```

**注意**：这是唯一「输出不是 JSON」的只读命令之一，管道里不要按 JSON 解析。

### capabilities

```bash
operon capabilities
```

```json
{ "api_version": 1, "operator_protocol": 3, "headless": true,
  "capabilities": ["workflows", "tasks", "artifacts", "operator-docs",
                   "canvas-sessions", "agent-guides", "result-viewers",
                   "plan-compile", "plan-submit", "storage-browse", "…"] }
```

选客户端功能、写兼容分支前先看这份列表。

### schema

```bash
operon schema graph      # 图模型
operon schema workspace  # 工作区模型
```

输出标准 JSON Schema（`$defs` + `properties`），用它校验自己拼的 JSON。

### migrate / registry

```bash
operon migrate my-batch/ --apply        # 备份后写入
operon registry check                  # 只检查
operon registry build --scope all      # 重建静态注册表
```

`migrate` 不带 `--apply` 是预演；`registry` 的 `--scope` 取 `all`、`packages`、`routes`。这两个命令属于维护动作，写算子库/迁移旧任务时才用。

## 5. 服务与上下文

### serve

```bash
operon serve --port 8765     # --port 0 表示自动选空闲端口
```

不开桌面窗口，只起 HTTP API。适合远程机器或容器里跑后端。

### service

```bash
operon service status
operon service start
operon service stop
```

`status` 实测输出：

```json
{ "instances": [ { "protocol_version": 1, "instance_id": "13154100…",
    "url": "http://127.0.0.1:56114", "pid": 40740, "headless": true,
    "api_version": 1 } ] }
```

`[]` 表示没有实例在跑。

### sessions / context

```bash
operon sessions            # 等价 operon sessions list；没开画布时返回 []
operon context --scope selection
operon context --scope document
```

`context` 返回当前选区、邻接节点、参数与接口契约；回答「画布上现在选了什么」只信它。

### graph / events / canvas

```bash
operon graph get --document <doc-id>
operon graph validate graph.json
operon graph apply patch.json --document <doc-id> --expected-revision 12 --request-id p1
operon graph undo --document <doc-id> --expected-revision 13
operon graph diff --document <doc-id> --transaction-id <tx> --limit 20
operon events watch --after 0 --limit 20
operon canvas history
```

`graph apply` 是**一个事务、一条 undo**；`--expected-revision` 不匹配会拒绝，重读画布再来。`graph diff` 的 `--limit` 是字段数（1–50）。

## 6. 算子

```bash
operon operators list --kind operator --limit 20
operon operators search --query pca --limit 3
operon operators describe pca --view schema
operon operators describe pca --view docs --section "*"
```

`search` 实测输出：

```json
{ "items": [ { "id": "pca", "kind": "operator", "title": "PCA",
  "category": "统计分析", "documentation_status": "authored",
  "summary": "Summarize variation in a two-dimensional numeric matrix…",
  "summary_truncated": true } ] }
```

`describe` 的 `view` 取 `brief`（默认在 search 里）/`schema`（默认在 describe 里）/`docs`/`full`；`--section "*"` 拉完整 Markdown。**参数名只信 `describe` 的 schema**，别按文档猜。

## 7. 工作流

```bash
operon workflow list --view brief
operon workflow init demo --template csv-pca
operon workflow lint route.json
operon workflow validate route.json
operon workflow prepare route.json --require-files
operon workflow prepare-environment route.json     # 唯一会装依赖的
operon workflow save route.json --id route_demo --expected-version 3
operon workflow export route_demo --format bundle --output demo.operon.zip
```

`workflow list` 每项：

```json
{ "id": "route_0e80bf7f4616", "version": 1,
  "name": "T01 probe2 rfd1->mpnn8->export",
  "updated_at": "2026-11-28T03:28:41.845401+00:00",
  "registered_version": null, "node_count": 5,
  "inputs": ["target"], "outputs": ["export fasta", "export csv"] }
```

`--format` 取 `bundle`（zip）/`yaml`/`portable`。`prepare` 与 `validate` 永不安装依赖，只有 `prepare-environment` 会——这是刻意的权限分界。

## 8. 提交与观测

### run

```bash
operon run routes/demo.json --wait --timeout 600
operon run --workflow route_demo --expected-version 3 --progress
operon run demo.operon.zip --brief
```

`--wait` 等到终态；`--progress` 把状态变化打到 stderr，stdout 仍是 JSON；`--timeout 0` 表示一直等到终态。

### jobs

```bash
operon jobs list --limit 20
operon jobs get exec-… --view brief
operon jobs logs exec-… --limit 4096
operon jobs wait exec-… --timeout 600
operon jobs parameters exec-…
operon jobs cancel exec-…
```

**注意**：`jobs list` 在大型 workspace 上可能非常慢（实测超过 120 秒未返回）。已知 job id 时优先 `jobs get`；在 agent 侧用 `operon_jobs_many([...])`，不要无参列全部。

`jobs parameters` 给出提交时的精确参数与插件锁，复盘失败时先看它。

## 9. 产物

```bash
operon artifacts list exec-…
operon artifacts preview exec-… <artifact-id>
operon artifacts get exec-… <artifact-id> --output out/
operon artifacts copy exec-… <artifact-id> --output ./copy
operon artifacts report exec-… 0
operon artifacts figure exec-… 0 --format png --figure-id fig1
operon artifacts open exec-… <artifact-id> --role table
```

**注意**：`artifacts` 的第一个位置参数是 **job**，第二个才是 artifact id；`list` 只需要 job。

查看器：

```bash
operon viewers list
operon viewers configure vscode --executable "C:/…/Code.exe"
operon viewers default .csv --viewer excel
```

## 10. 环境与资源

```bash
operon environment status
operon environment list
operon environment check route.json
operon environment prepare --require-files
operon environment log <env-name> --limit 200
operon environment dependency <env-name> --kind pip_pypi --requirement "numpy==2.1"
operon environment retry <env-name>
```

`environment status` 是确认 workspace 的最快方式：

```json
{ "version": "5.12.11", "workspace": "D:\\Operon Studio\\Operon\\workspace",
  "data_dir": "D:\\Operon Studio\\Operon\\workspace\\.studio",
  "python": "D:\\Operon Studio\\Operon\\current\\runtime\\python\\python.exe",
  "system": "Windows", "dependency_policy": "explicit-route-preparation" }
```

资源（AlphaFold 权重之类的大文件）：

```bash
operon resources list
operon resources limits
operon resources download afdb --unit weights
operon resources link afdb --source "D:/models/af2" --unit tree
```

`resources limits` 实测：

```json
{ "targets": [ { "target": {"kind": "local"}, "name": "本机",
  "capacity_bytes": 34659352166, "free_bytes": 34659352166,
  "cpu_capacity": 16, "queued_jobs": 0 } ] }
```

`link` 只建链接不复制字节；`download` 是长时间任务，用 `resources log` 看进度。

## 11. 脚本算子与扩展

```bash
operon script inspect my_op.py
operon script parameters my_op.py
operon script extract my_op.py --names step score
operon script package my_op.py --id user.my_op --title "My op" --version 0.1.0

operon plugin init my-pack
operon plugin check my-pack
operon plugin build my-pack --library-version 5.0.0
operon plugin install my-pack/dist/*.whl
operon plugin list

operon library install my-library.operon.zip --name fork1 --version 0.1.0
operon library list
operon library remove fork1
```

`library` 只有 `install` / `list` / `remove` 三个动作，没有其它子命令。

`routes import <path>` 导入路线集合（`--help` 只接受一个位置参数 path）。

## 12. 服务器与存储

```bash
operon servers list
operon servers save licai-srv --file profile.json
echo '{"password":"…"}' | operon servers connect licai-srv --credentials-stdin
operon servers trust licai-srv --fingerprint "SHA256:…"
operon servers install licai-srv
```

**注意**：密码/口令只能用 `--credentials-stdin` 走标准输入，不要写进命令行参数（会留在 shell 历史里）。

```bash
operon storage roots
operon storage browse <storage-id> . --page-size 100
operon storage preview <storage-id> data/matrix.csv --rows 20
operon storage close
```

`storage roots` 未配置时返回 `{"roots": []}`。`browse` 是本地文件系统浏览，和 `storage`（配置的存储根）不是一回事：

```bash
operon browse --path "D:/Operon Studio/Operon/workspace/T01-IL7Ra" --no-files
```

```json
{ "path": "D:\\Operon Studio\\Operon\\workspace\\T01-IL7Ra",
  "parent": "D:\\Operon Studio\\Operon\\workspace",
  "roots": ["C:\\", "D:\\"],
  "entries": [ { "name": "analysis", "directory": true, "bytes": 0 } ] }
```

## 13. 执行计划与资源池

```bash
operon plan compile graph.json --require-files
operon plan details <plan-id>
operon plan submit <plan-id> --binding binding.json --request-id plan-001
operon plan events <run-id> --after 0 --limit 100
operon plan attempts <run-id>
operon plan artifacts <run-id>
operon plan logs <run-id> --attempt-id <attempt>
operon plan export <plan-id> --output plan.zip
operon plan export-status --request-id plan-001
```

`plan` 系列是「冻结快照 + 显式绑定」的路径：编译只冻结代码/参数/资源要求，不跑也不装；`submit` 才真正提交。`--limit` 为 1–200，`--max-bytes` 上限 65536。

```bash
operon pool status
operon pool serve --config pool.json
operon pool submit --workspace "D:/…/workspace" --file graph.json --request-id p1
```

`pool` 是多工作区共享资源池，通常由服务自己跑，手工只在部署时用。`--token` 或 `OPERON_POOL_TOKEN` 供鉴权。

## 14. 引擎

```bash
operon engine status
operon engine events --after 0 --limit 50
```

`engine status` 实测：

```json
{ "available": true, "mode": "pool",
  "pool": { "pool_id": "pool-fc99dc26…", "capacity_domain": "host:DESKTOP-AUKHPNK:_",
            "ceiling_bytes": 34659352166, "cpu_threads": 16 } }
```

`mode: "pool"` 表示走共享池；`events` 的 `--after` 是持久游标，断线重连就从上次的位置继续。

## 15. 一条能跑通的端到端串

```bash
PY="D:/Operon Studio/Operon/current/runtime/python/python.exe"

"$PY" -m operon environment status                     # 确认 workspace
"$PY" -m operon operators search --query pca --limit 3 # 找算子
"$PY" -m operon operators describe pca --view schema   # 拿参数
"$PY" -m operon workflow validate T35/graphs/pca.json --require-files
"$PY" -m operon run T35/graphs/pca.json --wait --timeout 900
"$PY" -m operon jobs get <job-id> --view brief
"$PY" -m operon artifacts list <job-id>
"$PY" -m operon artifacts get <job-id> <artifact-id> --output T35/results/
```

## 16. 常见坑

- **`unknown_job`**：workspace 不对。先在同一个 shell 里跑 `environment status`，需要时显式 `--workspace`。
- **`jobs list` 卡住**：大型 workspace 扫描慢；用 `--limit` 或直接 `jobs get`。
- **输出被截断**：`jobs logs` 用 `--offset` 续读，或 `--encoding base64` 取原始字节。
- **`plan submit` 报缺绑定**：先 `plan compile` 拿 plan id，再补 `--binding`；路径都相对服务端工作区。
- **编辑被拒**：`graph apply` 的 `--expected-revision` 过期，重读 `graph get` 再改。
- **`resources download` 立刻返回**：它返回的是操作 id，用 `resources log <name>` 或 `resources list` 跟进度。
