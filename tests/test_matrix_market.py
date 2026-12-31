"""Independent Matrix Market and TSV comparisons under docs/protocol/operator.md."""

from copy import deepcopy
import csv
from hashlib import sha256
from io import BytesIO, StringIO
import json
import runpy

import pytest

from operonsi.capsules.validation import canonical
from scripts.build_matrix_library import SOURCES
from scripts.check_form_info import check_output

# NIST Matrix Market coordinate integer general, feature rows by barcode columns.
TRIPLET = dict(matrix="%%MatrixMarket matrix coordinate integer general\n% test\n4 3 6\n"
                      "3 2 5\n1 1 7\n2 3 9\n4 1 2\n2 1 0\n1 2 4\n",
               features="01\tA\tGene Expression\n1\tA\tGene Expression\nβ\tB\tGene Expression\nNA\t甲\tGene Expression\n",
               barcodes="001\n1\nNA\n")
CASES = [dict(representation="counts", complete_counts=True), dict(representation="copy_number")]
WRITE = dict(sample_key="barcode")
REFERENCE = "scipy.io.mmread and pandas.read_csv"
LIMIT = 0


def _reference(files):
    import pandas as pd
    import scipy.io

    def rows(port):
        df = pd.read_csv(StringIO(files[port]), sep="\t", header=None, dtype=str,
                         keep_default_na=False, quoting=csv.QUOTE_NONE)
        return df.to_numpy().tolist()

    values = scipy.io.mmread(BytesIO(files["matrix"].encode("ascii"))).toarray()
    return dict(samples_by_features=values.T.tolist(), features=rows("features"), barcodes=rows("barcodes"))


def _expected(decoded, params):
    codes = [r[0] for r in decoded["barcodes"]]
    features = decoded["features"]
    data = decoded["samples_by_features"]
    assert len(data) == len(codes) and all(len(row) == len(features) for row in data)
    info = dict(missing_code=None, barcode=codes, feature_name=[v[1] for v in features],
                feature_type=[v[2] for v in features], representation=params["representation"])
    axes = {"sample": ["barcode"], "feature": ["feature_name", "feature_type"]}
    for dim, table, start, prefix in (("feature", features, 4, "feature"), ("sample", decoded["barcodes"], 2, "barcode")):
        for i in range(start, len(table[0]) + 1):
            key = f"{prefix}_column_{i}"
            axes[dim].append(key)
            info[key] = [row[i - 1] for row in table]
    if params.get("complete_counts"):
        import numpy as np
        info["total"] = np.sum(data, axis=1, dtype=np.int64).tolist()
        axes["sample"].append("total")
    return {"dims": ["sample", "feature"], "data": data, "axis_info": axes, "info": info,
            "labels": dict(feature={v[0]: i for i, v in enumerate(features)}, sample={k: i for i, k in enumerate(codes)})}


def _invoke(name, inputs, params):
    return runpy.run_path(str(SOURCES / (name + ".py")))["run"](inputs, params)


def measurement(name, *, wide_columns=True):
    import scipy
    import pandas

    cases = []
    wide = dict(TRIPLET)
    for port in ("features", "barcodes"):
        wide[port] = "".join(line + "\tA\t\t 017 \tX\n" for line in TRIPLET[port].splitlines())
    fixtures = [(mode, TRIPLET) for mode in CASES]
    if wide_columns:
        fixtures.append((CASES[0], wide))
    for mode, files in fixtures:
        decoded = _reference(files)
        form = _expected(decoded, mode)
        assert form["data"] == [[7, 0, 0, 2], [4, 0, 5, 0], [0, 9, 0, 0]]
        if name == "read_mtx":
            inputs, params = deepcopy(files), dict(mode)
            expected = {"form": form}
        else:
            assert name == "to_mtx"
            inputs, params = {"form": form}, dict(WRITE)
            expected = decoded
        before = deepcopy((inputs, params))
        output = _invoke(name, inputs, params)
        assert before == (inputs, params)
        if name == "read_mtx":
            observed = output
            check_output(output["form"])
        else:
            assert output.keys() == TRIPLET.keys()
            observed = _reference(output)
            assert output["matrix"].splitlines()[1] == "4 3 5"
        deviation = int(canonical(observed) != canonical(expected))
        assert deviation == LIMIT
        source = dict(source="Synthetic 4 by 3 NIST Matrix Market coordinate integer general example with TSV axes. "
                             "Omitted entries and an explicit zero, unsorted coordinates and duplicate display names.",
                      inputs=inputs)
        if name == "to_mtx":
            source.update(source.pop("inputs"))
            source["written_files"] = output
        cases.append(dict(input=source, parameters=params, reference=dict(implementation=REFERENCE,
            version=f"SciPy {scipy.__version__}, pandas {pandas.__version__}"), expected=expected,
            observed=observed, metric="exact", tolerance=LIMIT, deviation=deviation, conclusion="pass",
            scope="Exact values, feature and sample IDs, order, feature annotations and declared measurement state. "
                  "The writer is compared by independently decoding all three files.",
            limitations="Uncompressed UTF-8 only. Duplicate coordinates are rejected and absent coordinates are zero. "
                        "The files alone do not establish units or full sample totals. No claim for other MTX fields."))
    text = (SOURCES / (name + ".py")).read_text(encoding="utf-8")
    return dict(source_sha256=sha256(text.encode()).hexdigest(), cases=cases)


@pytest.mark.parametrize("name", ["read_mtx", "to_mtx"])
def test_exact_independent_decoding_and_recorded_proof(name, record_property):
    pytest.importorskip("scipy")
    pytest.importorskip("pandas")
    actual = measurement(name)
    stored = json.loads((SOURCES / (name + ".validation.json")).read_bytes())
    record_property("mtx_independent", json.dumps(dict(operator=name, measurement=actual), ensure_ascii=False))
    for case, past in zip(actual["cases"], stored["cases"], strict=True):
        assert past["reference"]["version"]
        case["reference"]["version"] = past["reference"]["version"]
    assert canonical(actual) == canonical(stored)


@pytest.mark.parametrize("port,old,new", [
    ("features", "01\t", "1\t"), ("features", "01\t", " 01\t"),
    ("features", "\t甲\t", "\t"), ("features", "NA\t甲\tGene Expression\n", ""),
    ("barcodes", "001", "1"), ("barcodes", "NA", ""), ("barcodes", "1\nNA", "1\tNA"),
    ("matrix", "integer", "real"), ("matrix", "general", "symmetric"), ("matrix", "coordinate", "array"),
    ("matrix", "4 3 6", "4 3 5"), ("matrix", "4 3 6", "4 3 7"), ("matrix", "4 3 6", "4 3 13"),
    ("matrix", "4 3 6", "4 0 6"), ("matrix", "4 3 6", "50001 3 6"), ("matrix", "4 3 6", "500 401 6"),
    ("matrix", "3 2 5", "1 1 5"), ("matrix", "3 2 5", "2 1 0"), ("matrix", "3 2 5", "0 2 5"),
    ("matrix", "3 2 5", "5 2 5"), ("matrix", "3 2 5", "3 4 5"), ("matrix", "3 2 5", "3 0 5"),
    ("matrix", "3 2 5", "3 2 5.0"), ("matrix", "3 2 5", "3 2 -1"), ("matrix", "3 2 5", "3 2 ５"),
    ("matrix", "3 2 5", "3 2 9007199254740992"), ("matrix", "3 2 5", "3 2"), ("matrix", "3 2 5", "3 2 5 0"),
    ("matrix", "3 2 5", "3 2 9007199254740991"), ("matrix", "2 3 9", "2 3 0"),
])
def test_invalid_input_or_inconsistent_complete_counts(port, old, new):
    files = dict(TRIPLET)
    assert old in files[port]
    files[port] = files[port].replace(old, new, 1)
    with pytest.raises(ValueError):
        _invoke("read_mtx", files, CASES[0])


@pytest.mark.parametrize("params", [dict(complete_counts=True), dict(complete_counts="true"),
                                    dict(representation="copy_number", complete_counts=True),
                                    dict(representation="scaled"), dict(representation="")])
def test_conflicting_claims(params):
    with pytest.raises(ValueError):
        _invoke("read_mtx", TRIPLET, params)


@pytest.mark.parametrize("width", [1, 2, 3])
def test_repeated_names_missing_scope_and_literal_fields(width):
    features = ["\t".join(line.split("\t")[:width]) for line in TRIPLET["features"].splitlines()]
    inputs = dict(TRIPLET, features="\n".join(features), barcodes='001\n"1"\nNA')
    files = {k:"\ufeff" + v.replace("\n", "\r\n") for k, v in inputs.items()}
    form = _invoke("read_mtx", files, {"representation": "counts"})["form"]
    assert "total" not in form["info"] and form["info"]["barcode"] == ["001", '"1"', "NA"]
    assert form["axis_info"].get("feature", []) == ["feature_name", "feature_type"][:width - 1]
    output = _invoke("to_mtx", {"form":form}, WRITE)
    assert output["features"] == inputs["features"] + "\n" and output["barcodes"] == inputs["barcodes"] + "\n"
    unknown = _invoke("read_mtx", output, {})["form"]
    assert unknown == dict(form, info={k:v for k,v in form["info"].items() if k!="representation"})
    with pytest.raises(ValueError, match="counts"):
        _invoke("to_mtx", {"form":unknown}, WRITE)


@pytest.mark.parametrize("problem", ["missing", "negative", "fraction", "large", "bool", "ragged", "marker", "state",
                                    "repeat", "unknown", "axis", "feature_type", "tab", "newline", "labels", "transform"])
def test_writer_rejects_ambiguous_labels_or_measurements(problem):
    form = _invoke("read_mtx", TRIPLET, CASES[0])["form"]
    values = dict(missing=None, negative=-1, fraction=0.5, large=2**53, bool=True)
    if problem in values:
        form["data"][0][0] = values[problem]
    elif problem == "ragged":
        form["data"][0].pop()
    elif problem == "marker":
        form["info"].pop("missing_code")
    elif problem == "state":
        form["info"]["representation"] = "scaled"
    elif problem == "repeat":
        form["info"]["barcode"][1] = "001"
    elif problem == "unknown":
        form["axis_info"]["sample"].remove("barcode")
    elif problem == "axis":
        form["dims"].reverse()
    elif problem == "feature_type":
        form["axis_info"]["feature"].remove("feature_name")
    elif problem == "tab":
        form["info"]["feature_type"][1] += "\tbad"
    elif problem == "newline":
        form["info"]["barcode"][2] += "\nbad"
    elif problem == "labels":
        form["labels"]["feature"]["NA"] = 0
    else:
        form["info"]["transform"] = "cpm"
    with pytest.raises(ValueError):
        _invoke("to_mtx", {"form":form}, WRITE)


@pytest.mark.parametrize("width", [4, 32, 300])
def test_extra_tsv_columns_round_trip(width):
    inputs = dict(TRIPLET)
    for port in ("features", "barcodes"):
        values = ["", " value "] + [str(n) for n in range(4, width + 1)]
        inputs[port] = "".join("\t".join([line.split("\t")[0], *values]) + "\n"
                               for line in TRIPLET[port].splitlines())
    form = _invoke("read_mtx", inputs, CASES[0])["form"]
    check_output(form)
    files = _invoke("to_mtx", {"form": form}, WRITE)
    for key in ("features", "barcodes"):
        assert files[key] == inputs[key]
        assert len(files[key].splitlines()[0].split("\t")) == width
    assert _invoke("read_mtx", files, CASES[0])["form"] == form
