# S3/S4 资产计划与两端安装（证据）

- 日期：2026-12-12（Asia/Shanghai）
- 本地唯一计划：`c01605eb231aaf477940cc1c929194f19883e1f30086350b2cc10baaec730870`，9 条，http 总量 7,138,681,885 字节；安装后 `/tmp/local-plan-hashed.json` 记录 9 条源摘要。
- 本地安装：`python3 -m operon assets install --plan-file ... --store /home/gavin/Operon-assets --mode link`；store 17M，`network_downloads=0`，`skipped=[]`。
- 服务器计划（由本地计划派生）：`f2dcbd756f1e5981b9e2b92fd738f8056f3c12b7a44e72658e7b5fac3d8fe2e3`，20 条、41 个 local 源。
- 服务器安装：`PYTHONPATH=src venv/bin/python -m operon assets install --plan-file /tmp/server-plan-final.json --store /public/home/lihj/Operon600/assets-final --mode link`；`readiness={ready: true, entries: 20}`，`network_downloads=0`，`skipped=[]`。
- 服务器旧资源复用：alphafold2 参数与 AFDB 数据库（uniref90/bfd/mgnify/pdb70/pdb_seqres）、UniRef30 2302、proteinmpnn 权重、Rfam 14 均为本地链接源；`operon-resources` 只读复用，不复制。
- 平台外不可达源的处置：根下载器在服务器无法访问 ftp.ebi.ac.uk/storage.googleapis.com/huggingface.co（`curl` 亦 000），且 httpx 在服务器上会 stall；因此用 `curl -4 -C -` 预取到 `/public/home/lihj/asset-staging`（NAS），再由平台 `assets install --mode link` 安装。这是本阶段唯一平台外动作，已记录以便发布说明。
- 断点续传：单测 `tests/test_assets_download.py`（含 `test_download_resumes_after_interruption`）通过；真实网络“中止→续传”待 S4 端到端阶段补做。
- 备注：`assets status <plan_id>` 顶层返回 `plan_entry_mismatch`，而 `readiness.ready=true`、20 条全 `plan_ready`；疑为 status 侧计划副本比较缺陷，待查。
