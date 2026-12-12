# 图协议 v1（中文译本）

> 中文译本；规范性以同名英文原件 `docs/design/protocols/GRAPH-v1.md` 为准，语义等价。
> 状态：已实现（2026-12-11），不在已签名的 冻结集内　源文件 sha256：8bbb1a04119fd064903ad1515b8169542c62ccac7799cd08cd4bab57b8d09b35
> 译者说明：代码标识、路径、字段名、错误码、schema 关键字保持英文原样；章节号与英文件一一对应。

状态：**已实现（2026-12-11）**。本文档不在已签名的 冻结集内（`freeze.json` /
`APPROVAL-2.5.json`，即 `PROTOCOL-STATUS.md` 中列出的五项协议）；它不会重新开启
已签名的协议集。机器可读 schema：[`graph-v1.schema.json`](graph-v1.schema.json)。

参考实现：`operon/planning/graph_protocol.py`。
绑定解析：`operon/libraries/binding.py`（实现说明见
[`../GRAPH-BINDING-2026-12-11.md`](../GRAPH-BINDING-2026-12-11.md)）。

## 1. 范围

*图*是用户在画布上编辑并保存为工作流的单元，也是 capsule 作为其计算嵌入的单元。
`operon.graph/1` 定义：

- 为图交换的 JSON 文档（`.wg.json` 导入/导出与 API 载荷）；
- 节点绑定三元组，说明**哪个库发行版提供哪个算子**；
- 规范序列化与语义摘要（`graph_sha256`）；
- 兼容性规则，使本协议之前编写的图仍可读取。

它**不**定义执行、capsule、资产、回执或算子 ABI。这些各自保留自己的协议
（`CAPSULE-MANIFEST-v1.md`、`RECEIPT-STATE-v1.md`、`OPERATOR-SDK-v4.md`、
`ASSET-MANIFEST-v1.md`）。

## 2. 文档形态

输入接受两种形态；`upgrade` 只写出信封。

### 2.1 信封（规范写入形式）

```json
{
  "format": "operon.graph/1",
  "graph": { "schema_version": 3, "name": "...", "nodes": [], "...": "..." },
  "graph_sha256": "0123...cdef"  // 64 lowercase hex chars
}
```

`format` 必须恰为 `operon.graph/1`。`graph` 是图对象（§2.2）。`graph_sha256` 是
§4 的摘要。不允许其他顶层键。

### 2.2 图对象

| 字段 | 类型 | 必需 | 说明 |
| --- | --- | --- | --- |
| `schema_version` | 整数 `2` 或 `3` | 是 | 读取器接受 2 与 3；写入器输出 3 |
| `name` | string 或 null | 否 | 显示名称；不纳入摘要 |
| `base_dir` | string 或 null | 否 | 图的工作目录；**纳入**摘要 |
| `nodes` | node 数组 | 是 | §2.3 |
| `edges` | edge 数组 | 是 | `{id, source, target, sourceHandle, targetHandle, adaptation}` |
| `memory` | object 或 null | 否 | 内存策略；不纳入摘要 |
| `params` | object | 否 | 工作流级参数；**纳入** |
| `runtime` | object 或 null | 否 | 运行时提示；不纳入摘要 |
| `manifest_extra` | object 或 null | 否 | 自由形式的清单元数据；**纳入** |
| `interface` | object 或 null | 否 | 类型化的工作流输入/输出；**纳入** |
| `plugin_lock` | object | 否 | `{library: {name: version}}` 可复现性固定；**纳入** |

未知键一律拒绝，除非以 `x-` 开头（§6）。

### 2.3 节点对象

| 字段 | 类型 | 必需 | 说明 |
| --- | --- | --- | --- |
| `id` | string | 是 | 图内唯一 |
| `kind` | `source` \| `operator` \| `route` \| `script` | 是 | §3 绑定规则仅适用于 `operator` |
| `position` | object `{x, y}` | 是 | 仅布局；不纳入摘要 |
| `title` | string | 否 | 仅布局；不纳入摘要；默认 `""` |
| `operator` | string 或 null | `operator` 节点必需 | 算子 id/名称，例如 `fastqc` |
| `library` | string 或 null | `operator` 节点（v3）必需 | 库名，例如 `operon-core` |
| `library_version` | string 或 null | `operator` 节点（v3）必需 | 库发行版，例如 `1.0.0` |
| `script` | object 或 null | 否 | 旧式/脚本化节点正文 |
| `params` | object | 否 | 按工作流区分的执行值；纳入摘要 |
| `context_params` | object 或 null | 否 | 纳入 |
| `source` | object 或 null | 否 | `Source`（reader/path/dims/labels/args）；纳入 |
| `input_count` | integer 或 null | 否 | 旧式输入元数 |
| `route` | object 或 null | 否 | 嵌套路由图（旧式固定） |

绑定三元组：**`(library, library_version, operator)`**。不存在按算子区分的版本：
算子没有独立发行版，正如 Python 函数没有版本而它所属的分发有版本。

## 3. 绑定规则

1. 每个 `kind == "operator"` 的节点都携带全部三个绑定字段。缺少任一字段为
   `graph_binding_required`。
2. `(library, library_version, operator)` 必须解析到库目录中恰好一个算子。无目录
   条目为 `operator_unknown`；多于一个为 `operator_ambiguous`（同一算子名可以存在
   于不同库中，这是合法的）。
3. **在一个 `(library, library_version)` 内，算子名唯一。** 这是加载目录时检查的
   协议级不变量（`duplicate_operator_in_library`，拒绝解析）。构建/导入侧由 wheel
   打包路径强制，不在此处。
4. `library_version` 未安装的节点为 `library_not_installed`。已安装库但发行版不同为
   `library_version_mismatch`。
5. 历史图（`schema_version == 2`）可以在报文中省略绑定字段。当匹配唯一时，读取器
   从目录回填，并且在用户保存之前绝不重写文件。保存保留传入的 `schema_version` 并
   写出全部三个绑定字段；需要 v3 文档时使用 `upgrade_document`。
6. `route` 子图递归遵循同一规则。

## 4. 规范 JSON 与摘要

`graph_sha256 = hex(sha256(canonical_json({"format": FORMAT, "graph": semantic})))`
（64 个小写十六进制字符，无前缀），其中：

- 该值是**裸小写十六进制**。禁止 `sha256:` 前缀，读取器必须拒绝；
  `CAPSULE-MANIFEST-v1`/`MANIFEST` 已存储同样的裸摘要。

- `canonical_json` 为 UTF-8、对象键排序、分隔符为 `,` 与 `:`、无
  NaN/Infinity（`allow_nan=False`）、整数按整数渲染。
- `semantic` 是将 `schema_version` 规范化为 `3` 并移除非语义字段 `position`、
  `title`、`memory`、`runtime` 后的图——在每个深度，包括嵌套 `route.graph` 内。
  扩展键（`x-*`）在每个深度都被移除。
- `semantic` 包含 `base_dir`、`params`、`context_params`、`edges`、`interface`、
  `plugin_lock`、`manifest_extra`、`source`、`input_count`、`script` 以及全部三个
  绑定字段。

`graph_sha256` 因此忽略布局、名称、内存/运行时策略与扩展数据，并在任何语义输入
变化时改变。v2 图与其回填后的 v3 形式具有相同摘要。

使用方将 `graph_sha256` 与 `graph_digest_mismatch` 比较；capsule 与回执代码可以
复用同一函数，从而可在两者之间匹配同一个图。

## 5. 兼容性

| 变更 | 类别 |
| --- | --- |
| 增加带默认值的可选字段 | minor，向后兼容 |
| 增加可选 `x-` 扩展 | 不纳入摘要，兼容 |
| 移除字段、改变其含义、收紧约束 | major（`operon.graph/2`） |
| 新的必需绑定字段 | major |

读取器接受 `schema_version` 2 与 3（`SUPPORTED_SCHEMA_VERSIONS`）；未知版本以
`graph_format_unsupported` 失败。`protocol_document` 与 `upgrade_document` 输出 3；
普通工作流保存保留传入版本，因此 v2 图在显式升级之前保持 v2（绑定已回填）。

## 6. 扩展字段

顶层、图级与节点级扩展键必须以 `x-` 开头。它们被当作不透明 JSON 校验，在模型校验
前剥离（因此永远不会到达严格的内部模型），且不纳入摘要。任何其他未知键为
`graph_schema_invalid`。

## 7. 错误码

| 代码 | HTTP | 含义 |
| --- | --- | --- |
| `graph_format_unsupported` | 422 | `format` 不是 `operon.graph/1`，或 `schema_version` 不是 2/3 |
| `graph_schema_invalid` | 422 | 文档不满足 JSON schema；`details.errors` 最多列出 20 条 pydantic 路径 |
| `graph_binding_required` | 422 | 某 operator 节点缺少 `operator`、`library` 或 `library_version`；`details.nodes` 列出 `{node_id, missing}` |
| `operator_unknown` | 422 | 该三元组无目录条目；`details.operator`、`details.candidates` |
| `operator_ambiguous` | 422 | 未指定库时存在多个目录条目；`details.candidates` |
| `library_not_installed` | 422 | 指定的库未安装；`details.nodes` |
| `library_version_mismatch` | 422 | 库已安装但为另一发行版；仅 `allow_version_mismatch` 时允许 |
| `graph_digest_mismatch` | 422 | `graph_sha256` 与重算摘要不匹配 |
| `duplicate_operator_in_library` | 解析期 | 加载时违反目录不变量，不是文档错误 |

边界说明：严格的绑定门禁运行在 HTTP/API 边界（工作流保存、作业启动、图协议校验），
而不是在底层编译器内部，因此携带旧式图的内部与仅测试编译路径仍可工作。
`validate_graph_bindings` 是所有这些门禁背后的共享报告模型：`bound`、`missing`、
`library_not_installed`、`version_mismatch`、`operator_unknown`、
`operator_ambiguous`，以及当版本不匹配被显式允许时的 `override: true`。

## 8. Python API

```python
from operon.planning.graph_protocol import (
    FORMAT, canonical_json, graph_sha256, protocol_document,
    validate_graph_document, upgrade_document,
)

graph = validate_graph_document(document)                 # Graph, bindings checked
graph = validate_graph_document(document, require_digest=True)
envelope = protocol_document(graph)                       # {format, graph, graph_sha256}
envelope = upgrade_document(document)                     # v2 -> v3 envelope
sha = graph_sha256(graph)                                 # 64 hex chars
```

`validate_graph_document(..., require_bindings=True)` 还为需要文档级检查的调用方
额外强制绑定门禁。`installed=` 与 `allow_version_mismatch=` 遵循与
`validate_graph_bindings` 相同的语义。
