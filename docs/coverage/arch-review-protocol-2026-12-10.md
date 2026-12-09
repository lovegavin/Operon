# 协议与正确性对抗审计：Sandbox Capsule（2026-12-10）

审计对象：`docs/design/sandbox-capsule.md`（英文规范版）与 `docs/design/sandbox-capsule.zh-CN.md`（中文评审版）。  
方法：逐节比对两版规范，抽查 `operon/env_worker.py`、`operon/environments.py`、`operon/installation.py`、`operon/remote/*`、`operon/resource_link.py`、`src/web/resource_api.py`、`src/task/step/base.py`、`src/task/context/base.py`、`library/seed/src/task/step/steps/acf.py` 与 `resources.json`。本报告只读审计，未修改源码或设计文档。

## 结论

**不能把当前文本直接作为 M1 的实现依据，只能作为协议意图基线。** 设计的目录模型、三向量兼容门槛和“收据 + sha 链”方向是对的，但最关键的三件事没有闭合：① `SLOT_ABI / sandbox_schema / remote_protocol` 三个 major 无法约束应用 `src` 与算子实际依赖的 SDK API；② `sandbox_id / original_sha256 / step_sha256 / sandbox_sha256` 四个哈希的**覆盖集合、规范化字节流、创世值与链式前像**均未定义，且同一事实存在两个 sha 存储；③ 回执的“远端执行期单写者”与“本地可写 `cancelled`、可清空后续步”直接冲突，又没有 attempt/epoch fencing，取消、断网或远端重启后会出现双终态或不可验证状态。最大风险不是功能缺失，而是**在干净远端根本跑不起来（运行槽依赖应用 `src`），或在恢复/取消时把错误状态当成可恢复状态**。建议 M1 前先冻结四份规范并附测试向量：CAPSULE-MANIFEST-v1、RECEIPT-STATE-v1、SLOT-ABI-v1、REMOTE-CAPSULE-v1；在此之前不要把“目录即胶囊”当作可执行承诺。

## 漏洞清单

| ID | 严重度 | 章节 | 漏洞 / 矛盾 | 触发条件 | 建议修法 |
|---|---|---|---|---|---|
| P0-01 | P0 | §2、§9、§11 | `SLOT_ABI` 只约束“槽”的标量版本，但算子实际继承 `src.task.step.base.Step`、使用 `src.core.Form`/`Context`；这些 API 不在 `operon_sdk` 的稳定边界内。`acf.py` 已直接 `from src.core ...`。 | 应用 6.x 改 `Step.run` 签名、`Form` 字段或 `Context` 方法，而 `SLOT_ABI` 未变；旧胶囊在新槽运行。 | 把槽侧 API 整体移入 `operon_sdk`，或把应用 `src` 的兼容 major 纳入向量；`SLOT_ABI` 改为“符号+签名清单”而非单整数；加载前做 descriptor/import 预检。 |
| P0-02 | P0 | §6、§7、§12 | 哈希覆盖范围不闭合：§7 只列 `steps/`、`operators/`、`sdk/`、`params/`、`sandbox.json`，未说明 `receipt.jsonl`、日志、`memory.json`、`resources/`、`inputs/` 是否在内；同时存在 `steps/.../.sha256` 与 `.sha/` 两个权威存储，§12 只校验前者。 | 篡改 `.sha/`、`sandbox.json`、`params/<step>/` 或删除日志；校验仍通过；或两个 store 不一致时行为未定义。 | 定义唯一 `CAPSULE-MANIFEST-v1`（含 include/exclude 与每项类型），只保留一个 sha store；恢复前验证整棵树而非仅 `steps/*/.sha256`；把“未覆盖”写成显式排除及其后果。 |
| P0-03 | P0 | §11、§12、§13 | 单写者自相矛盾：§13 说执行期只有远端写、本地轮询；§12 又允许本地写 `cancelled` 并“清空其后步骤”；§11 说本地只在完成后追加。没有 attempt id / epoch / fencing token。 | 本地取消与远端完成并发；网络分区后旧远端恢复并提交 `completed`；两端都看到“无终态”。 | 引入 execution lease（`attempt_id + epoch + owner`）与终态 CAS；只有 lease holder 可写；取消是请求，不是本地直接写终态；旧 epoch 写入必须被拒绝。 |
| P0-04 | P0 | §7、§11、§12 | “不一致步重跑、其后清空”不是原子协议：输出写完后、`.sha256` 写入前崩溃，留下“有输出无哈希”的步；后续步可能已产生外部副作用（远端 artifact、link 目标、上传），清空本地不能撤销。 | 步骤 N 在写 hash 前崩溃；N+1..M 已写外部资源；恢复时选择重跑 N 并删除 M。 | 输出与 hash 同一事务提交（临时文件 + `os.replace` + fsync，或单一步记录文件）；未提交步标记 `invalid/interrupted` 而非删除；有外部副作用的步禁止自动清空，改为隔离/人工确认。 |
| P0-05 | P0 | §3、§9、§11 | “胶囊目录本身可运行、不依赖应用”与实现冲突：`env_worker.py` 运行槽导入 `src.core.forms`，`acf.py` 导入 `src.core`/`src.task.context`/`src.task.step.base`；§9 只复制 operator 包与 sidecar，§10 的应用兜底又会让干净远端静默通过、真正远端失败。 | 无应用代码的干净远端接收胶囊；所有 seed 算子 `ImportError`；或本地因 app fallback 通过、远端失败。 | 明确运行槽最小运行时（`operon_sdk` + 必要的 `src.core`/`src.task.step` 子集）并随胶囊版本化；把该运行时纳入 `SLOT_ABI`；禁掉 app fallback 或用 capability 显式开启并记录。 |
| P0-06 | P0 | §7、§12 | 四个哈希的语义/前像未定义：`sandbox_id` = 初始化内容，`original_sha256` 又入回执，`step_sha256` 覆盖“步目录”，`sandbox_sha256` 是累计链；没有说明链的创世值、是否包含 `sandbox.json`/operators/params、步目录是否含临时文件与 mtime。 | 两个实现按不同顺序/包含集合计算；跨主机校验失败，或篡改 operator 仍通过。 | 发布规范化规范：文件树 Merkle（相对路径、类型、内容字节、排序）、排除易变元数据、`chain = H(domain, original_sha256, step_id, step_sha, prev_chain)`、创世值常量化；提供跨语言测试向量。 |
| P0-07 | P0 | §7、§11 | `memory.json` 不足以重建算子状态：`Context` 还有 `metadata`、`step_params`、`artifacts`、`written_outputs`、`output_validator`、`run_log`，且 `forms` 在 managed memory 下是 `memory.store`；算子还可以有模块级缓存、文件句柄、临时文件。§7 只写“resolved forms, selections, canvas pointers”。 | 步骤 N 后恢复；N+1 依赖 `ctx.step_params`/`metadata`/`artifacts`，或算子依赖模块全局状态；结果错但不报错。 | 定义完整 `SlotState` schema，覆盖全部 `Context` 可变字段；新增 `export_state/import_state` 钩子（或声明仅 `export` 可恢复）；把 `memory.json` 纳入步 hash；测试“杀进程后恢复”矩阵。 |
| P0-10 | P0 | §13、§21 | 单流 PUT、无分块/续传与现有 `remote/transfers.py` 的 chunk/resume 协议冲突；也没有最大包大小、半包、TCP reset、超时后的状态定义。大胶囊（>GiB）在 128MiB 消息上限和弱网下不可用。 | 10GiB 胶囊、1% 丢包、接收端 30s 超时、上传中被 reset；客户端重试造成重复 accept。 | 复用现有 chunk/resume（或明确 M1 上限并拒绝超限）；引入 `upload_id` 幂等键、分片 hash、断点续传、`verifying/failed` 显式状态；把 128MiB 限制写进协议。 |
| P1-08 | P1 | §7、§8、§20 | 跨步依赖不闭环：§7 说上游 artifact 不复制、只有 Reader 输入才复制。外部 artifact（非 Reader 输入、来自胶囊外）既未复制也未拒绝；§8 只覆盖 Reader 输入，跨步 artifact 的身份/引用未定义。 | 步骤 N 生成 artifact，N+1 以路径/文件名读取；恢复时 N+1 找不到文件。 | 用类型化引用声明依赖；默认递归复制所有上游步的 artifact，或强制“只有 Reader 注册输入可跨步”；在 manifest 中记录依赖边并在恢复前检查闭包。 |
| P1-09 | P1 | §10、§18 | `link` 资源是执行主机上的物理路径（如 `/public/home/lihj/reference`），`resources.json` 没有 sha；胶囊跨主机时该路径可能悬空或指向不同内容；设计未规定 portable 胶囊遇到 link 的行为。 | 胶囊从 A 主机传到 B 主机；B 上同路径不存在或指向不同数据。 | 把 link 资源标为 `external/non-portable`，默认拒绝进入 portable 胶囊；要求 sha 或显式 `allow_external`；在 accept 时解析并校验；禁止把宿主机路径写入 capsule hash 的可移植部分。 |
| P1-11 | P1 | §2、§9、§10 | 三 major 不足以表达真实兼容面：还缺 operator `protocol_revision`（`acf.py` 为 3.7）、SDK release、Python ABI/平台、`library_release`、依赖 lock。`slot_abi` 相同但算子需要不同 `operon_sdk` 时无法拒绝。 | 同一 `slot_abi=1` 下，新算子用旧 SDK 不存在的字段；或平台从 linux 换到 Windows。 | 兼容键改为结构化矩阵 `(operator_release, sdk_release, slot_abi, sandbox_schema, remote_protocol, python_tag, platform)`；每算子声明 `requires`；接受前逐项校验。 |
| P1-12 | P1 | §13 | `remote_protocol` 与现有 `remote/protocol.py` 的 `VERSION=1`、`handshake.VERSION=1` 语义重叠但未命名空间化；现有客户端发送字面 `version: 1` 并严格比较。 | 新旧客户端/服务端混连；`remote_protocol` 升级后旧端把 `version` 当同一字段。 | 用 `protocol: {name: "capsule", major, minor}` 或 `capsule_protocol` 独立字段；握手返回明确不兼容原因；保留旧 `version` 语义不变。 |
| P1-13 | P1 | §2、§18 | 设计说 APP_VERSION 不同仅警告、可继续；现有 `remote/client.py` 对 managed profile 的 `build_id` 不匹配直接 `stale_build` 拒绝。 | 桌面端 6.0.1、服务端 6.0.0（managed）。 | 在 §18 写清 profile 策略：managed 要求精确 build，local/unmanaged 才允许 warning；或者删除“仅警告”表述并统一为硬门槛。 |
| P1-14 | P1 | §16、§20 | 能力矩阵只举了 `sandbox.create`；没有枚举 cancel/read/list/status/return、required/optional、缺失时的降级与错误码。§20 又要求“每个 capability 三端一致”，不可验收。 | 远端不支持 `sandbox.cancel`；客户端是回退轮询还是失败未定义。 | 建立 capability registry（ID、since、required/optional、fallback、错误码）；握手协商 required 集合；未知 required 能力硬失败，optional 记录降级。 |
| P1-15 | P1 | §10、§11 | 物化顺序“sdk/operators → pool → 应用兜底”会让缺依赖的胶囊在开发机通过、在干净远端失败；当前 `worker_environment` 还把应用 `code_root()` 放在 `PYTHONPATH` 第一位，与 §11“绝不注入应用代码”相反。 | 胶囊漏打包某算子依赖，但应用环境恰好有；或同名模块被应用版本遮蔽。 | 胶囊模式只允许 capsule 路径 + 声明的 pool；禁用 app fallback；materialize 前做 import closure 预检；把实际解析到的模块路径写入 receipt 便于审计。 |
| P1-16 | P1 | §4、§10 | 没有 `environment.lock.json` 的具体文件/位置/哈希；pool 由后台 job 发布，未定义原子发布与 `latest` 可变性；池发布过程中读者可能看到半成品。 | 运行中池被重建/覆盖；新池发布与 capsule 解析并发。 | 环境目录内容寻址且不可变（`<hash>/`），发布用原子 rename/symlink；lock 文件由 manifest 引用并纳入 `sandbox_sha256`；删除 `latest` 或只允许创建时解析一次。 |
| P1-17 | P1 | §4 | Python tag 只写 `cp311` 一类，未覆盖 ABI（`cp311`/`cp311t`）、平台（manylinux/musllinux/win）、补丁版本与解释器构建；同一 tag 下不同 glibc/Windows 可能不兼容。 | 胶囊在 Ubuntu 24.04 构建、在 musl 或 Windows 远端执行。 | lock 使用完整 PEP 425 tag + 解释器 `sys.version`/`sys.implementation` + 平台三元组；把解释器绝对路径/构建 id 入 lock；不匹配直接拒绝。 |
| P1-18 | P1 | §13 | `expires_at` 竞态：accept 预约后上传耗时超过有效期，接收端清理临时目录；或本地/远端时钟偏差导致提前过期；没有 lease  renew。 | 大包慢网、接收端排队、时钟漂移 5 分钟。 | 预约用服务端时钟；accept 返回 lease 并支持 heartbeat/续期；只有“未开始上传”才允许过期删除；过期与取消都要幂等。 |
| P1-19 | P1 | §12、§13 | 状态机不闭合：`interrupted`/`corrupted` 在 §12 定义但 §7 不列；`waiting`/`queued` 出现但无写入者/转移；远端执行期“只有远端写”与本地 `cancelled` 整胶囊写法冲突。 | 本地取消时远端正跑步骤；或远端重启后留下 `waiting`。 | 发布状态表：状态、写入者、允许前驱、终态、超时转移；终态只允许一次 CAS；取消是独立 `cancel_requested` 事件，不等于 `cancelled`。 |
| P1-20 | P1 | §7 | `receipt.jsonl` 追加无行级 CRC/长度/fsync；崩溃可能留下半行；`seq` 有但未定义“缺口/重复/截断尾部”的处理。 | 写第 N 行时断电；恢复读取到半行 JSON。 | 每行带长度+CRC 或使用 WAL；写入后 fsync；解析时丢弃不完整尾行并报告；`seq` 连续性与重复检测；写入者单写。 |
| P1-21 | P1 | §2、§6、§7 | manifest 字段多义：§6 用 `steps[].params`，又有 `params/<step>/`；`steps[].operator_release` 单数但 `operators/` 是列表；`schema` 与 `protocol.sandbox_schema` 混用；`original_sha256` 与 `sandbox_id` 关系不明。 | 两个实现各自选择不同字段为准；接收端接受、发送端校验失败。 | 发布唯一 JSON Schema + 字段表（类型、必填、别名、弃用）；`steps[].params` 只存引用，实体只在 `params/<step>/`；一个 manifest 一个 `sandbox_schema` 值。 |
| P1-22 | P1 | §14、§12 | §14 说卸载删除 receipts、保留 workspace 以便 resume；但 resume 依赖 receipt 链与步 hash，receipt 删除后无法证明/恢复。 | 卸载重装后尝试 resume；或审计需要历史。 | receipt 放在 workspace 内（如 `workspace/receipts/<sandbox_id>/`）并随 workspace 保留；或删除“可 resume”承诺；卸载写 tombstone 并明确不可恢复。 |
| P1-23 | P1 | §8、§7 | §8 说环境变化需要重建沙箱，但 `sandbox_id`/`sandbox_sha256` 不含环境 lock；同一胶囊在不同环境下 identity 不变，结果可变，回执无法证明用了哪个环境。 | 池重建后同一 capsule 解析到新依赖；结果不同但 `sandbox_id` 相同。 | 把 `env_lock_sha256` 与 platform 写入 receipt；`sandbox_id` 要么包含环境，要么新增 `run_id = H(sandbox_id, env_lock_sha)`；恢复时要求精确匹配。 |
| P1-24 | P1 | §13、§15 | 失败矩阵缺失：磁盘满、sha 不符、半包、TCP reset、接收端进程崩溃、重复 PUT；没有规定临时文件清理、配额预检、重试上限与幂等。 | 接收端磁盘剩余 1GiB 时上传 10GiB；或 sha 不符后客户端无限重试。 | 增加接收端 quota/`statvfs` 预检、临时目录与 TTL、`upload_id` 幂等、每错误码的重试策略、`rejected` 终态；把清理责任写进协议。 |
| P1-25 | P1 | §10 | 多环境 lock 的 union 只按“同一解释器”假设；不同步骤可声明不同 `python_tag`/platform，合并后不可满足；没有“逐步解释器”模型。 | 步骤 A 要 cp311，步骤 B 要 cp312；或一个要 CUDA 一个不要。 | 每个 step 绑定一个环境 lock 与解释器；多环境胶囊按 step 解析，不做一个全局 union；不兼容时在 create 阶段失败并指出 step。 |
| P1-26 | P1 | §10 | 即使路径顺序是 capsule 优先，Python 的 `sys.path`、`.pth`、`sitecustomize`、命名空间包仍可让应用/池模块遮蔽胶囊模块；没有隔离审计。 | 应用环境有同名 `utils`/`src`；或 `.pth` 注入路径。 | 用干净 venv/`-I`/`-S` 隔离；materialize 后记录 `sys.path` 与关键模块 `__file__`；禁止 `.pth`；对 import 做 allowlist 审计。 |
| P1-27 | P1 | §10、§18 | `resources.json` 的 `link` 条目无 sha、无 allowed roots、无 path traversal 约束；远端按宿主路径读取，等于把宿主文件系统暴露给胶囊。 | 胶囊携带 `location: /etc` 或指向其他租户目录；远端直接 link。 | link 资源只允许显式配置的 roots，规范化并拒绝 `..`/符号链接逃逸；默认不可移植；如需可移植必须转为 blob+sha；在 accept 时校验。 |
| P2-28 | P2 | §6、§11 | `.sha256` 在步骤完成后写；崩溃窗口内“输出存在、hash 缺失”；§12 未规定这种步算 `interrupted` 还是“可重算”。 | 步骤进程被 kill 在写 hash 前。 | 把步输出与 hash 放入同一提交单元；未提交则整体不可见；恢复只接受完整提交，半成品进 quarantine。 |
| P2-29 | P2 | §6、§7 | “atomic rename”未定义 fsync 文件/目录、跨文件系统、Windows 覆盖已存在目录/共享冲突；目录 rename 不是所有平台原子。 | 断电、Windows 上目标目录已存在、workspace 与 temp 不同挂载。 | 规定同文件系统、临时目录、`fsync(file)+fsync(dir)`、文件级 `os.replace`；目录用“新目录 + 原子指针切换”；Windows 语义单列。 |
| P2-30 | P2 | §7、§13 | 同一事实三个名字：`sandbox_id`（初始化内容）、`original_sha256`（回执）、`capsule_sha256`（握手/流）；未说明是否相等、覆盖是否含压缩/加密。 | 客户端按 tar.gz 算，服务端按解压树算；握手通过但内容校验失败。 | 命名表 + 域分离：`original_sha256` 只对规范化内容树；`capsule_archive_sha256` 只对传输字节；`sandbox_id = H("sandbox-id", original_sha256)`；压缩/加密在传输层，不进内容 hash。 |
| P2-31 | P2 | §13 | 握手携带 `capsule_sha256`，但接收端在流结束后才算 `original_sha256`；没有规范化归档格式，发送端无法预知接收端哈希。 | 发送端用 tar 默认 mtime/顺序打包，接收端解包后重算。 | 定义 canonical archive（排序、固定 mtime/uid/gid、无扩展属性）或握手只传 `sandbox_id` 的承诺值，接收端校验 `original_sha256` 后再 accept。 |
| P2-32 | P2 | §13、§21 | 没有最大胶囊大小、连接/上传/执行超时、状态轮询间隔与 `waiting` 上限；§21 把 chunking 排除在 M1 外但不给 M1 上限。 | 胶囊 100GiB；远端队列无限等待。 | 写 M1 硬限制（大小/文件数/时长）与超时错误码；超限在 create 拒绝；状态机含 `expired`。 |
| P2-33 | P2 | §13 | 传输只有 sha，没有认证/加密/租户隔离；SHA 只能防意外损坏，不能防 MITM 重算。 | 不可信网络；恶意远端/中间人替换胶囊并重算哈希。 | 明确信任模型；使用 SSH/TLS 或对 manifest 签名；租户级鉴权与目录隔离；至少说明“sha 不是 authenticity”。 |
| P2-34 | P2 | §6、§22 | `sdk/` “may be omitted”与 §22 默认“sdk present”冲突；§3 又说目录本身可运行。省略 sdk 时既不可运行，也无法判定是“合法精简”还是“损坏”。 | 创建一个无 sdk 的胶囊；不同实现分别接受/拒绝。 | 规定 `sdk/` 必填（推荐）或 `optional` 时必须同时声明 `slot_runtime` 外部依赖；删除默认值歧义。 |
| P2-35 | P2 | §9、§10 | 平台规则散落在三处（capsule `platform`、pool 平台、运行时实际平台），未定义冲突时的优先级；同一 capsule 可被错误平台接受。 | capsule 标 linux，pool 只有 win 包；或运行时是 WSL 但标 linux。 | 单一平台表 + 规范化三元组；create 时解析并锁定；运行前复核 `platform()`；不匹配硬失败。 |
| P2-36 | P2 | §20 | 验收写“检测到被篡改的 step”，但 §12 只校验 step 目录，不校验 `sandbox.json`/operators/params/sdk；测试会给出虚假安全感。 | 篡改 `sandbox.json` 或 operator 代码；step 校验仍过。 | 验收改为“整树 manifest 校验”，覆盖所有声明的文件；增加负例：篡改每类路径都必须失败。 |

## 与现有实现的冲突点

1. **`operon/env_worker.py:147-202`（现状：唯一运行槽）**：只写 `result.json`，导入 `src.core.forms.Form`/`FileArtifact`，没有 `receipt.jsonl`、`memory.json`、`step_sha256`/`sandbox_sha256`。§11/§12/§7 的执行协议在代码中完全不存在；clean remote 先会因 `src` 缺失失败。
2. **`operon/environments.py:628-634`（现状：`PYTHONPATH` 应用优先）**：`entries = [str(code_root())]` 后接 `paths`，即应用代码在胶囊/池之前；且复制完整 `os.environ`，与 §10“sanitized env”和 §11“绝不注入应用代码”相反。
3. **`operon/environments.py:557-601`（现状：临时 bridge）**：`run_step` 用 `TemporaryDirectory(prefix="envbridge-")`，取消只 `process.kill()` 单进程，超时抛 `StepError`；没有持久 capsule、没有进程组终止、没有断点/回执。
4. **`operon/installation.py:299-323`（现状：workspace 在 install 内）**：`workspace_root` 返回 `stable / "workspace"`，`stable_root` 为 `<install>/data`；legacy 路径在 `:317-318` 明确拒绝离开安装根。§4 的 `<install parent>/workspace`（安装根之外）与现状及“uninstall 删除”模型冲突。
5. **`operon/remote/protocol.py:9-10`（现状：`VERSION=1`、128MiB）**：现有 wire 已有 `version` 整数与消息上限；§13 新增 `remote_protocol` 未命名空间化，且单流大包与 128MiB 上限矛盾。
6. **`operon/remote/handshake.py:26-70`（现状：三字段严格相等）**：校验 `version`/`protocol_version`/`operator_protocol` + capability，没有 `slot_abi`/`sandbox_schema`/`remote_protocol`/`capsule_sha256`；新增字段需破坏性升级，设计未给 downgrade/negotiation。
7. **`operon/remote/client.py:103-145`（现状：managed 精确 build）**：managed profile 下 `build_id` 由 `operon.build_identity.matches` 比较，不匹配 `RemoteError(code='stale_build')`；§2/§18 的“APP_VERSION 差异仅警告”只对非 managed 成立。
8. **`operon/remote/transfers.py:197-267`（现状：已有 chunk/resume）**：begin/chunk 带 receipt/partial/blob、quota/min-free、协商 `chunk_bytes`、offset 与可续 token；§13 的单流 PUT、§21“无 chunking”与现有实现及 §10 下载 resume 不一致。
9. **`operon/remote/server.py`（现状：无胶囊端点）**：只有 pool snapshot、environment cancel、op cancel 等；没有 capsule create/accept/status/return。§13 的远程面需要新服务器，不能按“现有 remote 扩展”估算 M1。
10. **`src/web/resource_api.py:131-139`、`:2049-2065` 与 `operon/resource_link.py:447`**：`link` 使用 `_link_roots` + `allowed_roots` 的宿主绝对路径；`library/seed/src/task/step/steps/resources.json:4-8` 的 `{"location":"/public/home/lihj/reference","name":"reference","unit":"tree"}` 没有 sha。§10/§18 的 portable capsule 无法验证 link 内容。
11. **`library/seed/src/task/step/steps/acf.py:7-9` 与 `src/task/step/base.py:9-10`**：算子继承 `src.task.step.base.Step`，使用 `src.task.context.Context`；`Context` 在 `src/task/context/base.py:20-41` 还有 `metadata`、`step_params`、`artifacts`、`written_outputs`、`output_validator`、`run_log`。§9 只复制 operator 包、§7 只保存三个 memory 字段，均不充分。
12. **`scripts/package_release.py:143-149`（现状：payload 含应用 `src`）**：发布 payload 目录为 `src`、`operon`、`operon_sdk`（`--with-library-seed` 为 legacy），与 §14/§15“payload 不含库、算子在胶囊”不一致；但算子又依赖 payload 中的 `src`，安装/升级路径没有定义“库版本如何进入胶囊”。

## 文档外仍需回答的问题

1. **规范化字节流**：`original_sha256` 究竟对 tar、tar.gz 还是解包文件树计算？排序、mtime、uid/gid、xattr、空目录、符号链接、硬链接如何处理？压缩/加密属于传输层还是内容层？
2. **信任模型**：远端是可信执行环境还是半可信？有没有 TLS/SSH、manifest 签名、租户隔离、静态加密？SHA 只解决完整性，不解决 authenticity，文档没有回答。
3. **容量与时限**：M1 允许的最大胶囊大小、文件数、单步时长、远端排队上限、取消生效 SLO 是多少？没有这些，§13/§21 的“M1”不可验收。
4. **workspace 所有权与 GC**：若按 §4 放在 install parent，谁创建/清理/配额？卸载时保留还是删除？多租户是否共享？`link` 指向的宿主路径由谁授权？
5. **应用 `src` 的稳定性契约**：`Step`/`Form`/`Context` 是否承诺跨 6.x 稳定？若不稳定，`SLOT_ABI` 如何覆盖？若稳定，为什么不把它放进 `operon_sdk`？
6. **算子状态契约**：谁负责实现 `export_state/import_state`？是否允许模块级全局、缓存、文件句柄、socket？不允许时如何检测？`memory.json` 的 schema 由谁拥有？
7. **link 资源的安全边界**：`allowed_roots` 是否包含 `/public/home/*`？远端是否允许胶囊读取同宿主其他租户数据？`portable` 胶囊遇到 link 是拒绝还是 dereference？
8. **平台矩阵**：M1 是否支持 Windows/WSL/macOS 远端？Python 3.11/3.12/3.13、free-threaded、musl 是否在内？跨平台胶囊是拒绝还是重建？
9. **回执的保留与证据力**：回执是否要签名/时间戳/防篡改存储？保留多久？卸载后是否仍可作为审计证据？`interrupted`/`corrupted` 由谁最终裁决？
10. **池的生命周期与并发**：池被 capsule 引用时能否 GC/重建？发布是否原子？多个 capsule 共享池时的隔离、配额与缓存一致性如何保证？

## 附：复核方法

- 两版文档逐节对照，记录所有状态/字段/哈希/写者描述；对不一致处标注章节。
- 代码抽查以“设计声称的能力是否已有实现”为标准，而不是以“是否有类似模块”为标准；重点看 `env_worker` 的导入闭包、`worker_environment` 的 `sys.path` 顺序、`remote` 的握手/传输、`Context` 的可变状态、`resources.json` 的 link 语义。
- 未执行测试；本报告的所有“未实现/冲突”结论均可由上述文件行号复核。若需 M1 准入，建议把 P0-01..P0-07、P0-10 作为 gate，并为 P0-06、P0-07、P0-08、P0-10 各写一个最小失败用例。
