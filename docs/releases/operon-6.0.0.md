# Operon Studio 6.0.0

A layout release: application code and mutable data now live in separate roots,
so upgrades, reinstalls and uninstalls can preserve the library, environments,
workspace and installation identity.

## Desktop layout

- An installation root owns immutable versions under `versions/<version>-<id>`
  and points `current` at the newest verified one.
- Everything that must outlive an upgrade lives in `<root>\data`:
  `library\` (the imported library), `environments\`, `workspace\` and
  `installation.json` (the installation receipt).
- `operon-install.json` at the application root is only a locator plus profile
  identity (`schema_version`, `isolated`, `profile_id`, `product`, `home`). It is
  not a second receipt and never stores a workspace override.
- The profile stays at `%USERPROFILE%\.operon\profiles\<id>` and is unaffected by
  upgrades. New locators record `product: "Operon"`.

## Installer

- Updating a 6.0 installation keeps the previous version tree, locator,
  shortcuts and receipt until the new tree is staged, verified and the new
  receipt is written. A failed upgrade rolls back the `current` junction and the
  locator, leaving the previous installation runnable.
- Updating a 5.x installation is no longer destructive either: the old version
  trees are kept during staging and swept only after the commit. On failure the
  old tree and junction are restored.
- Before promotion the installer moves legacy state into the stable data root:
  the imported library (`versions/*/library` minus `base`/`environments`), the
  workspace, and every environment with an interpreter. The old trees are only
  removed after the new version is committed.
- Uninstall keeps `data\` by default (`--keep-data`); `--purge-data` is required
  to delete the library, environments and workspace. Profiles are never removed.
- Windows uninstall registration now records the installation root; the
  uninstaller deletes only the locator, `versions\`, `current` and the app files.

## Environments

- Isolated environments live in `<stable data>\environments` for desktop and
  managed server installs. `OPERON_ENVIRONMENTS_ROOT` remains an explicit
  override.
- Legacy environments are adopted once, without deleting the source tree, and
  each adopted environment gets `operon-environment.json` with the interpreter
  fingerprint and provenance.
- Environment installation receipts (`receipt.json`) are committed with the
  same journaled rename as before; a failed migration leaves the old layout
  readable instead of reporting a fake ready state.

## Remote managed servers

- The managed root keeps replaceable code under `managed-v1\code-<digest>`,
  with `current` pointing at it, and mutable state in `managed-v1\data\`:
  `library\`, `environments\`, `workspace\`, `logs\` and `installation.json`.
- Installs and upgrades never delete or overwrite `managed-v1\data`; cleanup only
  removes owned `code-*`, staging, installer and retired-environment entries.
- The default remote root is `~/.local/share/Operon` (explicit roots are used as
  given). A legacy `~/.local/share/operon` root is adopted on the next install.
- The server runtime environment is created under `managed-v1\data\environments`
  so replacing the code tree cannot make its interpreter disappear.

## Release tooling

- `scripts/check_version_consistency.py` checks `pyproject.toml`,
  `frontend/package.json`, the desktop host and the installer (plus an optional
  packaged manifest) and fails the release when they disagree.
- The one-off `scripts/_release_5133.sh` helper was removed; release steps live
  in the documented scripts.
