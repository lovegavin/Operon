"""Recheck packaged Newick trees and complete Form outputs under docs/protocol/operator.md."""

from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import json
import os
from pathlib import Path
import sys

import pytest

from operonsi.capsules import interpreter, python_runtime, validation
from operonsi.libraries.package import file_sha256
from runtime_assets import install
from scripts import build_newick_library as lib
from scripts import independent_library, library_maintenance
from scripts.verify_operator_assets import operators
from test_newick import NAME, ORIGINALS, examples, expected, negatives, original_cases, reference
from test_tabular_roundtrip import readback


def digest(obj):
    return sha256(validation.canonical(obj)).hexdigest()


def _environment(tmp_path, data, pair):
    meta, source = pair
    work = tmp_path / meta["operator_id"]
    env = interpreter._prepare(work, meta, data)
    version = interpreter._verify_environment(env, meta, source, 30)
    executable = python_runtime.executable(work)
    assert executable.resolve().is_relative_to(work.resolve()) and not executable.samefile(sys.executable)
    assert tuple(version) == (3, 12, 16)
    return env, file_sha256(executable), list(version)


def _run(env, pair, inputs, opts):
    before = digest([inputs, opts])
    interpreter._validate_values(inputs, pair[0]["inputs"])
    result = interpreter._run(env, pair, inputs, opts)
    interpreter._validate_values(result, pair[0]["outputs"])
    assert digest([inputs, opts]) == before
    step = {"id": "verify"}
    interpreter._complete(step, result, pair[0], {})
    assert step["port_sha256"] == {k: digest(v) for k, v in result.items()}
    assert step["outputs_sha256"] == digest(result)
    return result, dict(inputs_sha256=digest(inputs), parameters=opts, outputs_sha256=digest(result))


def _secondary(phylo, path):
    tree = phylo.read(str(path), "newick")
    nodes = list(tree.find_clades(order="postorder"))
    parents = {child: i for i, node in enumerate(nodes) for child in node.clades}
    return [dict(parent=parents.get(n), label=n.name, length=n.branch_length, leaf=n.is_terminal(),
                 depth=len(tree.get_path(n))) for n in nodes]


def test_measured_newick_from_package(tmp_path):
    dendropy = pytest.importorskip("dendropy")
    bio = pytest.importorskip("Bio")
    phylo = pytest.importorskip("Bio.Phylo")
    assert dendropy.__version__ == "5.1.3"
    data = tmp_path / "data"
    data.mkdir()
    asset = install(data)
    wheel = lib.build(tmp_path / "wheel")
    (meta, files), = operators(wheel)
    key = meta["library_id"], meta["library_version"], meta["operator_id"]
    assert meta == lib.metadata(NAME) and files["operator.py"] == lib.source(NAME)
    pair = meta, files["operator.py"].decode()
    validation.check_files(key, pair, files)
    env, binary, version = _environment(tmp_path, data, pair)
    saved = json.loads(files["validation.json"])["cases"]
    originals = {s["key"]: s["text"].encode() for case in saved if (s := case["input"])["key"] in ORIGINALS}
    fixtures = {k: (raw, opts, notes) for k, raw, opts, notes in [*examples(), *original_cases(originals)]}
    assert len(saved) == len(fixtures) == 102
    assert sorted(fixtures) == sorted(item["input"]["key"] for item in saved)

    def check(row):
        request = row["input"]
        label = request["key"]
        raw, opts, notes = fixtures[label]
        assert request["file_sha256"] == sha256(raw).hexdigest() and request["size"] == len(raw)
        text = raw.decode("utf-8")
        assert request["text"] == text and row["parameters"] == opts
        assert request["runtime"] == "CPython 3.12.16" and request["container"] == "Newick"
        assert all(text[start:start+len(note)] == note for start, note in notes)
        path = tmp_path / label
        path.write_bytes(raw)
        table = reference(path, notes)
        assert table == request["reference_table"]
        if label in ORIGINALS:
            assert _secondary(phylo, path) == request["secondary"] == table["rows"]
        assert path.read_bytes() == raw
        wanted = expected(table, opts)
        actual, call = _run(env, pair, {"text": text}, opts)
        assert validation.canonical(actual) == validation.canonical(wanted)
        assert row["metric"] == "exact" and row["tolerance"] == row["deviation"] == 0
        assert row["reference"]["implementation"].startswith("DendroPy Tree.get")
        assert request["platforms"][sys.platform]["dendropy"] == dendropy.__version__
        form = actual["form"]
        a, b = form["dims"]
        names = sorted(form["labels"][a], key=form["labels"][a].get)
        codes = form["info"]["encoders"][b]["parent"]
        for index, (node, cells) in enumerate(zip(table["rows"], form["data"], strict=True)):
            parent = node["parent"]
            if parent is None:
                assert index == len(names)-1 and cells[0] is None and cells[2] == 0
            else:
                assert parent > index and codes[names[parent]] == cells[0]
                assert cells[2] == 1 + form["data"][parent][2]
        measure = dict(row, expected=wanted, observed=actual, deviation=0, conclusion="pass")
        delta = {k: int(validation.canonical(measure[k]) != validation.canonical(row[k]))
                 for k in ("expected", "observed")}
        assert not any(delta.values())
        return call, dict(measurement=measure, difference_from_record=delta)

    def reject(record):
        label, inputs, opts = record
        before = digest([inputs, opts])
        with pytest.raises(ValueError) as failure:
            interpreter._run(env, pair, inputs, opts)
        reason = str(failure.value)
        assert before == digest([inputs, opts])
        assert reason and all(x not in reason for x in ("Traceback", "operator exited", "timeout"))
        return label, dict(input_sha256=before, reason=reason)

    with ThreadPoolExecutor(max_workers=4) as pool:
        rows = list(pool.map(check, saved))
        rejected = dict(pool.map(reject, negatives()))
    assert len(rejected) == 124
    execution = dict(declaration=meta["python_runtime"], executable_sha256=binary,
                     version=version, calls=[row[0] for row in rows])
    result = dict(identity=list(key), wheel=wheel.name, wheel_sha256=file_sha256(wheel),
                  files={k: sha256(v).hexdigest() for k, v in files.items()},
                  execution=execution, replay=[row[1] for row in rows], rejections=rejected)
    assert library_maintenance._measure(result, meta, saved) == execution["calls"]
    report = dict(results=[result], runtime_sha256=asset["sha256"], platform=sys.platform,
                  direct_dendropy=dendropy.__version__, direct_biopython=bio.__version__,
                  secondary_files=sorted(originals), studio_admission_tested=False)
    if output := os.getenv("OPERONSI_NEWICK_REPLAY"):
        with Path(output).open("xb") as stream:
            stream.write(validation.canonical(report))


@pytest.mark.skipif(not os.getenv("OPERONSI_TEST_TABULAR_ROUNDTRIP_PUBLIC"), reason="Needs the published writer")
def test_newick_feeds_published_writer(tmp_path):
    pd = pytest.importorskip("pandas")
    data = tmp_path / "data"
    data.mkdir()
    install(data)
    writer = Path(os.environ["OPERONSI_TEST_TABULAR_ROUNDTRIP_PUBLIC"]) / independent_library.TABULAR_ROUNDTRIP
    independent_library.check_package(writer)
    (target, supplies), = operators(writer)
    output_pair = target, supplies["operator.py"].decode()
    downstream, _, _ = _environment(tmp_path, data, output_pair)
    (meta, files), = operators(lib.build(tmp_path / "wheel"))
    pair = meta, files["operator.py"].decode()
    env, _, _ = _environment(tmp_path, data, pair)

    def roundtrip(row):
        req = row["input"]
        actual, _ = _run(env, pair, {"text": req["text"]}, row["parameters"])
        assert actual == row["observed"]
        form = actual["form"]
        for fmt in ("csv", "tsv"):
            options = dict(format=fmt, missing="empty")
            result, _ = _run(downstream, output_pair, {"form": form}, options)
            filename = req["key"] + "." + fmt
            readback(pd, tmp_path / filename, result, form, options)
            assert result["summary"]["omitted_info"] == ["encoders", "missing_code"]
            assert result["summary"]["missing"] == actual["summary"]["missing_lengths"] + 1
        return req["key"]

    with ThreadPoolExecutor(max_workers=4) as pool:
        visited = list(pool.map(roundtrip, json.loads(files["validation.json"])["cases"]))
    assert len(set(visited)) == len(visited) == 102
