# 远端（r9-remote）同源复验计划 — 冻结，不在本轮执行

- 状态：**规划稿**（2026-12-08，目标 v5：只做本地；远端一律不做，只留计划）
- 原则：远端必须使用与本地**同一份安装包**（同一 sha）、**同一个库包**（`c3545862…`）、**同一套判定**（S1–S8 与本文第 4 节），差异只允许来自操作系统本身。

## 1. 输入（必须逐项一致）

| 项 | 值 | 校验方式 |
| --- | --- | --- |
| 安装包 payload | 见 rounds.md 的 r10 条目（构建完成后回填 sha） | 远端 `install --force` 使用同一文件 |
| 基础库包 | `operon-library-main-v2.6.24.operon-library.zip`，sha256 `c3545862472138eca7c55c859880d22718bc67b1e2ebd0400fbe33949beb8a03` | `GET /api/libraries` 行内 sha 与 zip 文件 sha 相等 |
| 应用版本 | `5.12.78` | `GET /health` 与 bootstrap |
| 评测脚本 | `D:/OperonBuild/e2e_2642.py`（S1–S8 参数化） | 同一文件，无本地改动 |

## 2. 步骤（未来执行时）

1. 远端 profile 使用独立 managed_root（如 `/public/home/lihj/Operon/r10-remote`），不复用任何旧实例的 HOME/workspace。
2. `POST /api/remote/profiles` 创建 profile（`auth:"key"`、`key_path` 指私钥、`environment:"managed"`）。
3. `POST /api/remote/{id}/trust {"fingerprint":"SHA256:cgSkeJJiOLvMmpsZtoYoCIwMjRQRUj6g4SPGZ22rb3s"}`。
4. `POST /api/remote/{id}/install {"force":true}`，用与本地完全相同的 payload；安装完成后 `POST /connect {}`。
5. `GET /api/remote/{id}/build` 必须 `matches: true`：application source sha、library bundle sha、catalog digest、operator 数量（1079）两端一致。
6. `POST /api/remote/{id}/library/check {}`：`local_revision == remote_revision`、`missing_count == 0`。
7. `POST /api/remote/{id}/environments/prepare` 逐个/分批提交 11 个 supported 环境（不要一次 20 个：远端 worker 对 20 名单会静默失败，见第 5 节 7.5）。
8. 通过远端 API 依次执行 S1–S8（与本地同一断言、同一证据文件命名 `e2e-r10-remote-S*.json`）。

## 3. 仅按 OS 允许的差异

| 项 | Windows（本地） | Linux（远端） |
| --- | --- | --- |
| `vina` 资源 | `unsupported`（仅 linux 平台） | `downloaded`/`ok` |
| `torch` 轮子 | `+cpu` 或 `+cu121/cu124` 按环境声明 | 同声明，平台轮子不同 |
| micromamba/conda | Windows 版 | linux-64 版 |
| SSH/远端 agent | 不适用 | `operon.remote.server` |

除此之外，S1–S8 的通过条件、错误码、状态词表、资源五态、作业语义必须一致。

## 4. 远端验收矩阵（与本地一一对应）

| 步骤 | 断言（摘要） |
| --- | --- |
| S1 | 健康、版本 5.12.78、单库 `main-v2.6.24` sha `c354…`、0 作业、环境 11 missing、workspace 在新 managed_root |
| S2 | 库安装幂等（`installed:false,idempotent:true`）、描述符 1190、算子 1079、读者 111、sha 与 zip 一致 |
| S3 | 两张图 `POST /api/graph/validate` 200、nodes/edges/inputs 正确 |
| S4 | 环境生命周期：提交 11 个 → core ready → 再次 prepare 返回 `skipped:true/job:null` 且 `started_at` 不变；失败环境带 verbatim error |
| S5 | 资源 20 项全枚举，`status ∈ {ok,partial,missing,unsupported}`，partial⇒named gaps，vina 在 Linux 为 `ok` |
| S6 | MCP stdio 147 工具、cwd 为 code root |
| S7 | 真实 CSV 作业：提交→完成→工件可下载→统计与 numpy 基准一致（容差 1e-3） |
| S8 | 作业取消：DELETE 200、`cancelled`、列表不再包含、未知作业 404 |

## 5. 已知风险与前置条件

1. **远端环境 worker 静默失败（7.5）**：`operon/remote/server.py::environment_prepare` 的 worker 线程异常被吞，`mark_failed` 也抛错，状态停在 missing 且无日志。远端 S4 前必须修此缺陷（`try/except` 写 error、`mark_failed` 兜底、`prepare` 的 `root` 传 `Path`）；未修则 S4 只能记为 blocked。
2. **网络抖动**：远端从零构建 python 环境依赖 conda/pip 外网；抖动属正常，重试即可，不视为失败（用户 2026-12-08 指示）。
3. **host key**：安装前必须 `trust` 确认指纹，否则 `host_key_required`。
4. **时间**：远端 11 个 GPU 环境从零安装预计 3–6 小时（受带宽影响），不要卡在单次超时上。
5. **证据保存**：所有远端响应落盘到 `evidence-2642/remote-*/`，与本地证据一起进 rounds.md。

## 6. 结论口径

- 本地全绿 + 远端全绿 = 5.12.78 可交付。
- 远端仅“可安装/可连接/库一致”但 S1–S8 未全绿 → 交付文档明确写“远端未验收”，不得宣称全绿。
- 任何为了让断言通过而修改远端环境/JSON 的操作，都必须在 rounds.md 记录为 superseded。
