"""Source-only matching and denominators for docs/protocol/operator.md comparisons."""

from collections import Counter, defaultdict
from hashlib import sha256
import json
from pathlib import Path
from xml.etree import ElementTree

from field_controls import PACKAGE, PINS
from field_observations import BASE, SOURCES
from scientific_observations import digest, read
from public_table_pins import FILES, PUBLIC_ARRAYS
from scripts.build_official_library import SEED


ROLES = ("reader", "computation", "writer", "unresolved")
POSITIVES = {"matched", "pass"}
NEGATIVES = {"rejected", "rejection"}
CONTROLS = {"univariate_controls", "ordered_controls", "group_controls"}


def _public_source(kind, proof):
    iris = read(BASE / "expected.json")["iris"]["sha256"]
    if kind == "source_influence" and proof["case"] == "iris":
        assert digest(BASE / "bezdekIris.data") == iris
        return iris
    provenance = proof.get("provenance")
    if not isinstance(provenance, dict):
        return None
    source = provenance.get("source")
    value = (source if isinstance(source, dict) else provenance).get("sha256")
    if kind == "source_static_material":
        pins = {
            "1010930": "86dba2caa5db47190d7d8adad9a249c33c7a82b54b8da04a457c239c1ab1dadf",
            "1010995": "a62ba809cad446c2e7adc11e011f46e122f0c88a65a0356d853b34f4baf0a4c1",
        }
        cod = provenance.get("cod")
        assert cod in pins and provenance.get("file") == f"cod_{cod}.cif"
        assert value == pins[cod], (cod, value)
        return value
    known = {d["sha256"] for d in SOURCES.values()} | {
        iris, PINS[PACKAGE], *(pin for _, pin in FILES.values()), *(pin for _, pin in PUBLIC_ARRAYS.values()), "b0793d2adda0fa6ae899c03989482bff9a42d3d5690fc7e3648f2795d730c23a"}
    assert value in known, value
    return value


def _bind(entry, proof):
    assert proof["protocol_identity"] is None and proof["acceptance"] is False
    for original, measured in (("id", "operator"), ("entry_point", "entry_point"), ("source", "source"),
                               ("entry_file_sha256", "source_sha256"),
                               ("parameter_file_sha256", "parameters_sha256"),
                               ("declaration_version_in_source", "version")):
        assert entry[original] == proof[measured], (entry["entry_point"], measured)
    assert entry["protocol_identity"] is None and entry["accepted_validation"] is None


def _category(proof):
    conclusion = proof["conclusion"]
    if conclusion in POSITIVES:
        assert proof["reference"]
        return "positive"
    if conclusion in NEGATIVES:
        return "rejection"
    if conclusion == "invariant":
        assert proof["independent_comparison"] is False
        return "sensitivity"
    return "difference"


def _helpers(kind, proof, cache):
    raw = proof.get("helper_sha256", {})
    if isinstance(raw, str):
        names = {"group_sensitivity": "_matrix_common", "source_groups": "_matrix_common",
                 "source_prediction": "_b82_common", "source_result_report": "_native_results",
                 "source_classifier": "_metric_common", "source_effect_plot": "_plot_helpers"}
        raw = {names[kind]: raw}
    if "plot_helper_sha256" in proof:
        raw = dict(raw, _plot_helpers=proof["plot_helper_sha256"])
    folder = SEED / "src/task/step/steps"
    root = Path(__file__).resolve().parents[1]
    checked = {}
    reader = proof.get("reader_helpers", {})
    if reader:
        assert kind == "source_material_array"
        base = SEED / "src/reader/readers"
        expected_paths = {base / "_array_values.py", root / "src/core/numeric.py"}
        if proof["operator"] == "ZarrReader":
            expected_paths.add(base / "_labels.py")
        assert set(reader) == {p.relative_to(root).as_posix() for p in expected_paths}
        for name, expected in reader.items():
            path = root / name
            if path not in cache:
                cache[path] = digest(path)
            assert cache[path] == expected, (kind, path)
            checked[name] = expected
    elif kind == "source_material_array":
        raise AssertionError("Missing reader dependency evidence")
    for name, expected in raw.items():
        if name in ("metadata.py", "src/core/forms/metadata.py"):
            path = root / "src/core/forms/metadata.py"
        else:
            path = folder / (Path(name).stem + ".py")
            assert name in (path.stem, path.name, path.relative_to(root).as_posix())
        if path not in cache:
            cache[path] = digest(path)
        assert cache[path] == expected, (kind, path)
        checked[path.relative_to(root).as_posix()] = expected
    return checked


def _measurements(files, index):
    helpers = {}
    sources = {digest(p): p.name for p in Path(__file__).parent.glob("*.py")}
    seen, skipped, results = set(), [], defaultdict(list)
    for path in files:
        tree = ElementTree.parse(path)
        suites = list(tree.iter("testsuite"))
        assert suites and all(s.get("failures") == s.get("errors") == "0" for s in suites)
        cases = list(tree.iter("testcase"))
        assert len(cases) == sum(int(s.get("tests")) for s in suites)
        previous = len(seen)
        for case in cases:
            assert case.find("failure") is None and case.find("error") is None
            test_id = case.get("classname") + "::" + case.get("name")
            if case.find("skipped") is not None:
                skipped.append(dict(file=path.name, test=test_id, reason=case.find("skipped").get("message")))
                continue
            for prop in case.findall("properties/property"):
                kind = prop.get("name")
                if kind in CONTROLS:
                    continue
                assert kind.startswith("source_") or kind == "group_sensitivity", kind
                raw = prop.get("value")
                proof = json.loads(raw)
                entry = index[proof["entry_point"]]
                _bind(entry, proof)
                key = (test_id, kind, entry["entry_point"])
                assert key not in seen, key
                seen.add(key)
                driver = sources[proof["test_sha256"]]
                caller = case.get("classname").split(".")[-1] + ".py"
                if driver != caller:
                    assert caller == "test_source_public_tables.py" and driver in {
                        "test_source_normality_measurements.py", "test_source_count_table_measurements.py",
                        "test_source_scale_measurements.py"}
                category = _category(proof)
                result = dict(xml=path.name, test=test_id, property=kind, case=proof.get("case"),
                              sha256=sha256(raw.encode()).hexdigest(), test_sha256=proof["test_sha256"],
                              driver=driver, caller=caller, helpers=_helpers(kind, proof, helpers),
                              conclusion=proof["conclusion"], category=category,
                              public_source_sha256=_public_source(kind, proof),
                              includes_rejection=category == "rejection" or bool(proof.get("rejected")))
                if category == "difference":
                    result.update(issue=proof.get("issue"), deviation=proof.get("deviation"),
                                  errors=proof.get("errors"), tolerance=proof.get("tolerance"))
                if proof.get("lost"):
                    result["lost"] = proof["lost"]
                results[entry["entry_point"]].append(result)
        assert len(seen) > previous
    return results, skipped


def source_counts(entries, paths):
    index = {r["entry_point"]: r for r in entries}
    assert len(index) == len(entries)
    measured, skipped = _measurements(paths, index)
    rows = []
    for key, r in sorted(index.items()):
        cases = measured.get(key, [])
        counts = Counter(c["category"] for c in cases)
        clean = counts["positive"] > 0 and not counts["difference"]
        row = {k: r[k] for k in ("entry_point", "id", "source", "index", "entry_file_sha256", "definition_sha256",
                                 "parameter_file_sha256", "static_files_sha256", "input_output_contract_sha256")}
        rows.append(dict(row, role=r["review_role"] or "unresolved", boundary=r["boundary"]["disposition"],
                         protocol_identity=None, protocol_validations=0, measurements=cases, outcomes=counts,
                         has_positive=counts["positive"] > 0, measured_without_difference=clean,
                         has_difference=counts["difference"] > 0, has_rejection=any(c["includes_rejection"] for c in cases),
                         public_positive=any(c["public_source_sha256"] and c["category"] == "positive" for c in cases)))
    counts = {}
    for role in ROLES:
        group = [r for r in rows if r["role"] == role]
        n = len(group)
        measured = sum(bool(r["measurements"]) for r in group)
        passed = sum(r["measured_without_difference"] for r in group)
        counts[role] = dict(listed=n, measured=measured, unmeasured=n - measured,
                            positive_compared=sum(r["has_positive"] for r in group),
                            passed_measured_cases=passed, pending_or_different=n - passed,
                            with_difference=sum(r["has_difference"] for r in group),
                            with_rejection=sum(r["has_rejection"] for r in group),
                            with_public_positive=sum(r["public_positive"] for r in group),
                            measurements=sum(len(r["measurements"]) for r in group),
                            discrepancies=sum(r["outcomes"]["difference"] for r in group),
                            protocol_validations=0, missing_protocol_delivery=n)
    assert sum(d["listed"] for d in counts.values()) == len(entries)
    return dict(counts=counts, skipped=skipped, results=rows,
                scope="Source units. At least one positive comparison and no reported differences in the selected "
                      "cases. Partial coverage and expected rejections do not confer protocol identity or acceptance.")
