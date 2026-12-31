"""Verify the seed asset tree against the plan, using chunk ledgers.

Truth: a file is complete only when every chunk offset range is covered by
the ledger (or the state file says done).  The sparse file's apparent size is
never trusted.  Magic bytes are checked for completed archives.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from urllib.parse import urlparse

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from operonsi.assets.fetch import CHUNK, _chunk_count, _entry_files, _load_chunk_progress  # noqa: E402

def _parse_dest(argv: list[str]) -> str:
    for index, arg in enumerate(argv):
        if arg == "--dest" and index + 1 < len(argv):
            return argv[index + 1]
    for arg in argv:
        if not arg.startswith("-"):
            return arg
    return "D:/OperonSIAssets"


DEST = Path(_parse_dest(sys.argv[1:]))
PLAN = Path(__file__).resolve().parents[1] / "library" / "seed" / "asset-plan.json"
STATE = DEST / ".fetch-state.json"

MAGIC = {
    "gzip": b"\x1f\x8b",
    "bzip2": b"BZh",
    "zip": b"PK",
    "xz": b"\xfd7zXZ\x00",
    "elf": b"\x7fELF",
}

def covered_for(target: Path, total: int) -> int:
    done, parts = _load_chunk_progress(target, total)
    count = _chunk_count(total)
    step = (total + count - 1) // count
    covered = 0
    for index in range(count):
        begin = index * step
        finish = min(total - 1, begin + step - 1)
        span = finish - begin + 1
        if index in done:
            covered += span
            continue
        parts_for = parts.get(index) or {}
        piece = min(8, span // (8 * CHUNK) or 1)
        sub = (span + piece - 1) // piece
        good = 0
        for part in range(piece):
            seg_begin = begin + part * sub
            seg_end = min(finish, seg_begin + sub - 1)
            offset = parts_for.get(part)
            if offset is None:
                break
            if offset == -1:
                good += seg_end - seg_begin + 1
            else:
                # ledger stores bytes completed *within* the sub-range
                good += min(int(offset), seg_end - seg_begin + 1)
        covered += good
    return covered

def magic_ok(path: Path, name: str) -> bool | None:
    lower = name.lower()
    if lower.endswith(".gz"):
        kind = "gzip"
    elif lower.endswith((".bz2",)):
        kind = "bzip2"
    elif lower.endswith((".zip", ".whl")):
        kind = "zip"
    elif lower.endswith((".xz",)):
        kind = "xz"
    elif lower.endswith((".tar", ".tar.gz", ".tgz", ".tar.bz2", ".tbz2")):
        kind = "tar"
    elif lower.endswith((".so", ".pyd")) or "_linux_x86_64" in lower:
        kind = "elf"
    else:
        return None
    try:
        with path.open("rb") as fh:
            if kind == "tar":
                fh.seek(257)
                return fh.read(5) == b"ustar"
            if kind == "gzip":
                return fh.read(2) == MAGIC["gzip"]
            if kind == "bzip2":
                return fh.read(3) == MAGIC["bzip2"]
            if kind == "zip":
                return fh.read(2) == MAGIC["zip"]
            if kind == "xz":
                return fh.read(6) == MAGIC["xz"]
            return fh.read(4) == MAGIC["elf"]
    except OSError:
        return False

def main() -> int:
    plan = json.loads(PLAN.read_text())
    items = []
    for entry in plan.get("entries") or []:
        for item in _entry_files(entry):
            items.append((entry["id"], item))
    state = json.loads(STATE.read_text()) if STATE.exists() else {}
    done_state = {k: v for k, v in (state.get("files") or {}).items()
                  if v.get("status") == "done"}
    total_plan = sum(int(item.get("size") or 0) for _, item in items)
    complete = 0
    covered_sum = 0
    rows = []
    for entry_id, item in items:
        target = DEST / entry_id / item["path"]
        size = int(item.get("size") or 0)
        if target.as_posix() in done_state:
            covered = size
        else:
            covered = covered_for(target, size) if target.exists() and size else 0
        ok = size > 0 and covered >= size
        if size == 0:
            rows.append({"entry": entry_id, "file": item["path"], "size": 0,
                         "covered": 0, "complete": False, "not_applicable": True})
            continue
        if ok:
            complete += 1
            covered_sum += size
        rows.append({"entry": entry_id, "file": item["path"], "size": size,
                     "covered": covered, "complete": ok,
                     "magic": magic_ok(target, item["path"]) if ok else None})
    missing_magic = [f"{r['entry']}/{r['file']}" for r in rows
                     if r["complete"] and r.get("magic") is False]
    na = [r for r in rows if r.get("not_applicable")]
    report = {"complete_files": complete, "entries": len(items),
              "plan_bytes": total_plan, "complete_bytes": covered_sum,
              "progress_pct": round(100 * covered_sum / total_plan, 2) if total_plan else 0,
              "not_applicable": [f"{r['entry']}/{r['file']}" for r in na],
              "missing_magic": missing_magic,
              "incomplete": [r for r in rows if not r["complete"] and not r.get("not_applicable")],
              "rows": rows}
    partial = sum(r["covered"] for r in report["incomplete"])
    covered_all = covered_sum + partial
    summary = (f"verify: complete {complete}/{len(items)} files "
               f"({covered_sum/1e9:.2f} GB), coverage {covered_all/1e9:.2f}/"
               f"{total_plan/1e9:.2f} GB ({round(100*covered_all/total_plan,2) if total_plan else 0}%), "
               f"partials={len(report['incomplete'])}, na={len(na)}, "
               f"missing_magic={missing_magic}")
    if "--summary" in sys.argv:
        print(summary)
        return 0 if complete + len(na) == len(items) else 1
    out = DEST / "verify-report.json"
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2))
    print(f"complete {complete}/{len(items)} files, {covered_sum/1e9:.2f}/{total_plan/1e9:.2f} GB "
          f"({report['progress_pct']}%), missing_magic={missing_magic}")
    for row in report["incomplete"]:
        print(f"  - {row['entry']}/{row['file']}: {row['covered']/1e9:.2f}/{row['size']/1e9:.2f} GB")
    print(f"report -> {out}")
    return 0 if complete + len(na) == len(items) else 1

if __name__ == "__main__":
    raise SystemExit(main())
