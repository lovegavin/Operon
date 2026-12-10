# 补丁记录：资产安装清单（asset-plan/1，D50）

- 日期：2026-12-11
- 状态：设计已并入主设计文档；本地实现（M1c）已完成并验证，远端发布（M5/6.1.0）未实现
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

## 4. 实现落点（M1c，已完成）

- `operon/assets/plan.py`：`asset-plan/1` 的构建/校验/发布/列举/读取/删除/准备/旧目录核对；`plan_id` 与
  `created_at` 解耦，publish 原子写 + 0444，写路径 `flock` 串行（Windows 用 `msvcrt.locking`）。
- `operon/assets/__init__.py` 导出 20 个公共符号；`operon/cli.py` 增 `assets` 命令组：
  `plan build --manifest/--keyring (--lock|--from-capsule) [--platform] [--out] [--publish --store]`、
  `publish --file --store`、`list/show/remove --store`、`prepare <plan_id> --manifest --keyring --store
  (--lock|--from-capsule) --check`、`verify-catalog --manifest --keyring --catalog [--store]`。
- `plans/<plan_id>.json` 落盘；prepare 只读，返回 `plan_ready|plan_missing|plan_entry_mismatch|plan_stale`
  （`plan_stale` 首版按 `manifest.key_id`/`seq` 判定，`floor.json` 待 A19）。
- 现状差异（与设计文本）：写命令暂以 `--store <root>` 指定库根（`installation.json.assets_root` 读取器留 M2）；
  `verify-catalog` 是本轮新增的发布前核对，不进入运行期路径。
- 测试：`tests/test_assets_plan.py`（8 个，模块级）与 `tests/test_assets_plan_cli.py`（3 个，`python -m operon`
  子进程）覆盖选择器不含 urls、plan 重建恒等、篡改拒绝、publish/list/show/remove、prepare 四态、胶囊派生、
  空胶囊、旧目录漂移与退出码。实机验证见 §7。

## 5. 与"算子库自带安装清单"的关系

`library/seed/` 携带的是**旧资源目录**，不是签名资产清单：`src/task/step/steps/resources.json`（20 个资源、
41 条下载，含 URL 镜像、bytes，但只有 2 条 sha256）与 `operon/environments.json`（pip 配方、weights URL）。
它们能被旧安装器与 ResourcePreflight 消费，但没有 kind/unpack/platform 规范化、没有签名/seq/key_id，不能作为
plan 的信任根；`package-manifest.json` 是 payload 文件清单，`layout.json` 是安装根结构清单。

plan 的唯一权威是已签名 `ASSET-MANIFEST-v1` 加 lock/胶囊 id。M1c 增加一致性检查：旧目录中的资源 id 必须
存在同名签名清单条目；已有 sha256/bytes 必须一致；缺失校验值的条目标记为未消化漂移，记入报告 §5.3。

### 5.1 下载路径由谁定义

- **声明层**（`library/seed`）：sidecar 的 `dependencies`、`resources.json` 的 `downloads[].url` 是作者的
  "以为的地址"，只作为发布输入；安装器从不直接采用。
- **发布层**（签名清单）：发布流水线把每个 id 解析成清单 entry 的 `urls[]`（可多镜像）、`size`、`sha256`，
  整份 `ASSET-MANIFEST-v1` 用库发布密钥签名，`seq` 单调。
- **运行层**：`assets plan build`、`assets install`、胶囊派生都只带选择器（id/version/kind/platform/sha256/
  size/unpack）与 `manifest.key_id`/`seq`，**不带 urls**；实际地址由 prepare/install 从本机已验证的签名清单
  重新解析。

开发者给的地址不可信，具体有四条：sidecar 与 `resources.json` 是普通文件、安装后可改，自研库和第三方库都
能改；没有签名把这些地址绑到"发布者"；地址常缺校验值或校验值陈旧（旧目录 41 条下载只有 2 条 sha256）；
地址可以指向任意主机或已下架镜像。防护不在阻止写地址，而在**安装前按清单 sha256 验字节**：字节不符即
`asset_checksum_mismatch`，`mirror_origin` 只换主机不换字节；自研库的信任锚是库 owner 自己配置的 keyring。

## 6. 改动清单

- `docs/OPERON_TECH_REPORT.md`：D28–D49 → D28–D50（五处）、TOC 加 §27、D50 表行、§2.9.5 重写、§27 新增、§5.3 缺口 6。
- `docs/patches/PATCH-ASSET-PLAN-2026-12-11.md`：本文件。
- 无协议、无冻结字节、无 library/seed 代码改动。

## 7. 实机验证（Windows，只写 D:）

- 环境：源码副本 `D:\OperonAssetCheck\src-copy`（tar 自 /home/gavin/Operon，排除 .git/dist）；解释器
  `D:\OperonAccept\versions\5.8.0-923a3aec9912\runtime\python\python.exe`（3.11.18）；脚本
  `D:\OperonAssetCheck\run3.sh`；证据 `D:\OperonAssetCheck\evidence-2.log`。未写 C:。
- 样本：`fixtures/manifest.json`（seq 7，key rm-key-1，3 条目）、`keyring.json`、`capsule.json`、`lock.json`。
- 结果（plan_id `98f236dc2f8aa7247773684ba4b6336c380b14e749f75ab5f7e8d9cd7786a56b`）：

| 步骤 | 命令 | 结果 |
| --- | --- | --- |
| A | `build --from-capsule --out --publish` | rc0；3 条目（numpy-wheel 的 requires 展开 py311-win，weights-rho） |
| B | `build --lock --out` | rc0；`source.lock_id=c44ac0f0…`，3 条目 |
| C | `list` | rc0，count=1 |
| D | `show <plan_id>` | rc0 |
| E | `prepare --check`（store 空） | rc3，`plan_missing`×3 |
| F | 模拟落盘后 `prepare --check` | rc0，`plan_ready`×3 |
| G | `prepare` 用坏签名清单 | rc2 `manifest_signature_invalid` |
| H | `verify-catalog` 对真实 `library/seed` | rc1，checked=20，missing=20（fixture 仅 3 条目），undigested=0，sha/url mismatch=0 |
| I | `remove <plan_id>` | rc0 |
| J | `list` | rc0，count=0 |

- 实机抓到并已修的缺陷：胶囊派生平台默认 `any` 使 win-x64 条目解析失败（`unsupported_platform`），改为按主机平台
  派生（`_host_platform()`，CLI 不再强制 `any`）；`--store` 必须用 `D:/` 形式（WSL 的 `/mnt/d` 在 Windows Python
  里会变成 `\\mnt\d`）。
- 未覆盖：`plan_stale` 需发布者换钥或序号回退后的新签名清单，fixture 无私钥；单测覆盖见
  `tests/test_assets_plan.py::test_prepare_ready_then_stale_when_key_changes`。远端预置/HTTP 接口属 A19，未落地。
- 旧目录一致性：H 步以真实 `library/seed/src/task/step/steps/resources.json` 运行 `verify-catalog`，能按 id 报出 20 个
  缺失项；正式签名清单尚未发布，故“真实清单×旧目录”的完整一致性仍未验证（报告 §5.3 缺口 6）。
