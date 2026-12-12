# 回执状态协议 v1（中文译本）

## 结构图

```mermaid
stateDiagram-v2
    [*] --> queued
    queued --> running
    running --> succeeded
    running --> failed
    running --> cancelled
    queued --> withdrawn
    succeeded --> [*]
    failed --> [*]
    cancelled --> [*]
    withdrawn --> [*]
```

> 中文译本；规范性以同名英文冻结件 `docs/design/protocols/RECEIPT-STATE-v1.md` 为准，语义等价。
> 冻结日期：2026-12-10　源文件 sha256：e0b01eeae043ca2ae84d9eb756d2d7a3c7d00484ad1e4cadb2ed7fcd685428c2
> 译者说明：代码标识、路径、字段名、错误码、摘要常量保持英文原样；章节号与英文件一一对应。

状态：冻结（owner 于 2026-12-10 签署）。CAPSULE-MANIFEST-v1 的配套文件。

## 1. 文件

- `<executor tree>/data/history/runs/<run_id>/events.log`——仅追加的 JSONL，只由执行树写入，且**仅执行树可读**。owner 从不通过 executor 的 HTTP 接口轮询此文件；它从不接收未经请求的管理器（REMOTE-CAPSULE-v1 §10）。
- `<fixed-root>/workspace/sandboxes/<id>/.operon/control.json`——仅由拥有方应用写入：`{cancel_requested, epoch, reason, updated_at}`。原子替换。
- `<executor tree>/data/history/runs/<run_id>/anchor.json` `{capsule_id, epoch, head_seq, head_sha256, holder, updated_at}`。沙箱只保留 `control.json`。胶囊的 `identity.json` 记录位于 `<fixed-root>/workspace/.studio/capsules/<capsule_id>/`（CAPSULE-MANIFEST-v1）；它不属于回执目录。executor 公钥位于 `<fixed-root>/trees.json`。

## 2. 行结构

```
{v:1, seq, ts, epoch, origin, executor, node_id, executed_by, holder, step_id, attempt,
 state, input_sha256, output_sha256, tree_sha256, effect, prev_sha256, sha256, signature}
```

`sha256 = SHA256(JCS({v,seq,ts,epoch,origin,executor,node_id,executed_by,holder,step_id,
attempt,state,input_sha256,output_sha256,tree_sha256,effect,prev_sha256}) || prev_sha256)`。
`signature = base64(Ed25519(executor_private_key, JCS(the same line minus signature)))`；
密钥对在树安装时生成，公钥发布在 `trees.json` 中 executor 的 `tree_fp` 之下。`seq` 从 1 开始且连续；首个 `prev_sha256` 为 64 个零。缺失的摘要为空字符串。

`origin` 是提交该沙箱的 owner `tree_fp`；`executor` 是执行它的树；`node_id` 是 executor 选择的计算节点（整机路径下为空）。`executed_by` 指明产生该步骤结果的应用发行版与槽构建（即 executor 树自身的发行版/槽，绝不是 owner 的）；它在 `run_started` 及每条终态步骤行上都是必需的。`holder` 是 executor 树为拥有进程分配的运行时 id。

读取规则（规范性）：回执文件仅由其 `executor` 树读取。owner 树改为消费 executor 的已签名流：它用 `trees.json` 中 executor 的密钥验证 `signature`，只保留 `origin` 等于自身 `tree_fp` 的行，并忽略其他行。签名缺失或无效为 `receipt_signature_invalid`；executor 不在 `trees.json` 中为 `receipt_unknown_executor`；owner 试图打开该文件为 `receipt_reader_not_executor`。

## 3. 状态表

步骤状态（每行都携带 `step_id`）：

| 状态 | 写入方 | 合法前驱 | 终态 |
| --- | --- | --- | --- |
| `dispatched` | holder | 无 | 否 |
| `started` | holder | dispatched | 否 |
| `effect_begin` | holder | started | 否 |
| `effect_committed` | holder | effect_begin | 否 |
| `succeeded` | holder | started, effect_committed | 是 |
| `failed` | holder | started, effect_begin, effect_committed | 是 |
| `cancelled` | holder | dispatched, started | 是 |
| `interrupted` | holder | started, effect_begin | 是 |
| `recovery_required` | holder | effect_begin（无 committed） | 是 |
| `superseded` | application | 任意非终态 | 是 |

### 3.1 运行级事件

运行级行携带 `step_id: null`，且绝不在同一行中与步骤状态混用：

| 状态 | 写入方 | 含义 |
| --- | --- | --- |
| `run_started` | holder | 首行；携带 `executed_by`、`epoch`，并在 `input_sha256` 中携带胶囊的 `plan_sha256` |
| `run_completed` | holder | 最后一个步骤成功之后；携带最终 `tree_sha256` |
| `run_failed` | holder | 终态失败；`effect` 记录失败步骤 id |
| `run_cancelled` | holder | 在安全点遵从 `cancel_requested` |
| `run_superseded` | application | holder 不在时替代 `run_cancelled` 写入 |

运行行对整个运行而言是终态的，其后禁止再出现步骤行。恢复会忽略运行级行，但 `run_completed` 与 `run_failed` 除外，它们会结束该运行。

具有 `effects:"external"` 的步骤若达到 `interrupted`/`recovery_required`，禁止自动重新执行：恢复返回 `resume_unsafe_effect`，并要求显式 `retry|abandon|inspect`。

## 4. 写入方纪律

- 以 `O_APPEND` 打开 `events.log`；每次追加是对一整行的一次 `write()`，随后 `fsync(file)`；一批追加之后，`fsync(dir)`。
- 追加之前，holder 必须执行 epoch CAS：重新读取 `anchor.json`；若 `epoch != my_epoch` 或 `head_seq != last_seq` -> `receipt_epoch_conflict`，中止。
- executor 在追加并 fsync 一行之后推进 `anchor.json`。锚点是该文件的截断检测器，仅由 executor 维护。owner 从已验证的流中维护自己的历史状态；它从不写入该锚点。
- executor 仅在一行的 `prev_sha256` 与 `sha256` 固定之后才签署它；未带有效签名而写入的行，无论其位置如何都是无效的。
- 读取方忽略末尾的不完整行；若 `anchor.head_seq >` 最后解析的 `seq`，则回执为 `receipt_truncated`，且恢复必须仅使用锚点头部。

## 4.1 传输到 owner

owner 发出 `GET /api/v1/receipts/{run_id}?since_seq=<n>`，executor 从 n+1 起以 `receipt_delta{origin, executor, node_id, from_seq, to_seq, events[]}` 应答（仅本沙箱的行）；executor 从不推送，也从不回调；不存在槽状态流。同一个 delta 就是唯一的占用信号；没有单独的 `slot_state` 消息。`events[]` 包含 executor 存储的同一批已签名行。owner 仅在 executor 签名验证通过且 `origin` 等于自身 `tree_fp` 时才应用 delta；它把已确认的 `to_seq` 记录为历史游标。重连时从 owner 的游标继续；executor 从自己的存储重放。owner 的运行历史记录 `sandbox_id`、`origin`、`executor`、`node_id`、开始/结束时间、最终状态以及最后确认的 `seq`。

## 5. 租约与栅栏

租约由 executor 应用签发，绝不由 holder 进程签发：`{capsule_id, epoch, holder_id, executor_tree_fp, issued_at, ttl_seconds, control_epoch}` 持久化在 executor 树的运行历史中（`lease.json` 与 `events.log` 相邻）。租约以沙箱为单位，而非以机器为单位：不同的树可并发运行不同的沙箱。接管会递增 `epoch`（在锁文件下原子替换），且仅对 holder 已消失的 `interrupted` 租约合法。每行都携带 epoch；读取方必须拒绝任何 epoch 低于锚点 epoch 的行（`receipt_stale_epoch`）。因此，胶囊的重启副本无法追加：发生接管时其 epoch 已陈旧，未发生接管时其 `head_seq` 检查会失败。

`cancel_requested` 由 holder 在安全点遵从：步骤之间以及 `succeeded` 之前，绝不在写入中途。`cancelled` 由 holder 写入；若 holder 已消失，则由应用改写入 `superseded`。

## 6. 恢复算法（规范性）

1. 加载锚点；若锚点缺失且胶囊来自另一域：`receipt_unauthenticated`。
2. 取满足以下条件的最长行前缀：连续、哈希链接、epoch 有效，且 `seq <= anchor.head_seq`。
3. 按图顺序遍历每个步骤：若该前缀以终态 `succeeded` 结尾，且其 `output_sha256` 与对所声明输出的重新计算匹配 -> 跳过；否则执行。
4. 在每个检查点重新计算 `tree_sha256`，并与锚点头部比较。
5. 对于最后状态为 `effect_begin` 且没有 `effect_committed` 的 `external` 步骤，绝不重新运行，除非调用方显式传入 `retry_unsafe=true`。

## 7. 错误

`receipt_unauthenticated`、`receipt_truncated`、`receipt_epoch_conflict`、
`receipt_stale_epoch`、`receipt_signature_invalid`、`receipt_unknown_executor`、
`receipt_origin_mismatch`、`resume_unsafe_effect`、`lease_expired`、
`state_transition_invalid`。

## 8. 测试

CF-14（伪造回执；也包括由不同 executor 密钥签名的有效行）、CF-15（在 effect_begin/committed 之间杀死进程）、CF-16（两个写入方，一个陈旧 epoch）、CF-17（步骤执行期间进程重启：无 `started` 的 `dispatched` 可恢复；无 effect 的 `started` 绝不恢复 `external` 步骤）、CF-24（仅 executor 可读：executor 之外的树无法读取 `events.log`；owner 应用已签名的 `receipt_delta`，过滤 `origin`，拒绝伪造签名），以及各平台的撕裂行与 fsync 顺序测试。
