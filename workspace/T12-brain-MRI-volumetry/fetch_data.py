"""Download the real open datasets for T12-brain-MRI-volumetry into input/.

python fetch_data.py --dry-run | (no args) | --force

Every URL below was verified to answer HTTP 200/206 with a non-HTML body.
Downloads resume from a partial file, are checked against the server's
Content-Length, and any failure makes the script exit non-zero.
No synthetic or placeholder data is produced.
"""
import argparse
import os
import pathlib
import sys
import urllib.request

HERE = pathlib.Path(__file__).resolve().parent
INPUT = HERE / "input"
DATASETS = [
 {
  "name": "MNI152NLin6Asym T1w template (2 mm)",
  "url": "https://templateflow.s3.amazonaws.com/tpl-MNI152NLin6Asym/tpl-MNI152NLin6Asym_res-02_T1w.nii.gz",
  "format": "NIfTI",
  "size": "9 MB",
  "license": "CC0 / TemplateFlow",
  "citation": "Mazziotta et al. 2001, NeuroImage 13:S1",
  "note": "Substitute for the neurospin GitHub copy (404): this is the MNI152 T1w template in NIfTI from TemplateFlow's public S3 bucket."
 },
 {
  "name": "MNI152NLin2009cAsym T1w template (2 mm)",
  "url": "https://templateflow.s3.amazonaws.com/tpl-MNI152NLin2009cAsym/tpl-MNI152NLin2009cAsym_res-02_T1w.nii.gz",
  "format": "NIfTI",
  "size": "1.8 MB",
  "license": "CC0 / TemplateFlow",
  "citation": "Fonov et al. 2011, NeuroImage 54:313"
 }
]


def _download(item: dict) -> pathlib.Path:
    url = item["url"]
    name = item.get("filename") or url.rstrip("/").split("/")[-1].split("?")[0]
    target = INPUT / name
    tmp = INPUT / (name + ".part")
    have = tmp.stat().st_size if tmp.exists() else 0
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    if have:
        req.add_header("Range", f"bytes={have}-")
    with urllib.request.urlopen(req, timeout=300) as response:
        total = response.headers.get("Content-Length")
        status = getattr(response, "status", 200)
        if have and status == 200:          # server ignored Range: start over
            have = 0
        mode = "ab" if have else "wb"
        with open(tmp, mode) as handle:
            while chunk := response.read(1 << 20):
                handle.write(chunk)
    got = tmp.stat().st_size
    if total is not None and status == 206:
        expected = have + int(total)
    else:
        expected = int(total) if total is not None else got
    if expected and got != expected:
        raise IOError(f"size mismatch: got {got} bytes, server said {expected}")
    tmp.replace(target)
    return target


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args()
    INPUT.mkdir(exist_ok=True)
    failed = 0
    for item in DATASETS:
        print(f"[{item['format']:10s}] {item['size']:10s} {item['name']}  <- {item['url']}")
        if args.dry_run:
            continue
        name = item.get("filename") or item["url"].rstrip("/").split("/")[-1].split("?")[0]
        target = INPUT / name
        if target.exists() and not args.force:
            print("   exists:", target.name, target.stat().st_size)
            continue
        try:
            saved = _download(item)
            print("   saved:", saved.name, saved.stat().st_size)
        except Exception as exc:  # noqa: BLE001
            failed += 1
            print("   FAILED:", type(exc).__name__, exc)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
