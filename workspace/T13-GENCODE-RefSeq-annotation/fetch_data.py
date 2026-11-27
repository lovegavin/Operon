#!/usr/bin/env python3
"""Download the real open datasets for T13-GENCODE-RefSeq-annotation into input/.

datasets.json is the single source of truth: every entry is fetched from its
public URL into input/ and checked for the exact byte count and container magic
recorded there, so a truncated or error-page download fails loudly instead of
being used as data.

    python3 fetch_data.py --dry-run | (no args) | --force

Entries without a "url" are informational (e.g. the not-applicable summary task)
and are skipped, leaving input/ empty. No synthetic substitution is performed.
"""
import argparse
import json
import pathlib
import sys
import urllib.request
import zipfile
import zlib

HERE = pathlib.Path(__file__).resolve().parent
INPUT = HERE / "input"


def load():
    data = json.loads((HERE / "datasets.json").read_text(encoding="utf-8"))
    if isinstance(data, dict):
        data = data.get("datasets", [])
    return [item for item in data if isinstance(item, dict)]


def target_name(item):
    if item.get("filename"):
        return item["filename"]
    return item["url"].rstrip("/").split("/")[-1] or "download.bin"


def check_magic(path, item):
    fmt = (item.get("format") or "").lower()
    with path.open("rb") as handle:
        head = handle.read(8)
    if fmt.endswith("gz"):
        return head[:2] == b"\x1f\x8b"
    if fmt == "bam":
        return head[:4] == b"BAM\x01"
    if fmt == "zip":
        return head[:2] == b"PK"
    if fmt == "pdb":
        return head[:6] in (b"HEADER", b"ATOM  ", b"TITLE ", b"CRYST1")
    return bool(head)


def gzip_ok(path):
    """Stream the whole gzip member so truncation inside the stream is caught."""
    decoder = zlib.decompressobj(31)
    with path.open("rb") as handle:
        while True:
            block = handle.read(1 << 20)
            if not block:
                break
            decoder.decompress(block)
    return decoder.eof


def extract_members(archive, specs):
    ok = True
    for spec in specs:
        if isinstance(spec, dict):
            member = spec["member"]
            dest_name = spec.get("as") or pathlib.PurePosixPath(member).name
        else:
            member = spec
            dest_name = pathlib.PurePosixPath(member).name
        try:
            payload = archive.read(member)
        except KeyError:
            print("   FAILED: zip member missing:", member)
            ok = False
            continue
        dest = INPUT / dest_name
        dest.write_bytes(payload)
        print("   extracted:", dest.name, len(payload))
    return ok


def fetch(item):
    url = item["url"]
    target = INPUT / target_name(item)
    print("[" + str(item.get("format", "?")) + "] " + str(item.get("size", "?")) + "  " + str(item.get("name", target.name)) + "  <- " + url)
    if target.exists():
        got = target.stat().st_size
        expected = item.get("bytes")
        if expected and got != expected:
            print("   incomplete: %s %d != %d bytes, re-downloading" % (target.name, got, expected))
            target.unlink()
        else:
            print("   exists:", target.name, got)
            return True
    tmp = target.with_name(target.name + ".part")
    try:
        with urllib.request.urlopen(url, timeout=1800) as response, tmp.open("wb") as handle:
            while True:
                block = response.read(1 << 20)
                if not block:
                    break
                handle.write(block)
        got = tmp.stat().st_size
        expected = item.get("bytes")
        if expected and got != expected:
            print("   FAILED: size mismatch %d != %d bytes" % (got, expected))
            tmp.unlink()
            return False
        if not check_magic(tmp, item):
            print("   FAILED: magic mismatch (not a real %s file)" % item.get("format"))
            tmp.unlink()
            return False
        fmt = (item.get("format") or "").lower()
        if fmt.endswith("gz") and not gzip_ok(tmp):
            print("   FAILED: gzip stream is truncated")
            tmp.unlink()
            return False
        if fmt == "zip":
            with zipfile.ZipFile(tmp) as archive:
                bad = archive.testzip()
                if bad:
                    print("   FAILED: corrupt zip member", bad)
                    tmp.unlink()
                    return False
                if not extract_members(archive, item.get("extract") or []):
                    tmp.unlink()
                    return False
        tmp.replace(target)
        print("   saved:", target.name, got)
        return True
    except Exception as exc:
        print("   FAILED:", type(exc).__name__, exc)
        if tmp.exists():
            tmp.unlink()
        return False


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--force", action="store_true", help="re-download even if the file exists")
    args = parser.parse_args()
    INPUT.mkdir(exist_ok=True)
    entries = load()
    if not entries:
        print("no datasets listed -> nothing to download (input/ stays empty)")
        return 0
    failed = 0
    for item in entries:
        if not item.get("url"):
            print("[" + str(item.get("format", "n/a")) + "] " + str(item.get("name", "?"))
                  + "  (no url: " + str(item.get("note", "informational")) + ")")
            continue
        if args.dry_run:
            print("[%s] %s  %s  <- %s" % (item.get("format", "?"), item.get("size", "?"),
                                          item.get("name", "?"), item["url"]))
            continue
        if args.force:
            existing = INPUT / target_name(item)
            if existing.exists():
                existing.unlink()
        if not fetch(item):
            failed += 1
    if failed:
        print("%d dataset(s) failed" % failed)
        return 1
    print("all datasets complete")
    return 0


if __name__ == "__main__":
    sys.exit(main())
