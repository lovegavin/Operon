# Release guard — Operon Studio 6.0.0

**Verdict: REJECT** — 2026-12-10 01:52 +08:00

Independent release guard for Operon Studio 6.0.0. All commands below were run in
this session between 2026-12-10 00:59 and 01:52 +08:00 against the staged
`D:\release-assets\6.0.0\` assets and the live draft GitHub release. No tracked
file was modified and nothing was committed; this report is the only file added by this guard; the other untracked coverage files belong to other agents.

The release assets themselves are byte-identical to the staged files and pass
their hashes. The rejection is for release identity/provenance and for two
upgrade-integrity defects, not for asset corruption.

## 1. Evidence header

| Field | Value |
| --- | --- |
| Repository | `/home/gavin/Operon` (`\\wsl.localhost\Ubuntu-24.04\home\gavin\Operon`), branch `release/candidate` |
| Guard baseline declared by task | HEAD `26fb4bc6aaf3cacce875c94427f38009c13e7dd9`, tag `v6.0.0` at that commit |
| First observed state, 01:00 | local HEAD `e73c60d11fb5cba02ac2cb75f24901b0e8ba6c27`; tag object `7b4a5bf79ad923599af5c139cb0c8df07e04835c` peels to `26fb4bc6a`; `ghssh/main` = `26fb4bc6a`; working tree clean |
| Final HEAD, 01:48 | `629cc29d9d7c6410987d0b6513d71175f726d083` |
| Final porcelain (before this report) | `?? docs/coverage/guard-adversarial-2026-12-10.md` only |
| Final tracked diff SHA-256 | `e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855` (empty `git diff HEAD`; the untracked file is not in the diff) |
| Final tag | annotated object `7488644948a252bbf4c3ffb4dafc3bddfdf6ce2f`, peels to `629cc29d9`, tagger date 2026-12-10 01:14:42 +0800 |
| Remote refs | `ghssh/main` = `ghssh/release/candidate` = `629cc29d9`; `refs/tags/v6.0.0` = tag object `74886449…` |
| GitHub release | draft `v6.0.0`, id `475531150`, `target_commitish: main`, created `2026-12-09T16:58:50Z`, updated `2026-12-09T17:13:55Z` |

The tag moved twice while the guard was running. All three annotated tag
objects still exist in the local object database and all carry the message
`Operon Studio 6.0.0`:

| Tag object | Peels to | Tagger (+08:00) |
| --- | --- | --- |
| `7b4a5bf79ad923599af5c139cb0c8df07e04835c` | `26fb4bc6a` | 2026-12-10 00:59:12 |
| `95c8aa95d7ab3d13a769d6587b4a938d47cd847a` | `10543e697` | 2026-12-10 01:08:02 |
| `7488644948a252bbf4c3ffb4dafc3bddfdf6ce2f` | `629cc29d9` | 2026-12-10 01:14:42 |

The release was still a draft at the end of the window; the public asset URLs
are the draft's `untagged-d600234cf2c81dabbf3a` URLs. The API-by-tag lookup
`/releases/tags/v6.0.0` returns 404 while the release is a draft, so the
release was read by id.

### Assets

All three assets report `state=uploaded`; the API `digest` fields match the
local staged SHA-256 values. The downloaded bytes are identical to the staged
bytes (`cmp` clean).

| Asset | Bytes | SHA-256 | API asset id | URL |
| --- | ---: | --- | ---: | --- |
| `Operon_Setup-6.0.0.exe` | 405,059,413 | `e299150336282f53b155e13e92f2afc9880561c3c87b8818f80964c2a31bcf4d` | 856341751 | https://github.com/lovegavin/Operon/releases/download/untagged-d600234cf2c81dabbf3a/Operon_Setup-6.0.0.exe |
| `Operon-Studio-v6.0.0-Windows-x64.zip` | 333,276,170 | `ab554bce7b2b57641303f8f10e8e8c8cf0cbfa9d6606115ae052bbf259c3bb8a` | 856374882 | https://github.com/lovegavin/Operon/releases/download/untagged-d600234cf2c81dabbf3a/Operon-Studio-v6.0.0-Windows-x64.zip |
| `SHA256SUMS.txt` | 192 | `13c52465ab17419fddeb3728370246384d402b6883e5dbd1a85f8b4beb126561` | 856396906 | https://github.com/lovegavin/Operon/releases/download/untagged-d600234cf2c81dabbf3a/SHA256SUMS.txt |

The downloaded `SHA256SUMS.txt` contains exactly the two hashes above and is
byte-identical to the staged copy.

## 2. Version consistency

`scripts/check_version_consistency.py:53-61` takes `pyproject.toml` as the
source of truth, checks `frontend/package.json`, `desktop/OperonStudio.csproj`
and `installer/OperonSetup.csproj`, and only checks a payload manifest when
`--manifest` is passed. The five-place result at HEAD:

| Place | Value | Evidence |
| --- | --- | --- |
| `pyproject.toml` | 6.0.0 | checked by script |
| `frontend/package.json` | 6.0.0 | checked by script |
| `desktop/OperonStudio.csproj` | 6.0.0 | checked by script |
| `installer/OperonSetup.csproj` | 6.0.0 | checked by script |
| payload `package-manifest.json` | 6.0.0 | checked with `--manifest` |
| bundled library | 2.6.24 | separate version, not part of app version |

```
$ python3 scripts/check_version_consistency.py; echo rc=$?
version consistent: 6.0.0 (pyproject.toml, frontend/package.json, desktop/OperonStudio.csproj, installer/OperonSetup.csproj)
rc=0
$ python3 scripts/check_version_consistency.py --manifest /mnt/d/guard-2026-12-10/manifest.json; echo rc=$?
version consistent: 6.0.0 (pyproject.toml, frontend/package.json, desktop/OperonStudio.csproj, installer/OperonSetup.csproj, /mnt/d/guard-2026-12-10/manifest.json)
rc=0
```

The manifest is written by `scripts/package_release.py:280-286`. It has keys
`files`, `product`, `python_bundled`, `runtime_mode`, `source_commit`,
`source_dirty`, `version`; it has **no** `build` field. The `ab554bce7b2b`
build id expected by the release checklist is only the first 12 hex characters
of the zip SHA-256 and the install directory name
(`versions/6.0.0-ab554bce7b2b`). See P2-1.

## 3. Asset integrity

Download and verification commands:

```
cd /mnt/d/guard-2026-12-10
python3 fast_dl2.py 8            # 8-way HTTP range download of the three API assets
sha256sum dl/Operon_Setup-6.0.0.exe dl/Operon-Studio-v6.0.0-Windows-x64.zip gh/SHA256SUMS.txt
cmp -s dl/Operon_Setup-6.0.0.exe /mnt/d/release-assets/6.0.0/Operon_Setup-6.0.0.exe && echo EXE_IDENTICAL
cmp -s dl/Operon-Studio-v6.0.0-Windows-x64.zip /mnt/d/release-assets/6.0.0/Operon-Studio-v6.0.0-Windows-x64.zip && echo ZIP_IDENTICAL
cmp -s gh/SHA256SUMS.txt /mnt/d/release-assets/6.0.0/SHA256SUMS.txt && echo SUMS_IDENTICAL
```

Output: `EXE_IDENTICAL`, `ZIP_IDENTICAL`, `SUMS_IDENTICAL`; the three hashes are
the values in the asset table. The API digest fields independently match.

Payload zip:

```
unzip -t dl/Operon-Studio-v6.0.0-Windows-x64.zip          # ZIP_TEST_OK
unzip -l dl/Operon-Studio-v6.0.0-Windows-x64.zip | tail -2 # 711852436 bytes, 25403 files
unzip -p dl/Operon-Studio-v6.0.0-Windows-x64.zip 'Operon Studio/package-manifest.json' > /tmp/opman.json
```

Payload manifest facts:

| Field | Value |
| --- | --- |
| product | `operon` |
| version | `6.0.0` |
| files listed | 25,402 (plus the manifest itself = 25,403 zip entries) |
| source_commit | `f9fc2e4b8074f3e2c172f6c605d563346eb91ee6` |
| source_dirty | `true` |
| runtime_mode | `management` |
| python_bundled | `true` |
| bundled library | exactly one `library/base/operon-library-main-v2.6.24.operon-library.zip` (7,360,212 bytes) |
| `environments/`, `workspace/`, `data/` entries | 0 |

The payload therefore has the 6.0 data layout (empty `data/`, locator written by
the installer, payload library under `library/base`).

Installer trailer (`OPERON-SETUP-V1`):

```
python3 - <<'PY'
import struct, hashlib
p = '/mnt/d/guard-2026-12-10/dl/Operon_Setup-6.0.0.exe'
b = open(p, 'rb').read()
assert b[-16:] == b'OPERON-SETUP-V1\x00'
off, ln = struct.unpack('<qq', b[-32:-16])
print(len(b), off, ln, hex(off + ln + 32))
h = hashlib.sha256()
with open(p, 'rb') as f:
    f.seek(off); left = ln
    while left:
        chunk = f.read(min(1 << 20, left)); h.update(chunk); left -= len(chunk)
print(h.hexdigest())
PY
```

Observed: `405059413 71783211 333276170`; payload SHA-256
`ab554bce7b2b57641303f8f10e8e8c8cf0cbfa9d6606115ae052bbf259c3bb8a`, equal to
the zip hash. The trailer layout is implemented by
`scripts/build_setup.py:13,52` (`struct.pack('<16sqq', MAGIC, offset, size)`)
and read by `installer/InstallFiles.cs:20,105-107`.

Provenance values found in the artifacts:

| Artifact | Embedded/source commit | Evidence |
| --- | --- | --- |
| payload zip | `f9fc2e4b8…` | `package-manifest.json: source_commit` |
| application launcher | `c4fe35503…` | `(Get-Item '…\current\Operon Studio.exe').VersionInfo.ProductVersion` = `6.0.0+c4fe355037e117d4d3b3481db302065afef7ca98` |
| setup host | `ec376da97…` | setup `ProductVersion` = `6.0.0+ec376da97a43a5db44b37ae3cc21ee9623272ba0` |
| final tag | `629cc29d9…` | `git cat-file -p 74886449…` |

## 4. Fault injections re-run today

`docs/coverage/e2e-evidence-2026-12-10.md` does not exist in the repository
(`ls` exit 2), so no prior F1–F6 evidence was used. F1, F2 and F3 below were all
re-run against the release installer; F4–F6 were not run.

| ID | Scenario | Result | Key evidence |
| --- | --- | --- | --- |
| F1 | Kill installer mid-upgrade; rerun | PASS | current stayed 5.12.67; old app ran; rerun installed 6.0 |
| F2a | Migration I/O failure via exclusive file lock | PASS | rc=1; old 5.12.67 usable; unlock+rerun rc=0; marker preserved |
| F2b | Pre-existing corrupt `library/registry.json` | **FAIL** | rc=0; old tree deleted; app backend crashed (P1-1) |
| F3 | Rename profile directory | PASS | profile recreated; all `data/` hashes identical |

### F1 — kill mid-upgrade

Base install: stock 5.12.67 at `D:\guard-2026-12-10\f1-install`, plus a
fixture `library/registry.json` and `library/libraries/guard-demo/marker.txt`.
Start the release setup with `--quiet`, poll the staged
`versions\.install-*` directory, and kill the process tree once staging is well
underway (observed ~156 MB):

```
$p = Start-Process -FilePath 'D:\release-assets\6.0.0\Operon_Setup-6.0.0.exe' `
  -ArgumentList '--quiet','--install-dir','D:\guard-2026-12-10\f1-install','--no-register','--result','D:\guard-2026-12-10\f1-kill-result.json' `
  -PassThru
# poll stage size, then:
taskkill.exe /PID $p.Id /T /F
```

Observed after the kill: `current` still pointed at
`versions/5.12.67-6e4332ff0980`; `operon.cmd --version` still returned 5.12.67;
the locator and receipt were unchanged; `data/library` was still empty. Rerun of
the same setup returned 0 in 24.9 s and installed
`versions/6.0.0-ab554bce7b2b`, migrated the marker and registry into
`data/library`, and left the old 5.12.67 tree in place. This is the intended
rollback/retry behavior.

### F2a — migration I/O failure (exclusive lock)

Fresh stock 5.12.67 at `D:\guard-2026-12-10\f2-install` with the same fixture.
An exclusive handle was held on the source marker while the release setup ran:

```
$fs = [IO.File]::Open('D:\guard-2026-12-10\f2-install\versions\5.12.67-6e4332ff0980\library\libraries\guard-demo\marker.txt','Open','Read','None')
& 'D:\release-assets\6.0.0\Operon_Setup-6.0.0.exe' --quiet --install-dir 'D:\guard-2026-12-10\f2-install' --no-register --result 'D:\guard-2026-12-10\f2-fail.json'
$fs.Dispose()
```

Result JSON: `failed`, exit 1, message
`稳定库迁移失败，旧版本保持完整可用。详情见安装日志。`; log
`…\Setup\20261209T170954-3a8afd27\setup.log` lines 20–21:

```
Stable migration failed: D:\guard-2026-12-10\f2-install\versions\5.12.67-6e4332ff0980\library\libraries\guard-demo\marker.txt -> D:\guard-2026-12-10\f2-install\data\library\libraries\guard-demo\marker.txt (The process cannot access the file '…\marker.txt' because it is being used by another process.)
Stable library migration incomplete; the update must not delete the old version trees.
```

After failure: `current` still 5.12.67; both receipts unchanged; the old
`operon.cmd --version` ran; no `.install-*` staging directory remained. After
releasing the lock and rerunning: rc=0, current 6.0.0-ab554bce7b2b, marker
content `f2-lock-marker` preserved, final `versions/` contains only 6.0.

### F2b — pre-existing corrupt registry (FAIL)

Fresh stock 5.12.67 at `D:\guard-2026-12-10\f2c-install`; overwrite the source
registry with invalid JSON, then upgrade with the release setup:

```
Set-Content -NoNewline 'D:\guard-2026-12-10\f2c-install\versions\5.12.67-6e4332ff0980\library\registry.json' '{ this is not valid json'
& 'D:\release-assets\6.0.0\Operon_Setup-6.0.0.exe' --quiet --install-dir 'D:\guard-2026-12-10\f2c-install' --no-register --result 'D:\guard-2026-12-10\f2c-up.json'
```

Result JSON: `installed`, rc=0. Afterwards `versions/` contained only
`6.0.0-ab554bce7b2b` (the old 5.12.67 tree was deleted);
`data/library/registry.json` was the 25-byte invalid string above. A
`--smoke-test` returned 0, but the backend log
`C:\Users\梦天曦\.operon\profiles\7532835de1914f14bdb9ab797db458ec\logs\desktop-20261210.log`
shows the failure:

```
Backend: warning: could not install the bundled base library: Expecting property name enclosed in double quotes: line 1 column 3 (char 2)
json.decoder.JSONDecodeError: …
System.InvalidOperationException: 工作台服务提前退出。详情见 logs 文件夹。
```

### F3 — rename profile directory

On the healthy 6.0 install at `D:\guard-2026-12-10\f2-install`, create the
profile with `--smoke-test`, snapshot `data/`, rename the profile, run the smoke
test again:

```
& 'D:\guard-2026-12-10\f2-install\current\Operon Studio.exe' --smoke-test
Rename-Item 'C:\Users\梦天曦\.operon\profiles\a21400e994d1485394efc5d238c7f623' '…-renamed'
& 'D:\guard-2026-12-10\f2-install\current\Operon Studio.exe' --smoke-test
```

Observed: second run rc=0, profile recreated at the original path with a fresh
`logs/desktop-20261210.log`; `f3/before-*` vs `f3/after-*` diff gave
`FILES_IDENTICAL` and `HASHES_IDENTICAL`. `data/` hashes before and after:
`installation.json` `e83b4291…`, `.install.lock` `6e340b9c…`, `.migrated-from`
`bd019730…`, `.migration-complete` `bfc15db8…`, `environments.json`
`6b514393…`, marker `81eda9a3…`, registry `f6f1168c…`.

## 5. Docs and claims freshness

| Claim | Location | Finding |
| --- | --- | --- |
| “Operon Studio 5.11.2 · Operator Library 2.1.3” | `README.md:10` | stale; release is 6.0.0 with library 2.6.24 |
| `operon --version  # Operon 5.11.2` | `README.md:84` | stale |
| “declares application **5.11.2** and library **2.1.3**” | `README.md:153` | stale |
| receipt at `%LOCALAPPDATA%\Operon Studio\data\installation.json` | `docs/windows_setup.md:47` | wrong path; the receipt is `<install-root>\data\installation.json`; line 62 states the correct path |
| “The first 6.0 start migrates the old imported library, workspace and environments into `data\` once” | `docs/windows_setup.md:115-117` | wrong mechanism; the installer migrates at `installer/InstallEngine.cs:495` before commit |
| “Updating a 5.x installation is no longer destructive either” | `docs/releases/operon-6.0.0.md:26-28` | true for rollback, but implies 5.x upgrades complete; stock 5.12.67 is refused (P0-2) |
| `--keep-data` keeps data; `--purge-data` deletes it; profiles never removed | `docs/releases/operon-6.0.0.md:33-34`; `docs/windows_setup.md:141-144` | consistent with `installer/Program.cs:22-30`; no stale claim |
| no `CHANGELOG*` | repo root | no changelog to check; see P2-2 |

`README.md:89-90` still describes the workspace as “under the install
directory” and the shared profile as `%USERPROFILE%\.operon`; for 6.0 the
workspace is `<root>\data\workspace` and profiles are
`%USERPROFILE%\.operon\profiles\<installation-id>`. This is imprecise rather
than false, and is folded into the docs finding rather than raised separately.

## 6. Findings

### P0-1 — The release tag does not identify the shipped payload; the tag was rewritten twice during the guard

Evidence:

- At 00:59 the tag was `7b4a5bf…` → `26fb4bc6a`.
- At 01:08 it was `95c8aa95…` → `10543e697`.
- At 01:14 it became `74886449…` → `629cc29d9`.
- The payload manifest declares `source_commit=f9fc2e4b8…` and
  `source_dirty=true`; the application launcher embeds `c4fe35503…`; the setup
  host embeds `ec376da97…`; the release still targets the moving branch `main`.
- The public asset URLs are the draft's `untagged-…` URLs; `/releases/tags/v6.0.0`
  is 404 because the release is a draft.

All three tag objects are annotated tags with the same name and message, and
all still resolve. The assets themselves are unchanged and byte-correct, but
there is no single immutable commit that the artifact, manifest, installer and
tag agree on. This violates the repository rule that published tags and
artifacts are immutable (AGENTS.md) and makes independent reproduction of the
artifact impossible.

Reproduction:

```
cd /home/gavin/Operon
for t in 7b4a5bf79ad923599af5c139cb0c8df07e04835c 95c8aa95d7ab3d13a769d6587b4a938d47cd847a 7488644948a252bbf4c3ffb4dafc3bddfdf6ce2f; do
  git cat-file -p "$t" | sed -n '1,5p'
done
git for-each-ref --format='%(refname) %(objectname) %(*objectname)' refs/tags/v6.0.0
git ls-remote ghssh 'refs/tags/v6.0.0*' 'refs/heads/main' 'refs/heads/release/candidate'
unzip -p /mnt/d/guard-2026-12-10/dl/Operon-Studio-v6.0.0-Windows-x64.zip 'Operon Studio/package-manifest.json' | python3 -c 'import json,sys; d=json.load(sys.stdin); print(d["source_commit"], d["source_dirty"])'
powershell.exe -NoProfile -Command "(Get-Item 'D:\guard-2026-12-10\f2c-install\current\Operon Studio.exe').VersionInfo.ProductVersion"
powershell.exe -NoProfile -Command "(Get-Item 'D:\release-assets\6.0.0\Operon_Setup-6.0.0.exe').VersionInfo.ProductVersion"
```

### P0-2 — Stock 5.12.67 cannot upgrade to 6.0.0

A clean 5.12.67 install has `library/{seed,release.json}` but no
`library/registry.json`. `installer/InstallEngine.cs:1007` only tests for the
file and `:1009` skips the version; when no version had a readable registry,
`:1035-1039` aborts:

```
if (first is null && legacyLibraries > 0)
{
    Log("No legacy library has a readable registry.json; refusing to continue without a stable library.");
    return false;
}
```

Observed with the release installer: rc=1, message
`稳定库迁移失败，旧版本保持完整可用。详情见安装日志。`, log
`20261209T170724-013f5e4d\setup.log` lines 20–21 contain
`Legacy library without registry.json: …\5.12.67-6e4332ff0980\library` and
`No legacy library has a readable registry.json; refusing to continue without a stable library.`
The old install stays usable, but the 6.0 upgrade never happens.

This contradicts `docs/windows_setup.md:113` and
`docs/releases/operon-6.0.0.md:26-28`, both of which describe 5.x upgrades.
5.12.67 is the previous public installer present on this host.

Reproduction:

```
& 'D:\download\Operon-Setup-5.12.67.exe' --quiet --install-dir 'D:\guard-2026-12-10\stock512' --no-register --result 'D:\guard-2026-12-10\stock512.json'
Test-Path 'D:\guard-2026-12-10\stock512\versions\5.12.67-6e4332ff0980\library\registry.json'   # False
& 'D:\release-assets\6.0.0\Operon_Setup-6.0.0.exe' --quiet --install-dir 'D:\guard-2026-12-10\stock512' --no-register --result 'D:\guard-2026-12-10\stock512-up.json'
Get-ChildItem 'C:\Users\梦天曦\AppData\Local\Operon\Setup' -Directory | Sort-Object Name -Descending | Select-Object -First 1 | ForEach-Object { Get-Content (Join-Path $_.FullName 'setup.log') } | Select-String 'Legacy library|refusing'
```

### P1-1 — A corrupt source registry is accepted; the old tree is deleted and the app cannot start

The installer checks only `File.Exists` (`installer/InstallEngine.cs:1007`) and
copies the file (`:1021-1027`); it never parses the JSON. A pre-existing
25-byte invalid registry made the upgrade succeed (rc=0), removed the 5.12.67
tree, and left `data/library/registry.json` corrupt. The application’s
`--smoke-test` still returned 0, but the backend log shows
`JSONDecodeError` and `工作台服务提前退出` (see F2b).

Impact: an already-corrupt source (disk fault, interrupted prior write) turns a
“successful” upgrade into an unrecoverable install with no old tree to fall
back to. The install reports success with no warning.

Reproduction: see F2b commands above; inspect
`D:\guard-2026-12-10\f2c-install\versions` (only 6.0), the 25-byte
`data/library/registry.json`, and the desktop log under the profile recorded in
`f2c-up.json`.

### P1-2 — README still advertises 5.11.2 / library 2.1.3

`README.md:10`, `README.md:84` and `README.md:153` name 5.11.2 and 2.1.3, while
the release is 6.0.0 and the payload library is 2.6.24. The README is the first
install/version surface a user sees.

Reproduction:

```
sed -n '8,12p;82,86p;151,155p' README.md
```

### P1-3 — `docs/windows_setup.md` has two false 6.0 statements

- `docs/windows_setup.md:47` puts the receipt at
  `%LOCALAPPDATA%\Operon Studio\data\installation.json`; the real isolated
  receipt is `<install-root>\data\installation.json` (line 62 says this
  correctly). The default install root is
  `%LOCALAPPDATA%\Programs\Operon Studio`, not `%LOCALAPPDATA%\Operon Studio`.
- `docs/windows_setup.md:115-117` says the first 6.0 start performs the
  migration; `installer/InstallEngine.cs:495` performs it during install,
  before the switch. In F2b the data directory was already corrupt immediately
  after the installer returned, with the app never started.

Reproduction:

```
sed -n '43,48p;60,63p;111,119p' docs/windows_setup.md
nl -ba installer/InstallEngine.cs | sed -n '490,500p'
```

### P2-1 — The payload manifest has no `build` field

The checklist asks for `manifest.json` version 6.0.0 build `ab554bce7b2b`; the
manifest has `version` and `source_commit` but no `build`. The build id is only
the first 12 characters of the zip SHA-256 and the
`versions/6.0.0-ab554bce7b2b` directory name. An auditor must derive it
out-of-band. `scripts/package_release.py:280-286` should write it, or the
checklist should name the derived value.

Reproduction:

```
unzip -p /mnt/d/guard-2026-12-10/dl/Operon-Studio-v6.0.0-Windows-x64.zip 'Operon Studio/package-manifest.json' | python3 -c 'import json,sys; print(sorted(json.load(sys.stdin)))'
```

### P2-2 — No changelog

`ls CHANGELOG*` exits 2; there is no top-level or docs changelog. The release
notes exist, but the checklist’s `CHANGELOG*` item has nothing to compare.
Reproduction: `ls CHANGELOG*`.

## 7. Residual risks and re-release conditions

Not tested / residual:

- Only Windows x64 was exercised, on this host with pre-existing installs; no
  clean VM, no macOS/Linux, no Authenticode/signature check.
- All fault tests used `--no-register`; Start-menu/ARP registration and
  uninstall were not exercised. `--keep-data`/`--purge-data` were inspected in
  code and docs, not run end-to-end.
- F4 (`--force`), F5 (delete registry, restore from base), F6 (disk full /
  concurrent operd) were not run.
- The “corrupt while migration is running” variant was approximated by an
  exclusive-lock I/O failure plus a pre-existing corrupt file; it was not a
  race injected at the exact copy instant.
- `--smoke-test` returns 0 even when the backend crashes, so it is not a
  sufficient health check by itself.
- The tag/release may move again after this report; the evidence window is
  00:59–01:52 +08:00. The final observed tag is `74886449…` → `629cc29d9`.

To flip the verdict to PASS:

1. Freeze `v6.0.0` at one immutable commit, rebuild the payload from a clean
   tree with `source_dirty=false`, make the manifest, launcher, setup host and
   tag all name that commit, set `target_commitish` to the SHA (not `main`), and
   re-upload the assets; then re-run the asset/trailer/manifest checks.
2. Fix `MigrateLibrary` so a stock 5.12.67 tree (no registry) is migrated from
   its seed/release layout, or explicitly document and enforce a minimum
   supported 5.x version. Add a regression test using a stock 5.12.67 install.
3. Validate `library/registry.json` before deleting old trees; on parse failure
   abort before the switch and keep the old tree.
4. Correct README versions, the receipt path and the “first 6.0 start” sentence;
   add the manifest `build` field or update the checklist.
5. Re-run this guard (F1–F6) on the rebuilt assets and record the new hashes.
