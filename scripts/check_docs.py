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
    "security.md": "65a94d98122e50517c1ecd036a558b1b8df666b9b694f052f47796bb90b72761",
    "README.md": "0693e9ddbb21b92244d2f0ecb9bd0fd737d80c338a6a78624660ef77fcda03cb",
    "identity.md": "3994ebb15c4829efd61b90d7c3242379bd6f8040aa5845c62d19a403bf6e17d3",
    "remote-connection.md": "737fc0954fe22e71ce0e39a2a3d55bcf21cc8918be047425f82a14e59ad43096",
    "operator.md": "3c04d8234d13f2fee9129c0e213d12c7d408f6dd62348109f1bdeb58797c21e8",
    "form-info.md": "a5e955e74d112ce1e6e84e565669949cd27b2dcc13cc934aad9e44c028e285b3",
    "operator-library.md": "d103fd96040978e4ccdebe1bb86d950e2614e2f80b8f6e7dbf6ad12147aaf5f4",
    "graph.md": "2ebc1b6f7e8c7242080068d94c6e4db1d62d51d03726bc44ce62d6a2c313f21f",
    "capsule.md": "ac088c3224aed4f4a46c62df3237e16a6cebd0528cd9d32d1298661450ee1eb5",
    "asset-library.md": "7b8f82882c4919d1fcc0a22e4ad13875104b8c2772e5f17260ff0a9bbcac2919",
    "asset-plan.md": "4f0b19d2934ca6623a5b801cfba5f41fb091ef3d75ae6928f4d84aaabfb8e8c4",
    "capsule-run.md": "2173211a3d112c2366d702dd16589d08e67bc28e99448beabda8259981f4f68f",
}
DOC_SUFFIXES = {".md", ".mdx", ".rst", ".adoc"}
ALLOWED_NONPROTOCOL = {"AGENTS.md", "README.md", "THIRD_PARTY_NOTICES/PGENLIB-WINDOWS.md"}


INFO_MODULE = ROOT / "operonsi/_form_info.py"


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
    for subtree in ("assets", "tasks", "operonsi", "operonsi_sdk", "operonsi_library_builder", "library", "examples", "tests", "scripts", "src", "slots"):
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
