"""Refresh the coverage ledgers from coverage.json files and rerun results.

Read-only by default: prints a tally and writes JSON under tmp/ledger/.
Pass --write-receipts to update docs/coverage/receipt-index.json in place
(counts + generated timestamp only; the per-task rows are preserved).
"""
from __future__ import annotations

import argparse
import json
import re
from collections import Counter
from datetime import datetime, timezone, timedelta
from pathlib import Path

WORKSPACE = Path(r"D:/Operon Studio/Operon/workspace")
OUT = WORKSPACE / "tmp" / "ledger"
VERDICTS = ("ok", "algorithm_limit", "input_limited", "defect")


def iter_tasks():
    for path in sorted(WORKSPACE.glob("T*/coverage.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except Exception as exc:  # noqa: BLE001
            yield path.parent.name, None, {"error": str(exc)}
            continue
        executed = data.get("executed")
        if not isinstance(executed, list):
            executed = []
        yield path.parent.name, executed, data


def tally(entries):
    counts = Counter()
    for item in entries:
        if isinstance(item, dict):
            verdict = item.get("verdict")
            counts[str(verdict)] += 1
        elif isinstance(item, str):
            counts[item] += 1
        else:
            counts[type(item).__name__] += 1
    return counts


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--rerun", type=Path)
    parser.add_argument("--write-receipts", action="store_true")
    args = parser.parse_args()

    overrides = {}
    if args.rerun and args.rerun.is_file():
        payload = json.loads(args.rerun.read_text(encoding="utf-8"))
        rows = payload if isinstance(payload, list) else payload.get("results") or []
        for row in rows:
            key = (row.get("task"), row.get("operator"))
            if key[0] and key[1]:
                overrides[key] = row

    totals = Counter()
    per_task = {}
    multi = {}
    for task, executed, _data in iter_tasks():
        counts = tally(executed)
        totals.update(counts)
        per_task[task] = dict(counts)
        limited = {k: v for k, v in counts.items() if k in ("algorithm_limit", "input_limited", "defect")}
        if limited:
            multi[task] = limited

    applied = 0
    for (task, operator), row in overrides.items():
        verdict = row.get("verdict")
        if verdict:
            applied += 1
            per_task.setdefault(task, {})[f"rerun:{verdict}"] = per_task.get(task, {}).get(f"rerun:{verdict}", 0) + 1
    OUT.mkdir(parents=True, exist_ok=True)
    summary = {
        "generated": datetime.now(timezone(timedelta(hours=8))).isoformat(timespec="seconds"),
        "tasks": len(per_task),
        "totals": dict(totals),
        "tasks_with_limits_or_defects": len(multi),
        "rerun_overrides_applied": applied,
        "per_task": per_task,
    }
    (OUT / "stats.json").write_text(json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"tasks={len(per_task)} totals={dict(totals)} limited_tasks={len(multi)} overrides={applied}")
    if args.write_receipts:
        index = Path("docs/coverage/receipt-index.json")
        data = json.loads(index.read_text(encoding="utf-8"))
        counts = Counter(row.get("normalized", "unverified") for row in data.get("tasks") or [])
        data["counts"] = dict(counts)
        data["generated"] = summary["generated"]
        index.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
        print("receipt-index counts:", dict(counts))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
