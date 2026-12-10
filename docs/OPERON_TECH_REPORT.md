# Operon 6.0 技术报告（对外）

版本：2026-12-11。本文写给合作方与外部集成者；内部设计细节见
`docs/DESIGN-2026-12-10.md`（设计与协议现状）与 `docs/DESIGN-DECISIONS-2026-12-10.md`（裁决与重签清单），
文档与代码的已知差距见 `docs/audits/AUDIT-6.0-2026-12-11.md`。

## 0. 一页概览

Operon 是"算子在哪儿跑、跑完留下什么"的运行时。6.0 把 5.x 的三件事分开：

- **安装根**：一次安装的物理容器，可多版本并存；装可用版本叫**树**，运行用的叫**执行器**。
- **胶囊**（capsule）：一次计算的完整内容包——图、算子、环境锁、输入、输出、工作区。用户可见、可归档、
  可发到别的机器跑；跑完结果留在胶囊里，**回执**单独落在执行方的 `root/history/`。
- **池**（pool）：一个安装根一个网关，唯一派发入口。owner 不必知道作业落在哪棵树；网关按实时负载选树，
  必要时唤醒一棵已停的树。池不执行计算，也不替 owner 做业务决策。

三个不变量：**胶囊可重放**（同一份胶囊任何机器结果一致）、**回执只前进**（每行链式摘要，旧 epoch 拒写）、
**数据不跟应用绑定**（`root/` 独立于 `versions/`，可单独备份；升级、删树都不动它）。

## 1. 部署

> 本节是 6.0.0 的目标形态：下列命令在 2026-12-11 的代码里尚未实现（见 §6）。

1. 建安装根：`operon install --root <dir> --assets-root <dir|populated>`（Windows 可用 `/d/Operon`）。
2. 装算子库：`--with-assets` 或事后 `operon assets plan --for <capsule>` + `assets install`。
3. 装一棵树：安装器把求值后的树装到 `<install-root>/versions/<name>/` 并登记；首装自动 elect 为 `current`。
4. 自检：`operon selfcheck`（安装/删树/应用启动/连 HTTP/连 MCP 后自动跑一次，见 §4）。
5. 远程：目标机先本地装好 Operon，再从本机 `operon remote install --host <ssh> --root <dir>`（D47）。
   本地对远程可做：装树、装更多树、删树、升级、装资产、自检；**不能**从本地删远程资产（资产库只有内容没归属）。
6. 卸载：树在、只删这棵树 → `operon tree remove <name>`（删除后按 elect 重选 `current`）；整根移除 → `operon uninstall`（删所有树与安装根，D42）。
   所有删除都是显式动作，没有后台自动清理。干净机器跑 `uninstall` 报"未找到 Operon"，重新运行安装器。

**权限**：文件权限就是全部。能写安装根目录（同一 OS 账户）就能装、删、改；HTTP/MCP 默认只监听回环，
远程执行者以应用账户运行。胶囊代码与执行器同账户同权限——这是 6.0 的模型，回执签名只防误写与跨机篡改，
不防同机同账户的恶意代码（见 §6）。

## 2. 四个入口，一套能力

同一能力有四个薄适配器，参数与错误码一致；业务逻辑在 service 层。

| 入口 | 位置 | 适合 |
| --- | --- | --- |
| CLI | `operon …` | 安装、运维、脚本；本机全能力；远程 SSH 未实现（§6） |
| HTTP | `operon serve`，`/api/v1/*` | 桌面 UI、外部集成、查询；资产写路由未实现（§6） |
| MCP | stdio（`operon mcp`；HTTP 传输未实现） | Agent 客户端 |
| UI | 桌面壳 | 人看图、看结果、点操作 |

实测计数（2026-12-11 手工实测；`scripts/gen_doc_facts.py` 与 `docs/design/generated/counts.md` 未落地，D38 待实现）：HTTP 133 条路由、MCP 151 个工具、CLI 32 个可见子命令 + 1 个隐藏 `tree`。
新增能力必须先登记 `operon/capabilities/index.json`（`id,title,scope,args,errors,http,cli,mcp,ui,ssh,idempotent`），
再写适配器；parity 测试逐条断言参数一致、各入口 smoke、含未授权负例。

## 3. 一次计算怎么走

1. **建胶囊**：`capsules/` 下生成 `manifest.json`（输入摘要、算子清单、环境锁、平台声明、输出声明）、
   `graph.json`、`operators/`（代码 + 签名清单切片）、`inputs/`；身份记录在 `.studio/capsules/<id>/identity.json`。
2. **派发**：把胶囊交给池网关（本机 `POST /api/v1/pool/dispatch`；远程经 SSH 端口转发）。网关按各树
   `compute_score` 与 `slots` 容量选树（选择权在网关，D49；分数只用于展示与排序），预检该树 readiness，reserve 后
   返回 `tree_fp` 与 `upload_url`。owner 把归档发到 `upload_url`，网关边写边算 `archive_sha256`，落
   `pool/staging/<dispatch_id>.part`，解包临时在 `<workspace>/.staging/<dispatch_id>/`，校验通过后原子 rename 到
   `workspace/capsules/<capsule_id>/`。
3. **执行**：网关通知目标树；执行器确认 readiness（槽、环境锁、资源、资产），拿 lease 与 `epoch`，启动 slot。
   slot 的 `cwd` 就是胶囊目录，把结果写进 `runs/<dispatch_id>/<run_id>/<NN>-<op>/outputs/`；每完成一步追加一行回执（链式 `prev_sha256`、
   `epoch`、`holder`、`signature`），写前校验 `event.epoch == anchor.epoch`，旧 epoch 返回 `receipt_stale_epoch`。
4. **取结果**：本机 `GET /api/v1/receipts/<run_id>`；跨机 `GET /api/v1/pool/receipts/<dispatch_id>`（网关代拉）；胶囊本身留在原树，可 `capsule import` 取回。
5. **失败与恢复**：网关重启后从 `pool/state.json` 的 `staging` 续传（offset + `.part`），`epoch` 自增使旧令牌失效；
   执行器失联超过 2× 心跳，接管者写 `epoch+1` 与 `takeover` 行，旧 epoch 一律拒写。取消走 `control.json` 的
   `cancel_requested` + `epoch`，执行器轮询响应。

## 4. 自检

`operon selfcheck` 检查：安装根布局与布局版本、树注册表与 `current` 可解析、各树 endpoint 健康、
资产库 `store.json`、环境 generation 引用、回执 anchor 链、pool 网关状态、跨机连接配置。
修复只做安全的自动修复（缺注册、目录权限、临时残留、失效 endpoint），其余给修复建议。自检报告落安装根。

## 5. 跨机

- **SSH**：安装、装树、删树、升级、装资产、自检。远端用目标机的 SSH 身份执行，不进任何 Operon 协议。
- **池网关**：作业派发与结果回收。网关只监听回环，远程通过 `ssh -L` 或跳板转发；不做第二套认证层。
- **传输**：分段上传，每段 sha256，断点续传；上限与解压检查在网关侧，拒绝绝对路径、`..`、链接与设备节点。
- 跨机时胶囊会落两份（发送方一份、执行方一份），这是设计选择的产物；同机则只有一份。

## 6. 已知限制（必须看）

以下来自 2026-12-11 的六路审计，按"能否宣称支持"分：

- **不能宣称已支持**：树 install/activate/remove、卸载整根、胶囊 create/dispatch/cancel/import/export、
  资产 plan/install/status/gc、池 readiness/dispatch/transfer、远程 SSH 的 upgrade/remove-tree/assets/selfcheck、自检、settings/network 的 CLI/MCP 入口。
  这些在文档里有设计、代码里没有落点（`docs/audits/AUDIT-6.0-2026-12-11.md` §6）。
- **会毁数据的问题**：`gc` 可删整个资产库根；`/api/agent/connect` 可按调用方自选的 `scopes` 放大权限；
  `created_at` 进 plan 摘要导致同 plan 两次构建 id 不同；环境指针与 GC 竞态导致 `environment_corrupt` 不可恢复；
  回执 seq 两套语义导致两套校验器必有一方报错（同上 §3–§5）。
- **协议未签**：`cap1_`、回执路径、逃逸审查、run 级全局 seq 等十二处与 2.5 冻结文本冲突，签署 2.6 之前实现必须按 2.5 输出
  （`docs/DESIGN-DECISIONS-2026-12-10.md` §14）。
- **同账户前提**：胶囊与执行器同账户，恶意代码可改回执与索引；不要把回执当作对抗同机同账户的证据。
- **Windows**：池 broker 与 remote server 目前是 POSIX-only（`fcntl`/`AF_UNIX`），Windows 只能做本机安装根。

## 7. 兼容性

- 5.x 客户端契约不回归：`GET /api/v1/*` 的路径、成功响应形状、4 MiB/秒阈值不变。
- 6.0 破坏性变更（有迁移或已明确取舍）：`data/` → `root/`；`slots` 只存在于 `versions/<name>/`；
  history 路径 → `root/history/<tree_fp>/<run_id>/`；`installation.json` 拆成根级存储记录与树级身份记录；
  capsule id `cap1_`；沙箱/胶囊统一叫胶囊。全部登记在 `docs/DESIGN-DECISIONS-2026-12-10.md`。
- 库版本唯一来源：`library/release.json`；`library/pyproject.toml`（2.6.19）与两份 README 尚未同步，6.0.0 前修。

## 8. 路线图

- **M0 冻结（无代码）**：签 2.6（十二项重签），`check_protocol_status.py` 打印 PASS。
- **M1 资产与锁（6.0.0）**：签名清单与 keyring、floor/吊销、配额/GC、解释器来自签名清单、环境锁唯一模型、
  资产库迁出 `APP_ROOT`、`build_sdk_slice.py`。
- **M2 胶囊构建器（6.0.0）**：manifest/graph/environment.lock、算子切片、带 sha 的输入迁移、安全归档与解压、
  身份记录与 `cap1_`。
- **M2.5 桌面壳与安装器（6.0.0）**：多树布局与注册表、升级不删、远控 endpoint、卸载清整根（D42）、workspace 迁移。
- **M3 slot 与回执（6.0.1）**：slot 进程边界、lease/fencing、回执链与 anchor CAS、最长前缀恢复、取消。
- **M4 本地壳与远端准备（6.0.1）**：能力注册表与 parity、UI 条目、卸载规则、F5 集成。
- **M5 远端执行（6.1.0）**：握手、预留、自适应传输、安全解压、资产同步前置、L2 隔离、回执锚定。

## 9. 文档索引

| 文档 | 内容 |
| --- | --- |
| `docs/DESIGN-2026-12-10.md` | 6.0 设计与协议现状（术语、布局、胶囊、执行、资产、环境、自检、里程碑） |
| `docs/DESIGN-DECISIONS-2026-12-10.md` | 22 条裁决（D28–D49）、2.6 重签清单（十二项）、影响面 |
| `docs/audits/AUDIT-6.0-2026-12-11.md` | 六路审计证据与处置状态 |
| `docs/design/sandbox-capsule.md` | 2.5 冻结设计（现役，勿静默改） |
| `docs/design/protocols/*` | 四份协议 + PROTOCOL-STATUS |
| `docs/design/TEST-SPEC-6.0.md` | 6.0 测试规格 |
