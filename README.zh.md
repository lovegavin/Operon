# Operon

**让生物信息学工作流跑在数据所在之处 —— 可组合、可审计、可由智能体操作。**

Operon 1.0.0 是完整重写（4.x / 6.0.0 线已移除）。它由几个可独立安装、版本统一为
`1.0.0` 并附带单调 build 号的产品组成：

| 产品 | 是什么 |
| --- | --- |
| **根**（`operon/`） | 本地安装的根：账号、会话、槽、库、图、胶囊、邮箱、回执、审计、远程执行、MCP 与 HTTPS API。 |
| **槽**（`operon/slots/`） | 独立安装的解释器包，负责执行图里的步骤；胶囊只声明槽要求，图内不拥有槽。 |
| **库**（`operon/libraries/`） | 独立安装的算子包，以确定性 wheel 发行（`operator-sdk/1` 清单）；种子库 `library/seed/` 含 1079 个算子。 |
| **Studio**（`frontend/`） | 独立的浏览器包；桌面壳不属于 1.0.0。 |

一份命令目录（`operon/builtin.json`）驱动 CLI、MCP、HTTP 与 UI：同一信封、同一套
权限检查，任何入口都不能绕开门禁。

## 快速开始

```bat
:: 源码检出
python -m operon.root_cli --root <数据目录> account bootstrap --user admin --token-file <数据目录>\root\bootstrap-token
python -m operon.root_cli --root <数据目录> login --user admin
python -m operon.root_cli --root <数据目录> account create bob --role agent
python -m operon.root_cli --root <数据目录> version --json
```

安装版用 `<安装目录>\bin\operon.cmd`；安装命令：
`python scripts/install_server.py install --source operon-1.0.0-<build>.zip --install-root <目录>`。
完整分步走查见[试用指南](docs/user/TRIAL-GUIDE-1.0.0.md)，中文最短路径见
[快速开始](QUICKSTART.zh.md)。

## 这一版做到的事

- **账号与票据**：一次性 bootstrap token、每账号 sha256 恢复摘要、角色
  `owner`/`admin`/`agent`；危险命令需人类签发的一次性票据（绑定单条命令、10 分钟、不可复用）。
- **槽与库**：`slot-build`/`slot-installer`、`library-build`/`library-installer`，
  确定性 `.opslot` 与 wheel，协议主版本钉住，安装到 `<数据>/slots|/libraries/<名称>/<版本>`。
- **图与胶囊**：`graph/1` 与 `capsule/1`（内容寻址 `cap1_<sha256>`），预检 + 固定步骤，
  资产需求文档 `asset-requirements/1` 与 `asset-plan/1`。
- **一个信封，所有入口**：变更命令经邮箱执行并写 `receipt/1` 回执，回执成链，
  `root audit --verify` 可验。
- **跨根只执行**：每个根只由自己的账号管理；已保存的 peer 配置支持 `remote add/login/connect`，`remote run` 请另一个根执行由发起方打包并上传的胶囊。目标根的清单、资产计划、图和胶囊池不对外暴露；缺少依赖只记入回执，由目标根本地管理员修复。
- **MCP**：目录驱动的工具集，scope 可限、token 可撤销，票据由真实门禁一次性消费。

## 文档

- [docs/README.md](docs/README.md) —— 文档索引
- [docs/design/OPERON-1.0.0-GOALS.md](docs/design/OPERON-1.0.0-GOALS.md) —— 范围、D1–D27、AC1–AC22
- [docs/design/OPERON-MODEL-1.0.0.md](docs/design/OPERON-MODEL-1.0.0.md) —— 权威语义
- [docs/RELEASE-NOTES-1.0.0.md](docs/RELEASE-NOTES-1.0.0.md) —— build102 候选验证状态与历史说明

## 仓库结构

```
operon/            根应用（CLI、槽、库、资产、图、胶囊、远程、MCP）
src/web/           HTTP API（v0）与待替换的旧 Studio 服务端
frontend/          Studio React 前端
library/seed/      算子库源码（单独打成 wheel）
scripts/           打包、端到端测试、命令目录生成
tests/             聚焦测试与端到端脚本
docs/              设计、审计、用户指南、发行说明
```

`scripts/e2e_0_0_0.py` 是旧版端到端脚本，不代表当前候选验收结果；当前候选检查及实测结果见发行说明。需要 Python 3.10+。
