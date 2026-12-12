# GATEWAY-v1 (normative English text)

> **6.0.0 归并**：已并入「远程根交换协议」（operon.remote-root），作为发现/握手分册。

Status: draft, first implementation 2026-12-11; not frozen. This protocol is
listed under "Additional protocols" in `PROTOCOL-STATUS.md`; it is outside the
signed freeze set, does not change `freeze.json`, and awaits owner sign-off.

> The Chinese text `GATEWAY-v1.zh.md` is the primary authoring language; this
> English text is normative. The two are semantically equivalent; where they
> disagree, this file wins. This protocol defines only major version 1 of the
> gateway protocol and uses no product version numbers. Implementation:
> `operon/gateway.py`, `operon/gateway_serve.py`, `operon/gateway_app.py`. The
> plan and instruction HTTP semantics are shared verbatim with
> `src/web/pool_plan_api.py`.

## 0. Role and invariants

A **gateway** is the only network-facing entry of an installation root: it owns
the loopback listener, the read/write port of the plan store, and instruction
tree selection. Every installation root **always has a gateway role**. The role
is not the same thing as a long-running process: the process is started on
demand, retires when idle, and restarts after a crash, while the role itself
never disappears. There is no state in which "nothing is configured, therefore
there is no gateway".

Terms:

- **Installation root**: where this host's Operon is installed; it determines
  the data directory and configuration.
- **Gateway root**: `<admission>/managed-pool`, holding `gateway.json`,
  `gateway.lock` and `token`.
- **Pool**: `<admission>`, the layer that persists plans and instruction
  records.

### 0.1 Invariants

| ID | Invariant | Concrete rule | On violation |
| --- | --- | --- | --- |
| G1 | One gateway per root | Each installation root has exactly one gateway role; `gateway_command()` always returns a non-empty argv, defaulting to `[sys.executable, "-m", "operon", "gateway", "serve"]` | The configuration layer rejects an empty command; this is a contract error, not a runtime state |
| G2 | Single instance | At most one process per gateway root; `gateway.lock` serializes `ensure_gateway`, `gateway.json` records pid/pgid | A second concurrent call returns the same pid and does not spawn a second process |
| G3 | Stateless | Plans live in the PlanStore, run state lives in trees; a restart loses neither | The gateway must not keep authoritative state only in memory or process-private files |
| G4 | Persistent identity | `root_fp = "gw-" + sha256(absolute gateway root path)[:32]`, derived from the directory and stable across restarts; a fresh `instance_id` per start | Clients use `root_fp` for "same root" and must never use `instance_id` |
| G5 | Loopback only | `bind_host ∈ {127.0.0.1, localhost, ::1}`; anything else is `gateway_config_invalid` | The gateway refuses to start; there is no "be careful" override |
| G6 | Trees never listen | Execution trees, Studio and the CLI never open a listening port; only the gateway owns the network surface | Clients find the gateway only through `gateway.json` |
| G7 | Start on demand, retire when idle | `ensure_gateway` runs before every access; the watchdog retires the process after `idle_seconds` idle | Retirement only deletes the process record (`state: stopped`); G1 still holds |

A failed `ensure_gateway` (the process cannot start) returns a stable error code;
callers may keep serving and retry later. Failure does not change the fact that
the root has a gateway role; it only says no usable instance exists right now.

## 1. Identity and handshake

### 1.1 Handshake

```
GET /api/gateway/handshake
200 application/json
```

```json
{
  "schema": "operon.gateway/1",
  "root_fp": "gw-4f0c8f2a1d3b5c6e7f8091a2b3c4d5e6",
  "instance_id": "9c1f0e7d6a5b4c3d2e1f0a9b8c7d6e5f",
  "started_at": "2026-12-11T09:00:00.000000Z",
  "protocol_major": 1,
  "protocols": {"plan-publish": 1, "instruction": 1},
  "capabilities": []
}
```

| Field | Type | Meaning | Stable across restarts |
| --- | --- | --- | --- |
| `schema` | string | Always `operon.gateway/1` | yes |
| `root_fp` | string | Persistent fingerprint of the gateway root: `gw-` plus 32 lowercase hex | yes |
| `instance_id` | string \| null | Random identity of this process; `null` when no instance runs | no, new per start |
| `started_at` | ISO-8601 string \| null | When this instance started serving (UTC, microseconds, `Z`) | no, new per start |
| `protocol_major` | integer | Protocol major; `1` in this revision | yes |
| `protocols` | object | Method families and their majors: `plan-publish`, `instruction` | yes |
| `capabilities` | array | Reserved extension list; empty in v1 | yes |

The handshake is a read-only identity query: it publishes no plan, issues no
instruction and does not change instance identity. Handshake and health are
client activity and postpone idle retirement (`touch`), but retirement does not
change the fact that the root still has a gateway role.

### 1.2 Identity rules

- Moving or renaming the gateway root changes `root_fp`; that is a new identity
  and clients must re-associate.
- `instance_id` is for observing "is this the same process"; it must not be
  written into plans, instructions or cache keys.
- A process restart (crash, idle retirement, drain) may change `instance_id`,
  `started_at` and the port; `root_fp`, plans and instruction records do not
  change.

## 2. Transport and authentication

### 2.1 Address source

- The gateway advertises itself only through `gateway.json`: `bind_host`,
  `port`, `base_url` (`http://<bind_host>:<port>`). Clients re-read it before
  each operation and never cache the port across an instance restart.
- `port = 0` asks the kernel for an ephemeral port; after a successful bind,
  `operon gateway serve` writes the actual port back atomically.
- With nothing configured the default is `127.0.0.1:0`.
  `OPERON_GATEWAY_COMMAND` or the profile key `pool.gateway_command` may
  override the launch argv but cannot cancel the gateway.

### 2.2 Bind restriction

- The gateway must bind a loopback address: `127.0.0.1`, `localhost` or `::1`.
- `0.0.0.0`, `::`, a LAN/public address, or a non-loopback `bind_host` in
  `gateway.json` is `gateway_config_invalid`; the gateway refuses to start.
- v1 defines loopback TCP only. A Unix domain socket is a reserved transport,
  not implemented; if it is added, it must still be reachable only from this
  host and must not create an external listener.
- The gateway does not terminate TLS, does not proxify and does not listen on
  external interfaces. Cross-host transfer belongs to the REMOTE side of peer
  gateways (`REMOTE-CAPSULE-v1`) and is out of scope here.

### 2.3 Authentication

| Request class | Header | Rule |
| --- | --- | --- |
| Publish/issue/revoke | `x-pool-token: <token>` | Constant-time comparison with `<gateway root>/token` (mode `0600`); a match passes |
| Publish/issue/revoke (owner session) | `x-studio-token: <token>` | Accepted only when the application holds an owner-session token; equivalent to the local owner |
| `POST /api/gateway/drain` | `x-pool-token` | Pool token only; owner session not accepted |
| Read plans, handshake, health | none | Readable over loopback; v1 does not add tokens to reads |

- A missing or wrong credential returns HTTP 403; clients must not retry or fall
  back to an anonymous write.
- The token appears only in a request header; it is never logged, never placed
  in `gateway.json` and never put in a URL.
- No write may skip the token check because the request came from loopback.

## 3. Methods

Method names are protocol verbs; HTTP is only a binding. **There is exactly one
implementation**: `mount_pool_plans` in `src/web/pool_plan_api.py`; the gateway
and Studio mount the same code. `operon/gateway_app.py` adds only identity,
health and drain. This protocol does not restate plan objects, TTL or
idempotency rules; they are defined by `PLAN-PUBLISH-v1` and `INSTRUCTION-v1`.

| Method | HTTP | Auth | Success |
| --- | --- | --- | --- |
| `plan.publish` | `POST /api/pool/plans` | write | `201` plan record, including `payload` |
| `plan.list` | `GET /api/pool/plans?tree=&scope=&include_stale=` | read | `200 {"plans": [brief], "latest": brief \| null}` |
| `plan.get` | `GET /api/pool/plans/{tree_fp}/{scope}/{sha}` | read | `200` plan record, including `payload` |
| `plan.revoke` | `POST /api/pool/plans/{tree_fp}/{scope}/{sha}/revoke` | write | `200` revoked record (`revoked_at` non-null) |
| `instruction.issue` | `POST /api/pool/instructions` | write | `200` instruction response envelope |
| `health` | `GET /api/gateway/health` | read | `200` handshake fields plus `"state": "ready" \| "draining"` |
| `drain` | `POST /api/gateway/drain` | pool token | `200 {"draining": true, "root_fp": ...}` |
| `handshake` | `GET /api/gateway/handshake` | read | see §1 |

### 3.1 `plan.publish`

Request body:

```json
{
  "tree_fp": "3f1c...",
  "scope": "asset",
  "payload": {"assets": [], "slots": {}},
  "created_by": "tree",
  "ttl_seconds": 604800,
  "notes": ""
}
```

- `payload` may also be a JSON string (the `content` field); the server parses it
  into an object and takes the same path.
- Republishing identical content is idempotent: it returns the existing record
  and creates no second version. Republishing an identical revoked version is
  refused.
- The response is the full plan record: `schema`, `plan_id`, `tree_fp`,
  `scope`, `plan_sha256`, `created_at`, `created_by`, `expires_at`, `notes`,
  `revoked_at`, `payload`, plus the read-time `stale`/`latest` decorations.

### 3.2 `plan.list` / `plan.get`

- `plan.list` may omit `tree` and `scope`; omitting them lists briefs across all
  trees/scopes. Expired records appear only with `include_stale=true`.
- `plan.get` requires the full 64-character lowercase-hex `sha`; the short sha
  in `plan_id` is for display only. With `include_stale=true`, expired/revoked
  records are still returned for audit and rollback.
- A `brief` carries: `plan_id`, `tree_fp`, `scope`, `plan_sha256`, `notes`,
  `created_at`, `created_by`, `expires_at`, `revoked`, `stale`, `latest`.

### 3.3 `plan.revoke`

- `revoked_at` is written once; a revoked record stays on disk, is never
  `latest` again and is never accepted by an instruction.
- Revoking the latest version moves the pointer back to the next-newest
  non-revoked version; `latest` is `null` when none remains.
- Revoking the same version twice is idempotent and returns the existing record.

### 3.4 `instruction.issue`

Request body:

```json
{
  "op": "run",
  "plan_id": "3f1c.../asset/8d2e...",
  "plan_sha256": "<64 hex>",
  "gateway": "current",
  "idempotency_key": "ins-20261211-0001",
  "payload": {},
  "requested_by": "user"
}
```

- `gateway` defaults to the literal `current`, which the receiving gateway
  resolves to itself; naming a peer forwards the instruction through that
  gateway with unchanged semantics.
- Success response:

```json
{
  "schema": "instruction/1",
  "status": "ok",
  "instruction_id": "ins-1a2b3c4d5e6f7a8b",
  "op": "run",
  "plan_id": "3f1c.../asset/8d2e...",
  "plan_sha256": "<64 hex>",
  "gateway": "current",
  "tree_fp": "3f1c...",
  "slot": {"slot_abi": "...", "slot_version": "..."},
  "result_ref": "run/...",
  "issued_at": "2026-12-11T09:00:00.000000Z",
  "idempotency_key": "...",
  "result": {}
}
```

- When the result exceeds the inline limit, `result` is omitted and the response
  carries `result_omitted: true` plus `result_bytes`; `result_ref` still
  resolves.
- The same idempotency key and fingerprint replay the same response for 24
  hours; the same key with a different fingerprint returns
  `idempotency_conflict` (HTTP 409).

### 3.5 `health`

Returns every handshake field plus `state`:

- `ready`: accepts new requests;
- `draining`: drain accepted, no new instructions, waiting for exit.

`health` does not replace `handshake`: clients judge compatibility from
`handshake`'s `schema`/`protocol_major` and availability from `health`'s `state`.

### 3.6 `drain`

- Only the pool token may trigger it.
- Effect: mark the instance `draining`, stop accepting new plan/instruction
  writes, wait briefly, then exit cleanly and delete the `gateway.json` record.
- Drain is an operational action, not "turning the gateway off". The root still
  has a gateway role; the next `ensure_gateway` starts a new instance.

## 4. Lifecycle

```
no process
  │ ensure_gateway (inside the lock)
  ▼
starting ── uvicorn ready + mark_serving ──► ready
  │                                           │
  │ crash/killed                              │ idle expired and busy_check false
  ▼                                           ▼
stale record ── next ensure/status cleans ──► stopped (record deleted, role remains)
                                              ▲
ready ── POST /api/gateway/drain ──► draining ┘
```

- `starting`: `gateway.json` already holds pid/command/start time, but the
  instance has not called `mark_serving`; `handshake` reports
  `instance_id: null`.
- `ready`: `mark_serving` writes the fresh `instance_id`, the actual port and
  `state: "ready"`.
- `draining`: entered only through `drain`; the exit path is the same as SIGTERM
  (delete the record, close the listener).
- `stopped`: the record is deleted. No process exists, but G1 and G4 still hold;
  `operon pool gateway status` always reports `configured: true`, `ready: true`,
  with `running: false`.
- Idle retirement: the watchdog checks every
  `min(max(idle/4, 0.05), 5.0)` seconds and retires only after `idle_seconds` of
  inactivity and only when `busy_check()` is false; a true busy check calls
  `touch` and extends the lease. The reason is `idle`, not "the gateway was
  cancelled".
- Crash recovery: when the pid is gone, the next `ensure_gateway`/`status`
  clears the stale record and starts a new instance inside the lock; the new
  `instance_id` is returned.
- The single-instance rule is enforced inside the lock: concurrent
  `ensure_gateway` calls spawn exactly one process; the others observe
  `running: true` and reuse the same pid.
- Manual stop (`stop_gateway`) differs from drain: it terminates immediately and
  cleans the record, while drain waits for a graceful exit. Neither changes the
  fact that the root has a gateway role.

## 5. Error codes

### 5.1 Error envelope

Plan/instruction HTTP errors share this shape:

```json
{"error": {"code": "plan_not_found", "message": "...", "details": {"tree_fp": "..."}}}
```

The instruction path uses the `instruction/1` envelope:

```json
{"schema": "instruction/1", "status": "error",
 "error": {"code": "plan_stale", "message": "...", "details": {}}}
```

`code` is the stable identifier; `message` is for humans; `details` is optional
diagnostics and never carries credentials.

### 5.2 Gateway-level codes

| Code | Typical HTTP | Meaning | Implementation status |
| --- | --- | --- | --- |
| `gateway_unavailable` | 503 (client boundary) | No usable instance right now (ensure failed, crash recovery); retry later | reserved: client-boundary code; `ensure_gateway` currently raises `gateway_spawn_failed` / `gateway_exited` / `gateway_unverified` |
| `gateway_busy` | 409 / 429 | Instance busy (draining, concurrent spawn, busy check refusing retirement) | reserved: not enabled in v1 |
| `gateway_protocol_mismatch` | 400 / 409 (client) | Handshake `schema` or `protocol_major` incompatible with the client | reserved: clients are required to reject; enforcement not yet implemented |
| `gateway_auth_required` | 401 / 403 | Write request missing or carrying a wrong credential | reserved: the write path currently returns HTTP 403 + `detail`, not this envelope |
| `gateway_config_invalid` | 400 (CLI non-zero exit) | Non-loopback bind, out-of-range port, invalid address | implemented: `validate_bind_host`, `serve_address` |
| `gateway_unverified` | 409 (process boundary) | pid is alive but cannot be proven to be this gateway; reuse/kill refused | implemented |
| `gateway_spawn_failed` | 503 (process boundary) | The child process cannot be created (`OSError`) | implemented |
| `gateway_exited` | 503 (process boundary) | The child exited immediately after start | implemented |

### 5.3 Plan/instruction codes

| Code | HTTP | Meaning |
| --- | --- | --- |
| `plan_not_found` | 404 | Version absent, or revoked without `include_stale` |
| `plan_stale` | 409 | Version expired; use `include_stale` or republish |
| `plan_too_large` | 413 | Plan body exceeds the limit |
| `plan_invalid` | 400 | Missing field, invalid `tree_fp`/`scope` |
| `plan_sha_mismatch` | 400 | Supplied digest does not match the content |
| `idempotency_conflict` | 409 | The same idempotency key was reused for a different instruction |
| `no_capable_tree` | 404 | No tree in the pool satisfies the implementation/asset requirement |
| `gateway_unreachable` | 404 | The target peer gateway is unknown or unreachable |
| `instruction_invalid` | 400 | Invalid instruction structure, `op` or payload |
| `instruction_payload_too_large` | 400 | Instruction payload exceeds 4 KiB |
| `instruction_failed` | 400 | The target tree failed; the gateway returns no traceback |

## 6. Version negotiation and upgrades

- `schema` is the protocol identity; in v1 it is always `operon.gateway/1`, and
  `protocol_major` is its numeric mirror.
- Client rules:
  1. `schema != "operon.gateway/1"` and `protocol_major != 1` → reject with
     `gateway_protocol_mismatch`;
  2. same `schema` with unknown fields → ignore them (forward compatibility);
  3. a required method missing from `protocols` → treat it as unsupported; do
     not guess and do not fall back to an older surface;
  4. a changed `instance_id` does not discard plan state; only a changed
     `root_fp` means a different root.
- Server rules:
  1. new optional fields and new `protocols` members are minor changes and do
     not raise the major;
  2. changing the meaning of an existing field, the method set,
     authentication or bind rules is a breaking change: raise the major and
     publish a new `schema` (`operon.gateway/2`) with a new protocol document;
  3. the server must not silently downgrade semantics for older clients; it
     reports a code instead.
- Upgrade flow: upgrade the binary → let the old instance drain or exit → the
  next `ensure_gateway` starts the new instance. Plans, instructions and
  `root_fp` survive the upgrade; `instance_id` changes by definition.
- Documentation tracks implementation: every change to this protocol updates the
  Chinese and English texts together. This protocol is not part of
  `freeze.json`; publishing it requires recording its status in
  `PROTOCOL-STATUS.md`, not re-signing the frozen set.

## 7. Security boundary

- **Loopback only**: the bind address is validated at startup; a non-loopback
  configuration fails outright with no per-run exception. No gateway listener
  exists outside loopback, so external requests cannot reach it directly.
- **Trees never listen**: execution trees open no port; the gateway is the only
  HTTP surface. Studio and the CLI are clients and neither need nor should have
  a listener.
- **Writes need credentials**: every write method and drain requires the pool
  token or an owner session. Anonymous read access inside loopback is a
  deliberate trade-off (same-host processes already share filesystem
  permissions).
- **Minimal credential exposure**: the pool token file is `0600`, travels only
  in a request header, and is never logged, stored in `gateway.json` or placed
  in a URL.
- **No arbitrary forwarding**: the gateway forwards instructions only under the
  tree-selection/peer semantics of `INSTRUCTION-v1`; it is not a general reverse
  proxy, an arbitrary URL egress or a file-reading interface.
- **Same-host threat model**: v1 treats the host account boundary as the
  security boundary. A malicious same-host process can probe loopback but
  cannot write without the token. On a multi-user host, treat the token as a
  local credential and do not distribute it.
- **Explicitly out of v1 scope**: TLS, remote gateway discovery, read
  authentication, multi-tenant quotas and signed audits. Needing one of these
  requires a new major or a separate protocol and does not change G1–G7.

## Appendix: implementation map

| Concern | Code |
| --- | --- |
| Always-present command, ensure, status, watchdog | `operon/gateway.py` |
| Loopback listener, uvicorn, SIGTERM, record lifecycle | `operon/gateway_serve.py` |
| Handshake/health/drain routes | `operon/gateway_app.py` |
| Plan/instruction HTTP semantics (single implementation) | `src/web/pool_plan_api.py` |
| CLI entry | `operon/cli.py` (`operon gateway serve`, `operon pool gateway status`) |
