"""Verify that the published release assets match the locally built files.

The release workstation can only reach GitHub through the relay proxy, so this
script reuses `scripts/release_proxy/publish_release.py` (token discovery,
proxy configuration, HTTPS CONNECT) and compares the SHA-256 that GitHub
serves for each asset with the digest of the local file.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import sys
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
RELEASE_PROXY = SCRIPT_DIR / "release_proxy" / "publish_release.py"


def load_publisher():
    spec = importlib.util.spec_from_file_location("operonsi_publish_release", RELEASE_PROXY)
    if spec is None or spec.loader is None:
        raise SystemExit(f"cannot load {RELEASE_PROXY}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def parse_sums(text: str) -> dict[str, str]:
    """Return {file name: sha256} from a SHA256SUMS.txt body."""
    expected: dict[str, str] = {}
    for line in text.splitlines():
        parts = line.split()
        if len(parts) >= 2:
            expected[parts[-1]] = parts[0]
    return expected


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--tag", required=True, help="release tag, e.g. v5.12.57")
    parser.add_argument("--assets", type=Path, default=None, help="directory with the local release files; omit to check the downloaded bytes against SHA256SUMS.txt")
    parser.add_argument("--repo", default=None)
    parser.add_argument("--direct", action="store_true")
    parser.add_argument("--json", type=Path)
    parser.add_argument("--allow-missing", action="store_true", help="ignore assets absent from the release")
    parser.add_argument("--download", type=Path, default=None,
                        help="write the published bytes into this directory and verify the downloaded file")
    args = parser.parse_args()
    publisher = load_publisher()
    try:
        token = publisher.read_token(None)
        proxy = None if args.direct else publisher.Proxy.load(None)
    except publisher.ConfigError as error:
        print(f"configuration error: {error}", file=sys.stderr)
        return 2
    client = publisher.Client(token, proxy, args.repo or publisher.DEFAULT_REPO)
    release = client.release_by_tag(args.tag)
    if release is None:
        print(f"release {args.tag} was not found", file=sys.stderr)
        return 1
    published = {asset["name"]: asset for asset in client.assets(release["id"])}
    if args.tag.startswith("studio-v"):
        try:
            publisher.check_channel(args.tag, published)
            if args.assets is not None:
                publisher.check_batch(args.tag, [p for p in args.assets.iterdir() if p.is_file()])
        except publisher.ConfigError as error:
            print(error, file=sys.stderr)
            return 1
    report: dict = {"tag": args.tag, "release_id": release["id"], "assets": [], "passed": False}
    if args.assets is None:
        if args.download is None:
            print("--download is required when --assets is omitted", file=sys.stderr)
            return 2
        args.download.mkdir(parents=True, exist_ok=True)
        for name in sorted(published):
            asset = published[name]
            destination = args.download / name
            entry = {"name": name, "bytes": asset.get("size")}
            try:
                entry["downloaded_sha256"] = client.download_digest(asset, destination)
                entry["downloaded_bytes"] = destination.stat().st_size
            except Exception as error:  # noqa: BLE001 - report transport failures verbatim
                entry["state"] = "error"
                entry["error"] = f"{type(error).__name__}: {error}"
                report["assets"].append(entry)
                continue
            report["assets"].append(entry)
        sums_file = args.download / "SHA256SUMS.txt"
        expected: dict[str, str] = {}
        if sums_file.is_file():
            expected = parse_sums(sums_file.read_text(encoding="utf-8"))
        if args.tag.startswith("studio-v") and all("downloaded_sha256" in e for e in report["assets"]):
            try:
                publisher.check_batch(args.tag, [args.download / name for name in published])
            except publisher.ConfigError as error:
                print(error, file=sys.stderr)
                return 1
        for entry in report["assets"]:
            entry["expected_sha256"] = expected.get(entry["name"])
            if entry.get("state") == "error":
                continue
            if entry["name"] == "SHA256SUMS.txt":
                entry["state"] = "reference"
                continue
            entry["state"] = "match" if expected.get(entry["name"]) == entry.get("downloaded_sha256") else "mismatch"
        report["reference"] = "SHA256SUMS.txt" if expected else None
        report["passed"] = bool(report["assets"]) and bool(expected) and all(
            entry["state"] in {"match", "reference"} for entry in report["assets"])
        text = json.dumps(report, ensure_ascii=False, indent=2)
        print(text)
        if args.json:
            args.json.parent.mkdir(parents=True, exist_ok=True)
            args.json.write_text(text, encoding="utf-8")
        return 0 if report["passed"] else 1
    for path in sorted(item for item in args.assets.iterdir() if item.is_file()):
        entry = {"name": path.name, "bytes": path.stat().st_size, "local_sha256": sha256_file(path)}
        asset = published.get(path.name)
        if asset is None:
            entry["state"] = "missing" if not args.allow_missing else "ignored"
        else:
            try:
                destination = None
                if args.download is not None:
                    args.download.mkdir(parents=True, exist_ok=True)
                    destination = args.download / path.name
                entry["remote_sha256"] = client.download_digest(asset, destination)
                if destination is not None:
                    entry["downloaded_bytes"] = destination.stat().st_size if destination.is_file() else 0
                    entry["downloaded_sha256"] = sha256_file(destination) if destination.is_file() else None
                    entry["download_matches_local"] = entry["downloaded_sha256"] == entry["local_sha256"]
                    entry["state"] = "match" if entry["download_matches_local"] else "mismatch"
                else:
                    entry["state"] = "match" if entry["remote_sha256"] == entry["local_sha256"] else "mismatch"
            except Exception as error:  # noqa: BLE001 - report transport failures verbatim
                entry["state"] = "error"
                entry["error"] = f"{type(error).__name__}: {error}"
        report["assets"].append(entry)
    report["passed"] = all(entry["state"] in {"match", "ignored"} for entry in report["assets"]) and bool(report["assets"])
    text = json.dumps(report, ensure_ascii=False, indent=2)
    print(text)
    if args.json:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(text, encoding="utf-8")
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
