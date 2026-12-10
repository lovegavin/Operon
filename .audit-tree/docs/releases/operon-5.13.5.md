# Operon Studio 5.13.5

A correctness release for in-place upgrades and environment survival.

## Installer

- Installing into an existing Operon root now upgrades **in place**: the setup no
  longer creates a nested `Operon/Operon` directory when the target holds
  `versions/`, `runtime/`, `workspace/` and an owned receipt.
- A failed upgrade keeps the previous installation usable. The receipt is
  backed up before replacement and restored when the new install cannot be
  recorded; the installer no longer deletes `installation.json` before it knows
  the replacement will succeed.
- An existing profile left by an interrupted attempt is adopted instead of
  reporting `A configuration profile already exists.`
- Environment migration now runs **after** the new tree is staged, extracted and
  verified, and every directory move is journaled: an incomplete migration is
  rolled back before the installer aborts, so the old version keeps seeing all
  interpreters.

## Updates

- `updates.apply` treats a clean installer exit as success only when
  `installation.json` names the requested version.
- An `installing` state left by a killed backend is reconciled with a 30-minute
  timeout instead of blocking future updates forever.

## Environments

- The stable-root fallback no longer trusts a same-named directory: a legacy
  version tree is still selected while the stable copy lacks a runnable
  interpreter, and the tree with the most usable interpreters wins over the
  newest empty tree.

## Remote servers

- Remote install/setup runs through the agent routes and reports provisioning
  progress; a server already at the same version can be repaired without a full
  reinstall.

## Verification

- `tests/test_update_service.py`, `tests/test_control_api_updates.py`,
  `tests/test_environment_root_override.py`, `tests/test_update_api.py`:
  55 passed.
