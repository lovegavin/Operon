"""Offline multi-format Iris replay under docs/protocol/{operator,capsule-run}.md."""

from hashlib import sha256
from io import StringIO
import json
from pathlib import Path
import sys

import numpy as np
import pytest

from operonsi import analysis
from runtime_assets import install
from operonsi.libraries import install_library, uninstall_library
from scripts.build_official_library import LIBRARY, build, inspect_wheel


SOURCE = Path(__file__).resolve().parent / "fixtures/observations/bezdekIris.data"
FEATURES = ["sepal_length", "sepal_width", "petal_length", "petal_width"]
ANNOTATIONS = ["species", "id"]
FIELDS = FEATURES + ANNOTATIONS
# Half a binary32 ULP at the largest scores in these two bounded Iris comparisons.
ATOL = {"read": 0, "rank": 0, "scale": 2**-24, "sample_z": 2**-23, "describe": 1e-14}
WRITERS = {"scores": "scale", "statistics": "describe"}


def _json(value):
    return json.dumps(value, allow_nan=False, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def _digest(value):
    return sha256(value.encode()).hexdigest()


def _layouts(raw, ids):
    rows = [line.split(",") + [key] for line, key in zip(raw.decode("ascii").splitlines(), ids, strict=True)]
    for name, delimiter in (("csv", ","), ("tsv", "\t")):
        text = "".join(delimiter.join(row) + "\n" for row in rows)
        yield name + "_header", delimiter.join(FIELDS) + "\n" + text, {"format": name + "_header"}
        yield name + "_no_header", text, {"format": name + "_no_header", "column_names": ",".join(FIELDS)}
    records = [dict(zip(FIELDS, [*map(float, row[:4]), *row[4:]], strict=True)) for row in rows]
    yield "records", json.dumps(records), {"format": "json"}
    yield "columns", json.dumps({k: [r[k] for r in records] for k in FIELDS}), {"format": "json"}


def _graph(options):
    def node(key, name, source, **params):
        operator = dict(library_id=LIBRARY["name"], library_version=LIBRARY["version"],
                        operator_id=LIBRARY["name"] + "." + name)
        inputs = {"text": "input.table"} if key == "read" else {"form": source + ".form"}
        return dict(id=key, operator=operator, inputs=inputs, params=params)

    return dict(graph_id="iris_replay", inputs={"table": {"type": "text", "file": "iris.txt"}},
                nodes=[node("read", "read_table", None, columns=",".join(FEATURES),
                            info_columns=",".join(ANNOTATIONS), **options),
                       node("rank", "rank_transform", "read", method="average", normal_score=False),
                       node("scale", "scale_features", "rank", dim="sample"),
                       node("sample_z", "zscore", "read", dim="sample"),
                       node("describe", "describe", "sample_z"),
                       *[node(name, "to_csv", source) for name, source in WRITERS.items()]],
                outputs={key: key + ".csv" for key in WRITERS})


def _reference(frame, stats):
    data = frame[FEATURES].to_numpy(dtype=float)
    ranks = stats.rankdata(data, axis=0, method="average")
    scaled = stats.zscore(ranks, axis=0, ddof=0)
    z = stats.zscore(data, axis=0, ddof=1)
    # The next operator receives the binary32-rounded scores stored in the Form.
    rounded = z.astype(np.float32).astype(np.float64)
    summary = dict(min=float(rounded.min()), max=float(rounded.max()), mean=float(rounded.mean()),
                   std=float(rounded.std(ddof=0)), n_valid=rounded.size, n_missing=0)

    def form(matrix, **attrs):
        return dict(dims=["sample", "feature"], data=matrix.tolist(),
                    labels={"sample": {str(i): i for i in frame.index},
                            "feature": {k: i for i, k in enumerate(FEATURES)}},
                    info=dict(missing_code=None, **frame[ANNOTATIONS].to_dict("list"), **attrs),
                    axis_info={"sample": ANNOTATIONS})

    aggregate = dict(dims=["sample", "feature"], labels={"sample": {"global": 0},
                     "feature": {k: i for i, k in enumerate(summary)}},
                     data=[list(summary.values())], info={"missing_code": None}, axis_info={})
    forms = {"read": form(data), "rank": form(ranks, transform="rank", method="average", normal_score=False),
             "scale": form(scaled, representation="scaled"), "sample_z": form(z, transform="zscore"),
             "describe": aggregate}
    n_samples, n_features = data.shape
    log = dict(shape=[n_samples, n_features],
               **{k: v for k, v in forms["sample_z"].items() if k != "data"})
    log["global"] = summary
    return forms, {
        "rank": dict(n_samples=n_samples, n_features=n_features, method="average", normal_score=False),
        "scale": dict(dim="sample", max_value=None, shape=[n_samples, n_features], n_missing_in=0, n_values_clipped=0),
        "sample_z": dict(n_samples=n_samples, n_features=n_features, dim="sample"),
        "describe": log,
    }


def _compare(actual, expected, tolerance, position):
    for key in ("dims", "labels", "axis_info", "info"):
        position["field"] = key
        assert _json(actual[key]) == _json(expected[key]), position
    assert actual.keys() == expected.keys(), position
    position["field"] = "data"
    values = np.asarray(actual["data"])
    target = np.asarray(expected["data"])
    assert values.shape == target.shape and values.dtype.kind in "fiu", position
    errors = np.abs(values - target)
    bad = ~np.isfinite(errors) | (errors > tolerance)
    if bad.any():
        row, col = map(int, np.argwhere(bad)[0])
        position.update(cell=[row, col], observed=str(values[row, col]), expected=str(target[row, col]))
        raise AssertionError(_json(position))
    return dict(cells=values.size, max_abs_error=float(errors.max()), metadata_equal=True)


def _read_layout(pd, layout, text):
    dtype = {"species": str, "id": str}
    if layout in ("records", "columns"):
        return pd.read_json(StringIO(text), orient=layout, precise_float=True, dtype=dtype, convert_dates=False)
    return pd.read_csv(StringIO(text), sep="\t" if layout.startswith("tsv") else ",",
                       header=None if layout.endswith("_no_header") else 0, names=FIELDS if "_no_" in layout else None,
                       dtype=dtype, float_precision="round_trip")


def _read_back(pd, payload, form):
    columns = sorted(form["labels"]["feature"], key=form["labels"]["feature"].get)
    frame = pd.DataFrame(form["data"], columns=columns)
    fields = form["axis_info"].get("sample", [])
    for key in fields:
        frame[key] = form["info"][key]
    assert payload == frame.to_csv(index=False, lineterminator="\r\n")
    restored = pd.read_csv(StringIO(payload), dtype=dict.fromkeys(fields, str), float_precision="round_trip")
    pd.testing.assert_frame_equal(restored, frame, check_exact=True, check_dtype=False)
    return dict(rows=len(frame), columns=list(frame.columns), sha256=_digest(payload), exact_readback=True)


def test_cross_format_scientific_replay(tmp_path, record_property):
    pd = pytest.importorskip("pandas")
    scipy = pytest.importorskip("scipy")
    stats = pytest.importorskip("scipy.stats")
    spec = json.loads(SOURCE.with_name("expected.json").read_bytes())["iris"]
    raw = SOURCE.read_bytes()
    assert sha256(raw).hexdigest() == spec["sha256"]
    assert sha256(raw + b"\n").hexdigest() == spec["member_sha256"]
    assert spec["fields"] == FEATURES + ["species"] and spec["units"] == "cm"
    frame = pd.read_csv(SOURCE, names=spec["fields"], header=None, float_precision="round_trip")
    assert frame.shape == (150, 5) and frame.notna().all().all()
    assert frame.species.value_counts().to_dict() == dict(zip(spec["groups"], spec["counts"], strict=True))
    frame["id"] = ["001", "1", *[f"{i:03d}" for i in range(3, 151)]]
    reference, summaries = _reference(frame, stats)
    ws = analysis.Workspace(tmp_path / "data", {"username": "alice", "created_at": "test"})
    install(ws.data)
    wheel = build(tmp_path / "wheels")
    pins = inspect_wheel(wheel)
    assert install_library(ws.data, wheel)["digest"] == pins["sha256"]
    proof = dict(scope="Local audit runs on 150 complete Iris observations, four nonconstant columns in cm. "
                       "The id column is synthetic text, 001, 1, then 003 to 150 in row order.",
                 excluded=["missing values", "constant columns", "physical cross-device replay", "method suitability"],
                 acceptance=False, platform=sys.platform, python=sys.version.split()[0],
                 source=spec, library=LIBRARY, wheel_sha256=pins["sha256"],
                 versions=dict(pandas=pd.__version__, numpy=np.__version__, scipy=scipy.__version__),
                 methods=dict(read="pandas.read_csv/read_json, exact labels and annotations",
                              rank="scipy.stats.rankdata(axis=0, method=average)",
                              scale="scipy.stats.zscore(ranks, axis=0, ddof=0)",
                              sample_z="scipy.stats.zscore(data, axis=0, ddof=1)",
                              describe="NumPy min, max, mean, std(ddof=0), counts on rounded sample_z",
                              writer="pandas.DataFrame.to_csv + read_csv, exact CRLF bytes and values"),
                 csv_loss=dict(scores=["sample labels", "representation", "axis binding", "missing_code"],
                               statistics=["global sample label", "missing_code"]),
                 metric="maximum absolute error versus binary64 reference", atol=ATOL, rtol=0,
                 references=reference, summary_references=summaries, runs={}, passed=False)
    position = {}
    baseline = {}
    try:
        for layout, text, options in _layouts(raw, frame.id):
            position = dict(layout=layout, phase="independent_read")
            pd.testing.assert_frame_equal(_read_layout(pd, layout, text), frame, check_exact=True)
            graph = _graph(options)
            position["phase"] = "build"
            revision = ws.save(_json(graph))["revision"]
            assert ws.check(revision)["valid"]
            cap = ws.build(revision, _json({"table": text}))["capsule_id"]
            proof["runs"][layout] = dict(input_sha256=_digest(text), revision=revision, capsule=cap,
                                         reader=graph["nodes"][0]["params"], steps={}, files={})
        proof["graph"] = _graph({"format": "csv_header"})
        assert len({item["capsule"] for item in proof["runs"].values()}) == 6
        uninstall_library(ws.data, LIBRARY["name"], LIBRARY["version"])
        for layout, case in proof["runs"].items():
            position = dict(layout=layout, phase="run")
            cap = case["capsule"]
            record = ws.run(cap, retain_forms=True)
            case.update(run=record["run_id"], result_sha256=record["result_sha256"])
            assert record["status"] == "succeeded" and record["retain_forms"] and not record.get("reused_steps")
            assert record == ws.result(cap, case["run"]) and record["revision"] == case["revision"]
            assert record["result"].keys() == WRITERS.keys()
            assert record["result_sha256"] == _digest(_json(record["result"]))
            expected = {node["id"]: node["operator"] for node in proof["graph"]["nodes"]}
            assert len(record["steps"]) == len(expected)
            forms, logs = {}, {}
            for step in record["steps"]:
                key = step["id"]
                position = dict(layout=layout, step=key, phase="outputs")
                assert step["operator"] == expected.pop(key) and step["status"] == "succeeded"
                assert [step["metadata_sha256"], step["source_sha256"]] == pins["operators"][step["operator"]["operator_id"]]
                outputs = step["outputs"]
                case["steps"][key] = dict(port_sha256=step["port_sha256"], source=step["source_sha256"],
                                          declaration=step["metadata_sha256"])
                if key in reference:
                    position["port"] = "form"
                    forms[key] = outputs["form"]
                    comparison = _compare(forms[key], reference[key], ATOL[key], position)
                    case["steps"][key].update(comparison)
                    assert outputs.keys() == ({"form", "summary"} if key in summaries else {"form"})
                    if key in summaries:
                        position = dict(layout=layout, step=key, port="summary", phase="outputs")
                        logs[key] = outputs["summary"]
                        if key == "describe":
                            summary = logs[key]["global"]
                            assert summary.keys() == summaries[key]["global"].keys(), position
                            assert [summary[k] for k in reference[key]["labels"]["feature"]] == forms[key]["data"][0]
                            assert logs[key] == {**summaries[key], "global": summary}, position
                        else:
                            assert logs[key] == summaries[key], position
                else:
                    position["port"] = "csv"
                    exported = ws.export(cap, case["run"], output=key)["files"]["result.csv"]
                    assert outputs == {"csv": exported["content"]} and record["result"][key] == exported["content"]
                    case["files"][key] = _read_back(pd, exported["content"], forms[WRITERS[key]])
                    assert case["files"][key]["sha256"] == exported["sha256"] == record["file_sha256"][key]
                assert outputs.keys() == step["port_sha256"].keys()
                for name, value in outputs.items():
                    position = dict(layout=layout, step=key, port=name, phase="cross_format_identity")
                    digest = _digest(_json(value))
                    assert digest == step["port_sha256"][name] == baseline.setdefault((key, name), digest), position
            assert not expected
            if "observed" not in proof:
                proof["observed"] = forms
                proof["summary_observed"] = logs
        assert len({item["result_sha256"] for item in proof["runs"].values()}) == 1
        proof["passed"] = True
    except Exception as exc:
        proof["first_difference"] = dict(position, exception=type(exc).__name__)
        raise
    finally:
        record_property("cross_format_scientific_replay", _json(proof))


def test_first_difference_reports_position_instead_of_only_final_hash(record_property):
    reference = dict(dims=["sample", "feature"], labels={"sample": {"0": 0}, "feature": {"x": 0, "y": 1}},
                     axis_info={}, info={"missing_code": None}, data=[[1.0, 2.0]])
    position = dict(layout="csv_no_header", step="scale", port="form")
    with pytest.raises(AssertionError) as error:
        _compare(dict(reference, data=[[1.0, 3.0]]), reference, ATOL["scale"], position)
    assert json.loads(str(error.value)) == dict(layout="csv_no_header", step="scale", port="form",
                                                field="data", cell=[0, 1], observed="3.0", expected="2.0")
    record_property("synthetic_difference", _json(position))
