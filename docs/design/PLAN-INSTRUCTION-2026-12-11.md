# 计划与指令：树发布、网关调度、一次性回应

状态：实现说明（2026-12-11），配套协议 `docs/design/protocols/PLAN-PUBLISH-v1.zh.md`（正本）
与 `docs/design/protocols/INSTRUCTION-v1.zh.md`（正本），英文镜像同名 `.md`。产品视角同步见
`docs/design/PRODUCT-FLOW-2026-12-11.md` §2.1 与 §5.7，技术报告见 `docs/OPERON_TECH_REPORT.md`
§2.6。

## 1. 一句话

计划是**树**发布的长期对象（多版本并存、默认最新、可钉 sha、有 TTL），指令是客户端发给
**某个网关**的一次性小请求（引用计划、≤ 4 KiB、幂等），网关按树上报的**槽清单**选树执行，
返回**一次性回应**；回执只在执行侧产生（`runs/<run_id>/receipt.json`），回应永远不是回执。

## 2. 四条不变量

1. **协议对称**：`publish/list/get/revoke` 与 `issue` 是同一套动词，目标默认
   `gateway: current`（网关解析为本根），显式指定时写网关 id/profile。不存在 `target=self`、
   `remote_*` 专属动词或按“本地/远端”分叉的第二套 API；网关内部决定落到本根树还是对等网关，
   网络传输的延迟与代价是实现细节，只写进运维提示。
2. **永远路由到树**：槽是树自带的（`versions/<ver>/slots/<abi>/<slot_version>/`），网关不持有
   槽，只记录各树上报的槽清单（`tree_fp`、`slot_abi`、`slot_version`、`sdk_sha256`、就绪度），
   并据此选树。网关从不执行胶囊或资产工作。
3. **运行时不可指定版本**：`capsule.run` 的槽要求来自胶囊自身的 `ecosystem`/`slots` 声明；
   只由网关选树（优先最新可用槽版本）。用户能选网关，不能选树、不能选版本。
4. **打包可钉槽版本、不可钉树**：`capsule.pack` 可给 `slot_version`（打包面向已知运行时），
   网关挑拥有该槽版本的树；找不到匹配即 `no_capable_tree`，details 带可用槽版本列表，提示
   “请安装更多树”，**不得**静默降级到别的版本。跨网关打包允许但不建议（输入要过网络）。

## 3. 存储布局

```
<gateway-root>/pool/
├── plans/<tree_fp>/<scope>/
│   ├── <plan_sha256[:16]>.json     ← 每个版本一个文件，内容寻址
│   └── latest.json                 ← {"plan_sha256": ..., "plan_id": ...}
└── instructions/<idempotency_key>.json  ← 24h 内回放同一回应
```

`<scope>` ∈ `asset` | `capsule-init` | `capsule-run`。计划记录身份为
`<tree_fp>/<scope>/<plan_sha256[:16]>`，`plan_id` 与 `plan_sha256` 同时给出；写盘走临时文件 +
`os.replace` 原子替换，`latest` 指针在 publish/revoke/expire 后修复。

## 4. 时序：树发布计划 → 指令 → 网关选树 → 执行 → 回应

```mermaid
sequenceDiagram
    participant T as 树（owner）
    participant G as 网关（默认 current）
    participant C as 客户端
    participant E as 执行树
    T->>G: publish(tree_fp, scope, payload, ttl?/sha?)
    Note over G: plan_store 写入 <sha[:16]>.json；同 (tree, scope) 多版本并存<br/>latest.json 指向最新；重复发布幂等
    C->>G: issue(op, plan_id, plan_sha256?, target_gateway=current, idempotency_key, payload≤4KiB)
    G->>G: 校验 scope 与计划（钉 sha / 最新；plan_stale）
    G->>G: 解析网关（current=自身；其它=网关列表成员）
    G->>G: 按槽清单选树（runtime 只看胶囊要求；pack 可钉槽版本）
    alt 无匹配树
        G-->>C: error no_capable_tree（附可用槽版本，请安装更多树）
    else 命中
        G->>E: 派发（capsule.pack / capsule.run / asset.install / asset.query）
        E-->>G: 执行结果（run_id / 摘要 / 计数）
        G-->>C: 一次性回应 {status, result_ref, slot, result}
    end
    Note over E: 长期结果与回执：runs/<run_id>/receipt.json
```

## 5. 两条链路的差异

| 项目 | 打包 `capsule.pack` | 运行 `capsule.run` |
| --- | --- | --- |
| 计划 scope | `capsule-init` | `capsule-run` |
| 可否钉计划版本 | 可（`plan_id` 带 sha，或 `plan_sha256`） | 可（同上） |
| 可否钉槽版本 | **可**（`payload.slot_version`，可选 `slot_abi`） | **不可**，要求来自胶囊 `ecosystem`/`slots` |
| 可否钉树 | **不可** | **不可** |
| 谁选树 | 网关按所钉槽版本选 | 网关按胶囊槽要求选 |
| 无匹配 | `no_capable_tree` + 可用版本列表 | `no_capable_tree` |

```mermaid
flowchart LR
  subgraph 打包
    A1[客户端 issue capsule.pack<br/>slot_version 可钉] --> A2[网关按版本选树]
    A2 --> A3[树打包出胶囊摘要]
  end
  subgraph 运行
    B1[胶囊自带上 ecosystem/slots] --> B2[客户端 issue capsule.run<br/>不带版本]
    B2 --> B3[网关按槽清单选树]
    B3 --> B4[树执行 + 写回执]
  end
```

## 6. 实现地图

| 关注点 | 实现 |
| --- | --- |
| 计划存取、多版本、latest、TTL、revoke、原子写 | `operon/plan_store.py`（`PlanStore`、`plan_id_for`、`canonical_bytes`） |
| 槽清单扫描与选树 | `operon/slot_select.py`（`trees_with_slot`、`select_for_capsule`、`select_for_pack`、`select_for_asset`） |
| 指令校验、路由、幂等、回应 | `operon/instruction.py`（`InstructionService.issue`、`dispatch_fn`/`pack_fn`/`asset_fn` 注入点） |
| HTTP 面 | `src/web/pool_plan_api.py`（`GET/POST /api/pool/plans`、`GET /api/pool/plans/{tree}/{scope}/{sha}`、`POST .../revoke`、`POST /api/pool/instructions`；只读匿名，写需 pool token 或 profile owner 会话） |
| CLI | `operon/cli.py`：`operon pool plans publish\|list\|get\|revoke`、`operon pool instruction issue` |
| 动作目录 | `operon/action_registry.py`：`pool.plan_list`、`pool.plan_get`、`pool.plan_publish`、`pool.plan_revoke`、`pool.instruction_issue` 五个 curated 动作；`--check` 报 `errors=0` |
| 打包钉槽版本（仅 CLI/打包面） | `operon/capsule/cli.py`：`operon capsule pack --slot-version` / `--slot-abi`，也接受 `ecosystem.json` 的 `pack.slot_version` |

### 6.1 接缝（留给 dispatch.py / capsule_api.py 的负责人）

- `operon/dispatch.py`：`slot_select` 有自己的树扫描与版本比较，未复用 `dispatch._slot_versions`
  与 `_version_key`。两边必须在“槽版本排序、平台过滤、`min_slot_version` 语义”上保持一致；
  建议把比较逻辑收敛到 `slot_select` 并让 dispatch 调用，或反之，二选一，避免双实现漂移。
  `dispatch_capsule(target="self")` 仍是内部参数，对外统一为 `gateway: current`。
- `src/web/capsule_api.py`：打包/运行入口目前直接调 `build_capsule` / `dispatch_capsule`，
  不经过 `InstructionService`。接缝建议：把该路由的参数改成 `plan_id + sha?`（或保留旧参数并
  内部构造等价计划），再调用 `issue("capsule.pack"/"capsule.run", ...)`，使 HTTP 面与协议
  一致；在切换前不要删除旧参数，避免破坏现有前端。
- 合并风险（已处理）：并行任务曾把 `operon/pool_service.py` 整份改写成一套
  `publish_plan/issue_instruction` 的“对称池面”，并使 `operon/managed_pool.py:25` 与
  `src/web/execution.py:24` 的 `PoolClient`/`PoolClientError`/`PoolControlServer` 导入断裂。
  本任务已把该文件按 HEAD 恢复，共享池运行时保持唯一实现；被替换的改写版未提交、源码已不可
  恢复（仅 `operon/__pycache__/pool_service.cpython-312.pyc` 与先前只读片段可作设计参考），
  若确需它的对称 API 思路，请放到新模块名，不要再覆盖 `pool_service.py`。计划始终只落
  `<root>/pool/plans`，`managed-pool` 不参与。
- `src/web/execution.py:24` 依赖 `operon.pool_service.PoolClientError`；恢复后的模块已满足该
  契约。若后续要搬走池运行时，先加兼容别名再改调用方，避免再次打断执行面。

## 7. 错误语义速查

| 场景 | 错误码 | 备注 |
| --- | --- | --- |
| 计划不存在 / 已撤销 | `plan_not_found` | 撤销后指令不得回退到别的版本 |
| 计划过期 | `plan_stale` | 需重新发布；不自动沿用旧版本 |
| 钉的 sha 不符 | `plan_sha_mismatch` | 计划内容变了或钉错版本 |
| scope 与 op 不符 | `plan_scope_mismatch` | 例如用 `asset` 计划跑 `capsule.run` |
| 没有树具备所需槽 | `no_capable_tree` | details 带 `available` 槽版本列表 |
| 网关不在列表 / 无应答 | `gateway_unreachable` | details 带 `known` 网关列表 |
| 幂等键复用于不同请求 | `idempotency_conflict` | 24h 内；details 指向原请求 |
| payload 超过 4 KiB | `instruction_payload_too_large` | 规范 JSON 编码计长 |
| 树执行失败 | `instruction_failed` | 执行侧错误透传 details |

## 8. 验证

```
python3 -m pytest tests/test_plan_store.py tests/test_slot_select.py tests/test_instruction.py tests/test_docs_links.py -q
python3 -m pytest tests/test_plan_store.py tests/test_slot_select.py tests/test_instruction.py tests/test_action_parity.py tests/test_capsule_only_run.py -q
python3 -m operon.action_registry --check
python3 scripts/check_protocol_status.py
```

实测（2026-12-11）：前一组 `57 passed`；后一组 `79 passed`（plan_store 16、slot_select 17、
instruction 23、action_parity 18、capsule_only_run 5）；把 `test_dispatch.py`/`test_capsule_service.py`
一起并入的七文件组合 `105 passed`。`action_registry --check` 输出
`actions=392 curated=128 generated=264 routes=445 bridge=55 blocked=2 errors=0`；
`test_docs_links.py` 1 passed。`check_protocol_status.py` 目前有 5 条 FAIL，均因并行任务尚未
提交的 `REMOTE-CAPSULE-v1.md`/provenance/design 改动导致，与本协议无关；新增的两份协议不在
`freeze.json` 的五个冻结名之内，不需要改冻结清单。
