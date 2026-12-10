# 补丁：资产安装清单（asset-plan）的发布与远端预置

- 日期：2026-12-11
- 状态：**设计中已并入主设计**（`docs/OPERON_TECH_REPORT.md` §2.9.5 与 D50）；**实现未开始**
- 范围：把“想装什么资产”变成可发布的清单；胶囊提交时自动生成同样的清单
- 不改：协议字节、胶囊/回执/槽、`ASSET-MANIFEST-v1`、2.5 冻结与门禁

## 0. 并入记录与前提更正

本补丁最初以“独立提案”写；经与主设计核对，其中“下载地址”与“清单发布”两件事需要分开：

- **下载地址不缺**：地址、sha256、`unpack` 都在签名清单条目里（`docs/OPERON_TECH_REPORT.md` §2.9.4，
  `library/seed/protocols/ASSET-MANIFEST-v1.md:90-92`），执行侧只查表；plan 不新增地址来源。
- **缺的是“哪些条目 + 哪版清单”的发布与预置状态**：胶囊 `required_assets[]` 已定义
  （`library/seed/protocols/REMOTE-CAPSULE-v1.md:20`）但没有运行期消费者；`assets` 命令组在 6.0
  尚不存在（主设计 §2.9.2 已按目标写，代码未实现）。
- **远端发布不在 6.0 的 CLI 里**：`operon remote` 子命令 M5（6.1.0）前不存在
  （`docs/OPERON_TECH_REPORT.md:3701`、D15），且 SSH 传输面只推整树 payload、`rsync` 未实现
  （`operon/remote/transfers.py:1`）。远端 `plan publish|import` 因此随 M5 落地。
- 编号更正：本补丁曾写 D52；主设计决策号已用到 D49，故并入为 **D50**。测试用例编号从 CF-24 改为
  **CF-23**（TEST-SPEC 原有 CF-1…CF-22）。

所以本补丁现分两段：**M1c 本地清单与预检（6.0 内可做，不依赖 M5）**；**M5 远端发布（6.1.0）**。
主设计已合并的内容见报告 §2.9.5 的“清单可以先发布，再预置”三条与 §0 的 D50 行、`### 27.` 详述。

## 1. 两个点

1. **允许把安装清单发布到本地或远程资产库**：源侧生成 `asset-plan`，一条命令写进本库，
   一条命令（M5）推给远端库。
2. **胶囊提交后检测即生成清单**：胶囊到了接收侧，解析它要什么资产，生成同样的
   `asset-plan` 放进接收侧库，指导远端提前准备。

传输不是只有 url：M1c 只写本地库；M5 的远端发布复用现有 SSH 有界传输与逐段校验
（`operon/remote/transfers.py`），不引入 rsync/scp 依赖；HTTP 只作清单 `urls` 的兜底。

## 2. 清单格式：`operon-asset-plan/1`

```json
{"format":"operon-asset-plan/1",
 "plan_id":"sha256:…",
 "created_at":"2026-12-11T02:00:00Z",
 "source":{"kind":"lock","ref":"env.lock.json","manifest":{"key_id":"alpha","seq":42}},
 "entries":[{"id":"bwa","version":"0.7.17","sha256":"…","size":123,"unpack":"tar.zst","urls":["…"]}],
 "interpreters":[],"resources":[]}
```

- 条目必须来自**签名清单**（`key_id/seq`）：plan 是工单，不是信任根。
- 校验仍以签名清单 + 每条 sha256 + `seq/floor` 为准；plan 不含资产字节。
- `plan_id` 用 canonical 内容哈希（同输入重建恒等），不用随机 UUID；写入原子（`.part` + rename）。

## 3. 本地发布

库内布局：`<assets-root>/plans/<plan_id>.json`。

```bash
operon assets plan build --lock env.lock.json [--from-capsule manifest.json] [--out plan.json]
operon assets plan publish --file plan.json [--name weekly]   # 写本库，返回 plan_id
operon assets plan list [--source lock|capsule]
operon assets plan show <plan_id>
operon assets plan remove <plan_id>
```

## 4. 远程发布（M5，随 `operon remote` 落地）

```bash
operon remote assets plan publish <target> --file plan.json
# 不带 --file 时可直接用远端清单解析：
operon remote assets plan publish <target> --from-lock env.lock.json
```

- 目标端 `operon assets plan import` 原子入库（校验 sha256、幂等）；账密/认证与 D47 相同。
- 只写目标机资产库的 `plans/`：不碰树、不碰胶囊、不要求目标机联网。
- 传输入口是现有 SSH 控制通道；失败可重试（幂等），不引入常驻代理。

## 5. 胶囊提交 → 检测 → 生成清单

胶囊到达接收侧（与执行同机）后，在解析资产时做一次 **inspect**：

1. 读胶囊 manifest 声明的 `required_assets[]`（解释器/资源/资产）；
2. 对照本机签名清单，解析出条目 → 写 `plans/cap-<capsule_digest>.json`
   （同格式，`source.kind="capsule"`）；
3. 状态写进库：`plan_ready` / `plan_missing`（某条不在清单）/ `needs_assets`（清单有、库缺字节）。

```bash
operon assets plan prepare <plan_id> --check   # 只列缺口
operon assets install --lock <lock>            # 真正下载/解包/入 store（与 §2.9.5 一致）
```

- `--check` 只列缺口不下载；执行时按内容寻址命中 store，不再下载。
- 不新增 wire 字段：inspect 只写本机库；需要回传就放回执的 `details`（已定义），不加字段。

## 6. 远端提前准备的完整流程（M5 后）

```bash
# 源侧
operon assets plan build --lock env.lock.json --out plan.json
operon remote assets plan publish box --file plan.json
# 远端
operon assets plan show <plan_id>
operon assets plan prepare <plan_id> --check                # 看缺什么
operon assets install --lock env.lock.json                  # 有网：直接拉
# 之后跑胶囊/安装：资产已就位，只校验不下载
```

## 7. 防篡改与边界

- plan 发布不改变信任：prepare/install 时逐条对照签名清单与 sha256，
  对不上 → `plan_entry_mismatch`；`seq` 回退 → `plan_stale`。
- plan 可选带 owner 签名；M5 传输走 SSH 已加密；库内 `plans/` 只读给该库。
- 多安装根共享库：`plans/` 跟库走（同一库共享）。
- 不做自动发现；远端发布必须显式给 target。

## 8. 为什么不用重签

- 不加协议路由、不改 `RUN-REQUEST`/`CAPSULE-MANIFEST`/`ASSET-MANIFEST` 字节；
  plan 是库内文件 + 管理面命令。
- 胶囊检测是接收侧本地行为，不新增 wire 字段。
- 2.5 冻结菜单不变，门禁不受影响。

## 9. 测试 CF-23（6 例，M1c 4 例 + M5 2 例）

M1c：

1. `plan build --lock` → `publish` 到本地库 → `list` 可见、`show` 字段完整；
2. 同输入重建 `plan_id` 恒等（canonical 哈希），内容不同则 ID 不同；
3. 胶囊提交 → 生成 `cap-*.json`，`plan_ready` 或 `needs_assets` 准确；
4. 篡改 plan 条目 sha256 → `prepare --check` 拒绝 `plan_entry_mismatch`；清单里没有的资产 →
   `plan_missing`，错误带 plan_id；`--check` 报的缺口与实做一致。

M5：

5. `remote assets plan publish` → 目标库可见，源库不变；
6. 空库离线 prepare 流程：`--check` 报缺口 → 有网 install 后 `--check` 变 `plan_ready`。

## 10. 落地顺序

1. **文档**：已完成——报告 §2.9.5、§0 D50 行、`### 27. D50`；本补丁更新为 R2。
2. **格式 + 本地命令**：`operon/assets/plan.py`（plan 读写、`assets plan build|publish|list|show|remove`）。
3. **胶囊派生**：接收侧 inspect → `cap-*.json`、状态。
4. **预检**：`assets plan prepare --check`（只读、不下载）。
5. **M5**：`remote assets plan publish` + `assets plan import`。
6. **验收**：CF-23 全绿、gate PASS、`pytest tests/test_docs_links.py tests/test_reference_docs.py`。

## 11. 待定

- capsule inspect 失败是否阻断提交：建议不阻断，只标 `needs_assets` 并附 plan_id。
- plan 的清理：跟库的 floor 与 LRU，不单独设 TTL。
- `operon library catalog import`（算子库清单的离线导入）单独立项，不混进本补丁。
