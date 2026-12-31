"""Fill the environment manifest with the operators and readers it owns.

Section 14.9 of the readiness handover makes the direction single: an
environment declares the resources it needs, the operators it provides and the
readers it provides; an operator or reader never names an environment.  This
script performs the one-off migration that moves the existing assignments into
``operonsi/environments.json``:

* ``operators`` and ``readers`` on every environment are rebuilt from the
  packaged descriptors (``builtin_packages.json``), which is where the old
  ``resources.environment`` field lived;
* the script is idempotent and reports what it changed;
* ``--check`` verifies the manifest instead of writing it, so a build can fail
  when the two sides drift apart.

Run from the repository root:

    python scripts/migrate_environment_declarations.py [--check]
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = ROOT / "library/seed/operonsi/environments.json"
PACKAGES = ROOT / "library/seed/operonsi/builtin_packages.json"


def _load(path: Path):
    with path.open(encoding="utf-8") as handle:
        return json.load(handle)


def _dump(path: Path, data) -> None:
    path.write_text(
        json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )


def declared_owners(manifest: dict) -> dict[str, dict[str, str]]:
    """Return ``{kind: {id: environment}}`` from the environment manifest."""

    owners: dict[str, dict[str, str]] = {"operator": {}, "reader": {}}
    environments = manifest.get("environments") or {}
    for name, entry in environments.items():
        if not isinstance(entry, dict):
            continue
        for kind, field in (("operator", "operators"), ("reader", "readers")):
            for identifier in entry.get(field) or []:
                identifier = str(identifier)
                previous = owners[kind].get(identifier)
                if previous is not None and previous != name:
                    raise SystemExit(
                        f"environments.json: {kind} {identifier!r} is declared by "
                        f"both {previous!r} and {name!r}"
                    )
                owners[kind][identifier] = str(name)
    return owners


def descriptor_owners(packages: dict) -> dict[str, dict[str, str]]:
    """Return the environment each packaged descriptor currently claims."""

    owners: dict[str, dict[str, str]] = {"operator": {}, "reader": {}}
    for package in packages.get("packages") or []:
        for descriptor in package.get("descriptors") or []:
            kind = str(descriptor.get("kind") or "operator")
            identifier = str(descriptor.get("id") or "")
            if not identifier:
                continue
            resources = descriptor.get("resources") or {}
            name = str(resources.get("environment") or "core")
            previous = owners[kind].get(identifier)
            if previous is not None and previous != name:
                raise SystemExit(
                    f"builtin_packages.json: {kind} {identifier!r} claims both "
                    f"{previous!r} and {name!r}"
                )
            owners[kind][identifier] = name
    return owners


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true",
                        help="verify the manifest instead of writing it")
    args = parser.parse_args(argv)

    manifest = _load(MANIFEST)
    packages = _load(PACKAGES)
    environments = manifest.get("environments") or {}
    wanted = descriptor_owners(packages)

    if args.check:
        owners = declared_owners(manifest)
        missing = []
        for kind in ("operator", "reader"):
            for identifier, name in sorted(wanted[kind].items()):
                if owners[kind].get(identifier) != name:
                    missing.append(f"{kind} {identifier} -> {name}")
        if missing:
            print("undeclared descriptors:")
            for line in missing[:40]:
                print("  " + line)
            print(f"{len(missing)} descriptor(s) are not declared by environments.json")
            return 1
        print(f"environments.json declares {len(owners['operator'])} operators "
              f"and {len(owners['reader'])} readers")
        return 0

    grouped: dict[str, dict[str, list[str]]] = defaultdict(
        lambda: {"operator": [], "reader": []}
    )
    for kind in ("operator", "reader"):
        for identifier, name in wanted[kind].items():
            if name not in environments:
                raise SystemExit(
                    f"builtin_packages.json: {kind} {identifier!r} names unknown "
                    f"environment {name!r}"
                )
            grouped[name][kind].append(identifier)

    changed = []
    for name, entry in environments.items():
        if not isinstance(entry, dict):
            continue
        for kind, field in (("operator", "operators"), ("reader", "readers")):
            values = sorted(grouped.get(name, {}).get(kind, []))
            if not values:
                entry.pop(field, None)
                continue
            if entry.get(field) != values:
                entry[field] = values
                changed.append(f"{name}.{field} ({len(values)})")
    if not changed:
        print("environments.json already matches the packaged descriptors")
        return 0
    _dump(MANIFEST, manifest)
    print("updated environments.json:")
    for line in changed:
        print("  " + line)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
