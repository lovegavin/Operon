#!/usr/bin/env python
"""Drop the hole-riddled big partials and mirror duplicates, reset fetch state."""
from __future__ import annotations

import json
import os
from pathlib import Path

DEST = Path("D:/OperonSIAssets")
STATE = DEST / ".fetch-state.json"
BIG = {
    "uniref30_2302.tar.gz",
    "colabfold_envdb_202108.tar.gz",
    "uniref90.fasta.gz",
    "bfd-first_non_consensus_sequences.fasta.gz",
    "pdb70_from_mmcif_latest.tar.gz",
}


def du(path: Path) -> int:
    try:
        return os.statvfs(path).f_bavail * os.statvfs(path).f_frsize
    except AttributeError:
        import shutil
        return shutil.disk_usage(path).free


before = du(DEST)
state = json.loads(STATE.read_text(encoding="utf-8")) if STATE.exists() else {"files": {}}
files = state.setdefault("files", {})
removed = []
for key in list(files):
    name = Path(key).name
    if name in BIG or any(name == big.replace(".tar.gz", f"-{n}.tar.gz").replace(".gz", f"-{n}.gz") for big in BIG for n in (2, 3)):
        files.pop(key, None)
        removed.append(name)
for path in DEST.rglob("*"):
    if not path.is_file():
        continue
    if path.name in BIG:
        path.unlink()
        (path.parent / ".fetch-chunks" / f"{path.name}.json").unlink(missing_ok=True)
for path in list(DEST.rglob("*-[23].*")):
    twin = path.with_name(path.name.replace("-2", "", 1).replace("-3", "", 1))
    if twin.exists() and path.is_file():
        path.unlink()
        files.pop(path.as_posix(), None)
samples = DEST / ".fetch-samples.jsonl"
samples.unlink(missing_ok=True)
state["bytes_done"] = 0
state["updated_at"] = "2026-12-14T00:00:00Z"
STATE.write_text(json.dumps(state, indent=2), encoding="utf-8")
after = du(DEST)
print(f"removed state entries: {removed}")
print(f"free before={before/1e9:.1f}GB after={after/1e9:.1f}GB delta={(after-before)/1e9:+.1f}GB")
print(f"remaining state files: {len(files)}")
