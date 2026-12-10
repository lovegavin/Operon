# 远端环境资源（lihj@172.22.148.93）

环境根：`/public/home/lihj/Operon/managed-v1/environments/<env>/bin/python`。
数据来源：`install/versions/5.12.71-7b4549c601aa/library/environments.json`。

| 环境 | Python | 目录大小(GB) | imports | 二进制 | 远端依赖测试 | 本地依赖测试 |
| --- | --- | --- | --- | --- | --- | --- |
| alphafold2 | 3.11.18 | 5.07 | 8/8 | 6/6 | pass | 未安装（supported=false：无 win-64 构建） |
| antifold | 3.11.18 | 5.92 | 2/2 | 0/0 | pass | ❌ 安装失败（micromamba create 60 s 无输出被中止；详见 local-deps-summary.md） |
| antismash | 3.11.16 | 2.00 | 1/1 | 3/3 | pass | 未安装（supported=false：无 win-64 构建） |
| boltz | 3.11.18 | 6.21 | 2/2 | 0/0 | pass | ✅ imports 2/2（Python 3.11.18，conda 20 / pip 86，5.66 GB）；status=incomplete，缺资源 boltz |
| colabfold | 3.11.18 | 3.52 | 1/1 | 0/0 | pass | 未安装（supported=false：无 win-64 构建） |
| core | 3.11.16 | 2.66 | 22/22 | 0/0 | pass | ✅ imports 22/22（Python 3.11.18，conda 57 / pip 143，2.73 GB） |
| dssp | 3.11.18 | 0.11 | 0/0 | 1/1 | pass | 未安装（supported=false：无 win-64 构建） |
| esm2 | 3.11.18 | 5.80 | 6/6 | 0/0 | pass | ✅ imports 6/6（Python 3.11.18，conda 20 / pip 45，5.34 GB）；status=incomplete，缺资源 esm_if1 |
| esm3 | 3.11.18 | 6.54 | 2/2 | 0/0 | pass | 安装中（downloading，已下载 12,287 文件） |
| esmfold | 3.11.18 | 5.85 | 2/2 | 0/0 | pass | ✅ imports 2/2（Python 3.11.18，conda 20 / pip 64，5.47 GB）；status=incomplete，缺资源 esmfold |
| genomics | 3.11.18 | 1.65 | 0/0 | 8/8 | pass | 未安装（supported=false：无 win-64 构建） |
| hic | 3.11.18 | 0.97 | 0/0 | 2/2 | pass | 未安装（supported=false：无 win-64 构建） |
| hmmer | 3.11.18 | 0.21 | 0/0 | 4/4 | pass | 未安装（supported=false：无 win-64 构建） |
| ligandmpnn | 3.11.18 | 5.85 | 6/6 | 0/0 | pass | ✅ imports 6/6（Python 3.11.18，conda 20 / pip 43，5.38 GB）；status=incomplete，缺资源 ligandmpnn |
| openfold | 3.11.18 | 7.87 | 11/11 | 0/0 | pass | ❌ 安装失败（micromamba create 60 s 无输出被中止；详见 local-deps-summary.md） |
| openmm81 | 3.11.18 | 0.18 | 2/2 | 0/0 | pass | ✅ imports 2/2（Python 3.11.18，conda 0 / pip 4，0.09 GB） |
| proteinmpnn | 3.11.18 | 5.58 | 2/2 | 0/0 | pass | ✅ imports 2/2（Python 3.11.18，conda 20 / pip 26，5.27 GB） |
| rfdiffusion | 3.11.18 | 5.57 | 2/2 | 0/0 | pass | ✅ imports 2/2（Python 3.11.18，conda 20 / pip 33，5.26 GB）；status=incomplete，缺资源 rfdiffusion |
| rna | 3.11.18 | 0.29 | 0/0 | 1/1 | pass | 未安装（supported=false：无 win-64 构建） |
| vina310 | 3.10.22 | 0.18 | 0/0 | 0/0 | pass | 未安装（supported=false：无 win-64 构建） |

测试时间：2026-12-06（每环境独立 SSH 连接，timeout 300s）。

## 资源对照（本地 vs 远端，2026-12-06）

数据面：`GET /api/resources`（本地）与 `GET /api/agent/remote/52ae52879f534c5a8d9b74fdfdae6b56/resources`（远端，HTTP 200 实返，非库信息占位）。体积按字节记录，GB = 1e9 B 一位小数。

| 口径 | 本地 | 远端 | 本地依赖测试 |
| --- | --- | --- | --- |
| ready（status=ok） | 2/20 | 17/20 | — |
| partial | 6/20 | 3/20 | — |
| missing | 12/20 | 0/20 | — |
| 实占合计 | 36,850,448 B（0.04 GB） | 2,200,650,859,827 B（2200.7 GB） | — |
| 声明尺寸 | 452,655,866,190 B（452.7 GB；16/20 有声明，2/20 有 sha256） | 同左（同一份声明） | — |
| 下载通道 | https 17 · git 7 · link 15 | 同左 | — |

- 本地 partial 全是半下载：esm_if1 空目录、esmfold 仅 `.part`、rfam 仅 `.extract`/`.part`、ligandmpnn 缺权重；colabfold、prodigal 的 root 被解析成 POSIX 路径 `\usr\local\bin`。
- 远端 partial 是装到一半：alphafold2 32/39 文件（uniref30 的 ffdata/ffindex 等缺）、openfold 1/2、colabfold_msa 3/6。
- 远端 alphafold2 的 units 指向 `/public5/home/tianjy/alphafold-2.3.1/afdb/*` 符号链接；API 报 2.185 TB，SSH `du -s -h -L` 九单元求和约 2.78 TB，差约 0.6 TB，两种口径不合并。
- 声明尺寸不全可信：antismash 28,300 B vs 远端 693 MB；rfam 声明是 `.gz` 尺寸；colabfold_msa 声明 220.9 GB 但远端只 0.2 GB。安装态 `library/resources.json` 在 5.12.71 不存在，声明取自 `/api/resources`。
- 平台不支持 0 项：声明无 platform/os 字段，不能据此断言；Windows 侧实际阻碍即上述 2 个 POSIX 根路径。
- 明细：`D:/OperonBuild/e2e-rerun-1206/resources-both.json`（逐资源 local/remote/channels/consumers/verifiable）与同目录 `resources-both.md`（20 行表 + 统计）。

本地依赖测试列说明：2026-12-06 本机 Windows 实测（`D:/OperonBuild/e2e-rerun-1206/local-deps.json`，逐 import 独立子进程、单模块 40 s/单环境 240 s）；仅对安装完成（status=ready 或 progress.phase=ready）的环境实跑；supported=false 的环境未跑探针；failed 为 micromamba create 60 s 无文件进展被中止。
