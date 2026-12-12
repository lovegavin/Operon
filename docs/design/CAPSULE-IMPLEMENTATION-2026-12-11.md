# 6.0.0 胶囊闭环实现方案（build / run / export / accept + 资产计划注入）

> 设计稿 2026-12-11；同日实现（后端）已落地，事实面见 §9。未 commit、未 push。基线 HEAD `05ede99d5`。
> 本文件 §0–§8 保留设计口径；与实现不一致处一律以 §9 为准（冻结协议 CAPSULE-MANIFEST-v1 优先于本设计稿）。
> 依据：`docs/design/E2E-ACCEPTANCE-2026-12-11.md`（§3 步 11-15、§3.1 步 24、§5 gates/退出码/证据）、`docs/design/protocols/REMOTE-CAPSULE-v1.md`、`docs/design/protocols/CAPSULE-MANIFEST-v1.md`、`docs/patches/PATCH-ASSET-PLAN-2026-12-11.md`、`operon/capsule/*`、`operon/assets/plan.py`、`operon/library_bundle.py`、`operon/cli.py`、`operon/control_api.py`。
> 不触碰：`docs/design/protocols/**`（已冻结）、`library/seed/**`、已发布 tag；本地产物只写 `D:`，禁止 `C:` 写入。

## 0. 现状与新增层

已核对事实（决定方案形状，不臆造）：

| 事实 | 位置 |
| --- | --- |
| `stage_capsule(...)` 是唯一构建函数，生产代码无调用者（仅 `tests/`） | `operon/capsule/build.py:74` |
| `verify_capsule(...)`/`verify_step(...)` 只有库函数，无 CLI/HTTP | `operon/capsule/verify.py:38`、`:81` |
| 身份只有单条 record，无父指针/链；写入即 `<root>/<id>/identity.json` | `operon/capsule/identity.py:47-58` |
| 无解压/复核函数；`verify_capsule` 只校验已存在的目录 | `operon/capsule/verify.py:44` |
| 资产计划无 `sources[]`；`origin` 块仅文档定义、代码未实现 | `operon/assets/plan.py:558-561`、补丁 §2.1/§8 |
| `operon assets` 只有 `plan` 组，其余抛 `asset_command_unavailable` | `operon/assets/plan.py:1022`（组入口）、`:1029`（未知子命令） |

结论：新增**唯一编排层** `operon/capsule/service.py`；CLI、HTTP、MCP 只做参数、权限、序列化适配，三者同源（AGENTS.md 第 3 条）。禁止在 `cli.py`/`control_api.py` 里重写校验逻辑。

## 1. 目录布局与根

```text
<local_root>/                          # --root，默认 <workspace>/data/state/capsules（不得是 C:）
  <capsule_id>/                        # sbx1_<plan_sha256>（D45 的 cap1_ 迁移不采纳：2.5 冻结协议优先）
    plan/                              # 不可变内容树；plan_sha256 覆盖此树全部常规文件
      manifest.json graph.json environment.lock.json asset-plan.json
      inputs/** operators/<pkg>/** params/<step>/**
      # 冻结布局：没有 inputs.json；输入清单由 manifest 的 steps[].inputs 逐文件记录
      # （path/sha256/size）。旧胶囊若带 inputs.json，仅作只读兼容，不再写出。
    runs/<run_id>/                     # 可变运行树
      run.json                         # {run_id,capsule_id,plan_sha256,status,steps[],receipt_ref}
      inputs/** params/**              # 从 plan 派生（符号链接或复制，见 §4）
      outputs/<NN>-<step>/{result.json,memory.json}
    control/                           # 非内容，不进 plan_sha256
      manifest.json                    # 导出/接收控制清单 schema capsule-control/1
      asset-plan.json                  # 仅 --control 注入时的副本（含 source）
      library/asset-plan.json          # 注入的库计划，origin.kind=library
      store/index.json                 # plan_id → {store_root,entries[],actual_mode[]}
      events.log                       # JSONL 控制事件（无签名，不是回执）
    identity.json                      # 最新 stage 记录（write_identity 落点）
    identity-chain.json                # stage-0/1/2 链
    .operon/{control.json,locks/**}    # 运行控制区（E2E §3.2）
<remote_root>/                         # = 远程 workspace/data/state/capsules，结构同构
```

规则：
- `plan/` 内只允许 CAPSULE-PATH-v1 合法名；`control/`、`identity*.json`、`.operon/` 在树外，任何写入都不改 `plan_sha256`。
- `identity.json` 由 `write_identity(<local_root>, identity)` 落到 `<local_root>/<id>/identity.json`（`identity.py:47-58`）。`verify_capsule` 的默认路径是 `dirname(root)/.studio/capsules/<id>/identity.json`（`verify.py:63-67`），与本布局不符 → **必须显式传 `identity_path=`**。
- `remote_root` 只出现在 stage-2 记录的 `peer{tree_fp,remote_root}` 中，不参与摘要；远程路径含空格，命令一律全引号（E2E §7.2）。
- run tree **带回执交付副本（已裁决）**：`runs/<run_id>/receipt.json`（schema `capsule-run-receipt/1`，含 `tree_sha256`）随胶囊回传，供构建方离线核对；回执链锚仍在执行方 `data/history/runs/<run_id>/`（`receipt.py:124 read_executor_receipts`），`CAPSULE-MANIFEST-v1` 2.5a 修订许可该副本。执行方 `jobs_root` 仅本地排障，不作为交付通道。

### 1.1 结果胶囊回传（2.5a，2026-12-11）

- 执行方：`remote.plan_service._capsule_archive`（`plan_service.py:496`，METHODS 于 `:56`）把 `plan/` + `runs/<run_id>/`（含 `runs/<run_id>/receipt.json`）打成 tar.gz，返回 `{archive_b64,sha256,size,capsule_id,run_id,path}`；>64 MiB 直接 `archive_too_large`（`:48` `RESULT_ARCHIVE_LIMIT`），绝不截断。`_run_capsule` 执行后导出 `exports/<capsule_id>-<run_id>.capsule`，并把 `archive_sha256/run_id/records` 写进执行方 jobs 回执。
- 回执双写：`service.write_run_receipt`（`service.py:1923`）写 `runs/<run_id>/receipt.json`（交付副本）与锚侧同名副本；锚本身由 `_append_run_event`（`:1289`）写 `history/runs/<run_id>/events.log` + `anchor.json`。`run()` 终态也会写交付副本（`:2528`、`:2544`），所以每次运行都随胶囊带回执。
- 构建方：`RemoteOps.fetch_capsule`（`remote_ops.py:498`）拉取后写到 `<data_dir>/returns/<capsule_id>/`，再 `import_archive(trust="returned", expected_plan_sha256=..., expected_run_id=..., require_runs=True)`；`submit_capsule`（`:308`）默认 `fetch=True`，CLI `operon remote submit --fetch/--no-fetch --download-dir`，`operon remote capsule-fetch <capsule_id> [--run-id]` 只取回不重跑（HTTP `POST /api/v1/remote/capsules/{capsule_id}/fetch`，`src/web/remote_capsule_api.py:141`）。
- 校验 fail closed：`_verify_returned_runs`（`service.py:719`）重算 run 树 `tree_sha256` 与输出摘要，plan 不符或 run 树缺失/篡改 → `capsule_return_invalid`；`import_archive`（`:2072`）在已入库 capsule 上把 `trust` 升级为 `returned` 并追加 runs。
- 单向：执行方零出站（无回调/轮询/webhook/反向 SSH）；`tests/test_capsule_return.py::test_return_leg_opens_no_outbound_connection` 用 socket spy 断言零连接。

## 2. 命令面：CLI / HTTP / MCP 同源签名

（下方为设计稿命令面；实际落地的路由/命令见 §9，两者有意不同：实现按 REST 资源 + v1 冻结布局收敛。）

全部处理器只调 `operon/capsule/service.py` 的 6 个函数：`build_capsule`、`run_capsule`、`export_capsule`、`accept_capsule`、`inject_plan`、`verify_capsule_record`。

| 命令 | CLI（`operon/cli.py` 新 `capsule` 组） | HTTP（`control_api.py` 新路由） | MCP（`@server.tool()`） |
| --- | --- | --- | --- |
| build | `capsule build --request <req.json> --root <local_root> [--json]` | `POST /api/v1/capsules` | `operon_capsule_build` |
| run | `capsule run <id> (--step <n> \| --all) --root --exec-tree <dir> [--remote <key>]` | `POST /api/v1/capsules/{id}/runs` | `operon_capsule_run` |
| export | `capsule export <id> --root --out <dir\|file> [--remote <key>]` | `POST /api/v1/capsules/{id}/exports` | `operon_capsule_export` |
| accept | `capsule accept <archive> --root [--remote <key>]` | `POST /api/v1/capsules/accept` | `operon_capsule_accept` |
| inject-plan | `capsule inject-plan <id> --root [--content] [--library-root --library-version]` | `POST /api/v1/capsules/{id}/plan` | `operon_capsule_inject_plan` |
| verify | `capsule verify <id> --root [--chain] [--expected <sha256>]` | `GET /api/v1/capsules/{id}` | `operon_capsule_verify` |

- 注册方式照抄现有：`commands.add_parser("assets")` 于 `cli.py:363`、dispatch `if args.command == "assets"` 于 `cli.py:506-508`；HTTP 照 `POST /api/v1/libraries/install`（`control_api.py:335-344`，首行 `authorize(request,'plugins')`，异常转 `CommandError(code,msg)`）；MCP 照 `operon_guide`/`operon_sessions`（`mcp_server.py:96-110`，docstring 即说明，函数体调 `client.*`）。
- 请求体（HTTP/MCP 同构）：`build` 接 `CapsuleBuildRequest{graph,steps,operators,params,inputs,environment_lock,slots,sdk_sha256,created_by,created_at?,asset_plan_version?}`；`run` 接 `{steps?:[int],mode:"all"|"step"}`；`accept` 接 `{archive,expected_plan_sha256?,remote_profile?}`；`inject-plan` 接 `{mode:"control"|"content",library_version?}`。
- 退出码（沿用 E2E §5.2 并由 service 统一映射）：`0` 成功；`1` 失败/校验不符；`2` 参数错误或对象不存在（同 `tree_cli.py` 的 `TreeRegistryError → 2`）；`3` 未就绪（`needs_slot`/`needs_assets`，同 `assets plan prepare` 的 `SystemExit(3)`）；`4` 无入口（仅 24 步 harness 记录用）；`5` 证据不完整（仅 harness）；`6` 传输/网络不可达（允许重试一次）。
- 错误码：复用 `errors.py` 的 `capsule_path_rejected`、`capsule_identity_mismatch`、`capsule_content_violation`、`capsule_manifest_invalid`、`manifest_duplicate_key`、`needs_slot`；新增 `capsule_not_found`、`capsule_build_request_invalid`、`capsule_run_failed`、`capsule_export_failed`、`capsule_accept_archive_invalid`、`capsule_stage_invalid`、`asset_plan_inject_failed`（全部 `CapsuleError`）。`needs_assets` 目前只在协议/计划代码里出现，不在 `errors.py`（`plan.py` 用它做状态字符串）→ 新增常量，**待确认**是否复用同一 token。

## 3. 身份链（stage-0/1/2）

链条目：`{stage, role, parent_sha256, capsule_id, plan_sha256, content_sha256, archive_sha256, size, created_at, created_by, peer{tree_fp,remote_root}, record_sha256}`；`record_sha256 = sha256(canonical_bytes(条目去掉 record_sha256))`，复用 `operon.assets.canonical.canonical_bytes`（`identity.py:49` 已如此）。
- stage-0：`build` 封存时写，`role="built"`、`parent_sha256=null`、`trust="built-local"`（合法值见 `identity.py:10`）。
- stage-1：`inject-plan --content` 或挂到库/树时写，`role="library"|"injected"`、`parent_sha256=stage0.record_sha256`，内容重算 → 新 `capsule_id`（旧 id 只读保留）。
- stage-2：`accept` 跨设备接收后写，`role="peer"`、`parent_sha256=stage1.record_sha256`、`trust="imported"`；`export` 后回传则 `trust="returned"`（`verify_capsule` 对 returned 用 `capsule_content_violation`，`verify.py:51-53`）。
- 文件：`<local_root>/<id>/identity-chain.json`，`{schema:"capsule-identity-chain/1",capsule_id,entries[]}`；`identity.json` 仍是当前 stage 的单条记录，**不新增字段**（避免与冻结 schema 冲突）。
- 校验入口：`operon capsule verify <id> --root <local_root> --chain` → `verify_capsule(plan_root, expected_plan_sha256=identity.plan_sha256, identity_path=<id>/identity.json)` 后追加三条断言：stage 严格 +1、`parent_sha256` 等于前条 `record_sha256`、每条 `plan_sha256/content_sha256` 等于重算值。
- **待确认**：`CAPSULE-MANIFEST-v1 §3` 只定义单条 identity record，链是 6.0.0 新增 sidecar，需 owner sign-off 才能在 E2E 中当判据。

## 4. 复核与解压

仓库**没有** `verify_capsule_extract`（`verify.py` 仅 `verify_capsule`/`verify_step`）。本方案新增 `operon/capsule/extract.py::verify_capsule_extract(archive, dest, *, expected_plan_sha256=None, expected_archive_sha256=None, limits=None)`，“复用”指复用其判定与路径规则，不是复用已有 API。

流程（fail closed）：
1. `tmp = dest + ".tmp-" + pid`（同盘）；`archive_sha256` 先算并比对（`REMOTE-CAPSULE-v1` §2 表：tar.gz 字节）。
2. `tarfile` 逐 member：`paths.validate_relative`（`paths.py:56`）+ `paths.reject_link`（`:80`）+ `paths.check_collisions`（`:70`）；拒绝绝对路径、盘符、`..`、UNC、硬链接/符号链接、设备文件；限制 entries ≤ 100000、解压后 ≤ 8 GiB、单 member ≤ 1 GiB、member 名 ≤ 240。
3. 解到 `tmp/plan`，`check_plan_encoding` 已由 `verify_capsule` 覆盖（`encoding.py:35`）。
4. `verify_capsule(tmp/plan, expected_plan_sha256=..., identity_path=...)`（`verify.py:38`）。
5. `os.replace(tmp, dest)` 原子提交；跨盘先 copy 到同盘临时名再 rename。
6. 写 `dest/control/manifest.json`（`archive_sha256/size/entries/plan_sha256/asset_plan_id/producer`）。
失败删 `tmp`，`dest` 保持不存在。

Windows 前缀：`\\?\` **只**用于本地绝对路径，且必须在 `validate_relative` 通过之后拼接（否则绕过 Win32 规范化）；`\\?\` 严禁进入 manifest、相对路径、tar member 名；UNC（`\\server\share`、`\\?\UNC\`）一律拒绝。Windows 无 `O_NOFOLLOW`，`reject_link` 的 lstat 检查存在 TOCTOU 残余风险 → **待确认**（复用 `operon/execution/windows_paths.py` 无解压级原语）。

## 5. 资产计划注入

派生：`operon/capsule/asset_plan.py::plan_for_capsule(capsule_root, *, library_version=None)` → `build_plan_from_capsule(manifest, asset_manifest, platform)`（`plan.py:188-208`）→ 注入 `origin{kind:"capsule",name,published_at,publisher}` → `finalize_plan(plan)`（`plan.py:165-171`，`plan_id` 内容寻址，稳定）。

- 时机与顺序：`build` 是唯一封存点（`stage_capsule`，`build.py:74`）；若 `plan/asset-plan.json` 缺失或 `schema` 版本旧，先写 `plan/asset-plan.json`，**再** `plan_digest` → `capsule_id` → `identity`。顺序错了 `plan_sha256` 必变。
- 自指禁止：内容内 `asset-plan.json` **不写** `source.plan_sha256`（它会进入自己的摘要），绑定改由 `identity.asset_plan_id/asset_plan_sha256` 承担。这是对补丁 §2.1 `source.plan_sha256` 的偏离，**待确认**（`build_plan_from_capsule` 从 `capsule_manifest.get("plan_sha256")` 取值，而 `verify.py` 把该键列为 manifest 禁止键 → 现状恒为 `None`）。
- 已封存旧胶囊：`inject-plan --control`（默认）只写 `control/asset-plan.json` + `control/store/index.json`，内容与 `capsule_id` 不变；`inject-plan --content --confirm-reid` 重写内容 → 新 digest → 新 `capsule_id`，stage-1 记 `role="injected"`，旧 id 只读。
- `accept`：按 `REMOTE-CAPSULE-v1.md:99` 校验解压后 `plan_sha256` 等于发送方声明，`archive_sha256` 等于 `:20` 清单值；缺 `asset-plan.json` 时**只**在 `control/asset-plan.json` 派生并写 store 索引，绝不重封内容（重封会破坏 `:99` 的摘要相等）。stage-2 记 `peer.sender_plan_sha256` 与本地 `plan_sha256`（两者必须相等），并记 `:104-106` 回传摘要的核对结果。
- `plan_sha256` 写点：`identity.json`（已有）+ `control/manifest.json` 的 `{plan_sha256,asset_plan_id,asset_plan_sha256,sender_plan_sha256?}`；**不写** `manifest.json`（`_FORBIDDEN_MANIFEST_KEYS`，`verify.py:46-49`）。
- 库计划注入：`library install` 成功后 service 回调 `inject_library_plan(local_root, library_root, version)` → 写 `<control>/library/asset-plan.json`（`origin{kind:"library",library_version}`）+ store 索引；不改胶囊内容。入口 `capsule inject-plan --library-root --library-version`。安装入口无 post-install hook（`operon/library_install.py:1034 install_library`、`operon/library_bundle.py:171 install_bundle`、`:252 install_source`），由调用方在安装返回后调本函数，不改其签名。
- 注入幂等：同一输入两次派生必须得同一 `plan_id`（`finalize_plan` 去 `plan_id/created_at` 后哈希）；`created_at` 由 `--created-at` 固定，否则测试不可重复。

## 6. 24 步可执行化

证据根可配：`--evidence-root`，默认 `<workspace>/artifacts/e2e/`，每步一目录 `<NN>-<slug>/{cmd.txt,stdout.txt,stderr.txt,result.json,artifacts/}`；`result.json` 字段按 E2E §5.3（`step/action/host/cmd/rc/started_at/ended_at/stdout_tail/stderr_tail/artifacts[]/gate/verdict/auditor/notes`）。验收跑时把根传成 `D:/OperonAssetCheck/e2e-chain`（两套根同构，只换前缀）。

直接复用现有入口的 12 步（只补 harness 包装与证据，不改行为）：1/2/3/4/6/7/12/13/14/16/17/18，命令与判据照 E2E §3，不新增语义。

12 个无入口步的最小可实现范围（`capsule` 组之外的新增面标 `*`）：

| 步 | 最小范围 | 调用 | 关键断言 |
| --- | --- | --- | --- |
| 5 | 本地按计划落资产，只从 store 取，不走网络 | `*assets plan materialize <plan_id> --store <s> --dest <d>`（复用 `assets/materialize.py:198` 的 link/copy，`actual_mode` 落 store 索引） | `plan_ready` 且 `network_downloads=0`、`samefile` 为真；否则 rc=1 |
| 8 | 远程多树并存 | `*servers install-tree <key> --tree <fp>` → `POST /remote/{key}/trees` | `<remote_root>/trees/<fp>/` 存在且 `installation.json` 未被改写 |
| 9 | 远程删树 | `*servers remove-tree <key> --tree <fp>` → `DELETE /remote/{key}/trees/{fp}` | 目录消失、远程 trees 索引 −1；未知 fp → 404 |
| 10 | 远端发布资产计划 | `*assets plan publish <f> --store <s> --profile <key>`（新增远程 store 路由 `/remote/{key}/assets/plans`） | 远程 `plan_id` 可 list；`source.capsule_sha256` 不变 |
| 11 | 远端按计划落资产 | `*assets plan materialize <plan_id> --profile <key>` | 远程 `plan_ready`、`network_downloads=0` |
| 15 | 创建胶囊 | `capsule build --request <req.json>`（§2） | `capsule verify` rc=0、`plan_sha256` 与 identity 相等、无手写 manifest |
| 19 | 实际补齐缺口 | `*assets plan prepare <plan_id> --apply --store <s>`（只从 store/local 源补，禁隐式下载） | `plan_missing` 清空、每个落点记 `actual_mode`；不得用 `environment install` 冒充 |
| 20 | 本地本树运行胶囊 | `capsule run <id> --all --exec-tree <tree>` | 每步 `result.json` 存在、回执验签通过、`plan_sha256` 与构建一致 |
| 21 | 读取本地胶囊内容 | `capsule show <id> --root <local_root> --json`（`*` 新增只读命令，走 `verify_capsule_record`） | 输出 manifest+step 列表+摘要；与 `verify` 结果逐字段一致 |
| 22 | 远程 pool 运行胶囊 | `capsule export <id> --remote <key>` + `capsule run <id> --remote <key>`（内部转 `pool submit`，`export` 负责推送） | 远程 `run_id`/回执可读、`trust="returned"`、摘要一致；pool 未起 → rc=6 |
| 23 | 读取远程胶囊内容 | `capsule show <id> --remote <key>`（同 21 的只读命令）→ `GET /remote/{key}/capsules/{id}` | 远程返回的 `plan_sha256` 与本地记录相等；不读回执接口冒充 |
| 24 | 零下载复跑 | `capsule build → assets plan materialize → capsule run`，store/local 源全 link | `network_downloads=0`、`actual_mode∈{link,hardlink}`、`samefile` 真、回执 `plan_sha256` 一致 |

证据（每步一目录，根下即 slug）：`05-local-asset-materialize`、`08-remote-multi-tree`、`09-remote-remove-tree`、`10-remote-plan-publish`、`11-remote-asset-materialize`、`15-capsule-build`、`19-asset-fill`、`20-capsule-run-local`、`21-capsule-read-local`、`22-capsule-run-remote`、`23-capsule-read-remote`、`24-zero-download-rerun`；12 个已有入口步的同名 slug 由 harness 按步名生成（第 24 步已由 E2E §5.3 定为 `24-zero-download-rerun`）。HTTP 等价：建胶囊 `POST /api/v1/capsules`、运行 `/capsules/{id}/run`、导出 `/capsules/{id}/exports`、接收 `/capsules/accept`、注入 `/capsules/{id}/plan`、读取 `GET /api/v1/capsules/{id}`；远程面 `POST|DELETE /remote/{key}/trees`、`/remote/{key}/assets/plans`、`GET /remote/{key}/capsules/{id}`。

Gates 不变：G0 全链前置（HEAD/无改动/无 `C:`）；G2 步 5、G7 步 24 在入口落地前仍只能 `blocked`；步 22 的 pool 分支单独 PASS/FAIL（E2E §5.1）。

## 7. 测试清单

| 测试 | 断言 | 文件 |
| --- | --- | --- |
| build 幂等 | 同 `CapsuleBuildRequest`（含固定 `created_at`）两次 → 同 `plan_sha256`、同 `capsule_id`、`manifest_sha256` 相同；树字节 diff 为空 | `tests/test_capsule_service.py` |
| export↔accept 全等 | 归档内 `plan/**` 与 accept 后 `plan/**` 逐文件 sha256 相同；`plan_sha256`、`manifest_sha256` 相同；`archive_sha256` 可复算 | `tests/test_capsule_transfer.py` |
| 注入稳定 | 两次 `inject-plan --control` 同 `plan_id`；旧 schema 触发重注入；重建后 stage-1 链 parent 正确 | `tests/test_capsule_asset_plan.py` |
| 零下载复跑 | 预置 store 后 `network_downloads==0`；`links[].samefile` 全真；回退 `copy` 必须被记录 | `tests/test_capsule_zero_download.py` |
| 跨设备假推送 | 两个临时 `local_root`（模拟本地/远程，rsync 到 tmp）→ stage-2、`peer.remote_root` 正确、`trust="imported"` | `tests/test_capsule_peer.py` |
| 篡改检测 | 改一字节 → built-local 得 `capsule_identity_mismatch`、returned 得 `capsule_content_violation`（`verify.py:51-53`）；改归档 → `archive_sha256` 不符 | `tests/test_capsule_transfer.py` |
| Windows 链接/前缀 | 无符号链接权限时回退 hardlink 并记 `actual_mode`；>240 字符路径用 `\\?\` 成功；junction/`..`/UNC 被拒 | `tests/test_capsule_windows_paths.py` |

## 8. 分阶段实施

W3a 基础命令（先能 build/verify/export/accept，run 只跑单步）：
- 改：`operon/capsule/service.py`（新）、`operon/capsule/extract.py`（新）、`operon/cli.py`（+`capsule` parser/dispatch，参照 `:363`/`:506-508`）、`operon/control_api.py`（+5 路由，参照 `:335-344`）、`operon/mcp_server.py`（+6 tool，参照 `:96-110`）。
- 验证：`operon capsule build --request req.json --root D:/OperonAssetCheck/capsules` → `operon capsule verify <id> --root ...` → `operon capsule export ... --out D:/x` → `operon capsule accept D:/x/<f>.tar.gz --root D:/y` → 比对 `plan_sha256`。

W3b 注入与身份（`asset-plan.json` 进内容树 + 链 + 库计划）：
- 改：`operon/capsule/asset_plan.py`（新）、`operon/capsule/identity_chain.py`（新）、`service.py`（build/accept 前注入、链写入、`--content` re-id）、在 `operon/library_install.py:1034`（install_library）与 `operon/library_bundle.py:171`（install_bundle）的调用方包装注入，不改两处签名。
- 验证：`operon capsule inject-plan <id> --root ...` 两次 `plan_id` 相同；`verify --chain` 三条断言通过；`accept` 后 `control/manifest.json` 的 `plan_sha256/asset_plan_id` 与 identity 一致。

W3c 24 步 harness：
- 改：`tools/e2e_capsule.py`（新，逐步执行 + 证据写盘 + rc 映射，只读仓库）、`tests/test_e2e_capsule_harness.py`（新）、`docs/design/E2E-ACCEPTANCE` 不改（harness 适配其字段）。
- 验证：`python tools/e2e_capsule.py --evidence-root D:/OperonAssetCheck/e2e-chain --only 14,15,16,20,24`；无入口步必须落 `verdict="not_implemented"` 且 rc=4，不得静默 PASS。

每阶段收尾固定检查：`git status --porcelain` 仅 `docs/`（本轮只新增本文件）；`grep -R "C:\\\\" artifacts/e2e` 为空；`pytest tests/test_capsule_*.py` 全绿；不改 `docs/design/protocols/**`、不改 `library/seed/**`。


## 9. 实施状态（2026-12-11，事实）

> 本节只写已验证事实。没有 UI 交付：`frontend/src` 一行未改，不得据此声称界面完成。

### 9.1 后端落点

| 层 | 文件 |
| --- | --- |
| 编排（唯一） | `operon/capsule/service.py` — `CapsuleService`：build/inspect/list/remove/export/import/repack/accept/reject/run/asset_plan/open；HTTP 层另提供 identity（identity.json）与 library（`library_check_for`），无 history 命令 |
| 构建/校验原语 | `operon/capsule/build.py`、`verify.py`、`identity.py`、`digest.py`、`paths.py`、`inputs.py`、`receipt.py`（均为既有库函数，service 只调用） |
| CLI | `operon/capsule/cli.py`（顶层 `operon capsule …`，`args.func` 直连 service） |
| HTTP | `src/web/capsule_api.py`（`mount_capsules`）、`src/web/remote_capsule_api.py`（`mount_remote_capsules`）；挂载点 `operon/headless.py:46-49`、`src/web/api.py:84-87` |
| MCP | 动作目录 `operon/action_registry.py` 的 `capsule.*`/`remote.*` 条目，由 `operon/action_mcp.py` 自动生成工具（无手写 MCP 函数） |
| 远端 | `operon/remote_ops.py` — `RemoteOps`（连接/安装根/计划上传/远端校验/环境/胶囊提交/回执/重连）、`LocalGatewayTransport`（进程内网关桩） |

### 9.2 实际命令面（三层同源，全部只调 `CapsuleService`；2026-12-11 实测）

| 动作 | CLI | HTTP | MCP 工具 |
| --- | --- | --- | --- |
| build | `operon capsule build <源目录> [--overlay D] [--created-by S] [--keep-results] [--store D]` | `POST /api/v1/capsules` | `capsule_build` |
| list | `operon capsule list [--store D]` | `GET /api/v1/capsules` | `capsule_list` |
| show / inspect | `operon capsule show <id> [--store]` | `GET /api/v1/capsules/{id}` | `capsule_inspect` |
| open（只读） | `operon capsule open <id> [--store]` | `GET /api/v1/capsules/{id}/open` | — |
| asset-plan | `operon capsule asset-plan <id> [--store]` | `GET /api/v1/capsules/{id}/asset-plan` | `capsule_asset_plan` |
| identity | — | `GET /api/v1/capsules/{id}/identity` | `capsule_identity` |
| library check | — | `GET /api/v1/capsules/{id}/library` | `capsule_library_check` |
| export | `operon capsule export <id> [--output F] [--store]` | `POST /api/v1/capsules/{id}/export`（body `{"destination"?}`），`GET /api/v1/capsules/{id}/archive` 下载 zip | `capsule_export` |
| import | `operon capsule import <archive> [--source-name S] [--store]` | `POST /api/v1/capsules/import` | `capsule_import` |
| repack | `operon capsule repack <id> [--keep-results] [--overlay] [--store]` | `POST /api/v1/capsules/{id}/repack` | `capsule_repack` |
| accept | `operon capsule accept <id> [--note S] [--store]` | `POST /api/v1/capsules/{id}/accept` | `capsule_accept` |
| reject | `operon capsule reject <id> [--reason S] [--note S] [--store]` | `POST /api/v1/capsules/{id}/reject` | `capsule_reject` |
| remove | `operon capsule remove <id> [--store]` | `DELETE /api/v1/capsules/{id}` | `capsule_remove` |
| run | `operon capsule run <id> [--execute] [--remote] [--connection K] [--run-id ID] [--plan F] [--store]` | `POST /api/v1/capsules/{id}/run`（body `{"execute"?, "run_id"?, "requested_by"?, "mode"?, "connection"?, "plan_id"?, "wait"?}`；`mode=remote` 时走远端） | `capsule_run` |

远端面（`src/web/remote_capsule_api.py`；body 至少含 `peer` 连接描述，权限/冲突统一
`403 remote_forbidden` / `409 remote_conflict`）：

| 动作 | HTTP | MCP 工具 |
| --- | --- | --- |
| 列连接 / 连接 / 测试 / 列安装根 / 重连 | `GET /api/v1/connections`；`POST /api/v1/connections/{key}/connect`、`/test`、`/reconnect`；`GET /api/v1/connections/{key}/roots` | `remote_connection_list/connect/test/reconnect/roots` |
| 上传资产计划（仅 JSON+哈希） | `POST /api/v1/remote/plans` | `remote_plan_upload` |
| 计划状态 / 远端下载 / 校验 / 环境 | `GET /api/v1/remote/plans/{plan_id}`；`POST /api/v1/remote/plans/{plan_id}/download`、`/check`；`GET /api/v1/remote/plans/{plan_id}/environment` | `remote_plan_status/download/check/environment` |
| 提交胶囊 / 状态 / 回执 | `POST /api/v1/remote/capsules`；`GET /api/v1/remote/capsules/{job_id}`、`/{job_id}/receipt` | `remote_capsule_submit/status/receipt` |

无远端文件浏览接口（文件浏览一律本地）：这是产品约束，不是缺口。

### 9.3 远端提交流程（`RemoteOps.submit_capsule`，计划注入口径）

1. `POST /api/v1/remote/plans`（`remote_plan_upload`）：只传计划 JSON 与 `sha256`，**不传资产文件**。
2. 远端按计划下载：`LocalGatewayTransport.download_assets` 在远端侧执行；UI/客户端只读回执 `state` 与 `remaining`，不参与下载。
3. `POST /remote/plans/check`：仅用计划查询远端资产是否在位、校验 `sha256`、给 `environment` 缺口；缺失资产 → `409 remote_conflict`（detail 含 `needs_assets`）。
4. `submit`：先把胶囊目录打成确定性 zip（`export` 同规则）→ 上传 → 远端 `import`（校验 manifest/身份/布局/路径穿越）→ `accept`（stage-1 来源记录）→ `run` → 回执回传（客户端拿到 `run_id/status/receipt`）。
5. 断线重连：`RemoteOps.reconnect(peer)`；权限/冲突分别映射 `remote_forbidden` / `remote_conflict`，其余 `remote_error`。

### 9.4 与冻结协议的对齐（需协议修订的两处已按新口径实现，待协议侧确认）

- **布局**：plan tree 不再写 `inputs.json`；输入清单进 manifest `steps[].inputs`（`path/sha256/size`）。旧胶囊读到 `inputs.json` 时只读兼容转换（`legacy_inputs`/`run_inputs`）。→ 需在 CAPSULE-MANIFEST-v1 明确“legacy index 只读兼容”。
- **回执**：`operon/capsule/receipt.py` 由 per-origin 链改为单链 ledger（`seq` 单调、行内含 `capsule_id`），新增 `run_started` 写者与 `withdrawn`（`target_seq`+`reason`）事件；`failed`/`cancelled` 并存。reducer 忽略未知事件、导出器原样保留。→ 属 v1 加法扩展，需协议登记。

### 9.5 验证

- `python -m pytest tests/test_capsule*.py tests/test_receipt*.py tests/test_remote_ops.py -q`：59 passed，1 failed，1 skipped（`tests/test_capsule_paths.py::test_case_insensitive_collision_is_rejected`，Windows 大小写不敏感 tmp 的既有环境限制，早于本次改动）。
- 定向：`tests/test_capsule_service.py` 9 passed（build→inspect→export→import→accept→run 全等、篡改 manifest、路径穿越、绑定 fail-closed、重名输入显式报错、legacy 兼容、run 回执单链且 plan tree 不变）；`tests/test_capsule_receipt.py` 4 passed；`tests/test_remote_ops.py` 8 passed + 1 skipped（无真远端，skip 原因写在 skip reason）。
- HTTP 冒烟（headless）：`GET /api/v1/capsules` 403（未授权时桥接 capability 拒绝，路由已挂）；`POST /api/v1/capsules {}` → 422 `capsule_build_request_invalid`；`POST /api/v1/remote/plans {}` → 422 `remote_plan_invalid`。
