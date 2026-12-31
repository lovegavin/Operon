"""Format-level validation of fetched seed assets.

Reports per-file status so we know which bytes on disk are trustworthy.
"""
from __future__ import annotations

import gzip
import json
import lzma
import pathlib
import tarfile
import time
import zipfile

BASE = pathlib.Path("D:/OperonSIAssets")
PLAN = pathlib.Path("C:/OperonSITrial/root-gw54/data/libraries/operonsi-seed/0.0.0/operonsi_library/operonsi-seed/asset-plan.json")
REPORT = BASE / "validate-report.json"
LOG = BASE / "validate-report.log"

ZERO_BLOCKS = 64


def sample_is_zero(path: pathlib.Path) -> bool:
    size = path.stat().st_size
    if size == 0:
        return True
    with path.open("rb") as handle:
        for index in range(ZERO_BLOCKS):
            offset = int(size * (index + 0.5) / ZERO_BLOCKS) // 4096 * 4096
            handle.seek(offset)
            block = handle.read(4096)
            if block.strip(b"\x00"):
                return False
    return True


def drain(stream) -> int:
    total = 0
    while True:
        piece = stream.read(8 * 1024 * 1024)
        if not piece:
            return total
        total += len(piece)


def check_gzip(path: pathlib.Path) -> str:
    with gzip.open(path, "rb") as handle:
        drain(handle)
    return "gzip-ok"


def check_tar_gz(path: pathlib.Path) -> str:
    with tarfile.open(path, "r:gz") as archive:
        for member in archive:
            if member.isfile():
                archive.extractfile(member).read()
    return "tar.gz-ok"


def check_tar_xz(path: pathlib.Path) -> str:
    with tarfile.open(path, "r:xz") as archive:
        for member in archive:
            if member.isfile():
                archive.extractfile(member).read()
    return "tar.xz-ok"


def check_tar(path: pathlib.Path) -> str:
    with tarfile.open(path, "r:") as archive:
        for member in archive:
            if member.isfile():
                archive.extractfile(member).read()
    return "tar-ok"


def check_zip(path: pathlib.Path) -> str:
    bad = zipfile.ZipFile(path).testzip()
    if bad:
        raise ValueError(f"zip member corrupt: {bad}")
    return "zip-ok"


def check_text(path: pathlib.Path) -> str:
    with path.open("rb") as handle:
        head = handle.read(65536)
    if not head:
        raise ValueError("empty file")
    head.decode("utf-8", "replace")
    return "text-ok"


def check_fasta(path: pathlib.Path) -> str:
    with path.open("rb") as handle:
        head = handle.read(4096)
    if not head.startswith(b">"):
        raise ValueError("not a FASTA (missing >)")
    return "fasta-ok"


def check_python(path: pathlib.Path) -> str:
    compile(path.read_text("utf-8"), str(path), "exec")
    return "python-ok"


def check_h5(path: pathlib.Path) -> str:
    import h5py  # noqa: PLC0415

    with h5py.File(path, "r") as handle:
        keys = list(handle.keys())
    if not keys:
        raise ValueError("empty HDF5")
    return "h5-ok"


CHECKERS = [
    ("tar.gz", check_tar_gz),
    ("tar.xz", check_tar_xz),
    (".gz", check_gzip),
    ("tar", check_tar),
    ("zip", check_zip),
    ("py", check_python),
    ("fa.gz", check_gzip),
    ("fasta", check_fasta),
    ("fa", check_fasta),
    ("h5", check_h5),
]


def pick_checker(name: str):
    lowered = name.lower()
    for suffix, checker in CHECKERS:
        if lowered.endswith(suffix):
            return checker
    return check_text


def main() -> int:
    plan = json.loads(PLAN.read_text("utf-8"))
    rows = []
    start = time.time()
    with LOG.open("a", encoding="utf-8") as log:
        log.write(f"\n== validation {time.strftime('%FT%TZ', time.gmtime())}\n")
        seen = set()
        for entry in plan["entries"]:
            for source in entry.get("sources") or []:
                name = source.get("path") or source["url"].rsplit("/", 1)[-1]
                path = BASE / entry["id"] / name
                key = str(path)
                if key in seen or not path.exists():
                    continue
                seen.add(key)
                declared = int(source.get("size") or 0)
                size = path.stat().st_size
                row = {"entry": entry["id"], "file": name, "size": size, "declared": declared}
                if sample_is_zero(path):
                    row.update(status="corrupt", reason="zero-filled samples")
                else:
                    checker = pick_checker(name)
                    try:
                        detail = checker(path)
                        row.update(status="ok", reason=detail)
                    except Exception as error:  # noqa: BLE001 - report, never stop the sweep
                        row.update(status="corrupt", reason=f"{type(error).__name__}: {str(error)[:120]}")
                rows.append(row)
                line = f"{row['status'].upper():8} {row['size']/1e9:8.2f}GB {row['entry']}/{name} :: {row['reason']}"
                print(line, flush=True)
                log.write(line + "\n")
    report = {
        "checked_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "elapsed_s": round(time.time() - start, 1),
        "files": len(rows),
        "ok_bytes": sum(r["size"] for r in rows if r["status"] == "ok"),
        "corrupt_bytes": sum(r["size"] for r in rows if r["status"] == "corrupt"),
        "rows": rows,
    }
    REPORT.write_text(json.dumps(report, indent=1), encoding="utf-8")
    print(json.dumps({k: report[k] for k in ("files", "ok_bytes", "corrupt_bytes", "elapsed_s")}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
