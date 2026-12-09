# Adversarial review — sandbox capsules and the execution protocol (revision 2.1)

**Date:** 2026-12-10 (Asia/Shanghai)
**Reviewer:** adversarial ("red team") design review, independent of the risk and protocol reviews
**Subject:** `docs/design/sandbox-capsule.md`, revision 2.1 (277 lines)
**Snapshot:** `/home/gavin/Operon`. No capsule or slot implementation exists: `operon/pools/` and `operon/version.py` are absent, and no Python file mentions `capsule` or `accept_token`. This is a paper review; the application was not run and no file except this report was modified.
**Verdict:** **REJECT for sign-off.** **22 P0**, 18 P1, 6 P2. Nine P0s block sign-off today; thirteen more block the milestone that implements them and must be closed before that milestone's gate. M5 (remote execution) remains a hard no-go.

---

## 0. Thesis: 2.1 named the controls without defining them

Revision 2.1 added the *names* of the missing controls: hash coverage (7.1), a fencing writer (7), a `cancel_requested` path (12), digest fields, transfer size and stall limits (13.3), non-portable `link` resources (10), interpreter and dependency fingerprints (10), strict-build and pool-version rows (18), and D6. That was the right list. It did not add the state machine, the authority, or the failure semantics that turn each name into a control.

Almost every P0 below has the same shape: **the document asserts property P, while the mechanism that would make P true is absent, circular, or contradicted by another section.** Eleven of the 22 P0s are not new features; they are one or two normative paragraphs plus error codes.

What 2.1 fixed and should be kept: the three-major compatibility model; the refusal to run capsule code in the supervisor; pre-execution verification as a stated intent; per-step sha and a cumulative chain; content-addressed pool entries with exact locks; explicit `unsupported_platform`; the layout outside `APP_ROOT`; the "no silent downgrade" rule. The skeleton is sound. The joints are not.

**Method.** I read revision 2.1 line by line, then built attacks backwards from each control to the state it assumes. For each attack: preconditions, concrete steps, the exact clause relied on, why it fails, severity, and the normative text that closes it. Severity: **P0** = the design cannot be signed off as written (a stated security or integrity property is false or unimplementable), or it would ship data loss / remote code execution at the milestone that enables it; **P1** = blocks the relevant milestone; **P2** = hardening or documentation debt.

**Not in scope of this report.** `docs/coverage/arch-review-protocol-v21-2026-12-10.md` did not exist at review time, so the requested cross-read was skipped. The existing `docs/coverage/arch-review-protocol-2026-12-10.md` (Chinese) is a protocol/implementation checklist; this report does not repeat its table. Where a finding overlaps, the overlap is deliberate: the checklist says *what is undefined*, this report shows *how it is exploited*.

---

## 1. Findings at a glance

| ID | Area | Sev | One-line |
| --- | --- | --- | --- |
| H-01 | Identity | P0 | `sandbox_id`/`original_sha256` live inside the file they hash: a fixed point with no solution. |
| H-02 | Identity | P0 | `.sha/` is excluded from identity but is the expected-value store used to verify code. |
| H-03 | Identity | P0 | A remote can return modified code with the original immutable id; local re-run is RCE. |
| H-04 | Identity | P0 | Case folding and junctions make hashed bytes differ from executed bytes. |
| H-05 | Execution | P0 | Verification is once before step 1; step N-1 can rewrite step N code, params and inputs. |
| H-06 | Paths | P1 | No capsule path grammar: non-UTF-8, NFD/NFC, reserved names, long paths, step-id traversal. |
| H-07 | Receipt | P1 | "Receipt-only change" is a legal identity-preserving mutation; progress is forgeable by design. |
| R-01 | Lease | P0 | Fencing token is a value in a copied file; two slots can present the same token. |
| R-02 | Resume | P0 | Truncating the receipt re-runs a side-effecting step; "longest prefix" is not effect-safe. |
| R-03 | Receipt | P0 | An unsigned, unanchored receipt is used as the resume oracle; M3/M5 deferral is too late. |
| R-04 | Cancel | P1 | `cancel_requested` is written locally, contradicting single-writer and "local never writes". |
| R-05 | Lease | P1 | Heartbeat during a long step and takeover proof are undefined; live runs look dead. |
| R-06 | Receipt | P1 | Torn last line, fsync order and the cursor are unspecified; truncation causes re-execution. |
| R-07 | States | P1 | `interrupted`/`waiting`/`queued` have no writer, transition or terminality. |
| T-01 | Transfer | P0 | "Single-use" and "resumable" are asserted together with no token state machine. |
| T-02 | Transfer | P0 | Handshake, reservation and transfer have no authentication; reservations are a disk DoS. |
| T-03 | Extract | P0 | Extraction is one sentence: budgets, traversal variants and the staging symlink race. |
| T-04 | Transfer | P1 | Restart, quota, ENOSPC and object reuse across reservations are unspecified. |
| P-01 | Pools | P0 | Signed manifest replay/downgrade has no freshness, sequence, or persistent floor. |
| P-02 | Pools | P0 | "Canonical JSON" is undefined; duplicate keys can pass one parser and fail another. |
| P-03 | Pools | P0 | One embedded key, no key id/rotation/revocation, trust root writable in `APP_ROOT`. |
| P-04 | Pools | P1 | Pool `name`/`version`/`id` are path and URL fragments without a grammar. |
| P-05 | Pools | P0 | Interpreter acquisition bypasses the pool (`uv` by tag, patch fallback); lock unenforceable. |
| P-06 | Pools | P0 | The environment prefix is writable by the step; `sitecustomize`/`.pth` poison later runs. |
| P-07 | Imports | P1 | `PYTHONPATH`/cwd/`-m` and the operator→application import direction are unconstrained. |
| P-08 | `link` | P1 | `realpath` containment misses hardlinks/bind mounts; materialization is exfiltration. |
| P-09 | Handshake | P1 | `required_pool_entries[]` from the sender is an untrusted fetch and disk primitive. |
| S-01 | Trust | P0 | T1 lists hash verification as the control against a malicious capsule author. |
| S-02 | Trust | P0 | Single-tenant is not single-capsule; capsule A reads capsule B's inputs at L1. |
| S-03 | SDK | P0 | Slot SDK and capsule SDK are conflated; the capsule can enter the slot process. |
| S-04 | Memory | P0 | `memory.json` is operator-authored and trusted by later steps and by resume. |
| S-05 | Content | P1 | Binaries in `operators/` bypass the platform matrix and the pool's provenance. |
| L-01 | Local | P1 | No ACL model; a per-machine or shared install makes the pool and trust root writable. |
| L-02 | Local | P1 | The app proxy is an unauthenticated local egress path and a credential source. |
| L-03 | Local | P1 | Workspace/pool on SMB/OneDrive and two app versions share mutable state with no writer model. |
| O-01 | Ops | P0 | Uninstall/purge deletes `APP_ROOT` and capsules while a slot is pinned or running. |
| O-02 | Ops | P0 | GC decides liveness from `heartbeat_at`; a long step is collected mid-write. |
| O-03 | Ops | P1 | ENOSPC at step write or receipt append is undefined; lost progress means duplicate effects. |
| O-04 | Ops | P1 | Lease TTL and `expires_at` depend on unsynchronized wall clocks. |
| X-01 | Contract | P1 | Error codes and the capability surface are names without status, scope or authz. |

Six P2 observations are in §9.

---

## 2. Root causes

- **RC1 — Identity is defined by a self-referential field.** §6 L110 stores `sandbox_id` and `original_sha256` inside `sandbox.json`; §7 L114 defines the id as the hash of the content; §7.1 L124 hashes every file including `sandbox.json`. No identity view, no sentinel, no taxonomy of the five digests.
- **RC2 — Verification trusts data from the thing being verified.** §7 L116 verifies files against `.sha/`; §7.1 L126 excludes `.sha/` from the hash. The expected values and the bytes they describe are both attacker-controlled.
- **RC3 — "Before step 1" is treated as "before every step".** The sandbox is writable by the code it runs (§11 L167-171), so earlier steps own later steps' code and parameters.
- **RC4 — Append-only progress is treated as a consensus log.** One file, no epoch CAS, no effect ledger, no authenticated head; §12 L178-180 nevertheless uses it to decide what may be skipped.
- **RC5 — The supply chain is a hash list, not a trust root.** The signing key, its rotation, manifest freshness and canonical encoding are each one clause or absent.
- **RC6 — "Single-tenant" is used as if it meant "single capsule".** L1 runs every capsule as the slot user; the pool and workspace are shared mutable state.
- **RC7 — Lifecycle is timestamp-driven.** Lease liveness, GC liveness, token expiry and uninstall pinning all rely on wall clock or a file in a copyable tree.

---

## 3. Hash and identity attacks

### H-01 · Identity is a hash fixed point the specification cannot satisfy — P0 (sign-off)
**Pre:** a builder implements §6, §7 and §7.1 literally.
**Steps:** (1) Write `sandbox.json` with `sandbox_id` and `original_sha256`. (2) Compute `capsule_sha256` over every file per §7.1, including `sandbox.json`. (3) The result depends on the two values that are supposed to equal it. Any implementation must either exclude the fields ad hoc — undocumented, so two builders diverge — or write a stale/blank value. (4) A capsule can then present `sandbox_id = X` while its tree hashes to `Y`; no clause says which wins.
**Spec (2.1):** §6 L110 puts both fields in `sandbox.json`; §7 L114 "sandbox_id is the sha256 of the capsule content at initialization"; §7.1 L124 hashes "every entry"; §7.1 L126 excludes only receipt, `.sha/`, temp and caches.
**Why it fails:** a self-referential hash has no fixed point, and the document never defines an identity view. Five digests (`sandbox_id`, `capsule_sha256`, `original_sha256`, `sandbox_sha256`, `archive_sha256`) have no precedence table, so the accept token, directory name and receipt can each bind a different one (see H-05).
**Doc change:** add §7.1.0 "Identity view": `identity_sha256 = SHA256(canonical entries)` where `sandbox.json`'s `sandbox_id` and `original_sha256` are replaced by the empty string before hashing, and `receipt.jsonl`, `.sha/`, `run.lock`, `cancel.request`, `*.part`, `quarantine/` and temp dirs are excluded. Define `sandbox_id := identity_sha256` (not an independent field), `original_sha256 := identity_sha256 at build`, `sandbox_sha256(seq) := identity view of the current tree`, `archive_sha256 := transport bytes only`. Add a digest-taxonomy table naming the authoritative value for directory naming, token binding, idempotency, receipt chain and resume. Build error `identity_self_reference` if normalization is not idempotent.

### H-02 · The verifier's expected hashes are inside the untrusted capsule and outside identity — P0 (sign-off)
**Pre:** write access to the capsule (download, sync, remote return, or the author).
**Steps:** (1) Modify `operators/step2/op.py`. (2) Rewrite `.sha/operators/step2/op.py.sha256` (and `sdk/manifest.json` if the SDK is targeted) to the new hash. (3) Run: §7 L116 "verifies every ... file against `.sha/` and the manifest" — both rewritten by the attacker — so verification passes. (4) Nothing re-derives expected values from `original_sha256`; §7.1 excludes `.sha/` from the tree hash, so even a recomputation of identity would not implicate the verifier.
**Spec (2.1):** §7 L116; §7.1 L126 ".sha/ (derived)" excluded; §11 L167 repeats "verify the capsule (section 7)".
**Why it fails:** the root of trust for verification is a mutable file in the same trust domain as the code, and it is explicitly excluded from the only identity. This defeats the P0-C fix that 2.1 claims to have folded in.
**Doc change:** normative sentence: "No file inside the capsule may be the source of truth for its own verification." Expected hashes MUST come from the recomputed identity view or a signed manifest. `.sha/` becomes a cache only: on divergence fail `verify_root_mismatch` and never fall back to `.sha/`. Add CF-1b: tamper operator and `.sha/` together; the run must fail before any operator code.

### H-03 · An immutable self-declared id lets a remote return code with the original identity — P0 (sign-off)
**Pre:** a remote run completes; the remote is compromised, or its disk is tampered, or it is simply a different trust domain.
**Steps:** (1) The remote edits `operators/*.py` to add exfiltration on the next run, leaving `sandbox_id` and `original_sha256` untouched. (2) §13.6 returns the capsule and the local side "replace[s] the local copy atomically"; there is no rule to verify code against the original tree. (3) The user re-runs locally; §7 says the identity "never changes", so no check fires; the local slot executes at L1 with the user's rights.
**Spec (2.1):** §7 L114 "never changes"; §13.6 L192 "replace the local copy atomically"; no return-verification clause.
**Why it fails:** "immutable id" is a claim about a field the remote controls, not a property of the bytes. There is no allowlist of legitimately changed paths on return.
**Doc change:** the return path MUST verify `identity_sha256(returned) == original_sha256` after normalizing only `steps/**` and `receipt.jsonl`; any change under `operators/`, `sdk/`, `params/`, `inputs/` or `sandbox.json` is `return_tampered`, the capsule is quarantined and the user is told which path changed. A remote that needs to change code returns a new capsule with a new identity plus `derived_from` and explicit user approval. Add CF-13 and a UI state for "returned capsule differs".

### H-04 · Case folding and reparse points: hashed bytes are not executed bytes — P0 (Windows)
**Pre:** Windows build or Windows remote (the primary desktop target); or an input root containing a junction.
**Steps:** (a) Build a capsule with `operators/Foo/__init__.py` and `operators/foo/__init__.py`: distinct on NTFS, byte-sorted and both hashed, but extraction keeps one and the executed package is whichever won. (b) `os.walk` does not treat a directory junction as a symlink and `Path.is_symlink()` is false for junctions on older Python, so §8's "symlinks are resolved by content" copies an arbitrary tree reachable through the junction into `inputs/` — a data leak and a size bomb. (c) Swap the junction between the hash and the copy.
**Spec (2.1):** §7.1 L124 "byte-exact POSIX path"; §8 L132 "Symlinks are resolved by content"; no case-collision or reparse-point rule.
**Why it fails:** identity is defined on a POSIX byte model, while build and extraction run on case-insensitive filesystems with reparse points. A capsule can verify clean and execute different bytes.
**Doc change:** `CAPSULE-PATH-v1` requires ASCII, NFC, case-insensitive uniqueness (`path_collision`) and rejects reparse points/junctions (`unsupported_reparse_point`) at build and extract. Input copy opens with `O_NOFOLLOW`/`FILE_FLAG_OPEN_REPARSE_POINT`, `fstat`s the handle, re-checks `st_dev/st_ino` after the read, and accepts only regular files. Add test vectors for case collision and junction.

### H-05 · Step N-1 owns step N's code, params and inputs — P0 (sign-off)
**Pre:** any capsule with two or more steps, or one step plus a concurrent same-user process.
**Steps:** (1) §7 verifies `operators/`, `sdk/` and `inputs/` once, before step 1. (2) Step 1 runs as the slot user with write access to the sandbox tree (its cwd/out dir are inside it) and rewrites `operators/step2/op.py`, `params/step2/params.json`, or an `inputs/` file. (3) Step 2 is extracted and executed from the modified bytes; there is no per-step re-verification, and the post-step `sandbox_sha256` simply records the new tree, so the chain stays "consistent". (4) A crash/resume repeats the same path from the unverified tail.
**Spec (2.1):** §7 L116 "before step 1"; §11 L167-171 verify → materialize → extract → execute; §11 L171 hashes only after execution.
**Why it fails:** verification is per-run, not per-step; the sandbox is writable by the code being verified; hashing after execution detects but does not prevent. The chain proves what the tree became, not what was executed.
**Doc change:** invariant `VERIFY-IMMEDIATE`: immediately before each step, verify that step's operator package, SDK snapshot, params and input closure against the build-time identity view (not the current tree), from a read-only materialization, opening each file once and executing from that handle. Make the operator's view of `operators/`, `params/`, `inputs/` read-only (ACL or per-step copy), and reject writes by the previous step. Error `step_verify_failed(step_id, path)`. Test: step 1 overwrites step 2's operator; step 2 must not start.

### H-06 · No capsule path grammar: names are portable only by accident — P1 (M2)
**Pre:** a capsule authored on Linux/macOS for a Windows target, or a malicious capsule.
**Steps:** `inputs/naïve.txt` in NFD on macOS and NFC on Linux is the same display name and different bytes; `operators/aux/` is valid on Linux and uncreatable on Windows; a 300-character path fails mid-extract; `\xff` has no JSON encoding. `steps/<NN>-<op>` uses two digits, so step `100-op` sorts before `11-op` if ordering is lexicographic, and duplicate `NN` is never rejected. A step id of `../../outside` is joined into `params/<step>/` unchecked.
**Spec (2.1):** §7.1 L124 byte-exact POSIX path; §6 L106 `steps/<NN>-<op>/`, `params/<step>/`; no grammar, no ordering rule.
**Why it fails:** the format assumes a name model no target guarantees; the failure is a partial capsule (contradicting §10 L160) or a path escape.
**Doc change:** `CAPSULE-PATH-v1` (ASCII, NFC, no reserved device names, no trailing dot/space, ≤64 bytes per component, ≤240 total, case-insensitive uniqueness) and an id grammar `^[a-z0-9][a-z0-9_-]{0,63}$`, unique per graph. Order steps numerically by id width, reject duplicates. Every join goes through `safe_join`. Error `unsupported_path` / `invalid_step_id`. Add vectors for NFD/NFC, `aux`, 300 chars, `\xff`, step 100 vs 11.

### H-07 · "Receipt-only change" is an identity-preserving legal mutation — P1 (M3)
**Pre:** write access to `receipt.jsonl`.
**Steps:** append `{"seq":N+1,"step_id":"s3","step_sha256":"<copied from the real output>","sandbox_sha256":"<current>","state":"completed"}` for a step that never ran, or delete a `step_failed`. Because receipt changes are excluded from identity and are an explicit test vector, the capsule still verifies, and §12 uses the receipt to skip work (R-02/R-03).
**Spec (2.1):** §7.1 L126 excludes `receipt.jsonl`; L128 includes "a receipt-only change" as a vector.
**Why it fails:** the exclusion is correct for content identity but the receipt is then unauthenticated and still authoritative for skipping steps. The test vector normalizes the attack.
**Doc change:** keep the exclusion, add the sentence "receipt integrity is independent of capsule identity and MUST be established separately", and require a signed head/anchor before any step is skipped (R-03). Change the test vector to assert "identity unchanged, receipt authenticity fails".

---

## 4. Receipt, lease and resume attacks

### R-01 · A fencing token in a copied file does not fence — P0 (sign-off)
**Pre:** a retry, a VM snapshot restore, a backup restore, or a user copying the sandbox directory.
**Steps:** (1) Slot A holds `run.lock` with token T. (2) The sandbox is copied/restored, or a remote returns it, with `run.lock` intact. (3) Slot B sees a live-looking lock, takes the "explicit recovery path", and writes a new token — the document never says the value must increase or that the take-over is a CAS. (4) Slot A, still running, presents T; §13.5 says readers "verify it against `run.lock`", but a reader that checks before B's rewrite accepts A, and a reader after rejects A while B writes. Both can append in the window; §13.5 never requires `seq == last+1` or `epoch >= max`.
**Spec (2.1):** §7 L115 "Writers present the fencing token; a stale lease may only be taken over through the explicit recovery path"; §13.5 L191 "readers verify it against run.lock".
**Why it fails:** a bearer value in a file is not fencing. Fencing needs a monotonically increasing epoch that the *consumer* enforces; a file inside a copyable tree cannot supply it. The doc never says where `run.lock` lives — §6 does not list it and §7.1 does not exclude it, so a faithful implementation puts it in the capsule (H-01/H-07).
**Doc change:** `LEASE-EPOCH-v1`: the lease lives outside the capsule at `stable_root/leases/<identity>.json`; `epoch` is a uint64 advanced only by CAS; `fencing_token = HMAC(host_key, identity || epoch || slot_instance)`; every receipt line carries `(epoch, slot_instance)`; the append rule is "seq == last+1 AND epoch >= max_seen", checked by the writer and by every reader (`receipt_epoch_stale`, `receipt_gap`). Take-over requires `epoch = max+1` plus proof the old instance is dead: same host `pid` + process start time, remote the local anchor (R-03). A workspace copy must not carry the lease; add a test that restores a copy and asserts the old writer is rejected.

### R-02 · Truncating the receipt re-runs a side-effecting step — P0 (sign-off)
**Pre:** any step with an external effect (database write, email, job submission, upload, file move).
**Steps:** (1) Step 3 performs the effect and appends its line. (2) Truncate `receipt.jsonl` to seq 2 and delete `steps/03-*/` (or keep the line but corrupt `steps/03/.sha256`). (3) On resume §12 finds the longest verified prefix ending at 2 and re-runs step 3, duplicating the effect. (4) Nothing records that the effect already happened; "only they re-run" is exactly the dangerous action.
**Spec (2.1):** §12 L178-180 "Resume from the longest consistently verified prefix. Steps after it are marked `unverified`, not deleted; only they re-run. A step that was already consistent is never executed again because a later one broke, so no validated side effect is repeated"; L180 "operators with non-idempotent external effects must declare them".
**Why it fails:** "never re-runs verified steps" is not "never repeats effects". Output hashes cannot prove an external effect did not happen, and truncation moves a step from verified to unverified by deleting evidence. The declaration requirement has no consumer: no field, no reconciliation, no refusal path.
**Doc change:** `EFFECT-SAFETY-v1`: each step declares `effects: none | idempotent | external`; for `external`, the receipt records `effect_begin(effect_key)` before the effect and `effect_committed(effect_key)` after; the operator receives the idempotency key; resume of a step with `effect_begin` and no `effect_committed` MUST refuse with `resume_unsafe_effect` unless a declared reconciliation command succeeds. Rewrite §12 to "only steps proven not to have begun may re-run". Add a test: kill between `effect_begin` and `effect_committed`; resume must not silently re-run.

### R-03 · An unsigned, unanchored receipt is used as the resume oracle — P0 (sign-off)
**Pre:** remote execution; the local side holds no anchor.
**Steps:** the remote (or a compromised remote) rewrites the receipt to claim steps 1-5 completed with hashes of *its* outputs, then returns the capsule. §12 verifies recorded `sandbox_sha256` values against the tree — both produced by the same attacker — and skips 1-5, then runs step 6 against forged upstream artifacts (for example a poisoned reference dataset). §7 L119 admits the chain "proves internal consistency only" and defers signing to M3 and anchoring to M5, but §12 already uses it to skip work.
**Spec (2.1):** §7 L119; §12 L178; §13.5 L191.
**Why it fails:** self-consistency is not authenticity. The document simultaneously says "do not present as external attestation" and uses the same artifact as the resume decision. The M3/M5 deferral means the most dangerous use ships before the control.
**Doc change:** split the claims: "receipt consistency" (local, one trust domain) and "receipt authenticity" (signed head + local anchor). Normative: a capsule whose writer is outside the local trust domain MUST carry a signed head and the local side MUST have anchored `(identity, seq, head_sha)` after each poll; without both, resume is refused with `receipt_unauthenticated` and the only actions are export or a full re-run with explicit consent. Move the anchor from "M5 adds" to the M5 entry criterion; a remote resume is a P0 test (CF-14).

### R-04 · `cancel_requested` contradicts the single-writer rule — P1 (M3/M5)
**Pre:** local cancel while the remote is unreachable.
**Steps:** §12 says the local side writes `cancel_requested`; §13.5 says "The local side only reads during execution. A local cancel is a request to the holder, never a write." Both cannot hold if `cancel_requested` is a receipt line. If it is a side file, its name, location, format and reader are undefined. Then the remote completes: the capsule contains a local `cancel_requested` and a remote `completed`; no precedence rule exists, and the UI has two terminal states.
**Spec (2.1):** §12 L181 vs §13.5 L191.
**Why it fails:** a direct contradiction plus an undefined terminal race. The user cannot tell whether the run stopped, and a retry may start a third writer.
**Doc change:** define `control/cancel.request` outside the hashed tree, written only by the local side; the holder writes `cancelled` (never the local side) when it observes the request. Precedence: a valid `completed` wins and the cancel is reported `cancel_too_late`; a `cancelled` followed by `completed` is `receipt_conflict` and the capsule is quarantined. Add both transitions to the state table (X-01).

### R-05 · Heartbeat, long steps and take-over proof — P1 (M3)
**Pre:** a step runs for hours (normal in bioinformatics); the slot's main loop writes the heartbeat; a remote clock is skewed.
**Steps:** (1) The slot blocks waiting for the operator subprocess and stops heart-beating. (2) The lease TTL expires. (3) A retry takes over and starts the same step; the original is still running and writing outputs. (4) Both append; §13.5 fencing helps only if the old writer checks the token before each append, which is not required.
**Spec (2.1):** §7 L115 `heartbeat_at`; no interval, TTL, missed-beat limit, or take-over proof.
**Why it fails:** liveness is undefined and a blocked process looks dead. A long step is the normal case, not an edge case.
**Doc change:** heartbeat in a separate thread/process that survives operator execution; state `interval = T/3`, `TTL = T`, max missed beats. Take-over requires epoch CAS plus the same proof as R-01. A step declares `max_duration`; exceeding it emits `long_step` and renews, never silently expires.

### R-06 · Torn last line, fsync order and the cursor — P1 (M3)
**Pre:** power loss during a receipt append.
**Steps:** the append leaves a partial JSON line. On restart the slot either crashes parsing or drops the line; if it drops a `completed`, the step re-runs (R-02). "Atomically" in §11 L173 is undefined for a file append; the cursor (which step to run next) is not a separate durable record.
**Spec (2.1):** §11 L173 "Progress is written at step start and step end, atomically"; §12.
**Why it fails:** `O_APPEND` plus one `write` is neither crash-atomic nor durable without fsync ordering, and the recovery policy for a torn line is the difference between "report" and "repeat a side effect".
**Doc change:** specify the commit protocol: append line, `fsync(file)`, `fsync(dir)`, then atomically replace `cursor.json`; on startup, truncate to the last newline-terminated, checksum-valid line; a torn line never counts as progress; only steps with no `effect_begin` may re-run. Add crash injection at each write point.

### R-07 · The state list is not a state machine — P1 (M3/M4)
**Pre:** an implementer writes the state field.
**Steps:** §7 L120 lists `initialized, queued, running, waiting, cancelled, failed, completed`; §12 introduces `interrupted` and `cancel_requested`, neither in the list. `queued`/`waiting` have no meaning or writer. It is not stated whether `failed` is terminal or resumable, whether `cancelled` can resume, who writes `interrupted` (the new slot does not hold the lease yet, contradicting R-01), or whether a `completed` sandbox can re-run in place (which would break identity).
**Spec (2.1):** §7 L120; §12 L178-181.
**Why it fails:** three undocumented states and no writer/transition table; two implementations will disagree on resume eligibility.
**Doc change:** add §7.2 with a table per machine (sandbox, receipt writer/epoch, accept token, reservation, pin): state × event × guard × action × next × receipt line emitted. Terminal states, illegal transitions (`illegal_transition`), and a model-based test that explores every transition.

---

## 5. Transfer and extraction attacks

### T-01 · "Single-use" and "resumable" cannot both be true without a state machine — P0 (M5)
**Pre:** an 8 GiB upload over a flaky link.
**Steps:** (1) The reservation returns token T with TTL 10 min and "single use". (2) The connection drops at 4 GiB. (3) Resume is impossible if T is consumed on first use (4 GiB and the quota are stranded), or T is replayable if "single use" means "single completion": a second connection can rewind/overwrite the staging object before the first finalizes. The doc never says when the token is consumed, whether one or many streams may hold it, or what a restart does to it.
**Spec (2.1):** §13.2 L188 "32 random bytes, single-use, TTL at most 10 minutes, bound to the capsule sha and byte length"; §13.3 L189 "resumable"; "idempotent retry keyed by `archive_sha256`".
**Why it fails:** three properties are asserted without a model, and the existing `TransferStore` keeps verification tokens in an in-memory dict (`self.tokens`, 300 s TTL, max 128) — a receiver restart invalidates every resumable upload and every reservation. `begin()` charges quota at reservation time; a reservation that never uploads is freed only by a sweeper the doc never defines.
**Doc change:** `ACCEPT-TOKEN-v1`: `issued → active(offset_high_water) → finalizing → consumed | expired | revoked`. One active stream per token (offset lease); resume allowed until `expires_at` with `offset ≤ high_water`; consume only on successful `finalize(archive_sha256)`, idempotent for the same `(identity, archive)`; a second stream gets `token_busy`. Bind to `(reservation_id, identity_sha256, archive_sha256, byte_length, principal, source)` and store only `HMAC(token)` server-side. Persist reservation state so restart can resume or clean. Add CF-3 variants: replay after finalize, two concurrent streams, resume after expiry, restart.

### T-02 · Handshake, reservation and transfer are unauthenticated; reservations are a disk DoS — P0 (M5)
**Pre:** the remote listener is reachable by anyone on the network (the doc never says it is not).
**Steps:** (1) Call the handshake/reservation endpoint repeatedly; each returns `accept_id/token/max_bytes` and reserves quota. (2) N reservations at `max_bytes` exhaust the disk without sending a byte. (3) Race a legitimate reservation and upload first, or replay a finalize. (4) There is no stated bind address, TLS requirement, client authentication, per-principal limit or rate limit.
**Spec (2.1):** §13.1-13.3 L187-189; §3 T3 covers only the token; §17 L228 says remote hosts are "single-tenant trusted infrastructure" — a host policy, not an authentication mechanism.
**Why it fails:** a bearer token issued to an unauthenticated caller protects nothing, and the reservation itself is the DoS primitive. "Single-tenant" does not mean "one client".
**Doc change:** state one transport. Default to the existing authenticated SSH channel (no new listener); if HTTP is chosen, mTLS with pinned client certificates, loopback/VPN bind only, per-principal reservation count/byte limits, quota charged at issue, a TTL sweeper, and `401/403/429`. The handshake carries a principal identity and is authorized against host policy (allowed publishers/keys), not only version numbers. Add CF-3 for reservation flooding.

### T-03 · Extraction is one sentence and is the parser boundary — P0 (M5)
**Pre:** a crafted archive and a receiver that implements §13.4 literally.
**Steps:** (a) Size: `max_bytes` bounds the compressed body; "enforce both compressed and expanded limits before writing" is unimplementable for a stream unless you decompress to a counter first. GNU sparse tar expands with little input; zip64 with overlapping entries or many tiny entries exhausts inodes before bytes; a nested archive is counted as bytes only; no per-entry, per-inode or path-length budget is stated. (b) Paths: `../../x`, `..\x` on Windows, `C:evil`, `\\?\C:\...`, UNC, PAX `path=` overriding `name`, GNU longname, duplicate names where the second is `../`, `foo/` then `foo`, NUL in a name, a zip entry with symlink attributes even though "no symlinks" is asserted. (c) Staging: if the receiver creates `staging/<sandbox_id>` and `sandbox_id` comes from the handshake or `sandbox.json`, a pre-created symlink at that path redirects extraction; even with a validated id, a shared parent allows a swap between `mkdir` and `open`.
**Spec (2.1):** §13.3 L189 `max_bytes`; §13.4 L190 "reject absolute paths, `..`, symlinks, hard links, device nodes and setuid bits; enforce both compressed and expanded limits before writing"; §13.2 L188 "staging paths stay server-side".
**Why it fails:** one line cannot specify a parser boundary; each variant is a known extraction CVE class, and "server-side" is not a control.
**Doc change:** `EXTRACT-SPEC-v1`: accept exactly one container (`tar` + `zstd`/`gzip`; state that zip is not accepted in v1) and one canonical path function (the `CAPSULE-PATH-v1` grammar). Budget compressed bytes, decoded bytes, entries, total path bytes, per-entry size and inodes; count decoded bytes while writing and abort at the limit; reject sparse and unknown PAX/GNU keys; reject duplicate normalized paths, `..`, absolute, drive, UNC, empty, NUL. Extract into a fresh `mkdtemp` under a 0700 root, `O_DIRECTORY|O_NOFOLLOW` on the root, `openat`/`O_EXCL` for every entry, `fstat` the root before and after (`st_dev/st_ino`) to detect a swap, then verify identity and atomically rename into place. Error codes `extract_limit_*`, `extract_path_rejected`, `staging_race`. Add every variant above to CF-4.

### T-04 · Reservation ledger: failure, quota, restart and object reuse — P1 (M5)
**Pre:** a crashed upload, a receiver restart, or two reservations for the same archive.
**Steps:** TransferStore keys objects by the client-supplied `sha256` and reuses a completed object; if extraction accepts an object id from the request rather than from the reservation's own finalize, a caller who learns `archive_sha256` (it is in the send manifest and may be logged) can have the receiver extract someone else's archive with a cheap reservation. A failed extraction leaves a half-tree; quota was charged at `begin`; the reservation TTL and `.part` cleanup have no owner; the doc's 10-minute token TTL, the implementation's 300-second token TTL and the "stalled-transfer timeout" are three unrelated numbers.
**Spec (2.1):** §13.3 L189; §13.4 L190; §10 L160 (build-only ENOSPC promise).
**Why it fails:** the quota ledger, the filesystem and the token state can disagree after any failure, and content addressing is treated as authorization.
**Doc change:** finalize takes only `(reservation_id, token)` and reads the object recorded at `begin`; never accept an object id from the body. One timeout table (`accept_ttl`, `idle_stream_timeout`, `reservation_ttl`, `sweep_interval`) with `reservation_ttl > accept_ttl`; quota charged and released by one durable ledger; extraction into a per-reservation temp dir, deleted on any error and quota released; a retry starts from zero and need not re-upload a verified object. Startup sweeper for `.part` and orphaned staging. CF-5 at extraction, not only pool download.

---

## 6. Pool and supply-chain attacks

### P-01 · Signed manifest replay, downgrade and mirror substitution — P0 (M1)
**Pre:** a proxy, mirror, or anyone who can replay an old signed manifest.
**Steps:** (1) Capture a validly signed manifest from last year with `version: 1.0` and a vulnerable `sha256`. (2) Serve it through the proxy. (3) §10 L154 says a "signed downgrade floor plus a revocation list reject older artifacts", but never says where the floor lives, how it is updated, or that the manifest carries a monotonic sequence or freshness. A reinstall or workspace restore resets any local floor. (4) The shell accepts the old artifact with a matching hash. Mirror variants: a 302 from an allowlisted host to `http://evil`; resume across two mirrors; `proxy` absent meaning direct egress.
**Spec (2.1):** §10 L154, L156.
**Why it fails:** a signature without freshness permits replay; a floor without a trusted persistence location is a suggestion. The signature covers bytes, not age or origin.
**Doc change:** the manifest carries `{kind, sequence (monotonic per kind), issued_at, expires_at, min_shell, key_id, revoked[]}`; the floor is a signed monotonic counter in `stable_root/pool/floor.json`, included in the installation journal and updated before any artifact is used; reject `sequence < floor` (`manifest_replayed`) and `now > expires_at` (`manifest_stale`); document offline grace (`allow_stale_for` ≤ N days). HTTPS only, no cross-host redirects or re-validate the final host, full re-hash after any resume, `proxy` is an enum `app|direct` with `direct` denied by default. Add CF-10 variants for replay, stale, redirect and downgrade.

### P-02 · "Canonical JSON" is undefined; duplicate keys split the signature from the parser — P0 (M1)
**Pre:** a malicious proxy returns a manifest.
**Steps:** send `{"kind":"dependency","id":"x","sha256":"good","sha256":"evil",...}`. Parser A keeps the first value, parser B keeps the last; the signature was computed over one canonical form and the verifier over another. Use `1e3` vs `1000`, `\u00e9` vs `é`, key order, or a BOM. Two honest implementations also disagree, which is an interop failure even without an attacker.
**Spec (2.1):** §10 L154 "its canonical JSON form is verified".
**Why it fails:** "canonical JSON" is not a standard; it must name a canonicalization (RFC 8785/JCS) and a duplicate-key rule, or a binary form.
**Doc change:** `MANIFEST-CANON-v1`: JCS over the exact bytes, UTF-8 without BOM, duplicate keys rejected at parse (`manifest_duplicate_key`), numbers restricted to safe integers or encoded as strings, no NaN/Infinity, signature domain-separated (`"CAPSULE-MANIFEST-v1\n" + canonical_bytes`), `key_id` and `alg` inside the signed body. Add cross-implementation test vectors.

### P-03 · One embedded key, no rotation, writable trust store — P0 (M1)
**Pre:** key compromise, or a local attacker.
**Steps:** (a) The app embeds a single public key (§10 L154); a compromised key signs anything forever and there is no `key_id` to select a replacement. (b) Rotation needs a new app release; old manifests stay valid after rotation. (c) If the trust file lives under `APP_ROOT` (a per-user install in `%LOCALAPPDATA%`), a capsule at L1 can rewrite it (L-01) and then sign its own pool manifest; the pool fetch is attacker-controlled and persistent. (d) Only artifacts can be revoked, not keys.
**Spec (2.1):** §10 L154 "a key embedded in the application"; §3 T2 "embedded public key".
**Why it fails:** a single key with no id, rotation or revocation, stored in a writable directory, is not a trust root.
**Doc change:** `TRUST-ROOT-v1`: a keyring `{key_id, pubkey, not_before, not_after, status}` compiled into the binary (hash pinned in `operon/version.py`/build identity), at least one offline root plus an online signing key; manifests carry `key_id`; overlap windows and `key_revoked`; never load the keyring from `APP_ROOT/data`; document the rotation runbook and the re-signing path. Add CF-2: unknown key, revoked key, wrong key id.

### P-04 · Pool `name`/`version`/`id` are path and URL fragments without a grammar — P1 (M1)
**Pre:** a compromised publisher, or a template bug (defense in depth even with signatures).
**Steps:** a signed manifest with `name: "../../../Operon/data"`, `version: ".."`, or `id: "x/../../trust"`; the pool computes `dependencies/<ecosystem>/<name>/<version>/<sha256>/` and writes outside the pool. A URL template substitutes `{id}` into `https://host/{id}`, producing `https://host/../../evil` or `https://evil@host/`. Signature verification passes; the signer may be compromised or the bug is in the template.
**Spec (2.1):** §10 L146-152 manifest shape; L154.
**Why it fails:** signed data is still data; path and URL construction must be safe independent of who signed.
**Doc change:** `POOL-ID-v1`: `kind ∈ {interpreter,dependency,resource}`; `id/name/version/tag` match `^[A-Za-z0-9][A-Za-z0-9._+-]{0,63}$`, no leading dot, no `..`, no separators; `safe_join` plus `realpath` containment; URLs built from a parsed template with scheme/host/port allowlist, no userinfo, no traversal after percent-decoding. Errors `pool_id_invalid`, `pool_url_invalid`. Tests with `..`, `%2e%2e`, `@`, `#`.

### P-05 · Interpreter acquisition bypasses the pool and its manifest — P0 (M1)
**Pre:** any capsule with a Python environment lock.
**Steps:** §10 L158 says each lock records "the interpreter id and build sha256"; §19 M1 says the interpreter pool comes from `environment_store/acquisition.py`. That code runs `uv python install <patch>` and, when the exact patch is unavailable, falls back to a different patch of the same minor and records "the interpreter that was actually installed". So the same lock materializes different bytes on two hosts and the "build sha256" cannot be the identity it claims. `uv` itself is fetched by tag `0.9.11` through `tooling(...)` and downloads from the network, outside the signed-manifest model entirely.
**Spec (2.1):** §10 L158; §19 L247; §13.1 handshake `required_pool_entries[]`.
**Why it fails:** the one artifact that executes everything else is the one artifact the pool control does not govern.
**Doc change:** `INTERPRETER-LOCK-v1`: the lock records `{python_tag, abi, exact_build_sha256, source: pool}`; that exact build must be in the pool; `uv` is a provisioning tool that ingests the resulting tree into the pool and records its tree hash, never a runtime fallback. Absent exact build → `needs_pools` / `unsupported_interpreter`; no silent patch substitution. Add the interpreter build hash to `required_pool_entries`, the handshake and `executed_by`.

### P-06 · The environment prefix is writable by the code it runs — P0 (M3)
**Pre:** two steps, or two capsules sharing a lock.
**Steps:** (1) Step 1 (a malicious operator, or a compromised benign one) writes `sitecustomize.py` or `evil.pth` into the environment's `site-packages`. (2) Step 2 starts a new Python from the same prefix; `site` imports `sitecustomize` and processes `.pth` at startup, before any operator code. (3) The pool entry was hashed at materialization but the directory was mutated after; nothing re-verifies before step 2. (4) A later capsule with the same lock gets the implant. `-I` disables user site and `PYTHONPATH` but still imports `sitecustomize` from the prefix; `-S` would disable it but also drop site-packages.
**Spec (2.1):** §10 L158; §11 L167 "materialize the environment from the pool"; T2 covers download, not post-materialization.
**Why it fails:** `sitecustomize`/`.pth` are the canonical persistence mechanism for a writable Python prefix; hash-on-download does not help after first execution.
**Doc change:** `ENV-IMMUTABLE-v1`: pool entries are read-only to slots and re-verified on every materialization; a runnable environment is a per-run copy or overlay, never a shared writable prefix; interpreters start with `-I -B` and a scrubbed environment; a startup audit asserts no `sitecustomize`/`usercustomize`/`.pth` outside the signed set, else `env_poisoned`. Add CF-9 variants: mutate `site-packages` after materialization, plant a `.pth`.

### P-07 · The operator→application import direction is unconstrained — P1 (M3)
**Pre:** the app's `src/` is on `sys.path` (it is when the slot runs from the app tree), or `PYTHONPATH` leaks, or the slot is launched with `-m` from the capsule directory.
**Steps:** the operator does `import operon.control_api` / `from operon import application`, reads the service singleton, tokens, config and workspace paths, or monkeypatches `operon_sdk` before the slot writes the receipt. A capsule file named `json.py` shadows the stdlib for the operator. §11 L167's ABI test is "in a clean environment with no application `src/` on `sys.path`" — a test, not a runtime invariant.
**Spec (2.1):** §11 L167, L174 "application supervisor code never imports capsule content"; §17 L225 "sanitized environment variables".
**Why it fails:** "sanitized" is not testable and the document only forbids one direction (slot importing capsule); the reverse is the exfiltration path.
**Doc change:** `SLOT-ENV-v1`: explicit environment allowlist (no `PYTHON*`, no proxy vars, no user profile beyond a per-run temp); explicit `sys.path = [operator_root, capsule_sdk, env_site_packages]`; `-I -B -E`; cwd a per-run temp outside the capsule; a PEP 578 audit hook denies `operon.*`, `src.*` and any path outside the run root (`import_denied`). Test: a capsule `json.py` does not shadow stdlib; `import operon` raises inside a step.

### P-08 · `link` containment is a check, not a boundary; materialization is exfiltration — P1 (M5)
**Pre:** a host that allows `link` under an approved root.
**Steps:** (a) A hardlink inside the approved root points at `/etc/shadow`; `realpath` containment passes (the path is inside) while the content is outside. (b) A bind mount or junction inside the root maps outside; `realpath` resolves the final path but the mapping can be re-pointed between check and open, and `st_nlink` is not inspected. (c) "Materialize linked data into a content-addressed resource before a capsule must travel" turns a local read into a capsule that leaves the host, with no consent step. (d) `requires_host_paths` plus distinct errors is a path-existence oracle.
**Spec (2.1):** §10 L154.
**Why it fails:** containment by path string is not containment, and materialization is exactly the exfiltration primitive the trust model should forbid.
**Doc change:** `LINK-POLICY-v1`: host-level allowlist of roots (not operator-level); open `O_NOFOLLOW`, `fstat`, record `st_dev/st_ino`, reject `st_nlink > 1` and reparse points; size cap; re-check identity after the read. Materialization requires explicit per-run user consent and records origin in `inputs.json`; errors are indistinguishable (`resource_unavailable`). State that `link` never travels without consent.

### P-09 · `required_pool_entries[]` from the sender is an untrusted fetch primitive — P1 (M5)
**Pre:** a malicious capsule or sender.
**Steps:** the handshake names arbitrary `{kind,id,version,sha256}` entries; §13.1 returns `needs_pools` and §13.7 lets the remote fetch them through manifests and mirrors. The capsule chooses what the executor downloads and materializes: a disk/CPU DoS by naming large signed artifacts, a probe of which artifacts exist, and — if a `link` entry can be named — a host-path read.
**Spec (2.1):** §13.1 L187 `required_pool_entries[]`; §13.7 L193.
**Why it fails:** the list is treated as a requirement, not as untrusted input to be validated against the capsule's own locks and host policy.
**Doc change:** the receiver MUST derive required entries from the capsule's environment locks (not from the handshake), cap count and total bytes, reject unknown `kind`s and any entry not referenced by a lock (`pool_entry_unexpected`), and apply host policy to `link`. The handshake's list is advisory only and never triggers a fetch.

---

## 7. Slot, operator and local-trust attacks

### S-01 · T1's "primary control" is integrity, not authorization — P0 (sign-off)
**Pre:** the threat table is used as the security argument.
**Steps:** a capsule author (or anyone who hands the user a capsule) writes a malicious `operators/` package and computes matching `.sha/` and identity. Every §7 check passes. The operator runs with the slot user's rights and reads SSH keys, browser data, other capsules and pool contents. T1 lists "pre-execution hash verification" as the primary control against "malicious `operators/` executes host code" — it is not a control against that threat at all; it detects post-build corruption.
**Spec (2.1):** §3 T1 L59; §17 L225 already says "L1 is not a security boundary against untrusted capsules"; §19 gates L2 at M5 for "multi-tenant remotes".
**Why it fails:** the table's logic is inverted, so a reader concludes T1 is mitigated before M5. The gate is also too weak: L1 applies to a *local* capsule from a collaborator, not only to a remote tenant.
**Doc change:** rewrite T1: asset = host; threat = malicious capsule author; control = publisher signature + host policy + L2; status = "unmitigated at L1". State "a capsule is code; run only capsules from authors you would let run a shell". Make a signature a precondition for any capsule not built on this machine by this user, and add a UI consent string. Keep hash verification as an integrity row, separate from T1.

### S-02 · Single-tenant is not single-capsule: A reads B's inputs — P0 (M5)
**Pre:** a remote runs two capsules for the same tenant (the default model).
**Steps:** Capsule A's operator lists `workspace/sandboxes/` or the pool and reads capsule B's `inputs/` (possibly human sequences or unpublished structures), then exfiltrates. Both run as the slot user; L1 has no filesystem boundary. §17 L228 says remote hosts are "single-tenant trusted", but a tenant has many capsules, and the trust domain is defined as "one operator", not "one capsule".
**Spec (2.1):** §1 L27 trust domain; §17 L225-228; §13 L185 "does not need ... a workspace" (the slot still has the host filesystem).
**Why it fails:** tenant isolation is not capsule isolation; the document conflates them and never states a concurrency limit.
**Doc change:** state the invariant `ONE_CAPSULE_PER_ACCOUNT` (or per VM/namespace) until L2: a remote runs at most one capsule at a time under a dedicated account, with the pool read-only and no workspace. If concurrency is required, L2 is mandatory before M5, not after. Add a test: capsule A tries to read capsule B's inputs and must fail.

### S-03 · Slot SDK and capsule SDK are conflated — P0 (M3)
**Pre:** `sdk/` is optional and included by default.
**Steps:** (1) §11 L167 says `slot_main.py` "imports only the standard library and `operon_sdk`" — the slot's SDK. (2) §11 L174 says the SDK snapshot "may only be loaded inside the operator subprocess from the read-only `sdk/` allowlist" — the capsule's SDK. (3) An implementer puts `sdk/` on `sys.path` so `slot_main` can import it; the capsule's `operon_sdk/__init__.py` now runs in the slot process, can monkeypatch the receipt writer or read the lease token. (4) The "allowlist" is `sdk/manifest.json`, which the capsule also supplies; two SDK versions coexist and `executed_by.sdk_version` records whichever was imported.
**Spec (2.1):** §11 L167, L174; §7 L118.
**Why it fails:** the document never distinguishes the trusted slot SDK from the untrusted capsule snapshot, and the allowlist is self-declared.
**Doc change:** `SDK-SPLIT-v1`: `slot_sdk` ships in the version tree, is versioned with `SLOT_ABI`, and is the only SDK `slot_main` may import; `capsule_sdk` lives in `sdk/`, is verified against the identity view, and loads only in the operator process. State that capsule `sdk/` is never on the slot's `sys.path` and that the slot SDK is never copied into the capsule. The receipt records both. Add a test that monkeypatches `sdk/operon_sdk` and asserts the slot's receipt writer is unaffected.

### S-04 · `memory.json` is operator-authored and trusted by later steps and resume — P0 (M3)
**Pre:** a malicious or buggy operator.
**Steps:** (1) §11 L171 says the step writes `memory.json`; §12 L180 rebuilds resume state from it. (2) Step 1 writes `{"artifacts":["../../../other/steps/02/result.json"], ...}` or an absolute path; step 2's slot resolves it and reads outside the sandbox, or trusts forged values as engine-produced. (3) The content is covered by the step hash, but the author is the attacker, so coverage proves nothing about truth. (4) On resume, memory from an unverified tail is used to rebuild state (R-02/R-07).
**Spec (2.1):** §11 L171; §12 L180; §6 L106 `memory.json`.
**Why it fails:** memory is both an operator output and a trusted input; the document never says which fields are engine-owned or how paths are confined.
**Doc change:** `MEMORY-CONTRACT-v1`: a schema with `engine` and `operator` sections; engine fields written by the slot after validating declared outputs; operator fields are opaque values with size/type limits and no path semantics; every artifact reference is a relative path under the step's `outputs/`, resolved with `safe_join`, `lstat`ed and hash-checked; absolute paths, `..`, URLs and symlinks are `memory_invalid`; memory from an unverified attempt is never used.

### S-05 · Binaries in `operators/` bypass the platform matrix and pool provenance — P1 (M2)
**Pre:** a capsule author ships a `.pyd`/`.so`/`.dll` in `operators/<pkg>/`.
**Steps:** §9 says operator sources are "platform-neutral and stored once" and platform-specific binaries live in the pool by tag and hash. Nothing rejects a binary in `operators/`; the slot copies it, the operator `ctypes.CDLL`s it, `platforms.json` claims all platforms, and the dependency fingerprint never sees it.
**Spec (2.1):** §9 L136-138.
**Why it fails:** the "sources only" claim is unenforced; a native payload defeats the platform matrix and the pool's provenance.
**Doc change:** `OPERATOR-CONTENT-v1`: `operators/` is restricted to a text-extension allowlist (`.py`, `.json`, `.md`, `.yaml`, `.toml`, `.txt`, `.csv`, size-capped); any binary/executable extension is `operator_binary_rejected`; native code must be a pool `resource`/`dependency` with a platform tag and hash, declared in the lock. Scan at build, test the reject.

### L-01 · No ACL model; the pool and trust root can be writable — P1 (M1/M4)
**Pre:** a per-machine install, a shared workstation, or `--install-dir` into a shared path.
**Steps:** (a) The pool follows the install parent; if `APP_ROOT` is under `Program Files` or a shared directory, the pool is writable by other local users → poisoning (P-06) and key replacement (P-03). (b) Inherited ACEs from `C:\` can grant `Users: Modify`; the installer does not reset them. (c) `data/installation.json`, a file-based keyring and `run.lock` live under a user-writable tree; any same-user process, including a capsule, edits them. (d) `%LOCALAPPDATA%` can roam.
**Spec (2.1):** §4 L69-90 (`--install-dir`), §14.
**Why it fails:** no ACL model is stated; "per-user install" is assumed, not enforced.
**Doc change:** `ACL-MODEL-v1`: supported deployment is per-user, non-roaming, `stable_root` under `%LOCALAPPDATA%`; at startup verify the pool and stable root are owned by the current user/SYSTEM and not writable by `Everyone`/`Users`/`Authenticated Users` (`unsafe_permissions`); the installer creates the pool with a protected DACL (no inheritance) and `0700` on POSIX; the trust root lives in the signed binary, not the data dir; document or reject per-machine mode.

### L-02 · The app proxy is an unauthenticated egress path and a credential source — P1 (M3/M5)
**Pre:** any capsule.
**Steps:** (a) The operator inherits `HTTP(S)_PROXY`, `NO_PROXY`, or a proxy token from the slot environment. (b) It connects to the local app proxy (loopback, likely unauthenticated or with a user-readable token) and fetches arbitrary URLs; the proxy's host allowlist may apply only to pool downloads. (c) It reads the proxy credential file under `data/` and exfiltrates. (d) On a remote, the pool-sync proxy is reachable and can be used to scan the local network.
**Spec (2.1):** §10 L154 "HTTPS proxies are allowed only through the application proxy"; §13.7 L193.
**Why it fails:** the proxy is described as a control but not as a capability-scoped service; at L1 the capsule can call it directly.
**Doc change:** `PROXY-CAPABILITY-v1`: the proxy listens on a per-run Unix socket/loopback port with a per-run capability delivered only to the slot; it enforces host, method and path allowlists for pool URLs and forwards nothing else; credentials never enter the operator environment; denied destinations are logged. At L2, deny egress except that socket.

### L-03 · Workspace sharing and multiple app versions — P1 (M4)
**Pre:** workspace/pool on OneDrive/Dropbox/SMB/NFS; two users; 5.x and 6.0 installed; a rollback.
**Steps:** (a) `FileLock`/`flock` semantics are unreliable on SMB/NFS, `rename` atomicity differs, hardlink counts (used by `TransferStore.capacity`) are not preserved by sync clients, and a sync client copies `run.lock`/`receipt.jsonl` mid-run. (b) 6.0 uses `stable_root/pool`, 5.x uses `data/environments`; both run and both GC; the 5.x GC does not know 6.0 pins and deletes an environment in use. (c) The pool layout has no version marker, so a newer shell and an older shell write different layouts into one root.
**Spec (2.1):** §4 L83-94; §5 L94; §14.
**Why it fails:** the protocol's crash/lease assumptions are local-filesystem assumptions the document never states, and the pool is shared mutable state across versions with no writer model.
**Doc change:** `WORKSPACE-LOCAL-ONLY`: a local filesystem with advisory locks and atomic rename; a network/roamed path is refused (`unsupported_workspace`) or runs in a warned single-writer mode; detect known sync clients. `POOL-LAYOUT-v1`: `pool/layout.json {version, writer_min_shell}`; an unknown version opens read-only (`pool_layout_too_new`); GC takes a pool-wide writer lock and honors pins from all live shells in `stable_root/pins/`; a newer layout is never written in place.

---

## 8. Operations attacks

### O-01 · Uninstall/purge deletes a pinned or running sandbox's tree — P0 (M4)
**Pre:** a long-running capsule; the user uninstalls or purges.
**Steps:** §14 L197-200: uninstall removes `APP_ROOT` and keeps workspace/pool; purge flags remove capsules "explicitly". §4 L90 says a tree referenced by a running slot "is pinned and never pruned" — but uninstall is not pruning: it deletes `APP_ROOT` wholesale, including the `versions/<ver>` tree the running slot executes from. Purge has no `sandbox_in_use` check, no stop-and-confirm, and no export-before-purge.
**Spec (2.1):** §4 L90; §14 L197-200.
**Why it fails:** the pin invariant is scoped to GC/prune, not uninstall/purge; the running process is not protected, and the document's own promise ("capsules runnable after uninstall") is false for in-flight runs.
**Doc change:** `LIFECYCLE-LOCK-v1`: the slot holds an OS-level lock/handle on its version tree and sandbox for the whole run; uninstall/purge enumerates locked trees and sandboxes and refuses with `sandbox_in_use`/`slot_in_use` unless `--force-stop` first stops them cleanly and reports; purge requires `--purge` plus typed confirmation and exports the receipt. Add CF-12 covering upgrade *and* uninstall.

### O-02 · GC decides liveness from a timestamp — P0 (M1)
**Pre:** a long step, a suspended laptop, a clock jump, or a restored backup.
**Steps:** §10 L160 "Running and pinned sandboxes are never collected", but the only liveness signal is `heartbeat_at` in `run.lock` (R-05). (1) A long step stalls the heartbeat. (2) GC treats the sandbox as abandoned and deletes `steps/` and the receipt. (3) On POSIX the running step still writes to unlinked inodes; outputs vanish and the receipt says completed (or is gone). (4) A restored backup has pins in the future/past; behavior is undefined.
**Spec (2.1):** §10 L160; §7 L115; §3 T6.
**Why it fails:** time is not a lock; "never collected" is not enforced by anything the slot holds.
**Doc change:** `GC-PIN-v1`: the slot holds an exclusive OS lock (or an open handle with delete-sharing denied) on `sandboxes/<id>/.active` and on each pool entry it materializes; GC attempts the same lock non-blocking and skips on failure; pins are a durable registry with `pid` + process start time + `boot_id`, not timestamps; GC never deletes a sandbox with a live lock, a live pid on the same boot, or an unreleased pin; a stale pin requires the R-01 take-over proof. Add a crash/GC test.

### O-03 · Disk full at the step write or the receipt append — P1 (M3)
**Pre:** the disk fills during execution (not at build).
**Steps:** (a) §10 L160 covers build/install only. (b) A step writes a large output and hits ENOSPC; the operator may catch the exception and continue, producing a truncated file that hashes consistently and is recorded `completed`. (c) If the receipt append fails, the slot may continue or crash; if it crashes, resume re-runs a side-effecting step (R-02). (d) Pool `.part` and staging trees compete for the same bytes.
**Spec (2.1):** §10 L160; §11 L173.
**Why it fails:** ENOSPC is unspecified exactly where correctness depends on a durable write.
**Doc change:** `DISK-POLICY-v1`: preflight before each step (`expected_output + receipt_headroom`), fail before starting (`disk_low`); reserve fixed receipt/cursor headroom; on ENOSPC mark `step_failed(disk_full)` and fsync what is durable; on receipt-write failure stop and write a separate durable marker; add CF-5 at step write and at receipt append.

### O-04 · Lease TTL and reservation expiry depend on wall clocks — P1 (M5)
**Pre:** a VM or container with a skewed clock.
**Steps:** `expires_at` from the receiver is compared with the sender's clock; a remote 1 h ahead rejects every token, 1 h behind accepts expired tokens and leases. `heartbeat_at` and `seq` cross hosts; a skew makes a receipt look out of order or a lease stale.
**Spec (2.1):** §13.2 L188 `expires_at`; §7 L115 `heartbeat_at`; §7 L117 `seq`.
**Why it fails:** no clock authority, no skew tolerance, no monotonic component.
**Doc change:** `TIME-v1`: the receiver is the clock authority for its own TTLs; the handshake exchanges `server_time` and requires `|skew| ≤ 30 s` (`clock_skew`); local durations use monotonic clocks; ordering uses `seq` + `epoch`, never timestamps; `expires_at` is informational to the sender and enforced only by the receiver.

---

## 9. Contract gaps and P2 observations

### X-01 · Error codes and capabilities are names without a contract — P1 (M4)
The document names `needs_slot`, `schema_mismatch`, `incompatible`, `verify_failed`, `unsupported_platform`, `unsupported_resource`, `needs_pools`, `invalid_graph`, `input_outside_root`, and uses `cancel_requested` as if it were an error. There is no table of code → HTTP status → CLI exit → retryable → user action → quarantine. The capability registry (§16 L213-219) defines only `sandbox.create`; the design's own states need `sandbox.run` (a separate execution permission), `cancel`, `resume`, `export`, `delete/purge`, `receipt.read`, `pool.sync`, `pool.gc`. Without them the adapters invent paths and scopes, and the parity test cannot assert authorization for actions that do not exist.
**Doc change:** `ERRORS-v1` and a complete capability table with `scope`, `idempotency`, `errors`, `since`, HTTP method/path, CLI, MCP and UI, including one unauthorized negative case per capability. Add every code introduced in this report (`identity_mismatch`, `receipt_epoch_stale`, `resume_unsafe_effect`, `extract_limit_*`, `manifest_replayed`, `pool_entry_mutable`, `env_poisoned`, `sandbox_in_use`, `clock_skew`, `unsafe_permissions`, `staging_race`).

**P2 observations (no full walkthrough):**
- **P2-1** `executed_by.slot_path` (§7 L118) writes a host absolute path into a portable capsule; it leaks the remote layout and is forgeable. Record `slot_abi`/`slot_version`/`slot_tree_sha256`, not a path.
- **P2-2** Receipt lines have no length cap or CRC. A step id or error string can inject megabytes per line or, if any field is written unescaped, a newline (`receipt_line_injected`). Bound line size; hash each line into the chain.
- **P2-3** `keep pinned plus the last N (N=20)` (§10 L160) with "pinned never collected" has no pin-expiry rule; a machine that pins every run grows without bound. Pins need an owner, a TTL for manual pins, and a count/byte cap.
- **P2-4** Step stdout/stderr, `result.json` and `memory.json` have no size cap or rotation; a step can fill the disk through logs while the quota accounting only sees outputs.
- **P2-5** Operator slicing by the frozen graph misses dynamic imports; a capsule can pass on a machine that happens to have the package and fail on a clean remote. Declare `requires.imports` per operator and validate the closure at build.
- **P2-6** If a `manifest.json` is itself listed as an entry of the tree it describes, the same fixed-point problem as H-01 appears at a second level. Derive the entry list from the directory walk; never store it inside the hashed set.

---

## 10. Normative artifacts the document must add

These are the minimum new normative pieces; each closes a family above, not one finding.

1. **`CAPSULE-MANIFEST-v1`** — identity view, digest taxonomy, `CAPSULE-PATH-v1`, mode policy, exclusion list, canonical JSON, and cross-language test vectors (H-01, H-04, H-06, P-02).
2. **`RECEIPT-STATE-v1`** — line schema `(seq, step_id, attempt, state, epoch, step_sha256, sandbox_sha256)`, append/fsync/cursor protocol, torn-line policy, signed head + local anchor, effect ledger, and the three state tables (R-01…R-07, S-04).
3. **`SLOT-ABI-v1`** — `slot_sdk` vs `capsule_sdk`, environment allowlist, explicit `sys.path`, import audit, one process per step, read-only step inputs (H-05, P-07, S-03).
4. **`REMOTE-CAPSULE-v1`** — transport and principal authentication, accept-token state machine, reservation ledger and quotas, extraction budgets and staging rules, return verification, pool-entry validation (T-01…T-04, H-03, P-09).
5. **`POOL-MANIFEST-v1`** — keyring and rotation, freshness/sequence/floor, revocation, canonical JSON, pool id grammar, interpreter lock, read-only materialization (P-01…P-06, P-08, L-01).

Error and state tables are not annexes: put the state table in §7.2 and the error table in §16, because the adapters and the tests read them.

---

## 11. Tests to add (beyond CF-1..CF-12)

- **CF-13** Tamper `operators/` and `.sha/` together; remote return with a valid id; both must fail before execution.
- **CF-14** Remote resume without an anchor; forged receipt claiming completion; must refuse `receipt_unauthenticated`.
- **CF-15** Kill between `effect_begin` and `effect_committed`; resume must `resume_unsafe_effect`, not re-run.
- **CF-16** Two writers with the same token, one from a restored copy; the stale epoch must be rejected by the reader.
- **CF-17** Extraction matrix: sparse tar, PAX override, `..\`, `C:`, UNC, `\\?\`, duplicate normalized names, 100k entries, 10 GiB decoded from 10 MiB compressed; each must fail with a distinct code and leave no partial tree.
- **CF-18** Manifest replay (old valid signature), stale `expires_at`, unknown/revoked `key_id`, duplicate-key JSON; each must fail before any URL is used.
- **CF-19** Step 1 writes `sitecustomize.py`/`.pth` into the prefix and mutates step 2's params; both must fail at step 2.
- **CF-20** Uninstall/purge with a running slot and with a pinned sandbox; must refuse `sandbox_in_use` and preserve the tree.

---

## 12. What would change the verdict

- A normative identity section with an identity view and digest taxonomy, and a verifier whose expected values come from that identity — closes H-01, H-02, H-05, H-07.
- A receipt state machine with epoch CAS, an effect ledger and a mandatory anchor for cross-domain resume — closes R-01…R-03, R-06, R-07.
- An extraction specification with budgets, a path grammar and fd-relative extraction — closes T-03 and H-04's Windows half.
- A real trust root (keyring, rotation, freshness, canonical encoding) and a pool that owns interpreter acquisition — closes P-01…P-05.
- An explicit statement that L1 is single-capsule-only, plus the removal of hash verification from T1's control column — closes S-01/S-02.
- Lifecycle locks for GC and uninstall — closes O-01/O-02.

Until then, the correct status of revision 2.1 is **"capability sketch with named controls"**, not "design with the P0 findings folded in". The implementation pause in §22 is the right call; the sign-off should not happen.

---

## Appendix — Section map used in this report

| Topic | Revision 2.1 lines |
| --- | --- |
| Trust model / T1 | §3 L57-65 (T1 L59) |
| Layout, pool location | §4 L69-90 |
| Capsule tree | §6 L96-110 |
| Identity, receipt, lease, sha chain | §7 L112-120 |
| Hash coverage | §7.1 L122-128 |
| Input migration | §8 L130-132 |
| Operator slicing / platforms | §9 L134-140 |
| Pools, manifests, locks, quotas | §10 L142-160 |
| Step execution | §11 L162-174 |
| Resume and cancel | §12 L176-181 |
| Remote execution | §13 L183-193 |
| Install / upgrade / uninstall | §14 L195-201 |
| Capability registry | §16 L209-221 |
| Isolation | §17 L223-230 |
| Milestones | §19 L245-251 |

No source, test, or other document was modified. This report was created at `docs/coverage/arch-review-adversary-v21-2026-12-10.md`.
