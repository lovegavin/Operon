# Operon 5.13.4 工程目标（冻结平台 + 收敛修复）

状态：冻结期（方案 A）。本文件是本次发布的验收清单；任何未列出的改动都要先回到这里补一行说明。

## 1. 为什么不继续大改

5.13.3 已跑通主链路：本地分析、算子库、环境、平台更新、MCP 接口都可用。本次不再做平台级重构，只修真实用户会撞到的断点：

1. 更新必须走平台接口，且在安装目录上覆盖升级；
2. 升级后环境、算子库、资源不能丢；
3. 远端服务器必须能从平台接口完成部署并跑任务；
4. 产品文档与事故记录要能独立读懂。

## 2. 修复清单

| # | 问题 | 修复 | 验收 |
|---|------|------|------|
| 1 | 已有安装目录上嵌套安装 | ResolveDestination 识别 Operon 根原地返回；Available 认可 versions/runtime/workspace/environments + owned receipt | 5.13.3 直接升级 5.13.4，InstallLocation 不变 |
| 2 | 升级失败后 installation.json 丢失、profile 冲突 | 安装前备份 receipt，失败恢复；profile 已存在且像 profile 时采纳 | 中断一次安装再重跑可继续 |
| 3 | 环境迁移后残留"上次安装被中断" | ready 分支不继承旧 error 文件；迁移清理旧 progress/errors | 环境页无残留错误 |
| 4 | 资源未就绪被混同为环境未安装 | 环境与资源状态分开；资源通过平台 /api/resources/* 下载或 link | 资源补齐后状态转 ready |
| 5 | 远端安装因旧服务端状态解析失败中止 | 兼容 shell 丢引号的 BP_RETIRE_RESULT；失败保留日志 | licai-srv 部署 5.13.4 并跑任务 |
| 6 | 更新缺少可观测步骤 | 状态机 idle→downloading→ready→applied，失败写 failed 并留原因 | /api/updates/state 可逐段复核 |

## 3. 发布与部署

- 版本 5.13.4；setup 名称 Operon-Setup-5.13.4.exe；payload 与 runtime 版本一致。
- 发布 GitHub Release（Apache-2.0），带 SHA256SUMS 与更新说明。
- 升级只通过平台接口 check→download→apply；使用原安装目录与同一 profile。
- 验收：升级后 /api/bootstrap 显示 5.13.4；/api/environments ready 数不减少；/api/updates/state 为 applied。

## 4. 双端任务

- 本地：T118 六算子界面任务（37 s，complete）。
- 远端：licai-srv（172.22.148.93，managed-v1）部署 5.13.4，检查算子库与环境，同一张图跑一遍。
- 结果写入交付文档，失败保留原文。

## 5. 不做的事

- 不新增算子、不改算子语义、不调整评分公式；
- 不改平台既有 scope 语义（只补缺失路由）；
- 不把无法验证的数字写进对外材料；
- 视频只使用真实界面录屏。

## 发布纪律（长期有效）

- **每一行后续代码都必须在发布前由独立子智能体审查**；审查结论（PASS/REJECT 与理由）记录在交付记录中，未审查的改动不得进入 GitHub 发布或安装包。
- 发布顺序固定：实现 → 测试 → 子智能体审查 → 通过后发布 → 用平台接口完成本机/远端升级 → 端到端验收。
