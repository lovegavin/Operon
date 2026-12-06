# 07 稳定化方案（按依赖排序）

> 原则：先让“状态只有一个真相”，再谈功能。每一步都必须可回滚、可验证、不打断在跑作业。

## 阶段 0：冻结与基线（已完成）

- 冻结两个子智能体（不提交、不改图、不 save）。
- 记录当前 build/library/远端 build 三元组；确认无在跑作业。
- 文档基线：本目录 8 份。

## 阶段 1：P0 单点修复（不动架构，1–2 小时）

### 1.1 路线加载容错（C1）

- `RouteLibrary._reload` 改逐文件 try/except；坏文件记录 `{path, error}`，不抛出。
- `GET /api/routes` 增加 `invalid`；UI 在左栏“路线”顶部显示“N 条路线无法读取”，点击看详情/删除。
- 启动日志打印坏文件清单。
- 验收：手工放一个坏 JSON，服务 `/ready` 200，其余路线可用。

### 1.2 清 pyc 与安装脚本加固（C2）

- 安装/升级时 `find <install>/ -name '__pycache__' -prune -exec rm -rf {} +`（只清应用与 seed 副本）。
- `operon` 启动时若 `sys.dont_write_bytecode` 为假，仍允许读 pyc，但安装脚本保证与源码一致。
- 验收：改 `graph_models.py` 后重启即生效。

### 1.3 reconcile 只处理自己的作业（C3）

- `job.owner` 增加 `instance_id`；服务启动时只标记 `owner.instance_id == self.instance_id` 的作业。
- 其他实例的作业标 `orphaned`（新状态），不写 interrupted；桌面轮询到 orphaned 时尝试接管（连远端查真实状态）。
- 验收：A 跑作业时启动 B，A 不受影响；A 崩溃后 B 显示“已接管/需刷新”，不误杀。

## 阶段 2：结果回传（C8，用户明确要求）

1. 后端：`JobService` 在远端作业终态触发 `_sync_results(job_id)`：
   - `result_files` 列目录 → 过滤 `logs/`（可选）→ 逐文件 `output_file` 下载；
   - 目标 `<workspace>/<base_dir>/results/<job_id>/`，保留相对路径；
   - `TransferClient` 缓存/续传；并发 4；单文件 > 2 GB 跳过并记录；
   - 写 `job.sync={status,path,files,bytes,error}`，发 `sync` 事件。
2. HTTP：`POST /api/jobs/{id}/sync`（手动重试）、`GET /api/jobs/{id}/sync`（状态）。
3. 前端：Results 顶部显示“已同步到 …/results/<id>（N 文件，X MB）”+“重新同步”；失败显示原因。
4. 配置：`runtime.execution.result_sync = 'auto' | 'manual' | 'off'`，默认 auto；`max_bytes` 默认 4 GB。
5. 验收：远端作业完成 30 s 内本地出现完整结果；断网重连后可续传；关闭开关不下载。

## 阶段 3：连接与提交语义统一（C4/C5）

- `RemoteManager` 的连接状态改为 `{phase, progress, started_at, error, cancelable}`；`GET /api/remote/<key>/setup` 无锁返回。
- `connect` 在安装中返回 409 `install_in_progress` + phase；UI 显示阶段和取消按钮。
- 统一 `submit()` 服务函数；HTTP `POST /api/jobs` 与 MCP `operon_submit` 共用；`/api/v1/jobs` 显式 308。
- 验收：安装中连接有明确反馈；同一图两种入口字段一致。

## 阶段 4：校验与状态一致性（C6/C7/C20）

- contracts 结果按 graph signature 缓存；validate 复用并返回 contracts。
- 作业增加 `authoritative_status`（远端查询结果）；桌面 interrupted 前先查远端。
- 前端状态标签补 `recovery_required/orphaned`；共享 schema 生成 TS 类型。
- 验收：同一图两接口结论一致；杀桌面后重连状态自动纠正。

## 阶段 5：库与构建（C12/C13/C14）

- 库哈希按算子分桶；manifest 记录 per-file sha。
- `operon registry build --sync-seed` 一条命令完成 build+同步；CI 校验两树一致。
- 远端安装分层：code 层与 library 层分离，库变更不重装 venv。
- 验收：改 A 算子不影响 B；库更新 1–2 分钟完成。

## 阶段 6：体验与维护（C9–C11、C15–C19、C21）

- `/api/jobs` 分页/摘要；MCP 默认 brief。
- 库/插件端点命名收敛；v1 前缀统一。
- i18n 改语义 key（可选，工作量大）；加 lint。
- 复制粘贴单通道；agent 合并不丢本地草稿；实例治理加 kind。

## 回归测试清单（每阶段必跑）

1. `pytest tests/ -k "routes or service or remote or jobs"`（后端）。
2. `npm run test`（前端 60+ 测试文件）。
3. 手工冒烟：桌面启动 → 拖 3 个节点 → 连线 → 检查 → 本地跑小作业 → 结果预览。
4. 远端冒烟：连接 → 提交 1 步作业 → 完成 → 结果回传 → 断线重连续传。
5. 故障注入：坏路线文件、杀后端、断 SSH、磁盘满、并发两实例。

## 与 T01/T02 的关系

- 阶段 1、2 完成后即可恢复 T01/T02（结果回传直接解决“产物在远端”的痛点）。
- 每次改库仍遵守：rebuild → 远端重装 → 重启桌面 → 重新 save 工作流；但阶段 5 后应缩短到只换 library 层。
- T01/T02 的科学结论不因这些修复改变：当前候选仍受 ipTM/binder pLDDT 限制，修复只让流程可靠、产物可追溯。
