# Operon 6.0.0 设计交接（2026-12-10）

仓库 `/home/gavin/Operon`，交接时 HEAD `a7378ed7a`。
本文是设计口径的唯一说明；与 `docs/design/operon-6.0-design.md` 一起读。

## 1. 目标
- 6.0.0 一个安装产物、一种运行状态；Windows/Linux/macOS 同等，平台差异只在适配层，无能力开关。
- 只用平台接口（HTTP `/api/v1`、MCP、安装器 CLI）验证；外部只做环境注入；不手工改安装树，不造假证据。
- doc/plan/test/code 四类审计 PASS（0 P0/P1）后才按审计报告改代码。

## 2. 固定根（一次安装 = 一个根）
```
<fixed-root>/
├── trees.json
├── current -> versions/<name>
├── versions/<app_version>-<tree_fp>/
│   ├── operon/  src/web/  payload/  scripts/
│   ├── slots/<slot_id>/operon_sdk/     # 槽属于应用树
│   ├── installation.json               # 本树记录
│   └── operon-install.json             # locator
├── assets/                             # 只读发行资产
├── data/                               # 共享稳定数据（升级不替换、卸载不删）
│   ├── library/  environments/  resources/  workspace/  history/runs/
├── pool/                               # 每根一个 broker
└── run/                                # endpoint/lease
```

## 3. 术语
- 计算资源 compute：CPU/内存/GPU/磁盘/并行，来自 heartbeat，是唯一评分依据。
- 依赖 dependency：Python 包（name/version/wheel digest），在 `data/environments/<env_id>/`。
- 资源 resource：数据库、权重等业务数据（id+digest），在 `data/resources/<id>/`。
- 槽 slot：`operon_sdk` ABI/版本/digest，在目标代理那棵树的 `versions/<name>/slots/`。
- 没有“环境评分/依赖评分/资源评分”，只有 `compute_score`。

## 4. 身份
- `tree_fp = "tf-" + sha256("tree-v1\n"+machine_id+"\n"+install_uuid)[:32]`，唯一身份。
- `trees.json` 字段：`tree_fp, path, version, state, os, arch, compute, node_ids, public_key_b64, exposed_port, updated_at, last_used_at`；`state ∈ active|retired|revoked|unregistered`；无 capabilities。

## 5. 生命周期
- 安装：建根 → 落资产 → 解压树 → 身份 → 注册 → 切 current；不启动/不杀进程。
- 升级：新增树，旧树 retired 且保留，current 切新；运行中的树不受影响。
- 卸载：只删调用它的那棵树（停该树进程、删目录/注册表/快捷方式），data 与其它树不动。
- 删旧树：仅 `tree forget --delete <tree_fp>`，要求 retired、非 current、无 endpoint/lease/进程。
- 同树重复启动 → `tree_instance_running`；无机器级锁。

## 6. 沙箱与准入
- owner 创建 sandbox 只声明 requirements，状态 `prepared`，不校验。
- capsule 字段：`required_slots{abi,min_version,sdk_sha256}`、`required_dependencies{name,version_spec,wheel_sha256}`、`required_resources{resource_id,digest,bytes}`、`required_compute{cpu_cores,mem_mb,gpu_count,parallel}`。
- executor 提交按序：槽 → 依赖 → 资源 → 计算；任一失败 409，返回 `missing_slots/missing_dependencies/missing_resources/compute`，全有或全无。
- 缺项只能到指定代理的树准备：`POST /api/v1/executor/prepare/{slots,environments,resources}`，准备后重提。

## 7. 评分与选择
- `compute_score = 100*min(free_cpu/req_cpu, free_mem/req_mem, gpu_free/req_gpu, free_parallel/req_par)`，0–100。
- 先用 §6 过滤，再取 compute_score 最高，同分最近成功，再按 tree_fp；没有候选时提示准备，不静默回退。

## 8. 回执
- executor 事件：`v,seq,ts,run_id,sandbox_id,stage,node_id,attempt,state,epoch,input_sha256,output_sha256,tree_sha256,prev_sha256` + `signature`（JCS(event minus signature)）。
- anchor：capsule_id/epoch/holder/head_seq/hash；追加锁内 epoch CAS、head_seq 一致；文件短于 anchor → `receipt_truncated`。
- owner 通过 `POST receipt_query` 拉 delta，按 `origin == owner.tree_fp` 过滤。

## 9. 协议与文档
- 冻结协议 2.5：CAPSULE / RECEIPT / SLOT-ABI / REMOTE / ASSET；审批 `APPROVAL-2.5.json` + `PROTOCOL-FREEZE.json`；`check_protocol_status.py` 校验六哈希。
- 待修：design 里 `data/slots` → `versions/<name>/slots`；REMOTE 的 env_score 段落替换为“就绪检查 + compute_score”；描述性技术报告改为指向设计。

## 10. 现状
- 已验证：protocol PASS、version consistency PASS、guard_api 133 路由、guard_release PASS、native 106 PASS。
- 未完成：四审计仍 FAIL（P0：fleet uninstall kill、forget 删运行树；P1：公钥为空、回执无写侧、REMOTE 未接线、ZIP 内部 import、env_score 残留、计数/引用），重签 A/B/C，E2E 九例 0 条（缺 5.13 宿主与 v6.0.0 release）。

## 11. 新对话开工顺序
1) 修 design 槽位置、REMOTE env_score、报告指向；2) 重签 approval/freeze、HANDOVER §0；3) 修 code 审计 P0/P1；4) 四审计至 PASS；5) 版本/安装器/payload；6) 按 test-spec-desktop §3.24 执行九例并贴证据。
