"""Download the real open datasets for T09-MicrobiomeHD into input/.

python fetch_data.py --dry-run | (no args) | --force

The file list comes from datasets.json: add an entry there, never inline a URL
here. No synthetic substitution: failures are reported and the script exits
non-zero.
"""
import argparse
import json
import pathlib
import sys
import urllib.request

HERE = pathlib.Path(__file__).resolve().parent
INPUT = HERE / "input"


def load() -> list[dict]:
    data = json.loads((HERE / "datasets.json").read_text(encoding="utf-8"))
    if not isinstance(data, list) or not data:
        raise SystemExit("datasets.json must be a non-empty list of dataset entries")
    return data


def target_name(item: dict) -> str:
    url = item["url"]
    stem = item.get("filename") or url.rstrip("/").split("/")[-1].split("?")[0]
    return stem or item["name"].replace(" ", "_")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args()
    INPUT.mkdir(exist_ok=True)
    failed = 0
    for item in load():
        url = item["url"]
        target = INPUT / target_name(item)
        print(f"[{item['format']:10s}] {item['size']:10s} {item['name']}  <- {url}")
        if args.dry_run:
            continue
        if target.exists() and not args.force:
            print("   exists:", target.name, target.stat().st_size)
            continue
        try:
            with urllib.request.urlopen(url, timeout=600) as response, open(target, "wb") as handle:
                while chunk := response.read(1 << 20):
                    handle.write(chunk)
            print("   saved:", target.name, target.stat().st_size)
        except Exception as exc:  # noqa: BLE001
            failed += 1
            print("   FAILED:", type(exc).__name__, exc)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
