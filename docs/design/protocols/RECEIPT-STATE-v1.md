# RECEIPT-STATE-v1 (normative)

Status: frozen at 2.4 (owner sign-off 2026-12-10, D6). Companion to CAPSULE-MANIFEST-v1.

## 1. Files

- `.operon/receipt/events.log` — append-only JSONL, written only by the current holder.
- `.operon/control.json` — written by the application only: `{cancel_requested, epoch,
  reason, updated_at}`. Replaced atomically.
- Outside the capsule, owned by the platform: `<workspace>/.studio/capsules/<id>/anchor.json`
  `{capsule_id, epoch, head_seq, head_sha256, holder, updated_at}` and `identity.json`
  (CAPSULE-MANIFEST-v1).

## 2. Line schema

```
{v:1, seq, ts, epoch, executed_by, holder, step_id, attempt, state,
 input_sha256, output_sha256, tree_sha256, effect, prev_sha256, sha256}
```

`sha256 = SHA256(JCS({v,seq,ts,epoch,executed_by,holder,step_id,attempt,state,input_sha256,
output_sha256,tree_sha256,effect,prev_sha256}) || prev_sha256)`. `seq` starts at 1 and is
contiguous; the first `prev_sha256` is 64 zeros. Missing digests are the empty string.
`executed_by` names the app release and slot build that produced the step result (for a
local step it equals `holder`); it is required on `run_started` and on every terminal step
line, and may be empty on intermediate lines of the same holder.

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
- The application advances `anchor.json` after it acknowledges a line (local: on poll;
  remote: on receipt merge). The anchor is the only truncation detector.
- A reader ignores a trailing partial line; if `anchor.head_seq >` last parsed `seq`, the
  receipt is `receipt_truncated` and resume MUST use the anchor head only.

## 5. Lease and fencing

Leases are issued by the application, never by the holder:
`{capsule_id, epoch, holder_id, issued_at, ttl_seconds, control_epoch}` persisted in
`<workspace>/.studio/capsules/<id>/lease.json`. Takeover increments `epoch` (atomic
replace under a lock file). Every line carries the epoch; readers MUST reject any line whose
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
`receipt_stale_epoch`, `resume_unsafe_effect`, `lease_expired`, `state_transition_invalid`.

## 8. Tests

CF-14 (forged receipt), CF-15 (kill between effect_begin/committed), CF-16 (two writers,
one stale epoch), CF-17 (process restart during a step: `dispatched` without `started`
resumes; `started` without effect never resumes an `external` step), plus torn-line and
fsync-order tests per platform.