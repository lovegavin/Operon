"""Offline Iris comparison for docs/protocol/{graph,capsule,capsule-run}.md."""

from contextlib import closing
from decimal import Decimal
from hashlib import sha256
import json
import math
from pathlib import Path
import sqlite3
import sys
import tempfile
from xml.etree import ElementTree


ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "tests/fixtures/observations"
FIELDS = ("sepal_length", "sepal_width", "petal_length", "petal_width")
TABLE_RELEASE = "1.4.2"
PREVIOUS_RELEASE = "1.3.0"
MVP_RELEASE = "1.0.2"
PORTS = {"groups": "table.group", "svg": "chart.bar", "report": "report.summary"}
SVG = "{http://www.w3.org/2000/svg}"


def _json(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False, separators=(",", ":"))


def _digest(text):
    return sha256(text.encode()).hexdigest()


def _graph(release=TABLE_RELEASE):
    if release not in (MVP_RELEASE, PREVIOUS_RELEASE, TABLE_RELEASE):
        raise ValueError("Unknown Iris test library")
    nodes, outputs = [], {}
    for field in FIELDS:
        for port, name in PORTS.items():
            key = field + "_" + port
            grouped = port == "groups"
            nodes.append(dict(id=key, operator=dict(library_id="tables", library_version=release, operator_id=name),
                              inputs={"csv": "input.iris"} if grouped else {"groups": field + ("_groups.groups" if release == MVP_RELEASE else "_groups.form")},
                              params={"group": "species", "value": field} if grouped else {}))
            if not grouped or release == MVP_RELEASE:
                outputs[key] = key + "." + port
    return dict(graph_id="iris", inputs={"iris": {"file": "iris.csv", "type": "text"}},
                nodes=nodes, outputs=outputs)


def _reference(raw, spec):
    # Independent of the operator's CSV reader, decimal accumulator and floating-point division.
    rows = [line.split(",") for line in raw.splitlines()]
    assert len(rows) == 150 and all(len(row) == 5 for row in rows)
    query = ("SELECT field, species, count(*), sum(mm) FROM measurements "
             "GROUP BY field, species ORDER BY field, species")
    result = {field: [] for field in FIELDS}
    with closing(sqlite3.connect(":memory:")) as db:
        db.execute("CREATE TABLE measurements (field TEXT, species TEXT, mm INTEGER)")
        db.executemany("INSERT INTO measurements VALUES (?, ?, ?)",
                       ((field, row[-1], int(value.replace(".", ""))) for row in rows
                        for field, value in zip(FIELDS, row[:-1], strict=True)))
        for field, name, count, mm in db.execute(query):
            total = Decimal(mm) / 10
            result[field].append(dict(group=name, count=count, sum=str(total), mean=str(total / count)))
    for field, records in result.items():
        assert [r["group"] for r in records] == spec["groups"]
        assert [r["count"] for r in records] == spec["counts"] == [50, 50, 50]
        assert [r["sum"] for r in records] == spec["sums"][field]
    return query, result


def _expected(groups):
    largest = max(Decimal(row["mean"]) for row in groups)
    bars, lines = [], ["分组汇总：共 3 组，150 个有效值。", ""]
    for row in groups:
        name, mean = row["group"], row["mean"]
        bars.append(dict(title=f"{name}: {mean}", value=mean,
                         width=format(460 * Decimal(mean) / largest, ".3f")))
        lines.append('"{group}"：有效值 {count} 个，合计 {sum}，均值 {mean}。'.format(**row))
    return {"groups": groups, "svg": bars, "report": "\n".join(lines) + "\n"}


def _bars(svg):
    root = ElementTree.fromstring(svg)
    assert root.tag == SVG + "svg"
    return [dict(title=g.findtext(SVG + "title"), value=g.findall(SVG + "text")[1].text,
                 width=g.find(SVG + "rect").attrib["width"]) for g in root.findall(SVG + "g")]


def _check_groups(actual, expected):
    for row, target in zip(actual, expected, strict=True):
        assert row.keys() == target.keys() and row["group"] == target["group"]
        assert type(row["count"]) is int and row["count"] == target["count"]
        for key in ("sum", "mean"):
            value, exact = row[key], Decimal(target[key])
            assert type(value) in (int, float) and math.isfinite(value)
            assert abs(Decimal(value) - exact) <= Decimal(math.ulp(float(exact)))


def _verify(directory, evidence, *, release=TABLE_RELEASE, runtime=None, installed=None, account=None):
    from operonsi import analysis, analysis_files

    spec = json.loads((DATA / "expected.json").read_bytes())["iris"]
    raw = (DATA / "bezdekIris.data").read_bytes()
    assert sha256(raw).hexdigest() == spec["sha256"]
    assert sha256(raw + b"\n").hexdigest() == spec["member_sha256"]
    text = ",".join((*FIELDS, "species")) + "\n" + raw.decode("ascii")
    assert _digest(text) == "09d1766be79ec606b4c045059bc4b0d3e6a693b61d1cdfc6bdd45af42531df65"
    query, reference = _reference(raw.decode("ascii"), spec)
    evidence.update(
        source={**spec, "attribution": "Fisher, R. (1936). Iris. UCI Machine Learning Repository.",
                "license": "https://creativecommons.org/licenses/by/4.0/", "added_csv_header": True},
        reference_sql=query, reference_unit="mm", numeric_tolerance_ulp=1,
        svg_comparison=["title", "displayed mean", "width rounded to 0.001 px"],
        analysis_sha256=sha256(Path(analysis.__file__).read_bytes()).hexdigest(),
        platform=sys.platform, python=sys.version.split()[0], checks={})
    if account is None:
        account = {"username": "iris", "created_at": "test"}
    ws = analysis.Workspace(directory / "data", account)
    binding = analysis_files.import_csv(ws, "iris.csv", text)
    assert binding == {"path": "iris.csv", "bytes": len(text.encode()), "sha256": _digest(text)}
    graph = _graph(release)
    saved = ws.save(_json(graph))
    capsule = analysis_files.build(ws, saved["revision"], {"iris": binding})["capsule_id"]
    plan = ws.capsules / capsule / "plan.json"
    evidence.update(input=binding, graph=saved["graph"], capsule_id=capsule,
                    plan_sha256=sha256(plan.read_bytes()).hexdigest())
    if release == TABLE_RELEASE:
        from operonsi.assets import blob_store
        from operonsi.operator_runtime_asset import FILENAME, SHA256, SIZE

        assert runtime is not None and runtime.name == FILENAME
        assert runtime.stat().st_size == SIZE and sha256(runtime.read_bytes()).hexdigest() == SHA256
        missing, = ws.assets(capsule)["files"]
        assert missing["selector"]["sha256"] == SHA256 and not missing["verified"]
        try:
            ws.run(capsule)
        except analysis.AnalysisError as error:
            assert error.code == "environment_failed" and error.details["failed_step"] is None
            failed = ws.result(capsule, error.details["run_id"], include_failed=True)["record"]
            assert failed["status"] == "failed" and failed["steps"] == [] and "result" not in failed
            assert not any((ws.base / "cache").iterdir())
            evidence["missing_runtime"] = dict(code=error.code, run=failed["run_id"], steps=0)
        else:
            raise AssertionError("Iris executed without the declared runtime")
        receipt = blob_store.add_asset(ws.data, str(runtime))
        assert receipt["sha256"] == SHA256 and receipt["blob_present"]
        assert ws.assets(capsule)["files"][0]["verified"]
        evidence["runtime_sha256"] = SHA256
    # The published MVP predates Form retention and per-port digests.
    mvp = release == MVP_RELEASE
    record = ws.run(capsule) if mvp else ws.run(capsule, retain_forms=True)
    evidence.update(record=record, after_sha256=sha256(plan.read_bytes()).hexdigest(),
                    cache_empty=not any((ws.base / "cache").iterdir()))
    assert evidence["plan_sha256"] == evidence["after_sha256"] and evidence["cache_empty"]
    assert record["revision"] == saved["revision"] == _digest(_json(saved["graph"]))
    assert record["status"] == "succeeded" and ws.result(capsule, record["run_id"]) == record
    artifact = ws.export(capsule, record["run_id"], format="json")["files"]["outputs.json"]
    assert artifact["content"] == _json(record["result"])
    assert artifact["sha256"] == record["result_sha256"] == _digest(artifact["content"])
    evidence["export_sha256"] = artifact["sha256"]
    steps = {s["id"]: s for s in record["steps"]}
    assert len(steps) == len(record["steps"]) == 12
    assert record["result"].keys() == graph["outputs"].keys()
    assert len(record["result"]) == (12 if mvp else 8)
    for field in FIELDS:
        for port, expected in _expected(reference[field]).items():
            key = field + "_" + port
            step = steps[key]
            name = PORTS[port]
            folder = (installed / name.replace(".", "_") if installed is not None else analysis.TABLES / name)
            assert step["operator"] == {"library_id": "tables", "library_version": release, "operator_id": name}
            assert step["status"] == "succeeded"
            assert step["source_sha256"] == sha256((folder / "operator.py").read_bytes()).hexdigest()
            assert step["metadata_sha256"] == _digest(_json(json.loads((folder / "operator.json").read_bytes())))
            output = step["outputs"][port]
            if port == "groups" and not mvp:
                assert key not in record["result"] and set(step["outputs"]) == {"form", "groups"}
                form = step["outputs"]["form"]
                assert form["labels"]["sample"] == {row["group"]: i for i, row in enumerate(output)}
                assert form["data"] == [[row[k] for k in ("count", "sum", "mean")] for row in output]
            else:
                assert step["outputs"] == {port: record["result"][key]}
            assert step["outputs_sha256"] == _digest(_json(step["outputs"]))
            if mvp:
                assert "port_sha256" not in step
            else:
                assert step["port_sha256"] == {k: _digest(_json(v)) for k, v in step["outputs"].items()}
            actual = _bars(output) if port == "svg" else output
            check = dict(operator=step["operator"], expected=expected, actual=actual, passed=False)
            evidence["checks"][key] = check
            if port == "groups":
                _check_groups(actual, expected)
            else:
                assert actual == expected
            check["passed"] = True


def test_iris_table_capsule(tmp_path, record_property):
    evidence = dict(scope="local_workspace", acceptance=False, biological_validation=False,
                    excluded={"table.m49_region": "Iris has no UN M49 region column"})
    try:
        from runtime_assets import runtime_path
        _verify(tmp_path, evidence, runtime=runtime_path())
        evidence["passed"] = True
    except Exception as error:
        evidence.update(passed=False, failure=type(error).__name__)
        raise
    finally:
        record_property("iris_table_capsule", _json(evidence))


if __name__ == "__main__":
    if not __debug__ or len(sys.argv) != 2:
        raise SystemExit("Run without optimization and supply a new evidence JSON path")
    sys.path.insert(0, str(ROOT))
    destination = Path(sys.argv[1])
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp, destination.open("x", encoding="utf-8") as stream:
        test_iris_table_capsule(Path(tmp), lambda key, value: stream.write(value + "\n"))
