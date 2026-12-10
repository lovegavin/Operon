# Release, update and deployment architecture

Status: proposal (2026-12-03). Scope: installation layout, version identity,
upgrade transactions, server lifecycle, library distribution and the registry
artifacts. This page records why the current design feels awkward and what a
standard-compliant replacement looks like; it does not change behaviour by
itself.

## 1. Observed symptoms (all reproduced during the 5.12.25 acceptance round)

| Symptom | Root cause | Evidence |
|---|---|---|
| Local 5.12.25 refuses to connect to a 5.12.24 remote (`stale_build`) although the HTTP API is unchanged | identity is build-id equality, not protocol compatibility | remote-523 report, `/api/remote/{id}/connect` |
| Every version carries a full copy of runtime and library (5.12.22 / .24 / .25 side by side) | content is duplicated per immutable version directory | `versions/<version>-<build>/runtime`, `.../library` |
| Installed layout (`frontend/index.html`) differs from the development default (`frontend/dist/index.html`) | two implicit layouts, no canonical build output | FIX-082 |
| Editing a source file breaks readers with `ValueError: Implementation code hash mismatch` deep in `lazy.probe` | generated manifest checked in, verified but never rebuilt automatically | `operon_sdk/declarations.py:235` |
| Registry rebuild blocked by a runtime lock inside the source tree and by an unrelated route validation error | runtime state stored under `library/seed/`; build aborts all output on any error | `.registry-maintenance.lock`, `operon/registry.py::maintain` |
| First start after install blocks for ~10 minutes installing dependencies, with no progress surfaced | server bootstrap performs package installation inline | verify-backend-525.log |
| Two backends (49609, 49612) run from different versions at once, no supervisor, no health gate | process lifecycle is delegated to ad-hoc launchers | `_serve_verify_525.py` |

## 2. Target standards

- **Single version source.** One machine-readable version (`pyproject.toml`)
  plus build metadata injected at build time (git commit, build time, channel);
  derived artifacts never hard-code a version string.
- **Immutable, content-addressed components.** `runtime/<python-hash>`,
  `library/<revision>` and `app/<version>` are separate immutable trees.
  An installation is a small manifest pointing at them, so an upgrade never
  copies 600 MB of interpreter and N releases can share one runtime.
- **Transactional install/update.** staging directory -> artifact digest
  verification -> atomic pointer switch (`current`) -> old tree kept for
  rollback. A failed step leaves the previous installation untouched.
- **Compatibility by contract.** The client/server handshake exchanges protocol
  version and capability bits, and the connection is accepted when the contract
  matches, not when build ids are equal. Build id is reported for diagnosis.
- **Supervised service.** The backend runs as a service unit (Windows service /
  systemd) with health-gated start, bounded startup work (no package installs
  on the request path), structured logs, explicit port ownership and clean
  shutdown.
- **Generated artifacts are outputs, not inputs.** The registry/manifest is
  produced by the build and shipped inside the artifact; in a source checkout a
  stale manifest triggers an automatic rebuild or a single actionable error,
  and the maintenance lock lives in the writable state directory.
- **Explicit, reversible data migration.** Every on-disk schema change carries a
  version and a forward-only migration that runs inside the transaction; user
  data lives outside the installation tree.

## 3. Work plan

P0 (correctness and release integrity)
1. Single version source + build metadata injection; remove per-file version
   edits from release scripts.
2. Canonical frontend layout produced by the build; one resolver used by app,
   headless and installer (extends FIX-082).
3. Registry generation as a build step; dev-mode auto-rebuild with a clear
   diagnostic instead of a deep hash error; move the maintenance lock out of
   the source tree and make a single route error non-fatal for the rest of the
   manifest.
4. Release gate: build -> install into a clean VM -> smoke (start, health,
   connect, one workflow) -> artifact digests recorded.

### Status (2026-12-05)

- P0-1: done for Python. `operon.__version__` reads `pyproject.toml` in a source
  checkout and falls back to `importlib.metadata` in an installed build;
  `scripts/check_version_consistency.py` keeps `pyproject.toml` and
  `frontend/package.json` aligned. The frontend keeps its `package.json`
  import: injecting the version through Vite did not survive this repository's
  Windows/WSL toolchain, so the build-time check is the supported mechanism.
- P0-2: done. `src/web/profile.py::resolve_frontend` is the single resolver
  used by the desktop shim, the pool service and the settings factory;
  packaging copies `frontend/dist` to the canonical installed `frontend/`
  directory. `tests/test_frontend_resolver_usage.py` guards both layouts.
- P0-3: mostly done. `operon/registry.py` keeps the maintenance lock in the
  writable state directory, a single invalid route no longer aborts the rest of
  the manifest (`route_errors`), and `stale_indexes()` reports generated files
  whose content differs from the sources. With `OPERON_REGISTRY_STRICT=1` the
  desktop shim refuses to start on stale indexes and prints the exact files plus
  the `python -m operon.registry build` remedy. Automatic rebuild in dev mode
  remains opt-in via `OPERON_REGISTRY_AUTOBUILD=1` rather than implicit.
- P0-4: done for the install/health/workflow path. `scripts/release_gate.py`
  verifies digests, installs into a clean directory, starts the server, checks
  `/health`, prepares the `core` environment, runs one real workflow and writes
  a JSON receipt (`docs/coverage/release-gate-2026-12-05.json`,
  `passed: true`, job `20261204T215047-55887fef`). With `--tag` the gate first
  downloads the published assets via `scripts/verify_published_assets.py
  --download` and installs exactly those bytes; the SHA256SUMS.txt round trip
  matches. The published-asset variant downloads all three assets and matches
  their digests (report `docs/coverage/release-gate-2026-12-05-published.json`).
  Remaining: wiring the gate into the publish scripts and requiring it in CI
  before a release is announced.

P1 (deployment and update)
5. Content-addressed runtime/library trees + atomic pointer switch + rollback.
6. Protocol/capability negotiation replacing build-id equality; remote upgrade
   becomes an in-place transactional update.
7. Service supervision with health-gated start, structured logs, and startup
   work that is bounded and reported.

P2 (distribution and operations)
8. Library sync becomes additive by default with an explicit prune command and
   a conflict report (fixes the remote_service race).
9. Signed artifacts + reproducible builds; checksum manifest published with the
   release.

## 4. Acceptance criteria

- A 5.12.x client connects to any remote in the supported protocol range.
- Upgrading an installation reuses the runtime and library trees (no full
  copy) and completes or rolls back atomically.
- Starting the backend after an upgrade is bounded in time and reports
  progress; the process is managed by the service unit.
- A stale registry in a source checkout is reported as one actionable message
  and can be rebuilt without an operator hunting for a lock file.
- The release gate runs unattended and records digests for every artifact.
