"""Check cumulative publication inputs against docs/protocol/{operator-library,form-info}.md."""

from __future__ import annotations

import argparse
from hashlib import sha256
import json
from pathlib import Path
import re
import sys
import tempfile
from urllib.request import Request, urlopen

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from operon.capsules import interpreter
from operon.libraries.manifest import operator_entries
from operon.libraries.package import file_sha256, read_library_wheel
from scripts import stage_library_set as staging

VERSION = r"(?:0|[1-9][0-9]*)(?:\.(?:0|[1-9][0-9]*)){2}"
LIBRARY_TAG = re.compile("library-v" + VERSION)
APP_TAG = re.compile("studio-v" + VERSION)
SUMS = "SHA256SUMS.txt"
REPOSITORY = "lovegavin/Operon"
ANCHOR = "studio-v1.0.1"
ANCHOR_PIN = staging.ANCHOR_PIN


def _assets(release):
    assets = {a["name"]: a for a in release["assets"]}
    wheels = {k: a["digest"] for k, a in assets.items() if k.endswith(".whl")}
    if not wheels or SUMS not in assets or len(assets) != len(release["assets"]):
        raise ValueError("Incomplete cumulative release")
    required = set(wheels) | {SUMS}
    if release["tag_name"] != ANCHOR:
        required.update([staging.KEYWORDS, "inventory.json"])
        if assets.keys() != required:
            raise ValueError("Incomplete or unexpected cumulative release assets")
    for key in required:
        if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_+.-]*", key):
            raise ValueError("Invalid release asset name")
        if (assets[key]["state"] != "uploaded"
                or not re.fullmatch(r"sha256:[a-f0-9]{64}", assets[key].get("digest") or "")):
            raise ValueError("Missing upload or digest for " + key)
    return wheels, assets[SUMS]["digest"].removeprefix("sha256:")


def predecessor(releases, latest, tag=None):
    """Use publication order, including sets issued after a newer Studio."""
    if not APP_TAG.fullmatch(latest):
        raise ValueError("Latest must designate a Studio release")
    names = {r["tag_name"] for r in releases}
    if len(names) != len(releases):
        raise ValueError("Ambiguous release listing")
    if tag is not None and (not LIBRARY_TAG.fullmatch(tag) or tag in names):
        raise ValueError("Expected a new library release tag")
    public = {r["tag_name"]: r for r in releases if not r["draft"] and not r["prerelease"]}
    if ANCHOR not in public or latest not in public:
        raise ValueError("Missing original or Latest application")
    apps = [r for name, r in public.items() if APP_TAG.fullmatch(name)]
    if public[latest]["published_at"] != max(app["published_at"] for app in apps):
        raise ValueError("Latest does not point to the newest Studio release")
    anchor = public[ANCHOR]
    previous = anchor
    wheels, pin = _assets(anchor)
    if pin != ANCHOR_PIN:
        raise ValueError("Original Studio wheel manifest changed")
    for release in sorted(public.values(), key=lambda r: (r["published_at"], r["id"])):
        name = release["tag_name"]
        if release["published_at"] < anchor["published_at"] or APP_TAG.fullmatch(name):
            continue
        if not LIBRARY_TAG.fullmatch(name):
            if name.startswith("library-") or any(a["name"] == "inventory.json" for a in release["assets"]):
                raise ValueError("Unexpected cumulative release tag")
            continue
        current, pin = _assets(release)
        if previous is anchor and wheels.keys() == staging.SOURCE_UPGRADES.keys():
            replacements = set(staging.SOURCE_UPGRADES.values())
            if (not replacements < current.keys() or len(current) != len(replacements) + 1
                    or wheels.keys() & current.keys()):
                raise ValueError("Missing upgraded library, retained local sources or unexpected addition")
        elif not wheels.items() < current.items():
            raise ValueError("Previous wheel missing, renamed, changed or no library added")
        previous, wheels = release, current
    return previous, pin


def _get(url):
    with urlopen(Request(url, headers={"Cache-Control": "no-cache"}), timeout=60) as response:
        return response.read()


def download(out, *, tag=None, expected=None):
    api = f"https://api.github.com/repos/{REPOSITORY}/releases"
    latest = json.loads(_get(api + "/latest"))["tag_name"]
    releases = []
    page = 1
    while True:
        rows = json.loads(_get(f"{api}?per_page=100&page={page}"))
        releases.extend(rows)
        if len(rows) < 100:
            break
        page += 1
    previous, pin = predecessor(releases, latest, tag)
    label = previous["tag_name"]
    if expected is not None and label != expected:
        raise ValueError("Public cumulative release does not match the requested tag")
    assets = {a["name"]: a for a in previous["assets"]}
    wheels, _ = _assets(previous)
    names = set(wheels) | {SUMS}
    if label != ANCHOR:
        names.update([staging.KEYWORDS, "inventory.json"])
    if any(p.exists() or p.is_symlink() for p in (out, out.with_name(out.name + ".pin"),
                                                   out.with_name(out.name + ".latest"))):
        raise FileExistsError(out)
    with tempfile.TemporaryDirectory(dir=out.parent) as tmp:
        stage = Path(tmp) / "previous"
        stage.mkdir()
        for name in sorted(names):
            data = _get(f"https://github.com/{REPOSITORY}/releases/download/{label}/{name}")
            if "sha256:" + sha256(data).hexdigest() != assets[name]["digest"]:
                raise ValueError(f"Release digest mismatch for {name}")
            with (stage / name).open("xb") as stream:
                stream.write(data)
        if staging._prior(stage, pin).keys() != wheels.keys():
            raise ValueError("Release wheels differ from the previous manifest")
        stage.rename(out)
    for suffix, value in [(".pin", pin), (".latest", latest)]:
        with out.with_name(out.name + suffix).open("x", encoding="ascii") as stream:
            stream.write(value)
    print(json.dumps(dict(previous=label, manifest_sha256=pin, latest=latest)))


def check_ready(report, folder):
    if (report["make_latest"] is not False or report["published"] is not False
            or report["release_ready"] is not True or not report["regrouped"]):
        raise ValueError("Package review only, no publishable library set")
    for name, rows in report["regrouped"].items():
        package = read_library_wheel(folder / name)
        if not re.fullmatch(VERSION, package["version"]):
            raise ValueError("A candidate cannot be published as a final library")
        files = package["files"]
        for row, (meta, entry, item) in zip(rows, operator_entries(package["manifest"], files), strict=True):
            key = meta["library_id"], meta["library_version"], item["id"]
            if row["candidate"] != list(key) or row["fresh_execution"] is not True:
                raise ValueError("Missing execution evidence for the new identity")
            interpreter.check_trusted({key: (meta, files[entry].decode("utf-8"))})


def verify(released, pin, folders, *, add=None, publish=False):
    """Compare every asset, including the keyword snapshot, to a clean rebuild."""
    if not folders:
        raise ValueError("Missing library artifacts")
    with tempfile.TemporaryDirectory() as tmp:
        baseline = Path(tmp) / "rebuilt"
        report = staging.stage(released, pin, baseline, add=add)
        expected = {p.name: file_sha256(p) for p in baseline.iterdir()}
        if set(expected) != report["wheels"].keys() | {staging.KEYWORDS, "inventory.json", SUMS}:
            raise ValueError("Unexpected files in the cumulative set")
        for folder in folders:
            if (folder.is_symlink() or {p.name for p in folder.iterdir()} != expected.keys()
                    or any((folder / k).is_symlink() or not (folder / k).is_file()
                           or file_sha256(folder / k) != v for k, v in expected.items())):
                raise ValueError(f"Missing, unexpected or modified release asset in {folder}")
        if publish:
            if add is None or len(report["regrouped"]) != 1:
                raise ValueError("Select a single new library for publication")
            check_ready(report, baseline)
        return expected


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(required=True, dest="command")
    select = commands.add_parser("download")
    select.add_argument("out", type=Path)
    tags = select.add_mutually_exclusive_group()
    tags.add_argument("--tag", help="Reject an existing tag before publishing")
    tags.add_argument("--expected", help="Require this public set after publishing")
    check = commands.add_parser("verify")
    check.add_argument("--released", type=Path, required=True)
    check.add_argument("--manifest-sha256", required=True)
    check.add_argument("--add", choices=sorted(staging.GROUPS))
    check.add_argument("--require-ready", action="store_true")
    check.add_argument("folders", nargs="+", type=Path)
    args = parser.parse_args()
    if args.command == "download":
        download(args.out, tag=args.tag, expected=args.expected)
    else:
        print(json.dumps(verify(args.released, args.manifest_sha256, args.folders, add=args.add,
                                publish=args.require_ready), sort_keys=True))
