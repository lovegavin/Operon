"""Exercise each released operator selection under docs/protocol/asset-plan.md."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from copy import deepcopy
from hashlib import sha256
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from time import monotonic, sleep

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from operon import analysis, table_wheel
from operon.accounts import Accounts
from operon.assets import blob_store, library_files, local_files, official, plan, saved
from operon.assets.errors import AssetError
from operon.assets.inspection import reference
from operon.capsules import validation
from operon.libraries import deploy_assets, install_library
from operon.libraries.manifest import operator_entries
from operon.libraries.package import file_sha256, read_library_wheel
from scripts import portable_tables


def operators(wheel):
    if wheel.name.startswith("operon_table_library-"):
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
            raw = files["asset-plan.json"]
            doc = plan.validate_plan(json.loads(raw))
            official.check_plan(doc)
            identity = tuple(meta[k] for k in ("library_id", "library_version", "operator_id"))
            validation.check_files(identity, (meta, files["operator.py"].decode("utf-8")), files)
            if not meta["python_runtime"]["asset"] or not meta["python_runtime"]["version"]:
                raise ValueError(f"No declared runtime for {identity}")
            if identity in found or doc["source"] != {"type": "operator", "operator": identity[2]}:
                raise ValueError(f"Ambiguous operator plan {identity}")
            found[identity] = dict(wheel=wheel.name, wheel_sha256=digest,
                                   asset_plan_sha256=sha256(raw).hexdigest(), entries=doc["entries"],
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
        root = Path(tmp)
        data = root / "data"
        accounts = Accounts(data, root / "secrets")
        owner = accounts.create("owner", "owner")["account"]
        try:
            analysis.TABLES = root / "library/tables"
            for name in sorted(wheels):
                if name.startswith("operon_table_library-"):
                    portable_tables.install(folder / name, analysis.TABLES)
                else:
                    install_library(data, folder / name)
            if blob_store.list_assets(data):
                raise ValueError("Expected an empty asset library")
            yield root, data, owner, saved.PlanAccess(accounts, owner, saved.local_identity(root, data))
        finally:
            analysis.TABLES = before


def exercise(installed, key, row, *, local=None, offline=False):
    from operon import root_modules

    start = monotonic()
    root, data, owner, access = installed
    lib, version, op = key
    request = dict(module="asset", kind="resolve", library=lib, version=version, operators=[op], save=True)
    ctx = dict(root=root, data=data, account=owner["username"], role=owner["role"])
    resolved = root_modules.handle(request, ctx)
    if "plan_path" not in resolved:
        raise ValueError(f"Cannot extract {key}: {resolved.get('error')}")
    path = Path(resolved["plan_path"])
    original = plan.load_plan(path)
    if list(original["operators"]) != [f"{lib}@{version}:{op}"] or original["entries"] != row["entries"]:
        raise ValueError(f"Extraction differs from the operator file for {key}")
    selected = original
    workspace = data / "workspaces" / owner["username"]
    paths = {}
    directory = None
    if offline:
        from operon.assets import fetch

        directory = workspace / "offline"
        items, links = fetch._plan_files(original["entries"], directory, limits=fetch._file_limits(original))
        if local is None or links or len(items) != len(original["entries"]):
            raise ValueError(f"Expected one offline file per asset for {key}")
        paths = {item["entry"]: Path(item["target"]) for item in items}
    elif local is not None:
        edited = deepcopy(original)
        for entry in edited["entries"]:
            name = "selected/" + entry["sha256"] + ".data"
            paths[entry["id"]] = workspace / name
            entry["sources"].insert(0, dict(kind="local", mode="hardlink", path=name))
        selected = saved.save_plan(data, edited, access)
    if local is not None:
        for entry in selected["entries"]:
            target = paths[entry["id"]]
            target.parent.mkdir(parents=True, exist_ok=True)
            os.link(local / entry["sha256"], target)
    prior = local_files.verify_selection(data / "assets", selected, measure=True)
    missing = {item["id"] for item in prior if item["state"] == plan.STATUS_MISSING}
    if any(item["state"] not in (plan.STATUS_MISSING, plan.STATUS_READY) for item in prior):
        raise ValueError(f"Unverified prior files for {key}")
    if local is not None and len(missing) != len(selected["entries"]):
        raise ValueError(f"Expected every file to be absent for {key}")
    result = deploy_assets(data, plan=str(path), account=owner, expected_plan=reference(selected),
                           fetched_dir=directory)
    mode = "download" if local is None else "hardlink"
    if ({item["id"] for item in result["installed"]} != missing
            or any(item["mode"] != mode for item in result["installed"])
            or {item["id"] for item in result["skipped"]} != {e["id"] for e in selected["entries"]} - missing
            or result["network_downloads"] != (len(missing) if local is None else 0)):
        raise ValueError(f"Unexpected acquisition receipt for {key}")
    after = local_files.verify_selection(data / "assets", selected, measure=True)
    if any(item["state"] != plan.STATUS_READY for item in after):
        raise ValueError(f"Verification failed for {key}")
    if local is not None:
        for entry in selected["entries"]:
            if not (data / "assets/blobs" / entry["sha256"]).samefile(paths[entry["id"]]):
                raise ValueError(f"Not a hardlink for {key}")
    return dict(identity=key, **row, **reference(selected), before=prior, after=after,
                network_downloads=result["network_downloads"], installed=result["installed"],
                reused=result["skipped"], local_selection=local is not None and not offline,
                offline_directory=offline, elapsed=monotonic() - start)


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


def verify(folder, *, cold_links=True, check_urls=True):
    if not __debug__:
        raise ValueError("Use a normal Python build for verification")
    rows = inventory(folder)
    wheels = {row["wheel"] for row in rows.values()}
    report = dict(system=sys.platform, wheels=len(wheels), operators=len(rows), initially_empty=True,
                  shared=[], cold_links=[], cold_offline=[], urls=[], full_project_acceptance=False)
    with _installation(folder, wheels) as installed:
        # Exercise the spatial plan directly before other consumers reuse its runtime.
        for key in sorted(rows, key=lambda k: (k[2] != "spatial.smooth", k)):
            report["shared"].append(exercise(installed, key, rows[key]))
        local = installed[1] / "assets/blobs"
        if cold_links:
            for key, row in rows.items():
                for offline, part in ((False, "cold_links"), (True, "cold_offline")):
                    with _installation(folder, [row["wheel"]]) as empty:
                        report[part].append(exercise(empty, key, row, local=local, offline=offline))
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
