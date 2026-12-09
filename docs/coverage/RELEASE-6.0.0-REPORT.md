# Operon Studio 6.0.0 交付报告（编写中）

状态：验收进行中。本文件随证据补齐，未完成的表格行以“待补”标记。

## 1. 目标

按 `docs/coverage/HANDOVER-2026-12-09.md` 交付 Operon 6.0.0：稳定数据根与可替换版本树分离、
安装器保数据升级、双 guard（api-guard / release-guard）PASS、版本五处一致、安装后 E2E 全部通过
匹配版本的 MCP 驱动、GitHub v6.0.0 资产与证据归档。

## 2. 版本与提交

- 版本：6.0.0（`pyproject.toml`、`frontend/package.json`、`frontend/package-lock.json`、
  `desktop/OperonStudio.csproj`、`installer/OperonSetup.csproj`）
- 版本一致性：`python3 scripts/check_version_consistency.py` PASS（待最终重跑）
- 主分支提交（自 5.13.5 起）：`cec818454`、`a722de133`、`06a9680f1`、`fdaebb0d8`、
  `f3fc7195f`、`c0e7c1677`、`12b43b8c1`、`ba3218e0a`、`a8fafe8be`、`adf1f9d30`、
  `c4fe35503`、`bff67b3f8`、`e8b060700`、`c7b92047a`、`ee0edc841`、`a972643bd`

## 3. 布局与迁移

- 桌面：`<APP_ROOT>\operon-install.json`（定位回执）、`versions\<ver>-<digest>`、`current`、
  `data\{library,environments,workspace,logs,installation.json}`。
- 远端：`~/.local/share/Operon/managed-v1\{code-<digest>, current, data\...}`。
- 5.x 升级：旧版本树在成功前不删除；库/工作区/环境迁移到 `data\`；失败只回滚应用根，
  `data\` 与旧树保留；卸载默认 `--keep-data`。

## 4. E2E 验证矩阵

| 项目 | 要求 | 证据 | 结果 |
| --- | --- | --- | --- |
| 全新安装 | 6.0.0 安装、启动、`/api/version`、151 MCP 工具 | 待补 | 待补 |
| 5.13.5 → 6.0 升级 | 旧版本树保留、库/工作区/11 环境迁移 | 待补 | 待补 |
| keep-data 卸载 | data 保留、app 根与 locator 删除 | 待补 | 待补 |
| 环境 | 本地 11 个全部 ready | 待补 | 待补 |
| 资源 | ≤5GB 重装、>5GB 实体链接、≥5GB 无实体重装 | 待补 | 待补 |
| T118 六算子图 | `t118_survey.graph.json` 提交并运行 | 待补 | 待补 |
| licai-srv 远端 | managed-v1 布局、数据保留升级 | 待补 | 待补 |
| F1–F6 | 失败注入策略 | 待补 | 待补 |

## 5. Guard 结论

- api-guard：REJECT（首轮）→ 修复后重跑结果待补
- release-guard：待补

## 6. 已知限制

- 待补

## 7. DoD 对照

- [ ] 主分支干净、无 `_release_*.sh`、无未跟踪大文件
- [ ] 相关测试通过并记录既有失败
- [ ] C# 构建通过
- [ ] api-guard PASS
- [ ] release-guard PASS
- [ ] GitHub release v6.0.0 资产
- [ ] 安装后 E2E 证据完整
