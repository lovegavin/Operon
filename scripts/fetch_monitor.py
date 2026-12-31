#!/usr/bin/env python
"""Log fetch throughput and per-asset progress every 10 minutes."""
from __future__ import annotations

import json
import subprocess
import sys
import time
from pathlib import Path

RAW = Path(r"D:/OperonSIAssets")
LOG = RAW / "progress.log"
BIG = {
    "uniref30_2302.tar.gz": "colabfold_msa",
    "colabfold_envdb_202108.tar.gz": "colabfold_msa",
    "uniref90.fasta.gz": "alphafold2",
    "pdb70_from_mmcif_latest.tar.gz": "alphafold2",
    "bfd-first_non_consensus_sequences.fasta.gz": "alphafold2",
    "UniRef30_2023_02_hhsuite.tar.gz": "alphafold2",
    "mgy_clusters.fa.gz": "alphafold2",
}


def nic_total() -> int:
    out = subprocess.run(
        ["powershell.exe", "-NoLogo", "-NoProfile", "-Command",
         "$a=Get-NetAdapterStatistics | Measure-Object -Property ReceivedBytes -Sum; $a.Sum"],
        capture_output=True, text=True, timeout=30)
    return int(out.stdout.strip().splitlines()[-1])


def main() -> int:
    state = json.loads((RAW / ".fetch-state.json").read_text(encoding="utf-8"))
    files = state.get("files") or {}
    done = sum(1 for v in files.values() if v.get("status") == "done")
    disk = subprocess.run(["df", "-h", "/d"], capture_output=True, text=True).stdout.splitlines()[-1]
    lines = [f"{time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())} files_done={done}/{len(files)}"]
    for entry, name in BIG.items():
        path = RAW / entry / name
        if path.exists():
            lines.append(f"  {name}: {path.stat().st_size/1e9:.2f}GB")
    lines.append(f"  disk: {disk}")
    LOG.open("a", encoding="utf-8").write("\n".join(lines) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
