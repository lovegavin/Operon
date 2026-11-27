"""Download the real open datasets for T24 into input/.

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
  "name": "流式细胞术 FCS (flowCore 测试数据)",
  "url": "https://raw.githubusercontent.com/RGLab/flowCore/master/inst/extdata/0877408774.B08",
  "format": "FCS",
  "size": "159 KB",
  "license": "flowCore/Bioconductor package data",
  "citation": "RGLab flowCore inst/extdata",
  "filename": "0877408774_B08.fcs",
  "note": "FCS 2.0 真实采集文件（原文件名无扩展名，下载后补 .fcs），FSC/SSC/FL1/FL2/FL3 五参数。"
 },
 {
  "name": "PhysioNet EEG EDF (S001R01)",
  "url": "https://physionet.org/files/eegmmidb/1.0.0/S001/S001R01.edf",
  "format": "EDF",
  "size": "1.2 MB",
  "license": "ODC-BY 1.0",
  "citation": "Schalk et al. 2009, IEEE TBME 56:2035",
  "note": "真实 64 通道 EEG 记录（160 Hz，约 61 秒，开眼静息态）。"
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
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
