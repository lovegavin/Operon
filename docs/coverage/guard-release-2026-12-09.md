# Release guard — Operon 6.0.0 (2026-12-09)

**verdict: REJECT**

Release guard audit of Operon 6.0.0. Read-only review of the checkout at
`\\wsl.localhost\Ubuntu-24.04\home\gavin\Operon`; all builds, installs and fault
injections were done in `%TEMP%\operon-guard` and `/tmp`. No repository source
was modified. This file is the only repository write.

Audited artifact: `Operon_Setup_600fix2.exe` (403,253,885 B, sha256
`395d65899df081bce3b71d0de3e7df9b7f58caab1151ea4c3a9753ea76bd3e1b`,
ProductVersion `6.0.0+c7b92047ab95499bd4f8d7754cea8093c3fd1876`).

## 1. Repository fingerprint

| Item | Value |
| --- | --- |
| HEAD at start | `c4fe355037e117d4d3b3481db302065afef7ca98` (Bump Operon Studio to 6.0.0) |
| HEAD at close | `4ce0768b7fcb246dff122e066965518b2f2b3368` |
| Tracked working-tree diff at close | empty — sha256 `e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855` |
| `git status --porcelain` at close | `?? docs/coverage/guard-api-2026-12-09.md` (one untracked file, another reviewer's report) |
| `git diff c4fe3550..4ce0768b7` | 15 files, +508/−20 — sha256 `1047d335d4eb78a8ae0ba158d2c6072aaff1dcc9f6432cebe1ed3f027d181331` |
| Status snapshot | `/tmp/guard-final-status.txt`, sha256 `fcd743c185663e5dccfab7e5509533b1827997e7924fc58e16cb2d29dfb165a0` |

HEAD moved five commits during the audit (all authored by the team, not by this
review): `bff67b3f8` product-name fix, `e8b060700` v1 route auth, `c7b92047a`
active installation paths, `a972643bd` `.gitignore`, `ee0edc841` launchers,
`4ce0768b7` release report. The audited installer was built from `c7b92047a`
before `ee0edc841`; that commit changes only `WriteLaunchers`
(`installer/InstallEngine.cs`), so the migration code exercised below is
identical at `4ce0768b7`.

## 2. Version consistency

Command (WSL): `python3 scripts/check_version_consistency.py`; exit code **0**.

```
version consistent: 6.0.0 (pyproject.toml, frontend/package.json, desktop/OperonStudio.csproj, installer/OperonSetup.csproj)
```

Five places were checked by hand as well: `pyproject.toml:7`,
`frontend/package.json`, `desktop/OperonStudio.csproj:11`,
`installer/OperonSetup.csproj:11`, and the built payload manifest
`package-manifest.json` (version `6.0.0`, product `operon`). The fifth value is
only verified when `--manifest` is passed: `scripts/check_version_consistency.py:60-61`
appends it to the checked list only in that branch, and no caller passes it
(`scripts/package_release.py:280` merely writes the manifest). The script's
default claim of consistency therefore covers four package files, not the
manifest its own docstring advertises. Finding P2-3.

## 3. Build repeatability and payload

Windows, .NET SDK 9.0.304:

- `dotnet build installer/OperonSetup.csproj -c Release -p:EnableWindowsTargeting=true`
  → exit 0, `0 个错误`, elapsed 00:00:01.32 (`build2-installer.log`).
- `dotnet build desktop/OperonStudio.csproj -c Release`
  → exit 0, `0 个错误`, elapsed 00:00:01.90 (`build2-desktop.log`).

Both were no-op builds at `c7b92047a` (outputs already current); an earlier
full host publish at the same commit produced the 403 MB setup binary above.
Reproducibility limits: the payload zip embedded in `Operon_Setup_600fix2.exe`
(`package-manifest.json`: sha256 `bb6128cc3939d24addfd3fb1d468265764afc7acad5d5115c48b446402719e92`,
331,472,583 B, 25,316 files, `source_dirty: true`) is no longer on disk;
`/home/gavin/dist-r13/` holds only the 5.12.78 payload (332,633,710 B), and
`/tmp/guard-payload7/Operon-Studio-v6.0.0-Windows-x64.zip` has been replaced by
a repository copy, so a bit-for-bit rebuild at `4ce0768b7` could not be
demonstrated. Payload composition was verified instead from the packaging code
and the installed tree: `scripts/package_release.py:14-18` copies only
`src`, `operon`, `operon_sdk` plus seeded library/documentation, excludes
`docs/verification`, `docs/coverage` (`:36-37`), never copies the repository
`environments/` directory, and ships a single `library/base/*.operon-library.zip`
as the seed (`:120-134`); the clean installation at
`%TEMP%\operon-guard\clean\versions\6.0.0-bb6128cc3939` contains no
`library/environments` and no imported library tree (verified). This is a
composition check, not a reproducible-build check — Finding P1-3.

## 4. Repository hygiene

- Fourteen tracked release scripts remain in HEAD despite the handover naming
  them obsolete: `scripts/_release_audit.sh`, `_release_commit.sh`,
  `_release_finalize.sh`, `_release_impl.sh`, `_release_make.sh`,
  `_release_make2.sh`, `_release_pack.sh`, `_release_prepare.sh`,
  `_release_run.sh`, `_release_ship.sh`, `_release_stage.sh`, `_release_step5.sh`,
  `_release_subset.sh`, `_release_wrap.sh` — Finding P1-2.
- Untracked: one file, `docs/coverage/guard-api-2026-12-09.md` (another
  reviewer). No untracked build artifacts or large files in the workspace.
- Earlier in the session the worktree was dirty with three unrelated edits
  (`src/web/environment_api.py`, `nodes_api.py`, `update_api.py`, +39/−10);
  those were committed/cleaned by the team before close and are not part of the
  reviewed artifact.

## 5. Fault injection

All runs used the real installer, a real 5.12.78 fixture
(`versions\5.12.78-abcdef123456` with `runtime\python`, `library\registry.json`,
`workspace`, `data\{library,workspace,environments}`) and a legacy receipt.

### F1 — kill during upgrade: PASS

`f1b.ps1` starts the setup exe, waits until the staging directory
`versions\.install-*` holds ≥150 files, then `taskkill /PID <pid> /T /F`.

Evidence: `%TEMP%\operon-guard\f1-data-before.txt`,
`f1-data-after.txt`. After the kill the old `current` junction still resolves to
`versions\5.12.78-abcdef123456`, the old tree is intact, and the three data
areas are unchanged: `environments\demo-env\env.json` keeps byte count 21 and
sha256 `9e93677ae3781c4ba97bfefa0094f4a370ce52051b488ea4eef5dd5d9a9c80fe`.
The only addition is `data\.installation.previous.json` (427 B, sha256
`f90d3282fec877c217ee53adbd9846d40c701d80faf84869462750ea8a7fc384`), the
rollback journal — expected. Requirement satisfied.

### F2 — migration failure: FAIL (and it exposed the P0 bug)

`f2run.ps1` pre-seeded `data\library\registry.json` with edited content to force
a merge conflict, then ran the upgrade. Result: exit 1, 201.5 s, message
`稳定库迁移失败，旧版本保持完整可用。详情见安装日志。`, old `current`
restored, staging directory removed, old version retained. Rollback behaviour is
correct, but the failure is not the intended hash conflict — see P0 below.

### F3 — profile directory renamed before upgrade: FAIL

`f3run.ps1` renames `%USERPROFILE%\.operon\profiles\0123…` to
`0123….renamed`, then upgrades. Result: exit 1, 203.5 s,
`参数错误。 : '...\f3tree\inst\versions\5.12.78-abcdef123456\library\registry.json'`,
old `current` and old tree intact, no new profile created (upgrade never reached
promotion), data areas intact. **Control run without the rename**
(`f3ctl.ps1`, identical fixture) failed with the *same* error and the same
residue, so the rename is not the trigger; the assertion "new version rebuilds
the profile" cannot pass because upgrade fails for every 5.x install. Assertion
FAIL, and the result is evidence for P0, not for profile handling.

### P0 — every 5.x upgrade fails in library migration

Root cause:

- `installer/InstallEngine.cs:978` calls
  `MergeDirectoryNoOverwrite(entry, Path.Combine(target, label))` for **every**
  entry, including plain files.
- `installer/InstallEngine.cs:1024-1033` unconditionally executes
  `Directory.CreateDirectory(target)` and then
  `foreach (var entry in Directory.EnumerateFileSystemEntries(source))`.
  When `source` is a file, the helper creates a directory at the destination
  name and then enumerating the file throws `IOException: 参数错误`
  (Win32 ERROR_INVALID_PARAMETER 87) at `FileSystemEnumerator.FindNextEntry` —
  exactly the stack in every `setup.log` captured here.
- If the destination already exists as a file (F2's seeded conflict),
  `Directory.CreateDirectory(target)` throws instead and is swallowed as
  `complete=false` → the generic "稳定库迁移失败" message.

Observed residue: after each failed upgrade
`<install>\data\library\registry.json` exists as a **directory** (verified with
`Get-Item` → `Mode d-----`) while the source
`versions\5.12.78-abcdef123456\library\registry.json` remains a 43-byte file
`{"schema_version":1,"operators":["demo"]}`. Fresh installs are unaffected
because `MigrateLibrary` returns early when `versions/` is absent, which is why
only the upgrade path is broken. Reproduction: three independent runs (F2,
F3-renamed, F3-control) on `c7b92047a`; `ee0edc841` does not touch this code.

Fix: in `MigrateLibrary`, branch on `Directory.Exists(entry)` vs
`File.Exists(entry)` (copy files with `File.Copy` when the target is absent),
and make `MergeDirectoryNoOverwrite` reject non-directory sources instead of
calling `Directory.CreateDirectory` on them. Add an upgrade integration test
that runs a 5.x fixture with a `library/registry.json`; add a regression test for
the "destination already exists as file" case.

### P0 (historical, fixed during audit) — product identity mismatch

At `c4fe3550`, `operon/installation.py:266` accepted only
`product in {'operon'}` while `installer/InstallEngine.cs:459-461` wrote
`product = "Operon"` into `operon-install.json`. Every upgrade then failed at
82 % with `Unknown installation product; rerun Operon Setup.`
(`upgrade1-result.json`, `upgrade1.log`). `bff67b3f` fixed the comparison
(`product.strip().lower() != 'operon'`) and added `tests/test_stable_roots.py`.
The reviewed binary at `c7b92047a` includes the fix; the defect is listed here
because the release tag was cut on a commit that shipped a non-functional
installer, and because `tests/test_isolated_install.py:50-52` still asserts the
branded name is *invalid* (P1-1).

## 6. Tests

- `python3 -m pytest -q tests/test_installation_prune.py tests/test_installation_idle.py tests/test_remote_provision.py tests/test_remote_installation.py tests/test_remote_handshake.py tests/test_remote_cleanup.py tests/test_remote_upgrade_retire.py`
  → **83 passed in 152.18 s**, exit 0 (`pytest-all.log`, final HEAD).
  A run 20 minutes earlier, before `.gitignore` handled the development
  `library/registry.json`, produced **60 passed, 23 errors** with every error at
  `tests/test_remote_handshake.py:18` through `operon/packages.py:68`
  (`manifest_only` false because the checkout had `library/seed`). The suite is
  environment-sensitive and should not depend on repository-local library state.
- `tests/native_setup`: with a fresh target directory argument,
  `dotnet run --project tests/native_setup -c Release -- <dir>` →
  `PASS: 102 native installer checks`, exit 0 (`native-final.log`). Without an
  argument it crashes at `tests/native_setup/Program.cs:7` (`args.Single()`)
  with `ThrowNoElementsException` — P2-2.

## 7. Findings

| id | severity | location | finding |
| --- | --- | --- | --- |
| P0-1 | P0 | `installer/InstallEngine.cs:978`, `:1024-1033` | Library migration treats files as directories; every 5.x upgrade fails at 82 % with `IOException 参数错误` and leaves a directory where `data\library\registry.json` should be. Reproduced 3×; blocks F2/F3 and all upgrades. |
| P0-2 | P0 | `operon/installation.py:266`, `installer/InstallEngine.cs:459-461` (at `c4fe3550`) | Product-name mismatch made the 6.0.0 installer reject every install at 82 %. Fixed by `bff67b3f`; release commit itself was broken. |
| P1-1 | P1 | `tests/test_isolated_install.py:50-52` | Test asserts branded product `"Operon"` is invalid; contradicts the shipping installer and would fail once the product-name fix is exercised. |
| P1-2 | P1 | `scripts/_release_*.sh` (14 tracked files) | Obsolete release scripts still tracked; hygiene DoD not met. |
| P1-3 | P1 | `scripts/check_version_consistency.py:60-61`, `scripts/package_release.py:280` | Version consistency never validates the payload manifest unless `--manifest` is passed, and no caller passes it; build is not reproducible (`payload.json` zip missing, `source_dirty: true`). |
| P1-4 | P1 | `installer/InstallEngine.cs:970-971` | `MigrateLibrary` silently skips version directories that lack `library/registry.json` (`directories` count 0, then marker written), i.e. a version's imported library can be dropped without an error. |
| P2-1 | P2 | `installer/InstallEngine.cs` (stage lifecycle) | Killed upgrades leave `versions/.install-*` staging trees until the next run prunes them; no immediate cleanup on failure (observed in F1). |
| P2-2 | P2 | `tests/native_setup/Program.cs:7` | `args.Single()` crashes with `ThrowNoElementsException` instead of printing usage. |
| P2-3 | P2 | `scripts/package_release.py:280` | Payload manifest uses lowercase `product: "operon"` while the installer writes `"Operon"`; harmless after `bff67b3f`, but the two identities should be unified. |

## 8. DoD checklist (handover §8)

| Requirement | Status |
| --- | --- |
| Five version locations consistent | PASS (4/4 scripted + manifest 6.0.0; manifest not scripted) |
| Installer and desktop build | PASS (exit 0) |
| Payload excludes environments + imported library, includes base zip | PASS by code + installed-tree inspection; reproducible payload build NOT verified |
| Upgrade from 5.x | **FAIL** — P0-1 |
| Interrupted upgrade keeps old install usable | PASS (F1) |
| Migration failure rolls back, old version retained | PASS (F2/F3 rollback behaviour) |
| Renamed profile recovers | **FAIL** — upgrade never completes (P0-1) |
| No `_release_*.sh` | **FAIL** (14 files) |
| Focused tests green | PASS (83 passed) with documented environmental caveat |

## 9. Evidence inventory

`%TEMP%\operon-guard` (run under user `梦天曦`):

- `Operon_Setup_600fix2.exe` (sha256 `395d6589…bd3e1b`), `payload.json`, `payload6.json`
- `build2-installer.log`, `build2-desktop.log`, `native-final.log`, `pytest-all.log`
- `f1b.ps1`, `f1-data-before.txt`, `f1-data-after.txt`
- `f2run.ps1`, `f2b-result.json`, `f2-run.log`
- `f3run.ps1`, `f3b-result.json`, `f3-run.log`
- `f3ctl.ps1`, `f3ctl-result.json`, `f3ctl.log`
- `clean-result.json`, installed trees `clean`, `f2tree`, `f3tree`, `f3ctl`
- setup logs: `%LOCALAPPDATA%\Operon\Setup\20261209T130530-008a518b\setup.log` (F3),
  `20261209T132341-3df3ad2a\setup.log` (F3 control)

Limitations: no 5.x GUI was launched (headless assertions only); the audited
binary predates `ee0edc841`; payload rebuild at final HEAD was not possible
because the embedded payload zip is absent. The P0 migration defect is
independent of those limits (code unchanged in the audited range).

## 10. Recommendation

Reject 6.0.0. Fix P0-1 (file/directory handling in `MigrateLibrary`), unify the
product identity in the locator and tests, delete the obsolete `_release_*.sh`
scripts, and make the version check cover the payload manifest. Re-run F2/F3
after the fix; keep F1 as a regression test.
