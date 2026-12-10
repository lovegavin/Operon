# Operon Studio 6.0.0 技术报告（修订版，2026-12-10）

> 本文件是**描述性汇总**：规范上游是 `docs/design/sandbox-capsule.md`（2.5）与
> `docs/design/protocols/` 下的五份冻结协议；凡与本文件冲突，以设计/协议为准。
> 基线：design `5356b0f0`、审批 `b9516216`、冻结 `e0b52265`。
> 协议哈希：CAPSULE `f871b45d388e9a07`、
> RECEIPT `e0b01eeae043ca2a`、
> SLOT `46209815e5bb5297`、
> REMOTE `bd46547e3b23919f`、
> ASSET `315154fbae7d51aa`。
> 版本 6.0.0，协议 revision 2.5，Python ≥3.11，Windows 10/11（安装器），Linux/macOS（服务）。

## 1. 运行模型：一个状态，没有能力声明

Operon 只存在一种运行状态：**一棵已安装的树**（fixed root 下的一个版本目录）。
安装、升级、卸载、启动、执行、调度走同一套代码；没有“客户端模式/服务端模式/执行器模式”
的分支，也没有 `ui`、`own`、`execute`、`serve-pool` 这类预先声明并在路由上分叉的能力标记。

- `trees.json` 只发布**环境事实**：`platforms`、`interpreters`、`dependencies`、
  `resources`（free_cpu/free_mem_mb/max_parallel）、`node_ids`、`headroom`。
  这些事实用于 `env_score` 查询与调度打分，不 gate 任何代码路径。
- 平台差异只存在于**适配层**：桌面窗口、路径/文件系统、进程与信号、快捷方式、本地端口。
  同一套协议、同一套状态机、同一套回执/准入逻辑；平台不支持某调用时返回普通平台错误
  （例如无显示器的 Linux 打开桌面窗口），不是“能力=false”，也不是另一种状态。
- Linux 可以有 UI、Windows 会话也可以没有桌面：行为一致，只有运行结果不同（D26）。

固定根的安装契约：

- 安装器启动时**探测**固定根：存在 `trees.json`、`data/installation.json` 或 locator 才视为
  已存在；都不存在则创建默认结构——`versions/`、`current`、`trees.json`
  （`operon-trees/1`，空 `trees` map）、`data/{library,environments,workspace}`、
  `assets/`、`pool/`、`run/`——并把 payload 内置资产（算子库种子、资产清单、解释器清单）
  落到 `assets/`，然后才启动第一棵树。服务启动时执行同样的 probe/create，`data/` 被误删
  会修复而不是失败。
- locator（`<APP_ROOT>/operon-install.json`）只写 `{schema_version:1, isolated:true, profile_id, product, home}`，
  记录 profile 目录；数据根永远是 `<APP_ROOT>/data`，与用户目录无关。

## 2. 安装、升级、卸载

一棵树的磁盘布局（`<fixed-root>/versions/<APP_VERSION>-<tree_fp>/`）：

```
Operon.exe  operon_*_runtime/  Operon_Uninstall.exe  frontend/  library/  assets/
data/{installation.json, library/, environments/, workspace/, history/}
pool/  run/  trees.json  current  locator
```

- `tree_fp = "tf-" + sha256(machine_id + "\n" + install_uuid)[:32]`；`machine_id` 来自
  Windows `MachineGuid`，Linux `/etc/machine-id`；`install_uuid` 是安装器生成并写进
  `data/installation.json` 的 UUID。目录名 = `<version>-<tree_fp>`，与目录名无关地由
  `trees.json` 的 `path` 指向。
- `trees.json`（`operon-trees/1`）：`{"schema":"operon-trees/1","machine":machine_id,"trees":{<tree_fp>:{tree_fp,path,version,state,platforms,interpreters,dependencies,resources,node_ids,headroom,public_key_b64}}}`；
  `state` ∈ `active|retired|revoked|unregistered`。
- 安装/升级**只新增树**并切换 `current`（Windows junction / POSIX symlink），旧树标
  `retired`，任何已安装树都不删除；安装与升级**不停止、不杀、不碰**任何运行中的树。
- 卸载只删除“调用它的那棵树”（`InstallEngine.RemoveInstalledTree`），先终止该树自己
  `versions/<name>` 下的进程，再删该树目录和 registry 中的该条目；其它树与 `data/` 不动。
- `tree forget --delete <tree_fp>` 是显式删除旧树的唯一入口：要求 `state=retired`、路径位于
  `<fixed-root>/versions/<name>`、不是 current、无 endpoint/lease、无运行中进程；否则 409/404。
- 失败回滚：locator 写失败、current 切换失败、profile 冲突、迁移失败都删除本次暂存树并恢复
  current；备份回执在 `data/.installation.previous.json`，恢复只写缺的 `installation.json`。
- Windows 卸载程序由安装器自替换（先 `_uninstall tmp` 再删自身），清理注册表
  `Software\Microsoft\Windows\CurrentVersion\Uninstall\OperonStudio-<id>` 与快捷方式；
  数据目录保留，`--purge-data` 才删 `data/`。

## 3. 进程、监听与配置

- 每台机器一个可见应用实例；同一棵树重复启动由 per-tree lease
  `run/trees/<tree_fp>.lock` 拒绝（`tree_instance_running`），不同树互不影响。
- 端口：桌面壳 8765；执行器/serve 实例用 `--port` 指定（如 8766）；pool broker 默认 8901。
  监听状态在 `settings/network` 的 `listening` 视图（address/port/pid/token 有无），
  token 不回显。
- 配置优先级：`OPERON_LOCAL_CONFIG`（绝对路径）> `OPERON_CONFIG` > `--config` >
  `<repo>/local.json` > `~/.operon/config.json`。写入同优先级，命中即停；路径互不相同，
  新路径用 OS 临时文件原子替换（目录 0700、文件 0600）。
- 工作区解析：显式设置 > `OPERON_WORKSPACE` > 隔离根 `<fixed-root>/data/workspace` >
  cwd。隔离根 workspace 的根 `installation.json` 缺失时从 locator 的 profile 推断并回写
  规格路径。
- 代答：agent token 只走 `X-Operon-Agent-Token`（不回显）；bridge secret 在
  `<APP_ROOT>/.studio/agent/bridge.secret`；网络代理配置持久化在 config 的 `network`，
  `.zip` 下载不直连 GitHub。

## 4. 五份冻结协议（2.5）

| 协议 | 作用 | 关键约束 |
| --- | --- | --- |
| CAPSULE-MANIFEST-v1 | 胶囊身份/路径/编码 | 两棵树（plan 只读、run 可写）；五个摘要；路径无 `..`/绝对/控制字符；plan 禁自哈希 |
| RECEIPT-STATE-v1 | 执行回执 | 事件签名、`prev_sha256`+`sha256` 链、anchor（capsule_id/epoch/holder/head_seq）、owner 侧 `receipt_delta` 按 origin 过滤；不推送 slot 状态 |
| SLOT-ABI-v1 | SDK 槽 ABI | `operon_sdk` 归槽、plan 只记 `sdk_digest`、`int/bool/str/list/dict` 参数类型；执行器首次 import 即 quickstart，不匹配 426 |
| REMOTE-CAPSULE-v1 | 执行器线协议 | 只有 POST；owner→executor：tree_info/query/submit/receipt_query/cancel；executor→owner 仅回调；`env_score_answer` 是查询结果，不是能力 |
| ASSET-MANIFEST-v1 | 资产/环境 | 不可变资产 + 所有权；密钥轮换/撤销/floor；锁定文件记录实际解析结果；不允许静默替换 |

胶囊构建（`operon/capsule/build.py`）已按 D22 写入三类声明：

- `required_slots`：需要的 SDK ABI 槽（含 `operon_sdk` 的 digest/指向）。
- `required_dependencies`：需要的资产 id（解释器/依赖）。
- `required_resources`：资源需求（cpu、mem_mb、max_parallel、gpu）。

沙箱创建（owner 本地服务）只做声明与落盘，**不做平台/槽校验**；校验发生在提交给
executor 的准入环节：槽 ABI 不符 → 426，依赖缺失 → 409 + `missing[]`，资源不足 → 409。
因此“在哪个平台能不能跑”是执行时的结果，不是创建时的预判。

## 5. 回执（当前实现状态）

- 事件字段（签名覆盖）：`v,seq,ts,run_id,sandbox_id,stage,node_id,attempt,state,epoch,
  input_sha256,output_sha256,tree_sha256,prev_sha256`；`sha256 = SHA256(JCS(fields incl sha256))`，
  `signature` 覆盖 `JCS(event minus signature)`。链检查：`seq` 连续、`prev_sha256` 等于前一条
  `sha256`、首条 `prev_sha256=""`、签名与 executor 公钥匹配、`origin` 只接受本树。
- 锚定：`<root>/data/history/runs/<run_id>/anchor.json`，字段 `capsule_id/epoch/holder/head_seq/hash`；
  `RunHistory.append` 在锁内做 epoch CAS 与 head_seq 校验，事件文件短于 anchor → 截断拒绝。
- 当前缺口（已如实标注）：step 执行路径尚未调用 `sign_event`/`append`；owner 侧没有
  `receipt_delta` 拉取客户端；安装器生成的 `public_key_b64` 为空，identity 只在服务启动时
  补。REMOTE 的提交/回执流因此仍是“协议已冻结、实现未接线”。

## 6. 调度、评分与 pool

- `compute_score = min(headroom_{free_cpu,free_mem_mb,max_parallel})`，饱和到 0–100；
  `env_score` 是 owner 向 executor 发出的查询（REMOTE §6），executor 用自己的资产库回答。
- 排序：env_score 优先，其次 compute_score，再按最近成功；代码现状（`operon/scheduling.py`）
  仍以 compute_score 为主键，`env_score` 未接入——这是 r22 审计 P1，文档不宣称已完成。
- pool broker 每 fixed root 一个进程（`operon/pool_broker.py`），是 `pool/` 唯一写者：
  `pool/state.json` = `{schema:"operon-pool/1",epoch,trees:{tree_fp:{endpoint:{host,port,token},state,leases,aliases}},assets:{asset_id:{digest,path}}}`。
  owner 启动时把写侧密码从 `pool_state_token` 文件抄进子进程；copy 端点 `POST /api/v1/pool/trees`
  用该密码，只出现在 local API，不出现在对外路由。
- `pool:control` 是**显式授予**的 network grant（D21a/D25）：owner 管理界面选择目标树并授予，
  被授予方可以对该 owner 的 pool 做 `query/admit/logs`；查询只读，准入不执行。连接默认无权限。
  这是 D25 的正式例外（版本向量查询允许），不引入应用间完全互通。

## 7. 平台接口

- HTTP：133 条路由（`guard_api` 在干净归档上 PASS，133 路由），核心面：
  `GET /api/v1/version|compute/nodes|compute/nodes/self|envs|envs/{id}|libraries|remotes|pools|trees|receipts/{run_id}`；
  `GET /settings/network`、`POST /settings/network`；插件 `POST /api/v1/plugins/install`（仅 .whl）；
  `GET/POST /api/v1/large-resources`、`DELETE /api/v1/large-resources/{id}` 等。
  pool 本地端点：`POST /api/v1/pool/{status,query,admit,logs,authorize}`，其中 `authorize`
  是 local-only 的 peer token 认领。
- MCP：151 个工具（`guard_api` 报告），`operon help` 主题化。
- CLI（用户可见 32 个子命令，另隐藏 `tree`）：`run/status/basecall/variants/qc/plugin/
  remote/server/node/...`；`tree list|activate|set|forget` 为运维面，隐藏。
- 更新：`GET /api/v1/updates/check`（代理优先）与 `POST /api/v1/updates/apply`；
  6.0.0 目前 GitHub 上没有 release，check 返回 `up_to_date` 与 latest 5.13.5。

## 8. 资产、环境与算子库（仅 wheel）

- 资产分成「不可变包」与「可变环境」：包有 id/digest/归属，组织按 tree 隔离；环境缓存
  在 `<fixed-root>/data/environments/<id>/`，锁文件记解释器/依赖/资源实际结果。
- 解释器：Windows 用 `python-build-standalone`，Linux 用系统 python 或 standalone；
  `operon/interpreter.py` 选 3.11，**不依赖 uv**。
- 算子库：provider wheel 是**唯一安装形式**（`operon-library-v2.2.5-py3-none-any.whl`），
  `POST /api/v1/plugins/install` 只收 .whl；旧整库 ZIP 入口已移除（410）。wheel 内
  `operon-library.json` 提供 id/kind/title/operators；运行时安装到 `data/environments/library/<id>/`
  并注册到 `src/operon/operators/__init__.py`。`library/` 是 seed，chmod 0644，不强制只读。
- 当前的 1079 算子/111 reader/79 route 是源码树与包索引的统计；r22 审计按干净归档计数为
  1,073 算子。整库 5.x 归档的 import 旧路径仍在 `src/web/library_api.py`（审计 P1，未删）。

## 9. 测试与证据

- Python：`146 passed`（2026-12-10 记录），覆盖 M1 资产、M2 胶囊、回执链路、树注册/CLI、
  pool、调度、隔离安装、归档解压。已知环境性失败：`tests/test_desktop.py` 干净归档
  4 失败（缺 `frontend/dist`）、`tests/test_environment_install_lock.py` 会挂死、
  `tests/test_isolated_install.py` 4 失败（既有 profile_id bug）。
- 安装器：native 106 PASS（digest `8248a358`，Windows 上 `dotnet run --project tests/native_setup`）。
- 门禁：`check_protocol_status` PASS（approval `b9516216`、design `5356b0f0`）；
  `check_version_consistency --strict` PASS（6.0.0 / 2.5 / 五哈希 / 槽集合 / N/N-1）；
  `guard_api` 133 PASS；`guard_release` PASS；50 条对抗用例。
- E2E（TC-DSK-330–338）：**全部 not_run**。原因：无 5.13 宿主、GitHub 无 v6.0.0 release、
  远端 srv 无 python3；本地 6.0.0 已验证 `/api/v1/version`、libraries、settings。
- 审计：r22 结论 doc FAIL（0 P0/19 P1）、code FAIL（2 P0/8 P1）、test FAIL（0 P0/4 P1）、
  plan FAIL（2 P0/8 P1）；P0 修复已提交（卸载只停被卸载树、wheel-only、receipt 完整性、
  D22 required_* 已入构建），P1 清单见报告与台账。

## 10. 未实现 / 延期（6.0.0 不宣称）

| 项 | 状态 | 归属 |
| --- | --- | --- |
| REMOTE 提交/回执/取消线协议 | 协议冻结，无客户端 | 6.1.0（M5） |
| 回执写侧接线（step→sign_event）、owner 拉取 | 未接线 | 6.0.0 收尾项 |
| 安装器生成 executor 密钥 | 未实现（服务启动补） | 6.0.0 收尾项 |
| env_score 接入调度 | 未接入 | 6.0.0 收尾项 |
| 整库旧 ZIP import | 入口已 410，内部旧代码在 | 6.0.0 收尾项 |
| 9 条 E2E | not_run | 需交付环境 |

## 11. 部署矩阵

| 目标 | 同一产物? | 安装器 | 说明 |
| --- | --- | --- | --- |
| Windows 11 单机 | 是 | `OperonSetup.exe` | 一处安装，数据在 `%LOCALAPPDATA%\Programs\Operon Studio\data` |
| Linux 服务端 | 是 | 解压/复制安装目录，`desktop_server` 或 `serve` | 无 UI 只是运行结果 |
| macOS 服务端 | 是 | 同上 | 未在 CI 覆盖 |
| 远端链路 | 同一协议 | 无单独角色 | 1 owner ↔ 1 executor；6.0.0 未接 REMOTE 线 |

## 12. 关键路径速查

```
design:    docs/design/sandbox-capsule.md            (2.5, D1–D26)
protocols: docs/design/protocols/{CAPSULE,RECEIPT,SLOT,REMOTE,ASSET}-*.md
installer: installer/InstallEngine.cs                 (probe/create, trees, uninstall)
registry:  operon/tree_registry.py                    (trees.json, forget guards)
receipts:  operon/capsule/receipt.py, operon/run_history.py
pool:      operon/pool_broker.py, operon/pool_link.py
api:       operon/control_api.py                      (133 routes)
tests:     tests/test_assets_* tests/test_capsule_* tests/test_receipt_chain.py
           tests/test_tree_*.py tests/test_native_setup/ (native 106)
gate:      scripts/check_protocol_status.py, scripts/check_version_consistency.py
           scripts/guard_api.py, scripts/guard_release.py
```
