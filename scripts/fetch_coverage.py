#!/usr/bin/env python
"""Ledger-based progress for the seed asset pull.

The files on disk are sparse and grow their logical size to the highest byte
written, so file size says nothing.  Per-chunk ledgers record how many bytes
of each sub-range are present; their sum is the only honest progress number.
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

DEST = Path("D:/OperonSIAssets")
PLAN = Path("library/seed/asset-plan.json")


def part_offset(value) -> int:
    return -1 if value == -1 else max(0, int(value))


def main() -> int:
    plan = json.loads(PLAN.read_text(encoding="utf-8"))
    plan_bytes = sum(int(s.get("size") or 0) for e in plan["entries"] for s in e.get("sources") or [])
    rows = []
    for ledger in sorted(DEST.rglob(".fetch-chunks/*.json")):
        try:
            payload = json.loads(ledger.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        total = int(payload.get("total") or 0)
        chunks = 16
        step = total // chunks
        done = {int(i) for i in payload.get("done") or []}
        parts = {int(k): v for k, v in (payload.get("parts") or {}).items()}
        covered = 0
        for index in range(chunks):
            begin = index * step
            finish = min(total, begin + step)
            length = finish - begin
            if not length:
                continue
            if index in done:
                covered += length
                continue
            span = (length + 7) // 8
            for part, offset in (parts.get(index) or {}).items():
                if offset == -1:
                    covered += span
                else:
                    covered += min(int(offset), span)
        coverage = min(covered, total)
        rows.append((coverage, total, ledger.parent.parent.name, ledger.stem))
    rows.sort(reverse=True)
    covered_total = sum(r[0] for r in rows)
    state = DEST / ".fetch-state.json"
    done_bytes = 0
    done_count = 0
    try:
        payload = json.loads(state.read_text(encoding="utf-8"))
        for value in (payload.get("files") or {}).values():
            if value.get("status") == "done":
                done_count += 1
                done_bytes += int(value.get("bytes") or value.get("size") or 0)
    except (OSError, json.JSONDecodeError):
        done_count = 0
    covered_total += done_bytes
    print(f"coverage {covered_total/1e9:.2f} GB of plan {plan_bytes/1e9:.1f} GB "
          f"({100.0*covered_total/max(plan_bytes,1):.1f}%)")
    for coverage, total, root, name in rows[:12]:
        print(f"  {coverage/1e9:7.2f} / {total/1e9:6.1f} GB  {100.0*coverage/max(total,1):5.1f}%  {root}/{name}")
    print(f"state: {done_count} files marked done ({done_bytes/1e9:.2f} GB)")
    entry = {"ts": int(time.time()), "coverage_bytes": covered_total, "plan_bytes": plan_bytes}
    with (DEST / "coverage.jsonl").open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(entry) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
