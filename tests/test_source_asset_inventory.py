"""Read-only historical file checks under docs/protocol/{asset-plan,operator,operator-library}.md."""

from collections import Counter
from hashlib import sha256
import json
import os
from pathlib import Path

import pytest

from operonsi.assets import AssetError, plan
from scripts.build_official_library import SEED
from test_source_evidence_inventory import _digest, _review


STALE = {"brennan_prediger", "conger_kappa", "gwet_ac1", "krippendorff_alpha",
         "min_max_scale", "robust_scale", "softmax", "zscore"}


def _historical(path, kind):
    raw = path.read_bytes()
    document = json.loads(raw)
    assert document["source"]["type"] == kind and plan.historical_record(document)
    body = {k: v for k, v in document.items() if k not in ("plan_id", "created_at")}
    assert plan._digest(body) == document["plan_id"]
    assert document["bytes_total"] == sum(entry.get("size", 0) for entry in document["entries"])
    assert ("environment" if kind == "operator" else "environments") in document
    with pytest.raises(AssetError) as error:
        plan.require_current_plan(document)
    assert error.value.code == "asset_plan_read_only"
    assert raw == path.read_bytes()
    return document, sha256(raw).hexdigest()


def _selectors(document):
    items = {}
    for entry in document["entries"]:
        key = "@".join(entry[k] for k in ("id", "platform", "version"))
        assert key not in items
        items[key] = entry
    return items


def _sources(entry):
    sources = {}
    for item in entry["sources"]:
        digest = sha256(item["url"].encode()).hexdigest()
        assert digest not in sources
        sources[digest] = {k: v for k, v in item.items() if k != "url"}
    return sources


def _difference(local, aggregate):
    left, right = _sources(local), _sources(aggregate)
    missing, added = sorted(left.keys() - right.keys()), sorted(right.keys() - left.keys())
    changes = []
    for key in sorted(left.keys() & right.keys()):
        a, b = left[key], right[key]
        for field in sorted(a.keys() | b.keys()):
            if field not in a or field not in b or a[field] != b[field]:
                changes.append(dict(url_sha256=key, field=field, local=a.get(field), aggregate=b.get(field),
                                    state="aggregate_only" if field not in a else "local_only" if field not in b
                                    else "changed"))
    assert {k: v for k, v in local.items() if k != "sources"} == {
        k: v for k, v in aggregate.items() if k != "sources"}
    return dict(local_only=missing, aggregate_only=added, changes=changes, local_sha256=_digest(local),
                aggregate_sha256=_digest(aggregate), same_objects=not (missing or added or changes),
                exact_match=local == aggregate)


def test_plan_evidence_distinguishes_missing_source_fields_from_changes():
    a = {"url": "example-a", "size": 9, "sha256": "a" * 64}
    b = {"url": "example-b"}
    compared = _difference(dict(sources=[a, b]), dict(sources=[b, a]))
    assert compared["same_objects"] and not compared["exact_match"]
    compared = _difference(dict(sources=[a, b]), dict(sources=[dict(url="example-a", size=8), {"url": "example-c"}]))
    assert len(compared["local_only"]) == len(compared["aggregate_only"]) == 1
    assert [(x["field"], x["state"]) for x in compared["changes"]] == [("sha256", "local_only"), ("size", "changed")]
    with pytest.raises(AssertionError):
        _sources(dict(sources=[a, a]))


def _inventory():
    _, original = _review()
    manifest = json.loads((SEED / "library.json").read_bytes())
    operators = {r["id"]: r for r in manifest["operators"]}
    index = {(kind, r["id"]): r for kind in ("operator", "reader")
             for r in json.loads((SEED / (kind + "_index.json")).read_bytes())}
    aggregate, sha = _historical(SEED / "asset-plan.json", "library")
    combined = _selectors(aggregate)
    linked, rows, selectors, uses = set(), [], {}, Counter()
    for source in original:
        identifier, kind = source["id"], source["index"]
        item = index.pop((kind, identifier))
        file = SEED / source["source"]
        assert item["doc"] == source["source"] and file.is_file()
        description = item["description"].strip()
        assert not source["required_assets"]
        row = dict(kind=kind, id=identifier, source=source["source"], source_sha256=source["entry_file_sha256"],
                   parameter_file_sha256=source["parameter_file_sha256"], definition_sha256=source["definition_sha256"],
                   entry_point=source["entry_point"], declared_version=source["declaration_version_in_source"],
                   description_sha256=_digest(description) if description else None,
                   historical_plan=None, required_assets=source["required_assets"],
                   dependency_count=len(source["dependencies"]),
                   current_evidence=None, scientific_comparisons=0)
        rows.append(row)
        path = file.with_suffix(".asset-plan.json")
        if kind == "reader":
            assert not path.exists()
            continue
        entry = operators.pop(manifest["library"]["name"] + "." + identifier)
        assert not entry["artifacts"] and _digest(entry) == source["manifest_entry_sha256"]
        assert path not in linked
        linked.add(path)
        stored, digest = _historical(path, "operator")
        assert stored["source"]["operator"] == identifier
        version = stored["source"]["version"]
        environment = stored["environment"]
        assert aggregate["environments"][identifier] == environment
        local = _selectors(stored)
        assert sorted(local) == sorted(aggregate["operators"][identifier])
        for key, asset in local.items():
            diff = _difference(asset, combined[key])
            details = dict(diff, has_integrity=("sha256" in asset and "size" in asset),
                           source_count=len(asset["sources"]),
                           source_digests=sum("sha256" in s for s in asset["sources"]))
            assert selectors.setdefault(key, details) == details
            uses[key] += 1
        row["historical_plan"] = dict(path=path.relative_to(SEED).as_posix(), file_sha256=digest,
            plan_id=stored["plan_id"], version=version, same_version=version == row["declared_version"],
            environment_sha256=_digest(environment), python=environment["python"],
            requirements=len(environment["requirements"]), selectors=sorted(local),
            different_sources=[k for k in sorted(local) if not selectors[k]["exact_match"]],
            missing_integrity=[k for k in sorted(local) if not selectors[k]["has_integrity"]])
    assert not operators and not index
    assert linked == set((SEED / "src").rglob("*.asset-plan.json"))
    assert set(aggregate["operators"]) == set(aggregate["environments"]) == {
        r["id"] for r in rows if r["kind"] == "operator"}
    assert combined.keys() == selectors.keys()
    assert not any((SEED / "src").rglob("*.md"))
    assert not any((SEED / "src").rglob("*validation.json"))
    return rows, {k: dict(v, uses=uses[k]) for k, v in selectors.items()}, sha


def test_review_every_historical_plan_without_installation_or_conversion(record_property):
    rows, selectors, aggregate_sha256 = _inventory()
    plans = [r["historical_plan"] for r in rows if r["historical_plan"]]
    mismatches = sorted(r["id"] for r in rows if r["historical_plan"] and not r["historical_plan"]["same_version"])
    assert set(mismatches) == STALE
    issues = [v for v in selectors.values() if not v["exact_match"]]
    fields = Counter(f"{v['field']}_{v['state']}" for x in issues for v in x["changes"])
    assert fields == {"size_aggregate_only": 7, "size_changed": 1, "sha256_local_only": 1}
    added = sum(len(x["aggregate_only"]) for x in issues)
    assert added == 2 and not any(x["local_only"] for x in issues)
    assert len(plans) == 1079 and len(rows) == 1190
    assert sum(bool(p["selectors"]) for p in plans) == 61
    assert len(selectors) == 20 and len(issues) == 5
    references = sum(v["uses"] for v in selectors.values())
    assert references == 68 and sum(v["uses"] for v in issues) == 35
    affected = sum(bool(p["different_sources"]) for p in plans)
    incomplete = sum(bool(p["missing_integrity"]) for p in plans)
    unpinned = sum(v["uses"] for v in selectors.values() if not v["has_integrity"])
    assert (affected, incomplete, unpinned) == (34, 60, 64)
    summary = dict(acceptance=False, historical_entries=len(rows), historical_operator_plans=len(plans),
                   reader_entries_without_plans=len(rows)-len(plans), historical_plans_admitted=0,
                   empty_plans=sum(not p["selectors"] for p in plans), version_disagreements=mismatches,
                   distinct_selectors=len(selectors), selector_references=references,
                   references_without_entry_digest_or_size=unpinned, methods_with_incomplete_entries=incomplete,
                   selectors_with_different_sources=len(issues), affected_methods=affected, source_field_changes=fields,
                   additional_aggregate_urls=added, environments=len({p["environment_sha256"] for p in plans}),
                   historical_python=Counter(p["python"] for p in plans),
                   unpopulated_index_descriptions=Counter(r["kind"] for r in rows if not r["description_sha256"]),
                   current_evidence_inherited=0, files_downloaded=0, aggregate_sha256=aggregate_sha256)
    data = json.dumps(dict(summary=summary, entries=rows, selectors=selectors), ensure_ascii=False, sort_keys=True,
                      indent=2, allow_nan=False).encode()
    if path := os.getenv("OPERONSI_HISTORICAL_ASSET_REVIEW"):
        with Path(path).open("xb") as destination:
            destination.write(data)
    record_property("historical_assets", json.dumps(dict(summary, sha256=sha256(data).hexdigest())))
