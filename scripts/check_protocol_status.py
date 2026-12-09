#!/usr/bin/env python3
"""M1-0 gate: the five protocols, the design and PROTOCOL-STATUS.md agree on one freeze.

Usage:
  python scripts/check_protocol_status.py          # verify (exit 1 on drift)
  python scripts/check_protocol_status.py --write  # refresh freeze.json after a signed edit
"""
from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DESIGN = ROOT / "docs/design/sandbox-capsule.md"
PROTOCOLS = ROOT / "docs/design/protocols"
STATUS = PROTOCOLS / "PROTOCOL-STATUS.md"
FREEZE = PROTOCOLS / "freeze.json"
NAMES = [
    "CAPSULE-MANIFEST-v1.md",
    "RECEIPT-STATE-v1.md",
    "SLOT-ABI-v1.md",
    "REMOTE-CAPSULE-v1.md",
    "ASSET-MANIFEST-v1.md",
]
VERSION = "2.4"


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main(argv: list[str]) -> int:
    if not DESIGN.exists() or not STATUS.exists():
        print("FAIL: design or PROTOCOL-STATUS.md missing")
        return 1
    header = DESIGN.read_text(encoding="utf-8").splitlines()[:8]
    if not any(f"revision {VERSION}" in line or f"Revision {VERSION}" in line for line in header):
        print(f"FAIL: design header does not state revision {VERSION}")
        return 1
    observed: dict[str, str] = {"design": digest(DESIGN)}
    problems: list[str] = []
    for name in NAMES:
        path = PROTOCOLS / name
        if not path.exists():
            problems.append(f"{name}: missing")
            continue
        text = path.read_text(encoding="utf-8")
        if f"frozen at {VERSION}" not in text:
            problems.append(f"{name}: status is not 'frozen at {VERSION}'")
        observed[name] = digest(path)
    if not STATUS.read_text(encoding="utf-8").count(f"| {VERSION} |"):
        problems.append(f"PROTOCOL-STATUS.md: no row pinning {VERSION}")
    if "--write" in argv:
        FREEZE.write_text(json.dumps(observed, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        print(f"wrote {FREEZE.relative_to(ROOT)}")
    expected = json.loads(FREEZE.read_text(encoding="utf-8")) if FREEZE.exists() else {}
    if not expected:
        problems.append("freeze.json: missing (run --write once, then commit)")
    else:
        for key, value in observed.items():
            if expected.get(key) != value:
                problems.append(f"{key}: sha256 drift from freeze.json")
    if problems:
        for problem in problems:
            print(f"FAIL: {problem}")
        return 1
    for key in ["design"] + NAMES:
        print(f"ok {key} {observed[key][:12]}")
    print(f"PASS protocol status {VERSION}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
