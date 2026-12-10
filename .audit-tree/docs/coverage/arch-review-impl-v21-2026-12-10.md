# Implementability review — sandbox-capsule.md rev 2.1 for Operon 6.0.0

Scope: can M1–M3 of `docs/design/sandbox-capsule.md` (rev 2.1, 277 lines) be implemented
safely in 6.0.0, and what is the minimal honest work plan. Reviewed against the code at
`main` (`dc404f542` per `docs/coverage/HANDOVER-2026-12-09.md` §1) with a dirty tree.
Method: read the design doc, the previous round (`docs/coverage/arch-review-impl-2026-12-10.md`),
HANDOVER §5–§7, and the modules the doc names, plus a static AST import-closure measurement
of the step ABI. Nothing was executed from the product (no server, no job, no test suite);
the only code run was a throw-away AST script over the sources. Every claim below is
`file:line` anchored.

---

## 0. Verdict

**Not implementable as written.** The mechanics are mostly present and reusable — environment
store, acquisition, archive extraction, download/resume, install migration — but three of the
doc's load-bearing statements are contradicted by the code, and the acceptance section is not
executable as written:

1. §11 L174 and §20 L255 require the slot to import "only the standard library and
   `operon_sdk`" and a capsule to run "with no operator library". The shipped operators import
   the application: `library/seed/src/task/step/steps/gc_skew_profile.py:47-50` is
   `from src.core import Form, StepError`, `from src.core.forms.metadata import project_metadata`,
   `from src.task.context import Context`, `from src.task.step.base import Step`. The static
   closure of `src.task.step.base` + `src.task.context` + `src.core` is **220 modules /
   57,932 LOC**, including `src.web.service` (2,400), `src.web.resource_api` (2,225),
   `src.web.execution` (1,335). A capsule that runs one native operator offline must therefore
   either ship a curated application subset inside `sdk/` (redefining §6) or the operators must
   stop importing `src.*` (a library-wide migration, nothing like M2's 2.5–3 weeks).
2. §10 L158 says the EnvironmentStore generation lock "is" the single environment model and the
   venv + `receipt.json` "becomes a compatibility adapter". Today the shipped read path is the
   receipt (`operon/environment_install.py:353-354`, read at `src/web/environment_api.py:203`),
   41 test files cover that family, and `operon/environment_store/locks.py` is dependency-group
   resolution, not a lock file at all — there is no `environment.lock.json` implementation to
   promote.
3. §14 L197 asserts the Python resolver "currently accepts `versions/<version>`". There is no
   version-directory parser in `operon/installation.py`: `_layout_owner` (`:26-39`) never looks at
   a directory name, and the only place the name matters is a lexicographic sort
   (`operon/installation.py:138`) plus `operon/installation_maintenance.py:124` and
   `operon/updates.py:524-527`. `versions/<ver>-<sha12>` is additive work, not a bug fix, and it
   changes which legacy library wins on migration.

Everything else is a scoping problem, not a feasibility problem: M1 is genuinely small and can be
done by adapting existing code; M2 is mostly new but tractable; M3 is the milestone that is not
funded, because it depends on decision (1) above, which the doc never takes.

**Needed before any code: `X` = (a) §22 sign-off and the four frozen protocol specs, (b) a
decision that native operators keep importing `src.*` and the capsule carries a curated ABI
subset in `sdk/` (a new decision, not in the D1–D6 list), (c) one-sentence-per-case definitions
of CF-1..CF-12.** With those, M1+M2 can ship in 6.0.0; M3 can ship only as "local, single
trusted tenant, native operators via sdk-subset", and the §20 line "runs on B with no operator
library" must be rewritten to "runs on B with no *Studio shell*, carrying its operator slice".

---

## 1. Deliverable → code map

### 1.1 M1 — pools and locks (§19 L247)

| Deliverable | Today | Verdict | What breaks |
|---|---|---|---|
| Signed manifest (§10 L144-158) | nothing. `grep -ri ed25519` over `operon/` and `src/` finds only `(size, mtime)` "signature" stamps (`operon/remote/transfers.py`) | **new** | new dependency; see P0-4 |
| Artifact index/GC (§10 L160) | `EnvironmentStore` layout `blobs/sha256, staging, generations, references, journal, leases, locks, trash` (`operon/environment_store/service.py:33-40`), fencing leases `:208-257`, crash journals `:113-185`, `collect()` `:259-277` | **extend** (different keying) | none — new tree, no readers |
| Download/resume/proxy (§10 L156) | `src/web/resource_api.py:1104-1217` — `Range` resume, `.part`, sha re-seed from prefix, proxy→direct fallback, 180 s stall limit, archive handling | **extract** | `_download` is coupled to `job`/`event` dicts and the FastAPI module; extraction must take a progress callback |
| Interpreter pool | `operon/environment_store/acquisition.py:42-89` (`uv python install --no-bin`, containment check, probe, same-minor fallback) | **adapt** | uv owns the fetch, so no url/sha/signature can be layered on top; see P0-8 |
| Environment lock | none; `operon/environment_store/locks.py` is `resolve_groups(...)` (dependency groups, `max_merges=16, seconds=30`) | **new** | name collision with `pools/lock.py`; §10 L158's "single model" claim |
| Materialize | `EnvironmentStore.binding()` `:88-103`, `resolve()` `:105-111`; no hardlink/reflink path anywhere | **new** | — |
| Layout: pool outside APP_ROOT (§4 L70-88) | `operon/installation.py:71-94` `stable_root()`, `:146-176` `library_root()`; no `pool_root()` | **extend** | installer must agree; `installer/InstallEngine.cs:96` `DataRoot(root) => root/data` puts library inside the passed root, not necessarily the stable root |
| `versions/<ver>-<sha12>` (§14 L197) | no parser (`operon/installation.py:26-39`); lexical sort `:138` | **extend** | legacy-library selection changes; `prune_versions` (`operon/installation_maintenance.py:124`) must not prune a pinned tree |
| Four protocol specs (§19 L247, D6) | none; `operon/version.py` does not exist (only `build_identity.py`, `build_info.py`) | **new** | §2 L47's single source is a new file |

Positive surprise: the installer already does most of HANDOVER §5.4's library migration —
`installer/InstallEngine.cs:940` handles `versions/<v>/library/environments`,
`:987-1020` merges `versions/<v>/library` into `data/library` with a `registry.json`
check and the comment "old version trees are never deleted on top of a half-migrated library",
`:441` creates `data`, `data/library`, `data/environments`, `data/workspace`. M1's layout work is
therefore a *code-side* pool root + name parsing, not a new installer subsystem.

### 1.2 M2 — capsule builder (§19 L248)

| Deliverable | Today | Verdict |
|---|---|---|
| `sandbox.json` (§6 L110) | none | **new** |
| Operator slicing (§9 L136) | `operon/export/collector.py:16` `KERNEL_MODULES` + `kernel_files()`/`collect()`/`validate_coverage()`, used by `operon/export/automatic.py:90` — a curated allowlist, the right pattern | **extend** (new allowlist for operators) |
| Inputs copy + sha256 (§8 L132) | `operon/portable.py` explicitly does *not* copy inputs (`inputs_included: False`, `:200`); `storage/inputs.py` compares mtime+size only (prior round) | **new** |
| `.sha/` + tree hash §7.1 | `operon/environment_store/verification.py:86-124` `inventory()` (sorted paths, exclusion roots, special-file rejection, execute bit) and `:127-134` `verify_inventory()` (hash of canonical JSON) | **extend** — but the doc's `capsule_sha256` is a *tree hash* over a canonical manifest (mode normalized 0644/0755, entry type, byte-wise path order); `verify_inventory` hashes a different object. Also `inventory()` records relative symlinks (`:86-124`) where §7.1 forbids them, and never lists directories, where §7.1 says "Empty directories are listed". |
| Platforms (§9 L138-140) | `grep -n platform src/task/manifest.py` → no match; `src/web/graph.py:79 input_path` enforces `input_roots` only | **new** (manifest schema change + catalog + `require_files` validation) |
| Safe archive (§13 L190) | `operon/environment_store/builders.py:50-149` `extract_locked` — containment, duplicate detection, cumulative size bound, zip symlink rejection, tar never `extractall`, deferred links, absolute/escaping target rejection | **lift/parameterize** — already covers most of CF-4 |
| Standalone runner | `operon/portable.py:128-173` generated `run.py`, `:90-125` `_runtime()` probe + relocatability check, `:176-217` `export_portable` manifest `{format:'operon.standalone', schema_version:1, ...}` | **extend** — `_runtime` and the runner shape are reusable; there is no per-file digest, no `.sha/`, no archive, no package slicing |

### 1.3 M3 — slot and receipt (§19 L249)

| Deliverable | Today | Verdict |
|---|---|---|
| Step ABI request/result (§11 L164-174) | `operon/env_worker.py:147-202` (`request.json` → `result.json`), `Context` `:20-63`, `_revive` `:96-108` | **reimplement** — it is the protocol body but not import-clean |
| Pre-execution verification (§7 L116) | `verify_inventory` (`verification.py:127-134`) | **extend** |
| Lease + fencing (§7 L115) | `EnvironmentStore.acquire/spawning/release` `:208-257` (attempt/fence + tree-exit proof) | **new** (different invariant: heartbeat vs tree-exit) |
| sha chain (§7 L117) | none | **new** |
| Memory snapshot (§12 L178) | `src/task/memory/store.py` (610) + `runtime.py` (311) + `config.py`; `operon/env_worker.py` uses a `_Memory` stub | **new** (the doc never specifies `memory.json`) |
| Resume/cancel (§12 L178-181) | none; `operon/environments.py:666-734` only has per-step timeout/cancel of the bridge | **new** |

**Break surface.** M1 adds files and one helper; nothing today imports them, so M1's blast radius
is the dependency list, `operon/version.py`, and the version-consistency script. M2/M3 break:
the receipt is currently one of at least four ledgers — `job.json` (`src/web/service.py`),
`.studio/executions/*/job.json` + `events.jsonl`, per-step JSON, and
`operon/cluster/receipts.py` — so "receipt.jsonl is the only progress channel" (§1 L19, §7 L114)
cannot be true without rewiring `src/web/execution.py` and the UI pollers;
`src/web/environment_api.py:203` reads `receipt.json` for `created_at` and must move to the lock;
the 41 `tests/test_environment*.py` + `tests/test_pool*.py` files encode the venv+receipt model.

---

## 2. Standalone `slot_main.py`

**What must be reimplemented or redirected from `operon/env_worker.py` (211 lines):**

| ABI surface | Today | Slot needs |
|---|---|---|
| `Context` (params, inputs, artifacts, out_dir, memory, `artifact_path`) | `operon/env_worker.py:20-63` | reimplemented against `operon_sdk` only |
| JSON revival (`{"__float__"}`, `{"__labelencoder__"}`) | `:96-108`, and the parent reuses it at `operon/environments.py:719` | sdk-side codec (both ends need it) |
| Reader table | `:125-131` → `operon.plugins.register_readers` | `readers.json` → sdk equivalent |
| Resource env vars | `:134-144` → `src.task.step.steps._resources_common.apply_environment()` | sdk equivalent, or capsule-declared env |
| Form/FileArtifact/StepError | `src.core.forms.Form`, `src.core.files.FileArtifact`, `src.core.errors.StepError` | sdk types |
| `_jsonable` | `:205-207` → `operon.environments._jsonable` (`operon/environments.py:451-464`) | sdk codec |
| PATH prepend for a venv | `:111-122` | keep |
| numpy `.npy` input/output | `:147-202` | keep |

**Size estimate.** `env_worker.py`'s reusable structure is ~140 of its 211 lines. Adding the
sdk-only codec, receipt writer (append + `seq` + cumulative hash + atomic write),
pre-execution verification, lease acquisition and cancel polling, `slot_main.py` +
`operon/slot/{abi,receipt,verify,lease}.py` is **≈1,100–1,500 LOC plus ≈600–900 lines of tests**.
The doc's M3 (ABI + verification + lease + chain + memory + resume + cancel) is larger:
**≈2,000–2,600 LOC** for the slot side alone.

**The ABI test that proves "no application `src/` on `sys.path`" — and why it fails today.**
Test skeleton (new `tests/test_slot_abi_isolation.py`):

```python
# tests/test_slot_abi_isolation.py
PROBE = r"""
import json, os, sys
bad = []
for p in sys.path:
    if p and "src" in p.replace("\\", "/").split("/"):
        bad.append(p)
importable = []
for name in ("src", "operon", "operon.env_worker"):
    try:
        __import__(name)
        importable.append(name)
    except ImportError:
        pass
print(json.dumps({"bad": bad, "importable": importable}))
"""

def test_slot_sees_no_application_source(capsule, python):
    env = {k: v for k, v in os.environ.items() if not k.startswith(("PYTHON", "OPERON"))}
    env["PYTHONNOUSERSITE"] = "1"
    out = subprocess.run([str(python), "-I", "-X", "utf8", "-c", PROBE],
                         cwd=capsule, env=env, capture_output=True, text=True, check=True)
    seen = json.loads(out.stdout)
    assert seen["bad"] == []
    assert seen["importable"] == []      # 'src', 'operon' and 'operon.env_worker' must all fail
```

Then assert `import operon_sdk` succeeds from `<capsule>/sdk`, and that a step run in the same
interpreter completes. The test fails today for a concrete reason: the parent builds
`PYTHONPATH = code_root() + paths` (`operon/environments.py:628-663`), so `import src` succeeds in
every environment-bridge step; and `src/task/step/base.py:9-10` plus
`library/seed/src/task/step/steps/gc_skew_profile.py:47-50` mean real operators *need* it.
Shipping `sdk/` as "the pinned `operon_sdk` snapshot" alone (§6 L99-108) does not satisfy the test.

A second, cheaper test is worth having: `tests/test_slot_no_library.py` copies a capsule to a
temp dir on a machine where `operon`/`src` are absent from `sys.path` and runs one step — that is
exactly §20's "capsule built on A runs on B with no operator library", and it will fail today
unless the capsule carries an application subset.

---

## 3. Pools

**Reusable as-is / adapted**

- `operon/environment_store/service.py:113-185` `prepare()` journal + staging + atomic publish, and
  `:208-257` lease/fence — copy the shape, not the schema.
- `operon/environment_store/service.py:42-61` `ingest()` — 64-hex digest validation, `file_digest`
  verify, fsync, `os.replace`. Exactly what a pool ingest needs.
- `operon/environment_store/verification.py:86-134` — path validation, special-file rejection,
  exclusion roots.
- `src/web/resource_api.py:1104-1217` — resume/`.part`/proxy/stall loop (extract).
- `operon/environment_store/builders.py:50-149` — containment + bound + symlink rejection.
- `operon/environment_store/acquisition.py:42-89` — probe + containment + same-minor fallback.

**Genuinely new**

- Canonical manifest + Ed25519 verify + embedded key + host allowlist + TLS policy +
  downgrade floor + revocation list (§10 L144-158). There is no signing code anywhere in the
  product and no `cryptography`/`pynacl` in `pyproject.toml:12` (both appear only as constraints:
  `constraints-py311-windows.txt:15` `cryptography==50.0.2`, `:48` `pynacl==1.6.2`).
- Artifact identity `(kind, id, version, tag, sha256)` and an index with refcounts + GC that never
  collects a running/pinned sandbox (§10 L160). `EnvironmentStore` keys on a requirement digest
  and has no refcounting exposed.
- `environment.lock.json` (§10 L158) — schema, write/read, fingerprints
  (interpreter id + build sha256, python tag, per-dependency wheel sha256, resource shas), and the
  rule "a lock that only names a python tag is rejected at execution time".
- Materialization strategy: no hardlink/reflink code exists in the tree. Windows hardlinks across
  volumes need the pool on the same volume as the environment root; reflink is not available on
  NTFS, so the fallback is copy — that decides the per-step materialization cost.

**Blocking unknowns**

| Unknown | Evidence | Why blocking |
|---|---|---|
| Windows cp311/cp310 builds with pinned sha256 | `acquisition.py:42-89` delegates to `uv python install`; uv accepts no expected-sha input and chooses mirror/build itself | §10 L154 "manifest verified before any URL is used" cannot be layered on uv; the pool must own the fetch, so the build supply (python-build-standalone? redistributable? licence?) must be chosen **first** |
| Proxy | `resource_api.py:1135-1152` falls back to a *direct* connection when the proxy declines | §10 L154 says "HTTPS proxies only through app proxy" and L156 "downloads follow the app proxy"; the existing fallback would violate the allowlist. Pool download must not reuse the fallback verbatim |
| Hardlink/reflink | none in tree | decides `materialize.py` cost and the pool-volume requirement; also interacts with `versions/<ver>-<sha12>` pruning |
| Revocation delivery (§10 L154) | no artifact, no refresh channel, no TTL defined | CF-10 is untestable as written (see §6) |
| Pool ↔ compute-pool name | `src/web/pool_api.py:22` `GET /api/pool`, `:52` `POST /api/pool/stop`; `operon/pool_service.py` (1296) is the capacity pool; `operon/managed_pool.py` (590) | §16's capability registry cannot use `pool` unqualified; §20's `pools/sync` needs a distinct id/route |

---

## 4. Capsule builder

Reuse from `operon/portable.py`:

- `_runtime(directory, requirements)` (`:90-125`) — relocation proof: rejects a pre-existing
  `pyvenv.cfg` ("An arbitrary venv is not relocatable"), probes the interpreter with
  `-I -X utf8`, compares `{platform, machine, packages}`, and verifies every `Requirement`.
  This is the only "is this tree runnable elsewhere" check in the product and M2 should depend on it.
- `export_portable` (`:176-217`) — non-empty/overlapping output refusal, `copytree` ignore rules,
  re-verification after relocation (`:190`), generated `run.py`/`run.cmd`/`run.sh`, and a manifest
  shape worth copying (`{format, schema_version, runtime, steps:[{id,source,code_sha,inputs,
  output_name,output_format}], converters, dependencies, inputs_included}`).
- `check_portable` (`:24-87`) — the refusal rules that define which operators can even be sliced.

Missing to make a capsule runnable offline without the operator library:

1. **The ABI subset.** See §0/§2. `operators/<pkg>/` in §6 L99-108 holds "sources and sidecars";
   nothing in the doc says the capsule also carries `src/core`, `src/task/context`,
   `src/task/step/base`, and their closure. Without that, a native operator cannot be imported in
   the slot. This is the single largest unstated cost in the design.
2. A tree hash (§7.1) — `verification.py` has no such function; `verify_inventory` hashes a dict.
3. `.sha/` emission and verification, including the "verify before step 1" rule (§7 L116).
4. Input copy with sha256 + `inputs.json` (§8 L132) — `portable.py:200` sets
   `inputs_included: False` and only records expected paths.
5. `sandbox.json` + step/platform/lock declarations (§6 L110, §9 L138) and the `require_files`
   / catalog migration that goes with the schema change.
6. A safe archive (transport) and, for remote, the `.part`/atomic-swap discipline (§13 L193-195).
7. `memory.json` — the doc's resume design (§12 L178) depends on a snapshot format that is
   never specified, while `src/task/memory/store.py` (610) defines the real memory model.

---

## 5. Migration and coexistence

Facts: legacy env = `data/environments/<name>` venv + `receipt.json`
(`operon/environment_install.py:353-354`, written at `:2933`, "committed by receipt, so a failed
attempt never replaces a working runtime" — docstring `:6`). New env = `EnvironmentStore`
generations (`operon/environment_store/service.py:33-40`), acquired by `operon/pool_service.py`,
while `src/web/environment_api.py:203` still reads the receipt for `created_at`. Existing
migration machinery: `operon/environments.py:187-237` `_adopt_legacy_environments()` — copies
children with a real interpreter, `mark_environment(..., migrated_from=...)`, `.migration-pending`
on failure, never deletes the source, never fakes ready. `operon/installation.py:105-143`
`_migrate_library()` + `.migrated-from`, newest-`versions/*`-wins by name sort (`:138`).
Installer: `installer/InstallEngine.cs:940-1020` (library + environments into `data/`), `:96`
`DataRoot(root) => root/data`; `operon/updates.py:524-527` refuses to run an installer from inside
`versions/`.

**Steps (each idempotent, each with its own test):**

1. Write the four protocol specs and `operon/version.py`; extend
   `scripts/check_version_consistency.py` (`:16` regex, `:20-23` pyproject, `:27-28`
   `frontend/package.json`) to the two csproj files and the packaged
   `package-manifest.json`, and to the four protocol values.
2. Add `pool_root()` beside `stable_root()`/`library_root()` (`operon/installation.py:71-94`,
   `:146-176`); default `Operon-pool/` next to APP_ROOT (D1) with `OPERON_POOL_ROOT` override;
   do **not** create it at import time.
3. Implement `environment.lock.json` as the *serialized form of an existing generation*: a lock is
   written only after `EnvironmentStore._manifest()` (`service.py:63-86`) passes, and carries
   interpreter id + build sha256 + tag + dependency fingerprints + resource shas. No lock is
   written for a venv that has only a receipt.
4. Make the receipt an adapter: `environment_api.py:203` reads `created_at` from the lock when one
   exists, else the receipt (one compat function, one test per branch). Do not delete
   `receipt.json`; do not migrate envs in place.
5. Reuse `_adopt_legacy_environments()` for the one-shot venv→generation adoption (`migrated_from`
   recorded, `.migration-pending` on failure, source kept). No fake "ready".
6. `<ver>-<sha12>`: parse it in the new site/slot lookup only; keep the legacy name working for
   `_legacy_library()` and `prune_versions()`; add a test that both a bare and a suffixed tree are
   recognised and that a tree referenced by a running slot is never pruned.
7. Installer: nothing new for library (already at `InstallEngine.cs:987-1020`); add the pool
   directory to the "keep on uninstall" set next to `data/library`/`data/environments`/`data/workspace`
   (`:441`), and confirm the pool survives `--keep-data`. The installer tree is dirty (HANDOVER §1),
   so this is coordination, not free work.

**Rollback.** Every step is additive: locks are new files, adoption copies (source kept), pool
entries are content-addressed and unreferenced ones are collectable, `_migrate_library` writes
`.migrated-from` and the installer never deletes an old version tree while the new one is not
usable (`InstallEngine.cs:984-1020`). Rollback = delete the new `environment.lock.json` files and
the pool root; the venv+receipt path is untouched and the 41 environment tests still describe it.
The one non-additive step is step 4 (a read path moves); guard it with a feature flag
(`OPERON_ENVIRONMENT_LOCK=off` reproduces today's behaviour) until M2 lands.

---

## 6. Acceptance CF-1..CF-12

The doc never defines them individually. §17 L230 is the only occurrence, a bare name list:
"tampered capsule, untrusted signature, token replay, extraction attack, disk full, crash resume,
split-brain write, pool pollution, downgrade, revoked artifact, link escape, quota exhaustion".
No case has an input fixture, a pass condition, or a mapping from number to name beyond list order.
The §19 gate assignment is also internally inconsistent: M1 gates CF-1 (a *capsule* case) before
M2 builds any capsule, CF-2 at M2 although the signature is an M1 manifest concern, CF-11 at M4
although extraction is M2 (local) and M5 (remote), and CF-9/CF-10 (downgrade/revoked) are points
on the *manifest*, not the capsule.

| # | Case | Testable today? | Fixture/tooling needed | Verdict |
|---|---|---|---|---|
| 1 | tampered capsule | no capsule exists | golden capsule tree + HASH-COVERAGE-v1 vectors (§7.1 already specifies empty dir / rename / symlink / mode / receipt-only change) | verifiable once the vectors exist; **M1 gate impossible** |
| 2 | untrusted signature | no signing code | fixed keypair fixture, mangled manifest, allowlist fixture | verifiable after M1 adds Ed25519 |
| 3 | token replay | no remote (§13, M5) | injected clock + fake transport; token must be single-use and bound to `capsule_sha256` **and** `max_bytes` (the doc binds only sha + length, §13 L189) | **not verifiable as written** (no clock seam, no remote) |
| 4 | extraction attack | **yes** | `extract_locked` (`builders.py:50-149`) already has zip-symlink, tar-escape, absolute-path and size-bound cases; add entry-count and compressed-size cases | testable today; gate it at M2, not M4 |
| 5 | disk full | partially | injectable writer (today `extract_locked`/`ingest` raise raw `OSError`); Linux: small tmpfs; Windows: `FSCTL_SET_*` quota or a fault-injecting shim | needs a seam that does not exist |
| 6 | crash resume | no slot | `SIGKILL`/`TerminateProcess` harness on a 3-step capsule + a receipt with a broken step | M3 |
| 7 | split-brain write | no lease | two processes on one `run.lock`, same fencing token; must assert the loser writes nothing | M3; note §7 L115 (run.lock) and §13 L191 (fencing token) are two mechanisms for one invariant |
| 8 | pool pollution | no pool | correct filename + wrong sha; must be rejected at ingest | M1 |
| 9 | downgrade | no manifest | two manifest versions + floor | M1 |
| 10 | revoked artifact | no revocation format anywhere in the doc | artifact format, refresh channel, TTL, revocation list signing | **not verifiable as written** |
| 11 | link escape | **yes** (`extract_locked`, `verification.confined`) | symlink/hardlink/junction/UNC cases, Windows junctions included | testable today; gate at M2 |
| 12 | quota exhaustion | no quotas in code | per-workspace byte cap and an **inode** cap — NTFS has no inode quota concept, so the metric must be redefined per OS | **not verifiable on Windows as written** |

§20 L255-261 adds: "capsule built on A runs on B with no operator library" (fails today for the
reasons in §0), "kill and restart resumes" (M3), "cancelling a remote run returns the capsule"
(M5), "missing pool entries fail fast, then `pools/sync` succeeds" (needs both pool and capability,
and the `pools` id collides with `/api/pool`), "platform-limited step fails
`unsupported_platform` on Windows and runs on Linux remote" (needs §9 platforms, which have no
home in `src/task/manifest.py` today), "capability parity passes"
(`tests/test_capability_parity.py` does not exist and is an M4 deliverable).

Recommendation: before sign-off, replace §17 L230 with a table of 12 rows
`{id, name, precondition, fixture, expected code, owning milestone}` and re-derive §19's gates
from it. That is a one-day doc change that removes the largest review risk.

---

## 7. Staged plan

Estimates assume one engineer who also owns review; the doc's own M2/M3 estimates (2.5–3 weeks
each) are low because they do not include the ABI-subset decision.

### M1 — pools + layout + lock (≈1.5–2 weeks)

Checklist (all new unless marked *extend*):

- [ ] `docs/design/protocols/CAPSULE-MANIFEST-v1.md`, `RECEIPT-STATE-v1.md`,
      `SLOT-ABI-v1.md`, `REMOTE-CAPSULE-v1.md` + `tests/fixtures/protocols/*.json`
      (test vectors; D6 — must exist *before* code, §19 L247)
- [ ] `operon/version.py` (APP_VERSION + four protocol values, one source, §2 L47)
- [ ] `operon/pools/__init__.py`
- [ ] `operon/pools/manifest.py` — canonical JSON, Ed25519 verify, embedded key, host allowlist,
      downgrade floor, revocation; refuses before any URL is touched (§10 L154)
- [ ] `operon/pools/download.py` — extracted from `src/web/resource_api.py:1104-1217`;
      `.part`, `Range` resume, sha verify, stall timeout, app-proxy-only (no direct fallback)
- [ ] `operon/pools/index.py` — `(kind,id,version,tag,sha256)` index, refcounts, GC that skips
      pinned sandboxes (§10 L160); reuse `ingest()` discipline from
      `environment_store/service.py:42-61`
- [ ] `operon/pools/interpreter.py` — manifest-driven build acquisition with probe/containment
      semantics from `acquisition.py:42-89`; records `{tag, build, sha256, sys.version}`
- [ ] `operon/pools/lock.py` — `environment.lock.json` schema + read/write derived from
      `EnvironmentStore._manifest()` (`service.py:63-86`)
- [ ] `operon/pools/materialize.py` — lock → tree; hardlink, copy fallback
- [ ] `operon/pools/tree.py` — `capsule_sha256` per §7.1 (mode normalized 0644/0755, entry type,
      byte-wise path order, empty dirs listed, links rejected); built on
      `verification.inventory()` with the symlink/dir gaps closed
- [ ] *extend* `operon/installation.py` — `pool_root()`; `<ver>-<sha12>` parse helper
- [ ] *extend* `pyproject.toml:12` — `cryptography` (or `pynacl`) for Ed25519
- [ ] *extend* `scripts/check_version_consistency.py` — csproj ×2, `package-manifest.json`,
      four protocol values
- [ ] tests: `test_pool_manifest.py`, `test_pool_index.py`, `test_pool_download.py`,
      `test_pool_interpreter_lock.py`, `test_capsule_manifest_vectors.py`
- [ ] CF subset honestly achievable in M1: CF-8, CF-9 (+ manifest half of CF-2); CF-1 and CF-4
      move to M2, CF-11 can be covered today

Not in M1: `sandbox.json`, `workspace/sandboxes`, receipt, slot, remote, installer changes.

### M2 — capsule builder (≈3–4 weeks, plus the ABI decision)

- [ ] `sandbox.json` writer/validator (§6 L110) + `steps[].platforms` and the
      `src/task/manifest.py` / catalog / `require_files` migration (§9 L140)
- [ ] operator slicing: allowlist modelled on `operon/export/collector.py:16` `KERNEL_MODULES`,
      with sidecars and `platforms.json` per package (§9 L136-138)
- [ ] **ABI subset in `sdk/`** (new decision): curated `src.core` + step-context subset, or a
      shim that satisfies the `from src.core import Form, StepError` / `src.task.context` imprints;
      prove it with the isolation test from §2
- [ ] inputs copy + `inputs.json` (sha256, symlinks resolved, root containment; §8 L132) —
      must not reuse `storage/inputs.py`'s mtime+size check
- [ ] `.sha/` writer + verify-before-step-1 (§7 L116) and `capsule_sha256` emission
- [ ] safe archive writer + reader, lifting `builders.extract_locked` (`:50-149`)
- [ ] reuse `operon/portable.py:90-125` relocation proof and the runner shape
- [ ] tests: `test_capsule_build.py`, `test_capsule_sha.py`, `test_capsule_inputs.py`,
      `test_capsule_archive.py`, `test_slot_abi_isolation.py` (red until the subset lands)

### M3 — slot + receipt (≈4–6 weeks; 2–3 only if the subset decision is made in week 1)

- [ ] `operon/slot_main.py` (standalone entry) + `operon/slot/{abi,codec,receipt,verify,lease}.py`
- [ ] receipt: append-only JSONL, `seq`, `step_sha256`, cumulative `sandbox_sha256`,
      `executed_by` (§7 L114-120); single writer under `run.lock` with `fencing_token`
- [ ] pre-execution verification of `operators/`, `sdk/`, `inputs/` (§7 L116)
- [ ] resume from longest verified prefix (§12 L178) + `cancel_requested` reconciliation
      (§12 L181)
- [ ] `memory.json` — needs a spec first (the doc has none; `src/task/memory/store.py` is 610 lines
      of real model)
- [ ] tests: `test_slot_receipt.py`, `test_slot_verify.py`, `test_slot_resume.py`,
      `test_slot_cancel.py`, `test_slot_no_library.py`

### Top 5 risks to the 6.0.0 date

1. **Operator `src.*` coupling** (§0 item 1). If unresolved, M2 and M3 both slip and §20's first
   acceptance line cannot be met. Decide in week 1: curated `sdk/src` subset (fast, but §6 must be
   amended) or operator migration to `operon_sdk` (correct, far too large for 6.0.0).
2. **Environment identity collision.** Lock-as-single-model (§10 L158) vs venv+receipt
   (`environment_install.py:353-354`, `environment_api.py:203`) with 41 test files. Any attempt to
   make the lock *replace* the receipt in 6.0.0 breaks the environment test family for no
   acceptance gain — the lock should be additive, with one adapter function.
3. **Receipt as the only channel.** Four existing ledgers and the UI pollers
   (`src/web/execution.py`, `src/web/service.py`, `operon/cluster/receipts.py`). M3 can write
   `receipt.jsonl` without retiring the others; the doc's wording invites a rewrite that 6.0.0
   cannot absorb.
4. **Layout drift between code and installer.** §4 L70-88 puts `data/installation.json` in the
   app root layout while `installer/InstallEngine.cs:96-99` derives everything from
   `DataRoot(root) => root/data` and keeps `operon-install.json` at the root; HANDOVER §5.4 wants
   `installation.json` in the stable root. `versions/<ver>-<sha12>` changes
   `installation.py:138`'s legacy-library winner. One owner must reconcile these three.
5. **Supply chain with no dependencies and no supplier.** Ed25519 has no dependency and no code;
   uv owns interpreter downloads so no sha/url can be pinned (P0-8); the existing download path
   silently falls back to direct connections (`resource_api.py:1135-1152`), which §10 forbids.
   Pick the interpreter supplier (python-build-standalone vs redistributable), add the dependency,
   and write the no-fallback test before M1's gate.

---

## 8. Doc defects that should be fixed before sign-off (cheap, unblock the review)

1. §17 L230: CF-1..CF-12 are names only → replace with the 12-row table; §19 gates are
   inconsistent with it (CF-1 before any capsule, CF-2/CF-9/CF-10/CF-11 owned by the wrong
   milestone).
2. §11 L174 / §20 L255: "only stdlib + `operon_sdk`" and "no operator library" contradict the
   shipped operator imports; state the sdk-subset decision explicitly (§6 L99-108 must say what
   else `sdk/` may contain).
3. §14 L197: there is no `versions/<version>` resolver to align; describe the *new* parse and the
   legacy-library sort-order consequence (`operon/installation.py:138`).
4. §10 L158: "the existing venv + receipt becomes a compatibility adapter" needs the fallback
   rule (which one wins, how `created_at` is computed) or it will be read as a migration.
5. §7 L115 vs §13 L191: `run.lock` and `fencing_token` are two statements of one invariant; say
   which is authoritative and where the token is minted.
6. §10 "Pool" collides with `/api/pool` (`src/web/pool_api.py:22,52`); §16 ids and routes need a
   distinct namespace, and §20's `pools/sync` must be renamed accordingly.
7. §12 L178: `memory.json` is never specified although resume depends on it.
8. §10 L154: the revocation list has no format, no refresh channel, no TTL → CF-10 cannot be
   tested (see §6).
9. §13 L189: the accept token is bound to capsule sha + byte length, but the reservation also
   carries `max_bytes`; bind `max_bytes` into the token or a replay can inflate the quota.
10. L3 ("implementation stays paused until the sign-off in section 22") vs L5 ("M1 starts by
    freezing the four protocol versions", D6): state the order — sign-off → freeze → M1 — or the
    pause and the first milestone contradict each other.

---

## Appendix — commands used for the measurable claims

```
# step-ABI closure (static AST, no product import): 220 modules / 57,932 LOC
python /tmp/clos.py src.task.step.base src.task.context src.core
# operator imports that force the closure
grep -n "^from src" library/seed/src/task/step/steps/gc_skew_profile.py   # 47-50
# no signing code anywhere
grep -rni "ed25519\|pynacl" operon src | wc -l        # 0
# dependency reality
grep -n "cryptography\|pynacl" pyproject.toml constraints-py311-windows.txt requirements-runtime.txt
# version consistency coverage
grep -n "pyproject\|package.json" scripts/check_version_consistency.py  # 16, 20-23, 27-28
# pool name collision
grep -n "api/pool" src/web/pool_api.py              # 22, 52
```
