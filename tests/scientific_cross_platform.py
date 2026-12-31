"""Reconcile the same deliveries on two OSes. See docs/protocol/operator.md."""

from collections import Counter, defaultdict
from hashlib import sha256
import json
import os
from pathlib import Path
from xml.etree import ElementTree
from zipfile import ZipFile

from operonsi.capsules import validation
from runtime_assets import runtime_path
from scientific_observations import digest, identity, read
from scripts.build_operator_runtime import SHA256
from test_packaged_scientific_replay import MAPPING, PREVIOUS_RELEASES, _compare, _reference_key
from test_release_evidence_inventory import _archived_files, _snapshot


NAMES = dict(scientific="packaged_science", assets="cold_assets", invalid="invalid_inputs",
             candidates="form_candidates", superseded="superseded_science")


def _receipt(file, junit, name):
    report = read(file)
    assert report["acceptance"] is False
    tree = ElementTree.parse(junit)
    (case, summary), = [(c, json.loads(p.get("value"))) for c in tree.iter("testcase")
                       for p in c.iter("property") if p.get("name") == NAMES[name]]
    assert not list(case.iter("error")) and not list(case.iter("skipped"))
    if name not in {"invalid", "candidates"}:
        assert summary.pop("sha256") == digest(file)
    assert summary == {k: v for k, v in report.items() if k not in ("results", "scope")}
    failed = name == "invalid" and report["all_rejected"] < report["operators"]
    assert (case.find("failure") is not None) == failed
    return report


def _verified_replays(rows, platforms, scratch, indexed):
    pin = os.environ["OPERONSI_HISTORY_WHEELS_SHA256"]
    paths = _snapshot(Path(os.environ["OPERONSI_HISTORY_ROOT"]), Path(os.environ["OPERONSI_HISTORY_WHEELS"]),
                      pin, scratch)
    mapping = digest(Path(__file__).resolve().parents[1] / "assets/tables" / MAPPING)
    with ZipFile(runtime_path()) as runtime:
        executables = {k: sha256(runtime.read(filename)).hexdigest() for k, filename in
                       (("linux", "linux/bin/python3"), ("win32", "windows/python.exe"))}
    expected = {k for k, r in rows.items() if r["python_runtime"]}
    results = {}
    for platform, reports in platforms.items():
        live, past = reports["scientific"], reports["superseded"]
        assert past["wheel_list_sha256"] == pin
        assert live["sums_sha256"] == os.environ["OPERONSI_TEST_SUMS_SHA256"]
        for report in (live, past):
            assert report["platform"] == platform and report["runtime_sha256"] == SHA256
            assert report["mapping_sha256"] == mapping
            assert report["roles"] == Counter(r["role"] for r in report["results"])
            assert report["operators"] == len(report["results"])
        current = indexed(live["results"])
        older = indexed(past["results"])
        assert current.keys() == {k for k in expected if rows[k]["active"]}
        assert older.keys() == expected - current.keys()
        results[platform] = {**current, **older}
        assert live["cases"] == sum(len(r["replay"]) for r in current.values())
        assert past["comparisons"] == sum(len(r["replay"]) for r in older.values())
        assert past["executions"] == sum(len(r["execution"]["calls"]) for r in older.values())
    verified = {}
    for pair in sorted({k[:2] for k in expected}):
        path = paths[pair]
        for meta, source, files in _archived_files(pair, path.read_bytes()):
            key = identity(meta)
            assert key in expected and key not in verified
            base = rows[key]
            assert base["files"] == {k: sha256(v).hexdigest() for k, v in files.items()}
            assert base["wheel_sha256"] == digest(path) and base["wheel"] == path.name
            assert base["source_sha256"] == sha256(source).hexdigest()
            assert base["metadata_sha256"] == sha256(validation.canonical(meta)).hexdigest()
            cases = json.loads(files["validation.json"])["cases"]
            assert cases and len(cases) == len(base["comparisons"])
            for platform, indexed_reports in results.items():
                row = indexed_reports[key]
                for field in ("files", "wheel", "role", "wheel_sha256", "comparisons"):
                    assert row[field] == base[field], (key, field)
                if not base["active"]:
                    updated = tuple(row["superseded_by"])
                    assert updated == _reference_key(key, PREVIOUS_RELEASES[pair])
                    assert rows[updated]["active"]
                    for name in ("source_sha256", "metadata_sha256", "validation_sha256", "inputs",
                                 "outputs", "python_runtime"):
                        assert row[name] == base[name]
                execution = row["execution"]
                assert execution["declaration"] == meta["python_runtime"] == base["python_runtime"]
                assert execution["calls"] and execution["executable_sha256"] == executables[platform]
                assert ".".join(map(str, execution["version"])) == meta["python_runtime"]["version"]
                for saved, live in zip(cases, row["replay"], strict=True):
                    assert _compare(meta, saved, live["measurement"]) == live, key
            left, right = results["linux"][key], results["win32"][key]
            assert left["execution"]["calls"] == right["execution"]["calls"], key
            a = [v["measurement"] for v in left["replay"]]
            b = [v["measurement"] for v in right["replay"]]
            assert all(x["observed"] == y["observed"] for x, y in zip(a, b, strict=True))
            verified[key] = dict(identity=key, role=base["role"], comparisons_per_os=len(cases),
                                 equal_calls=len(left["execution"]["calls"]), active=base["active"],
                                 different_reference_versions=sum(x["reference"] != y["reference"] for x, y in zip(a, b)),
                                 different_reference_values=sum(x["expected"] != y["expected"] for x, y in zip(a, b)),
                                 max_deviation={p: max(r["measurement"]["deviation"] for r in data[key]["replay"])
                                                for p, data in results.items()})
    assert verified.keys() == expected
    return verified


def _probes(linux, windows, indexed, name):
    a, b = (indexed(reports[name]["results"]) for reports in (linux, windows))
    assert a.keys() == b.keys()
    outcomes, extra = Counter(), Counter()
    for k in a:
        x, y = a[k], b[k]
        if name == "candidates":
            for field in ("base", "original_run", "positive_calls", "role"):
                assert x[field] == y[field]
            assert {f: v for f, v in x["files"].items() if f != "validation.json"} == {
                f: v for f, v in y["files"].items() if f != "validation.json"}
        else:
            assert x["baseline"] == y["baseline"]
        assert x["python"] == y["python"] and x["all_rejected"] == y["all_rejected"]
        assert x["additional_metadata"] == y["additional_metadata"]
        extra.update(v["outcome"] for v in y["additional_metadata"])
        for first, second in zip(x["tests"], y["tests"], strict=True):
            for field in ("fault", "port", "inputs_sha256", "outcome", "outputs_sha256"):
                assert first.get(field) == second.get(field), (k, field)
            outcomes[second["outcome"]] += 1
    assert outcomes == linux[name]["outcomes"] == windows[name]["outcomes"]
    if name == "invalid":
        assert extra == linux[name]["extra_properties"] == windows[name]["extra_properties"]
    return dict(operators=len(a), outcomes=outcomes, extra_properties=extra)


def reconcile(pins, check_file, scratch, indexed, check_assets, check_candidates, pairs):
    platforms = {}
    for platform, files in pins["os_checks"].items():
        specs = pins if platform == "linux" else files
        reports = {k: _receipt(check_file(specs[k]), check_file(files["junit"][k]), k) for k in NAMES}
        assert all(r.get("platform", platform) == platform and r.get("runtime_sha256", SHA256) == SHA256
                   for r in reports.values())
        platforms[platform] = reports
    assert platforms.keys() == {"linux", "win32"}
    rows = indexed(read(check_file(pins["history"]))["registered"])
    verified = _verified_replays(rows, platforms, scratch, indexed)
    active = {k: r for k, r in rows.items() if r["active"]}
    for reports in platforms.values():
        assets = reports["assets"]
        pin = os.environ["OPERONSI_TEST_SUMS_SHA256"]
        assert assets["sums_sha256"] == reports["invalid"]["sums_sha256"] == pin
        assert reports["candidates"]["base_sums_sha256"] == pin
        assert not assets["public_url_fetch_tested"] and assets["network_downloads"] == 0
        assert assets["operators"] == len(active) and assets["receipts"] == len(assets["results"]) == 2 * len(active)
        receipts = defaultdict(list)
        for row in assets["results"]:
            receipts[tuple(row["identity"])].append(row)
        assert receipts.keys() == active.keys()
        for key, group in receipts.items():
            check_assets(active[key], group)
            assert group[0]["entries"] == group[1]["entries"]
    linux, windows = platforms["linux"], platforms["win32"]
    candidate = check_candidates(windows["candidates"], active, indexed(windows["invalid"]["results"]), pairs)
    assert all(r["tested_checks_pass"] for r in candidate["results"])
    summary = dict(same_physical_host=True, operating_systems=sorted(platforms),
                   local_supply_per_os=len(linux["assets"]["results"]),
                   current_probes_per_os=_probes(linux, windows, indexed, "invalid"),
                   candidate_probes_per_os=_probes(linux, windows, indexed, "candidates"))
    for current, name in ((True, "current"), (False, "superseded")):
        selected = [r for r in verified.values() if r["active"] == current]
        summary[name] = dict(operators=len(selected), roles=Counter(r["role"] for r in selected),
                             **{k: sum(r[k] for r in selected) for k in ("comparisons_per_os", "equal_calls",
                                  "different_reference_versions", "different_reference_values")})
    return dict(summary=summary, results=list(verified.values()),
                scope="Paired OS reruns of the same inputs, counted once. Superseded packages get no current credit.")
