# REMOTE-CAPSULE-v1 (normative)

> **6.0.0 归并**：已并入「远程根交换协议」（operon.remote-root），作为胶囊交换分册。

Status: frozen at 2.5 (owner sign-off 2026-12-10, D19/D20). Companion to CAPSULE-MANIFEST-v1, RECEIPT-STATE-v1, SLOT-ABI-v1 and ASSET-MANIFEST-v1.

## 1. Transports (both channels already exist; no new HTTP endpoints)

- **Control channel** — short request/response over the existing framed RPC
  (`operon/remote/protocol.py`, `VERSION=1`), on its own connection so a multi-hour `run`
  cannot block cancellation (`remote/client.py` serial bridge is not used for control).
- **Data channel** — the existing `TransferStore` (`operon/remote/transfers.py`):
  `transfer_begin{sha256,size,max_bytes,expires_at}` -> `transfer_put(offset,bytes)` ->
  `transfer_store`. No 8 GiB single message; parts stay within the frame limit.

The capsule is an ordinary archive transferred as one or more resumable segments. Remote
`run` never receives a capsule through one JSON message.

## 2. Handshake and accept token

`capsule.accept` request: `{protocol_major, capsule_schema, slot_abi, required_sdk_sha256,
app_version, capsule_id, plan_sha256, archive_sha256, size, entries, required_assets[],
executor_tree_fp, node_id, expires_at}`. `executor_tree_fp` selects the executing tree
explicitly (the receiver must be that tree); `node_id` selects a compute node on it or is
empty for the whole-machine path. The executor answers with its own tree identity,
`tree_fp`, `app_version`, `slot_abi`, `slot_version`, `sdk_sha256`, `env_score`,
`compute_score` and the node list it published in `trees.json`; the owner never supplies
slots or interpreters. The receiver must already hold a slot whose `sdk/` tree hash equals
`required_sdk_sha256`; otherwise it answers `needs_slot` and never imports SDK code from the
capsule.
The receiver answers with a single-use token:

```
{token_id, capsule_id, plan_sha256, archive_sha256, size, max_segments,
 chunk_plan, expires_at, session_binding}
```

`session_binding = HMAC-SHA256(session_key, token_id || plan_sha256 || size)`; it is visible
to the caller but only verifiable by the peer holding the session key, on the same
authenticated session, single-tenant trusted remote. Tokens are consumed when the last
segment is stored; a second use is `accept_token_invalid`.

Reservation: before the first segment the receiver reserves `size` bytes and the inode
estimate in its quota ledger (persisted, swept by expiry). Over-quota ->
`reservation_conflict`.

### 2.1 Proxy execution and scores

A call is a proxy execution when the submitting application (the owner) is not the
executing tree. The owner fetches peer trees through the platform API (tree list with
`tree_fp`, `app_version`, `env_score`, `compute_score`, `nodes`) and submits
`capsule.accept` naming `executor_tree_fp` and optional `node_id`; the executor uses its
own slots, interpreter and asset store, never the owner's. When the owner does not name an
executor, it applies the order in design section 7.4 (highest `compute_score`, then
`env_score`, then most recent success).

`env_score` is `100 * ready/target` environments of that tree (0 when target is 0);
`compute_score` is the highest single-node headroom or the whole-machine headroom, 0–100,
computed from free CPU/memory/disk against the sandbox's declared needs. Scores are
published with the tree heartbeat and are advisory: the executor re-checks capacity
before accepting and answers `reservation_conflict` when the node is full.

Receipts produced by the executor carry `origin` = owner tree_fp, `executor` = executor
tree_fp, optional `node_id`, and the executor's signature; the owner filters by its own
`origin` and verifies the signature (RECEIPT-STATE-v1 section 2). The pool is an admission
service only: it validates capsules, schedules downloads/extraction through the executor,
allocates slots/queues, and serves status; it never executes tasks and its interpreter runs
management logic only.

### 2.2 Target set and local targets

The dispatch target set is every connected gateway union {self}. A target of self means local execution: no network packet is sent, and the root selects its best execution tree by slot ABI, version and capacity; the receipt returns along the same path. It is an ordinary target, not an error.

A tree only executes tasks the pool dispatches; it never runs a capsule on its own. The CLI, HTTP, UI and MCP capsule-run entries are all pool clients: the pool resolves the target and names the executor tree.

Local clients (Studio, CLI, legacy tree processes) may connect to their own pool gateway over loopback; trees remain gateway clients and never connect to each other directly.

Local self-dispatch is not a self-connection: it selects and executes a tree inside the same process and opens no network connection, so transport-level peer self-registration is a separate concern.

## 3. ADAPTIVE-TRANSFER-v1

1. Probe: `transfer_probe` returns a 1 MiB sample and the receiver's measured rate.
2. Plan: single stream when `size < 32 MiB`, measured rate < 4 MiB/s or RTT > 300 ms.
   Otherwise `segments = clamp(ceil(size / 64 MiB), 2, 8)` and
   `chunk = ceil(size / segments)`. The segment plan (including `segments`) is sealed in the accept token: the receiver
   allocates at most `max_segments` lanes and exactly `size` bytes. A plan that cannot
   satisfy both constraints is rejected before the first segment (`transfer_plan_invalid`),
   never by silently exceeding the frame limit.
3. During transfer, each open segment is sampled every 2 s. A segment below 30 % of the
   median rate for two consecutive samples, or with zero progress for 10 s, has its unread
   tail re-queued (`range` resume); the fastest idle lane picks it up. Lanes are closed when
   the remaining tail is smaller than 4 MiB.
4. Every segment is verified by sha256 at store time; the assembled archive by
   `archive_sha256`. A mismatch re-fetches only the failing segment.
5. Resume: the receiver persists a segment map; a resumed transfer reopens the missing
   ranges (`Range`/offset), never the whole archive.

Rationale and limits are documented from the NDM-style dynamic segmentation model:
2-4 lanes from slow start, more only when measured throughput is per-connection limited;
too many lanes lose to TCP slow start and per-IP throttling.

## 4. Extraction (adapts the existing safe-extract rules)

The receiver extracts into `tmp/<token_id>/` and only then atomically renames. Required:

- `CAPSULE-PATH-v1` (CAPSULE-MANIFEST-v1 section 5): NFC, casefold-unique, no reparse
  points, no links/devices/ADS; reject duplicates and PAX overrides;
- dirfd-relative `openat(O_NOFOLLOW)`, one component at a time; never `tar.extractall`;
- limits: entries <= 200,000; uncompressed <= 4x declared size; ratio <= 100; per-file
  <= 1 GiB; total <= `max_bytes` from the reservation;
- verify the extracted plan digest equals `plan_sha256`; a mismatch deletes the quarantine
  directory and fails `capsule_identity_mismatch`.

## 5. Return and content verification

The receiver recomputes and returns `{plan_sha256, content_sha256, tree_sha256,
receipt_events}` with the capsule. The sender MUST verify the returned plan digest equals
its original; a difference is `capsule_content_violation` and the capsule is quarantined
untrusted. A returned capsule is `trust:"returned"` and MUST NOT execute locally until the
user confirms and the plan digest matches the local identity record.

## 6. Cancel

`capsule.cancel{capsule_id, holder_id, epoch}` on the control channel. The holder writes
`cancel_requested` at its next safe point between steps and answers `cancelled` with the
capsule. No answer within 2x TTL -> `holder_lost`; the sender increments epoch and may
reclaim; the returned capsule is then `recovery_required` for local resume.

## 7. Asset entries required by the capsule

The capsule lists required asset ids only. The receiver resolves them from its own signed
`ASSET-MANIFEST-v1` entries; anything not in its manifest is `needs_assets` (never fetched
from a URL in the capsule). Hash of the sealed image is reported for the compatibility table
(matrix row `image sha`).

## 8. Compatibility gate (replaces build_id equality)

`capsule.accept` checks slot_abi / capsule_schema / remote_protocol majors and required
assets. App version differences are accepted with a warning and recorded as `executed_by`;
a remote protocol minor mismatch is accepted only if the feature set is a superset, and the
negotiated set is returned and recorded.

## 9. Errors

`accept_token_invalid`, `reservation_conflict`, `transfer_segment_mismatch`, `transfer_plan_invalid`,
`extraction_limit`, `capsule_path_rejected`, `capsule_identity_mismatch`,
`capsule_content_violation`, `needs_slot`, `needs_assets`,
`holder_lost`, `cancel_unsupported`.

## 10. Owner/executor queries and receipt transport

`env_score_query{requirement:{platforms[], interpreters[], dependencies[], resources[]}}`
-> `env_score_answer{tree_fp, env_score, missing[], computed_at}`. The executor computes the
answer from its own asset store at query time; the owner never caches it and never treats a
stale answer as a capability.

`receipt_delta{origin, executor, node_id, from_seq, to_seq, events[]}` is pushed
by the executor after each acknowledged batch; there is no separate slot-state message. The
owner verifies `signature` on every
event, keeps only `origin == owner.tree_fp`, records `to_seq` as its history cursor and
never reads the executor's receipt file.

Errors: `env_score_unsupported` (the candidate cannot evaluate the requirement),
`receipt_reader_not_executor`, and the errors of section 9.
