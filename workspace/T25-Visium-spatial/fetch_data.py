"""Download the real open datasets for T25 into input/.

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
  "name": "10x Visium 表达矩阵 (squidpy 真实切片)",
  "url": "https://raw.githubusercontent.com/scverse/squidpy/main/tests/_data/filtered_feature_bc_matrix.h5",
  "format": "H5",
  "size": "36 KB",
  "license": "10x Genomics public dataset",
  "citation": "squidpy tests/_data (Space Ranger 输出)",
  "filename": "visium_filtered_feature_bc_matrix.h5",
  "note": "真实 Space Ranger filtered_feature_bc_matrix（HDF5，matrix/barcodes/features）；10x 官方 CDN 对本次网络 403，改用 squidpy 仓库随源码分发的同一 Space Ranger 输出切片。"
 },
 {
  "name": "Visium 组织坐标",
  "url": "https://raw.githubusercontent.com/scverse/squidpy/main/tests/_data/spatial/tissue_positions_list.csv",
  "format": "CSV",
  "size": "3.7 KB",
  "license": "10x Genomics public dataset",
  "citation": "squidpy tests/_data",
  "filename": "visium_tissue_positions_list.csv",
  "note": "真实 spot 坐标：barcode,in_tissue,array_row,array_col,pxl_row_in_fullres,pxl_col_in_fullres。"
 },
 {
  "name": "Visium 缩放系数",
  "url": "https://raw.githubusercontent.com/scverse/squidpy/main/tests/_data/spatial/scalefactors_json.json",
  "format": "JSON",
  "size": "179 B",
  "license": "10x Genomics public dataset",
  "citation": "squidpy tests/_data",
  "filename": "visium_scalefactors_json.json",
  "note": "spot_diameter_fullres=89.43，tissue_hires_scalef=0.150015，tissue_lowres_scalef=0.0450045。"
 },
 {
  "name": "Visium 高分辨率 H&E",
  "url": "https://raw.githubusercontent.com/scverse/squidpy/main/tests/_data/spatial/tissue_hires_image.png",
  "format": "PNG",
  "size": "20 KB",
  "license": "10x Genomics public dataset",
  "citation": "squidpy tests/_data",
  "filename": "visium_tissue_hires_image.png",
  "note": "2000x2000 RGBA 真实组织切片图像。"
 },
 {
  "name": "Visium 低分辨率 H&E",
  "url": "https://raw.githubusercontent.com/scverse/squidpy/main/tests/_data/spatial/tissue_lowres_image.png",
  "format": "PNG",
  "size": "518 KB",
  "license": "10x Genomics public dataset",
  "citation": "squidpy tests/_data",
  "filename": "visium_tissue_lowres_image.png",
  "note": "600x600 RGBA，用于叠加 spot 位置作图。"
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
