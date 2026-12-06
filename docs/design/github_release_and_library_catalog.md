# GitHub release updates and the operator-library catalog

Status: design for review. No runtime behaviour changes are described here that
have already been applied.

## 1. Scope

Two user-facing capabilities, both served by the application backend:

1. **Update check** - the running application asks GitHub for the newest
   release of `lovegavin/Operon`, compares it with the installed version,
   offers a verified download, and applies it through the existing installer.
2. **Library catalog** - the application searches published operator-library
   releases by name, annotation and keyword, and installs one with a single
   action, including its declared environments.

Both features consume *published* release metadata. The publishing side must
therefore start carrying machine-readable annotations (section 3.1); today it
carries only bundles, wheels and a `SHA256SUMS.txt`
(`.github/workflows/library-release.yml:104-111`).

Non-goals for this phase: delta updates, multi-channel beta rings, third-party
repositories (only `lovegavin/Operon`), and anonymous telemetry.

## 2. Current state (verified)

- **No update check exists.** `operon/desktop_upgrade.py` only migrates a
  profile protocol; nothing queries GitHub for a newer application.
- The **installer is already the upgrade primitive**:
  `installer/InstallEngine.cs:347` prepares replacement, `:367-386` stages
  `versions/.install-<guid>` then renames to `versions/<version>-<guid12>`,
  `:491` switches the `current` junction, and `:638-648` prunes old versions.
  `--force` terminates the running version and preserves `workspace/`
  (`installer/Program.cs` help text). An update is therefore "download the new
  Setup, run it with `--quiet --install-dir <actual> --force --result <json>`".
- **A GitHub release client pattern already exists** in
  `scripts/install_server.py:17` (`REPOSITORY =
  "https://api.github.com/repos/lovegavin/Operon"`), `:71-108`: it resolves
  `/releases/latest` or `/releases/tags/v<version>`, requires exactly one
  matching wheel asset, **requires a `sha256:` digest from the release API**,
  and rejects download URLs outside
  `https://github.com/lovegavin/Operon/releases/download/`. The application
  client should follow the same rules.
- **Library installation already accepts a validated archive**:
  `src/web/library_api.py:84` (`POST /api/libraries/install`, upload) calls
  `operon/library_install.py:852 install_library(manager, path, ...)`, which
  validates `library.json` (`_validate_library`), checks
  `minimum_application` against the running version (`_compare_application`,
  `operon/library_install.py:161`) and verifies per-package wheel digests.
  Nothing in that path accepts a URL, and there is no catalog or search.
- **No machine-readable library index is published.** `library.json` inside a
  bundle carries identity only (`format`, `bundle_format`, `library_version`,
  `operator_protocol`, `minimum_application`, `packages[]`); display text,
  keywords, license and platform support are absent, so searching published
  libraries is impossible without inventing metadata.

## 3. Design

### 3.1 Release annotations (publish side, prerequisite)

Two artefacts:

**a. Library annotations in the repository.** A single
`library/annotations.json` describes the library as a product, not as code:

```json
{
  "format": "operon-library-annotations/1",
  "name": "main",
  "display_name": "Operon Builtin",
  "summary": "Structure, sequence, MSA, docking and analysis operators.",
  "description": "library/README.md", 
  "tags": ["structure", "sequence", "msa", "docking"],
  "categories": ["protein", "genomics"],
  "author": "Operon",
  "license": "Proprietary",
  "homepage": "https://github.com/lovegavin/Operon",
  "platforms": ["windows", "linux", "darwin"],
  "channels": ["stable"]
}
```

`description` is a path to Markdown inside the repository, so the index carries
rendered text without duplicating prose.

The annotations live **only** in the index. They are deliberately not copied
into the `library.json` inside a bundle: both the builder
(`operon_library_builder/manifest.py::verify_entries`) and every installed
application (`operon/library_install.py::_validate_library`) validate that
document against an exact key set, so an extra key would make older
installations reject a newly published library. A bundle therefore keeps
describing its code (versions, packages, counts) while the index describes the
product (name, summary, tags, license); the application caches the index.

**b. Aggregated index.** `.github/workflows/library-release.yml` gains a job
that, once every bundle of a release is uploaded, emits `library-index.json`:

```json
{
  "format": "operon-library-index/1",
  "generated_at": "2026-12-04T02:00:00Z",
  "repository": "lovegavin/Operon",
  "libraries": [{
    "name": "main",
    "channel": "stable",
    "release_tag": "library-v2.6.15",
    "library_version": "2.6.15",
    "minimum_application": "5.11.4",
    "operator_count": 1079,
    "reader_count": 111,
    "environment_count": 20,
    "packages": [{"name": "operon-core", "version": "2.6.15"}],
    "annotations": {
      "format": "operon-library-annotations/1",
      "name": "main",
      "display_name": "Operon Builtin Library",
      "summary": "...",
      "tags": ["protein", "structure", "sequence"],
      "categories": ["structure-prediction", "structure-analysis"],
      "author": "Haojian Li",
      "license": "Apache-2.0",
      "homepage": "https://github.com/lovegavin/Operon",
      "platforms": ["windows", "linux", "darwin"],
      "channels": ["stable"]
    },
    "description_path": "library/README.md",
    "description_markdown": "# Operon builtin library",
    "assets": [{
      "platform": "windows",
      "name": "Operon-Library-v2.6.15-Windows.operon-library.zip",
      "url": "https://github.com/lovegavin/Operon/releases/download/library-v2.6.15/Operon-Library-v2.6.15-Windows.operon-library.zip",
      "sha256": "...",
      "size_bytes": 7344333
    }]
  }]
}
```

The index is published twice, on purpose:

- as a **rolling asset** on the `library-index` release (single stable URL the
  application fetches, replaced on each publish), and
- as a **per-release asset** on the versioned library release, so the index for
  a past release stays publishable and auditable.

`scripts/verify_library_index.py` validates the schema in CI and fails the
publish when required fields are missing, when a digest does not match the
uploaded asset, or when `minimum_application` is below the release's declared
minimum. Annotations are *required* for publishing and *optional* for
consuming: a missing index yields an empty catalog with a stated reason, never
an error dialog.

### 3.2 GitHub client (`operon/github_release.py`, new)

Protocol-level module, no FastAPI and no UI knowledge:

- configuration: `OPERON_GITHUB_REPO` (default `lovegavin/Operon`),
  `OPERON_GITHUB_API` (default `https://api.github.com`, allows a mirror or a
  test server), optional `OPERON_GITHUB_TOKEN` only for rate limits, and
  `OPERON_NETWORK_TIMEOUT` (default 20s);
- `fetch_json(url, *, etag=None)` with `If-None-Match`, bounded response size
  (8 MiB), `User-Agent: Operon/<version>`, retry on 5xx/429 with backoff, and a
  redirect policy that only follows the API host, `github.com` and
  `objects.githubusercontent.com`;
- `releases(channel='stable')`: one `GET /releases?per_page=30`, discard drafts,
  discard prereleases for `stable`, sort by `Version(tag_name.removeprefix('v'))`;
- `asset(release, kind, platform, arch)`: exact-name matching over an explicit
  table (`setup`, `portable`, `server`, `library`), never "first asset";
- `digest(asset)`: the release API's `sha256:` value is authoritative; when
  absent, the client may fall back to the release's `SHA256SUMS.txt` asset and
  must reject the download if neither matches;
- `download(asset, destination, *, expected_digest, progress=None)`: stream to
  `<destination>.part`, resume with `Range` when the server supports it,
  verify the digest before the atomic rename, delete the partial file on
  mismatch or cancellation, and never write inside an installed version
  directory.

### 3.3 Update service (`operon/updates.py`, new)

- `check()` returns current version/build/install root/channel, the latest
  release (version, `published_at`, notes), the matched asset for this
  platform, and a verdict: `up_to_date | update_available | unsupported_platform
  | no_release | offline`.
- Version comparison uses `packaging.version.Version` on release tags; build
  ids are display-only and never decide an update (see
  `docs/design/release_and_deployment.md`).
- `prepare(asset)` downloads to `<workspace>/tmp/updates/<version>/`, verifies
  the digest, and returns a staged record; a cached file whose digest still
  matches is reused.
- `apply(staged)` has strict preconditions: engine idle, no running job, the
  install root writable and owned by `Operon.Studio.Install.v1`
  (`installation.json`). It then spawns **detached**:

  ```
  Operon_Setup_<version>.exe --quiet --install-dir <root> --force --result <json>
  ```

  and exits the application after the child reports it started; the installer
  terminates the running version, installs atomically, keeps the previous
  version under `versions/`, and relaunches the app. The application reads the
  result JSON on the next start and surfaces success or failure; a failed
  install leaves `current` untouched by construction (`InstallEngine` stages
  before switching).
- Linux/macOS server installs reuse `scripts/install_server.py --version
  <tag>` semantics (`versions/`, receipt, launcher) instead of the Windows
  Setup; the service selects the apply strategy from the install receipt.

### 3.4 HTTP surface and UI

`src/web/update_api.py` (mounted like `library_api`):

| Route | Purpose |
| --- | --- |
| `GET /api/updates/check?refresh=0` | verdict + release notes + asset size/digest |
| `POST /api/updates/download` | start a staged download, returns an operation id |
| `GET /api/updates/state` | download progress + staged record |
| `POST /api/updates/apply` | preconditions re-checked, then spawn installer |

`src/web/library_api.py` gains:

| Route | Purpose |
| --- | --- |
| `GET /api/library/catalog?q=&limit=50&compatible=1` | search the cached index |
| `GET /api/library/catalog/{name}` | annotations, changelog, asset record |
| `POST /api/library/catalog/install` | `{name, version?}`; downloads and then runs the same job as an uploaded bundle |

Search ranks exact name, then name prefix, then tag/category, then
summary/description token matches, and breaks ties by version. Rows carry
`installed_version` and `compatible` (`minimum_application <= running
version`). Incompatible rows stay visible with an explicit "requires newer
application" state, matching `_compare_application`'s message.

UI: an update indicator in the title bar plus an `About` dialog
(`frontend/src/UpdatePanel.tsx`), and a "Browse catalog" tab in
`frontend/src/AddOperators.tsx` with a search field, result rows and an install
button that reuses the existing library-install progress component. Nothing in
the UI blocks on the network: the panel renders cached data and shows an
explicit offline state.

### 3.5 Isolation and safety rules

- Downloads go to `<workspace>/tmp/updates/`; installation happens only through
  the installer, which stages under `versions/.install-*` and switches
  `current` atomically. No code writes into an installed version directory.
- Only HTTPS, only the release asset host, digest mandatory on both paths.
- The index never carries executable data: asset URLs must resolve under
  `https://github.com/<repo>/releases/download/`, archive extraction keeps the
  existing zip-slip and digest checks in `operon/library_install.py:91-145`.
- Catalog install runs the same validation as a local upload, so an index
  cannot introduce install paths that a file install would reject.
- Feature flags: `OPERON_UPDATES=off` and `OPERON_CATALOG=off` restore exactly
  today's behaviour; both features default to on only after the test matrix in
  section 4 is green.

## 4. Test matrix

Unit:

- `tests/test_github_release_client.py` - prerelease/draft filtering, version
  ordering, asset-name matching across platforms, digest requirements, redirect
  and host whitelist, response size cap, ETag 304, rate-limit handling.
- `tests/test_update_service.py` - verdicts, cached-download reuse, tampered
  digest rejection, preconditions (busy engine, foreign install root, read-only
  root), staged record lifecycle.
- `tests/test_update_apply_contract.py` - a stub installer executable records
  argv; verifies `--quiet --install-dir <root> --force --result <json>`, that
  the application does not block, that a failure result keeps the old
  `current`, and that a partial write leaves no `versions/.install-*` behind.
- `tests/test_library_index_schema.py` - index validation, missing annotations,
  digest mismatch, `minimum_application` floor.
- `tests/test_library_catalog_search.py` - ranking order, filters, version
  tie-breaks, incompatible rows.
- `tests/test_library_catalog_install.py` - index row to download to install
  job, digest enforcement, idempotent re-install of the same version.

API (a real HTTP server on a loopback port):

- `tests/test_update_api.py`, `tests/test_library_catalog_api.py` - fake GitHub
  served from a temp directory: check/download/state/apply, catalog search and
  install, offline and 503 paths, no partial files after cancellation.

Isolated end-to-end (the part the user asked to be thorough about):

- `tests/test_isolation_update_root.py` - a temporary install root created by a
  fixture; update check and download must touch nothing outside it; apply with
  a stub installer moves `current` and leaves the previous version intact.
- `tests/test_isolation_catalog_install_env.py` - install a small real library
  bundle built in `tmp_path`, let `ensure_environments` create its environment
  under the temp root, run one operator through `operon/isolated_worker.py`, and
  assert the operator executes in that environment's interpreter and that no
  file outside the root changed.
- `tests/test_isolation_offline_degraded.py` - with the network unavailable,
  both panels return cached data or an explicit offline state and never raise.

Frontend: `frontend/src/UpdatePanel.test.tsx`,
`frontend/src/LibraryCatalog.test.tsx` (search, install progress, incompatible
row, offline banner).

## 5. Rollout order

1. Publish-side annotations and index plus `verify_library_index.py` (no
   runtime change; cannot break installs).
2. Read-only update check (`GET /api/updates/check`, CLI `operon update check`).
3. Staged download and apply, behind `OPERON_UPDATES=off` default until the
   stub-installer tests pass on Windows.
4. Catalog browse/search, then one-click install.
5. UI panels and the release notes rendering.

## 6. Acceptance criteria

- `operon update check` reports the newest published release and, offline,
  either a cached answer or an explicit `offline` verdict - never a traceback.
- A tampered or truncated download is rejected before installation, and no
  partial file survives.
- With a stub installer, a failed update leaves the previous `current`
  junction and the previous version directory untouched.
- Catalog search works offline from the cached index, and installing from the
  catalog produces the same library state as installing the same bundle from a
  file.
- An isolated end-to-end test proves that catalog install and environment
  preparation stay inside a temporary root and that the installed operator runs
  in its own environment.
- `pytest tests/test_*.py` and `npm test` are green with both features enabled.
