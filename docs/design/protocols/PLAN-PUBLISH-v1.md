# PLAN-PUBLISH-v1 (normative)

> **6.0.0 停用**：计划不再单独发布，作为胶囊/资产输入进入邮箱，保留为历史记录。

Status: frozen at 1 (owner sign-off 2026-12-11). Companion to INSTRUCTION-v1.
This protocol was frozen after the 2.5 signatures; it is listed under
"Additional protocols" in PROTOCOL-STATUS.md and does not alter freeze.json.

## 0. One surface, no local/remote split

A plan is published to a **gateway**. Every verb below addresses a gateway; the
`gateway` field defaults to the literal `current`, which the receiving gateway
resolves to itself. A peer gateway is just another member of the gateway list.
There is no `target=self`, no `remote_*` verb and no second API for peers:
transport cost differs, protocol semantics do not.

The **tree** owns the plan. The gateway never authors plan content; it records
the slot and asset declarations that each tree publishes (`tree_fp`), and serves
them back to instructions.

## 1. The plan object

```json
{
  "schema": "plan/1",
  "plan_id": "3f1c.../asset/8d2e...",
  "tree_fp": "3f1c...",
  "scope": "asset",
  "plan_sha256": "<64 lowercase hex>",
  "created_at": "2026-12-11T09:00:00.000000+00:00",
  "created_by": "tree",
  "expires_at": "2026-12-18T09:00:00.000000+00:00",
  "notes": "",
  "revoked_at": null,
  "payload": {"assets": [], "slots": {}}
}
```

- `plan_id` is `<tree_fp>/<scope>/<plan_sha256[:16]>`. The short id names a
  version; the full sha is always available as `plan_sha256`.
- `payload` is the declarative body. Its shape is defined by the scope; this
  protocol fixes only the envelope, the size limit and the digest.
- `stale` (boolean) is computed at read time: `expires_at` is set and is not in
  the future. It is never stored as authoritative state.
- `revoked_at` is set once; revoked versions remain readable for audit but are
  never selected as `latest` and are never accepted by an instruction.

### 1.1 Scopes

| scope | declared by | consumed by |
| --- | --- | --- |
| `asset` | tree | `asset.install`, `asset.query` |
| `capsule-init` | tree | `capsule.pack` |
| `capsule-run` | tree | `capsule.run` |

An instruction op maps to exactly one scope; issuing an instruction against a
plan of another scope is `plan_scope_mismatch`.

## 2. Identity, versions and the latest pointer

- Versions are content-addressed: `(tree_fp, scope)` may hold **many** versions
  at once, one file per `plan_sha256`. Publishing content that already exists is
  idempotent and returns the stored record.
- `latest` is a pointer inside `(tree_fp, scope)`: the most recently published
  live version, by `created_at`. Revoking or expiring the pointed version moves
  the pointer back to the newest remaining live version; if none remains the
  pointer is removed and `GET` without a sha reports `plan_not_found`.
- `latest` is a convenience, not a pin. An instruction SHOULD pin
  `plan_sha256` when it must not drift; it MAY name the logical id
  `<tree_fp>/<scope>` to mean "the version that is latest when the gateway
  executes".

## 3. `publish`

Request: `tree_fp`, `scope`, `payload` (object), optional `ttl_seconds`,
`plan_sha256`, `notes`, `created_by`.

- The gateway computes `sha256` over the canonical JSON encoding of `payload`
  (UTF-8, sorted keys, no whitespace) and stores the version under that digest.
- If `plan_sha256` is supplied it MUST equal the computed digest, otherwise
  `plan_sha_mismatch`.
- `ttl_seconds = 0` (or omitted with the gateway default of 0) means "no
  expiry". Positive values set `expires_at = created_at + ttl`.
- Re-publishing identical content for the same `(tree_fp, scope)` returns the
  existing record; re-publishing a revoked version is `plan_revoked`.
- Publishing is the tree's right: the gateway accepts it only from an
  authenticated tree or a pool token and MUST NOT synthesise plan content.

## 4. `list` and `get`

- `list` filters by optional `tree_fp`, optional `scope`, and
  `include_stale` (default false). It returns versions plus the `latest`
  pointer for each `(tree_fp, scope)` group. Ordering is unspecified; clients
  sort by `created_at`.
- `get` addresses one version by `(tree_fp, scope, sha)` where `sha` is the full
  digest or its 16-hex prefix. Without `sha` it addresses `latest`.
- `get` of an expired version is `plan_stale` unless `include_stale` is set;
  `get` of an unknown version is `plan_not_found`.
- Reads are anonymous and read-only: plans are as public as the gateway they
  were published on. No session, token or tree identity is required.

## 5. `revoke`

`revoke(tree_fp, scope, sha?)` retires one version (or `latest` when no sha is
given). Revocation is idempotent. The record stays on disk with `revoked_at`,
is excluded from `latest`, and any instruction pinned to it fails with
`plan_not_found` (the plan is gone, not merely stale).

## 6. Expiry

- Expiry is derived, not written: a version is stale once `expires_at <= now`.
- `expire` (maintenance) sweeps stale versions and repairs dangling pointers; it
  returns the retired `plan_id` list. Running it is optional — readers and
  instruction issuing already treat stale versions as stale.
- An instruction pinned to a stale version fails `plan_stale` and MUST NOT fall
  back to another version. The remedy is explicit: publish again, or issue a new
  instruction against the current version.

## 7. Limits and validation

- `payload` MUST be a JSON object and its canonical encoding MUST be at most
  262144 bytes (256 KiB); larger is `plan_payload_too_large`.
- `tree_fp` and `scope` MUST match `[A-Za-z0-9][A-Za-z0-9._+-]{0,127}`; path
  separators, `.` and `..` are rejected (`plan_invalid`).
- `plan_sha256`, when supplied, MUST be 64 lowercase hex.
- Numbers MUST be finite; NaN/Infinity are rejected by the canonical encoder.

## 8. Errors

| code | meaning |
| --- | --- |
| `plan_not_found` | no such version, or it was revoked |
| `plan_stale` | the addressed version has expired |
| `plan_sha_mismatch` | supplied digest does not match the payload or the stored version |
| `plan_payload_too_large` | canonical payload exceeds 256 KiB |
| `plan_invalid` | malformed tree_fp/scope/sha or payload not an object |
| `plan_revoked` | publish attempted over a revoked version |

HTTP transport: `200` success, `404` `plan_not_found`, `409`
`plan_sha_mismatch`/`plan_revoked`, `400` the remaining plan errors. Error bodies
are `{"error": {"code", "message", "details?"}}`.

## 9. Conformance

An implementation conforms when: identical payloads produce identical
`plan_sha256` and idempotent publishes; several versions coexist per
`(tree_fp, scope)`; `latest` follows the pointer rules across publish/revoke/
expire; anonymous `list`/`get` work without credentials; and instructions can
pin a version by sha and observe `plan_stale` rather than a silent fallback.

## 10. Versioning

Additive fields may appear in later revisions; readers MUST ignore unknown
fields. Removing a field, changing a digest rule or changing pointer semantics
requires a new protocol version.
