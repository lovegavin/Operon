# 远程胶囊协议 v1（中文译本）

> **6.0.0 归并**：已并入「远程根交换协议」（operon.remote-root），作为胶囊交换分册。

## 结构图

```mermaid
sequenceDiagram
    participant O as owner
    participant E as executor
    O->>E: capsule.put（清单 + 内容摘要）
    E-->>O: 接受 / 拒绝（版本或槽 ABI 不符）
    O->>E: run.submit
    E->>E: 入队、校验、执行
    O-->>E: 轮询 inventory（只读，不产生回执）
    O->>E: run.fetch（结果）
    E-->>O: 结果胶囊 + 回执事件
```

> 中文译本；规范性以同名英文冻结件 `docs/design/protocols/REMOTE-CAPSULE-v1.md` 为准，语义等价。
> 冻结日期：2026-12-10　源文件 sha256：bd46547e3b23919f00ba8fc868960e3c2f080691ed7709e542cd78cc1d261f44
> 译者说明：代码标识、路径、字段名、错误码、摘要常量保持英文原样；章节号与英文件一一对应。

状态：冻结（owner 于 2026-12-10 签核）。与 CAPSULE-MANIFEST-v1、RECEIPT-STATE-v1、SLOT-ABI-v1 及 ASSET-MANIFEST-v1 配套。

## 1. 传输通道（两条通道均已存在；不新增 HTTP 端点）

- **控制通道** —— 在既有分帧 RPC（`operon/remote/protocol.py`，`VERSION=1`）之上的短请求/响应，使用独立连接，使长达数小时的 `run` 无法阻塞取消（控制通道不使用 `remote/client.py` 的串行桥）。
- **数据通道** —— 既有 `TransferStore`（`operon/remote/transfers.py`）：`transfer_begin{sha256,size,max_bytes,expires_at}` -> `transfer_put(offset,bytes)` -> `transfer_store`。不存在 8 GiB 的单条消息；各分片都保持在帧限制之内。

胶囊是一个普通归档，以一个或多个可续传分段传输。远程 `run` 绝不会通过单条 JSON 消息接收胶囊。

## 2. 握手与接受令牌

`capsule.accept` 请求：`{protocol_major, capsule_schema, slot_abi, required_sdk_sha256,
app_version, capsule_id, plan_sha256, archive_sha256, size, entries, required_assets[],
executor_tree_fp, node_id, expires_at}`。`executor_tree_fp` 显式选择执行树（接收方必须是该树）；`node_id` 选择该树上的计算节点，整机路径时为空。executor 以自己的树身份作答，返回 `tree_fp`、`app_version`、`slot_abi`、`slot_version`、`sdk_sha256`、`env_score`、`compute_score`，以及它在 `trees.json` 中发布的节点列表；owner 绝不提供槽或解释器。接收方必须已持有某个槽，其 `sdk/` 树哈希等于 `required_sdk_sha256`；否则返回 `needs_slot`，并且绝不从胶囊中导入 SDK 代码。
接收方以一个一次性令牌作答：

```
{token_id, capsule_id, plan_sha256, archive_sha256, size, max_segments,
 chunk_plan, expires_at, session_binding}
```

`session_binding = HMAC-SHA256(session_key, token_id || plan_sha256 || size)`；它对调用方可见，但只有持有会话密钥的对端才能在同一已认证会话上验证，且限于单租户可信远程。令牌在最后一个分段存储时被消耗；再次使用即 `accept_token_invalid`。

预留：在第一个分段之前，接收方在其配额台账（持久化，按到期时间清扫）中预留 `size` 字节与 inode 估算值。超出配额 -> `reservation_conflict`。

### 2.1 代理执行与评分

当提交应用（owner）不是执行树时，该调用即为代理执行。owner 通过平台 API 获取对等树（含 `tree_fp`、`app_version`、`env_score`、`compute_score`、`nodes` 的树列表），并提交指名 `executor_tree_fp` 与可选 `node_id` 的 `capsule.accept`；executor 使用自己的槽、解释器与资产库，绝不使用 owner 的。当 owner 未指名 executor 时，按设计文档 7.4 节的顺序选择（`compute_score` 最高，其次 `env_score`，再次最近一次成功）。

`env_score` 为该树的 `100 * ready/target` 个环境（target 为 0 时取 0）；`compute_score` 为最高的单节点余量或整机余量，取值 0–100，由空闲 CPU/内存/磁盘相对于沙箱申报的需求计算。评分随树心跳发布，且仅为建议性的：executor 在接受之前重新检查容量，节点满载时返回 `reservation_conflict`。

executor 产出的回执携带 `origin` = owner tree_fp、`executor` = executor tree_fp、可选 `node_id`，以及 executor 的签名；owner 按自己的 `origin` 过滤并验证签名（RECEIPT-STATE-v1 第 2 节）。池仅是准入服务：它校验胶囊、通过 executor 调度下载/解压、分配槽/队列并提供状态；它绝不执行任务，其解释器只运行管理逻辑。

### 2.2 目标集合与本机目标

派发目标集合 = 所有已连接网关 ∪ {自身}。目标为自身表示本地执行：不发出网络包，直接在本根按 slot ABI、版本与能力选择最优执行树，回执沿同一路径返回；它不是错误，也不是需要拒绝的特殊情况。

树只执行池派发的任务，不直接运行胶囊：CLI、HTTP、UI、MCP 的胶囊 run 入口都只是池的客户端，由池解析目标、选出执行树后再落到树上执行。

本机客户端（Studio、CLI、旧版树进程）可以通过 loopback 连接自己的 pool 网关；树只作为网关客户端，树之间仍不直接互连。

本地自派发不是自连接：它只是同一进程内按上述规则选树并执行，不建立到任何网关的网络连接，因此不属于 transport 层的 peer 自登记问题。

## 3. ADAPTIVE-TRANSFER-v1

1. 探测：`transfer_probe` 返回 1 MiB 样本以及接收方的实测速率。
2. 规划：当 `size < 32 MiB`、实测速率 < 4 MiB/s 或 RTT > 300 ms 时使用单流。否则取 `segments = clamp(ceil(size / 64 MiB), 2, 8)` 与 `chunk = ceil(size / segments)`。分段方案（含 `segments`）封存在接受令牌中：接收方最多分配 `max_segments` 条通道，且恰好分配 `size` 字节。无法同时满足这两个约束的方案在第一个分段之前即被拒绝（`transfer_plan_invalid`），绝不通过静默突破帧限制来处理。
3. 传输过程中，每个打开的分段每 2 s 采样一次。若某分段连续两次采样低于中位速率的 30 %，或连续 10 s 无进展，则将其未读尾部重新入队（`range` 续传），由最快的空闲通道接管。当剩余尾部小于 4 MiB 时关闭通道。
4. 每个分段在存储时以 sha256 校验；拼装后的归档以 `archive_sha256` 校验。不匹配时只重新获取失败的那个分段。
5. 续传：接收方持久化分段映射；续传的传输只重开缺失区间（`Range`/偏移），绝不重传整个归档。

理由与限制依据 NDM 风格动态分段模型：从 2–4 条通道慢启动，仅在实测吞吐受单连接限制时才增加；通道过多会输给 TCP 慢启动与按 IP 的限速。

## 4. 解压（沿用既有安全解压规则）

接收方解压到 `tmp/<token_id>/`，之后才原子重命名。要求：

- `CAPSULE-PATH-v1`（CAPSULE-MANIFEST-v1 第 5 节）：NFC、casefold 唯一、无重解析点、无链接/设备/ADS；拒绝重复项与 PAX 覆盖；
- 基于 dirfd 的相对 `openat(O_NOFOLLOW)`，每次处理一个路径组件；绝不使用 `tar.extractall`；
- 限制：条目数 <= 200,000；未压缩大小 <= 声明大小的 4x；压缩比 <= 100；单文件 <= 1 GiB；总量 <= 预留中的 `max_bytes`；
- 校验解压出的 plan 摘要等于 `plan_sha256`；不匹配则删除隔离目录并以 `capsule_identity_mismatch` 失败。

## 5. 返回与内容校验

接收方重新计算并随胶囊返回 `{plan_sha256, content_sha256, tree_sha256, receipt_events}`。发送方必须校验返回的 plan 摘要等于其原始值；不一致即为 `capsule_content_violation`，该胶囊被隔离为不可信。返回的胶囊为 `trust:"returned"`，在用户确认且 plan 摘要与本地身份记录一致之前，禁止在本地执行。

## 6. 取消

在控制通道上发送 `capsule.cancel{capsule_id, holder_id, epoch}`。holder 在步骤之间的下一个安全点写入 `cancel_requested`，并随胶囊返回 `cancelled`。2 倍 TTL 内无应答 -> `holder_lost`；发送方递增 epoch 并可回收；此后返回的胶囊为 `recovery_required`，用于本地恢复。

## 7. 胶囊所需的资产条目

胶囊只列出所需的资产 id。接收方从自己已签名的 `ASSET-MANIFEST-v1` 条目中解析它们；其清单中不存在的任何资产即为 `needs_assets`（绝不从胶囊中的 URL 获取）。封存镜像的哈希会为兼容性表上报（矩阵行 `image sha`）。

## 8. 兼容性闸门（取代 build_id 相等）

`capsule.accept` 检查 slot_abi / capsule_schema / remote_protocol 的主版本以及所需资产。应用版本差异带警告接受，并记录为 `executed_by`；远程协议的次版本不匹配仅在特性集为超集时才接受，且协商后的特性集会被返回并记录。

## 9. 错误

`accept_token_invalid`、`reservation_conflict`、`transfer_segment_mismatch`、`transfer_plan_invalid`、`extraction_limit`、`capsule_path_rejected`、`capsule_identity_mismatch`、`capsule_content_violation`、`needs_slot`、`needs_assets`、`holder_lost`、`cancel_unsupported`。

## 10. Owner/executor 查询与回执传输

`env_score_query{requirement:{platforms[], interpreters[], dependencies[], resources[]}}` -> `env_score_answer{tree_fp, env_score, missing[], computed_at}`。executor 在查询时从自己的资产库计算答案；owner 绝不缓存它，也绝不把过期的答案当作能力。

`receipt_delta{origin, executor, node_id, from_seq, to_seq, events[]}` 由 executor 在每批被确认之后推送；不存在单独的槽状态消息。owner 对每个事件验证 `signature`，只保留 `origin == owner.tree_fp` 的事件，将 `to_seq` 记为历史游标，且绝不读取 executor 的回执文件。

错误：`env_score_unsupported`（候选方无法评估该需求）、`receipt_reader_not_executor`，以及第 9 节的错误。
