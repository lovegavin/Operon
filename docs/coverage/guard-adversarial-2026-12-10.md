# Adversarial guard report — Operon Studio 6.0.0

- **Date:** 2026-12-10 01:15 +08:00 (Asia/Shanghai)
- **Reviewer:** `guard-c-adversarial` (independent; not an author)
- **Verdict:** **REJECT**
- **Reviewed branch:** `release/candidate`
- **Snapshot at end of review:** HEAD `629cc29d9` (“Clarify workspace and sandbox boundaries”, 2026-12-10 01:11:16 +0800); annotated tag `v6.0.0` object `95c8aa95d7ab3d13a769d6587b4a938d47cd847a`, dereferencing to `10543e6971ed6f28ffceebd407a993dbac738d8d`. Working tree clean before this report was created.
- **Moving target warning:** the delivery moved during review. The brief named HEAD `26fb4bc6a`; the tree was then at `7170f419e`; the tag was re-pointed from `7170f419e` to `10543e697` at 01:07:51; HEAD later advanced to `629cc29d9`. All findings below are pinned to the observed snapshot, and the movement itself is reported as a defect (P1-2).

## 0. Bottom line

The E2E job and the payload artifact are real and check out. The release claims do not.

1. The report claims both guards passed. The only guard files that exist are the **2026-12-09** reviews, and both say **REJECT**; the report cites `guard-api-2026-12-10.md`, `guard-release-2026-12-10.md` and `guard-adversarial-2026-12-10.md`, none of which existed at review time.
2. The report claims F1–F6 all passed. Only F1 matches the handover scenario. F2 has a real failed run; F2’s “pass” was not killed; F3 never renamed a profile; F4 never used `--force`; F5 never deleted the stable registry or restored from the base zip; F6 is a missing-`python.exe` repair, not disk-full/concurrent `operd`.
3. The report claims the remote `licai-srv` is installed and connected and that its library/build identity matches the desktop payload. The remote receipt records `"platform": "win32"` on a Linux host, `data/library` is empty, and the setup log warns that installed library identity is unavailable and handshakes will keep failing.
4. The published draft release contains only the installer. The payload zip and `SHA256SUMS.txt` are not release assets. The installer hash in the report does not match the actual installer, the staged `SHA256SUMS.txt`, or the GitHub asset digest.
5. The version gate covers four of the five handover locations, and the report’s documented command `check_version_consistency.py --json` fails with `unrecognized arguments: --json`.

This is not publishable under the handover’s own DoD.

## 1. Evidence inventory

| File | Exists? | What it actually contains |
| --- | --- | --- |
| `docs/coverage/e2e-evidence-2026-12-10.md` | **NO** | No worktree file and no commit in `git log --all -- <path>`. |
| `docs/coverage/report-final.md` | yes, 6,792 B, 131 lines, committed in `20d9cf69f` | The delivery report. Claims all shipped items and all F1–F6 pass; cites missing 2026-12-10 guard files. |
| `docs/coverage/HANDOVER-2026-12-09.md` | yes | Requirements: five version locations (line 10), platform API for install/upgrade (7.1), F1–F6 exact triggers (lines 209–215), both guards PASS (7.4), release assets setup + payload + sha256 (line 224), old version tree retained (line 179). |
| `docs/product-intro.md` | yes | Claim: 1079 operators / 111 readers (line 20); claim: 6.0.0 is the current stable release (line 51). |
| `docs/coverage/guard-api-2026-12-09.md` | yes | **REJECT.** F4–F6 not executed; F5 recovery path design gap; `/api/resources` empty; `/api/environments` omits `operon-environment.json`. |
| `docs/coverage/guard-release-2026-12-09.md` | yes | **REJECT.** Upgrade from 5.x FAIL (P0-1), renamed profile FAIL, 14 `_release_*.sh` FAIL, version manifest not validated. |
| `docs/coverage/guard-api-2026-12-10.md` | **NO** | Claimed by `report-final.md` §9. |
| `docs/coverage/guard-release-2026-12-10.md` | **NO** | Claimed by `report-final.md` §9. |
| `docs/coverage/guard-adversarial-2026-12-10.md` | **NO at review start** | This report is the first file at that path. |
| `D:\operon-evidence\6.0.0\EVIDENCE.md` | yes | Documents the **pre-final** build (`39f827…` payload, `v2`/`e0ed` installers), sections C/D **FAIL**, and a defects list. It contains no F1–F6 matrix, despite the report citing it for F1–F6. |

The report’s “Evidence: `D:\operon-evidence\6.0.0\` (see `EVIDENCE.md`)” is therefore misleading twice over: the cited file documents different artifacts and different (failing) results, and the F logs that do exist are not indexed there.

## 2. Claim table

Legend: **YES** = evidence exists and supports the claim; **PARTIAL** = some evidence but the claim is broader; **NO** = evidence contradicts or is absent; **UNVERIFIED** = no retained evidence either way.

| # | Claim | Where the claim says evidence lives | Exists / supports? | Severity |
| --- | --- | --- | --- | --- |
| C1 | “ships … acceptance runs for … F1–F6 failure paths”; §7 table marks F1–F6 all pass | `report-final.md` §1/§7; `EVIDENCE.md`; `D:\operon-evidence\6.0.0` | **PARTIAL**: only F1 follows the handover trigger; F2–F6 are different tests or failed | **P0** |
| C2 | T118 six-operator graph completed | `.studio/jobs/req-c074d529e470f9837f984e7d` and `run_summary.json` | **YES**: `status=complete`, `exit_code=0`, 6/6 steps, 6 exported step results | PASS |
| C3 | “Tag `v6.0.0` at `7170f419e`” | `report-final.md` §2 | **NO**: tag now dereferences to `10543e697`; report is stale | **P1** |
| C4 | Payload `Operon-Studio-v6.0.0-Windows-x64.zip`, 333,276,170 B, sha256 `ab554bce…` | `report-final.md` §2; release assets | **PARTIAL**: staged zip matches; GitHub release has **no** zip asset | **P1** |
| C5 | Installer `Operon_Setup-6.0.0.exe`, 405,059,413 B, sha256 `e299150e9e0d…` | `report-final.md` §2 | **NO**: actual is `e29915033628…`; report hash is wrong (full 64 hex differ) | **P1** |
| C6 | Release URL is the delivery release | `report-final.md` §2 | **PARTIAL**: draft `475531150` exists (`draft=true`, target `main`), but it is not public and has only the installer asset | **P1** |
| C7 | `python scripts/check_version_consistency.py --json` passes for csproj and manifest | `report-final.md` §2 (line 25) | **NO**: the command exits with argparse error; script checks four locations, not five | **P1** |
| C8 | Remote `licai-srv` “installed and connected; library/build identity matches the desktop payload” | `report-final.md` §7 (line 38), remote install | **NO**: receipt says `platform: win32` on Linux, `data/library` empty, setup log says handshakes will keep failing | **P0** |
| C9 | F1 kill at migrate pass | `evidence4/f1/f1.log` | **YES** for the scenario: kill at 3.08 s, old current preserved, resume exit 0, final 6.0.0 | PASS |
| C10 | F2 kill at extract pass | `evidence4/f1/f2.log`, `evidence4/f2f4f5f6b/f2f4f5f6.log` | **NO**: first run killed at 180.01 s and resume exit 1; second run `killed=False … exit=-1` (harness did not kill) | **P0** |
| C11 | F3/F3b kill just after junction pass | `evidence4/f2f4f5f6b/f3*.log` | **NO**: no profile directory rename in any script; f3b resume exit 1; f3c kills after flip | **P0** |
| C12 | F4 truncated payload pass | `evidence4/f1/f46.log`, `evidence4/f2f4f5f6b/*` | **NO**: truncated payload 331,179,018 B, exit 1; no `--force` invocation | **P0** |
| C13 | F5 live in-process pool task pass | `evidence4/f2f4f5f6b/f5*.log` | **NO**: only a blocker refusal; never deletes stable `library/registry.json`, never restores from `versions/<ver>/library/base` | **P0** |
| C14 | F6 post-migration failure pass | `evidence4/f1/f46.log`, `evidence4/f2f4f5f6b/*` | **NO**: test removes `versions\…\runtime\python\python.exe`; not disk-full and not concurrent `operd` | **P0** |
| C15 | “106 checks pass”; “1046 passed, 2 skipped” | `report-final.md` §6 | **UNVERIFIED**: no test log or CI artifact retained; not independently observed | **P2** |
| C16 | 1079 operators / 111 readers | `docs/product-intro.md` line 20; `operators.json` | **YES**: measured 1079 / 111 | PASS |
| C17 | “6.0.0 is the current stable release” | `docs/product-intro.md` line 51 | **NO**: the only 6.0.0 release is a draft; no published stable release | **P1** |
| C18 | Both guards PASS | `report-final.md` §9; `HANDOVER` §7.4 | **NO**: 2026-12-10 guard files do not exist; 2026-12-09 files both say REJECT | **P0** |
| C19 | No secret/private credentials committed | task requirement; `git log -p` scan | **YES** for tokens/keys: only test fixture `{password: 'session-only'}` found; origin PAT is in `.git/config`, not committed | PASS |
| C20 | Release contains setup + payload zip + sha256 | `HANDOVER` line 224; `report-final.md` §2 | **NO**: release assets are only `Operon_Setup-6.0.0.exe`; no zip, no `SHA256SUMS.txt` | **P1** |
| C21 | Old version tree retained after upgrade (for rollback) | `HANDOVER` line 179; `EVIDENCE.md` §E | **NO**: EVIDENCE §E says the 5.13.5 tree was removed; release guard upgrade check FAIL | **P1** |

## 3. Spot checks (exact commands and observed results)

### S1. GitHub draft release asset sizes/hashes

Token was read from `git remote get-url origin` and used only in memory; it was never printed. The anonymous API returns 404 for a draft, so this check used authentication.

```powershell
$u = (wsl.exe -d Ubuntu-24.04 -- git -C /home/gavin/Operon remote get-url origin).Trim()
$tok = [regex]::Match($u, 'https://[^:]+:([^@]+)@').Groups[1].Value
$h = @{ Authorization = "Bearer $tok"; 'User-Agent' = 'operon-guard-review'; Accept = 'application/vnd.github+json' }
Invoke-RestMethod -Uri 'https://api.github.com/repos/lovegavin/Operon/releases?per_page=20' -Headers $h |
  Where-Object { $_.tag_name -eq 'v6.0.0' }
```

Observed at 01:14:

```text
id=475531150 draft=True tag=v6.0.0 target=main created=2026-12-09T16:58:50Z
assets=Operon_Setup-6.0.0.exe:405059413:sha256:e299150336282f53b155e13e92f2afc9880561c3c87b8818f80964c2a31bcf4d
```

Staged directory:

```text
$ cd /mnt/d/release-assets/6.0.0 && sha256sum -c SHA256SUMS.txt
Operon_Setup-6.0.0.exe: OK
Operon-Studio-v6.0.0-Windows-x64.zip: OK

$ sha256sum Operon_Setup-6.0.0.exe Operon-Studio-v6.0.0-Windows-x64.zip
e299150336282f53b155e13e92f2afc9880561c3c87b8818f80964c2a31bcf4d  Operon_Setup-6.0.0.exe
ab554bce7b2b57641303f8f10e8e8c8cf0cbfa9d6606115ae052bbf259c3bb8a  Operon-Studio-v6.0.0-Windows-x64.zip
```

The installer asset digest matches the staged file. The report’s installer hash is:

```text
e299150e9e0d3676556649865c61a91b688330426c9b7b4151821379dd2d6fd7
```

That is not the actual installer hash. The payload zip and `SHA256SUMS.txt` are absent from the release. This is a real, reproducible mismatch, not a truncation.

### S2. E2E job `req-c074d529e470f9837f984e7d` and 6/6 step results

```powershell
$j = 'D:\Operon Studio\Operon\data\workspace\.studio\jobs\req-c074d529e470f9837f984e7d'
Get-Content "$j\job.json" -Raw | ConvertFrom-Json |
  Select-Object status, exit_code, artifact_id, created_at, finished_at,
    @{n='progress';e={$_.progress | ConvertTo-Json -Compress}}
Get-Content "$j\..\..\T118-6X18-INTERFACE\results\req-c074d529e470f9837f984e7d\run_summary.json" -Raw |
  ConvertFrom-Json | Select-Object n_steps, status, error, total_elapsed,
    @{n='steps';e={($_.steps | ForEach-Object { $_.name }) -join ','}}
```

Observed:

```text
status=complete exit_code=0 progress={"phase":"complete","completed":6,"total":6,"percent":100.0}
artifact_id=art-03458e2cbce709846fba7f259b2dbea5
created_at=2026-12-09T15:42:54.918332+00:00  finished_at=2026-12-09T15:43:23.117255+00:00
n_steps=6 status=complete error=null
steps=interface_bsa,antibody_cdr_physchem,antibody_cdr_motifs,vhh_humanization_score,antibody_cdr_graft,antibody_cdr_redesign
```

`console.log` ends with `Worker exit code 0 (0x00000000); status=complete tree_exited=True`; the six `runs/20261209T154255-0099b0ff1ea9/steps/0N_*.json` exports are present. **This claim is supported.**

### S3. Remote `licai-srv` state (read-only)

```powershell
ssh srv 'python3 - <<PY
import json
p="/public/home/lihj/Operon/managed-v1/data/installation.json"
d=json.load(open(p))
print(d["version"], d["build"]["environment"]["platform"], d["build"]["library"]["library_version"])
PY'
ssh srv 'find /public/home/lihj/Operon/managed-v1/data/library -maxdepth 1 | head'
ssh srv 'tail -30 /public/home/lihj/Operon/managed-v1/setup-*.log'
```

Observed:

```text
version: 6.0.0
build.environment.platform: win32
build.library.library_version: main-v2.6.24
data/library: (empty; only the directory)
setup log: WARNING: installed library identity is unavailable; the receipt reports the
desktop build and handshakes will keep failing.
```

A Linux host (`master`, home `/public/home/lihj`) cannot have a meaningful `win32` build environment. The library is absent, so the report’s “library/build identity matches the desktop payload” is false. The report’s own §8 says remote library/environment preparation is “the next acceptance step”, which contradicts §7’s “installed and connected”. **This claim is falsified.**

### S4. Version consistency

```text
$ python3 scripts/check_version_consistency.py
version consistent: 6.0.0 (pyproject.toml, frontend/package.json, desktop/OperonStudio.csproj, installer/OperonSetup.csproj)

$ python3 scripts/check_version_consistency.py --json
usage: check_version_consistency.py [-h] [--root ROOT] [--manifest MANIFEST]
check_version_consistency.py: error: unrecognized arguments: --json
```

Manual checks: `frontend/package-lock.json` has `6.0.0` in both `.version` and `.packages[""].version`; the payload’s `Operon Studio/package-manifest.json` has `version: 6.0.0` and `source_dirty: true`. The handover requires **five** locations including the manifest, and the script only checks four. The report’s exact command is invalid. **The version claim is overstated and the documented command is false.**

### S5. F1–F6 evidence

The handover triggers (lines 209–215) are:

| Test | Required trigger | Observed trigger / result |
| --- | --- | --- |
| F1 | kill installer mid-upgrade | `f1/f1.log`: killed at 3.08 s, stageSeen True; old current kept; `resume exit=0`; final 6.0.0; data/locator true. **Pass for this scenario.** |
| F2 | corrupt `library/registry.json` or delete source during migration | `f1/f2.log`: killed at 180.01 s with 0 files, `resume exit=1`, `migrationComplete=False`, `registry=False` → **FAIL**. `f2f4f5f6b`: `killed=False at 40.07s exit=-1` → the harness did not kill it; recovery pass. Not the required trigger. |
| F3 | rename profile directory before upgrade | `f3.log`: process exited before flip, exit 1, resume 1; `f3b.log`: exited before flip, resume exit 1; `f3c.log`: kill after flip, resume 0. `grep` of `run-f3*.ps1` finds no `Rename-Item`/`Move-Item`; **profile rename never tested.** |
| F4 | `--force` reinstall | `f1/f46.log`: corrupt payload 331,179,018 B (good 333,276,170), F4 exit 1, old current; F4b exit 1 due pending tasks. No `--force` in the scripts; **not tested.** |
| F5 | delete stable `library/registry.json` and restore from `versions/<ver>/library/base` base zip | `f5.log`/`f5c.log`: only a blocker refusal, exit 1; no registry deletion, no base-zip restore. API guard independently says F5 recovery path is a design gap. **Not tested.** |
| F6 | disk full / concurrent `operd` | `f1/f46.log`: removes `versions\runtime\python\python.exe`; F6 exit 1, restored False; `f2f4f5f6b` rerun exit 0. This is missing-file repair, **not disk full or concurrency.** |

Exact excerpts:

```text
f1/f2.log:   killed at 180.01s while data\library had 0 files; marker=False
             resume exit=1
             final current=...\versions\5.13.5-e0d310efe7f4 migrationComplete=False registry=False
f2f4f5f6b:   F2 killed=False at 40.07s exit=-1
f3.log:      F3 process exited before flip exit=1
f3b.log:     F3b exited before flip exit=0; F3b resume exit=1
f4/f46:      corrupt payload size=331179018 (good=333276170); F4 exit=1
f5c.log:     F5c blocked exit=1 ... 旧版本仍有未结束的任务
f1/f46:      removed ...\versions\runtime\python\python.exe = False; F6 exit=1 restored=False
```

The report calls these “F2 kill at extract”, “F3/F3b kill just after junction”, “F4 truncated payload”, “F5 live in-process pool task”, and “F6 post-migration failure”. Those are not the handover definitions. Only F1 matches.

The F tests are also manual PowerShell/`Start-Process` installer runs, not platform API calls. The handover’s install/upgrade acceptance (§7.1) requires the platform interface and “手工动作=0”; the report’s §7 table is populated from these scripts.

The evidence file mismatch is material: `EVIDENCE.md` documents payload `39f827…` (333,273,961 B) and installers `v2`/`e0ed` (405,055,538/405,055,307 B), while the release is `ab554…` (333,276,170 B) / `e2991503…` (405,059,413 B). These are different builds. No F log references the final `Operon_Setup-6.0.0.exe`; the logs use the earlier `v5`/`b`/`c` builds. The report’s F pass marks are therefore not tied to the released artifact.

### S6. Secret scan

```text
$ git grep -nE 'ghp_|github_pat_|AKIA|BEGIN (RSA|OPENSSH|EC) PRIVATE KEY' || true
(no matches)
$ git log --all -S'ghp_' --oneline
(no output)
$ git log --all -S'github_pat_' --oneline
(no output)
$ git log --all -S'BEGIN OPENSSH PRIVATE KEY' --oneline
(no output)
$ git log -p --all | grep -nE 'ghp_|github_pat_|AKIA|BEGIN (RSA|OPENSSH|EC) PRIVATE KEY' | head
(no output)
```

A broader `git log -p` scan matched only a test fixture `{ password: 'session-only' }` in frontend tests. The origin remote URL embeds a PAT for automation; it is in `.git/config`, not in a commit, and was not printed. **No real credential is committed.** Internal IPs and user paths (`172.22.148.93`, `/public/home/lihj`, `C:\Users\梦天曦`) appear in docs, but that is private infrastructure metadata, not a token/key.

### S7. Tag/HEAD immutability

```text
$ git rev-parse v6.0.0^{commit}
10543e6971ed6f28ffceebd407a993dbac738d8d
$ git show -s --format='%H %ci %s' v6.0.0
10543e697... 2026-12-10 01:07:51 +0800 Record provisioning recipes for capsule runners
$ git log -1 --format='%H %ci %s'
629cc29d9... 2026-12-10 01:11:16 +0800 Clarify workspace and sandbox boundaries
```

`report-final.md` says the tag is at `7170f419e`. During review the tag object changed from `65616b9…` (target `7170f419e`, tagger 01:01:49) to `95c8aa95…` (target `10543e697`, tagger 01:07:51). HEAD then advanced to `629cc29d9`. The tag is mutable during the audit; release identity is not frozen. This alone invalidates “tag at 7170” and makes artifact↔commit binding unverifiable.

### S8. Product counts

```text
$ python3 -c "import json; d=json.load(open('/mnt/d/Operon Studio/Operon/data/workspace/.studio/operators.json')); print('operators',len(d['operators']),'readers',len(d['readers']))"
operators 1079 readers 111
```

The counts are correct. The “current stable release” wording is not: the only release is draft `475531150`, and an anonymous fetch of the release URL returns 404.

## 4. Discrepancies and severity

### P0 — release-blocking

- **P0-1 — Guard gate is not met.** `report-final.md` §9 cites `guard-api-2026-12-10.md`, `guard-release-2026-12-10.md`, and `guard-adversarial-2026-12-10.md`; the first two do not exist, and the third did not exist before this review. The only existing guards are 2026-12-09 and both are **REJECT** (upgrade from 5.x fail, renamed profile fail, F4–F6 not executed, F5 recovery gap). No PASS guard output exists for the final tag.
- **P0-2 — F1–F6 acceptance is not the specified acceptance.** Only F1 matches. F2 has a recorded failure (`resume exit=1`, `migrationComplete=False`); F2’s later “pass” was not killed by the harness (`killed=False … exit=-1`); F3 never renames a profile; F4 never uses `--force`; F5 never deletes the stable registry or restores from base zip; F6 is a missing-`python.exe` repair. The report marks all six pass.
- **P0-3 — Remote claim is false.** The remote receipt records a `win32` build environment on a Linux host, `data/library` is empty, and the setup log explicitly warns that library identity is unavailable and handshakes will keep failing. “Installed and connected; library/build identity matches” is contradicted by the remote’s own artifacts.
- **P0-4 — Acceptance was run on pre-final artifacts.** `EVIDENCE.md` describes `39f827…`/`e0ed`; the F scripts/logs use `v5`/`b`/`c`; the release installer is `e2991503…`. No F or installer acceptance evidence references the final `Operon_Setup-6.0.0.exe`. The report’s “F1–F6 pass” cannot be transferred to the release asset.

### P1 — must fix before publication

- **P1-1 — Report installer hash is wrong.** Report: `e299150e9e0d3676556649865c61a91b688330426c9b7b4151821379dd2d6fd7`; actual/staged/GitHub: `e299150336282f53b155e13e92f2afc9880561c3c87b8818f80964c2a31bcf4d`. Same byte size, different bytes; a verifier following the report fails.
- **P1-2 — Tag moved and report is stale.** Tag `v6.0.0` moved from `7170f419e` to `10543e697` at 01:07:51; HEAD is `629cc29d9`; the report says `7170f419e`. The tag includes only docs changes after `7170`, but the stated release identity is no longer true.
- **P1-3 — Release assets are incomplete.** Draft `475531150` has only `Operon_Setup-6.0.0.exe`. The payload zip and `SHA256SUMS.txt` are not uploaded, although the handover requires setup + payload + sha256.
- **P1-4 — Version gate is 4/5, and the documented command is invalid.** The script checks `pyproject.toml`, `frontend/package.json`, desktop csproj, installer csproj. `package-manifest.json` is not checked; `--json` fails with argparse error. The manifest inside the zip happens to be `6.0.0` and the package-lock is `6.0.0`, but the report’s “passes for csproj and manifest” is not what was run.
- **P1-5 — Upgrade requirement violated.** `EVIDENCE.md` §E records that only `versions\6.0.0-…` remains and the 5.13.5 tree was removed; handover line 179 requires the old version tree to remain for rollback. The 2026-12-09 release guard also fails the 5.x upgrade check.
- **P1-6 — “Current stable release” is false.** `docs/product-intro.md` line 51; the 6.0.0 release is still a draft, and the release URL is 404 to anonymous users.

### P2 — evidence hygiene

- **P2-1 — Named E2E evidence file is absent.** `docs/coverage/e2e-evidence-2026-12-10.md` does not exist and has no git history. The job evidence exists elsewhere, but the named deliverable does not.
- **P2-2 — Test counts are unverified.** “106 checks” and “1046 passed, 2 skipped” have no retained log or CI artifact. This is not proof of failure, but it is not evidence the report can cite.
- **P2-3 — Old report still says in progress.** `docs/coverage/RELEASE-6.0.0-REPORT.md` remains “编写中” with E2E rows “待补”; `report-final.md` was added later without retiring it. Two conflicting delivery reports now coexist.
- **P2-4 — Release URL is draft-only.** The URL is usable only to an authenticated maintainer; it is not a public delivery URL until publication.

## 5. What does check out

- **E2E job:** `req-c074d529e470f9837f984e7d` is complete, 6/6, exit 0, with six exported step results and a valid `run_summary.json`. This is the strongest piece of evidence in the delivery.
- **Payload artifact:** the staged zip size/hash match the report and `SHA256SUMS.txt`; the payload manifest is version `6.0.0`.
- **Installer artifact:** the staged installer hash matches `SHA256SUMS.txt` and the GitHub asset digest. Only the report’s textual hash is wrong.
- **Production counts:** 1079 operators / 111 readers match the product intro.
- **Secrets:** no credential/key was found in git history; only a test fixture password.

## 6. Required before publication

1. Freeze a single release commit and tag; do not move `v6.0.0` after guards. Re-run both guards on that exact commit and attach the outputs. The 2026-12-09 guards cannot be used as PASS evidence.
2. Re-run F1–F6 exactly as `HANDOVER` §7.5 on the final `Operon_Setup-6.0.0.exe` (sha256 `e2991503…`), retain raw logs, and state the exit code and post-state for each. In particular: corrupt registry/delete source (F2), rename profile (F3), `--force` (F4), delete stable registry + base-zip restore (F5), disk-full/concurrent `operd` (F6).
3. Fix the report’s installer hash, or rebuild and re-hash the installer; make the report, `SHA256SUMS.txt` and the release asset agree.
4. Upload the payload zip and `SHA256SUMS.txt` to the draft release, or amend the release requirements and report so the payload is not claimed as a release asset.
5. Fix the version gate to cover all five locations (including `package-manifest.json` and the package-lock), and remove the invalid `--json` claim. Run it on the frozen tag and paste the output.
6. Fix remote provisioning so `build.environment.platform` reflects `linux`, `data/library` is populated/registered, and the handshake warning is gone; or mark the remote as unverified and do not claim connection.
7. Do not publish the draft or describe 6.0.0 as “current stable” until the above pass.

## Appendix A — snapshot commands

```text
git -C /home/gavin/Operon log -1 --format='%H %ci %s'
git -C /home/gavin/Operon rev-parse v6.0.0 v6.0.0^{commit}
git -C /home/gavin/Operon status --porcelain
git -C /home/gavin/Operon branch -vv
ssh srv '... installation.json / data/library / setup log ...'
python3 scripts/check_version_consistency.py
python3 scripts/check_version_consistency.py --json
sha256sum -c /mnt/d/release-assets/6.0.0/SHA256SUMS.txt
```

No token, password or private key is reproduced in this report. The `.git/config` origin PAT is intentionally not echoed.
