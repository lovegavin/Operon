#!/usr/bin/env python3
"""Download the public datasets referenced by datasets.json into input/.

Every file is checked against the exact byte count recorded in datasets.json;
interrupted transfers resume from ``<name>.part`` with an HTTP Range request.
Exit code is 0 only when all datasets are present and complete.
"""
import argparse
import gzip
import json
import os
import sys
import tarfile
import urllib.request

UA = {"User-Agent": "Mozilla/5.0 (compatible; operon-fetch/1.0)"}
CHUNK = 1 << 20
HERE = os.path.dirname(os.path.abspath(__file__))
DATASETS = json.load(open(os.path.join(HERE, "datasets.json"), encoding="utf-8"))


def target_path(outdir, ds):
    name = ds.get("filename") or ds["url"].rstrip("/").split("/")[-1].split("?")[0]
    return os.path.join(outdir, name)


def bgzf_complete_end(path):
    """Return the byte offset just past the last complete BGZF block."""
    size = os.path.getsize(path)
    pos = last = 0
    with open(path, "rb") as fh:
        while pos + 18 <= size:
            fh.seek(pos)
            head = fh.read(18)
            if head[:3] != b"\x1f\x8b\x08" or not (head[3] & 4):
                break
            xlen = int.from_bytes(head[10:12], "little")
            fh.seek(pos + 12)
            extra = fh.read(xlen)
            bsize, i = None, 0
            while i + 4 <= len(extra):
                slen = int.from_bytes(extra[i + 2:i + 4], "little")
                if extra[i] == 66 and extra[i + 1] == 67 and slen == 2:
                    bsize = int.from_bytes(extra[i + 4:i + 6], "little")
                    break
                i += 4 + slen
            if bsize is None:
                break
            nxt = pos + bsize + 1
            if nxt > size:
                break
            last = pos = nxt
    return last


def download(ds, outdir, force):
    dest = target_path(outdir, ds)
    expect = int(ds["bytes"])
    label = os.path.basename(dest)
    if os.path.exists(dest) and not force:
        got = os.path.getsize(dest)
        if got == expect:
            print("   exists: %s %d bytes" % (label, got))
            return
        print("   replacing %s: %d bytes on disk, %d expected" % (label, got, expect))
        os.remove(dest)
    part = dest + ".part"
    have = os.path.getsize(part) if os.path.exists(part) else 0
    if ds.get("tail_bytes") and part and os.path.exists(part) and have == expect:
        os.replace(part, dest)
        print("   exists (tail): %s %d bytes" % (os.path.basename(dest), have))
        return
    if ds.get("tail_bytes") and not (os.path.exists(dest) and not force):
        n = int(ds["tail_bytes"])
        hreq = urllib.request.Request(ds["url"], headers=dict(UA, Range="bytes=0-4000"))
        with urllib.request.urlopen(hreq, timeout=120) as hr:
            header = hr.read().split(b"\n")[0] + b"\n"
        treq = urllib.request.Request(ds["url"], headers=dict(UA, Range="bytes=-%d" % n))
        with urllib.request.urlopen(treq, timeout=300) as tr:
            body = tr.read()
        body = body[body.find(b"\n") + 1:]
        with open(part, "wb") as fh:
            fh.write(header); fh.write(body)
        print("   tail slice: %d bytes of rows + 1 header line" % len(body))
    limit = ds.get("range_bytes")
    if limit and have >= int(limit):
        print("   reslicing from local prefix (%d bytes)" % have)
    else:
        req = urllib.request.Request(ds["url"], headers=UA)
        if limit:
            req.add_header("Range", "bytes=%d-%d" % (have, int(limit) - 1))
        elif have:
            req.add_header("Range", "bytes=%d-" % have)
        if have:
            print("   resuming %s at %d bytes" % (label, have))
        resp = urllib.request.urlopen(req, timeout=180)
        if have and resp.status != 206:
            # Server ignored the Range header: restart in place, never unlink an
            # open .part (that would keep writing to a deleted inode).
            have = 0
            fh = open(part, "wb")
        else:
            fh = open(part, "ab" if have else "wb")
        with resp, fh:
            while True:
                chunk = resp.read(CHUNK)
                if not chunk:
                    break
                fh.write(chunk)
                have += len(chunk)
                if have % (32 * CHUNK) < CHUNK:
                    print("   %s: %.1f MB" % (label, have / 1e6), flush=True)
    got = os.path.getsize(part)
    if limit:
        end = bgzf_complete_end(part)
        if not end:
            raise RuntimeError("no complete BGZF block in %s" % part)
        if end != got:
            with open(part, "r+b") as fh:
                fh.truncate(end)
        got = end
    if ds.get("tar_members"):
        with tarfile.open(part, "r:gz") as tf:
            for member, out_name in ds["tar_members"].items():
                data = tf.extractfile(member).read()
                with open(os.path.join(outdir, out_name), "wb") as dst:
                    dst.write(data)
                print("   extracted: %s %d bytes" % (out_name, len(data)))
        os.remove(part)
        return
    if ds.get("gzip_decode"):
        with gzip.open(part, "rb") as src, open(dest, "wb") as dst:
            dst.write(src.read())
        os.remove(part)
        got = os.path.getsize(dest)
    else:
        os.replace(part, dest)
    if got != expect:
        raise RuntimeError("size mismatch: got %d bytes, datasets.json says %d" % (got, expect))
    print("   saved: %s %d bytes" % (label, got))


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--force", action="store_true", help="re-download even if present")
    ap.add_argument("--dry-run", action="store_true", help="print the plan only")
    args = ap.parse_args()
    outdir = os.path.join(HERE, "input")
    os.makedirs(outdir, exist_ok=True)
    failed = 0
    for ds in DATASETS:
        print("[%-10s] %-10s %s" % (ds.get("format", "?"), ds.get("size", "?"), ds["name"]))
        print("   <- %s" % ds["url"])
        if args.dry_run:
            continue
        try:
            download(ds, outdir, args.force)
        except Exception as exc:  # noqa: BLE001 - report every failure, keep going
            failed += 1
            print("   FAILED: %s %s" % (type(exc).__name__, exc))
    if failed:
        print("%d dataset(s) failed" % failed)
        return 1
    print("all datasets complete")
    return 0


if __name__ == "__main__":
    sys.exit(main())
