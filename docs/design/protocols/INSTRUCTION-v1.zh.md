# 指令协议 v1（中文正本）

> **6.0.0 停用**：本协议被「邮箱计划类型」取代，保留为历史记录；新实现不得使用指令信封。

## 结构图

```
树 A ──publish──► 网关 G（计划池）          树 B ──publish──► 网关 G
                      │
 调用方 ──issue(op, plan_id, sha?, target_gateway=current)──► G
                      │ 1. 解析计划（最新 / 钉 sha）
                      │ 2. 选网关（current = 自身；其它 = 列表成员）
                      │ 3. 按槽清单选树（永远落到树）
                      ▼
                  树 X ──执行──► runs/<run_id>/receipt.json
                      │
 调用方 ◄──一次回应 {status, result_ref, error} ◄── 树 X
```

> 中文正本；英文镜像 `INSTRUCTION-v1.md` 与之语义等价，出现分歧以中文为准。
> 冻结日期：2026-12-11　英文源文件 sha256：e9a8522b7032c5524222a8c408c19096ecb2ca23552b73a61d89f957bef09264
> 译者说明：代码标识、路径、字段名、错误码、摘要常量保持英文原样；章节号与英文件一一对应。

状态：冻结（owner 于 2026-12-11 签核）。与 PLAN-PUBLISH-v1 配套。本协议在 2.5 签署之后
冻结，列于 `PROTOCOL-STATUS.md` 的“Additional protocols”，不改变 `freeze.json`。

## 0. 一套接口，没有本地/远端的二分

指令发往**某个网关**。`target_gateway` 默认为字面量 `current`，由收到请求的网关解析为
自身；其它值只能命名该网关列表里的成员。被点名的网关随后是在自己的树上执行还是转发，
是内部路由细节：不存在 `target=self`，不存在 `remote_*` 专属动词，也不存在对等方专用
API。传输代价是提示，不是协议分支。

## 1. 一次请求，一次回应

指令是小的、一次性的请求。它不是可调度的对象，不是订阅，也**不是回执**。发起即返回
一次回应，交互到此结束：

- **计划**（`PLAN-PUBLISH-v1`）是长期对象：多版本、最新指针、可钉摘要、有 TTL；
- **指令**是引用某个计划版本、只被回答一次的请求；
- **回应**就是那次回答（`status`、`result_ref`、`error`）；
- **回执**只在执行侧产生，是 `runs/<run_id>/receipt.json` 文件。客户端**不得**把指令
  回应当作回执，实现也**不得**臆造客户端回执。

## 2. 请求

```json
{
  "schema": "instruction/1",
  "op": "capsule.run",
  "plan_id": "3f1c.../capsule-run",
  "plan_sha256": null,
  "target_gateway": "current",
  "idempotency_key": "build-2026-12-11-a",
  "requested_by": "operator",
  "payload": {"capsule_id": "cap-0123456789abcdef"}
}
```

| 字段 | 必填 | 规则 |
| --- | --- | --- |
| `op` | 是 | `asset.install`、`asset.query`、`capsule.pack`、`capsule.run` 之一 |
| `plan_id` | 是 | `<tree_fp>/<scope>`（执行时的最新）或 `<tree_fp>/<scope>/<sha[:16]>`（钉住） |
| `plan_sha256` | 否 | 完整 64 位摘要；给出时必须等于解析出的版本，否则 `plan_sha_mismatch` |
| `target_gateway` | 否 | `current`（默认）或接收网关已知的网关 id/profile |
| `idempotency_key` | 否 | 8-128 位 `A-Za-z0-9._:-`；省略时自动生成（`auto-...`） |
| `payload` | 否 | JSON 对象，规范编码不超过 4096 字节（4 KiB） |
| `requested_by` | 否 | 供审计的发起方标识 |

计划的 `payload` 承载声明式内容；指令 payload 承载逐次取值，键冲突时以指令为准。指令
**不得**被用来夹带计划正文：计划缺失或过期时指令失败，绝不回退到另一个计划。

## 3. 路由：先网关，再按槽选树

1. 网关解析 `target_gateway`。`current` 即自身；其它值必须是已知的网关成员（否则
   `gateway_unreachable`，details 带 `known` 列表），该成员收到的是去掉 target 的同一
   条指令。
2. 在执行网关上，按 op 解析它需要的计划 scope：`asset.*` 需要 `asset`，
   `capsule.pack` 需要 `capsule-init`，`capsule.run` 需要 `capsule-run`。
3. 网关选出**报告了所需槽能力**的树。槽是树自带的
   （`versions/<ver>/slots/<abi>/<slot_version>/`）；网关只记录各树上报的槽清单，并据
   此选择。
4. 路由永远落到树。网关从不自己执行胶囊或资产工作。

选择规则：

- **运行时（`capsule.run`）不可指定版本。** 胶囊自带要求（生态槽、可执行文件、网络）；
  网关选一棵声明槽满足要求、且槽版本可用的树，优先最新可用槽版本。用户能选**网关**，
  不能选树，也不能选版本。
- **打包（`capsule.pack`）可以钉槽版本**，因为打包是面向已知运行时的，但仍然**不能钉
  树**：网关挑拥有该槽版本的树。找不到匹配时错误为 `no_capable_tree`，details 带可用
  槽版本列表；实现**不得**静默降级到别的版本。
- `asset.*` 选发布该资产计划的树。

## 4. 操作

| op | 计划 scope | 版本钉法 | 结果 |
| --- | --- | --- | --- |
| `asset.install` | `asset` | 计划可钉可最新 | installed/skipped/failures 计数，`result_ref` 为 `assets/<plan_id>` |
| `asset.query` | `asset` | 计划可钉可最新 | 查询到的资产记录 |
| `capsule.pack` | `capsule-init` | 计划可钉可最新；可选 `payload.slot_version`、`payload.slot_abi` | 构建出的胶囊摘要，`result_ref` |
| `capsule.run` | `capsule-run` | 计划可钉可最新；**绝不**钉槽版本 | `run_id`、运行状态，`result_ref` 为 `runs/<run_id>` |

实际使用的槽以 `slot: {slot_abi, slot_version}` 回报；若该 op 不针对单一槽，则改为返回
所选树的槽清单 `slots`。

## 5. 回应

成功：

```json
{
  "schema": "instruction/1",
  "status": "ok",
  "instruction_id": "ins-0123456789abcdef",
  "op": "capsule.run",
  "plan_id": "3f1c.../capsule-run/8d2e...",
  "plan_sha256": "<64 位 hex>",
  "gateway": "current",
  "tree_fp": "3f1c...",
  "slot": {"slot_abi": "operon.capsule/1", "slot_version": "2.1.0"},
  "result_ref": "runs/run-0123456789abcdef",
  "issued_at": "2026-12-11T09:00:00.000000+00:00",
  "result": {"run_id": "run-0123456789abcdef", "status": "succeeded"}
}
```

`result` 仅在规范编码不超过 8192 字节时内联；否则回应带 `result_omitted: true`、
`result_bytes` 与供取回的 `result_ref`。**任何情况下都不含回执。**

失败：

```json
{"schema": "instruction/1", "status": "error",
 "error": {"code": "plan_stale", "message": "...", "details": {}}}
```

## 6. 幂等

- 网关把每条已发指令按 `idempotency_key` 记录 24 小时。
- 同一 key 配同一有效请求（op、计划 id、所钉 sha、目标网关、payload）重放，返回**同一个
  回应**，包括相同的 `instruction_id` 与 `result_ref`；不会重复执行。
- 同一 key 配不同请求是 `idempotency_conflict`；details 指出原请求的 `op`/`plan_id`/
  `issued_at`。
- key 在 24 小时后过期；此后该 key 重新可用，重放会重新执行。

## 7. 错误码

| 错误码 | 含义 |
| --- | --- |
| `plan_not_found` | 计划版本不存在或已撤销 |
| `plan_stale` | 计划版本已过期；请重发或钉别的版本 |
| `plan_sha_mismatch` | 所钉 `plan_sha256` 与解析出的版本不符 |
| `plan_scope_mismatch` | 计划的 scope 不服务该 op |
| `no_capable_tree` | 没有树报告所需槽；details 列出可用槽版本 |
| `gateway_unreachable` | 所指网关不在列表内，或没有应答 |
| `idempotency_conflict` | key 被用于不同请求 |
| `instruction_payload_too_large` | payload 规范编码超过 4 KiB |
| `operation_unknown` | `op` 不在操作集合内 |
| `instruction_invalid` | 字段形状非法，或胶囊声明不可用 |
| `instruction_failed` | 所选树执行失败 |

HTTP 传输：成功 `200`；`plan_not_found`/`no_capable_tree`/`gateway_unreachable` 用
`404`；`plan_stale`/`idempotency_conflict` 用 `409`；其余指令错误用 `400`。错误体为
`{"error": {"code", "message", "details?"}}`。

## 8. 一致性

满足以下各条即一致：发指令在执行前先校验计划；`current` 解析为发起网关本身，客户端看不到
本地/远端特例；运行选择不接受版本钉，打包接受槽版本钉但仍拒绝钉树；能力缺失时给出
`no_capable_tree` 与可用版本而非静默降级；同一 key 在 24 小时内重放返回完全相同回应；
回应从不被当作回执呈现。

## 9. 版本演进

后续修订可增加字段，读取方必须忽略未知字段。改变操作集合、钉法规则或幂等窗口，必须升
新协议版本。
