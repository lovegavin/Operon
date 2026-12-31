"""Honest progress for the seed asset plan: allocated (written) bytes, not file size.

Sparse in-place downloads make `st_size` reach the declared size early, so a
size check alone overstates completion.  On NTFS the allocated ranges are the
bytes actually written; elsewhere fall back to st_blocks (with the plan size as
an upper bound).
"""
import json
import re
import subprocess
from pathlib import Path

BASE = Path("D:/OperonSIAssets")
PLAN = json.loads((Path(__file__).resolve().parent.parent
                   / "library/seed/asset-plan.json").read_text())
NULL_128 = "00" * 128


def allocated(path: Path) -> int:
    try:
        out = subprocess.run(["fsutil.exe", "sparse", "queryrange", str(path)],
                             capture_output=True, text=True, timeout=30).stdout
        if "NOT sparse" in out:
            return path.stat().st_size
        total = sum(int(x, 16) for x in re.findall(r"Length: 0x([0-9a-fA-F]+)", out))
        if total:
            return total
    except Exception:
        pass
    stat = path.stat()
    return min(int(getattr(stat, "st_blocks", 0)) * 512, stat.st_size)


def main() -> None:
    rows = []
    for entry in PLAN["entries"]:
        for source in entry["sources"]:
            name = Path(source["url"]).name or entry["id"]
            # drop query strings the plan keeps for versioned URLs
            target = BASE / entry["id"] / name.split("?")[0]
            if not target.exists():
                continue
            written = allocated(target)
            rows.append((entry["id"], name, target.stat().st_size, written))
    total_written = sum(r[3] for r in rows)
    print(f"{'entry':22} {'written':>10} {'declared':>10}  file")
    for entry_id, name, size, written in sorted(rows, key=lambda r: -r[2]):
        print(f"{entry_id:22} {written/1e9:10.1f} {size/1e9:10.1f}  {name}")
    print(f"total written so far: {total_written/1e9:.1f} GB")
    loaded = sum(1 for entry in PLAN["entries"] if entry["id"] in {r[0] for r in rows})
    print(f"entries touched: {loaded} / {len(PLAN['entries'])}")


if __name__ == "__main__":
    main()
