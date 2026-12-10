# Code audit, round 2 — 2026-12-10

**Repository:** `/home/gavin/Operon` (WSL), branch `release/candidate`
**HEAD:** `f33d652a910d4ca985c32d474594d704719adbc7` — “docs: freeze sandbox capsule architecture 2.4; handover, test specs, audit closure”
**Tree:** clean at HEAD; this report is the only file written by this audit.
**Mode:** read-only; no code, spec, or existing document was edited; no commits.

## Verdict: **REJECT**

1 P0, 5 P1, 2 P2. The documents are substantially more honest than round 1: the installer-only no-op, the dual-file resolver change, the lock caveat and the uninstall ordering are now explicit. But the M2.5 exit gate still asserts the behavior M2.5 must delete, the archive “red-first” reproduction is false, and four quantitative or inventory claims remain wrong.

## What this commit changed

`git show --stat f33d652a` — 29 files, 7265 insertions, 257 deletions. Non-docs: `README.md`, `scripts/check_protocol_status.py` (new), `tests/test_archive_extraction.py`. **No file under `installer/` or `operon/` changed**, so every round-1 code finding is still present by construction; the only acceptable closure state is “planned, code unchanged”. Most documents say that; the exceptions are the findings below.

## P0

### P0-1 — The M2.5 exit gate asserts the rejection M2.5 removes, so it passes before the work

- `docs/coverage/HANDOVER-2026-12-10.md:96` names **TC-DSK-072** as the M2.5 exit gate.
- `docs/design/test-spec-desktop.md:219` defines TC-DSK-072 to expect `ValueError("Installation workspace must be inside the installation root; rerun Operon Setup.")` from `operon/installation.py:299-325` — exactly the `:317-318` branch that the same handover row says M2.5 must drop. Its traceability note says only “sibling layout lands in M2.5”; the expected value is not changed.
- `operon/installation.py:317-318` still raises it, and `tests/test_stable_roots.py:82-90` still asserts `<app>/data/workspace`.
- The design adds a target check at `docs/design/sandbox-capsule.md:404-408` (“a new resolver unit test that proves a sibling layout resolves to `<APP_ROOT>/../workspace` without raising”), but that test does not exist in `tests/`.
- **Impact:** any test derived from TC-DSK-072 is green today. The gate cannot distinguish “M2.5 done” from “resolver untouched”, so the round-1 P0 can be closed without code — the failure mode the handover calls P0 at `:19-20`.
- **Fix:** change TC-DSK-072 to expect sibling acceptance, keep a separate truly-outside case (e.g. `/tmp/ws`), write `tests/test_stable_roots.py::test_sibling_workspace_resolves` (red today), and list that test in the handover gate.

## P1

### P1-1 — “Three expected XFAIL” is false; the suite is red via XPASS, not the intended xfails

- `HANDOVER-2026-12-10.md:19-20`: `pytest tests/test_archive_extraction.py -q` with “three expected XFAIL, strict: these fail until M2; a green suite here is a P0”.
- `tests/test_archive_extraction.py:38-46`: the conflicting-member test is `xfail(strict=True)` but its body still asserts last-writer-wins `'{"second": true}'`. The extractor still overwrites, so the test **passes** and strict turns it into `[XPASS(strict)]`.
- Run: `.F.xx` — `1 failed, 2 passed, 2 xfailed`, exit 1. Only two xfails exist; the case that should be red-first passes. The suite is red, but the documented evidence is not reproducible.
- **Fix:** change line 46 to assert the protocol rejection (conflicting member raises) under `xfail(strict=True)`; then three genuine xfails exist and the command matches the document.

### P1-2 — Sandbox case count 90 is wrong: 90 + 11 = 101

- `HANDOVER-2026-12-10.md:117-118`: “692 lines, 90 case rows spanning SBX-001…090 and the owner matrix SBX-091…094 / SBX-100…114”.
- `wc -l` = 692 (correct). `grep -cE '^SBX-[0-9]{3} \|'` = 90, but they are SBX-001…090 only; `docs/design/test-spec-sandbox.md:342-357` §3.21 adds 11 more (091-094, 100, 101, 110-114). Total = 101.
- `docs/coverage/AUDIT-CLOSURE-2026-12-10.md:78` records P1-4 as FIXED “handover §5” — it is not.
- **Fix:** state “90 rows SBX-001–090 plus 11 owner-matrix rows (101 total)”, or recount all rows and use that number.

### P1-3 — “SBX-100…114” names eight IDs that do not exist

- `HANDOVER-2026-12-10.md:118` and `test-spec-sandbox.md:344` both say `SBX-100..114`; the spec defines only 100, 101, 110-114. 102-109 are absent. `HANDOVER:120` itself lists `SBX-100/101, SBX-110…114`.
- `AUDIT-CLOSURE:79` records P1-5 as FIXED — only the second list was fixed.
- **Fix:** replace both ranges with `SBX-100/101, SBX-110…114`.

### P1-4 — The M1-0 gate cannot enforce the owner-signature rule

- `HANDOVER:17-18` and `docs/design/protocols/PROTOCOL-STATUS.md:21`: “a refreshed `freeze.json` without a signature is drift, not a fix”.
- `scripts/check_protocol_status.py:55-57` (`--write`) regenerates `freeze.json` from observed hashes, then `:58-64` only compares hashes. `docs/design/protocols/freeze.json` holds six sha256 values and no signature field. An unsigned refresh therefore prints PASS and exits 0.
- Positive checks: the script is committed in `f33d652a`; it is named the M1-0 gate at `HANDOVER:16`, `design:77`, `design:518`, `PROTOCOL-STATUS:13`; it returns 1 on drift (`:36-41`, `:65-68`); a clean run prints `PASS protocol status 2.4`, exit 0.
- **Fix:** verify an owner signature (or a signed commit) over `freeze.json`, or reword the claim as a human process and record the signer in PROTOCOL-STATUS.

### P1-5 — §14 uninstall wording contradicts the layout and the code

- `docs/design/sandbox-capsule.md:409-411`: “Uninstall removes `APP_ROOT` and its receipt by default and keeps `workspace/` and `Operon-assets/` … Library, environments, asset contents and capsules are removed only by explicit purge flags.”
- But `design:108-112` puts `data/environments` and `data/library` **inside APP_ROOT**; removing APP_ROOT removes them. `installer/InstallEngine.cs:915-936` keeps `data`, `environments`, `workspace`; the receipt is `data/installation.json`, and only `--purge` deletes the data root (`:824-831`).
- **Fix:** describe the implemented contract — uninstall removes version trees, `current`, launcher and locator; keeps `data/` (library, environments), `workspace/`, `Operon-assets/` unless `--purge` — and keep the `:818`-before-`:796` ordering sentence.

## P2

### P2-1 — The gate-target file is red on Windows for an unrelated reason

- `HANDOVER:96` / `test-spec-desktop.md:219` point at “new `tests/test_stable_roots.py`”; the file already exists (the “new” label is stale), and on Windows `pytest tests/test_stable_roots.py -q` gives `1 failed, 6 passed`.
- `tests/test_stable_roots.py:93-110`: `pytest.raises(OSError)` at `:104` → “DID NOT RAISE OSError”; `:100` guards with `hasattr(stable, "chmod")`, which is always true on Windows, so the POSIX skip never applies.
- **Fix:** `pytest.mark.skipif(os.name == "nt", ...)` or inject the failing copy instead of relying on chmod.

### P2-2 — The closure ledger overstates the §9 inventory

- `AUDIT-CLOSURE:81` (P1-7): “handover §7/§9 lists handover, six reviews, four audits, guards, ledger”. `HANDOVER:166-176` §9 has only four audit rows; the six reviews are in §7 (`:147`) and closure §5. `HANDOVER:147-148` itself is correct apart from “two guards” (five files: guard-adversarial + api 09/10 + release 09/10).
- **Fix:** retarget the claim to §7/§5 and say “two guard suites (five reports)”.

## Round-1 item state

| Round-1 item | State | Evidence |
| --- | --- | --- |
| P0 workspace installer-only no-op | text honest, gate invalid | `design:400-408`, `HANDOVER:96`, P0-1 |
| P1-1 `install_files.py` | fixed | `HANDOVER:149` names `InstallFiles.cs`; no `install_files.py` tracked |
| P1-2 wrong commits | fixed | handover no longer cites `e8b060700`/`c7b92047a` |
| P1-3 lock model | fixed with caveat | `design:525-529` |
| P1-4 stats | partial (desktop correct, sandbox wrong) | P1-2 |
| P1-5 SBX IDs | partial | P1-3 |
| P1-6 uninstall ordering | spec fixed, code unchanged (honest) | `HANDOVER:96`, `design:410`; code still `:796` → `:818`; retention wording P1-5 |
| P1-7 inventory | partial | P2-2 |
| P2 `version.py` | fixed | `design:74` “planned for M1 and not present”; file absent |
| P2 old-tree retention | overbroad uninstall text | P1-5 |
| P2 archive test | not fixed | P1-1 |
| P2 capability route | unchanged, correctly future | `operon/control_api.py:135-148` static list; registry is M4 |
| P2 `pool_service.py` | unchanged, naming only | `operon/pool_service.py` exists (compute scheduler, not the asset pool) |

## Specific answers

1. **Workspace spec honesty / exit gate.** Honest that installer and `installation.py:317-318` must change in the same M2.5 change, and that an installer-only edit is a no-op (`design:400-408`; `HANDOVER:96`). It is **not** a usable exit gate: TC-DSK-072 expects the old rejection and the only target test is a design sentence, not code (P0-1).
2. **InstallFiles naming / stats / SBX / lock / uninstall / inventory.** Naming fixed; desktop `564` lines / `106` rows true; sandbox `692` lines true, `90` rows false (101); SBX range overstates 8 IDs; lock caveat present and accurate (`design:525-529`); uninstall ordering correct as a plan with code unchanged, but the retention paragraph is wrong; §7 inventory correct, §9 audits-only, closure overstates.
3. **Re-checked P2s.** `version.py` fixed; the capabilities endpoint is still a static list, not a registry (docs plan M4, no contradiction); `pool_service.py` exists; the archive test still encodes the old overwrite semantics (P1-1).
4. **Protocol gate.** `scripts/check_protocol_status.py` exists, is committed, is named the M1-0 blocking gate in four documents, and returns 1 on drift; a clean run exits 0. It does not enforce the signature claim (P1-4).
5. **Code claims.** `git diff --name-only f33d652a^ f33d652a` = `README.md`, `scripts/check_protocol_status.py`, `tests/test_archive_extraction.py` plus docs. The documents do not claim the code was fixed, except the uninstall paragraph and the gate implication.

## Evidence

```
git show --stat f33d652a        # 29 files; no installer/ or operon/ change
wc -l                           # handover 185, closure 102, design 629, desktop 564, sandbox 692
grep -cE '^SBX-[0-9]{3} \|' docs/design/test-spec-sandbox.md   # 90; §3.21 adds 11
python -m pytest tests/test_archive_extraction.py -q           # 1 failed, 2 passed, 2 xfailed, exit 1
python -m pytest tests/test_stable_roots.py -q                 # 1 failed, 6 passed, exit 1
python scripts/check_protocol_status.py                        # PASS protocol status 2.4, exit 0
test -e operon/version.py                                      # absent
```

**Verdict: REJECT** — fix P0-1 and P1-1…P1-5 before treating the handover as closed; the P2s can follow.
