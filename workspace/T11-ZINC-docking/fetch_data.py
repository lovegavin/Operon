"""Download the real open datasets for T11-ZINC-docking into input/.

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
  "name": "PDB 1IEP (Abl kinase / imatinib complex)",
  "url": "https://files.rcsb.org/download/1IEP.pdb",
  "format": "PDB",
  "size": "435 KB",
  "license": "PDB CC0",
  "citation": "Nagar et al. 2002, Cancer Res 62:4236"
 },
 {
  "name": "ZINC 250k drug-like SMILES",
  "url": "https://raw.githubusercontent.com/the-matter-lab/chemical_vae/main/models/zinc/250k_rndm_zinc_drugs_clean_3.csv",
  "format": "SMILES",
  "size": "22 MB",
  "license": "ZINC academic",
  "citation": "Irwin & Shoichet 2005, J Chem Inf Model 45:177",
  "note": "ZINC250k subset (250,000 molecules) from the chemical_vae repository, which moved from aspuru-guzik-group to the-matter-lab; the old 250k_rndm_zinc_drugs_clean_5.txt path now returns 404."
 },
 {
  "name": "RDKit NCI 5k SMILES",
  "url": "https://raw.githubusercontent.com/rdkit/rdkit/master/Data/NCI/first_5K.smi",
  "format": "SMILES",
  "size": "190 KB",
  "license": "BSD-3-Clause",
  "citation": "RDKit"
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
