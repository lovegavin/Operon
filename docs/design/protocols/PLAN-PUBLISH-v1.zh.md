# 计划发布协议 v1（中文正本）

> **6.0.0 停用**：计划不再单独发布，作为胶囊/资产输入进入邮箱，保留为历史记录。

## 结构图

```
versions/<ver>-<tree_fp>/          ← 树：槽、算子、生态声明
        │  publish(scope, payload)
        ▼
<gateway>/pool/plans/<tree_fp>/<scope>/<sha[:16]>.json   ← 网关只记录
                                     <scope>/latest.json ← 最新指针
        ▲
        │  list / get / revoke（匿名只读）
   指令 INSTRUCTION-v1 按 (tree_fp, scope, sha?) 读取
```

> 中文正本；英文镜像 `PLAN-PUBLISH-v1.md` 与之语义等价，出现分歧以中文为准。
> 冻结日期：2026-12-11　英文源文件 sha256：46cb428803e53eebea148d1a1d2fb9b3db13552266dd17801ec2257f668fc16b
> 译者说明：代码标识、路径、字段名、错误码、摘要常量保持英文原样；章节号与英文件一一对应。

状态：冻结（owner 于 2026-12-11 签核）。与 INSTRUCTION-v1 配套。本协议在 2.5 签署之后冻结，
列于 `PROTOCOL-STATUS.md` 的“Additional protocols”，不改变 `freeze.json`。

## 0. 一套接口，没有本地/远端的二分

计划发布到**某个网关**。下列所有动词都面向一个网关；`gateway` 字段默认为字面量
`current`，由收到请求的网关解析为自身。对等网关只是“网关列表里的一个成员”。不存在
`target=self`，不存在 `remote_*` 专属动词，也不存在给对等方用的第二套 API：差异只在
网络传输的延迟与代价，那是实现细节，不是协议语义。

**树**拥有计划。网关从不创作计划内容，只记录各树发布的槽与资产声明（`tree_fp`），
并在指令到来时原样提供。

## 1. 计划对象

```json
{
  "schema": "plan/1",
  "plan_id": "3f1c.../asset/8d2e...",
  "tree_fp": "3f1c...",
  "scope": "asset",
  "plan_sha256": "<64 位小写 hex>",
  "created_at": "2026-12-11T09:00:00.000000+00:00",
  "created_by": "tree",
  "expires_at": "2026-12-18T09:00:00.000000+00:00",
  "notes": "",
  "revoked_at": null,
  "payload": {"assets": [], "slots": {}}
}
```

- `plan_id` 为 `<tree_fp>/<scope>/<plan_sha256[:16]>`。短 id 指向一个版本；完整摘要
  始终以 `plan_sha256` 给出。
- `payload` 是声明式正文，形状由 scope 定义；本协议只规定信封、大小上限与摘要规则。
- `stale`（布尔）在读取时计算：`expires_at` 存在且不晚于当前时刻。它从不作为权威状态
  落盘。
- `revoked_at` 只写一次；已撤销版本仍可读取以留审计，但永不作为 `latest`，也永不被
  指令接受。

### 1.1 scope

| scope | 声明方 | 使用方 |
| --- | --- | --- |
| `asset` | 树 | `asset.install`、`asset.query` |
| `capsule-init` | 树 | `capsule.pack` |
| `capsule-run` | 树 | `capsule.run` |

一条指令的 op 唯一对应一个 scope；用别的 scope 的计划发起指令是 `plan_scope_mismatch`。

## 2. 身份、版本与最新指针

- 版本按内容寻址：同一 `(tree_fp, scope)` 可**同时**保存多个版本，每个
  `plan_sha256` 一个文件。重复发布相同内容是幂等的，返回已存记录。
- `latest` 是 `(tree_fp, scope)` 内的指针：按 `created_at` 取最近的存活版本。撤销或
  过期当前指针所指版本时，指针回退到剩余存活版本中最新的一个；若一个不剩，指针被
  删除，不带 sha 的 `GET` 报 `plan_not_found`。
- `latest` 是便利，不是钉住。指令若不能容忍漂移，应显式钉 `plan_sha256`；也可以只写
  逻辑 id `<tree_fp>/<scope>`，表示“网关执行时的 latest”。

## 3. `publish`

请求：`tree_fp`、`scope`、`payload`（对象），可选 `ttl_seconds`、`plan_sha256`、
`notes`、`created_by`。

- 网关对 `payload` 的规范 JSON 编码（UTF-8、键排序、无空白）计算 `sha256`，并以此摘要
  落盘该版本。
- 若提供 `plan_sha256`，它必须等于计算结果，否则 `plan_sha_mismatch`。
- `ttl_seconds = 0`（或缺省且网关默认为 0）表示“不过期”；正值令
  `expires_at = created_at + ttl`。
- 对同一 `(tree_fp, scope)` 重复发布相同内容，返回已有记录；对已撤销版本重发是
  `plan_revoked`。
- 发布权属于树：网关只接受来自已认证的树或 pool token 的发布，且**不得**代拟计划内容。

## 4. `list` 与 `get`

- `list` 支持可选 `tree_fp`、可选 `scope`、`include_stale`（默认假），返回版本列表，
  并按 `(tree_fp, scope)` 分组给出 `latest` 指针。顺序不作规定，客户端按 `created_at`
  排序。
- `get` 以 `(tree_fp, scope, sha)` 定位一个版本，`sha` 为完整摘要或其 16 位前缀；省略
  `sha` 时定位 `latest`。
- 读取已过期版本是 `plan_stale`，除非带 `include_stale`；读取不存在的版本是
  `plan_not_found`。
- 读取匿名且只读：计划与它所在的网关同样公开，无需会话、token 或树身份。

## 5. `revoke`

`revoke(tree_fp, scope, sha?)` 撤销一个版本（未给 sha 时撤销 `latest`）。撤销是幂等的。
记录留在磁盘上并带 `revoked_at`，被排除出 `latest`，针对它的指令以 `plan_not_found`
失败（计划已不存在，而不是仅仅过期）。

## 6. 过期

- 过期是推导出来的，不是写出来的：`expires_at <= now` 即 stale。
- `expire`（维护动作）清扫 stale 版本并修复悬空指针，返回被退场的 `plan_id` 列表。它是
  可选的——读取与发指令本来就把 stale 版本当 stale 处理。
- 钉住的指令遇到 stale 版本报 `plan_stale`，且**不得**回退到别的版本。补救是显式的：
  重新发布，或对当前版本重新发指令。

## 7. 限制与校验

- `payload` 必须是 JSON 对象，其规范编码不得超过 262144 字节（256 KiB）；超出为
  `plan_payload_too_large`。
- `tree_fp` 与 `scope` 必须匹配 `[A-Za-z0-9][A-Za-z0-9._+-]{0,127}`；路径分隔符、`.`、
  `..` 一律拒绝（`plan_invalid`）。
- `plan_sha256` 若提供，必须是 64 位小写 hex。
- 数值必须有限；NaN/Infinity 被规范编码器拒绝。

## 8. 错误码

| 错误码 | 含义 |
| --- | --- |
| `plan_not_found` | 无此版本，或已被撤销 |
| `plan_stale` | 所寻版本已过期 |
| `plan_sha_mismatch` | 给定摘要与载荷或已存版本不符 |
| `plan_payload_too_large` | 规范载荷超过 256 KiB |
| `plan_invalid` | tree_fp/scope/sha 形状非法，或载荷不是对象 |
| `plan_revoked` | 试图在已撤销版本上重发 |

HTTP 传输：成功 `200`；`plan_not_found` 用 `404`；`plan_sha_mismatch`/`plan_revoked`
用 `409`；其余计划错误用 `400`。错误体为
`{"error": {"code", "message", "details?"}}`。

## 9. 一致性

满足以下各条即一致：相同载荷产生相同 `plan_sha256` 且重复发布幂等；同一
`(tree_fp, scope)` 下多版本并存；`latest` 在 publish/revoke/expire 之间遵守指针规则；
匿名 `list`/`get` 无需凭据即可用；指令能按 sha 钉住版本并观察到 `plan_stale` 而不是
静默回退。

## 10. 版本演进

后续修订可增加字段，读取方必须忽略未知字段。删除字段、改变摘要规则或改变指针语义，
必须升新协议版本。
