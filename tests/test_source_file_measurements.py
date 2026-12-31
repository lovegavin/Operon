"""Source-only file comparisons, distinct from release validation in docs/protocol/operator.md."""

from copy import deepcopy
import csv
from hashlib import sha256
from importlib import import_module
from importlib.metadata import version
import inspect
from io import BytesIO, StringIO
import json
import math
import os
from pathlib import Path
from platform import python_version

import numpy as np
import pytest

from scripts.build_official_library import SEED
from src.core import Form, ReaderError, StepError
from src.task.context import Context


MATRIX = [[1.25, None], [-2.5, 4.0], [0.0, 7.0]]
DIMS = ["sample", "feature"]
FIELDS = ["first", "后列"]
READERS = ("CsvReader", "TsvReader", "JsonTableReader", "NpyReader", "ValuesReader",
           "ExcelReader", "ArrowReader", "ParquetReader", "MtxReader", "PngReader")
EXTENSIONS = ("csv", "tsv", "json", "npy", "values", "xlsx", "ipc", "parquet", "mtx", "png")
IDENTIFIERS = {"leading_zero": ["001", "1", "010"], "duplicate": ["same", "same", "last"]}


def _sha(path):
    return sha256(path.read_bytes()).hexdigest()


def _source(name):
    index = "reader" if name in (*READERS, "TxtReader") else "operator"
    row, = [x for x in json.loads((SEED / (index + "_index.json")).read_bytes()) if x["id"] == name]
    module, cls = row["entry_point"].split(":")
    implementation = getattr(import_module(module), cls)
    path = Path(inspect.getfile(implementation)).resolve()
    assert path == SEED / row["doc"]
    assert implementation.definition["id"] == name and implementation.definition["version"] == row["version"]
    return implementation(), dict(scope="source_unit", acceptance=False, protocol_identity=None, operator=name,
                                  entry_point=row["entry_point"], source=row["doc"], source_sha256=_sha(path),
                                  parameters_sha256=_sha(path.parent / implementation.parameters_file),
                                  test_sha256=_sha(Path(__file__)), version=row["version"])


def _labels(values):
    values = list(values)
    assert len(set(map(str, values))) == len(values)
    return {str(k): i for i, k in enumerate(values)}


def _snapshot(form):
    form.validate()
    info = deepcopy(form.info)
    assert math.isnan(info["missing_code"])
    info["missing_code"] = None
    data = form.data.astype(object)
    data[np.isnan(form.data)] = None
    return dict(data=data.tolist(), dims=list(form.dims), labels=form.labels, info=info, axis_info=form.axis_info)


def _reference(name, path):
    dims = DIMS.copy()
    options = {"labels": {"feature": "builtin"}}
    labels = dict(sample=_labels(range(3)), feature=_labels(FIELDS))
    info, axis_info = {"missing_code": None}, {}
    versions = dict(python=python_version(), numpy=np.__version__)
    data = deepcopy(MATRIX)
    if name in {"CsvReader", "TsvReader"}:
        delimiter = "," if name == "CsvReader" else "\t"
        text = 'sample;batch;first;后列\r\n"q,2";west;1.25;\r\n001;east;-2.5;4\r\n1;west;0;7\r\n'
        path.write_bytes(text.replace(";", delimiter).encode("utf-8"))
        rows = list(csv.DictReader(StringIO(path.read_text(encoding="utf-8")), delimiter=delimiter))
        data = [[float(row[k]) if row[k] else None for k in FIELDS] for row in rows]
        labels["sample"] = _labels(row["sample"] for row in rows)
        options["labels"]["sample"] = {"feature": 0}
        options["info_columns"] = {"batch": "batch"}
        info["batch"] = [row["batch"] for row in rows]
        axis_info["sample"] = ["batch"]
        method = "csv.DictReader"
        versions.update(pandas=version("pandas"))
    elif name == "JsonTableReader":
        rows = [dict(zip(FIELDS, row, strict=True)) for row in data]
        path.write_bytes(json.dumps(rows, ensure_ascii=False).encode())
        frame = pytest.importorskip("pandas").read_json(path, orient="records", convert_dates=False)
        assert frame.columns.tolist() == FIELDS
        data = frame.astype(object).where(frame.notna(), None).values.tolist()
        method = "pandas.read_json"
        versions.update(pandas=version("pandas"))
    elif name == "NpyReader":
        np.save(path, np.asfortranarray(data, dtype=">f8"), allow_pickle=False)
        array = np.load(path, mmap_mode="r", allow_pickle=False)
        np.testing.assert_array_equal(array, np.array(data, dtype=float))
        assert array.flags.f_contiguous and array.shape == (3, 2)
        del array
        labels["feature"] = _labels(range(2))
        method = "numpy.load (big-endian Fortran order) and original cells"
    elif name == "ValuesReader":
        path.write_bytes(b"# test vector\nid value\n0 1.25\n1 -2.5\n\n2 0\n")
        data = np.loadtxt(path, skiprows=2, usecols=1).tolist()
        dims, options = ["value"], dict(labels={}, column=1, header=True)
        labels = dict(value=_labels(range(3)))
        info["n_values"] = len(data)
        method = "numpy.loadtxt"
    elif name == "ExcelReader":
        excel = pytest.importorskip("openpyxl")
        book = excel.Workbook()
        book.active.append(["other"])
        sheet = book.create_sheet("数据")
        sheet.append(FIELDS)
        for row in data:
            sheet.append(row)
        book.save(path)
        book.close()
        book = excel.load_workbook(path, read_only=True, data_only=True)
        try:
            header, *rows = book["数据"].values
            assert list(header) == FIELDS
            data = [list(row) for row in rows]
        finally:
            book.close()
        versions.update(openpyxl=excel.__version__, pandas=version("pandas"))
        options["sheet"] = "数据"
        method = "openpyxl.load_workbook"
    elif name in {"ParquetReader", "ArrowReader"}:
        arrow = pytest.importorskip("pyarrow")
        table = arrow.table(dict(zip(FIELDS, zip(*data, strict=True), strict=True)))
        if name == "ParquetReader":
            import pyarrow.parquet as parquet
            parquet.write_table(table, path)
            with parquet.ParquetFile(path) as source:
                check = source.read()
            method = "pyarrow.parquet.ParquetFile.read"
        else:
            with arrow.ipc.new_file(str(path), table.schema) as handle:
                handle.write_table(table)
            check = arrow.ipc.open_file(str(path)).read_all()
            method = "pyarrow.ipc.open_file"
        assert check.column_names == FIELDS and check.equals(table)
        data = [[r[k] for k in FIELDS] for r in check.to_pylist()]
        versions.update(pyarrow=arrow.__version__, pandas=version("pandas"))
    elif name == "MtxReader":
        mm = pytest.importorskip("scipy.io")
        path.write_bytes(b"%%MatrixMarket matrix coordinate integer general\n3 2 4\n1 1 2\n3 2 -1\n1 1 3\n2 2 7\n")
        (path.parent / "features.tsv").write_bytes(b"row-a\nrow-b\nrow-c\n")
        (path.parent / "barcodes.tsv").write_bytes(b"001\n1\n")
        # Read the original bytes to avoid native filename conversion on Windows.
        data = mm.mmread(BytesIO(path.read_bytes())).toarray().tolist()
        assert data == [[5, 0], [0, 7], [0, -1]]
        labels = dict(sample=_labels(["row-a", "row-b", "row-c"]), feature=_labels(["001", "1"]))
        options["labels"]["sample"] = "builtin"
        method = "scipy.io.mmread and manual duplicate coordinate sum"
        versions.update(scipy=version("scipy"), pandas=version("pandas"))
    else:
        assert name == "PngReader"
        image = pytest.importorskip("PIL.Image")
        data = [[0, 1], [127, 128], [254, 255]]
        image.fromarray(np.asarray(data, dtype=np.uint8)).save(path)
        with image.open(path) as decoded:
            assert [[decoded.getpixel((x, y)) for x in range(2)] for y in range(3)] == data
        dims, options = ["row", "column"], {"labels": {}}
        labels = dict(row=_labels([1, 2, 3]), column=_labels([1, 2]))
        info.update(mode="L", format="PNG", width=2, height=3)
        versions.update(pillow=version("pillow"))
        method = "PIL.Image.getpixel and original 8-bit raster"
    options["dims"] = dims
    target = dict(data=data, dims=dims, labels=labels, info=info, axis_info=axis_info)
    return options, target, dict(method=method, versions=versions)


def _emit(record_property, proof, **fields):
    data = dict(proof, **fields)
    record_property("source_io", json.dumps(data, allow_nan=False, ensure_ascii=False, sort_keys=True))


@pytest.mark.parametrize("name,extension", list(zip(READERS, EXTENSIONS, strict=True)))
def test_source_reader_cells_and_metadata(name, extension, record_property, tmp_path):
    path = tmp_path / ("input." + extension)
    reader, proof = _source(name)
    options, expected, reference = _reference(name, path)
    files = {p.name: _sha(p) for p in tmp_path.iterdir()}
    observed = _snapshot(reader.read(path, **deepcopy(options)))
    assert observed == expected
    with pytest.raises(ReaderError) as error:
        reader.read(path, **dict(deepcopy(options), dims=["a", "b", "c"]))
    assert files == {p.name: _sha(p) for p in tmp_path.iterdir()}
    _emit(record_property, proof, parameters=options, reference=reference, input_sha256=files,
          expected=expected, observed=observed, rejected=type(error.value).__name__, fault="three_axes",
          metric="numeric_equality_and_exact_metadata", tolerance=0, deviation=0, conclusion="pass",
          limitations="Synthetic files and one invalid dimension case per reader. No other dialects or scale claims.")


@pytest.mark.parametrize("name", ["CsvReader", "TsvReader"])
@pytest.mark.parametrize("ids", list(IDENTIFIERS.values()), ids=list(IDENTIFIERS))
def test_source_text_identifiers(name, ids, record_property, tmp_path):
    reader, proof = _source(name)
    sep = "," if name == "CsvReader" else "\t"
    path = tmp_path / ("input.csv" if name == "CsvReader" else "input.tsv")
    raw = ["id" + sep + "x", *(key + sep + str(i) for i, key in enumerate(ids))]
    path.write_bytes(("\n".join(raw) + "\n").encode())
    expected = [row["id"] for row in csv.DictReader(raw, delimiter=sep)]
    params = dict(dims=DIMS, labels={"sample": {"feature": 0}, "feature": "builtin"})
    assert expected == ids
    if len(ids) != len(set(ids)):
        with pytest.raises(ReaderError, match="Duplicate row identifier") as exc:
            reader.read(path, **deepcopy(params))
        observed, expected, conclusion = str(exc.value), "Duplicate row identifier", "rejected"
    else:
        actual = reader.read(path, **deepcopy(params))
        actual.validate()
        observed = sorted(actual.labels["sample"], key=actual.labels["sample"].get)
        assert actual.data.tolist() == [[0], [1], [2]]
        conclusion = "pass"
    assert observed == expected
    _emit(record_property, proof, parameters=params, input_sha256={path.name: _sha(path)}, input_rows=raw,
          reference=dict(method="csv.DictReader", versions=dict(python=python_version(), pandas=version("pandas"))),
          expected=expected, observed=observed, metric="exact identifiers or rejection", tolerance=0, deviation=0,
          conclusion=conclusion, limitations="One explicit row label column with decimal strings.")


@pytest.mark.skipif(not os.getenv("OPERONSI_IDENTIFIER_PROOF"), reason="Requires a pinned portable package")
def test_portable_identifier_round_trip(tmp_path, record_property):
    from runtime_assets import supply_portable
    from test_codex_library_graph_live import _application, _change
    from test_codex_portable_peer_live import _release_sums
    from test_official_form_formats import _node
    from test_public_case_matrix import _produce, _write

    pd = pytest.importorskip("pandas")
    out = Path(os.environ["OPERONSI_IDENTIFIER_PROOF"])
    out.mkdir()
    archive = Path(os.environ["OPERONSI_TEST_INITIATOR_ARCHIVE"])
    sums = _release_sums(archive.parent)
    assert _sha(archive.parent / "SHA256SUMS.txt") == os.environ["OPERONSI_TEST_SUMS_SHA256"]
    wheel, = archive.parent.glob("operonsi_library-operonsi-seed-*.whl")
    assert _sha(wheel) == sums[wheel.name]
    app = _application(tmp_path, record_property)
    assert app.proof["mode"] == "portable" and app.proof["archive_sha256"] == sums[archive.name]
    assert app.call("version")["build"] == int(os.environ["OPERONSI_TEST_CANVAS_BUILD"])
    assert _change(app, "install", "--file", str(wheel))["digest"] == sums[wheel.name]
    record_property("runtime_sha256", supply_portable(app, tmp_path))
    app.call("logout")
    app.login("alice", app.analyst)
    trials = []
    try:
        for kind, delimiter in (("csv", ","), ("tsv", "\t")):
            for variant, ids in IDENTIFIERS.items():
                case = kind + "_" + variant
                rows = ["id" + delimiter + "x", *(key + delimiter + str(i) for i, key in enumerate(ids))]
                raw = {"table": "\n".join(rows) + "\n"}
                graph = dict(graph_id=case, inputs={"table": {"type": "text", "file": "table.txt"}},
                             nodes=[_node("read_table", "input.table", format=kind + "_header",
                                          columns="x", info_columns="id"), _node("to_csv", "read_table.form")],
                             outputs={"table_csv": "to_csv.csv"})
                proof, = _produce(app, out, case, graph, raw)
                record = json.loads((out / case / "record.json").read_bytes())["record"]
                source = record["steps"][0]["outputs"]["form"]
                assert source["axis_info"] == {"sample": ["id"]} and source["info"]["id"] == ids
                expected = pd.read_csv(StringIO(raw["table"]), sep=delimiter, dtype={"id": str, "x": float})
                actual = pd.read_csv(out / case / "table_csv.csv", dtype={"id": str, "x": float})
                pd.testing.assert_frame_equal(expected[["x", "id"]], actual, check_exact=True)
                assert actual["id"].tolist() == ids
                trials.append(dict(case=case, run=proof["run"], capsule=proof["capsule"],
                                   input_sha256=sha256(raw["table"].encode()).hexdigest(),
                                   results=proof["results"], expected=ids, observed=actual["id"].tolist()))
        assert len({t["run"] for t in trials}) == len({t["capsule"] for t in trials}) == 4
    finally:
        app.call("logout")
    _write(out / "results.json", dict(trials=trials, package=app.proof, wheel_sha256=_sha(wheel),
                                       reference="pandas.read_csv", version=pd.__version__, acceptance=False))
    record_property("identifier_round_trip_sha256", _sha(out / "results.json"))


@pytest.mark.parametrize("fmt", ["csv", "tsv", "npy"])
def test_source_export_reread(tmp_path, record_property, fmt):
    pd = pytest.importorskip("pandas")
    op, proof = _source("export_results")
    sample = ["001", "1", "q,2"]
    source = Form(data=np.asarray(MATRIX, dtype=np.float64), dims=DIMS.copy(),
                  labels=dict(sample=_labels(sample), feature=_labels(FIELDS)),
                  info=dict(missing_code=np.nan, unit=["cm", "s"]), axis_info={"feature": ["unit"]})
    before = deepcopy(_snapshot(source))
    ctx = Context(tmp_path / "task", {})
    params = dict(output="stored", format=fmt, include_labels=True)
    ctx.step_params = params.copy()
    try:
        op.run(ctx, [source])
        path = Path(ctx["stored"].files["data"])
        assert path.suffix == "." + fmt and before == _snapshot(source)
        expected = dict(data=MATRIX)
        lost = ["axis_info", "unit", "missing_code"]
        if fmt == "npy":
            values = np.load(path, allow_pickle=False)
            assert values.dtype == source.data.dtype
            lost.extend(["labels", "dims"])
            check = dict(method="numpy.load", versions=dict(numpy=np.__version__))
            observed = {}
        else:
            table = pd.read_csv(path, sep="," if fmt == "csv" else "\t", dtype={"sample": str})
            observed = dict(sample=table.pop("sample").tolist(), feature=table.columns.tolist())
            values = table.to_numpy()
            expected.update(sample=sample, feature=FIELDS)
            lost.append("column_dimension_name")
            check = dict(method="pandas.read_csv", versions=dict(pandas=pd.__version__))
        np.testing.assert_array_equal(values, source.data)
        observed["data"] = np.where(np.isnan(values), None, values).tolist()
        assert expected == observed
        _emit(record_property, proof, parameters=params, reference=check, input=before, file_sha256=_sha(path),
              expected=expected, observed=observed, metric="exact_numeric_and_representable_labels",
              tolerance=0, deviation=0, lost=lost, conclusion="pass",
              limitations="One rectangular array with missing data. Units and annotation bindings are not exported.")
    finally:
        ctx.finalize()


def test_source_writer_rejects_matrix_format_for_vector(tmp_path, record_property):
    op, proof = _source("export_results")
    ctx = Context(tmp_path / "task", {})
    ctx.step_params = dict(output="saved", format="csv")
    try:
        form = Form(data=np.array([1., 2.]), dims=["row"], labels={"row": _labels(["x", "y"])})
        with pytest.raises(StepError, match="two dimensions") as error:
            op.run(ctx, [form])
        assert not list(ctx.out_dir.rglob("*.csv")) and not list(ctx.out_dir.rglob("*.part"))
        _emit(record_property, proof, parameters=ctx.step_params, rejected=type(error.value).__name__,
              fault="one_dimensional_csv", conclusion="rejected")
    finally:
        ctx.finalize()
