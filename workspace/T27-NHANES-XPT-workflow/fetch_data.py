"""Download the real open datasets for T27 into input/.

python fetch_data.py --dry-run | (no args) | --force
No synthetic substitution: failures are reported and the script exits non-zero.
Every entry is a real public file; the URL was checked (HTTP 200/206, not an HTML
error page) before it was written here. Success and failure lines are appended to
logs/fetch.log with byte counts and sha256 prefixes.
"""
import argparse
import datetime
import hashlib
import json
import pathlib
import sys
import urllib.request

HERE = pathlib.Path(__file__).resolve().parent
INPUT = HERE / "input"
LOG = HERE / "logs" / "fetch.log"
DATASETS = [
 {
  "name": "NHANES DEMO_J (人口学)",
  "url": "https://wwwn.cdc.gov/Nchs/Data/Nhanes/Public/2017/DataFiles/DEMO_J.xpt",
  "format": "XPT",
  "size": "3.4 MB",
  "license": "public domain",
  "citation": "CDC NHANES 2017-2018",
  "note": "RIDAGEYR、RIAGENDR、RIDRETH3、INDFMPIR、WTMEC2YR 等合并键与权重列。"
 },
 {
  "name": "NHANES BMX_J (体格测量)",
  "url": "https://wwwn.cdc.gov/Nchs/Data/Nhanes/Public/2017/DataFiles/BMX_J.xpt",
  "format": "XPT",
  "size": "1.5 MB",
  "license": "public domain",
  "citation": "CDC NHANES 2017-2018",
  "note": "BMXBMI、BMXWT、BMXHT、BMXWAIST。"
 },
 {
  "name": "NHANES PAQ_J (体力活动)",
  "url": "https://wwwn.cdc.gov/Nchs/Data/Nhanes/Public/2017/DataFiles/PAQ_J.xpt",
  "format": "XPT",
  "size": "0.8 MB",
  "license": "public domain",
  "citation": "CDC NHANES 2017-2018",
  "note": "PAQ605/PAQ620/PAQ635 等活动分组变量。"
 }
]


def _log(message):
    LOG.parent.mkdir(exist_ok=True)
    stamp = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    with LOG.open("a", encoding="utf-8") as handle:
        handle.write(f"{stamp} {message}\n")


def _is_html(head):
    low = head[:2048].lower()
    return b"<html" in low or b"<!doctype html" in low


def _fetch(url, target, range_bytes=None):
    request = urllib.request.Request(url)
    if range_bytes:
        request.add_header("Range", f"bytes=0-{range_bytes - 1}")
    with urllib.request.urlopen(request, timeout=300) as response, open(target, "wb") as handle:
        head = b""
        total = 0
        while chunk := response.read(1 << 20):
            handle.write(chunk)
            total += len(chunk)
            head = (head + chunk)[:2048]
            if range_bytes and total >= range_bytes:
                break
    if range_bytes and total > range_bytes:
        data = target.read_bytes()[:range_bytes]
        cut = data.rfind(b"\n")
        target.write_bytes(data[: cut + 1] if cut > 0 else data)
    return head


def _convert_xpt():
    """Convert every downloaded SAS transport file to CSV beside it.

    The catalog has no .xpt reader, so the task materialises CSV with pandas and
    the pipeline reads that CSV through CsvReader. The .xpt original is kept.
    """
    try:
        import pandas as pd
    except ImportError as error:  # pragma: no cover - environment problem
        raise SystemExit(f"pandas is required to convert SAS transport files: {error}") from error
    frames = {}
    for source in sorted(INPUT.glob("*.xpt")):
        target = source.with_suffix(".csv")
        if target.exists() and not getattr(_convert_xpt, "force", False):
            print("   converted exists:", target.name)
            _log(f"OK   exists      {target.stat().st_size:>10}  {target.name}  <- {source.name}")
            frames[source.name] = target
            continue
        try:
            frame = pd.read_sas(source, format="xport")
            frame.to_csv(target, index=False)
            print("   converted:", source.name, "->", target.name, len(frame), "rows")
            _log(f"OK   converted   {target.stat().st_size:>10}  {target.name}  <- {source.name} rows={len(frame)}")
            frames[source.name] = target
        except Exception as exc:  # noqa: BLE001
            _log(f"FAIL convert {type(exc).__name__}: {exc}  <- {source.name}")
            raise
    return frames

def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args()
    INPUT.mkdir(exist_ok=True)
    if not args.dry_run:
        LOG.parent.mkdir(exist_ok=True)
        _log(f"--- {pathlib.Path(__file__).parent.name} start ({len(DATASETS)} items)")
    failed = 0
    for item in DATASETS:
        if item.get("not_applicable"):
            print(f"[{item['format']:10s}] {item['size']:10s} {item['name']}  <- no download (not applicable)")
            if not args.dry_run:
                _log(f"NA   not-applicable  {item['name']}")
            continue
        url = item["url"]
        name = item.get("filename") or url.rstrip("/").split("/")[-1].split("?")[0]
        target = INPUT / name
        print(f"[{item['format']:10s}] {item['size']:10s} {item['name']}  <- {url}")
        if args.dry_run:
            continue
        if target.exists() and not args.force:
            size = target.stat().st_size
            print("   exists:", target.name, size)
            _log(f"OK   exists      {size:>10}  {target.name}")
            continue
        try:
            head = _fetch(url, target, item.get("range_bytes"))
            size = target.stat().st_size
            if size == 0:
                raise ValueError("empty file")
            if _is_html(head):
                raise ValueError("server returned an HTML page, not the data file")
            digest = hashlib.sha256(target.read_bytes()).hexdigest()[:16]
            print("   saved:", target.name, size)
            _log(f"OK   saved       {size:>10}  sha256:{digest}  {target.name}  <- {url}")
        except Exception as exc:  # noqa: BLE001
            failed += 1
            if target.exists() and target.stat().st_size == 0:
                target.unlink()
            print("   FAILED:", type(exc).__name__, exc)
            _log(f"FAIL {type(exc).__name__}: {exc}  <- {url}")
    if not args.dry_run:
        _log(f"--- done: {len(DATASETS) - failed}/{len(DATASETS)} ok, {failed} failed")
        if failed == 0:
            _convert_xpt.force = args.force
            try:
                converted = _convert_xpt()
            except Exception as exc:  # noqa: BLE001
                print("   FAILED converting SAS transport files:", type(exc).__name__, exc)
                return 1
            print("   converted:", len(converted), "SAS files -> CSV")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
