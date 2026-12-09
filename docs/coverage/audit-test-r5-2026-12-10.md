# Test Specification Audit — Round 5 (2026-12-10)

**Target commit:** `ae5bcf161` (the tree was clean when this audit started).
**Verdict: REJECT.**

One new P0 is open. Eight P1 items are open or only partially fixed. The archive red
state, F5 blocking, the stock-5.12.67/F2b red state, F1 fidelity, the 20/11 environment
matrix and the 107/107 case counts are fixed and are recorded below as closed.

**Commit drift, disclosed:** the audit target is `ae5bcf161`; during the audit
HEAD advanced through `f1c1f5c` (docs-only cleanup) to `1addbc5` ("Close r5
audit findings on handover, protocols and specs"). Those commits add other
auditors' reports and codify `F4=remote execution, F6=stock-5.12.67` in the
handover, but change no test or product code; P0-1 is therefore still open at
the current HEAD. The worktree was dirty while other agents wrote and is clean
now; I edited no repo file except this report. Line numbers below are pinned to
`ae5bcf161` via `git show ae5bcf161:<path>` so they stay stable.

## 1. Commands run / evidence

```
python -m pytest tests/test_archive_extraction.py -q
# 5 failed, 2 warnings in 9.23s
# 3 tests DID NOT RAISE ContractError; zip symlink -> invalid_environment;
# tar link -> path_escape at tests/test_archive_extraction.py:51
# no xfail: the five tests are correctly red until M2.

python -m pytest tests/test_stable_roots.py -q
# 2 failed, 6 passed, 1 skipped in 9.94s
# failed: test_workspace_defaults_to_the_sibling_of_the_app_root
#         test_sibling_workspace_resolves
# error: ValueError "Installation workspace must be inside the installation root;
#        rerun Operon Setup." (operon/installation.py:318)

python -m pytest tests/test_control_api_updates.py -q
# 6 passed; no force/same-version test.

python scripts/check_protocol_status.py
# PASS protocol status 2.4 (approved 2026-12-10 by owner)

missing test files: tests/test_network_proxy.py, tests/test_asset_links.py,
                   tests/test_sandbox_init.py, tests/test_remote_capsule.py
```

Case-ID audit: **107** desktop `TC-DSK-*` IDs and **107** sandbox `SBX-*` IDs
(90 base + 17 owner-matrix rows). The environment matrix is **11 local / 20
remote** in `test-spec-desktop.md:293`, `test-spec-desktop.md:392-393` and
`test-spec-sandbox.md:360`.

## 2. r3 finding ledger

| r3 finding | Status at ae5bcf | Evidence |
|---|---|---|
| P0-a archive tests asserted overwrite/link materialization | **FIXED** | five rejection tests, no xfail; 5 failed as required until M2 (`tests/test_archive_extraction.py:51`) |
| P0-b F5 restore 405 | **FIXED (spec), product red** | TC-DSK-082 `blocked`; route still absent; M2.5 gate (`test-spec-desktop.md:232`, `:509`) |
| P0-c stock 5.12.67 / F2b destructive | **FIXED (spec), product red** | TC-DSK-022 red, TC-DSK-043 `failed`/`blocked` until REL-F2b (`:159`, `:195`); M2.5 gate `HANDOVER-2026-12-10:99` |
| F1 stable-root hash | **FIXED** | TC-DSK-030 hashes library/environments/workspace (`:180`) |
| F2 corrupt-registry rerun | **FIXED** | TC-DSK-031 rerun after repair (`:181`) |
| F2 delete-source rerun | **PARTIAL** | TC-DSK-032 has no rerun (`:182`) |
| P1-1 proxy configuration | **STILL OPEN** | TC-DSK-210..213 blocked in prose only; no route, no handover gate |
| P1-2 same-version force/installability | **STILL OPEN** | `up_to_date` / no `force`; blocked M4/M5 with no owner decision; TC-141 also contradicts the API |
| P1-3 CF-11 traceability | **STILL OPEN** | CF-11 still lists SBX-010/013/064 (unrelated) plus SBX-125 |
| P1-4 status vocabulary/schema | **STILL OPEN** | desktop `:3` vs `:140`; sandbox `passed/…/skipped`; case.json `result` vs `status` |
| P1-5 remote coverage rows | **PARTIAL** | SBX-113/114 exist and are red, but TC-145/146/225 are prose with no method/path; no per-row milestone |
| §18 strict-build row | **NEW (P1)** | no runtime-compatibility case; SBX-122 checks repo version consistency only |
| F4/F6 definitions | **NEW (P0)** | F4 redefined as remote execution; F6 gate reuses stock-5.12.67, dropping disk-full/concurrent-operd |

## 3. P0 — open

### P0-1: F4/F6 are no longer the mandatory HANDOVER-2026-09 §7.5 faults

- Normative source: `docs/coverage/HANDOVER-2026-09.md:213` defines **F4 =
  `--force` reinstall** (`code-<id>` replaced, `managed-v1/data` and stable root
  kept); `:215` defines **F6 = disk full / concurrent operd** (explicit failure,
  stable root and old `current` intact).
- Desktop table claims it reproduced the table "without softening"
  (`docs/design/test-spec-desktop.md:165`), but `:173` defines **F4 = remote
  execution (6.1.0 gate)**, and the force semantics are moved to D-4 / TC-040
  (`:174`, `:192`). F6 remains disk/concurrent at `:176`.
- Release scope then uses a different F6: `docs/coverage/AUDIT-CLOSURE-2026-12-10.md:38`
  says "F4=remote execution, F6=stock-5.12.67 upgrade (both 6.1.0)", and desktop
  scope repeats "F4=remote execution, F6=stock" (`:506-507`). Stock 5.12.67 is
  already F2b/REL-P0-2; it is not F6.
- Impact: the original F4 (`--force`) and F6 (disk full/concurrent operd) are
  no longer release-gated at all. 6.1.0 can be tagged without either mandatory
  fault path being exercised, while the audit closure records "F4/F6 mapped".
- **One-line fix:** restore F4=`--force` and F6=disk/concurrent in the desktop
  table and release section, or obtain a signed owner decision that renumbers
  these faults (new IDs) and adds explicit gates; do not reuse F6 for stock.
- Acceptance:
  ```
  ! grep -q "F4 | 远端执行" docs/design/test-spec-desktop.md
  grep -q '^| F4 | `--force`' docs/design/test-spec-desktop.md
  grep -q '^| F6 | 磁盘满/并发 operd' docs/design/test-spec-desktop.md
  ! grep -q "F6 is the stock" docs/design/test-spec-desktop.md
  ! grep -q 'F6=stock' docs/design/test-spec-desktop.md
  ```

## 4. P1 — open or partial

| ID | Status | Evidence / why it fails | Acceptance (repo root) |
|---|---|---|---|
| P1-1 proxy | still open | `TC-DSK-210..213` (`test-spec-desktop.md:361-364`) name `PUT /api/v1/settings/network`, but no route or `operon/rpc/network.py` exists; the row says "M4 起" while HAL M4 is sandbox UI/API and carries no proxy gate or owner decision (`HANDOVER-2026-12-10:101`). `tests/test_network_proxy.py` is absent. | `python -m pytest tests/test_network_proxy.py -q` (currently file-not-found; after M4 must pass TC-210..213). Add handover M4 proxy gate + owner decision, or mark the rows `blocked` with that gate. |
| P1-2 same-version force | still open | TC-DSK-220..223 (`:372-375`) and TC-224 (`:389`) require a force same-version update; `operon/updates.py:285` returns `up_to_date`, `:320` requires `update_available`, and `control_api.py:1094-1122` has no `force`. `:366` says "M4/M5" but neither milestone names this work and no owner decision exists. TC-141 (`:291`) says apply "must not accept an `installer` field", but `control_api.py:1094-1122` accepts an absolute installer. | `python -m pytest tests/test_control_api_updates.py -q -k "force or same_version"` (currently deselected/exit 5; must contain a test after M4/M5). Add the force contract or mark TC-220..224 blocked with a named milestone/owner. |
| P1-3 CF-11 map | still open | `test-spec-sandbox.md:647` maps CF-11 (`link` resource escaping its approved root, capsule §17 `:480`) to SBX-010 (reserved names), SBX-013 (duplicate-key JSON) and SBX-064 (path traversal), plus SBX-125. The three wrong rows make the guard map non-auditable even though SBX-125 is a link-escape test. | `grep '^| CF-11' docs/design/test-spec-sandbox.md` must list only SBX-125 (and/or SBX-094), no SBX-010/013/064. |
| P1-4 status grammar | still open | Desktop `:3` says `pass | fail | blocked | not_run`; `:140` says `pass, failed, blocked, not_run`; table rows use `failed`. Sandbox `:570` says `passed, failed, blocked, skipped`. `case.json` at `:104` still uses `{… result, exit_code …}` while `:520` uses `{id, layer, status, …}`. A runner cannot know which token is valid. | `grep -nE 'pass(ed)? \| fail(ed)? \| blocked \| (not_run|skipped)' docs/design/test-spec-desktop.md docs/design/test-spec-sandbox.md` must return one vocabulary; `case.json` schema must use `status`. |
| P1-5 remote coverage | partial | SBX-113/114 (`test-spec-sandbox.md:363-364`) and SBX-125 (`:367`) now exist, and `:626` blocks remote-execution cases until M5. But desktop TC-145/146/225 (`:387-390`) are prose ("prepare remotely", "remote app update") with no method/path, no per-row `blocked` status, and TC-225 has no milestone; M5's matrix does not identify remote app update. | `grep -nE 'TC-DSK-(145|146|225).*(GET|POST|PUT) /api/v1/' docs/design/test-spec-desktop.md` must be non-empty; each row must carry `blocked` + milestone. |
| P1-6 §18 strict-build | new | `sandbox-capsule.md:512` requires "app build differs, three majors equal, strict deployment: reject unless `require_exact_build` is off". SBX-074..078 cover version/major/slot rows but not this one. SBX-122 (`test-spec-sandbox.md:375`) runs `check_version_consistency.py --strict`, a repo-consistency check, not the remote compatibility gate. `AUDIT-CLOSURE:63` wrongly calls this fixed by SBX-122. | `grep -n 'require_exact_build' docs/design/test-spec-sandbox.md` must be non-empty and name a compatibility case; `python -m pytest tests/ -q -k require_exact_build` must run it. |
| P1-7 F2 delete-source rerun | partial | TC-DSK-032 (`:182`) deletes the source between scan and migrate, then checks failure but has no "rerun repairs" step. F2 explicitly requires rerun repair (`HANDOVER-2026-09:211`). TC-031 covers the corrupt-registry branch only. | `grep -n 'TC-DSK-032' docs/design/test-spec-desktop.md \| grep -ci rerun` must be ≥1. |
| P1-8 D15 owner signature | new | `HANDOVER-2026-12-10:28-29` says 6.0.0 is "D15's default scope" and "D15 still needs an owner signature". `:145` says work starts only after approval. `docs/design/protocols/` contains `APPROVAL-2.4.json` only; no D15 approval record. The r3 reviewer cannot confirm that the scope being audited is the approved scope. | `git show ae5bcf161:docs/coverage/HANDOVER-2026-12-10.md \| grep -nE 'D15.*(approved\|批准记录)'` must find an approval, not "needs signature". |

## 5. P2 — documentation/evidence consistency

- **False closure claims:** `AUDIT-CLOSURE-2026-12-10.md:62` says CF-11 maps
  only SBX-010/013/064 (no SBX-125); `:63` says the §18 strict-build row is fixed
  by SBX-122. Both are contradicted above. Update the ledger to "partial/open".
- **Stable-roots red count:** the handover §5 row says the two red tests are
  "resolver default sibling + external rejection". The actual two failures are
  default sibling and `test_sibling_workspace_resolves`; the external-path
  rejection passes.
- **CF-21/22 narrative:** `test-spec-sandbox.md:631-632` describes SBX-123 as a
  hosts-file/site-packages test and SBX-124 as `.pth`/sitecustomize, but the
  owner rows (`:365-366`) define SBX-123 as manifest tamper and SBX-124 as the
  uv ban. Align the prose or the rows.
- **SBX-113 milestone:** `:626` blocks only §3.21 cases that target remote
  execution; SBX-113 (sandbox init) is an M4 item (`HANDOVER:101`) and the
  §3.21 table carries no per-case milestone. State each row milestone.
- **Desktop case.json schema:** `:104` still uses `result`/`exit_code` while
  `:520` uses `status`. This is part of P1-4; fix both in the same edit.

## 6. Coverage snapshot (spec presence, not execution)

| Requirement | Cases | State |
|---|---|---|
| install | TC-DSK-010..014 | present; unexecuted |
| proxy configuration | TC-DSK-210..213 | present; blocked M4, no gate (P1-1) |
| app upgrade 6.0.0→6.0.0 via GitHub | TC-DSK-220..224 | present; blocked, force absent (P1-2) |
| operator library query | TC-DSK-095, 140 | present; unexecuted |
| operator library install | TC-DSK-090..094 | present; unexecuted |
| remote connect | TC-DSK-143 | present; unexecuted |
| remote app update | TC-DSK-225 | prose only; no endpoint/milestone (P1-5) |
| local+remote interpreter/dependency/resource install | TC-DSK-100..114, 145/146; SBX-113/114 | present; remote rows prose (P1-5) |
| ≥5 GB light test + existing physical link | SBX-091..094, 125 | present; unexecuted |
| deploy from scratch | SBX-100/101 | present; unexecuted |
| 20 remote / 11 local ready | TC-DSK-143; SBX-110..112 | consistent (closed) |
| graph drawing | TC-DSK-125 | present; unexecuted |
| sandbox init | SBX-113 | present; red/M4 |
| network transfer | SBX-055..063 | present; unexecuted |
| sandbox receipt | SBX-040..044 | present; unexecuted |
| local/remote execution | SBX-034..039, 112, 114 | present; remote run unexecuted |
| interrupt/resume | SBX-045..050 | present; unexecuted |
| cancel | SBX-051..054 | present; unexecuted |
| result return | SBX-069..071 | present; unexecuted |

## 7. Verdict and what would flip it

**REJECT.** Closed: archive red state (5 failed, no xfail), F5 correctly blocked
for M2.5, stock-5.12.67/F2b correctly red for M2.5, F1 stable-root hashes, F2
corrupt-registry rerun, 11/20 environment matrix, 107/107 case counts, protocol
2.4 status.

To reach PASS:

1. Resolve P0-1 by restoring the HANDOVER-2026-09 §7.5 F4/F6 definitions (or a
   signed owner decision that renumbers them) and update every gate table.
2. Fix or explicitly block each P1 with a milestone **and** an owner decision in
   the handover: proxy M4 gate, same-version force milestone, CF-11 map,
   one status grammar, remote rows plus milestones, §18 strict-build case,
   F2 delete-source rerun, and D15 approval.
3. Re-run the archive and stable-root tests at the resulting commit and attach
   the output to the audit closure.
