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

1. 9 个 linux-only 算子环境在 Windows 上不可能 ready（esmfold/openfold/rfdiffusion 的 CUDA 依赖、
   vina310 的 `platforms: ['linux']`）：按 `unsupported` 终态记录，S4 只断“本轮可支撑环境”。
2. 网络抖动（Cloudflare/pypi 镜像段）是常态；只等待与重试，不改产品语义。
3. 远端环境 daemon 静默失败（`operon/remote/server.py` worker 吞异常、`mark_failed` 再抛）为已知缺陷，
   已留证据，未修，远端冻结。

### r14 — `--no-deps` + 两阶段依赖（FIX-091D），本地全绿（2026-12-08）

- payload `9f68f113d36d5fb2f4968f3642e1078cf13d300ee6a94044ab4de230c9268d57`，installer
  `4c44bd73deff5de60f1c76962838a8b6135aa6fd7008d3c7b3ead883c2a34e1c`；clean-r14
  profile `9de11480e9aa405ab20b82bc06ddfac1`，端口 53975。
- fresh e2e（S1/S2/S3/S6/S8）21/21；环境安装：core ready 5087 MB；`torch 2.15.0+cpu`
  （见 `e2e-r14-full.json` 的 `S4.torch_version`）、`numpy 2.4.6`。
- env-ready e2e（S4/S5/S7）16/16：11 supported/9 unsupported；`prepare` 对 ready 环境
  `skipped: true` 且 `started_at` 不变；20 资源 partial 均带命名缺口；vina `unsupported`
  平台受限；S7 真实作业产物与 numpy 重算一致。
- 同一安装 warm 全跑 38/38（`e2e-r14-full.json`）；`restart_resume.py` 重启后
  库/算子/readers/jobs/envs 无差异（`restart-r14.json`）。
- 镜像/超时事实：micromamba `micro.mamba.pm`→conda.anaconda.org 仅 ~78 KB/s，30 s 读超时
  （重试成功）；aliyun PyPI 112 KB/s 会触发 pip 组 60 s 无进度看门狗，`files.pythonhosted.org`
  3.85 MB/s 下 core 依赖一次装完。`--no-index --find-links` 会挡掉 torch 依赖，改为
  `--no-deps` 两阶段（torch 来自 pin，依赖来自环境 pip 配置）。
