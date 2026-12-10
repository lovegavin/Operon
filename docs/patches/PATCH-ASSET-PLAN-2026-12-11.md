# 补丁记录：资产安装清单（asset-plan/1，D50）

- 日期：2026-12-11
- 状态：设计已并入主设计文档；实现属 M1c（本地 plan）+ M5（远端发布）
- 主设计：`docs/OPERON_TECH_REPORT.md` §2.9.5、第二部分 §0 决策表 D50、§27
- 冻结协议：`docs/design/protocols/ASSET-MANIFEST-v1.md`、`CAPSULE-MANIFEST-v1.md`、`REMOTE-CAPSULE-v1.md`（本次**不改字节**）

## 1. 原设计的矛盾

§2.9.5 要求库 owner 在目标机上提前装好，但"要装哪些"只存在于 capsule 或 lock 里。远端在胶囊到达前既不知道
清单版本与条目集合，也无法回报缺口；预置只能人肉对 lock，且没有"被请求但缺"的落点。

## 2. 裁决（并入 D50）

新增 `asset-plan/1`，落盘 `plans/<plan_id>.json`：

- 由已签名清单 + lock 派生，或由胶囊 manifest 的 `required_dependencies`/`required_resources` 派生
  （`capsule.accept` 请求里的 `required_assets[]` 是另一层字段，不进入 plan）。
- 条目只存引用与选择器：`id/version/kind/platform/sha256/size/unpack` 与 `manifest.key_id`/`manifest.seq`；
  **不复制 `urls`**——下载地址与校验值仍由 prepare 从已签名清单重新解析（`ASSET-MANIFEST-v1.md` §2）。
- `plan_id = sha256(JCS(文档去掉 plan_id 与 created_at))`（hex），同输入重建恒等；稳序、原子写、发布后只读。
- 命令：`assets plan build|publish|prepare|list|show|remove`；`remote assets plan publish` 与目标端
  `assets plan import` 随 M5/6.1.0。HTTP 触发是 M5 目标，当前无 `/v1/assets` 路由。
- 状态：`plan_ready|plan_missing|plan_entry_mismatch|plan_stale`，是冻结词 `needs_assets` 的细分；`plan_stale`
  首版按 `manifest.seq` 判定，`floor.json` 回退检测待 A19 落地。
- 信任边界不变：plan 不是信任根，只引用签名清单；prepare 逐条断言 sha256/size/unpack。
- 协议字节不变；plan 是管理面元数据，属 D47「只推整树 payload、资产库不推」的显式例外。
- 单写者：写库串行由库根 `flock` 保证，CLI/HTTP/MCP 走同一 store 适配器（本机文件权限即能力，D48）。

## 3. 验收映射（不新增 CF 编号）

设计文档明令"CF 集（CF-1…CF-22）编号与数量不变"，因此不新增 CF-23，复用既有用例：

- **CF-2**：篡改清单/plan 引用——签名校验失败，拒绝。
- **CF-8**：污染与内容寻址——plan 引用的 sha256 不符即失败。
- **CF-18**：计划新鲜度——`manifest.seq` 回退/条目漂移 → `plan_stale`/`plan_entry_mismatch`。
- 另有 `tests/test_assets_plan.py` 覆盖 plan 重建恒等、不复制 urls、prepare 只读无下载、`needs_assets` 细分成败。

## 4. 前置（当前无代码，随 M1c 补）

- `installation.json.assets_root` 记录与读取器；`store.json` 认库；store 根 `flock`。
- 资产库 `plans/` 目录与只读发布。
- `operon/assets/plan.py`、`operon/assets/__init__.py` 导出、`operon/cli.py` 的 `assets` 命令组、`tests/test_assets_plan.py`。

## 5. 与"算子库自带安装清单"的关系

`library/seed/` 不携带资产清单：`operon/environments.json` 是遗留 pip 配方（python tag、requirements、weights URL），
无 sha256/platform/unpack/kind，不能推导 plan；`package-manifest.json` 是 payload 文件清单，`layout.json` 是安装根结构清单。
plan 的唯一权威是已签名 `ASSET-MANIFEST-v1` 加 lock/胶囊 id。两者漂移无法由 plan 自证，因此 M1c 的 prepare 增加
"环境依赖项必须存在于签名清单且版本一致"的检查，未消化的漂移记入报告 §5.3。

## 6. 改动清单

- `docs/OPERON_TECH_REPORT.md`：D28–D49 → D28–D50（五处）、TOC 加 §27、D50 表行、§2.9.5 重写、§27 新增、§5.3 缺口 6。
- `docs/patches/PATCH-ASSET-PLAN-2026-12-11.md`：本文件。
- 无协议、无冻结字节、无 library/seed 代码改动。
