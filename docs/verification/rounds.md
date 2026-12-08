# Operon 5.12.78 验证轮次账本（2026-12-08）

本文件只记录**有落盘证据**的轮次。证据目录：`D:/OperonBuild/evidence-2642/`（Windows 宿主）。
任何条目若没有对应的 JSON/日志/zip sha，不得写进这里。

## 固定口径

- 应用：5.12.78（载荷内 `build` = payload zip 的 sha256 前 12 位）。
- 算子库：`main` v2.6.24，LF 构建、连续两次 sha 一致：
  `c3545862472138eca7c55c859880d22718bc67b1e2ebd0400fbe33949beb8a03`（7,360,260 B，bundle_format=1）。
- 测试只走平台 HTTP API（`/health`、`/api/*`），S6 例外：显式声明的 stdio MCP 客户端。
- 每轮隔离：独立安装目录 + 独立 HOME（pip 缓存/资源根/环境全部在轮次目录内）+ 独立端口。

## Round 5 — 本地 r8（已存活证据轮）

- 载荷 `19fdcd04f75bdc08b85a675d91da780b5c0b432facdabfe9d726223964b240f6`，
  安装器 `96ae59e6db16405b87dd92df22ce30431cc146076a5ff7b6044a50f3e0b6df3d`。
- clean-r8/profile `67d921e9…`/端口 53969；bootstrap 库 sha `c3545862…`。
- 合并证据 `e2e-r8-full.json`：38 项 36 过；仅 S1 首启断言在“已用实例”上假红
  （0 jobs / 全 missing 只在首启成立），分步证据齐全。
- 分步：S1 7/7、S2 7/7（idempotent）、S3 2/2、S4 7/7、S5 6/6、S6 147 tools、S7 3/3、S8 4/4。

## Round 6 — 远端 srv-171-r8（冻结，只记录）

- profile `f6e7671a82d6478c8fbf4c273fc46b62`，managed_root `/public/home/lihj/Operon/r8-remote`。
- `POST /install {"force":true}` 完成；build 对账 local==remote（application sha 3b15c8a7…、
  library revision e4048fbf…、catalog 3bf76397…、1079 算子、`matches: true`）。
- 远端环境 daemon 存在静默失败（prepare 返回 job 后 30–60 s 消失、日志为空），未修。
- 状态：**冻结**。按用户要求（2026-12-08 13:0x）远端一律不再操作；同源计划见
  `remote-plan-same-source.md`。

## Round 7 — 本地 r9（作废为验收轮，仅作回归证据）

- 载荷 `19fdcd04f75b`（与 r8 同，单树问题未修）；clean-r9/profile `8eacc72f…`/端口 53970。
- 通过：S1 fresh 7/7、S2+S3 9/9、S5 6/6、S6 147 tools、S8 5/5。
- 作废原因（guard 裁定）：版本目录被打补丁（`_install_torch` wheelhouse、CUDA_INDEX_CATALOG
  `local-r9`、`library/environments.json` core 改 `torch_cpu:false`+`torch==2.15.0`），
  且载荷内 `src/web/*` 有两份不一致副本。

## Round 8 — 本地 r10（当前轮，进行中）

- 单树载荷 `e5972f23f09b1169ccdf7b85a3b65188be415bcfffc9ff4cc35efe8104f443e6`
  （25,138 files）；installer `337f2a4b52ae27da26a1bd8b6d28a0ba1387da1190dbb420e3a2d25c94464279`。
- 包内校验：`src/web/resource_api.py`、`src/web/environment_api.py`、`operon/environment_install.py`
  各 2 份且 sha 相同（嵌套旧副本已清除）。
- clean-r10/profile `9dae710282de4a8397abcf17d8a3e0ed`/端口 53971；bootstrap 库 `main-v2.6.24` sha
  `c3545862…`，1079 算子 / 111 readers / 1190 descriptors。
- 首跑 `e2e-r10-S123568.json`：26/27（S1“install workspace”为 e2e harness 路径写法 bug，已修）。
- S1 重跑（warm）`e2e-r10-S1-warm.json`：7/7 PASS。
- 环境：core 安装中（conda 阶段完成、pip torch CPU wheel 下载中）；其余 9 个 supported 排队；
  9 个 linux-only 环境为 `unsupported`（平台限制）。
- 待办：core ready → 其余环境 → S4（含“ready 再 prepare 必须 skipped”断言）→ S7 →
  `restart_resume` 存活检查 → 四份交接文档。

## Round 9 — 本地 r13（环境轮次作废）

- 单树载荷 `0f7e042e1e406c975e4ac0e22bc8b7b1b3bea40660c474979db027c40ee622cf`
  （25,443 files）；installer `0b09e244cc98678e34997725551f6899729972020dccc2b26becb7f8275d83c3`。
- clean-r13/profile `b5b11c485c15400e85dcb5981efdef92`/端口 53974；`/health` build `0f7e042e1e40`。
- `e2e-r13-S12368.json`：S1/S2/S3/S6/S8 **22/22 PASS**。
- 11 个 supported 环境排队；core 卡在 pip：pinned 分支 `--no-index` 同时挡住 torch 的传递依赖
  （filelock 等），pip 对 torch 逐版本回溯重下（本地实测 20 个轮子、约 3.9 GB）后 `ResolutionImpossible`。
  根因与修复记录见 `docs/coverage/e2e-blockers.md`；guard 已复审通过 FIX-091D。
- 结论：环境未终态，整轮作废，等待 r14。

## Round 10 — 本地 r14（当前轮）

- 单树载荷 `9f68f113d36d5fb2f4968f3642e1078cf13d300ee6a94044ab4de230c9268d57`
  （332,637,807 B，25,443 files，含 `--no-deps`/两阶段安装）；installer
  `4c44bd73deff5de60f1c76962838a8b6135aa6fd7008d3c7b3ead883c2a34e1c`。
- clean-r14/profile `9de11480e9aa405ab20b82bc06ddfac1`/端口 53975；`/health` build `9f68f113d36d`；
  bootstrap 库 `main-v2.6.24` sha `c3545862…`，1079 算子 / 111 readers / 1190 descriptors。
- `e2e-r14-S12368.json`：S1/S2/S3/S6/S8 **21/21 PASS**（首跑 19/21 为 e2e 参数缺 `--install-root`，
  修正后全绿，非产品缺陷）。
- 环境：11 个 supported 已排队，core 安装中（两阶段：torch 只从 pin 的平铺目录 `--no-deps` 安装，
  依赖从默认 pip 索引解析）；core ready 后记录 `pip show torch` 版本并立即做 S4。
- 待办：环境终态 → S4（含 prepare skipped/started_at 断言）→ restart_resume → S7/S5 →
  同 payload 远端复验 → 四份交接文档。

## 证据索引

| 文件 | 内容 |
| --- | --- |
| `e2e-r8-full.json` | r8 合并 38 项 |
| `e2e-r8-S{1,2,3,4,5,6,7,8}.json` | r8 分步 |
| `e2e-r9-*.json` | r9 回归证据（S1 fresh、S2+S3、S5、S8） |
| `e2e-r10-S123568.json` | r10 首跑（26/27） |
| `e2e-r10-S1-warm.json` | r10 S1 warm 7/7 |
| `light-test.json` | 大资源轻下载测试（alphafold2 / colabfold_msa） |
| `rounds-2026-12-07.json` | 早轮观察（历史） |

## 未决/已知限制

1. 9 个 unsupported（`platforms` 不含 win32）：alphafold2/antismash/colabfold/dssp/genomics/hic/hmmer/rna/vina310；
   esmfold/openfold/rfdiffusion 属 supported，未 ready 是 CUDA/pip 依赖问题，不是平台不支持。
2. 网络抖动（Cloudflare/pypi 镜像段）是常态；只等待与重试，不改产品语义。
3. 远端环境 daemon 静默失败（`operon/remote/server.py` worker 吞异常、`mark_failed` 再抛）为已知缺陷，
   已留证据，未修，远端冻结。

### r14 — `--no-deps` + 两阶段依赖（FIX-091D），本地范围绿（2026-12-08）

- payload `9f68f113d36d5fb2f4968f3642e1078cf13d300ee6a94044ab4de230c9268d57`，installer
  `4c44bd73deff5de60f1c76962838a8b6135aa6fd7008d3c7b3ead883c2a34e1c`；clean-r14
  profile `9de11480e9aa405ab20b82bc06ddfac1`，端口 53975。
- fresh e2e（S1/S2/S3/S6/S8，`S1.jobs == 0`）21/21；环境安装：core ready 5087 MB；`S4.torch_version`
  记录为 `2.15.0+cpu`（pin 目录当日最新；core/colabfold 未声明 `torch_version`，镜像更新后该值会变，
  不用于断言），`numpy 2.4.6`。**该值来自当轮解释器探测；e2e 已改为 API-only（不再执行解释器），
  后续轮次以 `/api/environments/{name}/log` 中 `Successfully installed torch-…` 为准，采集不到则记未验证。**
- core-ready 实例上 S4/S5/S7 16/16：supported 11 / unsupported 9（平台终态，`platforms` 不含 win32：
  alphafold2/antismash/colabfold/dssp/genomics/hic/hmmer/rna/vina310），其中仅 core ready；其余 10 个
  supported 仍待资源与依赖（esmfold/openfold/rfdiffusion 等属 supported，因 CUDA/pip 依赖未 ready，
  不是平台不支持）。`prepare` 对 ready 环境 `skipped: true` 且 `started_at` 不变。
- 资源 20 条：16 missing、3 partial（colabfold/prodigal/ccd，均有命名缺口）、1 unsupported（vina）；
  S5 只断言“有缺口的 partial 上报具体缺口”，不要求全部资源就绪。
- S7 真实作业产物完整、console_stats 与 numpy 重算一致（1440 点 min/max/mean/std 相同）。
- 同一安装 warm 全跑 38/38（`D:/OperonBuild/evidence-2642/e2e-r14-full.json`，改 e2e 前口径；S4 去掉解释器
  探测后为 37 项，待重跑）；重启前/后状态快照由纯 API 的 `restart_resume.py` 采集，重启本身是
  `bootstrap-r14.ps1` 的显式步骤（只停 `bootstrap.pid` 记录且校验过 CommandLine 的 PID），
  证据 `restart-before.json`/`restart-after.json`。
- 镜像/超时事实：micromamba `micro.mamba.pm`→conda.anaconda.org 仅 ~78 KB/s，30 s 读超时后重试成功；
  aliyun PyPI 段出现 >60 s 零字节进展，命中 pip 组 60 s 无进度看门狗（不是 112 KB/s 稳定吞吐触发）；
  `files.pythonhosted.org` 3.85 MB/s 下 core 依赖一次装完。`--no-index --find-links` 会挡掉 torch 依赖，
  改为 `--no-deps` 两阶段（torch 来自 pin，依赖来自环境 pip 配置）。
- 验证环境变量（不进 payload）：`MAMBA_CHANNEL_ALIAS`=TUNA、`PIP_INDEX_URL=https://pypi.org/simple`、
  `OPERON_TORCH_CPU_INDEX=https://mirrors.aliyun.com/pytorch-wheels`。
- 已知限制（未修）：远端环境 20 个中 19 个 ready（Windows supported 11 全部 ready），`colabfold` 为
  `incomplete` 终态（`colabfold_msa` 属 ≥5GB 轻测范围，按策略不补）；快照见
  `D:/OperonBuild/evidence-2642/remote-r14-envs.json`（`GET /api/remote/{key}/environments|resources`）；
  S2 共享依赖中
  `vina`/`pysam`/`pyBigWig` 构建失败（按设计跳过，不影响 1079 算子）；7.5 远端 daemon 缺陷冻结未修。
- 范围：本轮只称**本地范围绿**；11 个 supported（core/antifold/boltz/esm2/esm3/esmfold/ligandmpnn/
  openfold/openmm81/proteinmpnn/rfdiffusion）中仅 core ready，其余 10 个待按平台接口补装后重跑
  S4/S5/S7；远端 19/20 ready，`colabfold` 为轻测策略下的终态，尚不可称“全绿/可交付”。


### 5.13.2 — MCP-only 1–4 + 重建远端 preflight（2026-12-09）

- payload `7ca895076a2858aabe5198b333a677b06ec25fd55407b45a4f54f51710618926`，installer
  `18b0920c01eb0bf65e99a374651913668ad530ab4e96ec1e87566d61c0a6a98d`；安装目录
  `versions\5.13.2-7ca895076a28`。
- 修复（4 处）：`src/web/storage.py` 锁 30s 超时；`operon/dependencies.py` repair 前释放锁；
  `operon/control_api.py` `/api/v1/jobs` 默认 200；`src/web/execution.py` 对远端 base_dir 跳过
  `_mirror_results`（否则阶段完成后 job 永不 complete）。
- 本地 MCP-only：步骤 2 `exec-8d28b46e…`、步骤 3 `exec-abae0244…` 均 complete 并取到 artifact；
  步骤 4 远端（profile 93d9ed）`exec-85a64fed…` complete 29s，产物 `stage_1-1958b44e…`，
  `result_uri` 指向远端工作区。
- 重建：profile `cfc2284a…`（`/public/home/lihj/Operon-5132`）安装 5.13.2，build
  `d3468ba505d36e3566ddead455b32c4a7145e6343badf8dd4b45ae02eec48265`；`build.local == build.remote`。
- 步骤 8：`exec-ec8c82b947e84ea28f864cc02b9e8754`（resource_preflight，ssh profile cfc2284a…）
  1.02s complete；console 含 `{"skipped": "remote base_dir"}`，结果目录
  `/public/home/lihj/Operon-5132/workspace/results/req-82ab9b73…`。
- 缺陷（未修，5.13.3 候选）：MCP `operon_jobs` 无上限；`operon_remote_connect` 8.7MB、
  `operon_environments` 55KB；`operon_environments(profile_id)` 返回本地环境；MCP 库/资源接口
  返回 “invalid response”（服务端完成）；远端 workspace 无上传路由；MCP submit 的 ssh 图需手工
  注入 `runtime.execution` 与节点 `location`；远端环境 receipt 与目录不一致。
- 证据：`D:/OperonBuild/evidence-5132/steps1-4.json`、`steps6-8.json`、
  `D:/OperonBuild/MCP-PARITY-AUDIT.md`。
