"""Reject narrative documentation outside the signed protocol directory."""
from __future__ import annotations

import argparse
import hashlib
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PROTOCOL = {
    "README.md": "eaaf724c50a454a5362bb38d656db0eb0cfe66a651748cc8d6003bf5192e1114",
    "operator.md": "96f120047c2d56256a6f7c1771504ade151fdd8af79584864affbdc2e8956d1e",
    "operator-library.md": "f5be6dac6d35051ecee43f020d1f86863dba848a3264ed109fedcc586111e15a",
    "graph.md": "268085ef3c8be73bb61b967c41bcb91979844325e504e9f5105bdab3ad4c61c7",
    "capsule.md": "79ccc26436cdebf1cb547565321126c1d0d127af44d9287da8daaebd1db68521",
    "asset-library.md": "93d989f7b4ddc2b630971787954193c3965d1c5abfb06769b49f961ba702b094",
    "asset-plan.md": "699ca3cd3c58a83c2198eec88343df1b9f6917f00fa2fb2c37902d34808ea557",
    "capsule-run.md": "5ac6cd3d4c391f081f69eab20c540ae3a21309c277e292aaa49908f2e2adce9a",
}
DOC_SUFFIXES = {".md", ".mdx", ".rst", ".adoc"}
ALLOWED_NONPROTOCOL = {"AGENTS.md", "README.md", "THIRD_PARTY_NOTICES/PGENLIB-WINDOWS.md"}


def violations():
    problems = []
    actual_protocol = {p.name for p in (ROOT / "docs/protocol").glob("*") if p.is_file()}
    for name in sorted(actual_protocol - PROTOCOL.keys()):
        problems.append(f"unexpected protocol file: docs/protocol/{name}")
    for name, expected in PROTOCOL.items():
        path = ROOT / "docs/protocol" / name
        if not path.is_file():
            problems.append(f"missing protocol file: docs/protocol/{name}")
        elif hashlib.sha256(path.read_bytes()).hexdigest() != expected:
            problems.append(f"protocol changed: docs/protocol/{name}")
    docs = ROOT / "docs"
    if docs.exists():
        for path in docs.rglob("*"):
            if path.is_file():
                rel = path.relative_to(ROOT).as_posix()
                if not rel.startswith("docs/protocol/"):
                    problems.append(f"documentation outside docs/protocol: {rel}")
    for base in ("assets", "tasks", "operon", "operon_sdk", "operon_library_builder", "library", "examples", "tests", "scripts", "src", "slots"):
        folder = ROOT / base
        if folder.exists():
            for path in folder.rglob("*"):
                if path.is_file() and path.suffix.lower() in DOC_SUFFIXES:
                    rel = path.relative_to(ROOT).as_posix()
                    if rel not in ALLOWED_NONPROTOCOL:
                        problems.append(f"prohibited narrative document: {rel}")
    for path in ROOT.iterdir():
        if path.is_file() and path.suffix.lower() in DOC_SUFFIXES and path.name not in ALLOWED_NONPROTOCOL:
            problems.append(f"prohibited root document: {path.name}")
    return sorted(set(problems))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--strict", action="store_true", help="intended for CI")
    parser.parse_args()
    found = violations()
    if found:
        print("Documentation policy failed:", file=sys.stderr)
        for item in found:
            print(" -", item, file=sys.stderr)
        return 1
    print("Documentation policy OK: docs/protocol is the sole product specification.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
