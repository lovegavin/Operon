# 网关协议 v1（GATEWAY-v1，中文）

> **6.0.0 归并**：已并入「远程根交换协议」（operon.remote-root），作为发现/握手分册。

状态：草案（2026-12-11 首版实现；未冻结）。本协议列于
`PROTOCOL-STATUS.md` 的“Additional protocols”，不属于已签署的冻结集，不改变
`freeze.json`，等待 owner 签核。

> 中文为主；英文正本 `GATEWAY-v1.md` 与本文语义等价，出现分歧以英文正本为准。
> 本协议只定义网关协议的 major 1；正文不使用产品版本号。实现见
> `operon/gateway.py`、`operon/gateway_serve.py`、`operon/gateway_app.py`；
> 计划与指令的 HTTP 语义直接复用 `src/web/pool_plan_api.py`。

## 0. 角色与不变量

**网关**是安装根唯一的网络面入口：它持有回环监听、计划存储的读写口和指令选树
入口。一个安装根**恒有一个网关角色**，这个角色不是“某个常驻进程”的同义词——进程
按需拉起、空闲退休、崩溃重启，角色本身从不消失，也不存在“没有配置所以没有网关”
的状态。

术语：

- **安装根**：本机 `operon` 的安装位置，决定数据目录与配置。
- **网关根（gateway root）**：`<admission>/managed-pool`，`gateway.json`、
  `gateway.lock` 与 `token` 所在目录。
- **池（pool）**：`<admission>`，计划与指令记录的持久存储所在层。

### 0.1 不变量

| 编号 | 不变量 | 具体约束 | 违反时 |
| --- | --- | --- | --- |
| G1 | 一根一网关 | 每个安装根恰好有一个网关角色；`gateway_command()` 恒返回非空 argv，未配置时默认为 `[sys.executable, "-m", "operon", "gateway", "serve"]` | 配置层不接受空命令；这是契约错误，不是运行时状态 |
| G2 | 单实例 | 同一 `gateway root` 同时至多一个进程；`gateway.lock` 串行化 `ensure_gateway`，`gateway.json` 记录 pid/pgid | 第二个并发调用返回同一 pid，不产生第二个进程 |
| G3 | 无状态 | 计划在 PlanStore、运行状态在树；进程重启不丢计划/指令 | 网关不得把权威状态只放在内存或进程私有文件 |
| G4 | 身份持久 | `root_fp = "gw-" + sha256(gateway root 绝对路径)[:32]`，由目录派生，重启不变；`instance_id` 每次启动新生成 | 客户端用 `root_fp` 判断“同一个根”，不得用 `instance_id` |
| G5 | 只回环 | `bind_host ∈ {127.0.0.1, localhost, ::1}`；其他值一律 `gateway_config_invalid` | 网关拒绝启动，不存在“小心一点”的放行开关 |
| G6 | 树不监听 | 执行树、Studio、CLI 都不监听端口；网络面只能由网关持有 | 客户端只通过 `gateway.json` 找到网关 |
| G7 | 按需拉起、空闲退休 | `ensure_gateway` 在每次访问前调用；watchdog 在空闲 `idle_seconds` 后退休进程 | 退休只删除进程记录（`state: stopped`），G1 仍成立 |

`ensure_gateway` 失败（进程起不来）返回稳定错误码，调用方可以继续服务并稍后重试；
失败不改变“根有网关角色”的判定，只说明当前没有可用实例。

## 1. 身份与握手

### 1.1 握手

```
GET /api/gateway/handshake
200 application/json
```

```json
{
  "schema": "operon.gateway/1",
  "root_fp": "gw-4f0c8f2a1d3b5c6e7f8091a2b3c4d5e6",
  "instance_id": "9c1f0e7d6a5b4c3d2e1f0a9b8c7d6e5f",
  "started_at": "2026-12-11T09:00:00.000000Z",
  "protocol_major": 1,
  "protocols": {"plan-publish": 1, "instruction": 1},
  "capabilities": []
}
```

| 字段 | 类型 | 含义 | 是否跨重启稳定 |
| --- | --- | --- | --- |
| `schema` | string | 恒为 `operon.gateway/1` | 稳定 |
| `root_fp` | string | 网关根的持久指纹，`gw-` + 32 位小写 hex | 稳定 |
| `instance_id` | string \| null | 本次进程的随机实例标识；无运行实例时为 `null` | 每次启动新 |
| `started_at` | ISO-8601 string \| null | 本次实例开始服务的时间（UTC，微秒，`Z`） | 每次启动新 |
| `protocol_major` | integer | 协议大版本，本版为 `1` | 稳定 |
| `protocols` | object | 该实例支持的方法族及各自 major：`plan-publish`、`instruction` | 稳定 |
| `capabilities` | array | 保留的扩展能力列表；v1 为空数组 | 稳定 |

握手是只读身份查询：不发布计划、不派发指令，也不改变实例身份。握手与健康检查
都是客户端活动，会推迟空闲退休（`touch`），但不会让退休后的“根仍有网关角色”
这一事实发生变化。

### 1.2 身份规则

- 网关根被移动或改名，`root_fp` 随之改变；这是新的身份，客户端必须重新建立关联。
- `instance_id` 只用于观测“是否还是同一个进程”，不得写进计划、指令或缓存键。
- 进程重启（含崩溃、空闲退休后重新拉起）只允许改变 `instance_id`、`started_at`
  与端口；`root_fp`、计划、指令记录都不变。

## 2. 传输与鉴权

### 2.1 地址来源

- 网关只通过 `gateway.json` 广告自己：`bind_host`、`port`、`base_url`
  （`http://<bind_host>:<port>`）。客户端每次操作前重新读取，不跨实例缓存端口。
- `port = 0` 表示由内核分配临时端口；`operon gateway serve` 绑定成功后把实际端口
  原子写回 `gateway.json`。
- 未配置地址时默认 `127.0.0.1:0`；`OPERON_GATEWAY_COMMAND` 或 profile
  `pool.gateway_command` 可以覆盖启动 argv，但不能把网关取消。

### 2.2 绑定限制

- 网关必须绑定回环地址：`127.0.0.1`、`localhost` 或 `::1`。
- 配置为 `0.0.0.0`、`::`、局域网/公网地址，或 `gateway.json` 里出现非回环
  `bind_host`，一律 `gateway_config_invalid`，网关拒绝启动。
- v1 只定义回环 TCP。Unix domain socket 属于保留传输，未实现；将来引入时仍必须
  只在本机可达，且不得因此增加外网监听。
- 网关不做 TLS 终止、不做反向代理、不监听外网。跨机传输由对等网关的 REMOTE 侧
  （`REMOTE-CAPSULE-v1`）承担，不属于本协议。

### 2.3 鉴权

| 请求类别 | 头 | 规则 |
| --- | --- | --- |
| 写计划/写指令/撤销 | `x-pool-token: <token>` | 与 `<gateway root>/token`（权限 `0600`）常量时间比较；匹配即通过 |
| 写计划/写指令/撤销（owner 会话） | `x-studio-token: <token>` | 仅在应用持有 owner 会话 token 时接受，语义等同本机 owner |
| `POST /api/gateway/drain` | `x-pool-token` | 只接受 pool token，不接受 owner 会话 |
| 读计划、握手、健康 | 无 | 回环可达即可读；v1 不为读路径引入 token |

- 缺少或错误的凭据返回 HTTP 403；客户端不得重试、不得回退到匿名写。
- token 只出现在请求头，不写日志、不进 URL、不写进计划正文。
- 任何写操作都不得因为“请求来自回环”而跳过 token 检查。

## 3. 方法

方法名是协议层动词；HTTP 只是绑定。**实现只有一处**：`src/web/pool_plan_api.py`
的 `mount_pool_plans`，网关与 Studio 挂载同一份代码；`operon/gateway_app.py`
只额外挂身份、健康与 drain。协议不复制计划对象、TTL、幂等键等规则，它们分别由
`PLAN-PUBLISH-v1` 与 `INSTRUCTION-v1` 定义。

| 方法 | HTTP | 鉴权 | 成功响应 |
| --- | --- | --- | --- |
| `plan.publish` | `POST /api/pool/plans` | 写 | `201` 计划记录（含 `payload`） |
| `plan.list` | `GET /api/pool/plans?tree=&scope=&include_stale=` | 读 | `200 {"plans": [brief], "latest": brief \| null}` |
| `plan.get` | `GET /api/pool/plans/{tree_fp}/{scope}/{sha}` | 读 | `200` 计划记录（含 `payload`） |
| `plan.revoke` | `POST /api/pool/plans/{tree_fp}/{scope}/{sha}/revoke` | 写 | `200` 撤销后的记录（`revoked_at` 非空） |
| `instruction.issue` | `POST /api/pool/instructions` | 写 | `200` 指令回应信封 |
| `health` | `GET /api/gateway/health` | 读 | `200` 握手字段 + `"state": "ready" \| "draining"` |
| `drain` | `POST /api/gateway/drain` | pool token | `200 {"draining": true, "root_fp": ...}` |
| `handshake` | `GET /api/gateway/handshake` | 读 | 见 §1 |

### 3.1 `plan.publish`

请求体：

```json
{
  "tree_fp": "3f1c...",
  "scope": "asset",
  "payload": {"assets": [], "slots": {}},
  "created_by": "tree",
  "ttl_seconds": 604800,
  "notes": ""
}
```

- `payload` 也可以是 JSON 字符串（`content` 字段），服务端解析为对象后走同一路径。
- 相同内容重复发布是幂等：返回既有记录，不产生第二个版本；已撤销的同内容版本
  拒绝重发。
- 响应是完整计划记录：`schema`、`plan_id`、`tree_fp`、`scope`、`plan_sha256`、
  `created_at`、`created_by`、`expires_at`、`notes`、`revoked_at`、`payload`，另加
  读取时计算的 `stale`/`latest` 装饰字段。

### 3.2 `plan.list` / `plan.get`

- `plan.list` 的 `tree`、`scope` 可省略；省略时列出所有树/所有 scope 的 brief。
  `include_stale=true` 才返回已过期记录。
- `plan.get` 的 `sha` 必须是完整 64 位小写 hex；`plan_id` 的短 sha 只用于展示。
  `include_stale=true` 时过期/撤销记录仍返回，供审计与回滚。
- `brief` 固定字段：`plan_id`、`tree_fp`、`scope`、`plan_sha256`、`notes`、
  `created_at`、`created_by`、`expires_at`、`revoked`、`stale`、`latest`。

### 3.3 `plan.revoke`

- 只写一次 `revoked_at`；撤销后记录保留在磁盘，永不再作为 `latest`，也永不被
  指令接受。
- 撤销 latest 时，指针回退到次新未撤销版本；没有可用版本时 `latest` 为 `null`。
- 重复撤销同一版本幂等，返回既有记录。

### 3.4 `instruction.issue`

请求体：

```json
{
  "op": "run",
  "plan_id": "3f1c.../asset/8d2e...",
  "plan_sha256": "<64 hex>",
  "gateway": "current",
  "idempotency_key": "ins-20261211-0001",
  "payload": {},
  "requested_by": "user"
}
```

- `gateway` 缺省为字面量 `current`，由收到请求的网关解析为自身；显式指定对等网关
  时由该网关转发，语义不变。
- 成功回应：

```json
{
  "schema": "instruction/1",
  "status": "ok",
  "instruction_id": "ins-1a2b3c4d5e6f7a8b",
  "op": "run",
  "plan_id": "3f1c.../asset/8d2e...",
  "plan_sha256": "<64 hex>",
  "gateway": "current",
  "tree_fp": "3f1c...",
  "slot": {"slot_abi": "...", "slot_version": "..."},
  "result_ref": "run/...",
  "issued_at": "2026-12-11T09:00:00.000000Z",
  "idempotency_key": "...",
  "result": {}
}
```

- 结果超过内联上限时，`result` 省略，改给 `result_omitted: true` 与
  `result_bytes`；`result_ref` 仍可解析。
- 24 小时内相同幂等键与指纹重放同一回应；键相同而指纹不同返回
  `idempotency_conflict`（HTTP 409）。

### 3.5 `health`

返回握手全部字段，另加 `state`：

- `ready`：可以接受新请求；
- `draining`：已接受 drain，不再接受新指令，等待进程退出。

`health` 不替代 `handshake`：客户端判断兼容性用 `handshake` 的
`schema`/`protocol_major`，判断可用性用 `health` 的 `state`。

### 3.6 `drain`

- 只有 pool token 可以触发。
- 效果：把实例状态置为 `draining`，停止接受新的计划/指令写入，短暂等待后进程
  干净退出并删除 `gateway.json` 记录。
- drain 是运维动作，不是“关闭网关”。根仍有一个网关角色；下一次 `ensure_gateway`
  会拉起新实例。

## 4. 生命周期

```
无进程
  │ ensure_gateway（锁内）
  ▼
starting ── uvicorn ready + mark_serving ──► ready
  │                                           │
  │ 崩溃/被杀                                  │ idle 到期且 busy_check 为假
  ▼                                           ▼
stale 记录 ── 下一次 ensure/status 清理 ──► stopped（记录删除，角色仍在）
                                              ▲
ready ── POST /api/gateway/drain ──► draining ┘
```

- `starting`：`gateway.json` 已写入 pid/命令/启动时间，但实例尚未 `mark_serving`；
  此时 `handshake` 返回 `instance_id: null`。
- `ready`：`mark_serving` 写入新 `instance_id`、实际端口与 `state: "ready"`。
- `draining`：只由 `drain` 进入；退出路径与 SIGTERM 相同（清理记录、关监听）。
- `stopped`：记录被删除。进程不存在，但 G1 与 G4 仍成立；`operon pool gateway
  status` 恒显示 `configured: true`、`ready: true`，只是 `running: false`。
- 空闲退休：watchdog 每 `min(max(idle/4, 0.05), 5.0)` 秒检查一次，空闲
  `idle_seconds` 且 `busy_check()` 为假才退休；`busy_check` 为真时 `touch` 续期。
  退休原因是 `idle`，不是“网关被取消”。
- 崩溃恢复：pid 不存在时，下一次 `ensure_gateway`/`status` 清理 stale 记录并在
  锁内重新拉起；返回新的 `instance_id`。
- 单实例约束在锁内完成：并发 `ensure_gateway` 只有一个真正 spawn，其余看到
  `running: true` 并复用同一 pid。
- 手动停止（`stop_gateway`）与 drain 的区别：前者立即终止并清理记录，后者先
  drain 再退出。两者都不改变“根有网关角色”。

## 5. 错误码

### 5.1 错误信封

计划/指令 HTTP 错误统一为：

```json
{"error": {"code": "plan_not_found", "message": "...", "details": {"tree_fp": "..."}}}
```

指令路径沿用 `instruction/1` 信封：

```json
{"schema": "instruction/1", "status": "error",
 "error": {"code": "plan_stale", "message": "...", "details": {}}}
```

`code` 是稳定标识；`message` 面向人；`details` 可选，只放诊断，不放凭据。

### 5.2 网关层错误码

| code | 典型 HTTP | 含义 | 实现状态 |
| --- | --- | --- | --- |
| `gateway_unavailable` | 503（客户端边界） | 当前没有可用实例（ensure 失败、崩溃恢复中）；调用方稍后重试 | 保留：客户端边界码；当前 `ensure_gateway` 抛 `gateway_spawn_failed` / `gateway_exited` / `gateway_unverified` |
| `gateway_busy` | 409 / 429 | 实例正忙（drain 中、并发 spawn、忙检查拒绝立即退休） | 保留：v1 未启用该码 |
| `gateway_protocol_mismatch` | 400 / 409（客户端） | 握手 `schema` 或 `protocol_major` 与客户端不兼容 | 保留：规范要求客户端拒绝；当前客户端尚未强制 |
| `gateway_auth_required` | 401 / 403 | 写请求缺少或携带错误凭据 | 保留：当前写路径返回 HTTP 403 + `detail`，尚未使用该信封 |
| `gateway_config_invalid` | 400（CLI 非 0 退出） | 非回环绑定、端口越界、地址无效 | 已实现：`validate_bind_host`、`serve_address` |
| `gateway_unverified` | 409（进程边界） | pid 存活但无法证明是本网关，拒绝复用/杀进程 | 已实现 |
| `gateway_spawn_failed` | 503（进程边界） | 子进程无法创建（OSError） | 已实现 |
| `gateway_exited` | 503（进程边界） | 子进程启动后立即退出 | 已实现 |

### 5.3 计划/指令层错误码

| code | HTTP | 含义 |
| --- | --- | --- |
| `plan_not_found` | 404 | 版本不存在 / 已撤销但未要求 `include_stale` |
| `plan_stale` | 409 | 版本已过期；需要 `include_stale` 或重新发布 |
| `plan_too_large` | 413 | 计划正文超过上限 |
| `plan_invalid` | 400 | 字段缺失、`tree_fp`/`scope` 非法 |
| `plan_sha_mismatch` | 400 | 提供的摘要与内容不符 |
| `idempotency_conflict` | 409 | 同一幂等键复用于不同指令 |
| `no_capable_tree` | 404 | 池中无满足该实现/资产要求的树 |
| `gateway_unreachable` | 404 | 目标对等网关未知或不可达 |
| `instruction_invalid` | 400 | 指令结构、`op`、载荷无效 |
| `instruction_payload_too_large` | 400 | 指令载荷超过 4 KiB |
| `instruction_failed` | 400 | 目标树执行失败（网关不返回 traceback） |

## 6. 版本协商与升级

- `schema` 是协议身份，v1 恒为 `operon.gateway/1`；`protocol_major` 是数字镜像。
- 客户端规则：
  1. 读到 `schema != "operon.gateway/1"` 且 `protocol_major != 1` → 拒绝，报
     `gateway_protocol_mismatch`；
  2. `schema` 相同而出现未知字段 → 忽略（前向兼容）；
  3. 需要的方法不在 `protocols` 里 → 视为该实例不支持，不猜测、不回退到旧接口；
  4. `instance_id` 变化不触发计划状态丢弃，只有 `root_fp` 变化才表示换了根。
- 服务端规则：
  1. 新增可选字段、新增 `protocols` 成员属于 minor 变更，不提升 major；
  2. 修改既有字段语义、修改方法集合、修改鉴权或绑定约束属于 breaking change，
     必须提升到新 major，并给出新的 `schema`（`operon.gateway/2`）与新协议文档；
  3. 服务端不得因为客户端版本较旧而静默降级语义；不兼容就报码。
- 升级流程：升级二进制 → 让旧实例 drain 或退出 → 下一次 `ensure_gateway` 拉起
  新实例。计划、指令与 `root_fp` 跨升级保留；`instance_id` 按定义变更。
- 协议文档与实现同步：修改本协议必须同时更新中文与英文两册；本协议不属于
  `freeze.json`，不要求 owner 重新签署签名集，但发布前需在 `PROTOCOL-STATUS.md`
  记录状态。

## 7. 安全边界

- **只回环**：绑定地址在启动时强制校验；非回环配置直接失败，没有“仅本次放行”。
  回环之外不存在网关监听，外网请求无法直达网关。
- **树不监听**：执行树不开放端口；网关是唯一的 HTTP 面。Studio/CLI 以客户端身份
  访问，不需要也不应该拥有监听能力。
- **写需要凭据**：所有写方法与 drain 都要求 pool token 或 owner 会话；只读访问在
  回环内匿名，这是有意的取舍（同机进程本来就共享文件系统权限）。
- **凭据最小暴露**：pool token 文件权限 `0600`；仅请求头携带；不写日志、不写
  `gateway.json`、不进 URL。
- **不转发任意目标**：网关只按 `INSTRUCTION-v1` 的选树/对等网关语义转发指令，
  不提供通用反向代理、任意 URL 出口或文件读取接口。
- **同机威胁模型**：v1 假设主机账号边界即安全边界；同机恶意进程可在回环上探测，
  但不能在没有 token 的情况下写入。多用户共享主机时应把 token 视为本机凭据管理，
  不对外分发。
- **明确不在 v1 范围**：TLS、远程网关发现、读鉴权、多租户配额、审计签名。这些
  若需要，走新 major 或独立协议，不改变 G1–G7。

## 附：实现映射

| 关注点 | 代码 |
| --- | --- |
| 恒有命令、ensure、状态、watchdog | `operon/gateway.py` |
| 回环监听、uvicorn、SIGTERM、记录生命周期 | `operon/gateway_serve.py` |
| 握手/健康/drain 路由 | `operon/gateway_app.py` |
| 计划/指令 HTTP 语义（唯一实现） | `src/web/pool_plan_api.py` |
| CLI 入口 | `operon/cli.py`（`operon gateway serve`、`operon pool gateway status`） |
