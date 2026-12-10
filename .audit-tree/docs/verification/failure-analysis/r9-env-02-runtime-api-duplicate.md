# r9-env-02 — 安装包内两份 `src`/`operon` 副本内容不一致，r9 不能作为验收轮

- 日期：2026-12-08
- 轮次：r9（本地 `clean-r9`，payload `19fdcd04f75b`，端口 53970）
- 判定来源：release-guard 终审（r9 不能作为发布验收）+ 复核
- 分类：`environment`（打包/运行时副本装配缺陷），不是算子语义缺陷

## 1. 现象

release-guard 静态核对 r9 载荷发现两份不一致的应用源码：

| 文件 | 版本目录 `src/...` | `runtime/python/Lib/site-packages/src/...` |
| --- | --- | --- |
| `src/web/resource_api.py` | `77237c58…`（含平台 unsupported 修复） | `51f96657…`（旧） |
| `src/web/environment_api.py` | `f119b95e…`（含 prepare skipped 修复） | `68047b52…`（旧） |
| `operon/environment_install.py` | `b6719372…`（含 force 参数） | `9cfb3cbc…`（旧） |

同时 r9 的运行环境下有本机补丁（`versions/5.12.78-19fdcd04f75b/operon/environment_install.py:52` 的 `('local-r9','http://127.0.0.1:8891/whl')`、`:2008-2010` 的 `WHEELHOUSE_FALLBACK`，以及同版本目录 `library/environments.json` 里 core 的 `torch_cpu:false`/`torch==2.15.0`）。guard 据此裁定：r9 上任何断言都不能代表 5.12.78 的可发布状态。

## 2. 根因链（4.3）

1. `scripts/package_release.py:120` 把 `--runtime` 指向的目录整体复制为 `runtime/python`（即 `D:/OperonBuild/runtime-2642/Lib/site-packages` 才是被复制的真实 site-packages）。
2. 版本目录里的 `src/`、`operon/`、`scripts/` 由构建脚本从仓库工作树复制，带 2.6.24 修复。
3. 我在修环境问题时把 repo 的 `src`、`operon`、`scripts`、`operon_sdk` 同步到了 **`runtime-2642/python/Lib/site-packages`**（一个不存在的嵌套 `python/` 目录，是我先前误创建的），而不是 `runtime-2642/Lib/site-packages`。
4. 于是 r10 第一次构建的 zip 里出现三份副本：版本目录（新）、`runtime/python/Lib`（旧）、`runtime/python/python/Lib`（新，但这不是运行时会加载的路径）。运行时实际加载的是版本目录（`scripts/desktop_server.py` 的 `CODE_ROOT`），所以功能上"碰巧正常"，但包内出现两个版本，验收不可信。

## 3. 最小复现

```
python - <<'PY'
import zipfile, hashlib
z = zipfile.ZipFile('D:/OperonBuild/dist-r10/Operon-Studio-v5.12.78-Windows-x64.zip')
for n in z.namelist():
    if n.endswith(('src/web/resource_api.py', 'src/web/environment_api.py', 'operon/environment_install.py')):
        print(n, hashlib.sha256(z.read(n)).hexdigest()[:16])
PY
```

修复前会看到同名文件多个 sha；修复后只应剩两份且 sha 相同（版本目录与 `runtime/python/Lib/site-packages`）。

## 4. 已实施的修复

1. 删除误建的 `D:/OperonBuild/runtime-2642/python/`。
2. 把 repo 的 `src`、`operon`、`scripts`、`operon_sdk` 同步到 **`D:/OperonBuild/runtime-2642/Lib/site-packages/`**（覆盖式），并逐个文件比对 sha：`resource_api.py`、`environment_api.py`、`environment_install.py` 均为 MATCH（`77237c58…`、`f119b95e…`、`b6719372…`）。
3. 重建 r10 载荷，新增打包后校验：zip 内同名文件只允许两份且 sha 相同、不允许 `runtime/python/python/` 嵌套目录。
4. 发布代码不包含本机 `WHEELHOUSE_FALLBACK`/`CUDA_INDEX_CATALOG` 补丁，也不包含 core 的 `torch_cpu:false` 改动；r10 的 `library/environments.json` 与 `runtime` 均来自仓库单树。

## 5. 修复后验证（r10）

- 包内 `runtime/python/Lib/site-packages/{src,operon,scripts}` 与版本目录同名文件 sha 全部一致（构建脚本断言）。
- `clean-r10` 从零安装、新 HOME、新 profile、端口 53971；S1 的"single bundled library"与"zero jobs"必须通过。
- 审计文档 `docs/verification/operator-audit-2.6.24.md` 记录 L0 静态审计 1190/1190 通过。

## 6. 为什么之前没发现

- 前几轮（r5–r9）都把"载荷能启动、接口能返回"当作通过，从未校验包内副本一致性；版本目录恰好是运行时实际加载的那份，症状被掩盖。
- `package_release.py` 的 audit 阶段对 `src/operon/scripts` 报 "Can't list" 警告，我把它当成噪音放过了——实际它正是副本装配阶段的信号，应当在构建脚本里改为硬失败。
- 同类问题在 r7 已出现（`runtime/python/Lib/site-packages/src/web/environment_api.py` 是旧副本），当时误判为"死副本、不影响运行"而没有修。

## 7. 后续约束

- 构建脚本必须校验：包内所有 `src/web/*.py`、`operon/*.py`、`scripts/*.py` 至多两份且内容一致；不一致直接失败。
- 任何本机安装副本的修改（wheelhouse、index 改写、环境 JSON）不得进入发布包；验收轮必须从干净的发布包从零安装。
- 同场景复验：修复后在 r10 上重跑 S1–S8，旧的 r9 证据全部标记 `superseded`。
