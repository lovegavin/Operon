"""Verify the distribution maintenance set under docs/protocol/operator-library.md."""

from hashlib import sha256
import json
import re

from operonsi.capsules import interpreter, validation

# The application binaries at studio-v1.0.1 predate these approvals.
SOURCE = "e4c5e27c785aea089847f6a9d87a71bb3397120b"
SYSTEMS = ("linux", "win32")


def _indexed(items, expected):
    rows = {tuple(row["identity"]): row for row in items}
    if len(rows) != len(items) or rows.keys() != expected.keys():
        raise ValueError("Missing, duplicate or extra operator evidence")
    for key, row in rows.items():
        if any(row[k] != expected[key][k] for k in ("wheel", "wheel_sha256", "files")):
            raise ValueError("Evidence for different wheel bytes")
    return rows


def _assets(report, expected):
    sources = {(s["url"], e["sha256"], e["size"]) for item in expected.values()
               for e in item["entries"] for s in e["sources"]}
    if (report["initially_empty"] is not True or len(report["urls"]) != len(sources) or
            {(r["url"], r["sha256"], r["bytes"]) for r in report["urls"]} != sources):
        raise ValueError("Missing official download probes")
    managed = report.get("acquisition") == "managed-download"
    if managed:
        if "cold_links" in report or "cold_offline" in report:
            raise ValueError("Mixed acquisition evidence")
        groups = ("shared", "cold_downloads")
    else:
        # Historical 1.0.2 maintenance reports predate managed acquisition.
        if "acquisition" in report or "cold_downloads" in report:
            raise ValueError("Unknown acquisition evidence")
        groups = ("shared", "cold_links", "cold_offline")
    known = set()
    for group in groups:
        for key, row in _indexed(report[group], expected).items():
            if any(row[k] != v for k, v in expected[key].items()):
                raise ValueError("Unexpected plan")
            if managed:
                if ("local_selection" in row or "offline_directory" in row
                        or not re.fullmatch("[a-f0-9]{64}", row["plan_id"])
                        or row["plan_id"] != row["content_sha256"]
                        or row["plan_path"] != "@root/asset-plans/" + row["plan_id"] + ".json"
                        or row["simulated_downloads"] != (0 if group == "shared" else len(row["entries"]))):
                    raise ValueError("Unexpected managed deployment mode")
            elif (row["local_selection"] != (group == "cold_links")
                    or row.get("offline_directory", False) != (group == "cold_offline")):
                raise ValueError("Unexpected historical deployment mode")
            entries = {e["id"]: e for e in row["entries"]}
            new = {i for i, e in entries.items() if group != "shared" or e["sha256"] not in known}
            if (row["network_downloads"] != (len(new) if group == "shared" else 0)
                    or {e["id"] for e in row["installed"]} != new
                    or {e["id"] for e in row["reused"]} != entries.keys() - new
                    or len(row["installed"]) + len(row["reused"]) != len(entries)):
                raise ValueError("Incomplete acquisition receipts")
            for receipt in row["installed"] + row["reused"]:
                i = receipt["id"]
                mode = ("download" if managed or group == "shared" else "hardlink") if i in new else "existing"
                if receipt["mode"] != mode or any(receipt[k] != entries[i][k] for k in ("sha256", "size")):
                    raise ValueError("Asset receipt differs from plan")
            for phase in ("before", "after"):
                if len(row[phase]) != len(entries) or {o["id"] for o in row[phase]} != entries.keys():
                    raise ValueError("Missing asset observations")
                for item in row[phase]:
                    e = entries[item["id"]]
                    missing = phase == "before" and item["id"] in new
                    if item["state"] != ("plan_missing" if missing else "plan_ready"):
                        raise ValueError("Unexpected asset state")
                    if not missing and item["observed"] != dict(
                            pinned=True, artifact_type="file", sha256=e["sha256"], bytes=e["size"]):
                        raise ValueError("Missing verification of installed bytes")
            known.update(e["sha256"] for e in entries.values())
    return len(sources)


def _measure(row, meta, frozen):
    execution = row["execution"]
    if (execution["declaration"] != meta["python_runtime"] or not execution["calls"] or
            ".".join(map(str, execution["version"])) != meta["python_runtime"]["version"]
            or not re.fullmatch("[0-9a-f]{64}", execution["executable_sha256"])):
        raise ValueError("Missing runtime execution evidence")
    for call in execution["calls"]:
        if not all(re.fullmatch("[0-9a-f]{64}", call[k]) for k in ("inputs_sha256", "outputs_sha256")):
            raise ValueError("Missing input/output measurements")
    for saved, replay in zip(frozen, row["replay"], strict=True):
        actual = replay["measurement"]
        validation._case(actual, meta)
        if (actual["conclusion"] != "pass" or saved["conclusion"] != "pass" or
                saved["reference"]["implementation"] != actual["reference"]["implementation"] or
                any(saved[k] != actual[k] for k in ("metric", "input", "parameters", "tolerance", "scope", "limitations"))):
            raise ValueError("Independent comparison changed or failed")
        for name in ("expected", "observed"):
            delta = (int(validation.canonical(saved[name]) != validation.canonical(actual[name]))
                     if saved["metric"] == "exact" else validation._difference(saved[name], actual[name]))
            if delta > saved["tolerance"] or delta != replay["difference_from_record"][name]:
                raise ValueError("Comparison drift exceeds the recorded limit")
    return execution["calls"]


def _portable(row, system, expected):
    from operonsi.operator_runtime_asset import SHA256

    wheels = {r["wheel"]: r["wheel_sha256"] for r in expected.values()}
    suffix = "windows-x86_64.zip" if system == "win32" else "linux-x86_64.tar.gz"
    proof = row["proof"]
    if (row["system"] != system or proof["platform"] != system or row["product"] != "1.0.2"
            or row["archive"] != "operonsi-1.0.2-portable-" + suffix or not row["empty"]
            or proof["mode"] != "portable" or proof["local_operators"] != 0 or proof["host_python_on_path"]
            or row["embedded_wheels"] != 0 or row["archive_sha256"] != proof["archive_sha256"]
            or not re.fullmatch("[a-f0-9]{64}", row["archive_sha256"]) or row["wheels"] != wheels
            or len(row["operators"]) != len(expected) or set(map(tuple, row["operators"])) != expected.keys()):
        raise ValueError("Portable Studio and distribution evidence do not match")
    iris = row["iris"]
    failed = iris["missing_runtime"]
    if (iris["platform"] != system or iris["runtime_sha256"] != SHA256 or not iris["cache_empty"]
            or failed["steps"] != 0 or failed["code"] != "environment_failed"
            or sum(iris["source"]["counts"]) != 150 or iris["plan_sha256"] != iris["after_sha256"]
            or len(iris["checks"]) != 12 or not all(item["passed"] is True for item in iris["checks"].values())
            or iris["export_sha256"] != iris["record"]["result_sha256"]):
        raise ValueError("Incomplete runtime or Iris comparison evidence")
    assoc = row["association"]
    first, second = assoc["record"], row["after_removal"]
    if (len(assoc["deviations"]) != 5 or any(value != 0 for value in assoc["deviations"].values())
            or first["capsule_id"] != assoc["capsule"] or second["capsule_id"] != assoc["capsule"]
            or first["run_id"] == second["run_id"] or first["result"] != second["result"]
            or second.get("resume_from") or second.get("reused_steps")):
        raise ValueError("Missing independent replay after removal")
    for run, length in ((iris["record"], 12), (first, 11), (second, 11)):
        if (run["status"] != "succeeded" or len(run["steps"]) != length
                or sha256(validation.canonical(run["result"])).hexdigest() != run["result_sha256"]):
            raise ValueError("Unverified workflow result")
        for step in run["steps"]:
            ident = tuple(step["operator"][k] for k in ("library_id", "library_version", "operator_id"))
            if (step["status"] != "succeeded" or ident not in expected
                    or expected[ident]["files"]["operator.py"] != step["source_sha256"]
                    or sha256(validation.canonical(step["outputs"])).hexdigest() != step["outputs_sha256"]):
                raise ValueError("Workflow differs from installed distribution")
    return dict(archive=row["archive"], sha256=row["archive_sha256"], iris_sha256=iris["export_sha256"],
                association_sha256=first["result_sha256"], after_removal_sha256=second["result_sha256"])


def review(folder, expected, proofs):
    from scripts.verify_operator_assets import operators

    if len(expected) != 85:
        raise ValueError("Incomplete source maintenance inventory")
    measurements = {}
    for name in {row["wheel"] for row in expected.values()}:
        for meta, files in operators(folder / name):
            key = meta["library_id"], meta["library_version"], meta["operator_id"]
            interpreter.check_trusted({key: (meta, files["operator.py"].decode())})
            measurements[key] = meta, json.loads(files["validation.json"])["cases"]
    if measurements.keys() != expected.keys():
        raise ValueError("Unexpected maintenance operator identities")
    systems, runs, binaries = {}, {}, set()
    for system in SYSTEMS:
        digests = {}

        def read(name):
            raw = (proofs / f"{name}-{system}.json").read_bytes()
            digests[name] = sha256(raw).hexdigest()
            return json.loads(raw)

        assets, science = read("assets"), read("science")
        if assets["system"] != system or science["system"] != system:
            raise ValueError("Mismatched verification system")
        portable = _portable(read("portable"), system, expected)
        probes = _assets(assets, expected)
        rows = _indexed(science["results"], expected)
        calls = {key: _measure(row, *measurements[key]) for key, row in rows.items()}
        executables = {row["execution"]["executable_sha256"] for row in rows.values()}
        if len(executables) != 1 or binaries & executables:
            raise ValueError("Expected separate Windows and Linux runtime binaries")
        binaries.update(executables)
        runs[system] = calls
        systems[system] = dict(studio=portable, proof_sha256=digests, executable_sha256=next(iter(executables)),
                               cases=sum(len(r["replay"]) for r in rows.values()),
                               calls=sum(map(len, calls.values())), operators=len(rows), official_urls=probes)
    if runs["linux"] != runs["win32"]:
        raise ValueError("Cross-system operator calls differ")
    for field in ("iris_sha256", "association_sha256", "after_removal_sha256"):
        if systems["linux"]["studio"][field] != systems["win32"]["studio"][field]:
            raise ValueError("Cross-system Studio results differ")
    return dict(operator_source_commit=SOURCE, studio_1_0_1_compatible=False,
                tested_studio="1.0.2", systems=systems)
