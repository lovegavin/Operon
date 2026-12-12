# 算子库包协议 v1（草案）

> 状态：草案，中英双语（英文正本、中文译本）；尚无冻结件；不作为冻结规范依据，条款待与实现核对后定稿。
> 起草日期：2026-12-11　依据：`docs/OPERON_TECH_REPORT.md` §2.2、§3.7；附录 A.4；附录 C。

## 1. 范围

本协议规定算子库（library）作为可安装包的形态：包布局、元数据、依赖声明、安装到树与卸载。
分发面只有一种形态——`.whl`：

- 安装入口对 wheel 走 wheel 通道；遗留整库 `.zip` 被拒绝，返回 HTTP `422` 与错误码
  `wheel_required`；其它文件类型返回 `library_format_unsupported`
  （`operon/library_install.py:1096`、`:1111`、`:1116`；HTTP 映射见 `src/web/library_api.py:101`）。
- 库装在 profile 内、与应用安装分离；应用更新不覆盖显式安装的库（技术报告 §3.7）。

不管：算子与 Reader 的声明格式（算子 SDK 协议）、目录索引与文档生成（算子目录协议）、
资产库的内容与下载节奏——本协议只在依赖声明处引用资产库。

## 2. 术语

- **库**：具名算子集合，可多库并存；`install_library` 的文档串写明
  "Libraries are branches, not replacements"（`operon/library_install.py:1098`）。
- **算子**：`kind` 为 `operator` 的声明；Reader 是其对偶的 `reader`。
- **包**：安装单元，见 `PackageDescriptor`（`operon_sdk/protocol.py:128`）；算子身份不随来源改变。
- **切片**：一次运行的最小分发集，由冻结图切出（技术报告 §3.7）。
- **依赖**：PEP 508 串；算子级为 `descriptor.dependencies`，包级为 `PackageDescriptor.dependencies`。
- **`library-v<version>` 标签**：库的发布标签，与库版本号对应（`README.md:140`）。
- **发布不可变性**：同名同版本制品字节不再改动，改内容必须换版本号。

## 3. 包布局

载荷根为 `operon_library/<name>/<version>/`（`operon/library_wheel.py:677`）：

- `manifest.json`（`:781`）；`descriptors/<id>.json`（`:714`）。
- `operators/<id>.py`、`operators/<id>.md`、`parameters/<id>.json`（`:695`、`:712`、`:702`）。
- `assets/<id>.asset-plan.json`；库根另有 `assets-plan.json`（`:707`、`:774`）。
- `sources/`：`src/task/step/steps/`、`src/reader/readers/`、`operon/builtin_packages.json`，
  可选 `operon/environments.json`（`:696`、`:736`、`:748`、`:770`）。
- dist-info：`METADATA`、`WHEEL`、`RECORD` 必需（`:81`），另含 `operon-library.json`（`:62`）。

`sources/` 即 `library/seed/` 的算子目录、sidecar 与模板路由。两条约束：不承载配置或运行期
数据（重数据走资产库）；安装期不导入实现（载荷由文件字节与 JSON 组装，
`operon/library_wheel.py:667`；实现字节到运行期才由加载器校验，`operon/packages.py:55`）。
空目录不能随 wheel 传递，安装期按固定路径补建（`operon/library_install.py:1084`）。

## 4. 元数据

- `manifest.json`：`format`=`operon.library.wheel`、`format_version`=1、`name`、`version`、
  `scope`（`library`／`operator`）、`operator`、`protocol_version`、`operators`、`readers`、
  `packages`（`name`／`version`／`origin`），见 `operon/library_wheel.py:642`。
- `operon-library.json` 为 wheel 元数据名（`:62`），安装期校验其 `format`（`:1080`）。
- 版本号须为合法 PEP 440（`operon/library_wheel.py:200`）；发布后不可变。
- 依赖：PEP 508 串列表（`operon_sdk/protocol.py:77`、`:128`）。
- 清单与摘要：`RECORD` 逐成员记账（`operon/library_wheel.py:803`、`:367`、`:149`）；
  安装另算整包 SHA-256（`operon/library_install.py:1075`）。

## 5. 安装

1. **识别**：`is_library_wheel`（`operon/library_wheel.py:431`）；`.zip` 回报 `wheel_required`，
   其它文件回报 `library_format_unsupported`（`operon/library_install.py:1111`、`:1116`）。
2. **校验**：`inspect_library_wheel`（`:1046`）查成员数、体积、压缩比上限（`:86`—`:90`），
   拒绝不安全成员（`:243`）。
3. **解包到暂存**：`extract_library_wheel`（`:1298`）解到 profile 的 `staging/`（`:1076`—`:1080`）。
4. **重建契约**：`build_bundle` 用 `payload/sources` 重建 complete bundle 并读回 `library.json`
   （`:1086`—`:1088`）。
5. **原子落位与登记**：`_install_complete_bundle`（`:978`）调用 `install_bundle`（`:983`）。

冲突按全局唯一判定（算子/Reader ID、发行名、顶层模块；`LibraryConflict`，`:64`、`:427`）；卸载走
`uninstall_library`（`:1238`）；已核实失败码只有 `wheel_required`、`library_format_unsupported`，其余待定。

## 6. 切片

- 装什么由图决定：切片只装被引用的算子（技术报告 §3.7）。
- wheel 支持 `scope=operator` 的单算子切片（`:68`），本地 helper 一并收（`:477`）。
- 切片内算子与资产条目须自洽：`assets-plan.json`、`<id>.asset-plan.json`；注册期以
  `asset_plan_incomplete` 拒绝缺项（`operon/registry.py:82`）。
- 平台 `requires` 五项（`slot_abi`、`capsule_schema`、`platforms`、`python_tags`、
  `sdk_generation`）在 wheel 元数据里尚无逐项字段——待定。

## 7. 未定条款

1. `library-v<version>` 标签与 `manifest.json` 版本的绑定只靠发布脚本，无 schema 级校验；
   `library/release.json`（2.6.24）与 `library/pyproject.toml`（2.6.19）当前不一致（报告 §3.8）。
2. `requires` 五项在 wheel 元数据中的字段名、取值域与必填性。
3. 资产条目的摘要算法与 `assets-plan.json` 的稳定性契约（安装期 `inject_assets=False`）。
4. 共享依赖的确定性准备与失败清理：`_ensure_shared_dependencies`（`operon/library_install.py:814`）。
5. 多库并存时顶层模块冲突是否允许显式改名。
6. `replace=True` 覆盖同名库时旧分支与旧归档的保留／回收策略。
7. 卸载对共享依赖的回收责任归属。
8. wheel 与 SDK 代际（`sdk_generation`）的兼容矩阵与拒绝码。
