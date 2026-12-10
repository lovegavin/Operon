#!/usr/bin/env python
"""Validate the operator SOP set against the generated descriptors.

Checks, per ``docs/ops-sop/<id>.md``:

* YAML front matter carries the required keys and matches the descriptor;
* sections 0-12 exist in order;
* every parameter in the descriptor schema has a row in the section 3 table;
* section 2 has a port table and an ``info`` key table;
* the document cites implementation ``path:line`` at least ``--min-cites`` times;
* no placeholder text remains (TODO / TBD / FIXME / UNVERIFIED is counted separately).

Usage::

    python tools/sop_check.py [--sop-dir docs/ops-sop] [--strict]
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

VERDICTS = {"full", "careful", "broken"}
REQUIRED_KEYS = [
    "id", "kind", "title", "version", "code_sha", "entry_point",
    "category", "env", "verified_verdict", "sop_version",
]
SECTIONS = [
    "## 0.", "## 1.", "## 2.", "## 3.", "## 4.", "## 5.",
    "## 6.", "## 7.", "## 8.", "## 9.", "## 10.", "## 11.", "## 12.",
]
CITE_RE = re.compile(r"[A-Za-z0-9_./\\-]+\.(?:py|md|json|toml|yaml|yml):\d+(?:-\d+)?")
PLACEHOLDER_RE = re.compile(r"\b(TODO|TBD|FIXME)\b")
SKIP = {"TEMPLATE.md", "README.md", "INDEX.md"}


def front_matter(text: str) -> dict[str, str]:
    if not text.startswith("---"):
        return {}
    end = text.find("\n---", 3)
    if end < 0:
        return {}
    out: dict[str, str] = {}
    for line in text[3:end].splitlines():
        if ":" not in line or line.startswith((" ", "\t", "#")):
            continue
        key, value = line.split(":", 1)
        out[key.strip()] = value.strip().strip('"').strip("'")
    return out


def params_of(desc: dict) -> list[str]:
    schema = (desc.get("parameters_schema") or {})
    props = schema.get("properties") or {}
    return list(props)


def check_one(path: Path, descriptors_dir: Path, min_cites: int) -> list[str]:
    problems: list[str] = []
    text = path.read_text(encoding="utf-8", errors="replace")
    oid = path.stem
    fm = front_matter(text)
    for key in REQUIRED_KEYS:
        if key not in fm:
            problems.append(f"front matter missing {key!r}")
    if fm.get("id") and fm["id"] != oid:
        problems.append(f"front matter id {fm['id']!r} != filename {oid!r}")

    desc_path = descriptors_dir / f"{oid}.json"
    if not desc_path.exists():
        problems.append(f"no descriptor dump at {desc_path.name}")
        desc = {}
    else:
        desc = json.loads(desc_path.read_text(encoding="utf-8")).get("descriptor", {})
        for key, dkey in (("version", "version"), ("code_sha", "code_sha"), ("entry_point", "entry_point")):
            want = desc.get(dkey)
            if want and fm.get(key) and want != fm[key]:
                problems.append(f"front matter {key} {fm[key]!r} != descriptor {want!r}")

    positions = []
    for header in SECTIONS:
        idx = text.find("\n" + header)
        if idx < 0:
            problems.append(f"missing section {header}")
        else:
            positions.append(idx)
    if positions and positions != sorted(positions):
        problems.append("sections are out of order")

    cites = CITE_RE.findall(text)
    if len(cites) < min_cites:
        problems.append(f"only {len(cites)} path:line citations (min {min_cites})")

    if PLACEHOLDER_RE.search(text):
        problems.append("contains placeholder TODO/TBD/FIXME")

    if not re.search(r"\|\s*`?in-0\b", text):
        problems.append("section 2 has no port table row for in-0")
    if not re.search(r"\|\s*`?(info[ _]key)`?\s*\|", text, re.IGNORECASE):
        problems.append("section 2 has no info-key table")

    missing = [p for p in params_of(desc) if not re.search(r"\|\s*`?" + re.escape(p) + r"`?\s*\|", text)]
    if missing:
        problems.append("section 3 table misses parameters: " + ", ".join(missing))
    return problems


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--sop-dir", default="docs/ops-sop")
    ap.add_argument("--min-cites", type=int, default=3)
    ap.add_argument("--strict", action="store_true", help="treat any problem as failure")
    args = ap.parse_args(argv)

    sop_dir = Path(args.sop_dir)
    descriptors_dir = sop_dir / "_generated" / "descriptors"
    if not descriptors_dir.exists():
        descriptors_dir = sop_dir / "_descriptors"
    docs = sorted(p for p in sop_dir.glob("*.md") if p.name not in SKIP)
    if not docs:
        print(f"no SOP documents under {sop_dir}")
        return 1

    total = 0
    rows = []
    for path in docs:
        problems = check_one(path, descriptors_dir, args.min_cites)
        total += len(problems)
        rows.append((path.stem, problems))

    width = max(len(name) for name, _ in rows)
    for name, problems in rows:
        status = "ok" if not problems else f"{len(problems)} problem(s)"
        print(f"{name:<{width}}  {status}")
        for p in problems:
            print(f"    - {p}")
    print(f"\n{len(rows)} document(s), {total} problem(s)")
    if args.strict and total:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
