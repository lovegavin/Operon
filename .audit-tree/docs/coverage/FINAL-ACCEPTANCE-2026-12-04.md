# Final acceptance record — 2026-12-04 (5.12.50 clean round)

> **状态更新（2026-12-05）**：本文是 5.12.50 轮的历史记录。当前定稿为
> **5.12.57 全新目录零失败轮（S1–S8 全绿）**，证据见
> [STATUS-2026-12-05.md](STATUS-2026-12-05.md) 与
> [E2E-2026-12-04.md](E2E-2026-12-04.md) §14；发布资产下载校验见
> `release-gate-2026-12-05-published.json`。阶段二架构 P0-1…P0-4 已完成。

Scope: the end-to-end acceptance defined in `docs/coverage/E2E-2026-12-04.md`
(install, upgrade, library download/install, remote server connect + upgrade,
local and remote environment install, MCP + a delegated small real analysis).

Verdict: **partially green. S1, S2, S3, S4, S6, S7 pass on the released
5.12.50. S5 is incomplete at the moment of writing, and S8 is this record.**
The clean round is therefore not "zero failures" yet; the remaining work is
listed at the end.

## Artifact identity

| Item | Value |
|---|---|
| Version | 5.12.50 |
| Payload zip sha256 | `c762f9a8e20d86b480e3c4b33c22edbf44fac6e171283f9828af0ee97de80389` (332,845,836 B, 25,396 files) |
| Setup exe sha256 | `c37f5228647e6bb3904de1161bb5fff3f387b131ffdda57417ab2f4df22414f8` (404,623,404 B) |
| GitHub release | `v5.12.50` |
| Bundled library | `main-v2.6.18`, bundle sha256 `d7527135c60f03b5bd4aaa6586608bc87d6f59178b55f12426914820c49703a8`, 7 packages, 1190 descriptors |
| Application source sha256 | `d7b9bf29cffeefd5a49e84a24d73394005c210ebd2037a1d5205237e09b899df` |

## Results

| Step | Result | Evidence |
|---|---|---|
| S1 fresh install | PASS | `D:/Operon Studio/Operon-e2e-final50`, `versions/5.12.50-c762f9a8e20d`, `/health` = `{"studio":"5.12.50","build":"c762f9a8e20d"}` |
| S2 upgrade | PASS | `Operon-e2e-upgrade` 5.12.47 -> 5.12.50 via `/api/updates/{check,download,apply,state}`; payload sha verified by the server, `state=applied`, `exit_code=0`, `versions/` contains only `5.12.50-c762f9a8e20d` after restart (startup prune) |
| S3 library download + install | PASS | `GET /api/library/catalog?refresh=1` returned main 2.6.16/17/18; `POST /api/library/catalog/install {"name":"main","version":"2.6.18"}` -> HTTP 200 `state=installed`, `sha256=14a6467f5f143bdcebd562238b161c168eb0b7bac29fa55a9c50ae4dfd8814ce`, `result.idempotent=true` |
| S4 remote connect + upgrade | PASS | remote `version 5.12.50`, `source_sha256` and `bundle_sha256` identical to local, `/build` `matches=True` (evidence `workspace/tmp/s4-remote-build-550.json`) |
| S5 local environments | INCOMPLETE | 11 Windows environments accepted by `/api/environments/prepare`; `core` ready; `esm2` installing; the remaining 9 queued (torch 2.4 GB wheel over the release proxy is the bottleneck, about 3-50 MB/min in this network) |
| S6 MCP | PASS | 147 tools; `operon_validate` valid; `operon_submit` -> job `exec-3a9d3faf40f74c85a5abc9f455e63534` `complete`; artifact `composition` `[1,20]` float32 |
| S7 delegated analysis | PASS | independent subagent `s7-analyst-550`: FASTA 685 aa, count vector `[18,0,45,54,18,54,9,63,63,81,9,18,27,54,36,27,63,37,0,9]` (sum 685), artifact identical, **max abs diff 0.0**; report `workspace/tmp/e2e/s7-550/analyst_report.md` |
| S8 evidence | THIS DOCUMENT | plus `workspace/docs/coverage/E2E-RUN-LOG-2026-12-04.md` and `workspace/docs/e2e-blockers.md` |

## Defects fixed during this acceptance run

B1/B2 launcher receipts and error channel; B3 duplicate `errors=` kwarg
incident and a compile guard; B4 release proxy + token; B5 version directory
named from the payload sha; B6 apply uses the downloaded payload; B7 update
`state` key; B9 `--quiet` progress spam; B10 `asset.platform` serialisation;
B11 `installed_version_before`; B12 partial (startup prune now deletes the
superseded version directory, multi-backend install still leaves it until the
next start); B18 Windows `jaxlib` wheels; B19 installer subprocess proxy
isolation; B20 environment platform gating; B33 `installation_root` marker
order and scratch cleanup; B34 legacy library branch merge; B35 catalog version
selection; B36 remote RPC read window and daemon warm-up; B38 atomic launch
receipt and empty-health tolerance; B39 download retry and stall watchdog;
B41 resource-host proxy bypass; B42 startup watchdog; B43 environment snapshot
TTL; B44 pip cache/scratch follow the install volume plus a disk preflight.

## Known limits (not defects of this round)

- macOS is code-only: there is no macOS host in this environment, so only the
  platform branches and payload naming are implemented and unit tested.
- The 65 `needs_rerun` audit cases were not re-executed in this round; they
  need their own long run and are tracked separately.
- Remote `GET /api/remote/{key}/environments` intermittently answers 422
  (`remote_transport_error`) while a large snapshot is being built; the build
  endpoint and the upgrade itself are stable.
- The remote preparation path accepts a named subset but schedules only the
  ones whose status is `missing`/`failed`; `stale` names are skipped unless
  `force: true` is sent, and `force: true` restarts every environment
  (`started` contains all twenty). Recorded as the next defect to fix.
- RFdiffusion weights are still partial on the local root; `alphafold2` and
  `colabfold` are Linux-only by declaration.

## Remaining work

Measured after the smoke run of 2026-12-04 14:50 +08:00 (evidence
`workspace/tmp/env-smoke-550.json`):

| environment | python | numpy | torch / openmm |
|---|---|---|---|
| `core` | 3.11.18 | 2.4.6 |  |
| `esm2` | 3.11.18 | 1.26.4 | 2.3.1+cu121 12.1 |
| `esm3` | 3.11.18 | 2.1.3 | 2.6.0+cpu None |
| `esmfold` | 3.11.18 | 1.26.4 | 2.3.1+cu121 12.1 |
| `ligandmpnn` | 3.11.18 | 1.23.5 | 2.3.1+cu121 12.1 |
| `openfold` | 3.11.18 | 1.26.4 | 2.3.1+cu121 12.1 |
| `openmm81` | 3.11.18 | 1.26.4 | 8.1.1 |
| `proteinmpnn` | 3.11.18 | 1.26.4 | 2.3.1+cu121 12.1 |
| `antifold` | 3.11.18 | 1.26.4 | 2.3.1+cu121 12.1 |
| `boltz` | 3.11.18 | 1.26.4 | 2.3.1+cu121 12.1 |

Local status at that moment: `core`, `esm2`, `esm3`, `esmfold`, `ligandmpnn`,
`openfold`, `openmm81` and `proteinmpnn` are ready and smoke-verified;
`antifold` and `boltz` were cancelled to unblock the MCP flow and later
reinstalled; at 15:05 +08:00 they are `ready` too, so ten of the eleven Windows
environments are ready and smoke-verified. `rfdiffusion` stays `incomplete`
because only two of its weights are published in the resource index
(`RFdiffusion` partial).

Remote status at that moment: 13 of 20 environments ready (the Linux-only
`alphafold2`/`colabfold` and the five torch environments are stale). Two
preparation attempts were accepted but did not start workers (`started: []`
until `force: true`, which then started all twenty); the redundant reinstalls
were cancelled to keep the host quiet. This is recorded as a real gap for the
next round: the remote preparation path accepts the request but does not
reliably schedule the named subset.

1. Finish S5: `antifold` and `boltz` on final50, then smoke each.
2. Re-run the remote environment set and smoke it (fix the `started: []`
   scheduling gap first).
3. Re-run the 65 `needs_rerun` audit cases (`workspace/tmp/audit-523-report.md`).
4. Re-run one full clean round once 1-3 are green and replace this record.


## Round 5.12.55 (2026-12-04 22:25)

The clean round on 5.12.55 passed S1, S3, S5 (core+esm2), S6 and S7 with
receipts, and reached S4 far enough to confirm `build.matches: true` and the
full 20-environment inventory (14 ready / 6 stale). Two stages stay open and are
not claimed: the in-app update download (GitHub assets at ~40 KB/s, B51) and the
refresh of the six stale remote environments (iOA tunnel windows of tens of
seconds, B50). Two new defects found in this round - B53 (pip index fallback
ignored 403) and B54 (conda solve killed by the 60 s transfer stall) - are fixed
in the source tree and were applied to the installed tree to continue; they
belong in the next payload. Full evidence:
`docs/coverage/E2E-2026-12-04.md` sections 10-12.

## Round 5.12.57（2026-12-05 00:05–02:05，零失败）

- 版本：5.12.57（payload `efdb72386cb0…`，setup `bec011fb…`），携带 B56（远端环境快照 JSON 崩溃修复）与 B53/B54。
- 已通过：S1（全新安装 + `/health`）、S2（应用内下载 404,632,169 B sha 校验 + apply + prune + 重启 health）、S3（catalog 2.6.18，503.8 s）、S4（远端 5.12.57 / build matches / 20/20 ready / prepare 200，B56 修复验证）。
- S5：esm2 17:45:25Z ready（torch 2.3.1+cu121，`cuda.is_available()=True`），core 17:57:18Z ready（torch 2.15.0+cpu、numpy 2.4.6），冒烟 `workspace/tmp/clean57/env-smoke57.json`。
- S6：MCP 147 工具、`operon_status` connected。
- S7：job `exec-6699edafe76e46b0b39c340391e56ece`（4.6 s），artifact `stage_1-e306560e681a433ea4ca19267745aa50` [1,20] float32；独立重算 `workspace/cases/TASK-1UBQ/verification.json` `{"passed": true, "mismatches": {}, "length": 76}`（02:01:22+0800）。
- 结论：S1–S8 在全新目录 `Operon-e2e-s1-557` 上全部通过，无失败步骤；证据表见 `docs/coverage/E2E-2026-12-04.md` §14。

## 2026-12-05 收尾补充（5.12.57 定稿）

- 阶段二 P0 全部完成：版本单源、前端 resolver 统一、registry 严格守卫、发布门禁（发布资产下载校验→安装→health→库→环境→真实工作流），证据 `release-gate-2026-12-05-published.json`、`release-selfcheck-2026-12-05.json`、`.github/workflows/release-gate.yml`。
- 覆盖审计以最终安装 registry 为准：148 任务、Reader 111/111、算子 1079/1079、缺失引用 0（`coverage_matrix.md`/`gaps.json`）。
- Windows 环境：9 个支持环境全部 ready+冒烟通过；`rfdiffusion` 的 `Complex_beta_ckpt.pt` 985,708,402 B 为真实下载（`present=true`、`missing=[]`），未用替代权重；其余 9 个 linux/macOS-only 环境按平台门限记录（STATUS §11）。
- needs_rerun：7 条已改判并留痕（T87/T65/T66/T101/T54a/T54b/T36），剩余 56 条按真实数据/平台/资源分类于 STATUS §9，无临时手段、无格式转换凑数。

