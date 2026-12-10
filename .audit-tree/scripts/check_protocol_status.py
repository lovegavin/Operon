#!/usr/bin/env python3
"""M1-0 gate: five protocols, design and an owner approval agree on one freeze.

Usage:
  python scripts/check_protocol_status.py          # verify (exit 1 on drift)
  python scripts/check_protocol_status.py --write  # refresh freeze.json (approval must match)
"""
from __future__ import annotations

import hashlib
import json
import subprocess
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
VERSION = "2.5"
APPROVAL = PROTOCOLS / f"APPROVAL-{VERSION}.json"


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
    if f"| {VERSION} |" not in STATUS.read_text(encoding="utf-8"):
        problems.append(f"PROTOCOL-STATUS.md: no row pinning {VERSION}")

    approval = None
    if APPROVAL.exists():
        approval = json.loads(APPROVAL.read_text(encoding="utf-8"))
    if approval is None:
        print(f"BLOCKED: {APPROVAL.name} missing; the owner has not signed the freeze")
        return 1
    for field in ("schema", "revision", "decision", "approved_by", "approved_at",
                  "approval_ref", "design_sha256", "protocols"):
        if not approval.get(field):
            problems.append(f"{APPROVAL.name}: missing '{field}'")
    if approval.get("decision") != "approved":
        print(f"BLOCKED: {APPROVAL.name} decision is not 'approved'")
        return 1
    if approval.get("revision") != VERSION:
        problems.append(f"{APPROVAL.name}: signed revision differs from {VERSION}")
    if approval.get("design_sha256") != observed["design"]:
        problems.append("design changed since approval; the owner must re-approve this revision")
    for name in NAMES:
        if approval.get("protocols", {}).get(name) != observed[name]:
            problems.append(f"{name}: content changed since approval; owner must re-approve")

    def last_commit(path: Path) -> str:
        try:
            result = subprocess.run(
                ["git", "log", "-1", "--format=%H", "--", str(path.relative_to(ROOT))],
                cwd=ROOT, capture_output=True, text=True, check=True,
            )
            return result.stdout.strip()
        except Exception:
            return ""

    def dirty(path: Path) -> bool:
        try:
            result = subprocess.run(
                ["git", "status", "--porcelain", "--", str(path.relative_to(ROOT))],
                cwd=ROOT, capture_output=True, text=True, check=True,
            )
            return bool(result.stdout.strip())
        except Exception:
            return True

    design_commit = ""
    approval_commit = ""
    if "--write" not in argv:
        if dirty(DESIGN) or dirty(APPROVAL):
            problems.append("provenance: approval and design must be committed before the gate can judge them")
        else:
            design_commit = last_commit(DESIGN)
            approval_commit = last_commit(APPROVAL)
            if not design_commit or not approval_commit:
                problems.append("provenance: approval and design must both be committed")
            elif design_commit == approval_commit:
                problems.append(
                    "provenance: approval is committed together with the design it approves"
                )

    if "--write" in argv:
        if problems:
            for problem in problems:
                print(f"FAIL: {problem}")
            print("FAIL: refusing --write because the approval does not match this tree")
            return 1
        FREEZE.write_text(json.dumps(observed, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        print(f"wrote {FREEZE.relative_to(ROOT)}")
    expected = json.loads(FREEZE.read_text(encoding="utf-8")) if FREEZE.exists() else {}
    if not expected:
        problems.append("freeze.json: missing")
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
    print(
        f"PASS protocol status {VERSION} (approved {approval['approved_at']} by "
        f"{approval['approved_by']}; approval commit {approval_commit[:12]}, "
        f"design commit {design_commit[:12]})"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
