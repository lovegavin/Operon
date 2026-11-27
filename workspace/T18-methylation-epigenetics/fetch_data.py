"""Download the real open datasets for T18-methylation-epigenetics into input/.

Reads dataset entries from datasets.json (single source of truth), downloads each
URL into input/ and verifies the container magic bytes. Entries without a "url"
are informational only (e.g. not-applicable tasks) and are skipped.

    python3 fetch_data.py --dry-run | (no args) | --force

No synthetic substitution: failures are reported and the script exits non-zero.
"""
import argparse
import json
import pathlib
import sys
import urllib.request
import zipfile

HERE = pathlib.Path(__file__).resolve().parent
INPUT = HERE / "input"


def load():
    """Return the list of dataset entries from datasets.json."""
    data = json.loads((HERE / "datasets.json").read_text(encoding="utf-8"))
    if isinstance(data, dict):
        data = data.get("datasets", [])
    return [item for item in data if isinstance(item, dict)]


def target_name(item):
    if item.get("filename"):
        return item["filename"]
    return item["url"].rstrip("/").split("/")[-1] or "download.bin"


def check_magic(path, item):
    """Best-effort container check so a truncated or HTML download is not silent."""
    fmt = (item.get("format") or "").lower()
    head = path.open("rb").read(8)
    if fmt.endswith("gz"):
        return head[:2] == b"\\x1f\\x8b"
    if fmt == "bam":
        return head[:4] == b"BAM\\x01"
    if fmt == "zip":
        return head[:2] == b"PK"
    if fmt == "pdb":
        return head[:6] in (b"HEADER", b"ATOM  ", b"TITLE ", b"CRYST1")
    return True


def fetch(item):
    url = item["url"]
    target = INPUT / target_name(item)
    print("[" + item.get("format", "?") + "] " + str(item.get("size", "?")) + "  " + item["name"] + "  <- " + url)
    if target.exists():
        print("   exists:", target.name, target.stat().st_size)
        return True
    tmp = target.with_name(target.name + ".part")
    try:
        with urllib.request.urlopen(url, timeout=1800) as response, tmp.open("wb") as handle:
            while chunk := response.read(1 << 20):
                handle.write(chunk)
        if not check_magic(tmp, item):
            print("   FAILED: magic mismatch (not a real", item.get("format"), "file)")
            tmp.unlink()
            return False
        tmp.replace(target)
        print("   saved:", target.name, target.stat().st_size)
        for member in item.get("extract", []) or []:
            with zipfile.ZipFile(target) as archive:
                archive.extract(member, INPUT)
            extracted = INPUT / member
            print("   extracted:", extracted.name, extracted.stat().st_size)
        return True
    except Exception as exc:  # noqa: BLE001
        print("   FAILED:", type(exc).__name__, exc)
        if tmp.exists():
            tmp.unlink()
        return False


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args()
    INPUT.mkdir(exist_ok=True)
    entries = load()
    if not entries:
        print("no datasets listed -> nothing to download (input/ stays empty)")
        return 0
    failed = 0
    for item in entries:
        if not item.get("url"):
            print("[" + item.get("format", "n/a") + "] " + str(item.get("name", "?")) + "  (no url: " + str(item.get("note", "informational")) + ")")
            continue
        if args.dry_run:
            print("[" + item.get("format", "?") + "] " + str(item.get("size", "?")) + "  " + item["name"] + "  <- " + item["url"])
            continue
        if args.force:
            existing = INPUT / target_name(item)
            if existing.exists():
                existing.unlink()
        if not fetch(item):
            failed += 1
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
