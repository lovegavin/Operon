# 0.0.0 端到端教程：重录清单（2026-12-15）

用户指出（m06257、m06285）：上一支“教程”不是端到端录屏，只是页面截图拼成的
4K 幻灯片，没有从安装开始如实记录全程；教程必须从安装开始连续录屏，覆盖所有
功能细节，尤其要讲清实体资源如何链接。

## 录制规则（硬要求）

- **一支真实 Windows 桌面连续录屏**：从双击 setup 之前开始，到收尾验证结束。
  不剪辑、不换镜头、不拼截图、不用幻灯片；字幕只能是后加的时间标注，不改画面。
- 开场镜头先展示：目标安装目录不存在或为空、没有旧 Operon 进程、尚未开始安装。
- 每一屏的操作和结果都是当次真实发生；每条结论都要在录屏里有对应的操作或输出。
- 已有实体资源（如 `D:\OperonAssets`、srv 上旧 6.0 资产）在使用时要在片中说明
  它是已有资源，不是这次重新下载的；同时拍到源目录、大小/哈希、链接目标和链接
  后的目录项，展示**符号链接如何指向原实体**，以及哪些条目没有树哈希、为什么。
- 旧的两支视频（`operon-studio-full-tour-4k.mp4`、`operon-install-remote-4k-guide.mp4`）
  作废，不再作为教程交付。

## 固定测试环境（录制前准备）

- Windows 本地：全新目标目录（录制前确认不存在）；安装器与 `packages/`
  同目录：`operon_library-operon-seed-0.0.0-py3-none-any.whl`、
  `python-1.0.0.opslot`。owner 账号 `admin`。
- 本地已下载实体：`D:\OperonAssets`（fetch-assets 结果）。
- srv：新建一个干净的 0.0.0 根用于本次录制（例如 `/public/home/lihj/OperonTour`）；
  不碰旧 `/public/home/lihj/Operon600`，也不复用旧 000 根的数据。旧 6.0 的
  实体资源目录作为只读链接源。
- 录屏：真实桌面捕获，保留逐帧时间戳与哈希；不用无头浏览器截图序列冒充。

## 必须拍到的步骤与通过点（按顺序）

### 0. 清场（录制起点）

镜头前确认目标目录空、无旧进程，然后开始安装。

### 1. 全新安装、首次启动、登录与外壳

- 双击 `operon-0.0.0-<build>-windows-x64-setup.exe`，选全新目录，创建 owner
  密码，完成安装；Studio 自动打开。
- 总览显示 `0.0.0` 与当前 build；安装目录有 `bin/ releases/ studio/ data/ python/`。
- 登录；中文/English 切换；跟随系统/浅色/深色三种主题。
- 最小化再还原；关闭窗口进入托盘；托盘右键完全退出；重开验证窗口大小/位置保留。

### 2. 个人资料、账户、令牌

- 个人资料改密码；退出后旧密码失败、新密码成功。
- 建 `analyst`(user)、`agent-one`(agent)，重置、禁用、启用、删除；
  `analyst` 看不到账户页，回 owner 后可见。
- 发出 MCP 令牌（只显示一次），刷新列表，吊销；吊销后状态变化、明文不再显示。

### 3. 算子库包、槽包与算子

- Libraries 页 Browse 选 seed wheel → Install → owner 密码取票据；显示
  `operon-seed 0.0.0`；Operators 页 1079 个，搜 `acf` 看参数 schema；
  Modules 页与 Canvas 侧栏（111 readers + 1079 operators）。
- Slots 页 Browse 选 `python-1.0.0.opslot` → Install → owner 密码；显示
  `python 1.0.0`, protocol 1, sdk `operator-sdk/1`。
- 先卸 library 再卸 slot，列表为空；同一路径装回，结果一致。
- 新的根目标选择：把库包、槽包各选一个可登录的远端根安装，拍出目标根切换与
  远端列表结果（同一根的管理员账号已登录）。

### 4. 计划、命令、回执、根与审计

- Plans 页上传/查看/删除 JSON 计划；Commands 页执行一个命令，结果 `ok`。
- Receipts 页刷新、打开刚生成的回执，能看到命令/状态/序号/时间。
- Root 页看根状态与审计，勾选验证后刷新，审计链验证通过。

### 5. 画布、图、胶囊（新的打包流程）

- Canvas 加 Reader 节点、带资源声明的算子节点，连线、填参数、节点 Slot 选
  `python`；搜索、缩放、适配、自动布局、撤销/重做；命名 `tour-graph`
  保存；刷新后重新打开，节点/边/参数/槽位均保留。
- Capsules 页面：选图，显示**打包选项**与**流程示意**（图→检查→匹配根→发送
  打包→胶囊）。
- 自动匹配：列出所有匹配的根（本地与可登录远端），发送打包并逐个看到成功
  结果；另有“直接指定根”打包，拍到只向所选根发送。
- 胶囊详情/pin：每一步固定 operator、library 版本、slot 协议。

### 6. 资源页（简化后）

- 资源页只保留：生成资源计划 → （生成后出现）指定根 → 部署。
- 从胶囊提取计划；再按算子库选几个算子生成合并计划；空选择触发 `invalid_plan`。
- 去掉 dry-run 与多余“模式”主界面；用普通默认行为完成部署，不拍干运行。

### 7. 实体资源如何链接（重点）

- 本地：在资源页生成计划后选本地根；Fetched dir 填 `D:\OperonAssets`；
  Max bytes `5000000000`，allow-unverified 明确勾选并读确认；部署后
  `installed 18、skipped 2 (alphafold2、colabfold_msa)`；本地索引 18 条，绝对
  不把两个大条目装进本地。
- 镜头前展示源实体目录和链接后的目录项（例如 PowerShell `Get-Item` 的
  `LinkType/Target` 或资源目录 listing），说明 `actual_mode: symlink` 与
  `link_target`/`link_targets` 指向真实已有文件。
- srv 上：先展示旧 6.0 实体资源目录与文件大小，再通过本地 Studio 的根选择
  对远端部署；`--mode link --allow-unverified` 把两项超大资源链接到已有实体；
  得到 20/20、`ready: true`、`network_downloads: 0`、`with_sha 18`；两个大 item
  `sha256` 为空必须当场说明是已接受限制；其余 18 条有树哈希。
- 确认部署只 materialise 资源，不是运行算子；运行是下一步。

### 8. 干净的远端根、登录与跨根操作

- 在录屏里展示 srv 上的干净新根安装：上传当前 build 的 linux tar、解包、
  运行 `install.sh <新根>`、bootstrap admin、确认 `operon version` 当前 build；
  root.info 的 root_id 为新根。
- 本地 Remotes 页 Add（ssh host srv、user lihj、account admin、remote root）、
  Connect、Login；列表中显示 root_id、version 与登录态。
- 在该远端根安装 library 包、slot 包；在根选择器里选它部署资源计划；
  用“直接指定根”或匹配列表对远端根打包胶囊。

### 9. 运行（新功能）

- Run 区：先展示选胶囊后“寻找最合适根”的匹配/选择依据（根可达、slot/库、
  资源就绪等），自动挑出最合适根并运行；再演示直接指定一个根运行。
- 运行成功：状态 `succeeded`，有 journal 事件、receipt、step outputs/artifacts；
  同时演示运行失败/缺资源时的提示（如时间允许，拍一次缺资产的阻断）。

### 10. 备份、卸载、重装收尾

- `root backup --verify` 到新目录，干净目录 `root restore --from ...` 后登录，
  账户/图/回执/审计还在，secrets 不恢复。
- 完全退出（托盘右键退出）；卸载；确认安装目录只剩 `data\`（无程序与 secrets）；
  同 build 重装同一路径、登录，旧账户/库/图/资产还在。
- 最后镜头关闭录屏；交付录屏、逐帧 manifest、字幕与证据索引。
