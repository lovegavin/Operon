#!/usr/bin/env python3
"""Download the public datasets referenced by datasets.json into input/.

Every file is checked against the exact byte count recorded in datasets.json;
interrupted transfers resume from ``<name>.part`` with an HTTP Range request.
Exit code is 0 only when all datasets are present and complete.
"""
import argparse
import json
import os
import sys
import tarfile
import urllib.request

UA = {"User-Agent": "Mozilla/5.0 (compatible; operon-fetch/1.0)"}
CHUNK = 1 << 20
HERE = os.path.dirname(os.path.abspath(__file__))
DATASETS = json.load(open(os.path.join(HERE, "datasets.json"), encoding="utf-8"))


def fetch_to(url, dest, expect):
    part = dest + ".part"
    have = os.path.getsize(part) if os.path.exists(part) else 0
    if have > expect:
        os.remove(part)
        have = 0
    req = urllib.request.Request(url, headers=UA)
    if have:
        req.add_header("Range", "bytes=%d-" % have)
        print("   resuming %s at %d bytes" % (os.path.basename(dest), have))
    resp = urllib.request.urlopen(req, timeout=180)
    if have and resp.status != 206:
        have = 0
        fh = open(part, "wb")
    else:
        fh = open(part, "ab" if have else "wb")
    with resp, fh:
        while True:
            block = resp.read(CHUNK)
            if not block:
                break
            fh.write(block)
    got = os.path.getsize(part)
    if got != expect:
        raise RuntimeError("size mismatch: got %d bytes, datasets.json says %d" % (got, expect))
    os.replace(part, dest)
    print("   saved: %s %d bytes" % (os.path.basename(dest), got))


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()
    outdir = os.path.join(HERE, "input")
    os.makedirs(outdir, exist_ok=True)
    failed = 0
    for ds in DATASETS:
        print("[%s] %s %s" % (ds.get("format", "?"), ds.get("size", "?"), ds["name"]))
        print("   <- %s" % ds["url"])
        members = ds.get("members")
        try:
            if members:
                missing = [(m, o, n) for m, (o, n) in members.items()
                           if not (os.path.exists(os.path.join(outdir, o)) and
                                   os.path.getsize(os.path.join(outdir, o)) == n)]
                if not missing:
                    print("   exists: %d extracted member file(s)" % len(members))
                    continue
                tar_bytes = int(ds["tar_bytes"])
                tmp = os.path.join(outdir, ds["filename"])
                if args.dry_run:
                    print("   would download %d bytes and extract %d files" % (tar_bytes, len(members)))
                    continue
                fetch_to(ds["url"], tmp, tar_bytes)
                with tarfile.open(tmp, "r:gz") as tf:
                    for member, (out_name, n) in members.items():
                        data = tf.extractfile(member).read()
                        if len(data) != n:
                            raise RuntimeError("member %s: got %d bytes, expected %d" % (member, len(data), n))
                        with open(os.path.join(outdir, out_name), "wb") as dst:
                            dst.write(data)
                        print("   extracted: %s %d bytes" % (out_name, len(data)))
                os.remove(tmp)
                continue
            dest = os.path.join(outdir, ds.get("filename") or ds["url"].rstrip("/").split("/")[-1].split("?")[0])
            expect = int(ds["bytes"])
            if os.path.exists(dest) and os.path.getsize(dest) == expect:
                print("   exists: %s %d bytes" % (os.path.basename(dest), expect))
                continue
            if os.path.exists(dest):
                os.remove(dest)
            if args.dry_run:
                print("   would download %d bytes" % expect)
                continue
            fetch_to(ds["url"], dest, expect)
        except Exception as exc:  # noqa: BLE001
            print("FAILED: %s %s" % (type(exc).__name__, exc))
            failed += 1
    if failed:
        print("%d dataset(s) failed" % failed)
        return 1
    print("all datasets complete")
    return 0


if __name__ == "__main__":
    sys.exit(main())
