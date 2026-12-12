# ASSET-MANIFEST-v1 (normative)

> **6.0.0 归并**：已并入「胶囊与资产协议」（operon.capsule），本文件作为资产分册继续有效。

Status: frozen at 2.5 (owner sign-off 2026-12-10, D6). Companion to CAPSULE-MANIFEST-v1, RECEIPT-STATE-v1 and SLOT-ABI-v1.

## 1. Naming (removes the collision with the compute pool)

The offline asset store is **not** called "pool" in code, wire or docs. Reserved names:

- asset store on disk: `Operon-assets/` next to `APP_ROOT` (recommended) or
  `%LOCALAPPDATA%\Operon\assets`;
- HTTP capability: `assets` (`/api/v1/assets/...`), MCP: `operon_assets_*`;
- compute scheduler keeps `/api/pool` and `operon_pool_*`.

## 2. Signed manifest

```
{schema:"asset-manifest/1", key_id, seq, issued_at, expires_at, revoked_keys[],
 mirror_origin, entries:[entry]}
entry = {id, kind:"interpreter"|"dependency-set"|"resource", version,
         platform:"win-x64"|"linux-x64"|"darwin-arm64"|"any",
         size, sha256, urls:[{url, sha256, size}], unpack:"zip"|"tar.gz"|"none",
         requires:[asset-id], entry:"path", exec_bits:[paths], interpreter:{python:"3.11",
         abi_tag:"cp311", standalone:true, sha256}}
```

Rules: RFC 8785 JCS; duplicate keys rejected; `expires_at - issued_at <= 30 days`;
`seq` strictly increasing per key; manifest is immutable once published (a new seq).

Signature: Ed25519 over `ed25519-sign(JCS(envelope_without_signature))`; `key_id` names the
key. The application ships `assets/keys.json` (read-only, multi-key, rotation by `key_id`,
revocation by `revoked_keys`). Signing/verification adds one dependency to the runtime
(`cryptography`); the release gate CF-21 installs from the locked constraints and proves a
tampered manifest is rejected.

Anti-rollback: the installer keeps `assets/floor.json {seq,key_id}`; a manifest with
`seq < floor` is `manifest_stale`. Expired -> `manifest_expired`; unknown or revoked key ->
`manifest_key_unknown`. Mirror origins are allow-listed and pinned; a mirror may change host
but never bytes or signature.

## 3. Link and mode model (normative)

A resource entry may be materialized as a link instead of a copy:

```
links = [{path, target_sha256, mode:"symlink"|"copy"}]
```

- `mode` defaults to `copy`; `link` is only valid for `kind:"resource"` and only when the
  manifest declares it.
- A `symlink` target MUST resolve (after realpath) inside the asset store root for the
  platform. Escape, relative `..`, or a target outside the root is `asset_link_escape`.
- At materialization every link is verified: target exists, `sha256(target) ==
  target_sha256`, and the resolved path is under the root; failure is
  `asset_link_invalid` and no partial tree is published.
- Unlinking removes only the store reference; the host file is never deleted.
- CF-11 covers link escape; `tests/fixtures/protocols/CF-11/` carries the escaping and
  valid cases.

## 3. Entries

- **interpreter**: pinned standalone CPython build, `sha256` of the archive, no `uv` at
  execution time. Unpacked to `assets/interpreters/<id>/`; recorded in the environment lock
  as `interpreter_sha256`. `uv` may exist for development only; a runtime code path that
  invokes it is a CF-22 failure.
- **dependency-set**: a wheel/tree bundle with `wheels.json` (per-file sha), installed by
  the environment builder into a read-only layer; the lock records the bundle sha.
- **resource**: operator resources (`resources.json` entries), with mirror list and pinned
  sha; `resources/<id>/` materialised read-only.

## 4. Read-only materialisation and hygiene

Materialised asset roots are read-only (POSIX `chmod -R a-w`; Windows read-only attribute
plus ACL deny-write for the running user). After extraction the loader scans for
`.pth`, `sitecustomize.py`, `usercustomize.py`, and any `*.pth` content outside the declared
`exec_bits`; a hit without a manifest declaration is fatal (`asset_untrusted_content`).
An environment layer used by a step is hashed before use and compared with the lock.

## 5. Lifecycle and quota

Refcounts, not clocks: an asset is live while referenced by an environment lock, a running
lease, or a pinned capsule. GC only removes assets with zero references older than the
retention window, in that order; uninstall refuses to delete assets referenced by a running
lease (`asset_in_use`). Quotas: per asset-store byte cap and per-entry max size, with a
pre-download free-space check; ENOSPC mid-download leaves a resumable partial, never a
"valid" entry.

## 6. Errors

`manifest_signature_invalid`, `manifest_stale`, `manifest_expired`, `manifest_key_unknown`,
`asset_sha_mismatch`, `asset_untrusted_content`, `asset_readonly`, `asset_in_use`,
`asset_quota_exceeded`, `asset_uv_forbidden`.