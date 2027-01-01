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

from operonsi.capsules import interpreter
from operonsi.libraries.manifest import operator_entries
from operonsi.libraries.package import file_sha256, read_library_wheel
from scripts import library_channel as channel
from scripts import stage_library_set as staging

VERSION = r"(?:0|[1-9][0-9]*)(?:\.(?:0|[1-9][0-9]*)){2}"
LIBRARY_TAG = re.compile("library-v" + VERSION)
APP_TAG = re.compile("studio-v" + VERSION)
SUMS = "SHA256SUMS.txt"
REPOSITORY = "lovegavin/OperonSI"
ANCHOR = "studio-v1.0.1"
ANCHOR_PIN = staging.ANCHOR_PIN
ARCHIVE_TAG = f"{channel.TAG}-archive-{staging.ARCHIVE_PIN[:16]}"
FIRST_PIN = "dba5e3d28708442ca4bd906ed8154e56b146a53343a2a6bd925b53909bfe9c48"
# Release ID and attachment IDs, sizes, digests and names at the OperonSI migration.
ARCHIVED_FILES = "3239941eb4b73232234ec3c5da91ca528ed12ca7880f27886b745c881732a9b9"
FIRST_FILES = "f41a8b7022f91fae4368a518faab398a0921e7444904237001098e4c720861e5"


def _assets(release):
    if release["tag_name"] == channel.TAG:
        pin, assets = channel.read_snapshot(release)
        wheels = {k: a["digest"] for k, a in assets.items() if k.endswith(".whl")}
        if not wheels or any(not re.fullmatch("[a-zA-Z0-9][a-zA-Z0-9_+.-]*", k) for k in wheels):
            raise ValueError("Invalid library channel attachment")
        return wheels, pin
    assets = {a["name"]: a for a in release["assets"]}
    wheels = {k: a["digest"] for k, a in assets.items() if k.endswith(".whl")}
    if not wheels or SUMS not in assets or len(assets) != len(release["assets"]):
        raise ValueError("Incomplete cumulative release")
    required = set(wheels) | {SUMS}
    if release["tag_name"] == ANCHOR:
        required = set(assets)
    else:
        required.update([staging.KEYWORDS, "inventory.json"])
        if assets.keys() != required:
            raise ValueError("Incomplete or unexpected cumulative release assets")
    for key in required:
        if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_+.-]*", key):
            raise ValueError("Invalid release asset name")
        if (assets[key]["state"] != "uploaded"
                or not re.fullmatch(r"sha256:[a-f0-9]{64}", assets[key].get("digest") or "")):
            raise ValueError("Missing upload or digest for " + key)
    pin = assets[SUMS]["digest"].removeprefix("sha256:")
    if release["tag_name"] == ANCHOR:
        # An unchanged checksum attachment alone cannot vouch for changed release files.
        lines = "".join(f"{item['digest'][7:]}  {name}\n" for name, item in sorted(assets.items()) if name != SUMS)
        if sha256(lines.encode("ascii")).hexdigest() != pin:
            raise ValueError("Original Studio release files differ from their checksum list")
    return wheels, pin


def _public_files(release):
    tag = release["tag_name"]
    assets = {a["name"]: a for a in release["assets"]}
    url = channel.official.RELEASES
    if (type(release.get("id")) is not int or release.get("html_url") != f"{url}/tag/{tag}"
            or len(assets) != len(release["assets"])
            or any(a.get("state") != "uploaded" or type(a.get("id")) is not int
                   or type(a.get("size")) is not int or a["size"] <= 0
                   or not re.fullmatch(r"sha256:[a-f0-9]{64}", a.get("digest") or "")
                   or a.get("browser_download_url") != f"{url}/download/{tag}/{name}"
                   for name, a in assets.items())
            or len({a["id"] for a in assets.values()}) != len(assets)):
        raise ValueError("Changed public library attachment")
    return assets


def _file_set_digest(release, assets, names):
    rows = [f"{release['id']}\n"]
    for name in sorted(names):
        item = assets[name]
        rows.append(f"{item['id']} {item['size']} {item['digest']}  {name}\n")
    return sha256("".join(rows).encode()).hexdigest()


def _check_migration(archive, release, wheels):
    """Walk one-wheel additions back to the immutable first OperonSI snapshot."""
    old = _public_files(archive)
    if (_file_set_digest(archive, old, old) != ARCHIVED_FILES or release.get("name") != channel.TITLE
            or archive["published_at"] >= release["published_at"]):
        raise ValueError("Changed historical migration")
    assets = _public_files(release)
    body = release["body"].replace("\r\n", "\n")
    pins = channel.MARKER.findall(body)
    logs = channel.official.log_index(body, pins, assets)
    if not logs or pins[-1] != FIRST_PIN:
        raise ValueError("Missing initial OperonSI snapshot")

    def matches(pin, filenames):
        dated = channel.names(pin)
        rows = [(name, name) for name in sorted(filenames)]
        rows.extend((name, dated[name]) for name in (staging.KEYWORDS, "inventory.json"))
        raw = "".join(f"{assets[remote]['digest'][7:]}  {name}\n" for name, remote in rows).encode("ascii")
        public_digest = sha256(channel.checksums(raw, pin)).hexdigest()
        return sha256(raw).hexdigest() == pin and assets[dated[SUMS]]["digest"] == "sha256:" + public_digest

    retained = set(wheels)
    if not matches(pins[0], retained):
        raise ValueError("Changed cumulative library checksums")
    for current, before in zip(pins, pins[1:]):
        changed = logs[current].keys() - channel.official.LOG_BASES
        added = [name for name in retained if changed == {"CHANGELOG-" + channel.official.identity(name)[0]}
                 and matches(before, retained - {name})]
        if len(added) != 1:
            raise ValueError("Previous snapshot changed or expected one new library")
        retained.remove(added[0])
    retained.update(channel.names(FIRST_PIN).values())
    retained.add(channel.official.tree_name(FIRST_PIN))
    retained.update(channel.official.log_name(k, v) for k, v in logs[FIRST_PIN].items())
    if _file_set_digest(release, assets, retained) != FIRST_FILES:
        raise ValueError("Changed initial OperonSI attachments")


def predecessor(releases, latest, tag=None):
    """Use publication order, including sets issued after a newer Studio."""
    if not APP_TAG.fullmatch(latest):
        raise ValueError("Latest must designate a Studio release")
    names = {r["tag_name"] for r in releases}
    if len(names) != len(releases):
        raise ValueError("Ambiguous release listing")
    if tag is not None and tag != channel.TAG:
        raise ValueError("Only the fixed library release tag is supported")
    public = {r["tag_name"]: r for r in releases if not r["draft"] and not r["prerelease"]}
    if ANCHOR not in public or latest not in public:
        raise ValueError("Missing original or Latest application")
    if channel.TAG in names and channel.TAG not in public:
        raise ValueError("Library channel is not public")
    if ARCHIVE_TAG in names and (ARCHIVE_TAG not in public or channel.TAG not in public):
        raise ValueError("Incomplete public library migration")
    apps = [r for name, r in public.items() if APP_TAG.fullmatch(name)]
    if public[latest]["published_at"] != max(app["published_at"] for app in apps):
        raise ValueError("Latest does not point to the newest Studio release")
    anchor = public[ANCHOR]
    previous = anchor
    wheels, pin = _assets(anchor)
    if pin != ANCHOR_PIN or wheels.keys() != staging.SOURCE_UPGRADES.keys():
        raise ValueError("Original Studio wheel manifest changed")
    for release in sorted(public.values(), key=lambda r: (r["published_at"], r["id"])):
        name = release["tag_name"]
        if release["published_at"] < anchor["published_at"] or APP_TAG.fullmatch(name):
            continue
        if name != channel.TAG and not LIBRARY_TAG.fullmatch(name):
            if name.startswith("library-") or any(a["name"] == "inventory.json" for a in release["assets"]):
                raise ValueError("Unexpected cumulative release tag")
            continue
        current, pin = _assets(release)
        if name == channel.TAG and previous is anchor and ARCHIVE_TAG in public:
            _check_migration(public[ARCHIVE_TAG], release, current)
            previous, wheels = release, current
            continue
        if any(key.startswith("operonsi_") for key in current) and any(
                key.startswith("operon_") for key in (*wheels, *current)):
            raise ValueError("Mixed historical and current wheel identities")
        if previous["tag_name"] == channel.TAG:
            raise ValueError("Independent tag published after fixed library channel")
        if name == channel.TAG and previous is anchor:
            if pin != staging.ARCHIVE_PIN or current.keys() != set(staging.SOURCE_UPGRADES.values()):
                raise ValueError("Missing upgraded library")
        elif previous is anchor:
            replacements = set(staging.SOURCE_UPGRADES.values())
            if (not replacements < current.keys() or len(current) != len(replacements) + 1
                    or wheels.keys() & current.keys()):
                raise ValueError("Missing upgraded library, retained local sources or unexpected addition")
        elif not wheels.items() < current.items():
            raise ValueError("Previous wheel missing, renamed, changed or no library added")
        previous, wheels = release, current
    if ARCHIVE_TAG in public and previous["tag_name"] != channel.TAG:
        raise ValueError("Missing public library channel after migration")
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
    assets = (channel.read_snapshot(previous)[1] if label == channel.TAG
              else {a["name"]: a for a in previous["assets"]})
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
            remote = assets[name]["name"]
            data = _get(f"https://github.com/{REPOSITORY}/releases/download/{label}/{remote}")
            if "sha256:" + sha256(data).hexdigest() != assets[name]["digest"]:
                raise ValueError(f"Release digest mismatch for {name}")
            if label == channel.TAG and name == SUMS:
                data = channel.checksums(data, pin, restore=True)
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
            or report["release_ready"] is not True or report["acceptance"] is not False):
        raise ValueError("Package review only, no publishable library set")
    staging.require_current(report["previous_manifest_sha256"], report["wheels"])
    if "historical" in report or "rebuilt" in report:
        raise ValueError("A local preview cannot be published")
    if "maintenance" in report or report.get("superseded"):
        raise ValueError("Historical maintenance evidence cannot authorize current wheels")
    if not report["regrouped"]:
        raise ValueError("Missing new library")
    wheels, added, retained = report["wheels"], report["regrouped"], report["retained"]
    if (retained.keys() & added.keys() or wheels.keys() != retained.keys() | added.keys()
            or not retained.items() <= wheels.items()):
        raise ValueError("Incomplete or conflicting release inventory")
    from scripts import independent_library

    for name, digest in wheels.items():
        pair = channel.official.identity(name)
        package = read_library_wheel(folder / name)
        if pair != (package["name"], package["version"]) or package["digest"] != digest:
            raise ValueError("Official package differs from the inventory")
        files = package["files"]
        entries = list(operator_entries(package["manifest"], files))
        approved = {key for key in interpreter.PUBLISHED_IDENTITIES if key[:2] == pair}
        keys = [(*pair, item["id"]) for _, _, item in entries]
        if name in independent_library.RECEIPTS:
            independent_library.check_package(folder / name)
            if name in added:
                independent_library.check_batch(report, name)
        else:
            if not approved or set(keys) != approved:
                raise ValueError("Missing or unapproved operator in official release")
            for key, (meta, entry, _) in zip(keys, entries, strict=True):
                interpreter.check_trusted({key: (meta, files[entry].decode("utf-8"))})
        if name in added:
            for row, key in zip(added[name], keys, strict=True):
                if row["candidate"] != list(key) or row["fresh_execution"] is not True:
                    raise ValueError("Missing execution evidence for the new identity")


def verify_asset_reports(folder, reports):
    """Match the two acquisition runs to the complete cumulative set."""
    from scripts import library_maintenance

    expected = staging.inventory(folder)
    systems = set()
    for path in reports:
        report = json.loads(path.read_bytes())
        system = report["system"]
        if (system in systems or system not in library_maintenance.SYSTEMS
                or report.get("acquisition") != "managed-download"
                or report["operators"] != len(expected)
                or report["wheels"] != len({row["wheel"] for row in expected.values()})):
            raise ValueError("Unexpected acquisition platform or operator inventory")
        library_maintenance._assets(report, expected)
        systems.add(system)
    if systems != set(library_maintenance.SYSTEMS):
        raise ValueError("Supply both Windows and Linux acquisition reports")


def verify(released, pin, folders, *, add=None, publish=False, maintenance_proofs=None, replays=None):
    """Compare every asset, including the keyword snapshot, to a clean rebuild."""
    if not folders:
        raise ValueError("Missing library artifacts")
    with tempfile.TemporaryDirectory() as tmp:
        baseline = Path(tmp) / "rebuilt"
        report = staging.stage(released, pin, baseline, add=add, maintenance_proofs=maintenance_proofs,
                               replays=replays)
        expected = {p.name: file_sha256(p) for p in baseline.iterdir()}
        if set(expected) != report["wheels"].keys() | {staging.KEYWORDS, "inventory.json", SUMS}:
            raise ValueError("Unexpected files in the cumulative set")
        for folder in folders:
            if (folder.is_symlink() or {p.name for p in folder.iterdir()} != expected.keys()
                    or any((folder / k).is_symlink() or not (folder / k).is_file()
                           or file_sha256(folder / k) != v for k, v in expected.items())):
                raise ValueError(f"Missing, unexpected or modified release asset in {folder}")
        if publish:
            if maintenance_proofs is not None:
                if len({folder.resolve() for folder in folders}) != 2:
                    raise ValueError("Supply both independent maintenance builds")
            elif add is None or len(report["regrouped"]) != 1:
                raise ValueError("Select a single new library for publication")
            check_ready(report, baseline)
        return expected


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(required=True, dest="command")
    select = commands.add_parser("download")
    select.add_argument("out", type=Path)
    tags = select.add_mutually_exclusive_group()
    tags.add_argument("--tag", choices=[channel.TAG], help="Check the fixed channel")
    tags.add_argument("--expected", help="Require this public set after publishing")
    check = commands.add_parser("verify")
    check.add_argument("--released", type=Path, required=True)
    check.add_argument("--manifest-sha256", required=True)
    check.add_argument("--add", help="Exact library ID selected for an update")
    check.add_argument("--replays", type=Path, help="Directory with linux.json and win32.json replay evidence")
    check.add_argument("--asset-reports", nargs=2, type=Path, help="Windows and Linux managed acquisition results")
    check.add_argument("--require-ready", action="store_true")
    check.add_argument("--maintenance-proofs", type=Path)
    check.add_argument("--publish-commit", help="Append both verified builds to the fixed library release")
    check.add_argument("--latest", help="Pin the public Studio tag during publication")
    check.add_argument("folders", nargs="+", type=Path)
    args = parser.parse_args()
    if args.command == "download":
        download(args.out, tag=args.tag, expected=args.expected)
    else:
        result = verify(args.released, args.manifest_sha256, args.folders, add=args.add, replays=args.replays,
                        publish=args.require_ready or bool(args.publish_commit), maintenance_proofs=args.maintenance_proofs)
        if args.asset_reports:
            verify_asset_reports(args.folders[0], args.asset_reports)
        if args.publish_commit:
            from scripts.release_proxy.publish_release import Client, read_token
            if (len({f.resolve() for f in args.folders}) != 2 or not args.latest
                    or not args.asset_reports or not args.replays):
                parser.error("Publication requires both builds, replay and asset reports, and a Studio Latest pin")
            result = channel.publish(Client(read_token(None), None, REPOSITORY), args.folders[0],
                                     args.publish_commit, previous_pin=args.manifest_sha256, latest=args.latest)
        print(json.dumps(result, sort_keys=True))
