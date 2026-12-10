# RECEIPT-STATE-v1 (normative)

Status: frozen at 2.5 (owner sign-off 2026-12-10, D19/D20). Companion to CAPSULE-MANIFEST-v1.

## 1. Files

- `<executor tree>/data/history/runs/<run_id>/events.log` — append-only JSONL, written
  only by the executing tree, and **readable only by the executing tree**. The owner never
  polls this file through the executor's HTTP surface; it never receives an unsolicited
  manager (REMOTE-CAPSULE-v1 §10).
- `<fixed-root>/workspace/sandboxes/<id>/.operon/control.json` — written by the owning application
  only: `{cancel_requested, epoch, reason, updated_at}`. Replaced atomically.
- `<executor tree>/data/history/runs/<run_id>/anchor.json` `{capsule_id, epoch, head_seq,
  head_sha256, holder, updated_at}`. The sandbox keeps only `control.json`. The
  capsule's `identity.json` record lives under
  `<fixed-root>/workspace/.studio/capsules/<capsule_id>/` (CAPSULE-MANIFEST-v1); it is
  not part of the receipt directory. Executor public keys live in
  `<fixed-root>/trees.json`.

## 2. Line schema

```
{v:1, seq, ts, epoch, origin, executor, node_id, executed_by, holder, step_id, attempt,
 state, input_sha256, output_sha256, tree_sha256, effect, prev_sha256, sha256, signature}
```

`sha256 = SHA256(JCS({v,seq,ts,epoch,origin,executor,node_id,executed_by,holder,step_id,
attempt,state,input_sha256,output_sha256,tree_sha256,effect,prev_sha256}) || prev_sha256)`.
`signature = base64(Ed25519(executor_private_key, JCS(the same line minus signature)))`;
the key pair is generated at tree install and the public key is published in `trees.json`
under the executor's `tree_fp`. `seq` starts at 1 and is contiguous; the first
`prev_sha256` is 64 zeros. Missing digests are the empty string.

`origin` is the owner `tree_fp` that submitted the sandbox; `executor` is the tree that
executed it; `node_id` is the compute node chosen by the executor (empty for the
whole-machine path). `executed_by` names the app release and slot build that produced the
step result (the executor tree's own release/slot, never the owner's); it is required on
`run_started` and on every terminal step line. `holder` is the executor tree's runtime id
for the owning process.

Reader rule (normative): the receipt file is read only by its `executor` tree. An owner
tree consumes the executor's signed stream instead: it verifies `signature` against the
executor's key in `trees.json`, keeps only lines whose `origin` equals its own `tree_fp`,
and ignores other lines. A missing or invalid signature is `receipt_signature_invalid`; an
executor absent from `trees.json` is `receipt_unknown_executor`; an owner that tries to
open the file is `receipt_reader_not_executor`.

## 3. State table

Step states (each line carries `step_id`):

| State | Writer | Legal predecessors | Terminal |
| --- | --- | --- | --- |
| `dispatched` | holder | none | no |
| `started` | holder | dispatched | no |
| `effect_begin` | holder | started | no |
| `effect_committed` | holder | effect_begin | no |
| `succeeded` | holder | started, effect_committed | yes |
| `failed` | holder | started, effect_begin, effect_committed | yes |
| `cancelled` | holder | dispatched, started | yes |
| `interrupted` | holder | started, effect_begin | yes |
| `recovery_required` | holder | effect_begin without committed | yes |
| `superseded` | application | any non-terminal | yes |

### 3.1 Run-level events

Run-level lines carry `step_id: null` and never mix with step states in one line:

| State | Writer | Meaning |
| --- | --- | --- |
| `run_started` | holder | first line; carries `executed_by`, `epoch`, and the capsule `plan_sha256` in `input_sha256` |
| `run_completed` | holder | after the last step succeeded; carries the final `tree_sha256` |
| `run_failed` | holder | terminal failure; `effect` records the failing step id |
| `run_cancelled` | holder | honours `cancel_requested` at a safe point |
| `run_superseded` | application | written instead of `run_cancelled` when the holder is gone |

A run line is terminal for the whole run and MUST NOT be followed by step lines. Resume
ignores run-level lines except `run_completed` and `run_failed`, which end the run.

A step with `effects:"external"` that reaches `interrupted`/`recovery_required` MUST NOT be
re-executed automatically: resume returns `resume_unsafe_effect` and requires explicit
`retry|abandon|inspect`.

## 4. Writer discipline

- Open `events.log` with `O_APPEND`; each append is one `write()` of one complete line,
  then `fsync(file)`; after a batch, `fsync(dir)`.
- Before appending, the holder MUST perform the epoch CAS: re-read `anchor.json`; if
  `epoch != my_epoch` or `head_seq != last_seq` -> `receipt_epoch_conflict`, abort.
- The executor advances `anchor.json` after it appends and fsyncs a line. The anchor is the
  truncation detector for the file and is maintained by the executor only. The owner keeps
  its own history state from the verified stream; it never writes this anchor.
- The executor signs a line only after its `prev_sha256` and `sha256` are fixed; a line
  written without a valid signature is invalid regardless of its position.
- A reader ignores a trailing partial line; if `anchor.head_seq >` last parsed `seq`, the
  receipt is `receipt_truncated` and resume MUST use the anchor head only.

## 4.1 Transport to the owner

The owner issues `GET /api/v1/receipts/{run_id}?since_seq=<n>` and the executor answers
`receipt_delta{origin, executor, node_id, from_seq, to_seq, events[]}` (only this sandbox's lines) from
n+1; the executor never pushes and never calls back; there is no slot-state stream. The same delta is the only occupancy signal; there is no separate `slot_state` message. `events[]` contains the same signed lines
the executor stored. The owner applies a delta only if the executor's signature verifies and
`origin` equals its own `tree_fp`; it records the acknowledged `to_seq` as its history
cursor. A reconnect resumes at the owner's cursor; the executor replays from its own store.
The owner's run history records `sandbox_id`, `origin`, `executor`, `node_id`, started/ended
times, final state and the last acknowledged `seq`.

## 5. Lease and fencing

Leases are issued by the executor application, never by the holder process:
`{capsule_id, epoch, holder_id, executor_tree_fp, issued_at, ttl_seconds, control_epoch}`
persisted in the executor tree's run history (`lease.json` next to `events.log`). A lease is per sandbox,
not per machine: different trees run different sandboxes concurrently. Takeover increments
`epoch` (atomic replace under a lock file) and is only legal for an `interrupted` lease
whose holder is gone. Every line carries the epoch; readers MUST reject any line whose
epoch is lower than the anchor's epoch (`receipt_stale_epoch`). A restarted copy of the
capsule therefore cannot append: its epoch is stale when a takeover happened, and its
`head_seq` check fails when it did not.

`cancel_requested` is honoured by the holder at safe points: between steps and before
`succeeded`, never mid-write. `cancelled` is written by the holder; if the holder is gone,
the application writes `superseded` instead.

## 6. Resume algorithm (normative)

1. Load anchor; if absent and the capsule came from another domain: `receipt_unauthenticated`.
2. Take the longest prefix of lines that is contiguous, hash-chained and epoch-valid, and
   whose `seq <= anchor.head_seq`.
3. For each step in graph order: if the prefix ends in a terminal `succeeded` whose
   `output_sha256` matches a recomputation of the declared outputs -> skip; else execute.
4. Recompute `tree_sha256` at every checkpoint and compare with the anchor head.
5. Never re-run an `external` step whose last state is `effect_begin` without
   `effect_committed` unless the caller passed an explicit `retry_unsafe=true`.

## 7. Errors

`receipt_unauthenticated`, `receipt_truncated`, `receipt_epoch_conflict`,
`receipt_stale_epoch`, `receipt_signature_invalid`, `receipt_unknown_executor`,
`receipt_origin_mismatch`, `resume_unsafe_effect`, `lease_expired`,
`state_transition_invalid`.

## 8. Tests

CF-14 (forged receipt; also a valid line signed by a different executor key),
CF-15 (kill between effect_begin/committed), CF-16 (two writers, one stale epoch),
CF-17 (process restart during a step: `dispatched` without `started` resumes; `started`
without effect never resumes an `external` step), CF-24 (executor-only readability: a tree
other than the executor cannot read `events.log`; the owner applies a signed
`receipt_delta`, filters `origin`, rejects a forged signature), plus torn-line and
fsync-order tests per platform.