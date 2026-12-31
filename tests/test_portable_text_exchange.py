"""Pinned portable text I/O checks under docs/protocol/{operator,capsule-run}.md."""

from hashlib import sha256
from io import BytesIO
import json
import math
import os
from pathlib import Path

import pytest

from operonsi import analysis
from runtime_assets import supply_portable
from test_analysis_exchange_flow import analysis_cli
from test_codex_library_graph_live import _application, _change
from test_codex_portable_peer_live import _release_sums
from test_official_form_formats import _node
from test_public_case_matrix import _hash, _produce, _write
from text_io_cases import MALFORMED, TABLES, Table


INVALID = {
    "duplicate_header": "distinct nonempty column names", "empty_header": "distinct nonempty column names",
    "short": "Unexpected number of columns", "wide": "Unexpected number of columns",
    "no_rows": "no observations", "unclosed": "Invalid delimited input", "empty": "non-blank UTF-8 input",
}


def _graph(task, sources):
    readers, writers, inputs, outputs = [], [], {}, {}
    for key, table in sorted(sources.items()):
        inputs[key] = dict(type="text", file=key + table.suffix)
        kind = "csv" if table.delimiter == "," else "tsv"
        opts = dict(format=kind + ("_header" if table.header else "_no_header"),
                    columns=",".join(table.features))
        if table.annotations:
            opts["info_columns"] = ",".join(table.annotations)
        if not table.header:
            opts["column_names"] = ",".join(table.names)
        readers.append(dict(_node("read_table", "input." + key, **opts), id="r_" + key))
        writers.append(dict(_node("to_csv", "r_" + key + ".form"), id="w_" + key))
        outputs[key] = "w_" + key + ".csv"
    return dict(graph_id=task, inputs=inputs, nodes=readers + writers, outputs=outputs)


def _independent(pd, table, payload, *, exported=False):
    # Pandas' C parser with no spelling or missing-value inference. Keep
    # integers exact and check the sign of zero separately from equality.
    frame = pd.read_csv(BytesIO(payload), engine="c", dtype=str, na_filter=False,
                        sep="," if exported else table.delimiter, encoding="utf-8-sig",
                        names=None if exported or table.header else list(table.names))
    if exported:
        assert frame.columns.tolist() == [*table.features, *table.annotations]
    else:
        assert frame.to_dict("records") == table.records()

    def number(value):
        if value == "":
            return None
        if value.isdecimal():
            return int(value)
        return float(value)

    return dict(data=[[number(cell) for cell in row] for row in frame[list(table.features)].values.tolist()],
                features=list(table.features), annotations={k: frame[k].tolist() for k in table.annotations})


def _check(table, actual, reference):
    assert actual == reference
    for row, expected in zip(actual["data"], reference["data"], strict=True):
        for x, y in zip(row, expected, strict=True):
            if y == 0:
                assert math.copysign(1, x) == math.copysign(1, y)
    return dict(dims=["sample", "feature"], data=reference["data"],
                labels=dict(sample={str(i): i for i in range(len(reference["data"]))},
                            feature={k: i for i, k in enumerate(table.features)}),
                info=dict(missing_code=None, **reference["annotations"]),
                axis_info={"sample": list(table.annotations)} if table.annotations else {})


def _batch(pd, app, out, task, tables):
    graph = _graph(task, tables)
    raw = {k: t.text for k, t in tables.items()}
    proof, = _produce(app, out, task, graph, raw)
    record = json.loads((out / task / "record.json").read_bytes())["record"]
    forms = {step["id"]: step["outputs"]["form"] for step in record["steps"] if step["id"].startswith("r_")}
    exported, trials = {}, {}
    for key, table in tables.items():
        source = _independent(pd, table, table.text.encode())
        reference = table.reference()
        expected = _check(table, source, reference)
        form = forms["r_" + key]
        assert form == expected
        _check(table, dict(source, data=form["data"]), reference)
        payload = (out / task / (key + ".csv")).read_bytes()
        assert payload == record["result"][key].encode()
        assert sha256(payload).hexdigest() == proof["results"][key]
        reread = _independent(pd, table, payload, exported=True)
        _check(table, reread, reference)
        exported[key] = Table(payload.decode(), table.features, table.annotations, ".csv", ",")
        trials[key] = dict(input_sha256=table.digest, csv_sha256=proof["results"][key], reference=reference,
                           input_control=source, observed=form, csv_control=reread, expected=expected,
                           deviation=0, conclusion="pass")
    return proof, trials, exported


def _malformed(app, out):
    graph = _graph("bad_text", {"matrix": Table("")})
    saved = analysis_cli(app, "save", "--graph-stdin", stdin=analysis._encode(graph))
    assert saved["graph"] == graph
    results = {}
    for case, text in MALFORMED.items():
        args = ("build", "--revision", saved["revision"], "--inputs-stdin")
        body = analysis._encode(dict(matrix=text))
        row = dict(input=text, input_sha256=sha256(text.encode()).hexdigest(),
                   expected=INVALID[case], conclusion="rejected", graph=graph, revision=saved["revision"])
        if case == "empty":
            before = analysis_cli(app, "list")
            failure = analysis_cli(app, *args, stdin=body, error="invalid_inputs")
            assert INVALID[case] in failure["message"] and analysis_cli(app, "list") == before
            row.update(stage="build", observed=failure)
        else:
            capsule = analysis_cli(app, *args, stdin=body)["capsule_id"]
            failure = analysis_cli(app, "run", "--capsule", capsule, "--retain-forms", error="step_failed")
            run = failure["details"]["run_id"]
            record = analysis_cli(app, "result", "--capsule", capsule, "--run", run, "--include-failed")["record"]
            assert record["capsule_id"] == capsule and record["run_id"] == run
            assert record["revision"] == saved["revision"] and record["status"] == "failed"
            assert not {"result", "file_sha256", "result_sha256", "resume_from"}.intersection(record)
            step, = record["steps"]
            assert step["status"] == "failed" and step["id"] == "r_matrix" and "outputs" not in step
            assert step["operator"] == graph["nodes"][0]["operator"]
            assert INVALID[case] in record["error"]["message"]
            row.update(stage="reader", observed=record["error"], record=record, capsule=capsule, run=run)
        results[case] = row
        _write(out / ("invalid_" + case + ".json"), row)
    return results


@pytest.mark.skipif(not os.getenv("OPERONSI_TEXT_EXCHANGE"), reason="Requires pinned portable assets and an output folder")
def test_portable_text_exchange(tmp_path, record_property):
    import pandas as pd

    out = Path(os.environ["OPERONSI_TEXT_EXCHANGE"])
    out.mkdir()
    archive = Path(os.environ["OPERONSI_TEST_INITIATOR_ARCHIVE"])
    folder = archive.parent
    manifest = _hash(folder / "SHA256SUMS.txt")
    assert manifest == os.environ["OPERONSI_TEST_SUMS_SHA256"]
    sums = _release_sums(folder)
    wheel, = folder.glob("operonsi_library-operonsi-seed-*.whl")
    assert _hash(wheel) == sums[wheel.name]
    app = _application(tmp_path, record_property)
    assert app.proof["mode"] == "portable" and app.proof["archive_sha256"] == sums[archive.name]
    build = app.call("version")["build"]
    assert build == int(os.environ["OPERONSI_TEST_CANVAS_BUILD"])
    try:
        assert _change(app, "install", "--file", str(wheel))["digest"] == sums[wheel.name]
        runtime = supply_portable(app, tmp_path)
    finally:
        app.call("logout")
    app.login("alice", app.analyst)
    try:
        cases = sorted(k for k, t in TABLES.items() if t.delimiter in (",", "\t"))
        batches = []
        # Eight independent reader-writer pairs fill one local graph.
        for start in range(0, len(cases), 8):
            tables = {k: TABLES[k] for k in cases[start:start + 8]}
            first, trials, exported = _batch(pd, app, out, "load_" + str(start), tables)
            second, again, _ = _batch(pd, app, out, "reload_" + str(start), exported)
            assert first["results"] == second["results"] and first["ports"] == second["ports"]
            for k, trial in trials.items():
                assert trial["csv_sha256"] == again[k]["input_sha256"]
                assert trial["observed"] == again[k]["observed"]
            batches.append(dict(first=first, second=second, trials=trials, reread=again))
        rejected = _malformed(app, out)
        runs = [b[k]["run"] for b in batches for k in ("first", "second")]
        runs.extend(item["run"] for item in rejected.values() if "run" in item)
        assert len(set(runs)) == len(runs)
        assert not list((app.root / "data/analysis").glob("*/cache/*"))
    finally:
        app.call("logout")
    proof = dict(build=build, package=app.proof, manifest=manifest, runtime=runtime, wheel=sums[wheel.name],
                 test_sha256=_hash(Path(__file__)), inputs_sha256=_hash(Path(__file__).with_name("text_io_cases.py")),
                 batches=batches, rejected=rejected, runs=runs, reference="pandas.read_csv C engine and csv.reader",
                 version=pd.__version__, tolerance=0, metric="Exact numeric, sign, missingness, labels, metadata, "
                 "exported cells and repeat output bytes. Structural errors stop before any result.",
                 limitations="Synthetic UTF-8 CSV and TSV only. IDs are sample annotations, not uniqueness constraints. "
                 "No inference of units, representations or arbitrary delimiters.",
                 physical_delegations=0, physical_recomputations=0, acceptance=False)
    _write(out / "text.json", proof)
    record_property("text_exchange_sha256", _hash(out / "text.json"))
