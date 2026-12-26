"""Reject narrative documentation outside the signed protocol directory."""
from __future__ import annotations

import argparse
import hashlib
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PROTOCOL = {
    "README.md": "603ce222804c89933079e7a01036305348741108e4158ab79451526555c1046a",
    "operator.md": "91ed780d8e893e17a3c87a56031fc7ddab5f35c8771d17450d4c6ff864ad1652",
    "form-info.md": "3f9a356d47e2e1fa7029a7a9cdc06df3fc03783d9d2f820c52fa82be836652d3",
    "operator-library.md": "58ccdc1501fef387f9b0e214ed16c2c44fb9c530ce1c1843bb08e0364b950d04",
    "graph.md": "dba512199583ea4047a7473ac0b5dc879efcaeb24953a1bd50df5c7a114f8630",
    "capsule.md": "cd9733d367f3671eaa8f5fd9b3b179c2dc4fc5d214c5c95533c4b111ac4d2f0d",
    "asset-library.md": "29677eb3cae2ce5aeaf0cd56edb94583018a04340eb78a3d22d21cf0234d9cf1",
    "asset-plan.md": "f0a0f6d094294ec8b609043fbd89306e2820c7bbe303bdbd14dd8564379962c5",
    "capsule-run.md": "c5b4ccf2ba881d48c4eadd743d2c140503dde706e05eeeadb418bbca4dbe2c39",
}
DOC_SUFFIXES = {".md", ".mdx", ".rst", ".adoc"}
ALLOWED_NONPROTOCOL = {"AGENTS.md", "README.md", "THIRD_PARTY_NOTICES/PGENLIB-WINDOWS.md"}


INFO_MODULE = ROOT / "operon/_form_info.py"


def _form_info_rows(text):
    rows = [line for line in text.splitlines() if line.startswith("|")]
    if rows[:2] != ["| Key | Axis | Meaning and use | 含义与用法 |", "| --- | --- | --- | --- |"] or len(rows) < 3:
        raise ValueError("Missing Form info keyword table")
    entries = {}
    for row in rows[2:]:
        fields = [part.strip() for part in row.split("|")]
        if len(fields) != 6 or fields[0] or fields[-1] or not all(fields[1:-1]):
            raise ValueError(f"Invalid Form info row {row!r}")
        _, key, axis, en, zh, _ = fields
        retired = key.startswith("~~") and key.endswith("~~")
        token = key[2:-2] if retired else key
        if not re.fullmatch(r"`[a-z][a-z0-9_]*`", token) or token[1:-1] in entries:
            raise ValueError(f"Invalid or duplicate Form info key {key}")
        if axis != "-" and not re.fullmatch(r"[a-z][a-z0-9_]*", axis):
            raise ValueError(f"Invalid Form info axis {axis}")
        entries[token[1:-1]] = (None if axis == "-" else axis, en, zh, retired)
    return entries


def _check_history(entries, previous):
    for name, (axis, en, zh, retired) in previous.items():
        if name not in entries:
            raise ValueError(f"Deleted Form info key {name}. Retire it in the same table")
        binding, english, chinese, inactive = entries[name]
        if binding != axis:
            raise ValueError(f"Changed Form info axis for {name}")
        if retired and not inactive:
            raise ValueError(f"Reactivated retired Form info key {name}")
        if inactive and (english, chinese) != (en, zh):
            raise ValueError(f"Changed retired Form info definition for {name}")


def form_info_projection(text, *, base_text=None):
    """Produce the display data from the one table in docs/protocol/form-info.md."""
    entries = _form_info_rows(text)
    if base_text is not None:
        _check_history(entries, _form_info_rows(base_text))
    result = ['"""Generated from docs/protocol/form-info.md by scripts/check_docs.py --sync-form-info."""']
    for function, inactive in (("catalog", False), ("retired", True)):
        if inactive and not any(row[3] for row in entries.values()):
            continue
        result.extend(["", "", f"def {function}():", "    return {"])
        for key, (binding, en, zh, retired) in entries.items():
            if retired == inactive:
                result.extend([f"        {key!r}: {{'axis': {binding!r},",
                               f"            'en': {en!r},", f"            'zh': {zh!r}}},"])
        result.append("    }")
    return "\n".join([*result, ""]).encode("utf-8")


def _base_form_info(base):
    if not re.fullmatch(r"[0-9a-fA-F]{40}(?:[0-9a-fA-F]{24})?", base):
        raise ValueError("--base requires a full Git commit SHA")

    def git(*args):
        return subprocess.check_output(["git", *args], cwd=ROOT, stderr=subprocess.PIPE)

    path = "docs/protocol/form-info.md"
    try:
        if git("rev-parse", "--verify", base + "^{commit}").strip() != base.lower().encode("ascii"):
            raise ValueError("--base requires a full Git commit SHA")
        if not git("ls-tree", "--name-only", base, "--", path):
            return None  # This commit predates the first table.
        return git("cat-file", "blob", f"{base}:{path}").decode("utf-8")
    except (OSError, subprocess.CalledProcessError) as exc:
        raise ValueError(f"Cannot read Form info baseline at {base}. Fetch the base commit first") from exc


def violations(*, sync_form_info=False, base=None):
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
            previous = _base_form_info(base) if base is not None else None
            current = (ROOT / "docs/protocol/form-info.md").read_text(encoding="utf-8")
            generated = form_info_projection(current, base_text=previous)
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
    for subtree in ("assets", "tasks", "operon", "operon_sdk", "operon_library_builder", "library", "examples", "tests", "scripts", "src", "slots"):
        folder = ROOT / subtree
        if folder.exists():
            for path in folder.rglob("*"):
                if path.suffix.lower() in DOC_SUFFIXES and path.is_file():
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
    parser.add_argument("--base", metavar="SHA", help="compare Form info with a full base commit SHA in strict mode")
    parser.add_argument("--sync-form-info", action="store_true", help="refresh signed keyword display data")
    args = parser.parse_args()
    if args.base is not None and not args.strict:
        parser.error("--base requires --strict")
    found = violations(sync_form_info=args.sync_form_info, base=args.base)
    if found:
        print("Documentation policy failed:", file=sys.stderr)
        for item in found:
            print(" -", item, file=sys.stderr)
        return 1
    print("Documentation policy OK: docs/protocol is the sole product specification.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
