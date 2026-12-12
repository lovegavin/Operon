# 用户动作矩阵（USER-ACTION-MATRIX）2026-12-11

> 目的：站在**真实用户**角度穷举"用户可能做的所有动作与需求"，逐条对照当前代码 / UI 判定
> PASS / PARTIAL / MISSING，给出缺口等级与最小可用修法，作为补丁与技术报告的共同挂接点。
>
> **口径**：状态一律以代码为准（路由表、CLI argparse、前端组件、i18n 文案）。
> 无法从代码确认的写 `UNVERIFIED`，不推测"应该已经实现"。
> 本文只做判定与建议，不含实现改动。

## 0. 快照与判定材料

| 项 | 值 |
| --- | --- |
| 仓库 | `\\wsl.localhost\Ubuntu-24.04\home\gavin\Operon`（WSL 侧 `/home/gavin/Operon`） |
| 路径说明 | 任务首选的 `D:\OperonAccept\source` **在本机不存在**，故按约定回落到 UNC 工作树 |
| 分支 / HEAD | `main` @ `05ede99d5`（`fix(release): complete protocol 4.0 declarations and rebuild library bundle`）；此前审计起点 `2df7c77f` 已过时 |
| 工作树 | HEAD `05ede99d5` + 未提交改动 48 项（快照时间 2026-12-11 10:42；并行任务仍在改，实际条数以 `git status --short` 为准）；未跟踪项含 `src/web/asset_plan_api.py`、`operon/library_wheel.py` |
| 协议 | v4（library 独立版本；8.x 为旧版） |
| 主要证据源 | `src/web/api.py`、`src/web/*_api.py`、`src/web/routes.py`、`operon/cli.py`、`frontend/src/*.tsx`、`frontend/src/i18n/zh-CN.json`、`docs/` |
| 并发说明 | 审计（10:30–10:45）期间有并行实现/文档改动：`src/web/asset_plan_api.py` 10:32、`operon/library_wheel.py` 10:37、`docs/OPERON_TECH_REPORT.md` 10:42；U088 已按 10:44 复核由 MISSING 降为 PARTIAL |

### 路由探测结论（决定多处 MISSING）

`src/web/api.py` 的 `ROUTES` 是按前缀最长匹配的 `{path: handler}`，GET 默认，非 GET 必须由
`HTTP_ROUTES` 显式声明。因此：

- 前端实际可用入口 = `src/web/API_ROUTES`（约 110 条）+ `ROUTES` 中未出现在 `API_ROUTES` 的
  同名 GET（静态界面、`/api/version`、`/health`、`/ready`、`/api/random` 等）。
- 后端模块里有函数但没有 HTTP 暴露、且前端不引用的能力，对用户**不可达**（典型：`assets*`、
  `executions*`、`events*`、`runs*`、`flow`、`nodes`、`pool`、`large-resources`、`script`、
  `operator-catalog` 未出现在 `API_ROUTES`）。

### 用户类型

| 代号 | 用户 | 关心什么 |
| --- | --- | --- |
| A | 首次使用者 | 装机→打开→模板→运行→看结果，一路不要卡 |
| B | 生信分析师 | 换数据、改参数、失败重试、批处理、长任务、中断恢复 |
| C | 库/胶囊作者 | 写算子、打包 whl、发布、更新、撤回、签名 |
| D | 管理员 | 导入库、环境、权限、配额、审计、清理、升级、备份/迁移 |
| E | 离网/受限用户 | 无网安装、离线资产、内网远端、只读介质 |

### 图例

- `PASS` 代码已实现且用户可触达；`PARTIAL` 有入口但缺关键能力或只在 CLI；`MISSING` 无用户入口；
  `UNVERIFIED` 代码中无法确认。
- 缺口等级：`P0` 阻止主流程或造成数据/安全风险；`P1` 主流程可绕但有明显代价；`P2` 体验/完备性。
- "修法"= 最小可用修法（一句话），不是完整设计。

## 1. 统计

| 指标 | 数值 | 说明 |
| --- | --- | --- |
| 动作总数 | **153** | U001–U153，5 类用户（3 条跨类记为 E/D、A/B、B/D） |
| PASS | **83**（54.2%） | 代码已实现且用户可触达 |
| PARTIAL | **36**（23.5%） | 有入口但缺关键能力，或只在 CLI |
| MISSING | **27**（17.6%） | 无用户入口 |
| UNVERIFIED | **7**（4.6%） | 代码无法确认，未计入缺口统计 |
| 需要修法合计 | **70** | PARTIAL 36 + MISSING 27 + UNVERIFIED 7 |
| P0 | **9** | 其中 U010 为 UNVERIFIED 预置 |
| P1 | **36** | 其中 U059、U144 为 UNVERIFIED 预置 |
| P2 | **25** | 其中 U043、U112、U145、U150 为 UNVERIFIED 预置 |
| 按用户类型 | A 38 / B 50 / C 22 / D 26 / E 14 | 另有 3 条跨类合写（A/B、B/D、E/D），合计 153 |

> 复核方式：`grep -cE '^\| U[0-9]{3} \| [ABCDE]' docs/design/USER-ACTION-MATRIX-2026-12-11.md` 应为 153（只匹配矩阵行，
> 不含 §3 P0 表与 §7 UNVERIFIED 表的同号行）；再按第 6 列（状态）与第 8 列（等级）分组即可复算上表。

## 2. 动作矩阵

### 2.A 首次使用者（A）

| 编号 | 类型 | 场景/目标 | 用户预期（看到什么/点什么） | 入口 | 状态 | 证据（文件:行/路由/命令） | 等级 | 备注（失败态/修法） |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| U001 | A | 获取并安装（Windows） | 双击 `Operon_Setup.exe`，选目录，装完直接启动 | 安装器 | PASS | README 安装节；Windows 安装器打包 | — | 静默安装 / 非管理员 / 企业分发未验证 |
| U002 | A | 服务器或源码方式安装 | `install.sh --prefix` 或 `pip install .` 后能 `operon serve` | install.sh / pip | PASS | README；`operon/cli.py` serve | — | 依赖安装需联网（见 U139） |
| U003 | A | 首次启动桌面窗口 | 双击图标出现窗口，不用先记命令 | 桌面入口 | PASS | README 快速开始；`App.tsx` | — | 首次启动耗时无进度提示 |
| U004 | A | 浏览器打开界面 | 打开 `http://127.0.0.1:8765` 看到画布 | `operon serve --port` | PASS | README 快速开始；`api.py:99-107` | — | 仅本机可访问（见 U135） |
| U005 | A | 冷启动空态说清下一步 | 首屏告诉我"还没有算子库，去导入" | 画布空态 | PASS | `i18n:156` 全新安装的 Operon Studio 不包含算子 | — | 文案到位 |
| U006 | A | 导入算子库（合法 .whl） | 选 `.whl` → 校验 → 算子出现在算子板 | 设置 / `/api/plugins/install` | PASS | `plugin_api.py:137`；`i18n:647` 校验导入 | — | 仅收 `.whl`，整库 zip 已 410 |
| U007 | A | 导入损坏包 | 明确报"校验失败 / 文件不可读"，不留半装状态 | 同上 | PASS | `i18n:648` 校验算子包；`:526` 文件不可读 | — | 失败后是否回滚库状态 UNVERIFIED |
| U008 | A | 导入旧版 8.x 库 | 提示不兼容并拒绝，而不是装坏 | 同上 | PASS | `i18n:544` 无法导入旧版 8.x 算子库 | — | 文案明确 |
| U009 | A | 导入同名冲突 | 告诉我同名算子属于不同包，并给处理选择 | 同上 | PASS | `i18n:247` | — | 只有提示，无"覆盖/保留"单选 |
| U010 | A | 导入恶意路径/越界 zip | 拒绝并说明原因，不能写出库目录 | 同上 | UNVERIFIED | `plugin_api.py:137` 仅判扩展名；未见 zip-slip 断言与测试 | P0 | 修法：解包前对每个 entry 做规范化前缀校验并加回归测试 |
| U011 | A | 从示例/模板开始 | 点一下就有能跑的示例图 | 首屏示例 | PASS | `App.tsx:1356` `bootstrap.demo` | — | 示例需先有库 |
| U012 | A | 打开已保存路线 | 列表选一个，画布与参数还原 | 打开路线 | PASS | `openSaved`；`/api/workflows` | — | 版本不匹配提示见 `i18n:932` |
| U013 | A | 新建空白画布 | 点"+"得到空白未命名页 | 页签"+" | PASS | `App.tsx:496` `newPage()` | — | — |
| U014 | A | 添加算子 | 从算子板拖入或点选加入 | 算子板 | PASS | `AddOperators.tsx` | — | — |
| U015 | A | 连线 | 拖端口连线，非法连接被拒并有提示 | 画布 | PASS | `App.tsx` 画布端口 | — | 环检测提示文案未核 |
| U016 | A | 填参数 | 选中算子→右侧表单→按类型给控件 | 检查器 | PASS | `Inspector`；参数 schema | — | — |
| U017 | A | 必填/类型不符被拦住 | 运行前红字指出哪个参数不对 | 检查器 / 运行前预检 | PARTIAL | `i18n:835` 结构与字段预检 · 实际数值在运行时校验 | P1 | 修法：把运行时数值校验提前到运行前预检并定位到参数 |
| U018 | A | 环境检查 | 点"检查环境"看到缺哪些依赖 | `/api/check-environment` | PASS | `environment_api.py` | — | — |
| U019 | A | 一键装依赖 | 缺依赖给按钮，装完能跑 | `/api/environments/prepare` | PASS | `API_ROUTES:50` | — | 需联网（见 U139） |
| U020 | A | 运行 | 点运行→有进度→出结果 | 运行按钮 | PASS | `/api/jobs`；`jobs` 子命令 | — | — |
| U021 | A | 看进度/日志 | 实时滚动进度与日志 | 任务页签 | PASS | `Results.tsx:280` logs | — | — |
| U022 | A | 结果预览 | 不下载也能看表格/图 | 结果页签 | PASS | `Results.tsx` preview | — | — |
| U023 | A | 下载结果 | 每步一个下载按钮 | 结果页签 | PASS | `Results.tsx:533` `exports/{step}/download` | — | 无"全部打包下载"（见 U066） |
| U024 | A | 用外部查看器打开 | 结果交给已配置的查看器 | `/api/v1/viewers` | PASS | `API_ROUTES:10` | — | — |
| U025 | A | Ctrl+S 保存 | 按 Ctrl+S 就保存并有提示 | 快捷键 | PASS | `App.tsx:1216`；`i18n:141` | — | — |
| U026 | A | 关掉再开还在 | 重开客户端，路线/结果都在 | 工作区 | PASS | `/api/workspace`；`/api/bootstrap` | — | — |
| U027 | A | 换界面语言 | 设置里切换，立即生效 | 设置→语言 | PASS | `LanguageSettings` | — | — |
| U028 | A | 换主题 | 浅色/深色切换 | 设置→外观 | PASS | `AppearanceSettings`；`i18n:96` | — | "跟随系统"未验证 |
| U029 | A | 查快捷键 | 看到完整快捷键表 | 帮助/快捷键 | PASS | `i18n:762` 画布快捷键 | — | 仅画布，无冲突检测 |
| U030 | A | 查版本/关于 | 菜单里看到版本号与构建信息 | 设置→更新 | PARTIAL | `/api/version`；`UpdatesSection` | P2 | 修法：加 About 块显示 app/library/protocol 版本与许可 |
| U031 | A | 查帮助/跳文档 | 每个面板有"这是什么/文档"入口 | HelpTip | PARTIAL | `HelpTip` 上下文提示；无帮助中心/外链 | P2 | 修法：帮助按钮跳 `docs/` 对应页并支持 F1 |
| U032 | A | 检查更新 | 点一下知道有没有新版 | 设置→更新 | PASS | `/api/updates/check` | — | — |
| U033 | A | 升级 | 下载并应用，重启后功能正常 | 设置→更新 | PARTIAL | `api.py` updates apply；升级后协议迁移未串联 | P1 | 修法：升级落地后自动跑 `operon migrate` 并校验库兼容 |
| U034 | A | 降级 | 装回旧版且数据不坏 | — | MISSING | 无降级命令/文档路径 | P1 | 修法：文档化"备份→装旧安装器→migrate 回放"并给检查命令 |
| U035 | A | 卸载 | 卸载程序/命令，干净移除 | — | MISSING | 无 uninstall；README 未写卸载 | P2 | 修法：安装器加卸载项，CLI 加 `operon uninstall --dry-run` |
| U036 | A | 卸载残留清理 | 明确告诉我哪些目录要手删 | — | MISSING | 无"残留"字样；无清理命令 | P2 | 修法：卸载末尾打印 profile/workspace/data 三处路径 |
| U037 | A | 安装自检 | 装完能自证"装对了" | CLI | PARTIAL | `operon selfcheck`（无 HTTP/UI/报告文件） | P2 | 修法：`selfcheck --json` 落盘并给 UI 按钮 |
| U038 | A | 数据目录在哪/能否搬 | 告诉我目录并给迁移办法 | CLI | PARTIAL | `operon migrate --apply`（含迁移前备份） | P2 | 修法：`operon paths` 列出全部目录并标注可搬迁性 |

### 2.B 生信分析师（B）

| 编号 | 类型 | 场景/目标 | 用户预期（看到什么/点什么） | 入口 | 状态 | 证据（文件:行/路由/命令） | 等级 | 备注（失败态/修法） |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| U039 | B | 换本地输入数据 | 文件选择器选本地文件 | `/api/browse` | PASS | `API_ROUTES:32`；`StorageFilePicker` | — | — |
| U040 | B | 选远端路径数据 | 远端主机树里点选 | `/api/remote/{id}/browse` | PASS | `API_ROUTES:38` | — | — |
| U041 | B | 多文件组合输入 | 一组文件当一个输入（PLINK/10x） | 检查器 | PASS | `i18n:23` | — | — |
| U042 | B | 文件被换/缺哈希要告警 | 运行前发现文件变了并说明 | 运行前校验 | PARTIAL | `i18n:974` 运行前检查所选文件版本；`:1114` 未登记不参与就绪 | P0 | 修法：未登记哈希的输入一律降级为"未校验"并在运行前强制确认 |
| U043 | B | 清空/解绑输入 | 把已选输入去掉 | 检查器 | UNVERIFIED | 未见清空控件证据 | P2 | 修法：每个输入行加"清除"并写回空值 |
| U044 | B | 查看资源清单 | 每项资源位置/大小/是否就绪 | 资源节 | PASS | `/api/resources`；`LargeResourceSection` | — | — |
| U045 | B | 大资源只链接不复制 | 选目录后只登记路径，不复制字节 | 资源链接 | PASS | `i18n:102` | — | — |
| U046 | B | 解除资源链接 | 断开登记关系但不动文件 | CLI | PARTIAL | `resources unlink`；UI 未见解除入口 | P1 | 修法：资源行加"解除链接"并复用 unlink |
| U047 | B | 下载资源/看进度/取消 | 进度条与取消按钮 | 资源 | PASS | `resources/{name}/download`、`/cancel` | — | — |
| U048 | B | 下载中断后续传 | 断网后接着下，不重头来 | 资源 | PARTIAL | 有 cancel；续传语义未验证 | P1 | 修法：暴露已传字节并从偏移继续，UI 显示"续传" |
| U049 | B | 配置资源根目录 | 设置里改资源盘位置 | 设置→资源 | PARTIAL | `SettingsPage.tsx:12` 有 `resources`，`:27` 无导航项 | P1 | 修法：补导航项与页面（类型已就位） |
| U050 | B | 搜索算子（库目录） | 输入关键词过滤 | 算子库目录 | PASS | `LibraryCatalog.tsx:66/67` 搜索算子库 | — | 算子板内无搜索（见 U051） |
| U051 | B | 收藏/最近使用算子 | 星标常用、最近列表 | 算子板 | MISSING | `i18n` 无"收藏"键（`grep -c 收藏` = 0） | P2 | 修法：加"最近使用"（本地记录 last-used）+ 星标 |
| U052 | B | 按分类/标签浏览 | 左侧分类树，点分类过滤 | 算子板 | PASS | catalog category | — | — |
| U053 | B | 查算子说明与参数文档 | 侧栏显示相邻 Markdown | 检查器 | PASS | `/api/operators/describe` | — | — |
| U054 | B | 看算子源码 | 点"源码"看实现 | 检查器 | PASS | `/api/operators/{id}/source` | — | — |
| U055 | B | 只重跑某一步 | 改一个参数只重算受影响下游 | 画布 | PARTIAL | 仅整图运行；无单步重算 | P1 | 修法：加"从此步重算"并对缓存命中步复用产物 |
| U056 | B | 取消运行 | 点取消，进程真的停 | 任务页签 | PASS | `jobs/{id}/cancel` | — | 算子忽略信号时无强杀（见 U057） |
| U057 | B | 卡死任务强杀 | 取消无效时能强制结束 | 任务/池 | PARTIAL | `pool stop` force；未覆盖本地卡死算子 | P1 | 修法：取消超时后升格 kill 进程树并记录终止原因 |
| U058 | B | 并发/排队控制 | 设置并发数，超出排队 | 设置→执行 | PASS | `ConcurrencySettings`；`i18n:486` 排队中 | — | — |
| U059 | B | 设置超时 | 给任务设超时上限，超时即失败 | — | UNVERIFIED | 未找到超时配置键 | P1 | 修法：`timeout` 进 schema 默认值，超时写 run.json 终止原因 |
| U060 | B | 断点续跑 | 从失败那步接着跑 | — | MISSING | 无 checkpoint/resume | P0 | 修法：按步产物落盘做 checkpoint，失败后从最小失败步重建（复用缓存键） |
| U061 | B | 服务重启后任务还在 | 重启服务，任务状态可查 | CLI | PARTIAL | `operon engine` resumable events；UI 未验证 | P1 | 修法：启动时扫描未终结 run 并标"中断"，UI 给"续跑/放弃" |
| U062 | B | 单步失败重试 | 点重试只重试这一步 | 任务 | PASS | environment retry；preview 重试 | — | 普通算子步无重试按钮 |
| U063 | B | 看完整日志 | 完整进程日志可滚动 | 运行日志 | PASS | `Results.tsx:280` logs | — | — |
| U064 | B | 导出日志文件 | 下载/另存日志给别人 | — | PARTIAL | 有"完整进程日志"展示，无下载按钮 | P2 | 修法：`/api/jobs/{id}/logs/download` + 按钮 |
| U065 | B | 结果表格/图交互 | 排序、筛选、看分布 | 结果 | PASS | `Results` preview | — | 大结果分页依赖后端 rows 参数 |
| U066 | B | 批量下载结果 | 一次拿全部产物 | — | MISSING | 仅逐步骤下载 | P2 | 修法：`exports/all` 打 zip 流式下载 |
| U067 | B | 删除运行记录/产物 | 清理不要的历史与磁盘 | — | MISSING | 无 job delete 路由 | P1 | 修法：`DELETE /api/jobs/{id}` + 产物目录回收站 |
| U068 | B | 从历史恢复到画布 | 用某次运行还原当时输入 | 运行记录 | PASS | `App.tsx:1840` `onRestore` | — | — |
| U069 | B | 复制/粘贴子图 | 框选→Ctrl+C/V | 画布 | PASS | `App.tsx:586` `pasteSelection` | — | — |
| U070 | B | 撤销/重做 | Ctrl+Z / Ctrl+Y 回退编辑 | 画布 | PASS | `App.tsx:1220/1225` | — | 跨页签撤销边界未核 |
| U071 | B | 多页面并行 | 多页签同时编辑 | `DocumentTabs` | PASS | `App.tsx:1289` | — | — |
| U072 | B | 页面重命名/关闭 | 双击改名，×关闭 | 页签 | PASS | `App.tsx:1289` `onRename` | — | 关闭未保存页是否提示 UNVERIFIED |
| U073 | B | 删除已保存路线 | 删掉不要的路线 | 路线库 | PARTIAL | `routes` manage delete + 已删除恢复（软删） | P2 | 修法：软删保留，另给"彻底删除"并说明影响 |
| U074 | B | 另存为副本 | 复制一份再改，原图不动 | 页签菜单 | PASS | 复制副本 | — | — |
| U075 | B | 导入工作流文件 | 选 YAML/JSON 导入成路线 | `/api/workflows/import` | PASS | `API_ROUTES:30`；`i18n:392` | — | — |
| U076 | B | 导出路线为 YAML | 导出给同事/进版本库 | `/api/workflows/export/yaml` | PASS | `API_ROUTES:30`；`i18n:319` | — | — |
| U077 | B | 编译执行计划 | 看到每步命令/依赖/输入绑定 | 执行计划页 | PASS | `PlanPanel.tsx:50`；`/api/execution/plan` | — | — |
| U078 | B | 计划导入与绑定检查 | 导入 plan 文件，看缺哪些文件 | 执行计划页 | PASS | `PlanPanel.tsx:57/66` | — | 只比对 path 存在性 |
| U079 | B | 提交计划拿回执 | 提交后拿到可交换的回执 | 执行计划页 | PARTIAL | `recordSubmission`；回执链域缺失（R15） | P1 | 修法：回执写 domain 字段并让 `export-lookup` 能校验 |
| U080 | B | 导出记录满了怎么办 | 明确提示且不自动删原始记录 | 执行计划页 | PASS | `i18n:325` | — | 需人工清理（见 U067） |
| U081 | B | 生产环境/共享池运行 | 选池/节点提交 | `/api/pool`、`/api/nodes` | PASS | `API_ROUTES` | — | — |
| U082 | B | 远端环境准备与重试 | 远端装依赖、失败可重试 | `/api/remote/{id}/environments` | PASS | `API_ROUTES:38` | — | — |
| U083 | B | 远端库同步 | 把库推到远端并校验 | `/api/remote/{id}/library/sync` | PASS | `i18n:251` | — | — |
| U084 | B | 远端断线重连 | 掉线自动重连并说明任务仍在跑 | 顶部状态 | PASS | `i18n:549`；`:97` | — | — |
| U085 | B | 信任主机指纹 | 首次连接要我确认指纹 | 服务器配置 | PASS | `trust` + fingerprint | — | 变更指纹的告警未核 |
| U086 | B | 增删服务器配置 | 保存/删除远端主机 | 设置→服务器 | PASS | `saveRemote`/`removeRemote`；`/api/remote` | — | — |
| U087 | B | 资产清单导入导出 | 清单文件搬进搬出 | 资产 | PASS | `i18n:309`；`/api/assets` | — | 无签名/清单元数据校验 |
| U088 | B | 资产计划查看/预检/发布 | 看到计划、点预检、点发布 | 资产计划 | PARTIAL | 只读 `GET /api/v1/assets/plans`、`GET .../{identifier}` 已存在（`src/web/asset_plan_api.py:41`、`:58`）；写入口 `POST` 恒 403 `assets_write_scope_required`（`:68`）；`frontend/src/api.ts`、`PlanPanel.tsx` 无 `assets/plans` 引用（无编辑器 UI） | P0 | 修法：UI 先接只读列表+详情（接口已就绪），预检/发布走 `assets:write` scope |

### 2.C 库/胶囊作者（C）

| 编号 | 类型 | 场景/目标 | 用户预期（看到什么/点什么） | 入口 | 状态 | 证据（文件:行/路由/命令） | 等级 | 备注（失败态/修法） |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| U089 | C | 新建算子脚手架 | 一条命令生成算子目录与骨架 | CLI | PASS | `plugin init` | — | — |
| U090 | C | 结构检查 | 代码/协议不合规被逐条指出 | CLI | PASS | `plugin check`；`script inspect` | — | — |
| U091 | C | 写 v3 声明与相邻 Markdown | 按协议写参数 JSON 与文档 | 协议 | PASS | 协议 v3；相邻 Markdown | — | 手写易错，无模板校验提示 |
| U092 | C | 单算子打包 | 产出可安装 `.whl` | CLI | PASS | `plugin build`；`developer.py:212` `dist/*.whl` | — | — |
| U093 | C | 整库打包 | 一次打整库 provider wheel | CLI | PASS | `plugin export-library` | — | — |
| U094 | C | 指定输出目录 | `--dest/--output` 指定落点 | CLI | PARTIAL | `plugin build` 无 `--dest/--output` | P2 | 修法：`plugin build --dest DIR`（默认仍为 `dist/`） |
| U095 | C | 校验包（结构/依赖） | 打包后自检通过 | CLI | PASS | `plugin check/test` | — | — |
| U096 | C | 安装到本地库 | 打好的包装上就出现在算子板 | CLI/UI | PASS | `plugin install`；`/api/plugins/install` | — | — |
| U097 | C | 发布路线/注册接口 | Ctrl+S 后同事能拿到 | UI | PASS | `i18n:141`；`routes register` | — | 无版本化发布记录 |
| U098 | C | 发布查看器 | 把查看器配置分发出去 | — | PARTIAL | 可配置查看器；无分发通道 | P2 | 修法：查看器配置随库包导出/导入 |
| U099 | C | 撤回/删除已发布算子 | 下架后他人拉不到 | CLI | PASS | `plugin remove`；`manage_item` | — | — |
| U100 | C | 恢复预装版本 | 改坏能回滚到预装 | CLI | PASS | `i18n:241`；`plugin restore` | — | — |
| U101 | C | 维护版本号 | 改版本号并写回元数据 | UI | PASS | `i18n:741` | — | 与库包锁定的校验未核 |
| U102 | C | 包签名/验签 | 发布前签名，安装时验签 | — | MISSING | 无"签名"键、无验签代码 | P1 | 修法：whl 附 `.sig` + 安装时按可选公钥校验 |
| U103 | C | 创建胶囊 | 把一次运行封成可搬运胶囊 | — | MISSING | `capsule/build.py:74` `stage_capsule` 无生产调用；无 `capsule` CLI | P0 | 修法：先接 `operon capsule create` 到 `stage_capsule`（函数已就绪） |
| U104 | C | 运行胶囊 | 拿到胶囊能复跑并验真 | — | MISSING | E2E 步骤 20 未实现 | P0 | 修法：`capsule run` 校验 identity→按锁重建→复用 jobs 引擎 |
| U105 | C | 导出/导入胶囊 | 胶囊能在机器间搬运 | — | MISSING | 无 extract/import；无 `/api/v1/capsules` | P0 | 修法：加 `capsule export/import`（tar + 清单校验，先只读导入） |
| U106 | C | 接受/拒绝胶囊 | 有审批与拒绝理由 | — | MISSING | `identity.py:47-58` 单条无链 | P1 | 修法：identity 加 `chain[]` 与接受记录，拒绝写原因 |
| U107 | C | 升级/撤回/删除胶囊 | 胶囊版本演进与下架 | — | MISSING | 无胶囊生命周期操作 | P1 | 修法：以 `capsule_id` 为键的 list/get/delete 三端点 |
| U108 | C | 查看胶囊内容清单 | 打开胶囊看包含哪些步与文件 | — | MISSING | 无 capsule read（E2E 步骤 21） | P1 | 修法：`capsule read` 输出步/资产/输入摘要 |
| U109 | C | 跨机回执交换 | 把回执带回去核销 | CLI | PARTIAL | `plan export-lookup`；胶囊回执缺失 | P1 | 修法：回执与 `plan_id` 绑定，导出/导入双向幂等 |
| U110 | C | 依赖锁定/构建配方 | 锁定实际加载的算子版本 | CLI | PARTIAL | environment lock 存在；与胶囊未打通 | P1 | 修法：胶囊清单直接引用 environment lock 的哈希 |

### 2.D 管理员（D）

| 编号 | 类型 | 场景/目标 | 用户预期（看到什么/点什么） | 入口 | 状态 | 证据（文件:行/路由/命令） | 等级 | 备注（失败态/修法） |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| U111 | D | 启动/停止服务 | `service start/stop` 并有状态 | CLI | PASS | `service {start,status,stop}` | — | 无 restart（可用 stop+start） |
| U112 | D | 注册为系统服务/开机自启 | 重启机器后自动可用 | — | UNVERIFIED | `service` 无 install/autostart | P2 | 修法：文档给 systemd/schtasks 片段，CLI 加 `service install` |
| U113 | D | 健康检查 | 探活端点给探针用 | HTTP | PASS | `/health`、`/ready` | — | 无版本/库状态字段 |
| U114 | D | 运行自检 | 一键体检并出报告 | CLI | PARTIAL | `operon selfcheck`（无 HTTP/UI/报告文件） | P1 | 修法：`selfcheck --json` + `GET /api/diagnostics/selfcheck` |
| U115 | D | 导出诊断包 | 打包日志/配置/版本发我 | — | MISSING | 无端点/命令 | P1 | 修法：`diagnostics/bundle` 打 zip（脱敏）供工单 |
| U116 | D | 日志级别与保留 | 调级别、自动轮转 | — | MISSING | 未找到配置键 | P2 | 修法：`log_level`/`log_keep_days` 进配置 + 启动时轮转 |
| U117 | D | 权限范围（agent） | 连接时选只读/可编辑/可运行 | UI | PASS | `i18n:704`；scope 门禁 | — | — |
| U118 | D | 只读模式 | 只读挂载，绝不能跑 | CLI | PASS | `mcp --read-only` | — | 仅 MCP 适配器，HTTP 无对应开关 |
| U119 | D | 多用户账号 | 不同人不同权限 | — | MISSING | 无用户概念 | P2 | 修法：暂以"多实例+端口隔离"文档化，不做账号体系 |
| U120 | D | 审计日志 | 谁在何时跑了什么 | — | MISSING | 无 `audit` 字样 | P1 | 修法：run 生命周期写 append-only `audit.jsonl`（含 scope/peer） |
| U121 | D | 审计导出 | 导出审计给合规 | — | MISSING | 同上 | P2 | 修法：`audit.jsonl` 按时间窗导出 |
| U122 | D | 配额管理 | 限制每人/每项目磁盘与算力 | — | MISSING | 仅 `.remote/transfers.py:123` 内部 `quota_bytes` | P2 | 修法：workspace 级磁盘上限 + 超限拒跑 |
| U123 | D | 缓存磁盘上限 | 设上限并自动清理 | 设置 | PASS | `i18n:848` 缓存磁盘上限 | — | 自动清理时机 UNVERIFIED |
| U124 | D | 磁盘清理/GC | 清掉旧运行产物释放空间 | — | PARTIAL | `engine`/`jobs` 生命周期未验证；R31 gc root guard | P1 | 修法：按保留策略 GC，先 dry-run 列候选 |
| U125 | D | 整体备份 | 一键备份数据目录可还原 | CLI | PARTIAL | `migrate --apply` 仅迁移前备份 | P1 | 修法：`operon backup --to DIR`（profile/workspace/state） |
| U126 | D | 迁移到新机 | 整机搬家后数据可用 | CLI | PARTIAL | `operon migrate`；工作区可搬迁 | P1 | 修法：文档化"停服→备份→拷→migrate→起服"并给校验脚本 |
| U127 | D | 升级应用 | 新版装上后旧数据可用 | UI/安装器 | PARTIAL | `/api/updates/*`；升级后迁移未串联 | P1 | 修法：启动时检测 protocol 版本，必要时提示 migrate |
| U128 | D | 回滚到旧版 | 升级出问题能退回 | — | MISSING | 无回滚 | P1 | 修法：升级前自动快照 + `operon rollback --to <snapshot>` |
| U129 | D | 卸载与残留清理 | 干净卸载 | — | MISSING | 无 uninstall | P2 | 修法：同 U035/U036 |
| U130 | D | 向远端导入库 | 远端装库并核验 | HTTP/CLI | PASS | remote library install/check/plan | — | — |
| U131 | D | 服务器树注册/中继 | 多级树自动注册与中继 | HTTP | PARTIAL | `trees/ensure`；E2E 步骤 8/9/10 未实现 | P1 | 修法：先支持单级树 ensure + 幂等重试 |
| U132 | D | 删除服务器树 | 忘掉并删除远端目录 | HTTP | PASS | `trees/{fp}/forget --delete`（步骤 13） | — | 删除不可逆，需二次确认 |
| U133 | D | 远端资源登记/链接 | 远端资源登记与链接 | CLI | PARTIAL | `resources --profile link`；无远端资产计划 | P1 | 修法：plan `sources[]` 加 remote 种类 |
| U134 | D | 存储根/白名单 | 限制可访问的盘与目录 | HTTP | PARTIAL | `/api/v1/storage/roots`；设置页未挂载 | P1 | 修法：把 roots 接到 U049 的资源设置页 |
| U135 | D | 内网共享访问 | 同事从另一台机器打开 | — | MISSING | `api.py:99-107` 非本地 Host/Origin 直接 403 | P0 | 修法：加显式 `--allow-host` + token，默认仍只允许本地 |
| U136 | D | 通知/更新提醒 | 有新版本/任务结束提醒我 | UI | PARTIAL | `UpdatesSection` 仅页内提示 | P2 | 修法：见 U152 |

### 2.E 离网/受限用户（E）

| 编号 | 类型 | 场景/目标 | 用户预期（看到什么/点什么） | 入口 | 状态 | 证据（文件:行/路由/命令） | 等级 | 备注（失败态/修法） |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| U137 | E | 无网安装 | 离线介质装完可用 | 安装包 | PARTIAL | `install.sh`/zip；离线 wheels 未说明 | P1 | 修法：发布页附离线 wheels + 安装脚本说明 |
| U138 | E | 离线导入算子库 | 拷 `.whl` 过去装上 | UI/CLI | PASS | `plugin install` 不联网 | — | — |
| U139 | E | 离线装依赖 | 无网也能补齐依赖 | — | MISSING | 环境准备需 index | P1 | 修法：支持本地 wheelhouse 路径作为 index |
| U140 | E | 离线资产（拷贝+链接） | 拷好文件再登记 | CLI/UI | PASS | `resources link --source` | — | — |
| U141 | E | 离线完整性校验 | 校验拷来的文件没坏 | CLI | PARTIAL | `assets plan verify-catalog`；`plugin check` | P1 | 修法：链接后强制哈希比对并在 UI 显示"已校验" |
| U142 | E | 内网远端 SSH 执行 | 走内网 SSH 主机跑 | HTTP | PASS | `/api/remote/{id}/exec` | — | — |
| U143 | E | 内网多树远端 | 多层跳板 | HTTP | PARTIAL | 同 U131 | P1 | 修法：树链存 `parent` 关系，逐级 ensure |
| U144 | E | 无 DNS/走代理 | 代理与直连都能配 | — | UNVERIFIED | 未见 proxy 配置 | P1 | 修法：读 `HTTPS_PROXY`/`NO_PROXY` 并在自检中显示生效值 |
| U145 | E | 只读介质运行 | 从只读盘/U 盘直接跑 | — | UNVERIFIED | 工作区需可写 | P2 | 修法：`--data-dir` 指向可写盘，启动时检测只读并提示 |
| U146 | E | 纯 CLI 无浏览器 | 全程命令行跑完 | CLI | PASS | `run`/`jobs`/`assets` | — | — |
| U147 | E | headless 供同事访问 | 服务绑内网地址 | — | MISSING | 同 U135 | P0 | 修法：同 U135（显式白名单 + token） |
| U148 | E | 空气间隙搬运清单 | 清单文件往返不丢信息 | UI | PARTIAL | `/api/assets` 清单；无签名/校验 | P1 | 修法：清单加 `sha256` 与生成器版本 |
| U149 | E | 小容量磁盘 | 空间不足前就提示 | UI | PARTIAL | 缓存上限；磁盘满无预检 | P1 | 修法：运行前估算产物需求并与可用空间比对 |
| U150 | E | 长时间离网运行 | 断网不打断本地任务 | UI | UNVERIFIED | 本地任务应不受影响，未见验证 | P2 | 修法：本地运行不依赖 WS，断线只影响日志流 |
| U151 | E/D | 无障碍：键盘与读屏 | Tab 走完、读屏能读、对比度够 | UI | PARTIAL | 大量 `aria-label`；无高对比/字号设置 | P2 | 修法：补高对比主题与字号档位，跑一遍键盘焦点顺序 |
| U152 | A/B | 通知（完成/失败） | 系统通知或应用内提醒 | — | MISSING | 仅 `App.tsx:340` toast | P2 | 修法：Web Notification + 任务结束时提示 |
| U153 | B/D | 计划任务/定时运行 | 定时跑同一路线 | — | MISSING | 无 scheduler/cron | P2 | 修法：先文档化外部 cron 调 `operon run`，不做内置调度 |

## 3. P0 缺口（9 条）

阻止主流程，或造成数据 / 安全风险。P0 内 1 项（U010）当前为 UNVERIFIED，按最高等级预置。

| 编号 | 缺口 | 为什么是 P0 | 最小可用修法 |
| --- | --- | --- | --- |
| U010 | 恶意 / 越界 `.whl` 导入无显式路径校验 | 供应链入口，可写出算子库目录 | 解包前逐 entry 规范化前缀校验 + 回归测试 |
| U042 | 未登记哈希的输入被静默视为就绪 | 用错文件产出"看起来对"的结论 | 未校验输入在运行前强制确认，并把校验状态写进 run.json |
| U060 | 无断点续跑 | 长任务失败即整图重跑，成本不可接受 | 步产物作 checkpoint，失败后从最小失败步重建 |
| U088 | 资产计划无写入口（仅 2 个 GET + 1 个恒 403 的 POST） | 计划→预检→发布主链路断在用户侧 | 先只读列表 + 详情，写操作单独走 `assets:write` scope |
| U103 | 胶囊创建无入口（`stage_capsule` 无生产调用方） | 胶囊产品线零入口 | `operon capsule create` 接 `stage_capsule`（函数已就绪） |
| U104 | 胶囊无法运行 | 产出物不可复跑即无价值 | `capsule run` 校验 identity 后复用 jobs 引擎 |
| U105 | 胶囊无法导出 / 导入 | 产物不可搬运，"可搬运"卖点落空 | `capsule export/import`（tar + 清单校验） |
| U135 | 非本地 Host / Origin 一律 403 | 部署形态被锁死为单机单用户 | `--allow-host` 白名单 + token，默认仍仅本地 |
| U147 | headless 供同事访问同上 | 同上（E 类硬阻） | 同 U135 |

## 4. P1 缺口汇总（36 条）

| 分组 | 条数 | 编号 | 一句话 |
| --- | --- | --- | --- |
| 运行与恢复 | 6 | U017 U055 U057 U059 U061 U067 | 预检不到参数值、不能只重跑一步、无强杀 / 超时、重启后任务不可续、删不掉运行记录 |
| 资源与环境 | 3 | U046 U048 U049 | 解除链接无 UI、续传未验证、资源设置页未挂载 |
| 备份 / 升级 / 回滚 | 6 | U033 U034 U125 U126 U127 U128 | 升级不串联迁移、无降级、无备份命令、搬迁靠手抄、无回滚 |
| 资产与离线校验 | 5 | U079 U133 U134 U141 U148 | 回执链域缺失、远端无资产计划、存储根未挂载、离线哈希弱、清单无签名 |
| 离线 / 代理 / 容量 | 3 | U137 U139 U149 | 离线 wheels 未提供、无本地 wheelhouse、磁盘满无预检 |
| 胶囊与发布 | 6 | U102 U106 U107 U108 U109 U110 | 无签名、无审批链、无生命周期、无清单读取、回执不闭环、依赖锁定未打通 |
| 运维与远端 | 5 | U114 U115 U120 U131 U143 | 自检无报告、无诊断包、无审计、树中继未完成 |
| 回收 | 2 | U124 U144 | GC 未验证、代理未覆盖 |

其中 U059、U144 状态为 UNVERIFIED，按 P1 预置。

## 5. 按页面 / 入口归并的缺口

### 5.1 画布与检查器（`App.tsx`、`Inspector`）

- 运行前预检只做结构（U017）；无单步重算（U055）；无断点续跑（U060）；无超时（U059）。
- 输入清空控件缺证据（U043）；未校验输入静默就绪（U042）。
- 关闭未保存页是否提示 UNVERIFIED（U072）。
- 帮助只有 HelpTip（U031）；无 About（U030）。

### 5.2 运行 / 结果 / 任务（`Results.tsx`、`TaskManager.tsx`）

- 四页签齐全（结果 / 运行日志 / 任务 / 运行记录），但**无删除运行记录**（U067）、**无批量下载**（U066）、**无日志下载**（U064）。
- 任务页签只有"正在执行 / 最近完成"两组，无重跑、无强杀（U057）。
- 断线重连文案已就位（U084）；重启后任务状态 UI 未验证（U061）。

### 5.3 执行计划（`PlanPanel.tsx`）

- 编译、导入、绑定检查、提交、导出记录都有；**回执链域缺失**（U079）；导出记录满只提示不清理（U080 → U067）。

### 5.4 资产（资源 / 资产计划）

- 资源：清单、下载、取消、链接（CLI）在；**解除链接无 UI**（U046）、**续传未验证**（U048）、**`resources` 设置分区未挂载**（U049）。
- 资产计划：**只有 3 条路由**（两个 GET + 一个恒 403 的 POST），无编辑 / 预检 / 发布 UI（U088）。
- 远端资源无资产计划（U133）；离线哈希校验弱（U141）。

### 5.5 算子库与作者工具

- 算子库目录有搜索（U050），**算子板无搜索 / 收藏 / 最近**（U051）。
- 打包无 `--dest`（U094）；无签名（U102）。
- 插件安装只收 `.whl`（U006），整库 zip 已明确 410 —— 文档与 UI 需同步（见补丁文档"whl 口径"）。

### 5.6 胶囊

- **全链路 0 入口**：无 CLI `capsule`、无 `/api/v1/capsules`、无 UI；`stage_capsule` 仅测试调用（U103–U108）。

### 5.7 设置与管理

- 设置六分区齐（服务器 / 查看器 / 执行 / 外观 / 语言 / 更新），`resources` 类型未挂载（U049 / U134）。
- 无审计（U120）、无配额（U122）、无诊断包（U115）、无回滚（U128）、无备份命令（U125）。

### 5.8 部署与访问

- `api.py:99-107` 本地边界把"内网共享"整类需求挡死（U135 / U147），缺显式白名单与 token。
- `service` 无 install / autostart（U112）；离线依赖与代理未覆盖（U139 / U144）。

## 6. 建议优先级

| 批次 | 目标 | 建议动作 |
| --- | --- | --- |
| 批次 1 | 让已存在的能力可达（P0 入口类） | U103 / U104 / U105 接 `stage_capsule` + 3 个 capsule 端点；U088 只读列表 + 详情 |
| 批次 2 | 可用且可控（P0 安全 / 部署类） | U010 解包校验；U042 未校验输入强制确认；U135 / U147 白名单 + token |
| 批次 3 | 长任务可用（P1 运行正确性） | U060 断点续跑 → U055 单步重算 → U059 / U057 超时与强杀 |
| 批次 4 | 可运维（P1 运维） | U120 审计 → U125 备份 → U128 回滚 → U114 / U115 自检与诊断包 |
| 批次 5 | 离线闭环（P1 资产 / 离线） | U141 / U148 校验与清单签名 → U139 本地 wheelhouse → U144 代理 |

## 7. UNVERIFIED 清单（待补证，7 条）

| 编号 | 待验证点 | 验证方式 |
| --- | --- | --- |
| U010 | `.whl` 解包是否有路径校验 | 构造含 `../` entry 的 whl 做导入测试 |
| U043 | 输入是否可清空 | 手动点检查器输入行 |
| U059 | 是否有超时配置 | 搜 schema / config 全量键 |
| U112 | 是否支持注册系统服务 | 查安装器脚本与文档 |
| U144 | 代理是否生效 | 设 `HTTPS_PROXY` 跑远端操作 |
| U145 | 只读介质是否可运行 | 挂只读目录跑一次 |
| U150 | 断网是否影响本地任务 | 断网后观察本地任务与 WS |

## 8. 与既有文档的关系

- 技术报告 `docs/OPERON_TECH_REPORT.md`：§4 验收表新增"对应用户动作"列，§5 新增"用户动作全覆盖"小节，
  均挂接本文编号；24 步定义不改。
- 补丁文档 `docs/patches/PATCH-ASSET-PLAN-2026-12-11.md`：新增"用户动作缺口与补丁"一节，只列 P0 / P1。
- 差异清单 `docs/design/REPORT-GAP-MATRIX-2026-12-11.md` 的 R01–R49 是"文档 vs 代码"视角；
  本文是"用户 vs 代码"视角，两者通过本文 §5 的页面归并互相索引。
