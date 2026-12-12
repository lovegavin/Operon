# 资产计划协议 v1（中文译本）

> **6.0.0 归并**：已并入「胶囊与资产协议」（operon.capsule），本文件作为资产分册继续有效。

> 中文译本；规范性以同名英文冻结件 `docs/design/protocols/ASSET-MANIFEST-v1.md` 为准，语义等价。
> 冻结日期：2026-12-10　源文件 sha256：315154fbae7d51aa31fdcc7d6235a35c6ae574e2135d38d38ef572bcf393488f
> 译者说明：代码标识、路径、字段名、错误码、schema 关键字保持英文原样；章节号与英文件一一对应。

## 1. 命名（消除与计算池的冲突）

离线资产存储在代码、报文或文档中**不**称为“pool”。保留名称如下：

- 磁盘上的资产存储：`APP_ROOT` 旁的 `Operon-assets/`（推荐），或
  `%LOCALAPPDATA%\Operon\assets`；
- HTTP 能力：`assets`（`/api/v1/assets/...`），MCP：`operon_assets_*`；
- 计算调度器保留 `/api/pool` 与 `operon_pool_*`。

## 2. 带签名的清单

```
{schema:"asset-manifest/1", key_id, seq, issued_at, expires_at, revoked_keys[],
 mirror_origin, entries:[entry]}
entry = {id, kind:"interpreter"|"dependency-set"|"resource", version,
         platform:"win-x64"|"linux-x64"|"darwin-arm64"|"any",
         size, sha256, urls:[{url, sha256, size}], unpack:"zip"|"tar.gz"|"none",
         requires:[asset-id], entry:"path", exec_bits:[paths], interpreter:{python:"3.11",
         abi_tag:"cp311", standalone:true, sha256}}
```

规则：采用 RFC 8785 JCS；拒绝重复键；`expires_at - issued_at <= 30 days`；
`seq` 在每个密钥下严格递增；清单一经发布即不可变（变更须使用新的 `seq`）。

签名：对 `ed25519-sign(JCS(envelope_without_signature))` 进行 Ed25519 签名；
`key_id` 指定密钥。应用随附 `assets/keys.json`（只读、多密钥、按 `key_id`
轮换、按 `revoked_keys` 撤销）。签名/验签为运行时增加一个依赖（`cryptography`）；
发布门禁 CF-21 从锁定的约束完成安装，并证明被篡改的清单会被拒绝。

防回滚：安装器保留 `assets/floor.json {seq,key_id}`；`seq < floor` 的清单为
`manifest_stale`。已过期 -> `manifest_expired`；密钥未知或已撤销 ->
`manifest_key_unknown`。镜像源被列入允许列表并固定；镜像可以更换主机，但绝不能
更改字节或签名。

## 3. 链接与模式模型（规范性）

资源条目可以物化为链接而不是副本：

```
links = [{path, target_sha256, mode:"symlink"|"copy"}]
```

- `mode` 默认为 `copy`；`link` 仅对 `kind:"resource"` 有效，且仅当清单声明了它。
- `symlink` 目标必须（经 realpath 解析后）位于该平台的资产存储根目录内。逃逸、
  相对 `..` 或目标位于根目录之外均为 `asset_link_escape`。
- 物化时对每个链接进行校验：目标存在、`sha256(target) == target_sha256`、解析后的
  路径位于根目录下；失败为 `asset_link_invalid`，且不发布任何部分目录树。
- 解除链接仅移除存储中的引用；宿主文件永不删除。
- CF-11 覆盖链接逃逸；`tests/fixtures/protocols/CF-11/` 包含逃逸用例与合法用例。

## 3. 条目

- **interpreter**：固定版本的独立 CPython 构建，`sha256` 为归档文件摘要，执行时
  不使用 `uv`。解包到 `assets/interpreters/<id>/`；在环境锁中记录为
  `interpreter_sha256`。`uv` 可以仅用于开发；运行时调用它的代码路径属于 CF-22 失败。
- **dependency-set**：带 `wheels.json`（逐文件 sha）的 wheel/树捆绑包，由环境构建器
  安装到只读层；锁中记录该捆绑包的 sha。
- **resource**：算子资源（`resources.json` 条目），带镜像列表与固定 sha；
  `resources/<id>/` 以只读物化。

## 4. 只读物化与卫生

物化后的资产根为只读（POSIX `chmod -R a-w`；Windows 使用只读属性，并为运行用户
设置 ACL 拒绝写入）。解压后，加载器扫描 `.pth`、`sitecustomize.py`、
`usercustomize.py`，以及声明 `exec_bits` 之外的任何 `*.pth` 内容；未在清单中声明
即命中为致命错误（`asset_untrusted_content`）。步骤使用的环境层在使用前计算哈希，
并与锁比对。

## 5. 生命周期与配额

按引用计数而非时钟：资产在被环境锁、运行中的租约或固定 capsule 引用期间为存活。
GC 仅按上述顺序移除引用数为零且超过保留窗口的资产；卸载拒绝删除被运行中租约引用
的资产（`asset_in_use`）。配额：按资产存储的字节上限与按条目的最大大小，并在下载
前检查可用空间；下载中途出现 ENOSPC 会留下可续传的部分文件，绝不会留下“有效”条目。

## 6. 错误

`manifest_signature_invalid`, `manifest_stale`, `manifest_expired`, `manifest_key_unknown`,
`asset_sha_mismatch`, `asset_untrusted_content`, `asset_readonly`, `asset_in_use`,
`asset_quota_exceeded`, `asset_uv_forbidden`.
