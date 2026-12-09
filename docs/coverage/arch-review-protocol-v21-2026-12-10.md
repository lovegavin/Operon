# Protocol / conformance review — sandbox-capsule v2.1

Target: `docs/design/sandbox-capsule.md` (canonical, revision 2.1, 275 lines).
Repository: `Operon` at HEAD of `main`, 2026-12-10. Method: read-only. No application was
started, no test was run, no file other than this report was written.

## Verdict

**REJECT-as-drafted.** Findings: **P0 = 8, P1 = 14**, plus 3 P2 notes.

The design is a good architecture sketch but it is not yet a *protocol*: several sections
state a mechanism that the repository contradicts, and the four frozen-spec deliverables
(§19 M1, D6) do not contain enough information for two independent implementations to
agree. The two most severe defects are `SLOT-ABI-v1` (§11) — the "no application source on
`sys.path`" claim is false and the proposed entry point cannot execute any shipped operator
— and `HASH-COVERAGE-v1` (§7.1), which omits the normalization rules that decide the hash on
Windows vs Linux.

Sign-off in §22 should not be given until P0-01..P0-08 are closed by text, each with a test
vector. P0-03, P0-04 and P0-07 must be closed before M1 freezes `REMOTE-CAPSULE-v1` and
`RECEIPT-STATE-v1`; otherwise the freeze itself is premature.

---

## P0 findings

### P0-01 — §11 false claim: a step cannot run without the application tree

Spec: `sandbox-capsule.md:5` ("the slot entry is standalone (`slot_main.py`, no application
source on `sys.path`)"), `:162-175` ("`slot_main.py` that imports only stdlib and
`operon_sdk`; … no application `src/` on `sys.path`").

Reality — the application tree is *injected* into every step process:

- `operon/environments.py:628-634` — `worker_environment(python, paths, tools)` builds
  `env = os.environ.copy()`, pops only `PYTHONHOME`, then
  `entries = [str(code_root())]` … `env['PYTHONPATH'] = os.pathsep.join(entries)`.
- `operon/environments.py:400-406` — `code_root()`: "Locate the checkout that provides both
  ``operon`` and ``src``." The app deliberately guarantees both.
- `operon/targets.py:32-38` — `command()` writes `{'paths': [str(ROOT), …]}`;
  `operon/runtime_bootstrap.py:21` — `sys.path[:] = list(dict.fromkeys([*paths, *sys.path]))`.
  ROOT is therefore first on the path of every isolated worker.
- `operon/env_worker.py:154` — `from src.core.forms import Form`; `:158-171` `src.core.files`
  and `src.task.context`-shaped `Context`; `:134-144` `from src.task.step.steps import
  _resources_common`. `operon/isolated_worker.py:57` — `from src.task.context import
  Context`.
- Consequence: `import src.web.service` / `import operon.installation` succeed inside a step.
  Application source is reachable, so `SLOT_ABI` cannot bound the API surface a step uses.

Second half of the same defect: `operon_sdk` does not contain what a step needs.
`operon_sdk/__init__.py:10,37` export a fixed `_EXPORTS` map; the package has no `Step`,
`Form`, `FileArtifact`, `Context`, `StepError`, `memory`, `artifacts`, `Reader` base, or
`ctx.event` runtime. `library/seed/operators/acf.py:1-15` imports `src.core`,
`src.task.context`, `src.task.step.base`, `src.task.step.steps._resources_common`; its
`run` body uses `ctx.memory.values['submodules']` (`:44`). Census of `library/seed`:
20/20 operators annotate `ctx: Context` and subclass `src.task.step.base.Step`; 14 use
`ctx.memory.values`; 11 use `ctx.memory.get`; 12 construct `Form`; 14 construct
`FileArtifact`; 9 raise `StepError`; 4 touch `ctx.artifacts`; 0 import `operon.*`.

Impact: on a clean remote with no app tree (§0, §3 T1, §10) every step raises
`ModuleNotFoundError`; locally it passes only because of `worker_environment()`. The
design's own acceptance test "capsule A runs on machine B without an operator library"
(§20) would fail on the first operator.

Exact edit: in §11 replace the second sentence of the entry-point bullet with the normative
runtime list in §Q3 below and add to §2 a row `STEP_RUNTIME` (major = the ABI-1 surface:
`Step`, `Form`, `FileArtifact`, `Context`, `StepError`, `Reader`, encoders); state that the
slot runtime ships *inside* `<slot>` and is version-pinned, so it is not "application
source" but is also not free. Add to §3 a control: "the slot may import only `sys.stdlib`,
`operon_sdk`, and the slot runtime namespace `operon_slot`; any other absolute import is a
`slot_abi_violation` at load time."

### P0-02 — §7.1 is not precise enough for identical hashes on two clients

`capsule_sha256` is defined at `:124` as "byte-exact POSIX path, entry type, mode normalized
to 0644/0755 (execute bit only), content sha256; sorted byte-wise by path". Missing, each of
which changes the digest:

1. **Unicode normalization.** Repository-wide grep finds no `unicodedata`, no NFC/NFD, no
   normalization step anywhere. A capsule authored on macOS (NFD HFS+) and rebuilt on Linux
   (NFC) hashes the same logical file name differently, and §7.1 says nothing. Need:
   "entry names are normalized to NFC before hashing; names that are not already NFC are
   rejected at build".
2. **Case collisions.** Rules exist only as a rejection, not as identity:
   `operon/library_bundle.py:117` `len({n.casefold() for n in names}) != len(names)` →
   "Duplicate library archive entries". Without the same rule a capsule can contain `A.py`
   and `a.py`, hash stably on Linux, and overwrite on Windows/APFS. Need: casefold-unique
   entry set, rejected at build.
3. **Sort key.** §7.1 says "sorted byte-wise by path", which is right, but the repo has the
   counter-example twice: `operon/remote/provision.py:92-94` — "Sort by archive member name,
   not by Path: PurePath ordering folds case on Windows, which would permute the tar and
   change the digest on that host" — while `operon/library_bundle.py:92` does exactly the
   forbidden thing: `sorted(staging.rglob("*"))`. Need: "sort by the UTF-8 bytes of the
   normalized POSIX path; implementations must not sort `Path` objects".
4. **Modes on Windows.** §7.1 normalizes to 0644/0755 but Windows has no execute bit;
   `portable.py:212` deliberately `chmod(0o755)` for `run.sh` while
   `provision.py:99` (`member.mode = 0o644`) throws every mode away. A capsule built on
   Windows records 0644 for a Linux-authored `run.sh` and the extracted file is not
   executable. Need an explicit rule: "0755 only for `*.sh` and files whose POSIX mode has
   any execute bit; on Windows the builder derives the bit from the recorded source mode,
   and `run.sh` is always 0755", plus an extraction step that applies modes.
5. **Windows path spellings.** `operon/bytecode.py:10-16` returns `\\?\C:\…` / `\\?\UNC\…`,
   `:19-21` `io_path()` keeps the prefix, `:42-56` `executable_path()` strips it below 260
   UTF-16 units and re-adds it above. A builder that hashes `io_path()` output emits
   `\\?\…` entry names; §7.1 must say "entry paths are produced from `Path.parts`, never
   from `os.fspath` of an `io_path`", and pin the 260-boundary rule out of the hash.
6. **Empty files/dirs are stated, not encoded.** "Empty directories are listed" (`:124`)
   conflicts with transport: `provision.source_archive` writes only files, and
   `TransferStore.materialize` publishes a byte stream, so an empty directory cannot survive
   a round trip in either existing mechanism. Either drop empty dirs from the identity or add
   a directory entry type with a size-0 record and require extraction to create it.
7. **The four primitives are never related.** `:110` lists `original_sha256`; `:114` says
   `sandbox_id` is "the sha256 of the capsule content at initialization"; `:124` defines
   `capsule_sha256`; `:120` defines per-step `sandbox_sha256` and `step_sha256`;
   `:126` defines `archive_sha256`. Nothing says whether `sandbox_id == capsule_sha256`
   at init (it must, or the "identity never changes" claim is untestable), whether
   `original_sha256` is a fourth hash or an alias, or what `step_sha256` covers (step
   directory? operator sources? result?). `step_sha256` is *never defined at all*.
8. **Exclusion set is self-contradictory.** `:127` excludes `.sha/` from the tree hash,
   while `:119-120` makes `.sha/` the verification truth. Deleting `.sha/` leaves
   `capsule_sha256` unchanged but destroys pre-execution verification; a receipt-only change
   is likewise invisible *and* the receipt is not chained: `sandbox_sha256` is a tree hash,
   not `H(line N ‖ line N-1)`, and `receipt.jsonl` is excluded from that tree hash — so
   **truncating the last receipt line is undetectable**. Need `prev_sha256` per receipt line,
   and either a head hash stored outside the capsule or the receipt included in identity.

Exact edit: extend §7.1 with a numbered normative list (normalization, casefold uniqueness,
sort key, modes, path source, empty entries, exclusion audit), add a "primitives" table
`name | covers | changes when | consumer`, and add receipt-line chaining
(`prev_sha256`, `receipt_head` in `sandbox.json`).

### P0-03 — §13 transport does not fit `remote/protocol.py`

Spec `:189`: "single-stream `PUT` fast path … up to `max_stream_bytes` (default 8 GiB) …
The 128 MiB message limit applies to JSON control messages, not to capsule transfers."

Reality:

- `operon/remote/protocol.py:9-10` — `VERSION = 1`, `MAX_MESSAGE = 128 * 1024**2`.
- `:15-23` `frames()` json-serializes the **whole value**, rejects `> MAX_MESSAGE` *before*
  compression, base64+zlib-encodes it, splits into 768-character parts, and pads each part to
  1023 characters. One JSON message = one complete buffer in memory, sender side.
- `:31-48` `transmit()` writes part by part and **waits for a per-part ACK** (15 s, 3
  attempts). There is no streaming and no pipelining.
- `:51-87` `Decoder.feed()` buffers every part in `self.pending[digest]['parts']` until all
  parts arrive (`total <= 250000`), then inflates with cap `MAX_MESSAGE+1`.
- `operon/remote/server.py:1543-1566` — the SSH bridge is strictly serial: read line →
  `decoder.feed` → `dispatch_with_recovery` → `transmit(response, 'R', …)`. A long `run`
  blocks the channel; `operon/remote/client.py:208-209` `call()` holds `self.lock` for the
  whole RPC.

Consequences: (a) an 8 GiB single message is 64× over `MAX_MESSAGE`, and even the raw JSON
holding base64 of 8 GiB cannot be built; (b) "the 128 MiB limit does not apply to capsule
transfers" has no carrier — every byte today travels inside a JSON RPC parameter
(`transfer_begin/transfer_chunk`, `operon/remote/transfers.py:197-265`, chunks ≤ 1 MiB at
`:23-25`); (c) `TransferStore.begin(sha256, bytes, name)` (`:197`) takes the declared size
from the *client* and `chunk()` bounds writes by that declared size (`:246-247`), so
"every receive enforces `max_bytes`" needs a new parameter and a new check; (d) no
`expires_at` and no TTL exist in `TransferStore` at all.

Exact edit: in §13 delete the `PUT`/8 GiB paragraph, state "all capsule bytes travel through
`transfer_begin`/`transfer_chunk` (≤1 MiB per chunk, resumable, sha-keyed) or a new
`capsule_put` op that must be added to `protocol.py` with its own length prefix; JSON control
messages stay ≤ 128 MiB", and add a `max_bytes` argument to `transfer_begin` plus an
`expires_at` reap rule. Name the new ops (`capsule_reserve`, `capsule_put_begin/chunk/end`,
`capsule_status`, `capsule_cancel`) and bump `VERSION` to 2 with a capability gate.

### P0-04 — §7/§12 receipt state machine is incomplete and the fencing model is unsound

States implied by the design: `initialized, queued, running, waiting, cancelled, failed,
completed` (`:112-113`) plus `interrupted` (`:178`), `unverified` (`:179`),
`cancel_requested` (`:181`), `step_failed` (`:170`). Four of the eleven are absent from the
state list; §12 never says whether `unverified`/`step_failed` are run states or step
properties, so "done" is ambiguous and every consumer must guess.

Unclosed races (see the full matrix in §Q2):

1. **Cancel during `queued`/`waiting`.** §12: "only the lease holder writes `cancelled`".
   In `queued` there is no holder, and in `waiting` the holder is blocked on a pool
   reservation; the rule makes cancel impossible in exactly the two states a user is most
   likely to cancel from.
2. **Remote loss after `accept`.** The token is consumed, transfer may be complete and the
   step may be running; local cannot distinguish "not started" from "running". The design has
   no `recovery_required` state — but the codebase already uses one:
   `src/web/remote_service.py:1146` `TERMINAL_JOB_STATES = frozenset({'complete', 'failed',
   'cancelled', 'interrupted', 'recovery_required'})`, and
   `operon/pool_service.py:213-226` documents precisely this failure: "Jobs left behind by a
   crash … may still read ``running`` or ``recovery_required`` even though their worker
   process died with the pool."
3. **Lease steal / split brain.** `:115` says writers present a `fencing_token`, but never
   says readers *reject* lines whose token differs from the current `run.lock`, nor where the
   monotonic token sequence is stored. After a takeover the thief overwrites `run.lock`, so
   old and new lines both "match" some token and a stale writer's append is indistinguishable
   from a fresh one.
4. **Ordering contradiction.** `:178` requires `running → interrupted` "on startup" while
   `:115` requires the recovery path to verify the sha chain "first". You cannot write
   `interrupted` only after verification and still tell a reader the lease is stale; the
   write ordering must be inverted (`interrupted` first, with `recovery_attempt` id, then
   mark `unverified`).
5. **Newer schema.** No rule for reading a receipt with unknown `seq` kinds or a newer
   `sandbox_schema`; §18 row 7 refuses the capsule but nothing says what an old reader does
   with an already-written newer receipt (must be: forward-compatible read, unknown events
   retained, head hash still verified).
6. **Terminal-decision rule.** `operon/pool_service.py:784-807` already encodes the correct
   rule and the design contradicts it: "Late cancellation acknowledges the durable terminal
   decision; it must not overwrite it or strand the parent workflow" (catches
   `StaleRevisionError`, then sets `cancel_requested`/`cancel_state`). §12 instead gives local
   a `cancelled` write right and tells the remote to reconcile later — two writers, one
   durable record.

Exact edit: replace `:112-121` with a state table (`state | writer | allowed next states |
terminal? | on-disk evidence`) and a transition table; add `recovery_required`
(local-only, when an `accept` was consumed and no receipt line names the writer), make
`cancel_requested` a *flag* on a run state rather than a state, add `lease_epoch` lines and
"readers take the highest epoch and stop at the first gap", and state the terminal-decision
rule verbatim.

### P0-05 — §2 claim about a single version source is false

Spec `:47`: "All four protocol values live in one source (`operon/version.py` exposed
through `operon_version`). `scripts/check_version_consistency.py` covers them plus an N/N-1
compatibility matrix."

- `operon/version.py` **does not exist**. The version source is `operon/__init__.py:29-39`
  (`_version()` reads `pyproject.toml` via regex, else `metadata.version("operon-studio")`,
  else `"0.0.0+unknown"`).
- `operon_version` is an MCP tool, not a protocol source: `operon/mcp_server.py:1267-1271`
  `def operon_version() -> dict: return client.request('/v1/version')`.
- `scripts/check_version_consistency.py` checks exactly four app-version locations
  (`pyproject.toml`, `frontend/package.json`, `desktop/OperonStudio.csproj`,
  `installer/OperonSetup.csproj`, optional `--manifest`). No protocol major, no N/N-1 matrix,
  no `SLOT_ABI`/`SANDBOX_SCHEMA`/`REMOTE_PROTOCOL` string in any file.
- Repo-wide grep for those three names: **0 hits in code**, only in the design and prior audit
  docs.

Exact edit: replace `:47` with "the three protocol majors are declared in
`operon/protocols.py` (new) as `SLOT_ABI`, `SANDBOX_SCHEMA`, `REMOTE_PROTOCOL` and exported
through `operon_version`; `check_version_consistency.py` is extended to check them plus an
N/N-1 fixture; `APP_VERSION` stays informational." Mark the new file and the script change as
M1 deliverables in §19.

### P0-06 — §18 matrix rows are not enforceable against `remote/client.py`

`operon/remote/client.py:103-147` is the whole compatibility gate today:

- `:112-113` sends `{'version': 1, 'protocol_version': VERSION, 'operator_protocol':
  PROTOCOL_VERSION}` where `VERSION=1` (`protocol.py:9`) and `PROTOCOL_VERSION` comes from
  `operon_sdk.protocol` (3);
- `:136-140` `if managed and build and remote_build: if not matches(build, remote_build):
  raise RemoteError(…, code='stale_build')`;
- server side `operon/remote/handshake.py:54-70` requires exact `int` equality on
  `version`/`protocol_version`/`operator_protocol` and a subset of `CAPABILITIES`
  (`:28-34`), else `HandshakeError(f'Incompatible {key}: server requires {expected}')`.

Nothing carries a capsule, so §18 rows 6 and 7 (`needs_slot`, "capsule schema newer than
shell") have no field to inspect. There is no app-version comparison (row 4), no
`require_exact_build` switch (row 5 — the existing check is unconditional for managed
profiles and absent for unmanaged ones), no `needs_pools` (rows 2, 8 — `operon/managed_pool.py`
is a *job* pool), and no error text that names "which side upgrades" (rows 3, 6): the client
message at `:131-133` is a fixed Chinese sentence.

Cross-platform: the matrix has no platform row. Windows→Linux capsule is accepted with no
conversion defined; the repo's own precedent is to refuse:
`operon/portable.py:100-101` `if record.get('platform') != sys.platform or
record.get('machine','').lower() != platform.machine().lower(): raise PortableError('Build and
runtime platform must match for verification')`. Combined with P0-02 items 4–5 (exec bits,
`\\?\` paths) and CRLF: `portable.py:210` writes `run.cmd` with CRLF and `run.sh` with LF,
but nothing in §9/§18 says a `.sh` copied through Windows keeps LF or that a `.py` with CRLF
still hashes equal to the Linux twin after a build-host re-save.

Exact edit: add an "enforced by" column to every §18 row naming the RPC and the error code,
add rows for `platform` (default: same `sys.platform`, override only with an explicit
`allow_cross_platform` and a conversion list: LF for `.sh`, exec bits from manifest,
`\\?\`-stripped paths, casefold check), and state that the handshake gains
`{'slot_abi','sandbox_schema','remote_protocol','capsule_sha256','platform'}` under a
**new** `capsule_handshake` op so `VERSION=1` clients are unaffected.

### P0-07 — cancel has no transport; the "ask the remote holder" path deadlocks

§12 `:181`: "A local cancel asks the remote holder to cancel". There is no path for that
request:

- `operon/remote/client.py:208-209` `def call(...): with self.lock:` — one in-flight RPC per
  connection, and `RPC_HARD_SECONDS` defaults to 0 (`:18`) with the `run` inactivity window at
  1800 s (`:220-222`), so a `run` may hold the lock and the channel for half an hour.
- `operon/remote/server.py:1543-1566` the SSH bridge is a single `while True` loop:
  `line = terminal.line()` → `decoder.feed` → `dispatch_with_recovery` → `transmit`.
  A second request cannot even be *read* while a dispatch is running.
- The daemon behind it does support concurrency (`ControlLoop.serve(..., limits=…)`,
  `socket.AF_UNIX`, `listen(64)`, `on_error`), and `dispatch` already has
  `if method == 'cancel': return service.cancel(params['job_id'])` (`:1220-1221`) plus
  `cancel_requested`/`cancel_state` in `operon/pool_service.py:800-807` — so the *capability*
  exists, but the design never says cancel uses a second channel.

Exact edit: add to §13 "cancellation uses a second SSH channel (a second `RemoteService`
connection) because the bridge serializes one request at a time and a run holds the channel
for its duration; a single-connection client cannot cancel its own run." Add the client-side
requirement (per-profile extra channel, cap 2, no shell reuse) and a test in §20
("cancel while running over the same profile").

### P0-08 — two incompatible step ABIs exist; §6/§12 freeze neither

The design adds `steps/<NN>-<op>/{outputs/,result.json,memory.json}` and `step_sha256`
(`:104-108`, `:168-170`), but the repository already has two step contracts and no
`memory.json` at all:

- `operon/env_worker.py:147-202` — request `{entry_point: "mod:Class", params, inputs,
  output_name, artifacts_root?, out_dir?, exports?}` + `readers.json`; results
  `{"kind":"none"|"file"|"array", …}` with `output.npy`, `dims/labels/info/axis_info/export`
  or `{"kind":"file","format","files","info","fingerprints"}`; errors are
  `{"error": str(exc)}`, with `StepError` message preserved by class-name string comparison
  (`:196-201`).
- `operon/isolated_worker.py:22-23,52,68,73,90,95` — request
  `{descriptor, operation, …}` (`operon/isolation.py:38`); results
  `{outputs, export, metadata, artifacts}` with an event stream (`disk_admission`,
  `next_chunk`, `log`, `complete`, `failed`) over stdout markers.
- `grep memory.json` → no producer anywhere; `ctx.memory` is a directory helper
  (`operon/env_worker.py:11-17` `_Memory(run_dir/data_dir/cache_dir)`), not a file.

So a capsule can be written by one implementation in the `env_worker` shape and resumed by
another in the `isolated_worker` shape, and `step_sha256` has no defined preimage. Error
encoding is also unspecified in the design: `StepError` is identified by *class name*
(`env_worker.py:198`), which a standalone slot that never imports the app cannot reproduce
unless `StepError` moves into the slot runtime.

Exact edit: in §6, define `result.json` and `memory.json` as *new* capsule artifacts; state
that `memory.json` is the declared-memory snapshot (`ctx.memory.values`, not the directory
helper) and that it is written by the slot, not the operator; in §12 add the error record
schema `{code, message, operator_error: bool, traceback_sha256}` and require
`operon_slot.StepError`; add an explicit note that neither `env_worker` nor `isolated_worker`
wire shapes are reused, and gate the change on M2/M3.

---

## P1 findings

| id | section | evidence (file:line) | problem | exact edit |
|----|---------|----------------------|---------|------------|
| P1-01 | §2, §18 r4/r5 | `operon/remote/client.py:136-140`; `operon/build_identity.py` `matches` | The only cross-host identity gate is `build_id` equality, applied only when `profile.environment == 'managed'`; §18 separates "app version differs" (accept) from "build differs" (reject) but the code has one bit and no switch. Row 4/5 are both unimplementable as written. | Add `identity_gate: {exact_build: bool, allow_version_skew: bool}` to the profile; state which of the two §18 rows each maps to. |
| P1-02 | §2, §6 `sdk/` | `operon_sdk/__init__.py:10-40` | §2 folds the SDK major into `SLOT_ABI`, yet §6 lets a capsule pin its own `sdk/` snapshot. Same `slot_abi`, different SDK releases have no negotiation or rejection rule. | Add `sdk_version` to `sandbox.json.protocol` and require `slot.sdk_major == capsule.sdk_major`; state that a pinned `sdk/` may not be newer than the slot's declared major. |
| P1-03 | §7 `:114` | design only | `original_sha256` and `sandbox_id` are two names for "content at init" with no consumer, no comparison rule, and no place where a mismatch is an error. | Keep `sandbox_id`; define `original_sha256 == sandbox_id` at init and require a receipt `identity` line recording both; add "mismatch ⇒ `identity_conflict`, refuse to resume". |
| P1-04 | §7.1 `:127` | design only | `.sha/` is excluded from the tree hash but is the verification truth (`:119`), so deleting or rewriting it is invisible to `capsule_sha256`. | Include `.sha/` in the hash, or require the manifest itself to be hashed and stored in `sandbox.json` (`verify_manifest_sha256`). |
| P1-05 | §7.1 `:124` | `operon/remote/provision.py:61-104`; `operon/remote/transfers.py:197-265` | Empty directories are listed in identity but cannot be transported by either existing mechanism, so identity differs between the built tree and the received tree. | Either exclude empty dirs from identity (and say so) or add an explicit directory entry and require the extractor to create it. |
| P1-06 | §13 `:187` | `operon/remote/server.py:984-1006` | Two reservation designs: the new `accept_token` (32 bytes, single-use, TTL ≤10 min) vs existing `transport_reserve` (`re: transfer-[a-f0-9]{32}`, caller-chosen id, 30 s, bytes-admission only, no single-use check). | Delete `accept_token`; extend `transport_reserve` with `capsule_sha256`, `bytes`, `kind='capsule'`, a 600 s TTL and a `consumed` flag, or name the new op and gate it by capability. |
| P1-07 | §13 `:189` | `operon/remote/server.py:685,695,1000` (`self.transport_leases[key] = time.monotonic() + 30`) | A 10-minute reservation on the existing admission machinery expires after 30 s; the next `transfer_chunk` raises `'Transfer memory is unavailable; retry admission'` mid-upload. | Set the lease TTL from the reservation's `expires_at` and make expiry a `reservation_expired` error, not a generic retry. |
| P1-08 | §10 `:158`, §4 `:76` | `operon/environments.py:92` `MARKER = 'operon-environment.json'`; `operon/environment_store/service.py:38,63-86` | `environment.lock.json` exists in neither path: the env dir carries `operon-environment.json`, the store has `generations/<id>/{manifest,receipt}` with format `operon.environment-generation` v1. `:76` and `:158` also disagree on the filename. | Name one file and one schema; propose `data/environments/<name>/environment.lock.json` written *from* the store manifest and listed as a new M1 artifact. |
| P1-09 | §9 | `operon/remote/provision.py:29-44,61-104`; `operon/build_identity.py:41-49` | Adding `operators/<pkg>/platforms.json` changes the seed allowlist and therefore `source_digest`/`build_id`, which flips every managed remote to `stale_build` until both sides upgrade — the design only mentions task-manifest schema changes. | State the identity consequence and require a compat window: build identity ignores `platforms.json` during the migration, or bump `build_id` in one release with an explicit reinstall step. |
| P1-10 | §17 L1 | `operon/environments.py:629-634`; `operon/installation.py:326-345` | "No inherited application state" is false: `worker_environment` copies `os.environ` and pops only `PYTHONHOME`, so `OPERON_CODE_ROOT`, `OPERON_STABLE_ROOT`, `OPERON_PACKED_TOOLS`, `SSH_AUTH_SOCK`, `PIP_*` all reach the step. The only sanitizer (`configure_environment`) runs at install, for direct CLI/MCP starts. | Add step-process sanitization to the §17 L1 checklist with the exact keep-list (`PATH`, `HOME`, `TMPDIR`, `LANG`, `PYTHONIOENCODING`) and a test. |
| P1-11 | §8 | `operon/storage/inputs.py:144-145`; `operon/storage/mounts.py`, `operon/storage/ssh.py` | The design correctly says the existing check is mtime+size only, but "copy from the input root" has no rule for SSH/mounted inputs, and the re-run case (`inputs_included: false`, cf. `operon/portable.py:213`) has no defined behaviour. | Add: remote/mounted inputs are copied through the same resolver and recorded with `origin: {kind: 'ssh', host, path}`; on resume with missing inputs, fail `input_unavailable` rather than re-read from a moved path. |
| P1-12 | §16 | `tests/` has no `test_capability_parity.py`; design `:209-222` gives one example JSON | The named M4 deliverable has no registry artifact, no schema, and no location — it cannot be implemented as specified. | Add a `capabilities/` JSON index alongside the registry, define the required keys, and make the parity test compare index ⇄ HTTP routes ⇄ MCP tools ⇄ CLI parser. |
| P1-13 | §14 | `operon/installation.py:26-39,71-94,299-323` | `versions/<APP_VERSION>-<sha12>` is accepted by `_layout_owner`, but the design never defines `current` (junction vs file vs marker), what happens to a tree pinned by a running slot, or pruning; the handover (§5.4) requires the old tree to be retained while §14's uninstall deletes `APP_ROOT`. | Specify `current` as a marker file consumed by `installed_root()`, add a pin record per running slot, and state that `--keep-data` never covers `versions/`. |
| P1-14 | §5, §22 (zh-CN) | `docs/design/sandbox-capsule.zh-CN.md:3,274,276` | zh-CN says the implementation is folded in ("实现与风险审计修订一并纳入") while EN says "Awaiting final sign-off; implementation stays paused"; §22 lists D5 twice; zh §21 is scoped to 6.0.0 while EN is "Deferred". | Fix the status line to match EN, delete the duplicate D5, and align §21's title. |

P2 notes (not counted): (a) §6 `steps[].params` and `params/<step>/` both exist with no
precedence rule; (b) §7 `step_sha256` is referenced but never defined; (c) §13's
`max_bytes` per reservation is not multiplied by the number of concurrent transfers, so the
global bound is unstated.

---

## Q1 — HASH-COVERAGE-v1: what must be added to be implementable

Minimum normative set (each needs a test vector in `CAPSULE-MANIFEST-v1`, `:129`):

| rule | value | why it is needed here |
|------|-------|-----------------------|
| name encoding | UTF-8, NFC-normalized, `/` separators, no leading `/`, no `.`/`..`, no trailing dot/space, no `:` | repo precedent for the last four exists in `operon/library_bundle.py:118-122` |
| case | casefold-unique entry set, reject at build | `library_bundle.py:117` |
| sort | by UTF-8 bytes of the normalized path, never `Path` ordering | `provision.py:92-94` vs `library_bundle.py:92` |
| entry type | `file` / `dir` only; symlink, hardlink, device, fifo, setuid, xattr → build error | `provision.py:98` rejects symlinks; `transfers.no_symlinks` rejects junctions |
| mode | `0755` iff any execute bit or `*.sh`; else `0644`; never carried from the build host's umask | `portable.py:212` vs `provision.py:99` |
| content | sha256 over exact bytes, no newline translation | CRLF vs LF across hosts |
| empty file | sha256 of empty string, size 0, listed | design `:124` |
| empty dir | listed with type `dir`, no content hash (or excluded — must pick) | transport cannot carry it today |
| exclusion | `receipt.jsonl`, `.sha/`, `*.part`, temp dirs; nothing else | design `:127` |
| receipt chain | `prev_sha256` per line + `receipt_head` in `sandbox.json` | otherwise tail truncation is undetectable |
| primitives | `sandbox_id = capsule_sha256(init)`; `original_sha256` = recorded alias; `step_sha256 = tree_hash(steps/<NN>-<op> without .sha256) `; `sandbox_sha256 = tree_hash(tree after step)`; `archive_sha256 = sha256(archive bytes)` | `step_sha256` undefined today |

Windows/Linux equality is *not* achievable for a tree that contains CRLF differences; the
spec must say that source bytes are preserved and that a Windows build must not re-save
operators, or that `.py` files are LF-normalized at build and the hash is over the normalized
bytes (pick one; the current text implies the former and the repo's `source_archive` does the
former, but `portable.py` writes CRLF for `.cmd`, so both exist).

## Q2 — RECEIPT-STATE-v1: states, transitions, gaps

Proposed complete state set (run-level): `initialized`, `queued`, `running`, `waiting`,
`cancel_requested` (flag, not state), `interrupted`, `recovery_required`, `completed`,
`failed`, `cancelled`. Step-level: `pending`, `running`, `verified`, `unverified`,
`step_failed`.

Transitions the design implies, with status:

| from → to | who | defined? | gap |
|-----------|-----|----------|-----|
| initialized → queued | local | no | no submit/queue record in §7 |
| queued → running | slot on lease | implicit | lease acquisition not specified |
| running → waiting | slot | no | `waiting` listed but never used |
| waiting → running | slot | no | who wakes it |
| running → completed | slot | yes (`:117`) | — |
| running → step_failed | slot | yes (`:170`) | is it terminal for the run? |
| step_failed → failed | slot | no | mapping missing |
| running → interrupted | recovery | yes (`:178`) | ordering vs verification contradicts `:115` |
| interrupted → running | slot | yes (`:179`) | resume id not defined |
| interrupted → cancelled | ? | no | cancel during recovery |
| running/waiting/queued → cancel_requested | local | yes (`:181`) | `queued`/`waiting` have no holder to write `cancelled` |
| cancel_requested → cancelled | holder | yes | not in §7 state list |
| cancel_requested → completed | slot | no | race: step completes after the request |
| accept consumed, remote silent → recovery_required | local | **no** | the most important missing state; exists in code (`src/web/remote_service.py:1146`) |
| lease takeover → new `lease_epoch` | recovery | partially | token in lines but no epoch line, no reader rule |
| newer schema receipt | reader | **no** | forward-read rule missing |

Answer to "does only-lease-holder-writes plus `cancel_requested` close all races?": **no.**
It closes append races between two *slots*, but not (1) cancel with no holder, (2) a
consumed `accept` with unknown remote outcome, (3) a stale writer whose token is not
checkable by readers, (4) the terminal-decision race that
`operon/pool_service.py:784-807` already solves (`StaleRevisionError` → acknowledge, do not
overwrite), and (5) receipt tail truncation (no chain hash).

## Q3 — SLOT-ABI-v1: the actual import surface

A `slot_main.py` that can run the 20 shipped operators must be allowed to import exactly:

- stdlib: `json, pathlib, hashlib, importlib, os, sys, time, uuid, base64, shutil,
  tempfile, traceback, dataclasses, typing, pathlib`.
- `operon_sdk`: `protocol` (`PROTOCOL_VERSION`, `Descriptor`, `validate_extension`,
  `describe_operator`), `declarations` (`verify_declaration`, `load_class(root=sdk/<ver>)`),
  `formats`, `figures` (`register_figure`, `save_matplotlib`), `icons`, `localization`,
  `documentation`, `native_array`, `resources`.
- the slot runtime (new, shipped in `<slot>/runtime/`, pinned by `SLOT_ABI`):
  `operon_slot.context.Context`, `.forms.Form`, `.files.FileArtifact`, `.step.Step`,
  `.errors.StepError`, `.memory.Memory`, `.artifacts.Artifacts`, `.codec.revive`,
  `.resources.apply`.
- third-party runtime deps from the environment lock (`numpy`, etc.).
- **not** `operon.*`, `src.*`, `operon.remote.*`, `operon.environment_store.*`.

`env_worker` behaviour that must be reproduced bit-for-bit (otherwise two clients disagree):

| behaviour | reference |
|-----------|-----------|
| request file name/shape (`entry_point` = `mod:Class`, `params`, `inputs`, `output_name`, `artifacts_root`, `out_dir`, `exports`, `readers.json`) | `env_worker.py:147-173`; `environments.py:666-690` |
| input decode: file → `FileArtifact(format, files, info, fingerprints)`; array → `Form(data, dims, labels, info, axis_info)` | `env_worker.py:158-171` |
| `_revive`: `{"__float__": x}` → float; `{"__labelencoder__": {"mapping": …}}` → LabelEncoder with `.mapping`/`.inverse` | `env_worker.py:66-108` |
| output: `output.npy` + `dims/labels/info/axis_info/export`; file → `kind: "file"`; no form → `kind: "none"` | `env_worker.py:176-195` |
| error: `{"error": str(exc)}`, `StepError` preserved by class-name string compare | `env_worker.py:196-201` |
| `ctx.artifact_path` realpath containment; `ctx.memory` exposes `run_dir/data_dir/cache_dir`; `ctx.export()` called and merged; `ctx.event` | `env_worker.py:20-64,176` |
| `-m operon.env_worker <dir>` with `cwd=<dir>`, sanitized env, `PYTHONPATH`, readers registration, resource application | `environments.py:567-587,690`; `env_worker.py:111-144` |
| parent-side failures: `operon-envbridge-error.log`, `StepError(message["error"])`, exit-code error | `environments.py:700-718` |

The design's §11 currently lists none of these, so `SLOT-ABI-v1` is a version number without
a surface. The surface above is ~7 new `operon_sdk` modules (or a new `operon_slot`
package), which is a large M1/M3 scope change and must be stated as such.

## Q4 — REMOTE-CAPSULE-v1 vs the VERSION=1 frame protocol

| design element (§13) | existing mechanism | fits? | required change |
|----------------------|--------------------|-------|-----------------|
| handshake with 5 new fields | `handshake.py:54-70` strict equality on 3 ints, capability subset | no | new `capsule_handshake` op; keep `VERSION=1` |
| `ready` / `needs_pools` / `incompatible` | one `HandshakeError` code family (`handshake_incompatible`, `capability_missing`) | no | add codes `needs_pools`, `needs_slot`, `schema_mismatch` |
| reservation `accept_token`, TTL ≤10 min | `transport_reserve` 30 s, caller-chosen id (`server.py:984-1006`) | partial | see P1-06 |
| chunked transfer default | `transfer_begin` requires `sha256`+`bytes`; `transfer_chunk` ≤1 MiB, idempotent, offset echo (`transfers.py:197-265`) | yes | add `max_bytes`, `expires_at` |
| single-stream `PUT` up to 8 GiB | `MAX_MESSAGE=128 MiB`, whole-message frames, 768-char parts, per-part ACK (`protocol.py:9-48`) | **no** | delete or new op with its own framing |
| "128 MiB applies to JSON only" | every byte goes through JSON params (`client.call`) | **no** | same as above |
| stalled-transfer timeout | bridge `terminal.line()` has no deadline (`server.py:1544`); `TransferStore` has none | no | new reaper + `capsule_status` |
| idempotent retry keyed by `archive_sha256` | `transfer_begin` keys by sha256 already; `run` has `request_id` + `journal.claim` (`server.py:1122-1184`) | partial | reuse the journal pattern (`claim`/`idempotency_conflict`/`submission_uncertain`), do not invent a second one |
| reconnect | `client.call` closes on error and reconnects; `_recover_run` guards `run` | partial | state that `capsule_*` ops must be resumable after `remote_disconnected` |
| safe extraction | `library_bundle.unpack_bundle` (`:106-125`) rejects `..`, `\`, `:`, absolute, trailing dot/space, symlink, casefold duplicates | yes | cite it as the reference implementation |
| local cancel asks holder | serial bridge, one lock per connection (`client.py:208-209`) | **no** | second channel (P0-07) |

## Q5 — §18 matrix, row by row

| row | enforceable today? | why |
|-----|--------------------|-----|
| accept (3 majors equal, pools ready) | no | no capsule handshake; `needs_pools` absent |
| pools missing → `needs_pools` | no | pool manifests do not exist (`managed_pool.py` is a job pool) |
| major differs → refuse, name side | no | `handshake.py:57` names only the expected value; client shows a generic sentence |
| app version differs → accept, warn, record | no | no app-version field in handshake; `executed_by` is a design-only receipt field |
| build differs + strict → reject | partial | `client.py:136-140` rejects for managed profiles only; no `require_exact_build`; compares build dict, not app version |
| no slot for ABI → `needs_slot` | no | no slot concept in code; string absent |
| capsule schema newer → refuse | no | capsule is not in the handshake |
| pool manifest older → `needs_pools` | no | same as row 2 |

Windows-built capsule on Linux: §18 has no row, so it is accepted by default. The design
must either (a) add `platform` to the capsule handshake and default-refuse (matching
`portable.py:100-101`), or (b) define conversions and hash stability: LF for `.sh` and `.py`
(the latter changes bytes vs a Linux re-save), exec bits from the manifest (P0-02 item 4),
`\\?\`-free paths (item 5), casefold uniqueness (item 2), and no reliance on `st_mode` at
extraction.

## Q6 — "application tree is never on `sys.path`" / "no fallback to app SDK"

Both claims are false today; the concrete leaks are:

1. `operon/environments.py:628-634` — `PYTHONPATH = [code_root(), *paths]` for every step.
2. `operon/targets.py:32-38` + `operon/runtime_bootstrap.py:21` — ROOT first in `sys.path`
   for every isolated worker (readers, steps, converters).
3. `operon/env_worker.py:138,154,158,205-207` and `operon/isolated_worker.py:57` — direct
   `src.*` imports plus `operon.environments._jsonable`.
4. `operon/isolation.py:38` — the request carries a `descriptor` produced by
   `operon_sdk.declarations.compile_declaration`, i.e. a host-computed object; nothing
   re-verifies it in a clean slot.
5. `operon/library_bundle.py:74` — the seed library bundles `operon/builtin_packages.json`,
   so operators are registered by the *app*, not by the capsule.

No *runtime* dependency on the app SDK exists by accident (0 imports of `operon.*` in
`library/seed` and `src`), so the leak is entirely environmental (1, 2) plus the missing
runtime surface (P0-01). The fix is therefore: a new slot runtime package, a sanitized
environment (P1-10), and deleting `code_root()` from the step path — which breaks every
existing reader/step until the runtime exists, so it must be sequenced as M1.5.

---

## Consolidated proposed edits (exact)

1. **§2 `:47`** — replace the paragraph with: "`operon/protocols.py` (new) declares
   `SLOT_ABI`, `SANDBOX_SCHEMA`, `REMOTE_PROTOCOL` and `STEP_RUNTIME` as integers and is
   re-exported by `operon_version`; `scripts/check_version_consistency.py` checks them, the
   N/N-1 fixture and the existing five app-version locations. `APP_VERSION` remains
   informational."
2. **§7 `:112-121`** — replace the state bullet with the Q2 table; add `recovery_required`
   (local, after a consumed `accept` with no writer evidence); make `cancel_requested` a
   flag; add `lease_epoch` and `receipt_head`; state the terminal-decision rule from
   `operon/pool_service.py:784-807`.
3. **§7.1 `:122-129`** — add the Q1 rules table and the primitives table; replace
   "empty directories are listed" with the transport-safe choice; add receipt chaining.
4. **§11 `:162-175`** — replace the entry-point bullet with the Q3 allow-list and behaviour
   table; add `slot_abi_violation`; state that the slot runtime ships in `<slot>/runtime/`.
5. **§12 `:176-182`** — add the cancel matrix (queued/waiting/interrupted/
   `recovery_required`), the resume id, and the "never auto-retry an execution whose
   `accept` was consumed" rule.
6. **§13 `:183-194`** — delete the 8 GiB `PUT` path; name the new ops; keep `VERSION=1` and
   put capsule negotiation behind a capability; add `max_bytes`/`expires_at` to
   `transfer_begin`; cite `library_bundle.unpack_bundle` as the extraction reference.
7. **§18 `:232-244`** — add an "enforced by" column, a `platform` row, and a row for
   `recovery_required`; change "refuse and name which side upgrades" to name the exact error
   code per side.
8. **§19 `:245-252`** — add the four spec documents as explicit deliverables with
   test-vector files, and add `operon/protocols.py`, the `operon_slot` runtime and
   `capsule_*` RPCs to M1; move "slot runtime" from M3 to M1.
9. **§22** and `docs/design/sandbox-capsule.zh-CN.md:3,274-276` — fix the status line,
   remove the duplicate D5, align §21's title.

## The three sections that most need revision

1. **§11 (SLOT-ABI-v1)** — it is the load-bearing lie: the slot cannot run a single shipped
   operator without `src.*`, and none of the required behaviour (inputs, `_revive`, result
   shapes, `StepError`, `ctx.memory`) is specified.
2. **§7/§7.1 (receipt + HASH-COVERAGE-v1)** — the hash rules omit normalization, case, modes
   and the relation between the five hashes, and the receipt has no chain, no
   `recovery_required`, and a cancellation rule that contradicts the repository's existing
   terminal-decision rule.
3. **§13 (REMOTE-CAPSULE-v1)** — the transport plan cannot be built on `VERSION=1` frames
   (whole-message, 128 MiB, per-part ACK, serial bridge); reservation/cancel/max_bytes all
   duplicate or contradict mechanisms that already exist in `remote/server.py` and
   `remote/transfers.py`.

---

## Method and limits

Read in full: `docs/design/sandbox-capsule.md`, `docs/design/sandbox-capsule.zh-CN.md`,
`docs/coverage/HANDOVER-2026-12-09.md` §5–7, `operon/env_worker.py`,
`operon/isolated_worker.py`, `operon/portable.py`, `operon/remote/{protocol,client}.py`,
`operon/remote/{server,transfers}.py` (dispatch, run, transfer paths),
`operon/installation.py`, `operon/environments.py` (worker path), `operon/storage/inputs.py`
(verify path), `operon/environment_store/service.py` (manifest/lease), `operon/library_bundle.py`,
`operon/remote/provision.py`, `operon/build_identity.py`, `operon/bytecode.py`,
`operon/pool_service.py` (cancel/active jobs), `src/core/__init__.py`, `src/core/files.py`,
`src/task/step/base.py`, `src/task/context.py`, `library/seed/operators/acf.py`, plus the
seed-operator census and the `operon_sdk` module list.

Not done: no application was started, no test or installer was run, no job was executed.
Claims about runtime behaviour are from source reading only. P0/P1 severities follow the
handover rule: P0 blocks the protocol freeze, P1 must be fixed before the relevant milestone
gate.
