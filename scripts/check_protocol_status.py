#!/usr/bin/env python3
"""Protocol gate for Operon 1.0.0.

The live contract is the namespaced registry in :mod:`operon.protocols`,
pinned here against the frozen table in OPERON-MODEL-1.0.0 section 1.2.
The 2.5-era freeze ledger under ``docs/design/protocols`` and the legacy
``scripts/protocol_registry.py`` are historical evidence and are deliberately
outside this gate.  Strictly read-only: this gate never writes approvals or
regenerates hashes.

Run from the repository root.  Exit 0 = the protocol registry is coherent.
"""

from __future__ import annotations

from collections.abc import Mapping, Callable
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

#: Frozen protocol registry for this epoch (OPERON-MODEL-1.0.0 section 1.2).
EXPECTED_PROTOCOLS: dict[str, int] = {
    "operator-sdk": 1,
    "slot-interpreter": 1,
    "slot-manifest": 1,
    "capsule": 1,
    "asset-requirements": 1,
    "asset-plan": 1,
    "asset-store": 1,
    "envelope": 1,
    "receipt": 1,
    "remote-handshake": 1,
    "mcp-token": 1,
    "ui": 1,
    "module": 1,
    "graph": 1,
    "env-lock": 1,
    "builtin": 1,
    "release": 1,
    "data": 1,
}


def check(table: Mapping[str, int] | None = None,
          protocol_id: Callable[[str], str] | None = None) -> list[str]:
    """Validate a protocol registry against the frozen 18-family table.

    The injectable ``table`` / ``protocol_id`` arguments exist so tests can
    exercise malformed registries without mutating ``operon.protocols``.
    """
    from operon import protocols
    from operon.version import identity

    if table is None:
        table = protocols.PROTOCOLS
    if protocol_id is None:
        protocol_id = protocols.protocol_id

    problems: list[str] = []
    if not isinstance(table, Mapping) or not table:
        return ["operon.protocols.PROTOCOLS is empty or not a mapping"]
    for name in EXPECTED_PROTOCOLS:
        if name not in table:
            problems.append(f"required protocol family missing: {name}")
    for name in sorted(set(table) - set(EXPECTED_PROTOCOLS)):
        problems.append(f"unexpected protocol family: {name}")
    for name, major in table.items():
        if not isinstance(name, str) or not name:
            problems.append(f"invalid protocol family name: {name!r}")
            continue
        if not isinstance(major, int) or isinstance(major, bool) or major < 1:
            problems.append(f"{name}: invalid protocol major {major!r}")
            continue
        expected = EXPECTED_PROTOCOLS.get(name)
        if expected is not None and major != expected:
            problems.append(f"{name}: expected major {expected}, found {major}")
        try:
            identifier = protocol_id(name)
        except Exception as error:  # a broken lookup is a gate failure, not a crash
            problems.append(f"{name}: protocol_id failed: {error}")
            continue
        if identifier != f"{name}/{major}":
            problems.append(f"{name}: protocol_id returned {identifier!r}, expected {name}/{major}")
        if not protocols.is_current(f"{name}/{major}") and table is protocols.PROTOCOLS:
            problems.append(f"{name}/{major} is not reported as current")
    try:
        ids = [protocol_id(name) for name in table]
    except Exception:
        ids = []
    if len(set(ids)) != len(ids):
        problems.append("duplicate protocol identifiers")
    if table is protocols.PROTOCOLS:
        document = identity()
        if document.get("protocols") != dict(table):
            problems.append("version.identity() protocols disagree with operon.protocols")
        if document.get("version") != "1.0.0":
            problems.append(f"identity version is {document.get('version')!r}, expected 1.0.0")
    return problems


def main() -> int:
    problems = check()
    if problems:
        for problem in problems:
            print(f"FAIL: {problem}")
        return 1
    print(f"PASS protocol status 1.0.0: {len(EXPECTED_PROTOCOLS)} namespaced protocols at major 1")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
