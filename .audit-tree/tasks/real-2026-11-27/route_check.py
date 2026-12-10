#!/usr/bin/env python3
"""Check that a task followed its fixed route and produced traceable evidence.

Usage: python3 route_check.py <task_dir>
Exit code 0 = pass, 1 = at least one failure. Never edit the task files.
"""
from __future__ import annotations

import hashlib
import json
import re
import sys
from pathlib import Path

FAILS: list[str] = []
CHECKS: list[str] = []


def ok(msg: str) -> None:
    CHECKS.append(f"PASS {msg}")


def fail(msg: str) -> None:
    FAILS.append(f"FAIL {msg}")


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print(__doc__)
        return 2
    td = Path(argv[1]).resolve()
    route_p, cov_p = td / "route.json", td / "coverage.json"
    if not route_p.is_file() or not cov_p.is_file():
        print(f"FAIL missing route.json or coverage.json in {td}")
        return 1
    route = json.loads(route_p.read_text(encoding="utf-8"))
    cov = json.loads(cov_p.read_text(encoding="utf-8"))

    want = cov.get("route_sha256")
    got = hashlib.sha256(route_p.read_bytes()).hexdigest()
    if want is None:
        ok("route.json present (no recorded hash; regenerate routes to enable tamper check)")
    elif want == got:
        ok(f"route.json unchanged (sha256 {got[:12]})")
    else:
        fail(f"route.json was modified: expected {want[:12]}, found {got[:12]} — restore it from the task spec")

    for step in route["steps"]:
        if step["kind"] != "read":
            continue
        for name in step["files"]:
            p = td / "input" / name
            if not p.is_file():
                fail(f"input file missing: input/{name}")
            elif p.stat().st_size == 0:
                fail(f"input file empty: input/{name}")
            else:
                ok(f"input/{name} ({p.stat().st_size} B)")

    executed = cov.get("executed") or []
    if not isinstance(executed, list):
        fail("coverage.json.executed must be a list of {operator|reader, job_id, status, purpose}")
        executed = []
    by_op = {}
    for ent in executed:
        if not isinstance(ent, dict):
            continue
        key = ent.get("operator") or ent.get("reader") or ""
        by_op.setdefault(key, []).append(ent)

    main_ops = [s["op"] for s in route["steps"] if s["kind"] == "op"]
    for op in main_ops:
        ents = by_op.get(op) or []
        good = [e for e in ents if str(e.get("status", "")).lower() in {"ok", "success", "completed", "complete"} and e.get("job_id")]
        if good:
            ok(f"step executed: {op} (job {good[0]['job_id']})")
        elif ents:
            fail(f"step {op} recorded but without status ok or job_id: {ents[0]}")
        else:
            fail(f"step never executed: {op}")

    used_jobs = {e.get("job_id") for e in executed if isinstance(e, dict) and e.get("job_id")}
    report = td / "evidence" / "report.md"
    if report.is_file():
        text = report.read_text(encoding="utf-8", errors="replace")
        missing_jobs = [j for j in used_jobs if j not in text]
        if missing_jobs:
            fail(f"evidence/report.md does not mention job ids: {sorted(missing_jobs)[:5]}")
        else:
            ok(f"evidence/report.md cites {len(used_jobs)} job ids")
        for m in route["metrics"]:
            if m["name"] not in text:
                fail(f"evidence/report.md lacks metric `{m['name']}` ({m['expr']})")
        misses = [m["name"] for m in route["metrics"] if m["name"] in text]
        if len(misses) == len(route["metrics"]):
            ok(f"all {len(route['metrics'])} metric names reported")
    else:
        fail("evidence/report.md missing")

    for kind, folder, ext in (("image", "figures", (".png", ".pdf", ".svg")), ("table", "tables", (".csv", ".tsv", ".xlsx"))):
        want_names = cov.get(folder) or []
        have = [p for p in (td / folder).rglob("*") if p.is_file() and p.suffix.lower() in ext] if (td / folder).is_dir() else []
        if len(have) < len(want_names):
            fail(f"{folder}/ has {len(have)} {kind} files, coverage declares {len(want_names)}")
        else:
            ok(f"{folder}/ has {len(have)} {kind} files (declared {len(want_names)})")

    if (td / "input").is_dir():
        junk = [
            p.name
            for p in (td / "input").rglob("*")
            if p.is_file() and not p.name.startswith(".") and (p.suffix == ".part" or p.stat().st_size == 0)
        ]
        if junk:
            fail(f"input/ has partial or empty files: {junk[:5]}")
        else:
            ok("input/ has no .part or empty files")

    for ent in route.get("known_gaps") or []:
        pass

    print("\n".join(CHECKS + FAILS))
    print(f"\n{len(CHECKS)} passed, {len(FAILS)} failed — {td.name}")
    return 0 if not FAILS else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
