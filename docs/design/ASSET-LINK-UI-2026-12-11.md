# 可视化资产计划编辑器（Studio）

**回答：** 在 Studio 里怎样读入、可视化编辑、发布一份 `asset-plan/1` —— 只改资源来源、不动依赖，
并把本地或远端已有的文件链接回计划，而不原地改写签名清单。

状态：设计提案（UI + API/CLI/MCP 草案），尚未实现；本页不含代码。
日期：2026-12-11。范围：Studio「资产 → 资产计划」页面。
口径：`docs/patches/PATCH-ASSET-PLAN-2026-12-11.md` §0/§2、`docs/OPERON_TECH_REPORT.md` §2.9.5、§2.9.5.1；
资源链接回执沿用 `library/seed/src/task/step/steps/resource_link.py` 的 `receipt-<id>.json`（`units[].mode`）。

## 1. 两种入口

| 入口 | 用户动作 | 服务端 |
| --- | --- | --- |
| A 导入已有计划 | 选 `plans/<plan_id>.json`、某份算子计划或库级并集计划 | `load_plan` + schema 校验 |
| B 从来源新建 | 选胶囊目录，或选算子库 `library/seed/` | `build_plan_from_capsule` / `build_library_plan` |

- 两条路都进入同一个编辑器状态：`plan_id`、`source.type`（operator/library/capsule/lock）、`entries[]`、`operators`。
- 导入库级或算子计划后保存，生成的是用户新计划（写入 `asset-plans/`），不改 `library/seed/`；库维护仍走构建。
- 载入后立即跑一次 dry-run（§6）：失败条目标红并分组，**不阻止查看**，只阻止发布。
- 权限：owner/admin 可保存与发布；其他角色与 agent 连接默认只读。写操作要 `assets:write`（提案，见 §8）。

## 2. 资源可改，依赖只读

- 表分两段：`kind:"resource"` 行可编辑来源；`kind:"dependency-set"` 与 `kind:"interpreter"` 行只读。
- 资源行可改：`urls[]`、`sources[]`、`sha256`、`size`、`unpack`；不可改 `id/version/platform`，也不跨 kind 改类型。
- 依赖行整行为锁图标 + 文案「依赖由清单声明，编辑器只读」；不提供批量删除依赖。
- 不新增 schema：编辑结果仍是 `asset-plan/1`，`urls/sha256/size` 保持可缺省（与补丁文档一致）。
- 每次改动记一条编辑事件（谁、哪条、从什么改成什么），用于发布说明与审计；事件不写进计划文件。

## 3. 每条资源可有三种来源

1. **使用下载**（默认）：沿用计划 `urls[]`；UI 只显示地址，不做网络探测（不自动下载）。
2. **链接到已有文件**：本地或远端，点击「链接…」后必须选目标（§4）。
3. **未声明**：清空来源，由 dry-run 报缺口。

三者互斥、可来回切换；切换只改编辑器草稿，保存与发布是显式动作。

## 4. 选「链接」后的目标选择器

- 必须弹文件管理器；手填/粘贴路径也要经过选择器确认，不能直接保存。
- 顶部切「本地 / 远端」：
  - 本地：目录树 + 面包屑 + 过滤，复用现有目录选择器（`GET /api/v1/assets/plans/{plan_id}/browse?target=local`）。
  - 远端：从已保存服务器连接里选（与 `operon servers` 同一份连接），经 SFTP 列目录；
    `operon/storage/ssh.py::SFTPConnection` 已提供 `open_sftp()`。
- 选中后写回条目：`sources[] += {kind:"local", path, mode, sha256?, size?}`。
  `path` 本地用绝对路径，远端用 `user@host:path` 字面量（不做 URL 编码）。
- `mode` 取 `link` / `hardlink` / `copy`，默认 `link`；远端只有 `copy` 与（同主机的）`link` 有意义。
- 提示：`hardlink` 仅同卷同文件系统可用；跨卷/跨主机由执行端降级（§7）。

## 5. 资产计划集中页

三类计划汇到同一列表：

| 来源 | 位置 | 写权限 |
| --- | --- | --- |
| 算子库计划 | `library/seed/src/**/<module>.asset-plan.json`（1,079 份）+ 并集 `library/seed/asset-plan.json` | 只读（库维护走构建） |
| 胶囊派生计划 | 胶囊旁缓存（提案名 `asset-plan.json`，与胶囊 `manifest.json` 同级；不存在则按需派生） | 胶囊 owner |
| 用户新计划 | `<data_dir>/asset-plans/<plan_id>.json` | 编辑器可写 |

- 固定目录选 `<data_dir>/asset-plans/`：开发态把 data_dir 指到仓库 `.operon/`，计划即落 `.operon/asset-plans/`；
  已安装态落在 profile 数据目录。理由：`.operon` 已是受保护根（`operon/task_files.py:18` 的 `PROTECTED_ROOTS`），
  任务脚本误写会被拒；计划是本机状态而非项目语料。不选 `workspace/data/`：该目录不存在，
  `workspace/` 下是 T01…T18 演示数据，混放会让用户误以为计划随项目迁移。
- `plan_id = sha256(JCS(计划去掉 plan_id))`，编辑即重算；列表显示「未发布改动 N 条」和旧 id → 新 id。
- 行操作：查看（只读 JSON + 表）、继续编辑、发布、复制 id。发布前必须 dry-run 通过。

## 6. 发布与 dry-run

- 「发布」调 `publish_plan`，CLI 等价 `operon assets plan publish <plan_id> --store <dir>`；
  写 `plans/<plan_id>.json`（0444、原子写、同 id 幂等、库根 `flock`）。
- 远端发布走既有 remote 通道：`operon assets plan publish … --profile <server>`，
  HTTP 为 `/remote/<server>/v1/assets/plans/<id>/publish`；不新造第二套入口。
- dry-run（发布前自动、可手动重跑）：路径存在、可读、类型与 `kind` 相符、`size` 一致、可选 `sha256` 一致；
  远端只校验连接与 `stat`，不拉内容。
- 失败逐条给错误码与「重选目标」入口；禁止「忽略并发布」，但允许导出失败清单。

## 7. 编辑器与执行的关系

- 已发布计划仍是唯一控制面；安装/组装只读已发布计划，不读编辑器内存态或草稿。
- 链接失败回退顺序 `link → hardlink → copy`，回执记请求方式、实际方式、回退原因；
  行内显示「请求 / 实际 / 原因」，与 `receipt-<id>.json` 对得上。
- 运行期不下载的规则不变：链接只让 `prepare` 在目标端看见已有内容；缺什么仍按
  `plan_missing`/`plan_entry_mismatch`/`plan_stale` 快速失败，并给可复制命令。

## 8. HTTP API（提案，未实现）

| 方法 | 路径 | 语义 | scope |
| --- | --- | --- | --- |
| GET | `/api/v1/assets/plans` | 集中页列表（三类来源 + 是否已发布） | `assets:read` |
| GET | `/api/v1/assets/plans/{plan_id}` | 计划 + 条目 + 状态 | `assets:read` |
| PUT | `/api/v1/assets/plans/{plan_id}` | 保存编辑（先 dry-run，再原子写） | `assets:write` |
| POST | `/api/v1/assets/plans` | 新建/导入（body 带 `source.type` 与路径或胶囊目录） | `assets:write` |
| POST | `/api/v1/assets/plans/{plan_id}/preview` | dry-run 预览，不落盘 | `assets:read` |
| GET | `/api/v1/assets/plans/{plan_id}/browse` | 本地/远端浏览（`?target=local` 或 `?target=remote&server=<name>`） | `assets:read` |

- 与现有 v1 风格一致：`mount_*(app, service)` 内注册、`@app.get('/api/v1/…')`、
  错误体 `{code, message, request_id}`；v1 绕过会话中间件，故入口自校验。
- `assets:read`/`assets:write` 是提案 scope：现有 agent 连接只认 `context/edit/run/plugins`，给 agent 写权限需先扩 scope。

## 9. CLI 与 MCP 对应

| 能力 | CLI | MCP |
| --- | --- | --- |
| 列计划 | `operon assets plan list --store` | `operon_assets_plan_list` |
| 读计划 | `operon assets plan show <plan_id> --store` | `operon_assets_plan_show` |
| dry-run | `operon assets plan check <plan_id> --store`（新增） | `operon_assets_plan_check` |
| 发布 | `operon assets plan publish <plan> --store` | `operon_assets_plan_publish` |
| 浏览 | `operon browse <dir>` / `--server <name>`（远端参数新增） | `operon_browse` |

- CLI 的 `plan list/show/publish` 已存在（`operon/cli.py`）；`check`（dry-run）与 `browse --server` 是新增。
- MCP 侧目前没有 `operon_assets_*` 工具，按上表新增；参数与 CLI 同名同义，不另立语义。
- 四个入口（UI/HTTP/CLI/MCP）读写同一份 `plans/<plan_id>.json`，能力注册表按
  `id,title,scope,args,errors,http,cli,mcp,ui,ssh,idempotent` 登记，UI 未完成前标 `ui: pending`。

## 10. 状态与错误态

| 状态 | 触发 | 表现 |
| --- | --- | --- |
| 空 | 无计划，或该平台无条目 | 空态 + 「导入计划」「从胶囊新建」 |
| 载入中 | 读计划 / 派生胶囊计划 | 骨架屏；失败保留上一次草稿 |
| 校验中 | dry-run 进行中 | 进度条 + 可取消，结果不部分落盘 |
| 部分匹配 | 有条目缺来源或哈希不符 | 分组计数；此时「发布」禁用并说明缺哪几条 |
| 全部就绪 | 全部条目可下载或可链接 | 「发布」可用，发布前自动再跑 dry-run |
| 保存失败 | 权限、锁冲突、磁盘满 | 显示错误码，草稿保留，无半写文件 |
| 链接失效 | 目标被移动/删除，回执仍在 | 行标「失效」，给「重新选择」与「解除链接」 |
| 计划陈旧 | 清单已更新，计划 `manifest.seq` 落后 | 顶部横幅，禁止发布直到重新派生 |

- 错误码沿用 `plan_missing`/`plan_entry_mismatch`/`plan_stale`；编辑器新增
  `plan_invalid`（schema）、`plan_locked`（flock）、`bind_path_unreadable`、`bind_checksum_mismatch`。
- 无障碍与键盘：表格整行焦点，`Space` 选中、`Enter` 打开抽屉、`Esc` 关闭、`Ctrl+S` 保存（有未保存改动才提示）；
  状态用「图标 + 文本」表达，不只靠颜色；对比度 ≥ 4.5:1，读屏播报「状态 + 条目 id + 来源类型」。

## 11. 明确不做

- 不提供任意上传/拖入即入库；只链接用户可访问的位置（本地或已保存的远端连接）。
- 不自动下载、不因链接失败自动联网；下载仍由 `prepare`/安装器按计划发起。
- 不绕过计划直接改环境：不写 `resources.json`/`environments.json`，不动 lock，不原地改签名清单。
- 不在 UI 侧重算 `plan_id`：哈希由服务端 `finalize_plan` 算，UI 只显示与确认。

## 12. 算子库打包 / 导入 whl（2026-12-11 实现）

本节记录 5.0 应用里「算子库 → wheel」的入口与 UI 口径；资产计划注入（W2）不在本节。

- **whl 是唯一导入格式。** UI 只提供“导入 .whl”；服务端 `.zip` 返回 422 `wheel_required`，
  其他扩展名返回 422 `library_format_unsupported`。源码目录/旧 bundle 入口仅为兼容保留，UI 不暴露。
- **库上唯一版本**：算子没有独立版本，版本只属于算子库。同一 `(library name, library_version)`
  内算子名唯一；重复时构建失败 `duplicate_operator_in_library`（错误体带重复名与来源），不产出 wheel；
  导入端（`.whl` 的 `operon-library.json`）再校验一次，重复同样拒绝。
- **两种 wheel**：
  | 范围 | 命令/入口 | 产物 |
  | --- | --- | --- |
  | 整库 | `operon library publish --library-root <lib-root> --output <dir>` | `<dir>/lib-<name>-<version>-py3-none-any.whl` |
  | 单算子 | 同上加 `--operator <operator-id>`（或 `source` 直接给算子根） | `<dir>/operators/<id>-<version>-py3-none-any.whl`，`operon-library.json` 的 `scope=operator` |
- **原地打包**：源目录只读；输出目录由用户选择（默认 `<data_dir>/studio-wheels`），不修改源库、
  不写 C: 盘外路径、不自动安装。
- **UI（Studio → 库页）**：表单为「源目录（浏览）/ 库名 / 版本 / 算子（可选）/ 输出目录」+「打包为 whl」；
  提交后显示作业卡片（状态、sha256、体积、文件数、范围），可取消/失败恢复；下方列出已构建 wheel 与
  「导入 .whl」按钮。空态给“选择一个库根或算子根开始打包”；错误态显示错误码与可复制的修正建议。
- **HTTP**：`POST /api/v1/libraries/package`（JSON `{source, operator?, name?, version?, output_dir?}`，
  同步构建返回 202 job envelope）；`GET /api/v1/libraries/package/jobs/{id}`；
  `POST /api/v1/libraries/install`（multipart 文件或 `{"path": ...}`，仅 `.whl`）。
- **错误码**：`duplicate_operator_in_library`、`wheel_required`、`library_format_unsupported`、
  `library_wheel_invalid`（容器/RECORD/哈希/manifest 不符）、`library_wheel_unsafe_member`（穿越/链接）、
  `library_wheel_too_large`、`library_wheel_limit`、`operator_not_found`。
- **不做**：不在 UI 里上传源码 zip、不把 wheel 自动装进库、不在打包时注入资产计划；这些走安装接口或 W2。

