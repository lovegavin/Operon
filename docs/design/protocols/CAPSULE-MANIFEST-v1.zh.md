# 胶囊清单协议 v1（中文译本）

## 结构图

```
operon-capsule/
├── capsule.json          身份：capsule_id、计划摘要、创建者
├── graph.json            图：节点、端口、pin
├── operators/            用到的算子切片（按 id + 版本）
├── inputs/               输入引用清单
├── assets/               asset-plan.json 与已物化文件
└── runs/<run_id>/           运行树：结果、回执、日志
```

> 中文译本；规范性以同名英文冻结件 `docs/design/protocols/CAPSULE-MANIFEST-v1.md` 为准，语义等价。
> 冻结日期：2026-12-10　源文件 sha256：47c2ef2437680bd7709667288973b8c338bbe7148bef139115a03f352db6ccee
> 译者说明：代码标识、路径、字段名、错误码、摘要常量保持英文原样；章节号与英文件一一对应。

状态：冻结（owner 于 2026-12-10 签署，D6）；修订 2.5a（2026-12-11）新增结果胶囊（第 9 节，见文末修订说明）。规范性用语：必须 / 禁止 / 应当。
范围：胶囊身份、路径文法、规范编码与校验预期。
在本规范以及 RECEIPT-STATE-v1、SLOT-ABI-v1、REMOTE-CAPSULE-v1 与 ASSET-MANIFEST-v1 全部签署之前，任何实现均不得启动（设计文档第 22 节）。

## 1. 两棵树

胶囊恰好有两棵树。

- **计划树（不可变）。** 步骤运行时所需的一切：`manifest.json`、`graph.json`、`inputs/**`、`operators/**`、`environment.lock.json`、`params/**`。步骤禁止在此写入。SDK 不属于计划树：它由槽拥有（SLOT-ABI-v1 第 1 节），清单仅记录其所需摘要。
- **运行树（可变）。** `runs/**`（步骤输出、步骤内存）、`tmp/**`。
- **控制区（非内容）。** `.operon/control.json`、`.operon/locks/**`。已签名回执链的锚点位于执行树的 `data/history/runs/<run_id>/`（RECEIPT-STATE-v1 §1），且禁止随胶囊传输。运行树可以——而返回的结果胶囊（第 9 节）必须——在 `runs/<run_id>/receipt.json` 处为每个运行携带恰好一份交付副本（结构定义 `capsule-run-receipt/1`）。该副本是交付记录，而非锚点：它未签名，被排除在 `tree_sha256` 之外，也从不属于 `plan_sha256`。

## 2. 摘要（恰好五个，含优先级）

| 名称 | 计算对象 | 存储位置 | 权威用途 |
| --- | --- | --- | --- |
| `plan_sha256` | 计划树，按 CAPSULE-PATH-v1 规则 | 胶囊之外 | 身份 |
| `content_sha256` | 计划树，在观测时重新计算 | 身份记录 | 观测 |
| `archive_sha256` | 磁盘上的 tar.gz 字节 | 身份记录、传输 | 仅传输 |
| `tree_sha256` | 计划树 + 运行树（检查点） | 回执/锚点 | 进度 |
| `step_sha256` | 单个步骤声明的输出 | 回执 | 恢复 |

`capsule_id` 必须是字符串 `sbx1_` 后接 `plan_sha256`（小写十六进制）；它由推导得出，永不存储。

`manifest.json` 禁止包含 `capsule_id`、`plan_sha256`、`content_sha256`、`archive_sha256` 或任何关于自身的摘要。身份由推导得出，永不自我声明；由创建应用拥有的身份记录（第 3 节）持有预期值。

## 3. 身份记录（预期值位于胶囊之外）

应用在构建或导入时（原子地）写入 `<workspace>/.studio/capsules/<capsule_id>/identity.json`：

```
{schema:"capsule-identity/1", capsule_id, plan_sha256, archive_sha256, size,
 created_at, created_by, trust:"built-local"|"imported"|"returned", slot_abi}
```

校验将重新计算的 `plan_sha256` 与该记录比较。`.sha/` 目录已废除：任何预期值都不得存储在胶囊内部。

## 4. 校验点（失败即拒绝）

1. 在胶囊被打开以执行之前。
2. 每个步骤执行之前：重新计算该步骤的算子切片、`params/<step>` 与 `inputs/<step>` 的计划摘要；不匹配 -> `capsule_identity_mismatch`。
3. 在 `import_capsule` / `capsule.return` 之后：重新计算；`returned` 胶囊若其计划摘要与发送方记录的值不同，必须拒绝（`capsule_content_violation`），绝不允许“带警告接受”。
4. 结果胶囊返回之后（第 9 节）：计划摘要必须等于构建方在提交前记录的身份值；每个返回的运行树必须在排除回执后重新计算哈希并等于其 `tree_sha256`；每个已记录输出都必须匹配；运行树缺失、不完整或不匹配的，以 `capsule_return_invalid` 拒绝。失败即拒绝。

信任级别如实反映来源：`built-local` 是唯一无需外部认证即可信任的级别。`returned` 是不可信输入；`imported` 需要用户明确确认，并照此记录。

## 5. CAPSULE-PATH-v1（路径文法）

每个条目名称必须同时满足以下全部条件：

- UTF-8 编码，NFC 规范化，不含 NUL，不含反斜杠，不含驱动器前缀，不以 `/` 开头；
- 组成部分不得为 `.` 或 `..`；不得有空组成部分；每个组成部分至多 240 字节，总计至多 1200 字节；
- 不得使用 Windows 保留名称（`CON`、`PRN`、`AUX`、`NUL`、`COM1..9`、`LPT1..9`），无论是否带扩展名；不得以点或空格结尾；任何组成部分不得含 `:`；
- 不得有任何条目经 NFC 大小写折叠后的路径与另一条目冲突（对所有条目种类都检查，包括在文件系统不区分大小写的 Windows 上）；
- 仅允许普通文件与目录。符号链接、目录联接、硬链接、设备、套接字、稀疏文件与备用数据流一律拒绝（`capsule_path_rejected`）；
- 文件模式规范化为常量 0644；可执行位不属于胶囊身份，因此在 Windows、Linux 或网络挂载上构建的胶囊摘要相同。setuid/setgid/sticky 位被忽略，且禁止被实体化。

## 6. 规范编码

清单与身份记录使用 RFC 8785 JCS。重复键属于错误（`manifest_duplicate_key`）。摘要为 SHA-256 小写十六进制。

计划摘要为：

```
H( "CAPSULE-MANIFEST-v1\n" ||
   concat( for entry in entries sorted by path bytes:
             path || "\0" || type || "\0" || mode || "\0" || sha256(content) || "\n" ) )
```

其中 `type` 为 `f` 或 `d`，文件模式为常量 `0644`，目录模式为 `0755d`，目录携带其子项列表条目的摘要（`d:<count>`），排序按 NFC 编码路径逐字节进行。归档携带相同的常量模式，因此解压后的计划在任何主机上都能重新计算出与发送方相同的摘要。

## 7. manifest.json（不含自身的摘要）

```
{schema:"capsule-manifest/1", capsule:{created_by, created_at, tool_version},
 graph_sha256, steps:[{step_id, operator, operator_sha256, params_sha256,
 inputs_sha256, effects:"pure"|"idempotent"|"external"}],
 slots:[{slot_abi, min_slot_version, platform}], sdk:{required_sdk_sha256},
 environment_lock_sha256,
 required_slots:[{slot_abi, min_slot_version, platform}],
 required_dependencies:["<dependency id>"], required_resources:["<resource id>"]}
```

`effects` 由算子目录声明，并在构建时复制到此处；回执状态机（RECEIPT-STATE-v1）使用它。`required_sdk_sha256` 是一项要求，而非随附的树：接收方必须提供一个 `sdk/` 树哈希与之相等的槽，否则为 `needs_slot`。`required_slots`、`required_dependencies` 与 `required_resources` 是胶囊声明的需求：构建时从 slots 参数与 `environment.lock.json` 推导它们；准入在提交时校验它们，并以 `needs_slot` / `dependency_not_available` / `resource_unavailable` 拒绝。它们是声明，不是 executor 已安装的证据：沙箱初始化从不校验它们。

## 8. 测试向量（必须位于 `tests/fixtures/protocols/`）

- V1：空清单 + 一个 0644 文件 -> 在 Windows 与 Linux 上摘要稳定。
- V2：两个条目 `A.txt` / `a.txt` -> 在每个平台上均为 `capsule_path_rejected`。
- V3：macOS 创建的 NFD 名称 -> 规范化后被接受，摘要与按 NFC 构建的孪生件相等。
- V4：含 `..` 的 PAX 长名称 -> `capsule_path_rejected`。
- V5：算子被修改，无 `.sha` 的胶囊未变 -> `capsule_identity_mismatch`。

## 9. 结果胶囊（返回）

*结果胶囊*是同一胶囊在另一棵树上运行之后的形态：构建方提交它，executor 运行它，构建方在提交它的会话内将结果拉回。executor 从不回连构建方。

1. **计划树不变。** 结果胶囊保持 `capsule_id = sbx1_<plan_sha256>`。executor 禁止在 `plan/` 下写入任何内容；返回归档的计划摘要必须等于构建方在提交前记录的身份值。
2. **运行树随件返回。** 归档在 `runs/<run_id>/` 下携带运行树，内容与它们在 executor 上的原样完全一致，每个运行在 `runs/<run_id>/receipt.json` 处有一份交付副本（结构定义 `capsule-run-receipt/1`：`run_id`、`status`、`outputs[]`、`records`、`tree_sha256`）。构建方必须在排除回执的情况下重新计算 `tree_sha256`，并重新检查每个输出摘要。
3. **锚点留在 executor。** `runs/<run_id>/receipt.json` 是交付副本，不是已签名链：权威锚点仍是 executor 的 `data/history/runs/<run_id>/`（RECEIPT-STATE-v1 第 1 节）。executor 有应答时，`remote receipt` 读取锚点；否则构建方回退到该副本。
4. **归档摘要。** `archive_sha256` 针对包含计划树与所返回运行树的 tar.gz 计算，因此覆盖两者。`plan_sha256` 仅针对计划树计算，且在有运行被加入时禁止改变。
5. **身份。** 构建方以 `trust="returned"` 导入结果，并将 executor 名称与 job id 记录为其来源。返回胶囊的计划摘要与已记录值不同的，为 `capsule_content_violation`；无法校验的运行树为 `capsule_return_invalid`。
6. **限制。** executor 拒绝返回大于 64 MiB 的归档（`archive_too_large`，HTTP 413）。禁止截断归档或静默丢弃运行内容。
7. **单向。** 返回由构建方拉取（先 `capsule_archive`，再 `operon remote capsule-fetch`），绝不是回调、webhook、轮询循环或来自 executor 的反向 SSH。

## 修订说明

- **2026-12-11 修订。** 第 1 节不再一概禁止胶囊内的回执产物：已签名回执锚点仍位于执行树的 `data/history/runs/<run_id>/` 中，而运行树必须在 `runs/<run_id>/receipt.json` 处携带一份交付副本，以便返回的结果胶囊可离线审计。新增章节为结果胶囊：计划树不变、运行树返回、`trust="returned"`、64 MiB 归档上限、单向拉取。RECEIPT-STATE-v1 未变。
