#!/usr/bin/env python
"""Reconstruct *.fetch-chunks ledgers for partially downloaded big files.

The 2026-12-14 incident deleted the chunk ledgers of five large seed assets.
Because chunks are written in place, completed chunk ranges are still on disk;
this tool samples the head and tail of each chunk range and records it as done
when both look written (tar.gz payloads are never all zero).  It also folds
``-2`` mirror duplicates: when a duplicate is larger than the canonical file it
becomes the canonical file, otherwise the duplicate is deleted.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

PLAN = Path(r"C:/OperonSITrial/root-gw54/data/libraries/operonsi-seed/0.0.0/operonsi_library/operonsi-seed/asset-plan.json")
DEST = Path("D:/OperonSIAssets")
TARGETS = {
    "uniref30_2302.tar.gz",
    "colabfold_envdb_202108.tar.gz",
    "uniref90.fasta.gz",
    "bfd-first_non_consensus_sequences.fasta.gz",
    "pdb70_from_mmcif_latest.tar.gz",
}
CHUNK_MIN = 64 * 1024**2
SAMPLE = 64 * 1024


def chunk_count(size: int) -> int:
    return 1 if size < CHUNK_MIN else min(16, max(4, size // CHUNK_MIN))


def plan_sizes() -> dict[str, int]:
    plan = json.loads(PLAN.read_text(encoding="utf-8"))
    sizes: dict[str, int] = {}
    for entry in plan.get("entries") or []:
        for source in entry.get("sources") or []:
            name = Path(str(source.get("url") or "")).name
            size = int(source.get("size") or 0)
            if name and size > 0:
                sizes[name] = size
    return sizes


def looks_written(path: Path, begin: int, end: int) -> bool:
    if begin >= path.stat().st_size:
        return False
    with path.open("rb") as handle:
        handle.seek(begin)
        head = handle.read(SAMPLE)
        tail_at = max(begin, min(end, path.stat().st_size - 1) - SAMPLE + 1)
        handle.seek(tail_at)
        tail = handle.read(SAMPLE)
    return bool(head) and bool(tail) and any(head) and any(tail)


def fold_duplicates(folder: Path, canonical: Path) -> None:
    pattern = re.compile(r"-\d+(?=(\.[A-Za-z0-9.]+)?$)")
    for candidate in folder.iterdir():
        if not candidate.is_file() or candidate == canonical:
            continue
        if not pattern.search(candidate.name):
            continue
        if candidate.name.replace("-2", "", 1).replace("-3", "", 1) != canonical.name:
            continue
        if candidate.stat().st_size > canonical.stat().st_size:
            candidate.replace(canonical)
            print(f"  folded larger duplicate {candidate.name} -> {canonical.name}")
        else:
            candidate.unlink()
            print(f"  removed duplicate {candidate.name}")
        ledger = folder / ".fetch-chunks" / f"{candidate.name}.json"
        ledger.unlink(missing_ok=True)


def main() -> int:
    sizes = plan_sizes()
    located: dict[str, tuple[Path, int]] = {}
    for path in DEST.rglob("*"):
        if path.is_file() and path.name in TARGETS:
            located.setdefault(path.name, (path, sizes.get(path.name, 0)))
    for name, (path, declared) in sorted(located.items()):
        if declared <= 0:
            print(f"skip {name}: no declared size")
            continue
        fold_duplicates(path.parent, path)
        total = path.stat().st_size
        count = chunk_count(declared)
        step = (declared + count - 1) // count
        done = []
        for index in range(count):
            begin = index * step
            end = min(declared - 1, begin + step - 1)
            if looks_written(path, begin, end):
                done.append(index)
        ledger = path.parent / ".fetch-chunks" / f"{path.name}.json"
        ledger.parent.mkdir(parents=True, exist_ok=True)
        ledger.write_text(json.dumps({"total": declared, "done": sorted(done)}), encoding="utf-8")
        adopted = sum(
            min(declared - i * step, step) for i in done
        )
        print(f"{name}: disk={total/1e9:.2f}GB declared={declared/1e9:.2f}GB "
              f"chunks={count} done={len(done)} adopted≈{adopted/1e9:.2f}GB")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
