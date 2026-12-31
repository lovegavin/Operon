#!/usr/bin/env python
"""Render a human-readable asset-fetch progress report (PROGRESS.md)."""
from __future__ import annotations

import argparse, json, time
from pathlib import Path

def human(n):
    for unit in ("B", "KiB", "MiB", "GiB", "TiB"):
        if n < 1024 or unit == "TiB":
            return f"{n:.1f} {unit}" if unit != "B" else f"{int(n)} B"
        n /= 1024

def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", required=True)
    ap.add_argument("--dest", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--library", default="operonsi-seed")
    args = ap.parse_args()
    data = Path(args.root) / "data"
    plan_path = next(iter(sorted(data.glob(f"libraries/{args.library}/*/operonsi_library/{args.library}/asset-plan.json"))), None)
    plan = json.loads(plan_path.read_text(encoding="utf-8"))
    state = json.loads((Path(args.dest) / ".fetch-state.json").read_text(encoding="utf-8"))
    files = {str(k).replace("\\", "/"): v for k, v in (state.get("files") or {}).items()}
    samples_path = Path(args.dest) / ".fetch-samples.jsonl"
    rate = eta = None
    if samples_path.exists():
        rows = [json.loads(x) for x in samples_path.read_text(encoding="utf-8").splitlines() if x.strip()]
        rows.sort(key=lambda r: r["t"])
        if len(rows) >= 2:
            recent = rows[-30:]
            peak = max(range(len(recent)), key=lambda i: recent[i]["bytes"])
            span = recent[peak]["t"] - recent[0]["t"]
            grown = recent[peak]["bytes"] - recent[0]["bytes"]
            if span > 0 and grown > 0:
                rate = grown / span
    declared = sum(int(s.get("size") or 0) for e in plan.get("entries") or [] for s in e.get("sources") or [])
    done_bytes = sum(int(f.get("bytes") or 0) for f in files.values() if f.get("status") == "done")
    done = sum(1 for f in files.values() if f.get("status") == "done")
    expected = sum(len(e.get("sources") or []) for e in plan.get("entries") or [])
    if rate:
        eta = (declared - done_bytes) / rate if declared > done_bytes else 0
    out = [
        "# Asset fetch progress",
        "",
        f"- generated: {time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())}",
        f"- plan: `{plan.get('asset_plan_id') or plan.get('plan_id')}` ({len(plan.get('entries') or [])} entries)",
        f"- files: **{done} / {expected}** done, {human(done_bytes)} of {human(declared)} declared",
        f"- rate: **{rate/1e6:.2f} MB/s**" if rate else "- rate: n/a",
        f"- eta: **{eta/86400:.1f} days**" if eta is not None else "- eta: n/a",
        "",
        "| entry | file | declared | state | bytes | sha256 |",
        "| --- | --- | ---: | --- | ---: | --- |",
    ]
    for entry in plan.get("entries") or []:
        eid = entry.get("id")
        for src in entry.get("sources") or []:
            target = str(Path(args.dest) / eid / (src.get("url", "").rstrip("/").split("/")[-1])).replace("\\", "/")
            rec = files.get(target) or {}
            sha = (rec.get("sha256") or "")[:12] or "-"
            st = rec.get("status") or "pending"
            size = int(src.get("size") or 0)
            nbytes = int(rec.get("bytes") or 0)
            out.append(f"| {eid} | `{Path(target).name}` | {human(size)} | {st} | {human(nbytes) if nbytes else '-'} | {sha} |")
    Path(args.out).write_text("\n".join(out) + "\n", encoding="utf-8")
    print(f"wrote {args.out}: {done}/{expected} done, {human(done_bytes)}")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
