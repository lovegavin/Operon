# INSTRUCTION-v1 (normative)

> **6.0.0 停用**：本协议被「邮箱计划类型」取代，保留为历史记录；新实现不得使用指令信封。

Status: frozen at 1 (owner sign-off 2026-12-11). Companion to PLAN-PUBLISH-v1.
This protocol was frozen after the 2.5 signatures; it is listed under
"Additional protocols" in PROTOCOL-STATUS.md and does not alter freeze.json.

## 0. One surface, no local/remote split

An instruction is issued to a **gateway**. `target_gateway` defaults to the
literal `current`, which the receiving gateway resolves to itself; any other
value names a gateway in that gateway's list. Whether the named gateway then
executes on its own tree or forwards is an internal routing detail: there is no
`target=self`, no `remote_*` verb and no peer-only API. Transport cost is a
hint, not a protocol branch.

## 1. A request, a one-shot response

An instruction is a small, one-off request. It is not a scheduled object, not a
subscription, and **not a receipt**. Issuing returns one response and ends the
interaction:

- the **plan** (`PLAN-PUBLISH-v1`) is the long-lived object: multi-version,
  latest pointer, digest-pinnable, TTL;
- the **instruction** is one request that references a plan version and is
  answered once;
- the **response** is that answer (`status`, `result_ref`, `error`);
- the **receipt** is produced only on the execution side, as a file under
  `runs/<run_id>/receipt.json`. A client MUST NOT treat the instruction response
  as a receipt, and an implementation MUST NOT invent a client-side receipt.

## 2. The request

```json
{
  "schema": "instruction/1",
  "op": "capsule.run",
  "plan_id": "3f1c.../capsule-run",
  "plan_sha256": null,
  "target_gateway": "current",
  "idempotency_key": "build-2026-12-11-a",
  "requested_by": "operator",
  "payload": {"capsule_id": "cap-0123456789abcdef"}
}
```

| field | required | rule |
| --- | --- | --- |
| `op` | yes | one of `asset.install`, `asset.query`, `capsule.pack`, `capsule.run` |
| `plan_id` | yes | `<tree_fp>/<scope>` (latest at execution) or `<tree_fp>/<scope>/<sha[:16]>` (pinned) |
| `plan_sha256` | no | full 64-hex digest; when set it must equal the resolved version, otherwise `plan_sha_mismatch` |
| `target_gateway` | no | `current` (default) or a gateway id/profile known to the receiving gateway |
| `idempotency_key` | no | 8-128 chars of `A-Za-z0-9._:-`; generated (`auto-...`) when omitted |
| `payload` | no | JSON object, canonical encoding at most 4096 bytes (4 KiB) |
| `requested_by` | no | free-form principal for audit |

The plan's `payload` carries the declarative content; the instruction payload
carries per-issue values and wins on key conflicts. An instruction MUST NOT be
used to smuggle a plan body: if the plan is missing or stale the instruction
fails, it never falls back to another plan.

## 3. Routing: gateway, then tree by slots

1. The gateway resolves `target_gateway`. `current` means itself; anything else
   must be a known gateway member (`gateway_unreachable` with the `known` list
   otherwise), which receives the same instruction minus the target.
2. On the executing gateway, the op's required plan scope is resolved:
   `asset.*` needs `asset`, `capsule.pack` needs `capsule-init`, `capsule.run`
   needs `capsule-run`.
3. The gateway selects a **tree** that reports the needed slot capability. Trees
   own slots (`versions/<ver>/slots/<abi>/<slot_version>/`); the gateway only
   records the slot inventory each tree reports and uses it for selection.
4. Routing always lands on a tree. The gateway never executes capsule or asset
   work itself.

Selection rules:

- **Runtime (`capsule.run`) never pins a version.** The capsule carries its own
  requirements (ecosystem slots, executables, network); the gateway picks a
  tree whose declared slots satisfy them, preferring the newest available slot
  version. A user can choose the gateway, not the tree and not the version.
- **Packing (`capsule.pack`) may pin a slot version**, because packing happens
  against a known target runtime, but it still **cannot pin a tree**: the
  gateway picks the tree that owns the requested slot version. When no tree
  matches, the error is `no_capable_tree` and its details carry the available
  slot versions; implementations MUST NOT silently degrade to another version.
- `asset.*` selects the tree that published the referenced asset plan.

## 4. Operations

| op | plan scope | version pinning | result |
| --- | --- | --- | --- |
| `asset.install` | `asset` | plan pinned or latest | installed/skipped/failure counts, `result_ref` `assets/<plan_id>` |
| `asset.query` | `asset` | plan pinned or latest | queried asset records |
| `capsule.pack` | `capsule-init` | plan pinned or latest; optional `payload.slot_version`, `payload.slot_abi` | built capsule digest, `result_ref` |
| `capsule.run` | `capsule-run` | plan pinned or latest; **never** a slot version | `run_id`, run status, `result_ref` `runs/<run_id>` |

The slot actually used is reported back as `slot: {slot_abi, slot_version}`;
when the op does not address one slot, `slots` (the selected tree's inventory)
is returned instead.

## 5. The response

Success:

```json
{
  "schema": "instruction/1",
  "status": "ok",
  "instruction_id": "ins-0123456789abcdef",
  "op": "capsule.run",
  "plan_id": "3f1c.../capsule-run/8d2e...",
  "plan_sha256": "<64 hex>",
  "gateway": "current",
  "tree_fp": "3f1c...",
  "slot": {"slot_abi": "operon.capsule/1", "slot_version": "2.1.0"},
  "result_ref": "runs/run-0123456789abcdef",
  "issued_at": "2026-12-11T09:00:00.000000+00:00",
  "result": {"run_id": "run-0123456789abcdef", "status": "succeeded"}
}
```

`result` is inlined only when its canonical encoding is at most 8192 bytes;
otherwise the response carries `result_omitted: true`, `result_bytes` and the
`result_ref` to fetch it. A receipt is never included.

Failure:

```json
{"schema": "instruction/1", "status": "error",
 "error": {"code": "plan_stale", "message": "...", "details": {}}}
```

## 6. Idempotency

- The gateway records each issued instruction under its `idempotency_key` for 24
  hours.
- Replaying the same key with the same effective request (op, plan id, pinned
  sha, target gateway, payload) returns the **same response**, including the same
  `instruction_id` and `result_ref`. It does not execute again.
- The same key with a different request is `idempotency_conflict`; the error
  details name the original `op`/`plan_id`/`issued_at`.
- Keys expire after 24 hours; after that the key is free again and a replay
  executes anew.

## 7. Errors

| code | meaning |
| --- | --- |
| `plan_not_found` | plan version unknown or revoked |
| `plan_stale` | plan version expired; publish again or pin another version |
| `plan_sha_mismatch` | pinned `plan_sha256` differs from the resolved version |
| `plan_scope_mismatch` | the plan's scope does not serve this op |
| `no_capable_tree` | no tree reports the needed slot; details list available slot versions |
| `gateway_unreachable` | the named gateway is not in the list or did not answer |
| `idempotency_conflict` | key reused for a different request |
| `instruction_payload_too_large` | payload canonical encoding exceeds 4 KiB |
| `operation_unknown` | `op` not in the operation set |
| `instruction_invalid` | malformed field or unusable capsule declaration |
| `instruction_failed` | the selected tree failed while executing |

HTTP transport: `200` success, `404` `plan_not_found`/`no_capable_tree`/
`gateway_unreachable`, `409` `plan_stale`/`idempotency_conflict`, `400` other
instruction errors. Error bodies are `{"error": {"code", "message", "details?"}}`.

## 8. Conformance

An implementation conforms when: issuing validates the plan before executing;
`current` resolves to the issuing gateway with no client-visible local/remote
special case; runtime selection never accepts a version pin while packing
accepts one and still refuses a tree pin; a missing capability produces
`no_capable_tree` with the available versions rather than a silent downgrade; a
replayed key returns the identical response for 24 hours; and the response is
never presented as a receipt.

## 9. Versioning

Additive fields may appear in later revisions; readers MUST ignore unknown
fields. Changing the operation set, the pinning rules or the idempotency window
requires a new protocol version.
