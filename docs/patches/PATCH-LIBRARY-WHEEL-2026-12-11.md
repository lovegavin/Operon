# 补丁：算子库 `.whl` 打包、仅 wheel 导入与路径安全

- 状态：**已落地（有缺口）**
- 基线：`docs/patches/PATCH-ASSET-PLAN-2026-12-11.md`（HEAD `05ede99d5`，2026-12-11 10:45）
- 范围：基线之后的未提交工作树
- 关联缺口：基线 §9.2 的 U010（库资产导入路径安全）、U137（离线 whl 源）——本补丁只覆盖 U010；U137 未做

## 1. 动机

1. 旧的算子库分发是 ZIP + 自定义 JSON，导入逻辑与 wheel 生态脱节：不能 `pip` 校验、没有 RECORD、没有 dist-info，第三方无法用标准工具检查。
2. operator SDK 4.0 起一个库可以有多个发行版，库需要"整库一个包"与"单算子一个包"两种粒度：作者常只想发一个算子，而不是整个种子库。
3. ZIP 导入路径是历史路径安全漏洞面（U010：`..`、绝对路径、软链接、条目冲突）。改为 wheel 后必须在**解包阶段**复用同一套路径原语，而不是另写一份。
4. 导入格式必须收敛，否则 "zip / whl / 目录" 三套语义会长期漂移。本补丁把入口收紧为**只接受 `.whl`**。

## 2. 涉及文件

| 文件 | 类型 | 要点 |
| --- | --- | --- |
| `operon/library_wheel.py` | 新增 1384 行 | wheel 构建/检查/解包/安装负载读取；确定性打包 |
| `operon/library_install.py` | +208 | 安装入口收敛到 wheel；`wheel_required` 错误；冲突处理 |
| `src/web/library_api.py` | +84 | `:119-169` 打包 API（后台 job，失败码 `library_wheel_io`） |
| `src/web/studio_api.py` | 修改 | `:444-459` studio 打包入口 |
| `operon/library_bundle.py` | +9 | 旧 bundle 路径与 wheel 的衔接 |
| `scripts/build_builtin_packages.py` | +13 | 内置库改为产 wheel |
| `scripts/release_gate.py` | +25 | 发布门禁检查 wheel |
| `frontend/src/StudioConsole.tsx` | 新增 | `:245-286` 本地打包 UI（路径/库名/版本/单算子） |
| `tests/test_library_install_500.py` | 修改 +270 | wheel 往返、篡改、zip 拒绝、旧内置库拒绝、HTTP 端点 |
| `tests/test_wheel_execution.py` | 修改 | `:18` 无 checkout 的 headless worker 执行 wheel 载荷 |
| `tests/test_fix_086_wheel_platform.py` | 修改 | 平台标签/外来 wheel 处理（4 个用例） |
| `tests/test_wheel_requirement_name.py` | 修改 | wheel 名/需求名（3 个用例） |

## 3. 行为变化

### 3.1 wheel 格式

`operon/library_wheel.py` 顶部定义 `WHEEL_FORMAT = "operon.library.wheel"`、`WHEEL_FORMAT_VERSION = 1`；标准 wheel 结构：

```
acf-1.0.0-py3-none-any.whl
├── acf-1.0.0.dist-info/{METADATA,WHEEL,RECORD}
├── operon-library.json                 # 库级清单（name/version/format/operator 列表）
└── operon_library/<library>/<version>/
    ├── manifest.json
    ├── asset-plan.json                 # 发行版资产计划（assets/ 下）
    ├── descriptors/<operator>.json
    ├── operators/<operator>.py + .md
    ├── parameters/<operator>.json
    └── sources/...
```

- 公共入口：`build_library_wheel(root, output, *, name, version, operator=None, created_by=None, tool=None)`（:918）、`inspect_library_wheel()`（:1046）、`extract_library_wheel()`（:1298）、`is_library_wheel()`（:431）、`library_wheel_name()`（:421）。
- `root` 可传库根目录，也可直接传**单个算子 `.py` 文件**（配合 `operator=` 生成单算子 wheel）。整库产物 `lib-<name>-<version>-py3-none-any.whl`；单算子产物写到 `<output>/operators/<id>-<version>-py3-none-any.whl`（本机 `.tmp-wheels/`、`.tmp-wheels3/` 有真实产物可复现，未入库）。
- 确定性：条目按路径排序、固定 zip 时间戳与 0644 权限、JSON 用 canonical 编码；同一输入重复构建字节一致（便于摘要/签名）。
- 本机解包证据：`.tmp-extract/acf/` = 上表布局 + `operon_library/acf-demo/1.0.0/{asset-plan.json(assets/), descriptors, manifest.json, operators, parameters, sources}`，说明单算子 wheel 仍携带该算子所在库的资产计划。

### 3.2 仅 wheel 导入

`operon/library_install.py`：`LibraryFormatError`（:55）携带 `code`，`install_library()` 末尾分支（约 :1100-1120）：

- `is_library_wheel()` → `_install_library_wheel()`；
- `.zip` → `code="wheel_required"`，消息 "library ZIP bundles are no longer supported; package the library (or one operator) as a .whl and import that wheel instead"（:1113 上报）；
- 其他 → `library_format_unsupported`，"library imports accept .whl wheels only"。

`LibraryConflict`（:75）处理同名同版本重复安装。安装成功后登记 `library`、`version`、`operators` 与发行版 manifest，供 `operon/libraries/binding.py` 解析节点三元组。

### 3.3 路径安全（U010）

`library_wheel.py` 在解包前调用 `operon.capsule.paths` 的 `validate_relative` / `check_collisions` / `reject_link`（导入见文件头约 :50），因此 wheel 与胶囊共用同一套规则：拒绝 `..`、绝对路径、盘符、软链接、重复条目；解包写入 staging 目录后原子改名。**U010 从"插件资产导入"扩展到"库 wheel 解包"**，两条路径同源。

### 3.4 库内算子唯一性

`duplicate_operator_in_library` 在三个位置强制：

- 构建：`library_wheel.py:586`、`:632`（同一库/版本内重复 operator id 直接拒绝构建）；
- 解包/安装：`library_wheel.py:1232`、`:1244`；
- 绑定索引：`operon/libraries/binding.py:153`（同一 `(distribution, release)` 重复声明）。

对应单测 `tests/test_graph_binding.py:109`。

### 3.5 Web 侧

- `src/web/library_api.py:119-169`：库打包 API 起后台 job，参数 `source/path`、`name`、`version`、可选 `operator`；成功返回 `wheel`、`sha256`、`size`，IO 失败 `library_wheel_io`。
- `src/web/studio_api.py:444-459`：studio 前端同能力入口；`frontend/src/StudioConsole.tsx:245-286` 提供"本地打包"表单，明确提示"仅支持 .whl"，导入安装仍在"设置 → 插件"完成。

## 4. 协议与兼容性影响

- **破坏性**：库 ZIP 不再可导入（`wheel_required`）；旧内置库 wheel（旧 layout）被拒绝（单测 `test_legacy_builtin_library_wheel_is_rejected`）。用户升级后必须重新打包为 v1 wheel。
- wheel 名 `py3-none-any`：纯 Python 算子库无需平台标签；含编译扩展的库需要走平台标签路径（见 `test_fix_086_wheel_platform.py`，4 例覆盖）。
- 摘要：wheel 内容确定性使 `sha256` 稳定；`operon-library.json` 是库身份，`dist-info/METADATA` 供标准工具展示。
- 兼容边界：`operon/library_install.py` 仍识别旧 installed registry 形状（读取时归一），但**写入口只产 wheel**；`scripts/build_builtin_packages.py` 已切换。
- 与图协议关系：wheel 提供三元组中的 `library`/`library_version`，节点绑定器按 `(library, version)` 建立索引，因此 wheel 安装是图能被编译的前提。

## 5. 测试证据

- `tests/test_library_install_500.py`（修改 +270 行）：
  - `:171-174` 用 `build_library_wheel` 产物做往返安装；
  - `:251` 篡改 wheel 被拒绝（摘要/RECORD 不一致）；
  - `:265-273` `.zip` 导入 → `wheel_required`；
  - `:277` 旧内置库 wheel → 拒绝；
  - `:486/499/514` HTTP 端点（含 `library_wheel_io` 失败路径）。
- `tests/test_wheel_execution.py:18`：headless worker 在**没有仓库 checkout** 的环境里执行 wheel 安装的算子，证明 wheel 自包含。
- `tests/test_fix_086_wheel_platform.py`（4 例）：平台标签与外来 wheel。
- `tests/test_wheel_requirement_name.py`（3 例）：wheel 名与需求名一致性。
- 本轮未重跑上述 wheel 测试（只跑了图/访问/studio/capsule/parity 集合）；上述结果为文件内用例与基线记录，建议发布前执行：
  `python3 -m pytest tests/test_library_install_500.py tests/test_wheel_execution.py tests/test_fix_086_wheel_platform.py tests/test_wheel_requirement_name.py -q`。

## 6. 未完成项与缺口

1. **签名缺失**：wheel 无签名/来源证明；`created_by`/`tool` 只是元数据，不能防篡改（篡改检测依赖 RECORD 与安装期重算）。
2. **依赖元数据为空**：不写 `Requires-Dist`，第三方库间依赖仍靠文档。
3. **U137 未做**：基线 §9.2 的"离线 whl 源"没有实现；当前只能从本地上传/路径构建。
4. **单算子 wheel 的资产计划粒度**：单算子包仍打整库 `asset-plan.json`（见 §3.1 解包证据），若库内其他算子资产变更会导致单算子 wheel 变大；是否裁成"仅该算子条目"未决定。
5. **无 wheel 卸载/回滚 CLI 文档**：安装冲突只报 `LibraryConflict`，没有 `operon library uninstall` 的补丁级说明（是否已有命令待确认）。
6. **U010 只覆盖 wheel 解包**：插件资产导入（`src/web/plugin_api.py:137` → `operon/plugins.py`）仍走旧路径，两者共用原语但未合并测试。
7. **前端未跑**：`StudioConsole` 打包表单未执行前端测试（node_modules 状态未知）。

## 7. 复现命令

```bash
# 整库
python3 - <<'PY'
from operon.library_wheel import build_library_wheel
print(build_library_wheel("library/seed", ".tmp-wheel-out", name="seed", version="4.0.0"))
PY
# 单算子
python3 - <<'PY'
from operon.library_wheel import build_library_wheel
print(build_library_wheel("library/seed/operators/acf.py", ".tmp-wheel-out",
                          name="acf-demo", version="1.0.0", operator="acf"))
PY
# 拒绝 zip
python3 -m pytest tests/test_library_install_500.py -q -k "zip or wheel"
```
