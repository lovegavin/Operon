# 协议注册表（7 个协议族）

本表是 Operon 6.0.0 交付范围内协议族的**唯一注册处**。机读版本见
[registry.json](registry.json)；列出与校验用 `python scripts/protocol_registry.py list|check`。

协议按“族”管理：一个族有唯一版本号（major.minor），族内可有多份分册/模式文件；
族内文件一起演进、一起冻结。6.0.0 发行构建之前协议字节允许演进，冻结只在发行构建时
发生一次（用户决定 2026-12-12，见 [PROTOCOL-STATUS.md](PROTOCOL-STATUS.md)）。

| # | 协议族 | 协议 ID | 版本 | 状态 | 组成 | 说明 |
| --- | --- | --- | --- | --- | --- | --- |
| 1 | 图协议 | `operon.graph` | v1.0 | implemented | GRAPH-v1.md<br>GRAPH-v1.zh.md<br>graph-v1.schema.json | 图是唯一计划输入；已实现 graph.validate，建图时校验槽一致性 |
| 2 | 胶囊与资产协议 | `operon.capsule` | v1.0 | implemented | CAPSULE-MANIFEST-v1.md<br>CAPSULE-MANIFEST-v1.zh.md<br>ASSET-MANIFEST-v1.md<br>ASSET-MANIFEST-v1.zh.md | 胶囊清单 + 资产计划合并；槽版本与资产计划是胶囊头固定字段 |
| 3 | 槽协议（槽 ABI） | `operon.slot-abi` | v1.0 | implemented | SLOT-ABI-v1.md<br>SLOT-ABI-v1.zh.md | 槽是进程模型：初始化 + 运行；算子声明槽与版本，用户不选槽 |
| 4 | 远程根交换协议 | `operon.remote-root` | v1.0 | implemented | REMOTE-CAPSULE-v1.md<br>REMOTE-CAPSULE-v1.zh.md<br>GATEWAY-v1.md<br>GATEWAY-v1.zh.md | 远程胶囊 + 网关合并：单向连接、一跳、预检/胶囊/回执；SSH 或 HTTPS 通道 |
| 5 | 回执协议 | `operon.receipt` | v1.0 | implemented | RECEIPT-STATE-v1.md<br>RECEIPT-STATE-v1.zh.md | 回执状态机；执行者从不主动推送，只由请求者/根读取 |
| 6 | 算子库包协议 | `operon.library` | v1.0 | implemented | LIBRARY-WHEEL-v1.md<br>LIBRARY-WHEEL-v1.zh.md<br>OPERATOR-CATALOG-v1.md<br>OPERATOR-CATALOG-v1.zh.md | PEP 427 轮子 + RECORD 即目录，拍平、确定性、签名可选 |
| 7 | 算子 SDK 协议 | `operon.operator-sdk` | v4.0 | implemented | OPERATOR-SDK-v4.md<br>OPERATOR-SDK-v4.zh.md | 当前 SDK 契约；声明文件 v4；6.0.0 起资产计划为强制项 |

## 停用协议（保留文件，不再作为契约）

| 停用协议 | 原版本 | 归入 | 理由 |
| --- | --- | --- | --- |
| 指令协议 `operon.instruction` | v1 | `operon.mailbox` | 一次性指令信封被邮箱计划类型取代；根只轮询自己的邮箱 |
| 计划发布协议 `operon.plan-publish` | v1 | `operon.capsule` | 计划即胶囊/资产输入，不再单独发布 |
| 安装配置协议 `operon.provision` | v1 | `tech-report §11` | 安装/部署是文档化状态文件，不是线协议 |

停用协议不参与实现/验收，只保留历史规范；引用它们属于错误。

新增或修改协议时：先改本表与 `registry.json`，再改族内规范文件；发行冻结时由
`scripts/protocol_registry.py freeze --confirm` 写入当前字节摘要。
