# Code audit r3 — Operon 6.0.0 architecture vs code

- **Target:** `6bf34dfd8be408229c548cbd2f62a9c3f6a8b509` (the commit named in the audit request).
- **Verdict: REJECT** — the two P0 items are substantively planned with red evidence, but the
  committed handover/closure/plan still contain false claims about the tree, and one normative
  design section claims a code artifact that does not exist.
- **Scope note:** while this audit ran, the checkout advanced to `8ac4e0b10` ("Close audit r2
  document findings; re-approve design editorial revision"). Every citation below was read from
  `git show 6bf34dfd8:<path>` or from a clean `git archive 6bf34dfd8` export, never from the
  later working tree. `8ac` is out of scope. If `8ac` is the intended target, re-run: it changes
  several of these documents.

## 1. Outcome summary

| Area | Result |
| --- | --- |
| r1 P0 / r2 P0-1 workspace resolver | **Handled, with one P1 defect:** design §14 assigns the sibling contract and the installer/receipt change to M2.5; the two red tests exist and fail today. But test-spec D-1 still labels the same change M1. |
| r2 P0-1 gate self-proving | **Handled:** TC-DSK-072 expects the sibling workspace and the red test fails today; the gate cannot pass on the current code. The M1/M2.5 label conflict above weakens the assignment, not the red evidence. |
| Prior P1s | Mostly fixed; **two not fully closed:** closure counts still say 108/101 (actual 107/104), and the handover still calls the archive tests "xfail" in two places. |
| New doc-vs-code contradictions | **Several P1/P2:** stale design SHA in the handover, wrong digest taxonomy, design §13 transfer constants that contradict the frozen protocol, a present-tense capability-registry claim for absent code, and a duplicated version-resolver assignment. |
| Freeze gate | **PASS:** clean export of `6bf` prints `PASS protocol status 2.4`; the script compares hashes only, and the docs correctly say signatures are a human step. |

No implementation of M1/M2/M2.5 is claimed. The rejection is about truthfulness of the committed
description and plan, not about the intentional absence of that implementation.

## 2. Checks performed

- Clean export: `git archive 6bf34dfd8 | tar -x -C /tmp/operon-head`, then
  `python3 scripts/check_protocol_status.py` → `PASS protocol status 2.4`.
- Tests (code/tests were unmodified at `6bf`):
  `pytest tests/test_stable_roots.py -q` → **2 failed, 7 passed**;
  `pytest tests/test_archive_extraction.py -q` → **5 failed**, no xfail.
- Counts from the committed blobs: **107** desktop case IDs; **104** unique sandbox IDs.
- Code at `6bf`: `installation.py:299-325`, `InstallEngine.cs:94-99,456-469,796,818,820,915-935`,
  `control_api.py:135-146,1069`, `InstallFiles.cs` present.
- `capabilities/index.json`, `operon/version.py`, `operon/assets/`, and
  `POST /api/v1/libraries/restore` are absent from the tree; the docs cited below say so except
  where noted.

## 3. The two P0s

### 3.1 r1 P0 — sibling workspace contract (handled, one milestone defect)

The contract is stated in `docs/design/sandbox-capsule.md:117` and `:125-127` (workspace is a
sibling of `APP_ROOT`, never inside `data/`), and the change is explicitly M2.5 at
`docs/design/sandbox-capsule.md:399-404`: installer writes `workspace` into the receipt,
`operon/installation.py` reads it, and the rejection at `operon/installation.py:317-318` is
removed in the same change. `docs/coverage/HANDOVER-2026-12-10.md:96` repeats the M2.5 assignment
and names `InstallEngine.cs:818` before `:796`.

The concrete files exist and show the current contradiction:
`installer/InstallEngine.cs:456-469` (locator deliberately has no workspace; the per-version
marker writes `workspace = "data/workspace"` at `:468`) and
`operon/installation.py:299-325` (`workspace_root` rejects any recorded path outside the
application root at `:317-318`; default is `<stable>/workspace` at `:323`).

The two required red tests exist and fail today:
`tests/test_stable_roots.py:83-92` (`test_workspace_defaults_to_the_sibling_of_the_app_root`,
fails with `<app>/data/workspace` vs sibling) and `:95-108`
(`test_sibling_workspace_resolves`, fails with
`ValueError: Installation workspace must be inside the installation root; rerun Operon Setup.`).
`docs/design/test-spec-desktop.md:221` (TC-DSK-072) says "pass once M2.5 lands".

**Defect (P1):** `docs/design/test-spec-desktop.md:29-33` (D-1) says the installer `:468` and the
resolver `:299-325` are "both M1 changes with a one-time migration". That contradicts design §14,
the handover, and TC-DSK-072. D-1 is declared an "Unresolved document conflict" at `:27`, but
the spec then chooses M1; an M1 closure could make the M2.5 gate pass early. This is the only
unresolved part of P0-1.

### 3.2 r2 P0-1 — gate self-proving (handled)

The gate evidence is red-first, not a post-hoc assertion:
`tests/test_stable_roots.py::test_sibling_workspace_resolves` fails now, and TC-DSK-072
(`docs/design/test-spec-desktop.md:221`) is written against the sibling contract. The gate cannot
pass on the current resolver. No implementation is claimed. The M1/M2.5 label defect in 3.1 is a
plan defect, not missing red evidence.

## 4. Prior P1/P2 findings

| Prior finding | State at `6bf` | Evidence |
| --- | --- | --- |
| `install_files.py` naming | **Fixed** | `HANDOVER:149` names `InstallFiles.cs`; the file is present at `installer/InstallFiles.cs`. |
| Lock-model caveat | **Fixed** | `docs/design/sandbox-capsule.md:524-528` says the existing locks stay, names `service.py:40,122` and `packages.py:79`, and says "single model" means the `environment.lock.json` contract, not one mutex. |
| Uninstall ordering | **Planned M2.5, wording P2** | `docs/design/sandbox-capsule.md:410-411` requires `InstallEngine.cs:818` before `:796`; `HANDOVER:96` assigns it. Code is still `CleanVersion` at `:796` then `MigrateEnvironments` at `:818`. |
| Stats 107/104 | **Handover correct, closure false (P1)** | `HANDOVER:116-117` says 107/104; committed counts are 107/104. `docs/coverage/AUDIT-CLOSURE-2026-12-10.md:18` says 108/101, and `:64,:90` repeat 101. |
| SBX IDs | **Fixed** | `HANDOVER:117-118` enumerates `SBX-001…090`, `091…094`, `100/101`, `110…114`, `120…122`; the spec has 104 unique IDs. |
| Archive tests red-by-design | **Red state fixed; documentation false (P1)** | `tests/test_archive_extraction.py` has five tests, no xfail, 5 failed. `HANDOVER:106-107` says "Done: … archive-test xfail", and `:129` says "archive extractor semantics (M2 xfails)". `CLOSURE:60,:89` correctly say no xfail. |
| No false existence claims for `version.py`, `assets`, slot builder, restore | **Mostly fixed; §16 exception** | `design:74` says `operon/version.py` is "planned for M1 and not present"; `:528-534` assigns `operon/assets` M1 and slot packaging M3; `:539` assigns restore M2.5. `ls` confirms all absent. The capability registry claim is the exception (§5.4). |

## 5. New contradictions (docs vs code/docs)

### 5.1 P1 — handover design SHA is not the audited design

`docs/coverage/HANDOVER-2026-12-10.md:11` states the design sha256 is
`e7274be8931f…`. The actual blob is
`83d0aace21b50e8f907682dc8a3c707899be6101bafdd4e7b10a86af671aaa80`
(computed from `git show 6bf34dfd8:docs/design/sandbox-capsule.md`), and `freeze.json` at this
commit stores `83d0…`. The gate prints `ok design 83d0aace21b5`. The gate still passes because it
compares design/protocol/freeze, not the handover, but the handover's "snapshot identity" is
wrong and points at a different revision. No milestone marker covers a stale hash.

### 5.2 P1 — handover digest taxonomy contradicts design §7.1 and CAPSULE

`HANDOVER:63-64` lists five digests as
`plan_sha256, graph_sha256, operators_sha256, params_sha256, inputs_sha256`.
`docs/design/sandbox-capsule.md:187-191` defines
`plan_sha256, content_sha256, archive_sha256, tree_sha256, step_sha256`, and
`docs/design/protocols/CAPSULE-MANIFEST-v1.md:24-28` defines the same five. The handover's own
rule (`:4-5`) says the protocols win; this is a bug in the handover, not a planned alternative.

### 5.3 P1 — design §13 transfer constants contradict the frozen REMOTE protocol

`docs/design/sandbox-capsule.md:370-372` uses `size < 8 MiB`, `RTT > 200 ms`,
`segments = clamp(…, 2, 8)`. `docs/design/protocols/REMOTE-CAPSULE-v1.md:43-44` uses
`size < 32 MiB`, `RTT > 300 ms`, `segments = clamp(…, 2, 8)`, and `HANDOVER:73-75` matches the
protocol. Design `:5-6` says the protocol wins until the design is revised, so the design is the
false document: an implementer following §13 would segment a 10 MiB capsule that the frozen
protocol sends as a single stream, and would segment at 200 ms RTT instead of 300 ms. This is a
normative design-vs-protocol contradiction, not a planned alternative.

### 5.4 P1 — design §16 claims a capability registry that does not exist

`docs/design/sandbox-capsule.md:431-435` says "One capability registry is the single source of
truth. **It ships as** `capabilities/index.json`…". The file does not exist. The HTTP surface is
the static list at `operon/control_api.py:135-146`, not a registry. The handover assigns the
registry to M4 (`HANDOVER:98`), and design §19 M4 at `:556-558` does likewise, but §16 itself has no
"planned/absent" marker. This is a normative section claiming an artifact that today's code
does not have. It is a direct code-level violation of the audit rule, even though the milestone
table elsewhere plans the work.

### 5.5 P1 — test-spec D-1 assigns the workspace P0 to M1

See 3.1. `docs/design/test-spec-desktop.md:29-33` says M1; design §14, handover M2.5, and
TC-DSK-072 say M2.5. This is a plan-vs-plan contradiction that affects the release gate.

### 5.6 P2 — version resolver is assigned to both M1 and M2.5

`docs/design/sandbox-capsule.md:392-394` says the Python version resolver "is aligned in M2.5
(it currently accepts `versions/<version>`)". `:531` puts the "layout move (asset store outside
`APP_ROOT`, `versions/<ver>-<sha12>` resolver)" in **M1**, and `:540` puts
"`versions/<ver>-<sha12>` resolver alignment" in **M2.5**. `HANDOVER:94` also puts the layout
resolver in M1. The plan does not say which milestone owns the version-layout switch, so M1's
"resolver test" gate and M2.5's "alignment" gate can each be satisfied by different code.

### 5.7 P2 — design §14 uninstall sentence is present tense but false today

`docs/design/sandbox-capsule.md:410-411` says "environments are migrated out before any version
tree is cleaned" and then cites `InstallEngine.cs:818` before `:796`. The code currently does
`:796` before `:818` (and `RemoveRootExceptWorkspace` at `:820`). The requirement and the M2.5
assignment are correct (`HANDOVER:96`), but the sentence reads as current behavior. Mark it
planned or move it next to the M2.5 bullet.

### 5.8 P2 — sandbox test spec cites a 308-line design

`docs/design/test-spec-sandbox.md:8` says the design input was "read at 308 lines, section
numbers as of this date"; the committed design is 629 lines. This does not make a code claim, but
it weakens traceability of section references in the spec. The desktop spec's `629cc29` baseline
is explicitly pinned and is fine.

## 6. Freeze gate

- Clean `6bf` export: `python3 scripts/check_protocol_status.py` prints
  `PASS protocol status 2.4` (exit 0).
- `scripts/check_protocol_status.py:34-72` checks the design revision header, the five
  "frozen at 2.4" lines, the PROTOCOL-STATUS row, and sha256 equality to `freeze.json`.
- `:55-57` `--write` rewrites `freeze.json`; there is no signature/approval verification.
  `PROTOCOL-STATUS.md:21-22` says `--write` only recomputes hashes and signatures are a human
  step; `HANDOVER:16-18` says the same. The gate's limitation is disclosed.
- The gate does not protect the handover's design hash (§5.1), which is why the stale `e727…`
  coexists with a green gate. That is a documentation defect, not a gate failure.

## 7. Verdict rationale

The substantive P0 handling is honest: the workspace contract, installer/receipt files, resolver
rejection, uninstall ordering, and red tests are all named with concrete lines, and the two red
tests fail today. The absences (`version.py`, `operon/assets`, slot builder, restore) are marked
planned/absent with milestones. No M1/M2/M2.5 implementation is falsely claimed.

The commit is nevertheless not honest enough to pass because:

1. the handover's snapshot SHA is wrong (§5.1);
2. the handover's digest summary and design §13's transfer constants contradict the design and
   frozen protocols (§5.2, §5.3);
3. the handover says the archive tests are "xfail" when they are five red failures with no
   xfail (§4);
4. the closure ledger says 108/101 rows when the committed specs have 107/104 (§4);
5. the test spec assigns the P0 workspace change to M1, against the M2.5 gate (§5.5);
6. design §16 claims a `capabilities/index.json` that does not exist, with no local planned
   marker (§5.4).

These are fixable in documents/tests; no M1/M2 code is required. Until they are fixed, the
verdict for `6bf34dfd8` is **REJECT**.

## 8. Minimum fix list (no code change)

1. `HANDOVER:11`: replace `e727…` with `83d0aace21b5…` (or the hash of the actual design).
2. `HANDOVER:63-64`: use `plan/content/archive/tree/step`.
3. `design:370-372`: align §13 to REMOTE (32 MiB / 300 ms; keep 2,8), not the handover.
4. `HANDOVER:106-107,129`: say "five red tests, no xfail"; remove "archive-test xfail" and
   "M2 xfails".
5. `AUDIT-CLOSURE:18,64,90`: 107 desktop / 104 sandbox; do not mark counts FIXED against a
   different number.
6. `test-spec-desktop:29-33`: make D-1 M2.5 (matching TC-072 and design §14).
7. `design:431-435`: add "M4 adds" and the `operon/capabilities/` path, or move the claim to
   §19 M4.
8. `design:531/540`: assign the `versions/<ver>-<sha12>` resolver to exactly one milestone.
9. `design:410-411`: mark the uninstall migration ordering as planned M2.5, not present tense.
10. `test-spec-sandbox:8`: regenerate the "read at" line against the 629-line design.
