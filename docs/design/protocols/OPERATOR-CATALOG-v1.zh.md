# 算子目录协议 v1（草案）

> **6.0.0 归并**：已并入「算子库包协议」（operon.library），目录由轮子 RECORD 承载。

> 状态：草案，中英双语（英文正本、中文译本）；尚无冻结件；不作为冻结规范依据，条款待与实现核对后定稿。
> 起草日期：2026-12-11　依据：`docs/OPERON_TECH_REPORT.md` §2.2、§3.7；附录 A.4；附录 C。

## 1. 范围

本协议规定内置算子的目录（catalog）如何生成、如何暴露为文档路由，以及索引与磁盘声明不一致
时的处理边界。

不管：算子执行与调度；库的安装与卸载（见算子库包协议）；参数默认值本身（属参数 JSON）。

## 2. 术语

- **目录条目**：目录中的一条记录，静态形态落在 `library/seed/operator_index.json` 与
  `library/seed/reader_index.json`，字段见 §3。
- **内置包**：随应用分发的包，来源标记 `bundled`（`operon_sdk/protocol.py:135`），清单为
  `operon/builtin_packages.json`（`operon/registry.py:22`）。
- **声明三件套**：literal code + 独立参数 JSON + 相邻 Markdown（SDK 协议 v3 的声明模型）。
- **发布四件套**：在上述三件之外必须带 `<module>.asset-plan.json`；`scan_sources(require_plans=True)`
  与库 wheel 打包会拒绝缺失；安装后计划登记到资产根（`origin.kind=library`）。
- **文档路由**：按算子 ID 取回 schema 与 Markdown 分节的有界接口
  （`operon/control_api.py:596`、`:602`；MCP 侧 `operon/mcp_server.py:123`、`:130`）。

## 3. 条目字段

静态索引条目的字段名已核实（`scripts/build_operator_docs.py:123`—`:129`）：
`id`、`kind`、`title`、`category`、`version`、`description`、`doc`、`status`。

运行期目录投影（`catalog_entry`，`operon_sdk/protocol.py:253`）在声明之上派生 `parameters`
（`schema_to_fields`，`:212`）、`runtime_defaults`、`supported_systems`、`systems_status`；
这些派生字段的文档串写明 "never stored in a package"。

- 算子名：`id`（`operon_sdk/protocol.py:62`），带 pattern 约束。
- 所属库与版本：`PackageDescriptor.name`／`.version`（`:128`—`:135`）；投影条目本身不带
  归属字段，字段名待定。
- 类别：`category`（`:71`），自由标签，缺省时按类别取图标。
- 参数 schema 引用：内联 `parameters_schema`（`:74`），不是路径引用。
- Markdown 文档路径：`documentation.path`（`:33`），相对实现目录、须以 `.md` 结尾
  （`operon_sdk/documentation.py:16`）。
- 摘要：`documentation.summary`（≤500 字符，`operon_sdk/protocol.py:38`），缺省回落到
  `description`。
- 文档状态：`documentation.status` ∈ `generated`／`authored`／`reviewed`；无文档时呈现为
  `missing`（`operon/operator_docs.py:168` 起）。

## 4. 生成与更新

- 索引重建：`scripts/build_builtin_packages.py --refresh` → `maintain("build", scope="packages")`
  （`:32`），写 `operon/builtin_packages.json` 与 `src/web/builtin_routes.json`
  （`operon/registry.py:22`、`:23`）。
- 文档生成：`scripts/build_operator_docs.py`；只重写缺页或带 `<!-- operon:generated -->`
  标记的页面，人工撰写页保留（`:111`—`:113`），并重写两个索引 JSON（`:132`—`:139`）。
- 何时重建：算子／Reader 的元数据、实现或文档变化后（`AGENTS.md` 第 7 条）；`--check`
  以"有改动或有错误"为失败（`scripts/build_operator_docs.py:150`—`:151`）。
- 与源码摘要的关系：扫描输入由 `source_fingerprint` 定界（`operon/registry.py:33`，每项
  `[相对路径, 大小, mtime_ns]`）；内置包摘要另含清单字节与 provider 源码字节
  （`operon/packages.py:76`—`:89`）。
- 陈旧检测：`maintain("check")` 逐字节比对新结果与磁盘索引并返回 `changed`
  （`operon/registry.py:486`）；指纹未变时跳过全量扫描（`:457`—`:465`）；`inventory` 报
  `indexed`、`source_differs`、`missing_operators`（`:379`）。

## 5. 一致性

- 生成侧硬失败：库归属迁移（`operon/registry.py:242`）、重复扩展 ID、`asset_plan_incomplete`
  （`:82`）任一出现则 `errors` 非空，索引不落盘（`:492`）。
- 消费侧以 generation 为界：`PluginManager.state()` 原子发布 generation 并写快照
  （`operon/plugins.py:286`—`:287`）；`OperatorDocs._state` 按代际取目录
  （`operon/operator_docs.py:155`），未知代际直接抛错而不是降级。
- 目录与磁盘声明不一致时对外是"失败"还是"降级"（以及降级到何种视图）没有成文契约——待定。

## 6. 未定条款

1. 投影条目中"所属库／版本"的字段名与是否随条目序列化。
2. 静态索引与运行期投影字段是否需要统一 schema（后者派生字段更多）。
3. 内置包与已安装库存在同名算子时的合并顺序。
4. `documentation.status` 推进到 `reviewed` 的责任方与门禁。
5. `source_fingerprint` 以 size／mtime 为凭据的强度（仅 mtime 变化即触发重建）。
6. 多语言文档页的生成与路由。
7. 生成页与人工页混排时 `summary` 的权威来源（Markdown 首段还是声明）。
