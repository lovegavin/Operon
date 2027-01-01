"""Exercise each released operator selection under docs/protocol/asset-plan.md."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from hashlib import sha256
import json
import shutil
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from time import monotonic, sleep
from unittest.mock import patch

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from operonsi import analysis, table_wheel
from operonsi.accounts import Accounts
from operonsi.assets import blob_store, library_files, local_files, managed, official, plan
from operonsi.assets.errors import AssetError
from operonsi.assets.inspection import reference
from operonsi.capsules import validation
from operonsi.file_browse import maintenance_root, provision
from operonsi.libraries import adoption
from operonsi.libraries.manifest import operator_entries
from operonsi.libraries.package import file_sha256, read_library_wheel


def operators(wheel):
    if wheel.name.startswith("operonsi_table_library-"):
        table_wheel.release_bytes(wheel, require_region=True)
        payload = table_wheel.verified(wheel)
        for name in sorted(table_wheel.ALL):
            parts = {member: payload[f"{name}/{member}"] for member in table_wheel.OPERATOR_FILES}
            yield json.loads(parts["operator.json"]), parts
    else:
        package = read_library_wheel(wheel)
        for metadata, entry, _ in operator_entries(package["manifest"], package["files"]):
            yield metadata, {**validation.companions(package["files"], entry),
                             "operator.py": package["files"][entry]}


def inventory(folder):
    found = {}
    for wheel in sorted(folder.glob("*.whl")):
        digest = file_sha256(wheel)
        count = 0
        for meta, files in operators(wheel):
            raw = files.get("asset-plan.json")
            identity = tuple(meta[k] for k in ("library_id", "library_version", "operator_id"))
            validation.check_files(identity, (meta, files["operator.py"].decode("utf-8")), files)
            if not meta["python_runtime"]["asset"] or not meta["python_runtime"]["version"]:
                raise ValueError(f"No declared runtime for {identity}")
            if identity in found:
                raise ValueError(f"Ambiguous operator plan {identity}")
            if raw is not None:
                doc = plan.validate_plan(json.loads(raw))
                official.check_plan(doc)
                if doc["source"] != {"type": "operator", "operator": identity[2]}:
                    raise ValueError(f"Ambiguous operator plan {identity}")
                binding = dict(asset_plan_sha256=sha256(raw).hexdigest())
            else:
                # New packages carry requirements. Only the root issues a deployment plan.
                selected = {identity: (meta, files["operator.py"].decode("utf-8"))}
                assets = local_files.requirements(selected)["requirements"]
                choices = {}
                for asset in assets:
                    selector = asset["selector"]
                    size = selector.get("max_bytes")
                    if not size or size != selector.get("min_bytes"):
                        raise ValueError("Expected exact asset size")
                    locations = official.sources(selector["sha256"], size)
                    choices[asset["id"]] = dict(size=size, sources=locations)
                library = dict(name=identity[0], version=identity[1])
                doc = local_files.selection_body(selected, frozen=False, library=library, sources=choices)
                binding = dict(requirements_sha256=sha256(validation.canonical(assets)).hexdigest())
            found[identity] = dict(wheel=wheel.name, wheel_sha256=digest,
                                   **binding, entries=doc["entries"],
                                   files={k: sha256(v).hexdigest() for k, v in files.items()},
                                   python_runtime=meta["python_runtime"])
            count += 1
        if not count:
            raise ValueError(f"No operators in {wheel.name}")
    if not found:
        raise ValueError("Missing operator wheels")
    return found


@contextmanager
def _installation(folder, wheels):
    before = analysis.TABLES
    with TemporaryDirectory(prefix="op-check-") as tmp:
        # The managed root stores its resolved path, including expanded Windows temp names.
        root = Path(tmp).resolve(strict=True)
        data = root / "data"
        accounts = Accounts(data, root / "secrets", execution_root=root)
        accounts.mint_bootstrap_token()
        owner = accounts.bootstrap("owner")["account"]
        ws = analysis.Workspace(data, owner, root=root)
        provision(ws, shared=True)
        try:
            analysis.TABLES = root / "library/tables"
            for name in sorted(wheels):
                source = folder / name
                digest = file_sha256(source)
                staged = maintenance_root(ws) / "operator-packages" / name
                shutil.copyfile(source, staged)
                material = "@root/operator-packages/" + name
                if adoption.review(ws, material)["sha256"] != digest:
                    raise ValueError(f"Staging changed {name}")
                adoption.apply(ws, material, digest, accounts)
            if blob_store.list_assets(data):
                raise ValueError("Expected an empty asset library")
            yield root, data, owner, accounts
        finally:
            analysis.TABLES = before


def exercise(installed, key, row, *, replay=None):
    """Exercise the download path, identifying any offline replay explicitly."""
    start = monotonic()
    root, data, owner, accounts = installed
    lib, version, op = key
    issued = managed.generate(root, accounts, owner, lib, version, [op])
    ref = reference(issued)
    path, selected = managed.resolve(root, accounts, owner, **ref, material=issued["path"])
    if (list(selected["operators"]) != [f"{lib}@{version}:{op}"] or selected["entries"] != row["entries"]
            or path != data / "root-workspace" / "asset-plans" / (ref["plan_id"] + ".json")
            or ref["content_sha256"] != ref["plan_id"]):
        raise ValueError(f"Extraction differs from the operator file for {key}")
    prior = local_files.verify_selection(data / "assets", selected, measure=True)
    missing = {item["id"] for item in prior if item["state"] == plan.STATUS_MISSING}
    if any(item["state"] not in (plan.STATUS_MISSING, plan.STATUS_READY) for item in prior):
        raise ValueError(f"Unverified prior files for {key}")
    preview = managed.deploy(root, accounts, owner, **ref)
    if not preview["dry_run"] or preview["installed"] or {item["id"] for item in preview["entries"]} != missing:
        raise ValueError(f"Unexpected managed preview for {key}")
    simulated = set()

    def replay_download(entry, urls, target, limit):
        digest = entry["sha256"]
        if (entry not in row["entries"] or urls != [source["url"] for source in entry["sources"]]
                or digest in simulated or entry["size"] > limit):
            raise ValueError(f"Unexpected simulated acquisition request for {key}")
        shutil.copyfile(replay / digest, target)
        if target.stat().st_size != entry["size"] or file_sha256(target) != digest:
            raise ValueError(f"Invalid replay artifact for {key}")
        simulated.add(digest)

    def confirm():
        return managed.deploy(root, accounts, owner, **ref, material=issued["path"], confirm=True)

    if replay is None:
        result = confirm()
    else:
        if len(missing) != len(selected["entries"]):
            raise ValueError(f"Expected every file to be absent for {key}")
        with patch.object(library_files, "_download", replay_download):
            result = confirm()
        if len(simulated) != result["network_downloads"]:
            raise ValueError(f"Incomplete simulated downloads for {key}")
    if (result["dry_run"] or result["plan_path"] != issued["path"] or reference(result) != ref
            or {item["id"] for item in result["installed"]} != missing
            or any(item["mode"] != "download" for item in result["installed"])
            or {item["id"] for item in result["skipped"]} != {e["id"] for e in selected["entries"]} - missing
            or result["network_downloads"] != len(missing)):
        raise ValueError(f"Unexpected acquisition receipt for {key}")
    after = local_files.verify_selection(data / "assets", selected, measure=True)
    if any(item["state"] != plan.STATUS_READY for item in after):
        raise ValueError(f"Verification failed for {key}")
    return dict(identity=key, **row, **ref, before=prior, after=after, plan_path=issued["path"],
                network_downloads=result["network_downloads"] - len(simulated), simulated_downloads=len(simulated),
                installed=result["installed"], reused=result["skipped"], elapsed=monotonic() - start)


def probe_sources(rows):
    """Download each distinct official URL on its own, with no fallback to another URL."""
    def probe(pair):
        url, entry = pair
        errors = []
        started = monotonic()
        with TemporaryDirectory(prefix="op-url-") as tmp:
            target = Path(tmp) / "artifact"
            for attempt in range(3):
                try:
                    library_files._download(entry, [url], target, entry["size"])
                    break
                except AssetError as exc:
                    if exc.code != "asset_unreachable" or attempt == 2:
                        raise
                    errors.append(exc.code)
                    sleep(2 ** attempt)
            digest, size = file_sha256(target), target.stat().st_size
            if digest != entry["sha256"] or size != entry["size"]:
                raise ValueError("Official source artifact changed")
            return dict(url=url, sha256=digest, bytes=size, previous_errors=errors, elapsed=monotonic() - started)

    checks = {}
    for row in rows.values():
        for entry in row["entries"]:
            for source in entry["sources"]:
                checks[source["url"], entry["sha256"]] = entry
    with ThreadPoolExecutor(max_workers=4) as pool:
        return list(pool.map(probe, [(url, checks[url, digest]) for url, digest in sorted(checks)]))


def verify(folder, *, check_urls=True):
    if not __debug__:
        raise ValueError("Use a normal Python build for verification")
    rows = inventory(folder)
    wheels = {row["wheel"] for row in rows.values()}
    report = dict(system=sys.platform, wheels=len(wheels), operators=len(rows), initially_empty=True,
                  acquisition="managed-download", shared=[], cold_downloads=[], urls=[], full_project_acceptance=False)
    with _installation(folder, wheels) as installed:
        # Exercise the spatial plan directly before other consumers reuse its runtime.
        for key in sorted(rows, key=lambda k: (k[2] != "spatial.smooth", k)):
            report["shared"].append(exercise(installed, key, rows[key]))
        replay = installed[1] / "assets/blobs"
        for key, row in rows.items():
            with _installation(folder, [row["wheel"]]) as empty:
                report["cold_downloads"].append(exercise(empty, key, row, replay=replay))
    if check_urls:
        report["urls"] = probe_sources(rows)
    if inventory(folder) != rows:
        raise ValueError("Operator wheels changed during verification")
    report["references"] = sum(len(row["entries"]) for row in rows.values())
    report["network_downloads"] = sum(row["network_downloads"] for row in report["shared"])
    report["reused"] = sum(len(row["reused"]) for row in report["shared"])
    unique = {entry["sha256"] for row in rows.values() for entry in row["entries"]}
    if report["network_downloads"] != len(unique) or report["references"] != report["reused"] + len(unique):
        raise ValueError("Assets were skipped without verification or acquired more than once")
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    if args.output.exists():
        raise FileExistsError(args.output)
    report = verify(args.folder)
    with args.output.open("x", encoding="utf-8") as stream:
        json.dump(report, stream, sort_keys=True)
    print(json.dumps({k: len(v) if isinstance(v, list) else v for k, v in report.items()}))
