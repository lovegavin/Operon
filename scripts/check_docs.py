"""Reject narrative documentation outside the signed protocol directory."""
from __future__ import annotations

import argparse
import hashlib
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PROTOCOL = {
    "README.md": "e7ad166b0969798bb31b7d20d73f9fbded7a39eb326c207614d9c047c4718557",
    "operator.md": "3da8dcd4aa120ad084338ac3bbbaeb11b500b136f9b01f40d3499a56c56ed76d",
    "form-info.md": "098f02e82d0c04c65bc9e0f17b7bdb6e8e5daa3a9820c114ade09f5ea9bab90b",
    "operator-library.md": "7c1862991adfd65a841a921f8661e394246ec78ba8e22240008de996c641cbc6",
    "graph.md": "dba512199583ea4047a7473ac0b5dc879efcaeb24953a1bd50df5c7a114f8630",
    "capsule.md": "fc5df74fbaa4c3f8acd5c7fb1f608f8ae1ea958b17c399849ec1f306ed01cd17",
    "asset-library.md": "93d989f7b4ddc2b630971787954193c3965d1c5abfb06769b49f961ba702b094",
    "asset-plan.md": "699ca3cd3c58a83c2198eec88343df1b9f6917f00fa2fb2c37902d34808ea557",
    "capsule-run.md": "9b2e62a70828ca9c546344862e15d2e14d7086e4beb90d889c21daa6becfa468",
}
DOC_SUFFIXES = {".md", ".mdx", ".rst", ".adoc"}
ALLOWED_NONPROTOCOL = {"AGENTS.md", "README.md", "THIRD_PARTY_NOTICES/PGENLIB-WINDOWS.md"}


INFO_MODULE = ROOT / "operon/_form_info.py"


def form_info_projection(text):
    """Produce the display data from the one table in docs/protocol/form-info.md."""
    rows = [line for line in text.splitlines() if line.startswith("|")]
    if rows[:2] != ["| Key | Axis | Meaning and use | 含义与用法 |", "| --- | --- | --- | --- |"] or len(rows) < 3:
        raise ValueError("Missing Form info keyword table")
    result = ['"""Generated from docs/protocol/form-info.md by scripts/check_docs.py --sync-form-info."""',
              "", "", "def catalog():", "    return {"]
    seen = set()
    for row in rows[2:]:
        fields = [part.strip() for part in row.split("|")]
        if len(fields) != 6 or fields[0] or fields[-1] or not all(fields[1:-1]):
            raise ValueError(f"Invalid Form info row {row!r}")
        _, key, axis, en, zh, _ = fields
        if not re.fullmatch(r"`[a-z][a-z0-9_]*`", key) or key in seen:
            raise ValueError(f"Invalid or duplicate Form info key {key}")
        seen.add(key)
        if axis != "-" and not re.fullmatch(r"[a-z][a-z0-9_]*", axis):
            raise ValueError(f"Invalid Form info axis {axis}")
        binding = None if axis == "-" else axis
        result.extend([f"        {key[1:-1]!r}: {{'axis': {binding!r},",
                       f"            'en': {en!r},", f"            'zh': {zh!r}}},"])
    return "\n".join([*result, "    }", ""]).encode("utf-8")


def violations(*, sync_form_info=False):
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
    if not problems:
        try:
            generated = form_info_projection((ROOT / "docs/protocol/form-info.md").read_text(encoding="utf-8"))
            if sync_form_info:
                INFO_MODULE.write_bytes(generated)
            if not INFO_MODULE.is_file() or INFO_MODULE.read_bytes() != generated:
                problems.append("Stale Form info catalog. Run scripts/check_docs.py --sync-form-info")
        except ValueError as error:
            problems.append(str(error))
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
    parser.add_argument("--sync-form-info", action="store_true", help="refresh signed keyword display data")
    args = parser.parse_args()
    found = violations(sync_form_info=args.sync_form_info)
    if found:
        print("Documentation policy failed:", file=sys.stderr)
        for item in found:
            print(" -", item, file=sys.stderr)
        return 1
    print("Documentation policy OK: docs/protocol is the sole product specification.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
