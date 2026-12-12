# 补丁：图协议 `operon.graph/1` 与节点三元组绑定

- 状态：**已落地（有明确缺口）**
- 基线：`docs/patches/PATCH-ASSET-PLAN-2026-12-11.md`（定稿于 2026-12-11 10:45，对应 HEAD `05ede99d5`）
- 范围：基线之后**未提交工作树**；不 commit、不 push
- 关联提交：无新增 commit；全部为本轮工作树改动（`05ede99d5` 之后的 109 个修改文件 + 未跟踪新文件）

## 1. 动机

1. 旧 `.wg.json` 的节点只带 `operator` 名称。同名算子在不同算子库、不同发行版之间语义不同，工作流因此无法复现，也无法在运行前校验"这个节点到底绑定的是哪个库的哪个版本"。
2. 基线资产计划已经把"版本属于发行版、不属于单个算子"这条规则固定下来（见 `PATCH-ASSET-PLAN-2026-12-11.md` §3）。图是运行入口，必须在图里把 `library / library_version / operator` 三元组显式写死。
3. 胶囊、路线库、示例图都需要一个**稳定摘要**来互相引用。摘要必须只覆盖语义内容，不能因为拖动节点、改标题、写备注而失效，否则每次画布编辑都会让已发布的胶囊/路线对不上。
4. v2 图大量存在，迁移必须"读时自动补绑、不破坏原文件"，不能要求用户手工重存。

## 2. 涉及文件

| 文件 | 类型 | 要点 |
| --- | --- | --- |
| `operon/planning/graph_protocol.py` | 新增 216 行 | 格式常量、canonical JSON、语义摘要、信封、校验、迁移 |
| `operon/libraries/binding.py` | 新增约 447 行 | 三元组索引、解析、回填（backfill）、校验 |
| `operon/libraries/__init__.py` | 新增 | 包导出 |
| `operon/planning/graph_models.py` | +6 | `GraphNode.library` / `library_version` 字段与正则 |
| `operon/planning/graph_compiler.py` | +27 | 节点 ID 唯一性、绑定缺失/不匹配的编译期门禁 |
| `operon/application.py` | 修改 | `:363`、`:404` 准备/执行前回填绑定 |
| `operon/control_api.py` | 修改 | `:454-469` 保存/复制工作流时回填 |
| `src/web/api.py` | +62 | `:236`、`:254` bundle 导入补绑；`:277-279` 校验/保存；`:294` 复制 |
| `src/web/routes.py` | +16 | `:16` 导入 `backfill_graph`；`:35` 记录 `backfilled/unresolved`；`:58` 路线载入时补绑；`:117-125` 响应附字段 |
| `operon/examples/build.py` | 修改 | `:168`、`:203`、`:226` 生成信封式 `graph.json` 与 `graph_sha256` |
| `operon/examples/service.py` | 修改 | `:139`、`:267` 示例载入/校验走协议层 |
| `operon/capsule/service.py` | 修改 | `:876-889` 图检查重算协议摘要 |
| `src/web/capsule_api.py` | 新增 | `:32` 把 `graph_sha256_mismatch` 映射为 HTTP 409 |
| `tests/test_graph_binding.py` | 新增 249 行 | 协议与绑定单测 |
| `tests/test_studio_api.py` | 新增 123 行 | HTTP 层图保存/导入 |

## 3. 行为变化

### 3.1 信封与摘要

`operon/planning/graph_protocol.py`：

- `FORMAT = "operon.graph/1"`（:21）；`SUPPORTED_SCHEMA_VERSIONS = (2, 3)`（:22）。
- 摘要排除集 `_DIGEST_EXCLUDED = {"position", "title", "memory", "runtime"}`（:23），信封键 `_ENVELOPE_KEYS = {"format", "graph", "graph_sha256"}`（:24）。
- `canonical_json()`（:59）：`ensure_ascii=False, allow_nan=False, sort_keys=True, separators=(",", ":")`，再取 UTF-8 字节做 sha256，保证跨语言可复算。
- `semantic_graph()`（:76-83）：`model_dump(mode="json", exclude_none=True)` 后把 `schema_version` 归一为 3，再由 `_semantic` 递归剔除 `x-` 前缀的 UI 元数据与 `_DIGEST_EXCLUDED` 键。**v2 与等价的 v3 图摘要相同。**
- `graph_sha256()`（:85）：`sha256(canonical_bytes({"format": FORMAT, "graph": semantic_graph(graph)}))`。
- `protocol_document()`（:91）：输出 `{"format", "graph", "graph_sha256"}` 信封；`upgrade_document()`（:207）把任意输入升级为 v3 信封。

### 3.2 校验

`validate_graph_document(document, *, require_digest=False, require_bindings=False, allow_version_mismatch=False)`（:113）接受 `Graph`、`str`/`Path`、`Mapping`，**兼容裸图**（无信封）与信封两种输入：

- 格式不符 → `graph_format_unsupported`（422）；
- schema 结构错误 → `graph_schema_invalid`；
- 声明摘要与重算不符 → `graph_digest_mismatch`；
- `require_bindings=True` 时依次调用 `ensure_bindings_present` / `ensure_bindings_valid`，错误来自 `operon/libraries/binding.py`。

### 3.3 三元组绑定

`operon/libraries/binding.py` 定义状态：`bound / missing / library_not_installed / version_mismatch / operator_unknown / operator_ambiguous`，并映射为错误码 `graph_binding_required`、`library_not_installed`、`library_version_mismatch`、`operator_unknown`、`operator_ambiguous`。

- 索引来源：种子库 `operon/builtin_packages.json` 或 `library/seed/operon/builtin_packages.json`；payload 只接受 `protocol_version` 3/4；已安装库从运行态 manifest 读取（支持 `{lib: ver}`、`{lib: [vers]}`、`(lib, ver)` 对三种形状）。
- 同一 `(distribution, release)` 内重复声明同一 `operator_id` → `duplicate_operator_in_library`（详情含 `library`、`library_version`、`operators`）。
- `resolve_operator_binding()` 可按 `library`、`library_version` 过滤；多候选 → `operator_ambiguous`（必须显式写库）。
- 嵌套路线：`_walk_nodes` 递归 `node.route.graph`，报告中的节点 ID 记作 `route_id/node_id`。
- `backfill_graph()` 只在缺字段时填值、**永不覆盖**用户已写值；解析不到的节点进入 `unresolved`（不静默改图）。

### 3.4 读时回填（兼容旧图）

- 路线载入：`src/web/routes.py:58` 对每条存盘路线执行 `backfill_graph`，结果只存在内存；`get()` 的 payload 增加 `bindings_backfilled` / `bindings_unresolved`（:117-125），前端可提示"该旧图已自动补绑，仍有 N 个未解析"。
- 工作流保存/复制（`operon/control_api.py:454-469`、`src/web/api.py:236/254/277-279/294`）与准备/执行（`operon/application.py:363/404`）同样在内存回填后再校验。
- 注意：`src/web/api.py:237`、`:295` 保存工作流时写盘的仍是**裸图**（`graph.model_dump(mode="json")`），信封只出现在示例生成（`examples/build.py`）与导出路径（`control_api.py:782` 导出、`:800` 导入）。读时回填是真的，写盘升级不是。

### 3.5 编译器门禁

`operon/planning/graph_compiler.py:121-150`：

- 节点 ID 重复 → `GraphError("节点 ID 重复。")`；
- 无绑定的旧节点先在内存解析；缺失 → `graph_binding_required`；库不符 → `graph_binding_library_mismatch`；版本不符 → `graph_binding_version_mismatch`；
- 仅 `runtime.allow_version_mismatch` 可放行版本不一致，此时状态记为 `bound` 且 `override=true`（在绑定报告里可见）。

### 3.6 胶囊联动

`operon/capsule/service.py:876-889`：若 `graph.json` 带信封摘要，则用 `validate_graph_document` + `graph_sha256` **重算**并与 manifest 的 `graph_sha256` 比对，防止"图被改但 manifest 未更新"。`src/web/capsule_api.py:32` 把 `graph_sha256_mismatch` 映射为 409。

## 4. 协议与兼容性影响

- 新增格式标识 `operon.graph/1`；文件扩展名仍是 `.wg.json`（信封可选）。**向后兼容**：旧裸图可读、可执行（读时补绑）；**向前不兼容**：`require_bindings` 的路径（编译器、胶囊校验）会拒绝无三元组且无法解析的节点。
- 摘要稳定性：拖动/改标题/改备注/加 `x-` 元数据不影响 `graph_sha256`；键序不影响（canonical JSON）；`exclude_none=True` 意味着显式 `null` 与缺省等价。
- 唯一性语义：节点 ID 全局唯一（编译期）；同一发行版内算子 ID 唯一（`duplicate_operator_in_library`，见 `binding.py:153` 与 `library_wheel.py:586/632`）；跨库同名算子必须带 `library` 才能解析，否则 `operator_ambiguous`。
- 缺口（2026-12-11 11:18 快照，与其它文档工作并发）：`docs/design/protocols/GRAPH-v1.md`（190 行）与 `graph-v1.schema.json`（144 行）已补写，但 `GRAPH-v1.md` 引用的 `../GRAPH-BINDING-2026-12-11.md` 不存在；`PROTOCOL-STATUS.md` 未登记 `operon.graph/1`；且文档与 schema 规定 `graph_sha256` 带 `sha256:` 前缀（`GRAPH-v1.md:108/184`、schema `pattern: ^sha256:[0-9a-f]{64}$`），实现 `graph_protocol.py:85-87` 返回裸 hexdigest——按当前实现写出的信封**无法通过新 schema 校验**。
- 副作用：示例库 86 套 `library/seed/examples/*/graph.json` 由 `examples/build.py` 生成，全部是信封格式；改动 `examples/build.py` 后需重跑生成脚本（见 §6）。

## 5. 测试证据

本轮实测（WSL Ubuntu-24.04 / Python 3.12）：

```bash
python3 -m pytest tests/test_graph_binding.py tests/test_web_access.py tests/test_studio_api.py -q
# 36 passed, 1 warning in 6.80s
```

`tests/test_graph_binding.py` 覆盖：

- 信封往返、`schema_version` 2/3 摘要一致（`:182-191`）；
- 摘要被篡改 → `graph_digest_mismatch`；未知 `format` 拒收；
- 绑定缺失/版本不符/库未安装/算子未知/算子歧义五类状态；
- 同一发行版重复算子 → `duplicate_operator_in_library`（`:109`）；
- 嵌套路线节点 ID 前缀、`backfill_graph` 不覆盖既有值、三种已安装版本形状；
- `upgrade_document` 输出 v3 信封（`:186` 起）。

`tests/test_studio_api.py`（123 行）覆盖 HTTP 层保存/导入时的绑带回填路径。

## 6. 未完成项与缺口

1. **规范与实现不一致**：`GRAPH-v1.md`/`graph-v1.schema.json` 已补（11:18，未跟踪），但摘要前缀冲突：schema 要求 `sha256:<hex>`，`graph_protocol.py:87` 返回裸 `<hex>`；需二选一并同步 `protocol_document()`、测试与 `GRAPH-v1.md:108/184`。另 `../GRAPH-BINDING-2026-12-11.md` 缺失、`PROTOCOL-STATUS.md` 未登记。
2. **迁移入口缺失**：`upgrade_document()` 只有单测调用（`tests/test_graph_binding.py:186`），CLI/HTTP/UI 都没有"升级旧图"入口；实际迁移依赖读时补绑 + 下次保存，但保存写的又是裸图（§3.4）。
3. **写盘格式不统一**：保存/复制写裸图，示例与导出写信封。需要一次决定：要么服务端统一信封，要么明确"裸图 + 导出加信封"是契约。
4. **报告未上 UI**：`bindings_backfilled`/`bindings_unresolved` 已进入 HTTP payload，但 `frontend` 只有节点级"未绑定"提示（`Inspector.tsx:602-604`），没有整体未解析列表。
5. **未测**：超大图摘要性能、CRLF/BOM 输入、`graph_sha256` 与外部工具（非 Python）复算一致性。
6. `graph_protocol.py` 的 `_DIGEST_EXCLUDED` 含 `memory`/`runtime`，需确认这两键是否可能承载语义（当前按"运行时覆盖"处理）；若未来语义扩展，需升 `operon.graph/2`。

## 7. 复现与验证命令

```bash
python3 -m pytest tests/test_graph_binding.py -q
python3 - <<'PY'
from operon.planning.graph_protocol import protocol_document, graph_sha256
from operon.planning.graph_models import Graph
g = Graph(schema_version=3, nodes=[], edges=[], params={})
d = protocol_document(g)
print(d["format"], d["graph_sha256"] == graph_sha256(g))
PY
```
