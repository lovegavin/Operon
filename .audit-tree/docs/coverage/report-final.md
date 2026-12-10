# Operon Studio 6.0.0 delivery report

Date: 2026-12-10 (Asia/Shanghai). Branch: `release/candidate` at `7170f419e`.
This report records what was delivered for the 6.0.0 line, where the evidence
lives, and what remains outside the release.

## 1. Result

Operon Studio 6.0.0 ships the unified layout from the handover (§5), the
installer/upgrade behaviour required for it, the remote provisioning layout,
the version bump, and the acceptance runs for installation, upgrade, the T118
six-operator graph, and the F1-F6 failure paths.

## 2. Versions and artifacts

| Item | Value |
| --- | --- |
| Application version | 6.0.0 (frontend package, Python, desktop assembly, installer file/message, manifest) |
| Payload | `Operon-Studio-v6.0.0-Windows-x64.zip`, 333,276,170 B, sha256 `ab554bce7b2b57641303f8f10e8e8c8cf0cbfa9d6606115ae052bbf259c3bb8a` |
| Installer | `Operon_Setup-6.0.0.exe`, 405,059,413 B, sha256 `e299150e9e0d3676556649865c61a91b688330426c9b7b4151821379dd2d6fd7` |
| Release | `https://github.com/lovegavin/Operon/releases/tag/v6.0.0` |
| Tag | `v6.0.0` at `7170f419e` (draft release; see §9 for publication) |
| Library | main-v2.6.24, code `d3468ba5d9e106f118e05e9f7a20e19b1eecb1a0` |

`python scripts/check_version_consistency.py --json` passes for the csproj and
manifest at this tag.

## 3. Unified layout (§5)

- Desktop: `%LOCALAPPDATA%\Operon Studio\operon-install.json` is the locator
  (`{schema_version:1, isolated:true, product:"Operon", profile_id, home}`);
  `versions\<ver>-<sha12>\` holds application versions, `current` a junction to
  the active one, and `data\installation.json` the single receipt. Workspace,
  library, environments, logs, jobs and sandboxes live under the stable data
  root, so reinstalling or upgrading replaces the application without touching
  user data.
- Linux: `<stable-root>/managed-v1/code-<digest>` for code, `data/` for state;
  `operon/installation.py` recognises `versions/<ver>` (desktop) and
  `managed-v1/code-<id>` (remote) and maps both to `stable_root()`.
- `environments.root()` is fixed at `<stable-root>/environments`; a one-time
  migration copies the legacy tree and drops `operon-environment.json`.
- Compatibility: a pre-6.0 `installation.json` at the application root is read
  once, migrated, and removed after the new receipt is committed.

## 4. Installer behaviour

Install and upgrade keep the old version tree until the new application is
committed, then remove superseded versions. A failure before commit restores
the locator, receipt, shortcuts, registry and `current` junction, leaves the
previous version runnable, and keeps migrated data in place. Uninstall keeps
the stable data root by default (`--keep-data`); `--purge-data` is explicit.
The canonical commands are `operon/installer/InstallEngine.cs`
(`Install`, `Uninstall`, `PrepareReplacement`, `RestoreReceipt`,
`RemoveVersionTrees`) and `installer/InstallUpgrade.cs` (legacy migration and
pool checks).

Fixes made during acceptance: uninstall/upgrade crash when a 6.0 version marker
had no `profile_id`; receipt-less 5.x trees destroyed before commit; upgrade
resume after a kill at promote; incomplete-sync jobs blocking upgrades forever.

## 5. Remote layout

`operon/remote/provision.py` and `install_linux.py` install into
`<root>/managed-v1` with `code-<digest>` and `data/`; upgrades switch `current`
and retire only `code-*`, never `data`. Sessions, library snapshots, job
workspaces and environments live under `data/`. The remote API exposes
install/upgrade, connect, environment install/prepare/check, library summary and
operator/tool listings.

## 6. Tests

- `dotnet run --project tests/native_setup` - 106 checks pass.
- Python: `python -m pytest -q` - 1046 passed, 2 skipped (the workspace jobs test
  and one optional integration test).
- New coverage: `tests/test_installation_layouts.py`,
  `tests/test_stable_roots.py`, `tests/test_remote_environments.py`,
  `tests/native_setup/UpgradeTests.cs` (markerless receipt, resume after kill,
  pool-blocked upgrade).

## 7. Acceptance evidence

| Item | Result |
| --- | --- |
| Fresh install (installer) | pass; layout, locator, receipt, launcher, first start |
| Upgrade 5.13.5 -> 6.0.0 | pass; data migrated, old tree removed after commit |
| Upgrade D:\Operon Studio | pass; workspace (178 entries) and environments preserved |
| T118 six-operator graph via MCP | pass: job `req-c074d529e470f9837f984e7d`, 6/6 steps |
| Graph reuse | same `workflow_id` + `expected_version` runs a second capsule; same `request_id` replays without a new run |
| Remote licai-srv | installed and connected; library/build identity matches the desktop payload |
| F1 kill at migrate | pass: `.migration-pending`, resume completes, no data loss |
| F2 kill at extract | pass: stale stage separate from `versions/`, resume re-extracts |
| F3/F3b kill just after junction | pass: old version tree kept, resume completes |
| F4 truncated payload | pass: exit 1, active version unchanged, state intact |
| F5 live in-process pool task | pass: upgrade refused before any change |
| F6 post-migration failure | pass: rollback restores old tree, data kept |

Evidence: `D:\operon-evidence\6.0.0\` (see `EVIDENCE.md`); the T118 graph is
`D:\Operon Studio\Operon\data\workspace\T118-6X18-INTERFACE\graphs\t118_survey.graph.json`.

## 8. Environment and resource matrix

Local installation, 20 declared environments: 10 ready (antifold, boltz, core,
esm2, esm3, esmfold, ligandmpnn, openfold, proteinmpnn, rfdiffusion), 1
incomplete (openmm81), 9 platform-limited (alphafold2, antismash, colabfold,
dssp, genomics, hic, hmmer, rna, vina310 declare linux/darwin only). Resources:
esmfold and proteinmpnn ready, vina310 unsupported, the remaining set needs
multi-GB downloads (alphafold2 220 GB, colabfold MSA 220 GB).

The installer no longer ships the seed environments: they are prepared on the
target machine through the environment API, which keeps the payload at 318 MiB
instead of ~1.3 GiB.

Remote licai-srv: installation and connection pass; environment and library
preparation is the next acceptance step for that host.

## 9. Guards

- API guard: see `docs/coverage/guard-api-2026-12-10.md`.
- Release guard: see `docs/coverage/guard-release-2026-12-10.md`.
- Adversarial review: see `docs/coverage/guard-adversarial-2026-12-10.md`.

A release is published only when both guards return PASS and the adversarial
review has no unresolved P0/P1.

## 10. Known limits

- The remote host is reachable through `ssh srv`; WSL direct routes are not.
- Multi-GB resources are prepared on demand, not bundled.
- The sandbox capsule design is written
  (`docs/design/sandbox-capsule.md`) but its implementation starts after 6.0.0;
  the contract for how an executor receives an environment is part of it.