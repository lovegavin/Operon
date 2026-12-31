"""Reconcile frozen, prospective and source-only results per docs/protocol/operator.md."""

from collections import Counter, defaultdict
from hashlib import sha256
import json
import os
from pathlib import Path
from xml.etree import ElementTree

import pytest

from operonsi import analysis
from operonsi.capsules import interpreter, validation
from operonsi.capsules.validation import canonical
from scientific_counts import ROLES, _bind, _category, source_counts
from scientific_observations import digest, folders, identity, read
from scripts.build_operator_runtime import SHA256
from scripts.form_candidates import VERSIONS, candidate
from scripts.stage_library_set import _prior
from test_packaged_scientific_replay import _packages, _write
from test_release_evidence_inventory import _portable_wheels, _validate
from test_source_evidence_inventory import _review
from test_source_role_inventory import _inventory


RELEASE = "7ea5a8d33433725eb3a455680e53a5f59183f254b375bf164f32054c4e392158"


def _indexed(items):
    rows = {tuple(r["identity"]): r for r in items}
    assert len(rows) == len(items)
    return rows


def _file(spec):
    path = Path(spec["path"])
    assert digest(path) == spec["sha256"], path
    return path


def _group_counts(rows):
    counts = {}
    for role in ROLES:
        group = [r for r in rows if r["role"] == role]
        positive = sum(r["positive_pass"] for r in group)
        rejected = sum(r["all_rejected"] for r in group)
        passed = sum(r["tested_checks_pass"] for r in group)
        counts[role] = dict(listed=len(group), measured=sum(bool(r["comparisons"]) for r in group),
                            comparisons=sum(r["comparisons"] for r in group), positive_pass=positive,
                            rejection_pass=rejected, tested_checks_pass=passed, gaps=len(group) - passed,
                            negative_outcomes=sum((Counter(r["negative_outcomes"]) for r in group), Counter()),
                            separate_valid_metadata_checks=sum(r["extra_properties"] for r in group),
                            five_files_checked=sum(len(r["files"]) == 5 for r in group),
                            successful_capsule=sum(bool(r["local_runs"]) for r in group))
    return counts


def _check_assets(row, receipts):
    assert len(receipts) == 2 and {r["offline_directory"] for r in receipts} == {True, False}
    for r in receipts:
        for k in ("wheel", "wheel_sha256", "files", "python_runtime"):
            assert r[k] == row[k]
        assert r["asset_plan_sha256"] == r["files"]["asset-plan.json"]
        assert not r["reused"] and not r["network_downloads"]
        expected = {a["id"]: a["sha256"] for a in r["entries"]}
        assert expected[row["python_runtime"]["asset"]] == SHA256
        assert {a["id"]: a["sha256"] for a in r["installed"]} == expected
        assert {a["id"]: a["state"] for a in r["before"]} == dict.fromkeys(expected, "plan_missing")
        assert {a["id"]: a["state"] for a in r["after"]} == dict.fromkeys(expected, "plan_ready")
        assert {a["id"]: a["observed"]["sha256"] for a in r["after"]} == expected


def _url_results(plans, doc, manifest):
    expected, consumers = {}, defaultdict(list)
    for key, entries in sorted(plans.items()):
        for entry in entries:
            links = [s["url"] for s in entry["sources"]]
            assert len(set(links)) == len(links) >= 2
            for url in links:
                pair = entry["sha256"], entry["size"]
                assert expected.setdefault(url, pair) == pair
                consumers[url].append(list(key))
    assert doc["sums_sha256"] == manifest and doc["operators"] == len(plans)
    assert doc["acceptance"] is False
    rows = {r["url"]: r for r in doc["results"]}
    assert rows.keys() == expected.keys() and len(rows) == len(doc["results"]) == doc["urls"]
    verified = set()
    for url, row in rows.items():
        assert row["required_by"] == consumers[url]
        assert (row["expected"], row["size"]) == expected[url]
        if row["outcome"] == "verified":
            assert (row["sha256"], row["bytes"]) == expected[url]
            verified.add(url)
        else:
            assert row["outcome"] == "unverified" and row["error_type"] and row["error"]
            assert "sha256" not in row and "bytes" not in row
    assert doc["verified"] == len(verified)
    counts = [[sum(s["url"] in verified for s in entry["sources"]) for entry in plan] for plan in plans.values()]
    assert all(counts)
    return dict(urls=len(rows), verified=len(verified), unverified=sorted(rows.keys() - verified),
                all_urls_verified=len(verified) == len(rows),
                operators_with_one_per_asset=sum(min(row) >= 1 for row in counts),
                operators_with_two_per_asset=sum(min(row) >= 2 for row in counts))


def _network(specs, plans, manifest):
    out = {}
    for platform, files in specs.items():
        report = _file(files["json"])
        doc = read(report)
        tree = ElementTree.parse(_file(files["junit"]))
        receipt, = [json.loads(p.get("value")) for p in tree.iter("property") if p.get("name") == "public_sources"]
        assert receipt.pop("sha256") == digest(report)
        assert dict(receipt, results=doc["results"]) == doc
        stats = _url_results(plans, doc, manifest)
        assert len(list(tree.iter("failure"))) == int(not stats["all_urls_verified"])
        out[platform] = dict(stats, results=doc["results"])
    return out


def _local_runs(observations, current):
    by_key = defaultdict(list)
    by_step = {}
    runs = {row["folder"]: row for row in observations["results"]}
    assert len(runs) == len(observations["results"]) == len({r["run"] for r in runs.values()})
    assert len({r["capsule"] for r in runs.values()}) == len(runs)
    paths = {p.name: p for p in folders()}
    assert runs.keys() == paths.keys()
    for name, row in runs.items():
        folder = paths[name]
        assert row["files"] == {p.name: digest(p) for p in folder.iterdir() if p.is_file()}
        for step in row["steps"]:
            key = tuple(step["identity"])
            for field in ("source_sha256", "metadata_sha256"):
                assert step[field] == current[key][field]
            if row["kind"] == "rejection":
                continue
            assert step["status"] == "succeeded"
            addr = row["run"], step["node"]
            assert addr not in by_step
            by_step[addr] = (key, name, row["capsule"], step["outputs_sha256"])
            by_key[key].append(dict(run=row["run"], folder=name, node=step["node"]))
    assert by_key.keys() == current.keys()
    return by_key, by_step


def _coverage(row, replay, probe, local, scope):
    comparisons = [r["measurement"] for r in replay]
    assert comparisons
    positive = all(m["conclusion"] == "pass" and 0 <= m["deviation"] <= m["tolerance"] for m in comparisons)
    invalid = probe["tests"]
    expected = set(row["inputs"])
    cases = {(v["port"], v["fault"]) for v in invalid}
    assert expected and {v["port"] for v in invalid} == expected and len(cases) == len(invalid)
    form_ports = {k for k, v in row["inputs"].items() if v == "form"}
    extras = probe["additional_metadata"]
    assert len(extras) == len(form_ports) and {v["port"] for v in extras} == form_ports
    for port in form_ports:
        tests = [v for v in invalid if v["port"] == port]
        assert len(tests) == 6 and all(v["upstream_form_guard"] for v in tests)
        assert {"missing_marker", "conflicting_marker", "row_width", "annotation_length",
                "boolean_numeric_cell"} < {v["fault"] for v in tests}
    rejects = all(t["outcome"] == "rejected" and t["error"] for t in invalid)
    assert rejects == probe["all_rejected"]
    stable = all(v["outcome"] == "unchanged" for v in extras)
    return dict(identity=probe["identity"], role=row["role"], scope=scope, files=row["files"],
                comparisons=len(comparisons), positive_pass=positive, all_rejected=rejects,
                negative_outcomes=Counter(t["outcome"] for t in invalid), local_runs=local,
                negative_gaps=[t for t in invalid if t["outcome"] != "rejected"],
                extra_properties=len(extras), extra_property_gaps=[v for v in extras if v["outcome"] != "unchanged"],
                tested_checks_pass=positive and rejects and stable)


def _candidates(report, current, samples, pairs):
    results = []
    by_id = _indexed(report["results"])
    expected = {k for k in current if k[:2] in VERSIONS}
    assert not report["registered"] and not report["candidate_capsules"]
    assert {tuple(v["base"]) for v in by_id.values()} == expected and len(by_id) == len(expected)
    for key, row in sorted(by_id.items()):
        base = tuple(row["base"])
        new, pair = candidate(base, pairs[base])
        assert key == new and key not in current
        files = {name: text.encode() for name, text in row["contents"].items()}
        assert row["files"] == {name: sha256(raw).hexdigest() for name, raw in files.items()}
        assert files["operator.py"] == pair[1].encode()
        validation.check_files(key, pair, files)
        cases = json.loads(files["validation.json"])["cases"]
        assert cases == [r["measurement"] for r in row["reference_replay"]]
        assert row["original_run"] == samples[base]["baseline"]
        old = samples[base]["tests"]
        assert [(t["port"], t["fault"], t["inputs_sha256"]) for t in old] == [
            (t["port"], t["fault"], t["inputs_sha256"]) for t in row["tests"]]
        category = _coverage(dict(row, inputs=pair[0]["inputs"]), row["reference_replay"], row, [], "candidate")
        gaps = [v for v, w in zip(old, row["tests"], strict=True)
                if v["outcome"] != "rejected" and w["outcome"] == "rejected"]
        results.append(dict(category, base=base, repaired_probes=len(gaps)))
    return dict(counts=_group_counts(results), results=results,
                repaired_probes=sum(r["repaired_probes"] for r in results),
                repaired_identities=sum(r["repaired_probes"] > 0 for r in results),
                scope=report["scope"], registered=False, candidate_capsules=False)


def _exchanges(spec, candidate_pin, candidates, tmp_path):
    from test_candidate_exchange import _roundtrip

    path = _file(spec["report"])
    report = read(path)
    suites = ElementTree.parse(_file(spec["junit"]))
    case, = suites.iter("testcase")
    assert all(case.find(k) is None for k in ("failure", "error", "skipped"))
    receipt, = case.findall("properties/property[@name='candidate_exchange']")
    fields = json.loads(receipt.get("value"))
    assert fields.pop("sha256") == digest(path)
    assert fields == {k: v for k, v in report.items() if k not in ("scope", "results")}
    assert fields["test_sha256"] == digest(Path(__file__).with_name("test_candidate_exchange.py"))
    assert fields["candidates_sha256"] == candidate_pin["sha256"]
    assert fields["base_sums_sha256"] == candidates["base_sums_sha256"]
    assert not fields["acceptance"] and not fields["registered"]
    assert fields["executions"] == fields["admitted"] == 0
    rows, packages, _ = _packages(Path(os.environ["OPERONSI_TEST_LIBRARY_DIR"]),
                                   fields["base_sums_sha256"], tmp_path / "wheels")
    bases = {tuple(r["base"]): r for r in candidates["results"]}
    plans = {v["folder"]: v for v in report["results"]}
    assert plans.keys() == {r["original_run"]["folder"] for r in bases.values()}
    assert fields["exchanged"] == fields["rejected_plans"] == len(plans) == len(report["results"])
    assert fields["roles"] == Counter(r["role"] for r in bases.values())
    seen, identities = set(), set()
    for original in folders():
        if original.name not in plans:
            continue
        saved = plans[original.name]
        rebuilt = _roundtrip(original, bases, rows, packages, tmp_path / "rebuilt")
        assert canonical(rebuilt) == canonical(saved)
        assert digest(path.with_name(saved["archive"])) == saved["archive_sha256"]
        seen.add(original.name)
        identities.update(tuple(r["identity"]) for r in saved["rejected"])
    assert seen == plans.keys() and identities == {tuple(r["identity"]) for r in bases.values()}
    assert fields["rejected_identities"] == len(identities) == len(bases)
    return fields


def _current(reports, tmp_path, network):
    history, scientific, cold = (reports[k] for k in ("history", "scientific", "assets"))
    invalid, obs, candidates = (reports[k] for k in ("invalid", "observations", "candidates"))
    manifest = os.environ["OPERONSI_TEST_SUMS_SHA256"]
    assert manifest == scientific["sums_sha256"] == cold["sums_sha256"] == invalid["sums_sha256"]
    assert candidates["base_sums_sha256"] == manifest
    assert history["wheel_list_sha256"] == os.environ["OPERONSI_HISTORY_WHEELS_SHA256"]
    assert all(doc["runtime_sha256"] == SHA256 for doc in (scientific, obs, invalid, candidates))
    assert history["platform"] == scientific["platform"] == invalid["platform"] == candidates["platform"]
    active, contents, _ = _packages(Path(os.environ["OPERONSI_TEST_LIBRARY_DIR"]), manifest, tmp_path / "base")
    registered = _indexed(history["registered"])
    for key, row in registered.items():
        row["identity"] = key
        assert row["active"] == (key in active)
    checked = _validate(registered, history["original"], active.keys())
    assert all(canonical(history[k]) == canonical(v) for k, v in checked.items())
    current = {key: registered[key] for key in active}
    cases, probes = _indexed(scientific["results"]), _indexed(invalid["results"])
    receipts = defaultdict(list)
    for row in cold["results"]:
        receipts[tuple(row["identity"])].append(row)
    assert current.keys() == cases.keys() == probes.keys() == receipts.keys()
    by_key, by_step = _local_runs(obs, current)
    published = _prior(Path(os.environ["OPERONSI_BASE_RELEASE"]), RELEASE)
    assert published.keys() == _portable_wheels().keys()
    results, pairs, plans = [], {}, {}
    for key, row in sorted(current.items()):
        assert all(row[k] == v for k, v in active[key].items())
        assert all(canonical(row[k]) == canonical(v) for k, v in cases[key].items())
        assert len(row["files"]) == 5
        _check_assets(row, receipts[key])
        probe = probes[key]
        bound = probe["baseline"]
        assert by_step[bound["run"], bound["node"]] == (
            key, bound["folder"], bound["capsule"], bound["outputs_sha256"])
        assert (bound["metadata_sha256"], bound["source_sha256"]) == tuple(interpreter._APPROVED[key])
        assert probe["python"] == row["execution"]["version"]
        released = row["wheel"] in published
        if released:
            assert row["wheel_sha256"] == published[row["wheel"]]
        kind = "released" if released else "development"
        result = _coverage(row, row["replay"], probe, by_key[key], kind)
        results.append(dict(result, wheel=row["wheel"], wheel_sha256=row["wheel_sha256"],
                            source_sha256=row["source_sha256"], metadata_sha256=row["metadata_sha256"],
                            cold_supply_checks=len(receipts[key]), calls=len(row["execution"]["calls"])))
        stem = key[2] if key[0] == "tables" else key[2].split(".", 1)[1]
        files = contents[row["wheel"]]
        plan = files[stem + "/asset-plan.json"]
        assert sha256(plan).hexdigest() == row["files"]["asset-plan.json"]
        plans[key] = json.loads(plan)["entries"]
        assert all(r["entries"] == plans[key] for r in receipts[key])
        if key[:2] in VERSIONS:
            pairs[key] = (json.loads(files[stem + "/operator.json"]), files[stem + "/operator.py"].decode())
    assert not cold["public_url_fetch_tested"]
    network_results = _network(network, plans, manifest)
    prospective = _candidates(candidates, current, probes, pairs)
    inactive = [dict(identity=k, role=r["role"] or "unresolved", has_runtime=bool(r["python_runtime"]),
                     validation_sha256=r["validation_sha256"], replayed=False)
                for k, r in sorted(registered.items()) if k not in current]
    historical = dict(registered=len(registered), noncurrent=len(inactive), results=inactive,
                      without_runtime=sum(not v["has_runtime"] for v in inactive),
                      superseded_with_runtime=sum(v["has_runtime"] for v in inactive))
    split = {scope: _group_counts([r for r in results if r["scope"] == scope]) for scope in ("released", "development")}
    return dict(counts=_group_counts(results), by_scope=split, results=results, release_manifest=RELEASE,
                active_manifest=manifest, public_url_fetch_tested=bool(network_results),
                public_source_probes=network_results, cold_supply_used_network=False,
                scope="Independent reference replay, cold local supply, local runs and direct invalid input probes. "
                      "A passed test set does not prove coverage of untested cases."), prospective, historical, pairs


def _source_changes(previous, current):
    def indexed(rows):
        data = {r["entry_point"]: r for r in rows["results"]}
        assert len(data) == len(rows["results"])
        for role in ROLES:
            target = rows["counts"][role]
            subset = [r for r in data.values() if r["role"] == role]
            assert target["listed"] == len(subset)
            assert target["measured"] == sum(bool(r["measurements"]) for r in subset)
            assert target["passed_measured_cases"] == sum(r["measured_without_difference"] for r in subset)
            assert target["discrepancies"] == sum(r["outcomes"].get("difference", 0) for r in subset)
        return data

    old, new = indexed(previous), indexed(current)
    assert old.keys() == new.keys()
    changes, counts = [], {}
    for role in ROLES:
        delta = {}
        for key in ("listed", "measured", "passed_measured_cases", "with_difference", "with_public_positive",
                    "discrepancies", "measurements", "protocol_validations"):
            delta[key] = current["counts"][role][key] - previous["counts"][role][key]
        counts[role] = delta
    for name, row in new.items():
        prior = old[name]
        assert all(row[k] == prior[k] for k in ("id", "role", "source", "index", "protocol_identity"))
        changed = [k for k in ("entry_file_sha256", "parameter_file_sha256", "input_output_contract_sha256",
                               "definition_sha256", "static_files_sha256") if prior[k] != row[k]]
        if changed or prior["outcomes"] != row["outcomes"] or prior["public_positive"] != row["public_positive"]:
            changes.append(dict(entry_point=name, role=row["role"], changed_digests=changed,
                                prior=prior["outcomes"], current=row["outcomes"],
                                first_measurement=not prior["measurements"] and bool(row["measurements"]),
                                now_no_difference=prior["has_difference"] and row["measured_without_difference"],
                                new_difference=not prior["has_difference"] and row["has_difference"]))
    return dict(changes=changes, counts=counts, scope="Changes in measured source cases, without identity transfer.")


def _progress_chain(spec, source, active):
    chain, seen = [], set()
    while spec:
        assert spec["sha256"] not in seen
        seen.add(spec["sha256"])
        previous = read(_file(spec))
        assert previous["acceptance"] is False and previous["summary"]["acceptance"] is False
        assert previous["original"]["counts"] == previous["summary"]["original"]
        assert previous["current"]["active_manifest"] == active["active_manifest"]
        past, present = _indexed(previous["current"]["results"]), _indexed(active["results"])
        assert past.keys() == present.keys()
        for key, now in present.items():
            assert all(past[key][k] == now[k] for k in ("files", "metadata_sha256", "source_sha256", "wheel_sha256"))
        chain.append(dict(prior=spec, **_source_changes(previous["original"], source)))
        source = previous["original"]
        spec = previous["inputs"].get("prior_progress")
    return chain


@pytest.mark.skipif(not os.getenv("OPERONSI_SCIENCE_INPUTS") or not os.getenv("OPERONSI_BASE_RELEASE"),
                    reason="Requires the original Studio 1.0.2 release and measured case archives")
def test_archived_portable_results_remain_bound_to_original_release(record_property):
    from scientific_portable import portable_results

    pins = read(Path(os.environ["OPERONSI_SCIENCE_INPUTS"]))
    if "portable" not in pins:
        pytest.skip("No original portable case archives supplied")
    published = _prior(Path(os.environ["OPERONSI_BASE_RELEASE"]), RELEASE)
    observations = read(_file(pins["observations"]))
    result = portable_results(pins["portable"], _file, RELEASE, published, observations)
    assert result["tasks"] == 5 and result["datasets"] == 10 and result["cross_os"] == 30
    assert all(tuple(key[:2]) in _portable_wheels().values() for key in result["identities"])
    record_property("archived_portable_results", canonical(result).decode())


@pytest.mark.skipif(not os.getenv("OPERONSI_SCIENCE_PROGRESS"), reason="Requires explicit measurement inputs")
def test_stage_two_progress(tmp_path, record_property):
    pins = read(Path(os.environ["OPERONSI_SCIENCE_INPUTS"]))
    docs = {k: read(_file(pins[k])) for k in ("history", "scientific", "assets", "observations", "invalid", "candidates")}
    assert all(d["acceptance"] is False for d in docs.values())
    _, sources = _review()
    entries = _inventory(sources)["rows"]
    assert canonical(entries) == canonical(docs["history"]["original"])
    source = source_counts(entries, [_file(spec) for spec in pins["source"]])
    active, prospective, historical, pairs = _current(docs, tmp_path, pins.get("network", {}))
    exchanges = {}
    if "candidate_exchange" in pins:
        exchanges = _exchanges(pins["candidate_exchange"], pins["candidates"], docs["candidates"], tmp_path / "plans")
        prospective["static_exchange"] = exchanges
    cross = {}
    if "os_checks" in pins:
        from scientific_cross_platform import reconcile

        cross = reconcile(pins, _file, tmp_path / "paired", _indexed, _check_assets, _candidates, pairs)
        checked = _indexed(cross["results"])
        for item in historical["results"]:
            verified = checked.get(item["identity"])
            assert bool(verified) == item["has_runtime"]
            if verified:
                assert not verified["active"]
                item.update(replayed=True, comparisons_per_os=verified["comparisons_per_os"],
                            operating_systems=cross["summary"]["operating_systems"])
        historical["independently_replayed"] = sum(r["replayed"] for r in historical["results"])
    network = {name: {k: v for k, v in row.items() if k != "results"}
               for name, row in active["public_source_probes"].items()}
    obs = docs["observations"]
    changes = _progress_chain(pins.get("prior_progress"), source, active)
    portable = {}
    if "portable" in pins:
        from scientific_portable import portable_results

        original_wheels = _prior(Path(os.environ["OPERONSI_BASE_RELEASE"]), RELEASE)
        portable = portable_results(pins["portable"], _file, RELEASE, original_wheels, obs)
    if "isolated" in pins:
        isolated = read(_file(pins["isolated"]))
        assert not isolated["acceptance"]
        root = Path(__file__).resolve().parents[1]
        if "script_sha256" in isolated:
            from scripts.replay_source_checks import ASSETS, PIN
            assert digest(root / "scripts/replay_source_checks.py") == isolated["script_sha256"]
            assert digest(ASSETS) == isolated["lock_sha256"] == PIN
            lock = read(ASSETS)
            assert isolated["runtime_sha256"] == lock["runtime_sha256"] == SHA256
            assert isolated["python"] == lock["executable_sha256"] and isolated["wheels"] == lock["wheels"]
            assert isolated["exit_code"] == 0 and isolated["public_inputs_supplied"] and isolated["classical_r_supplied"]
            matching, = [p for p in pins["source"] if p["sha256"] == isolated["junit_sha256"]]
            suites = ElementTree.parse(_file(matching))
            assert not list(suites.iter("skipped"))
            callers = {c.get("file") for c in suites.iter("testcase")}
            assert callers == isolated["tests"].keys()
        for name, expected in isolated["tests"].items():
            assert name.startswith("tests/test_source_") and digest(root / name) == expected
    previous = []
    for spec in pins.get("prior_runs", []):
        path = _file(spec)
        tree = ElementTree.parse(path)
        outcomes = Counter()
        for prop in tree.iter("property"):
            if prop.get("name").startswith("source_") and prop.get("name") not in {"source_review_roles"}:
                value = json.loads(prop.get("value"))
                if "conclusion" in value:
                    outcomes[value["conclusion"]] += 1
        previous.append(dict(file=path.name, suites=[{k: s.get(k) for k in ("tests", "skipped", "errors", "failures")}
                                                    for s in tree.iter("testsuite")], reported=outcomes))
    summary = dict(acceptance=False, runtime_sha256=SHA256, platform=docs["history"]["platform"],
                   current=active["counts"], original=source["counts"], candidate=prospective["counts"],
                   candidate_static_exchange=exchanges, paired_os=cross.get("summary"),
                   public_source_probes=network, source_delta=changes[0]["counts"] if changes else {},
                   portable={k: v for k, v in portable.items() if k not in ("public_runs", "synthetic", "identities")},
                   portable_identities=len(portable.get("identities", [])),
                   portable_additional_controls=len(portable.get("synthetic", [])),
                   historical_identities=historical["noncurrent"], workflows=obs["runs"], datasets=obs["datasets"],
                   independent_physical_recomputations_added=obs["independent_physical_recomputations_added"])
    payload = canonical(dict(summary=summary, inputs=pins, current=active, original=source, prospective=prospective,
                             history=historical, prior_runs=previous, observations=obs["results"], acceptance=False,
                             portable=portable, paired_os=cross, prior_progress=changes))
    _write(Path(os.environ["OPERONSI_SCIENCE_PROGRESS"]), payload)
    record_property("science_progress", canonical(dict(summary, sha256=sha256(payload).hexdigest())).decode())


@pytest.mark.parametrize("fault", ["entry_point", "operator", "source", "source_sha256", "parameters_sha256",
                                   "version", "protocol_identity", "acceptance"])
def test_source_proof_cannot_move_between_entries(fault):
    entry = dict(id="a", entry_point="a:A", source="a.py", entry_file_sha256="aa", parameter_file_sha256="bb",
                 declaration_version_in_source="1", protocol_identity=None, accepted_validation=None)
    proof = dict(operator="a", entry_point="a:A", source="a.py", source_sha256="aa", parameters_sha256="bb",
                 version="1", protocol_identity=None, acceptance=False)
    _bind(entry, proof)
    with pytest.raises(AssertionError):
        _bind(entry, dict(proof, **{fault: "different"}))


def test_controls_and_unknown_outcomes_do_not_establish_a_positive_comparison():
    assert _category({"conclusion": "invariant", "independent_comparison": False}) == "sensitivity"
    assert _category({"conclusion": "other"}) == "difference"
    assert _category({"conclusion": "rejection"}) == "rejection"
    with pytest.raises(AssertionError):
        _category({"conclusion": "matched", "reference": None})
    with pytest.raises(AssertionError):
        _indexed([{"identity": ["a", "1", "x"]}] * 2)


def test_one_url_does_not_verify_another_or_a_different_consumer():
    key = ("test", "1.0", "a")
    links = ["https://example.org/file", "https://example.org/archive/file"]
    plans = {key: [dict(sha256="pin", size=3, sources=[dict(url=u) for u in links])]}
    shared = dict(required_by=[list(key)], expected="pin", size=3)
    correct = dict(shared, url=links[0], outcome="verified", bytes=3, sha256="pin")
    failed = dict(shared, url=links[1], outcome="unverified", error="unavailable", error_type="OSError")
    doc = dict(acceptance=False, operators=1, sums_sha256="test", urls=2, verified=1, results=[correct, failed])
    counts = _url_results(plans, doc, "test")
    assert counts["operators_with_one_per_asset"] == 1 and counts["operators_with_two_per_asset"] == 0
    for change in (dict(bytes=4), dict(sha256="wrong"), dict(required_by=[]), dict(url=links[1])):
        with pytest.raises(AssertionError):
            _url_results(plans, dict(doc, results=[dict(correct, **change), failed]), "test")
