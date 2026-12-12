# 算子 SDK 协议 v4（中文译本）

## 结构图

```
operators/<name>/<version>/
├── <name>.py            字面量声明：OPERATOR = {...}
├── <name>.json          参数 schema（独立）
└── <name>.md            节点旁文档（相邻）
```

> 中文译本；规范性以同名英文冻结件 `docs/design/protocols/OPERATOR-SDK-v4.md` 为准，语义等价。
> 冻结日期：2026-12-10　源文件 sha256：83d6b615ca5a01ba11482693b3338d8f34c42f8816beecdfc2107d9b16da526f
> 译者说明：代码标识、路径、字段名、错误码保持英文原样；章节号与英文件一一对应。

**回答的问题：** 算子/Reader 声明契约在协议 4.0 改了什么，以及 3.7 契约的哪些部分仍然有约束力。

本文是 SDK 4.0 与随附库 3.0.0 的权威契约记录。它不是胶囊协议：已冻结的胶囊文档及其
`freeze.json` 记录保持不变，仍由 `scripts/check_protocol_status.py` 把关。协议 3.7 仍是
历史声明契约；随附库只发一份 v4 注册表，安装器拒绝 v3 包清单并给出显式迁移错误；SDK 仍解析
v3 声明，以便 `operon migrate` 改写它们。

## 相对 3.7 的必需变更

| 契约元素 | 3.7 | 4.0 |
| --- | --- | --- |
| `protocol_version` | `3` | `4` |
| `protocol_revision` | `"3.5"` / `"3.6"` / `"3.7"` | `"4.0"`（旧修订号仅在 v3 声明上接受） |
| 部署资产 | 可选，按各算子自己的约定 | 每个算子都强制要求邻接文件 `<module>.asset-plan.json` |
| `required_assets` | 可选 | 算子上必填（可为 `[]`）；每个 id 必须存在于邻接计划中 |
| Readers | 无资产义务 | `required_assets: []`，无计划文件 |
| `data_formats` | 3.7 修订版要求为必需 | 输入与输出均必填，允许显式空列表 |

## 相对 3.7 不变的部分

- 描述符形状、`PackageDescriptor`、参数 schema 校验与契约版本 1。
- `data_formats` 的逻辑类型、物理表示、`file_artifact` 与元数据键。
- `code_sha` / `declaration_sha` 的计算与图 pin 匹配规则。
- Reader 的扩展名/邻接/压缩路由与 `file_input` 提示。
- 语言包 `minimum_sdk` 行为；在 v4 描述符上声明的语言包保持 `minimum_sdk: "3.5.0"`。

## 强制实施

1. `operon_sdk.protocol.validate_declaration` 拒绝 `protocol_version` 为 3 而修订号为 `4.0`
   的声明，也拒绝 `protocol_version` 为 4 而修订号为旧值的声明；对算子，它要求一个显式的
   `required_assets` 列表（可为 `[]`），其中 id 唯一且非空。
2. 注册表源扫描（`operon registry check`、`scripts/build_builtin_packages.py --refresh`
   与 bundle 构建）在以下情况失败：算子没有邻接资产计划、计划的 `source` 未指向该算子、
   或声明的 `required_assets` id 在计划中缺失（见
   [PATCH-ASSET-PLAN-2026-12-11.md](../../patches/PATCH-ASSET-PLAN-2026-12-11.md)）。
3. `operon migrate --apply` 将 3.x 声明改写为 4.0 并留备份，配置文件在同一事务中把
   `package_protocol_version` 的 `null`/1/2/3 转换；安装 `operator_protocol.version` 不为 4
   的库 bundle 会以显式错误失败。

## 冻结

协议 4.0 与库 3.0.0 一同冻结：SDK 常量
（`operon_sdk/protocol.PROTOCOL_VERSION = 4` 与 `PROTOCOL_REVISION = "4.0"`）与声明校验
边界一起变动。今后的变更需要新修订号与库的次版本/主版本发布；修订号提升不是仅文档变更。
