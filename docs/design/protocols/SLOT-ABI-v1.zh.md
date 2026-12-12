# 运行槽协议 v1（中文译本）

## 结构图

```
operators/<name>/<version>/
├── operator.json        声明：名称、版本、槽版本、参数 schema
├── implementation.py    入口实现
├── <name>.md            节点旁文档
└── operon-slot.json     槽：ABI 版本、输入/输出签名
```

> 中文译本；规范性以同名英文冻结件 `docs/design/protocols/SLOT-ABI-v1.md` 为准，语义等价。
> 冻结日期：2026-12-10　源文件 sha256：46209815e5bb52976c2c30797f6f69175cd020d116826b95bde4090389f39ab0
> 译者说明：代码标识、路径、字段名、错误码、摘要常量保持英文原样；章节号与英文件一一对应。

状态：冻结（owner 于 2026-12-10 签核，D6）。与 CAPSULE-MANIFEST-v1 配套。

## 1. 两个命名空间，永不合并

- **`operon_slot`** —— 槽运行时，随每个槽一起分发（`versions/<ver>-<tree_fp>/slots/<slot_abi>/<slot_version>/`）。它提供 `Step`、`Base`、`Form`、`FileArtifact`、`Context`、`StepError`、`Reader`、各编码器以及步骤请求/结果编解码。它按 `slot_abi` 冻结；它不是应用源码，禁止导入 `src.web.*`、`operon.web` 或任何 HTTP/UI 模块。
- **`sdk/`** —— 槽面向算子的代码切片：一个冻结的 `operon_sdk/`，加上为算子所使用的旧导入根（`src.core`、`src.core.forms`、`src.task.step.base`、`src.task.context`、`operon.*`）提供的兼容垫片。它随槽分发，属于受信任的应用代码；胶囊只声明 `sdk.required_sdk_sha256`（见第 5 节）。

槽宿主进程（`slot_main`）只导入 `stdlib` + `operon_slot`。它为每个步骤派生一个全新的解释器（`step_worker`），其 `sys.path` 依次为：`<slot>/operon_slot`、`<slot>/sdk`、`<environment>/Lib/site-packages`、`<environment>/lib/python3.11/site-packages`。应用的 `src/` 与 `operon/` 禁止出现在该路径中。

## 2. 导入允许清单

`step_worker` 安装导入钩子，记录步骤启动之后导入的每个顶层模块。允许：stdlib、`operon_slot`、`operon_sdk`、可在 `<slot>/sdk` 内解析的模块，以及来自已物化环境的模块。任何其他绝对导入（包括 `operon.*` 引擎模块与 `src.web.*`）都会使该步骤以 `slot_abi_violation` 失败。审计结果为一行回执（`state:"failed"`、`error_code:"slot_abi_violation"`）。

## 3. 步骤 I/O（STEP-IO-v1）

请求（JSON，stdin 或请求文件）：

```
{schema:"step-io/1", step_id, attempt, epoch, operator, params_path,
 inputs:[{name, path, sha256}], output_dir, memory_in}
```

结果：`{schema:"step-io/1", status, outputs:[{name, path, sha256, media_type}], memory_out, events:[{at, level, message}], error:{code,message,traceback}}`。

两种结构都是 `operon/env_worker.py` 中 `request/result` 的冻结形态；在 `operon/isolated_worker.py` 中发现的差异被废弃或包装，不会静默合并。

## 4. 文件系统暴露面

- `manifest.json`、`graph.json`、`params/**`、`inputs/**`、`sdk/**`、`operators/**` 以只读方式物化（0444/0555；Windows：只读属性 + 对槽用户拒绝写入的 ACL）。写入以 `EACCES` 失败；步骤之后的检查会记录任何哈希变化。
- `runs/<step_id>/` 是唯一可写的树；`tmp/` 按步骤隔离，并在成功后被清除。
- `memory.json` 是步骤产出的不可信数据：按 schema 校验，绝不作为续传判据，也绝不被信任用于重建决策状态。

## 5. SDK 切片（决策 D11，槽自有）

SDK 在每个应用发布上构建一次，由 `scripts/build_sdk_slice.py` 完成：它计算 `library/seed/operators/**` 的静态闭包，写出 `slots/<slot_abi>/<slot_version>/sdk/` 以及 `sdk/manifest.json`（`{slot_abi, slot_version, sdk_version, sdk_tree_sha256, shim_roots, files{path,sha256}}`）。该切片随槽分发，绝不进入胶囊。胶囊记录 `sdk.required_sdk_sha256`；槽计算自身 `sdk/` 的树哈希，若与该值不相等则以 `needs_slot` 拒绝该步骤。缺失或不匹配的要求都以 `needs_slot` 失败，绝不静默回退。该切片必须能在未检出应用的干净解释器上通过 `python -I -c "import sdk_closure_check"`，并且禁止包含 `src/web`、`operon/web`、`operon/dependencies.py` 或任何打开套接字/HTTP 的模块。已发布算子的导入若落在切片之外，将以 `sdk_slice_incomplete` 使库发布失败。

理由：如今算子会导入 `src.core.forms`、`src.task.context`、`src.task.step.base`；`operon_sdk` 的导出列表并不充分（审计 P0-01），因此槽自带精选切片及其垫片，库 CI 在没有应用 `src/` 位于 `sys.path` 的情况下对每个算子做导入检查。长期重放绝不在胶囊内嵌 SDK 代码：被固定的胶囊保留产出它的那一次槽构建的 `sdk_tree_sha256`，而该槽构建随应用发布一并保留（第 1 节）。槽构建已不存在的胶囊不可续传，会返回 `needs_slot`；它绝不会针对不同的 SDK 被静默重跑。

## 6. 平台声明

每个算子随附 `platforms.json`；`operators/**` 下的二进制必须按平台与 sha256 声明。若某步骤声明的平台不包含执行主机，则在物化之前以 `unsupported_platform` 失败。

## 7. 测试

- 审计夹具：一个干净的 venv + 胶囊运行所有已发布算子（共 20 个），且 `sys.path` 上没有应用检出。
- 导入审计：导入 `src.web.service` 的算子以 `slot_abi_violation` 失败。
- 只读：写入 `params/` 或 `inputs/` 的步骤失败；哈希不变。
- 双 ABI：`env_worker` 夹具与 `isolated_worker` 夹具对同一步骤产出相同的 STEP-IO-v1 结果。
