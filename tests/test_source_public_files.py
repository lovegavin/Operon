"""Read and reread public observations. Source evidence only under docs/protocol/operator.md."""

from base64 import b64encode
from copy import deepcopy
import csv
from decimal import Decimal
from importlib.metadata import version
from hashlib import sha256
from io import BytesIO, StringIO
import json
import os
from pathlib import Path
from platform import python_version
import zlib

import numpy as np
import pytest

from field_observations import BASE, ID, SOURCES, observations
from src.core import Form, ReaderError
from src.task.context import Context
from test_seed_observation_statistics import _Context
from test_source_file_measurements import DIMS, _emit, _labels, _sha, _snapshot, _source


def _proof(name):
    op, proof = _source(name)
    proof.update(test_sha256=_sha(Path(__file__)))
    return op, proof


def _measure(name, case, path, options, expected, reference, provenance, record_property):
    op, proof = _proof(name)
    files = [path]
    if name == "MtxReader":
        files += [path.parent / f for f in ("features.tsv", "barcodes.tsv")]
    hashes = {p.name: _sha(p) for p in files}
    observed = _snapshot(op.read(path, **deepcopy(options)))
    invalid = dict(deepcopy(options), dims=["x", "y", "z"])
    with pytest.raises(ReaderError) as caught:
        op.read(path, **invalid)
    assert hashes == {p.name: _sha(p) for p in files}
    assert observed == expected
    _emit(record_property, proof, case=case, parameters=options, input_sha256=hashes, reference=reference,
          provenance=provenance, rejected={"three_axes": str(caught.value)}, observed=observed,
          expected=expected, conclusion="pass", metric="exact cells, positions, missingness and metadata",
          tolerance=0, deviation=0, limitations="One public input and specified projection. No other dialects.")


@pytest.mark.parametrize("site", ("penguins", "huairou"))
@pytest.mark.parametrize("name", ("CsvReader", "TsvReader", "TxtReader"))
def test_delimited_public_tables(name, site, tmp_path, record_property):
    source = SOURCES[site]
    original = BASE / source["file"]
    assert _sha(original) == source["sha256"]
    with original.open(encoding="utf-8", newline="") as stream:
        rows = list(csv.DictReader(stream, strict=True))
    assert len(rows) == source["rows"]
    names = list(rows[0])
    numeric = [key for key in names if key in source["units"]]
    annotations = [key for key in names if key not in numeric]
    reference = dict(method="csv.DictReader with explicit numeric fields, all other tokens literal",
                     python=python_version(), pandas=version("pandas"))
    path = original
    conversion = "fixture bytes"
    if name != "CsvReader":
        path = tmp_path / (site + (".tsv" if name == "TsvReader" else ".txt"))
        with path.open("x", encoding="utf-8", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=names, delimiter="\t")
            writer.writeheader()
            writer.writerows(rows)
        with path.open(encoding="utf-8", newline="") as stream:
            assert list(csv.DictReader(stream, delimiter="\t", strict=True)) == rows
        conversion = "csv.DictWriter to tab-separated text. No change in cell text or order."
    values = [[None if r[k] == "NA" else float(r[k]) for k in numeric] for r in rows]
    assert sum(x is None for r in values for x in r) == (35 if site == "penguins" else 37)
    info = {key: [row[key] for row in rows] for key in annotations}
    expected = dict(data=values, dims=DIMS, labels=dict(sample=_labels(range(len(rows))), feature=_labels(numeric)),
                    axis_info={"sample": annotations}, info=dict(info, missing_code=None))
    options = dict(dims=DIMS, labels={"feature": "builtin"}, info_columns={k: k for k in annotations})
    if name == "TxtReader":
        options.update(reader="csv")
    _measure(name, site, path, options, expected, reference, dict(source, conversion=conversion), record_property)


FORMATS = dict(JsonTableReader="json", ExcelReader="xlsx", ArrowReader="ipc", ParquetReader="parquet",
               NpyReader="npy", ValuesReader="values", MtxReader="mtx")


@pytest.mark.parametrize("name", FORMATS)
def test_iris_format_projections(name, tmp_path, record_property):
    spec = json.loads((BASE / "expected.json").read_bytes())["iris"]
    raw = BASE / spec["file"]
    assert _sha(raw) == spec["sha256"]
    fields = spec["fields"][:4]
    with raw.open(encoding="ascii", newline="") as stream:
        mm = [[Decimal(x) * 10 for x in row[:4]] for row in csv.reader(stream) if row]
    assert all(x == int(x) for row in mm for x in row)
    values = [list(map(int, row)) for row in mm]
    assert len(values) == 150 and len(fields) == 4
    path = tmp_path / ("iris." + FORMATS[name])
    options = dict(dims=DIMS, labels={"feature": "builtin"})
    labels = dict(sample=_labels(range(len(values))), feature=_labels(fields))
    info = dict(missing_code=None)
    reference = dict(python=python_version(), numpy=np.__version__, pandas=version("pandas"))
    provenance = dict(doi=spec["doi"], sha256=spec["sha256"], file=spec["file"], rows=len(values),
                      projection="First four numeric fields, centimetres to integer millimetres, omit species.",
                      fields=fields)
    if name == "JsonTableReader":
        import pandas as pd
        path.write_bytes(json.dumps([dict(zip(fields, row, strict=True)) for row in values]).encode())
        frame = pd.read_json(path, orient="records", convert_dates=False)
        assert frame.columns.tolist() == fields and frame.to_numpy().tolist() == values
        reference.update(method="pandas.read_json and original CSV cells")
    elif name == "ExcelReader":
        excel = pytest.importorskip("openpyxl")
        book = excel.Workbook()
        book.active.append(fields)
        for row in values:
            book.active.append(row)
        book.save(path)
        book.close()
        book = excel.load_workbook(path, read_only=True, data_only=True)
        try:
            assert [list(r) for r in book.active.values] == [fields, *values]
        finally:
            book.close()
        reference.update(method="openpyxl in read-only mode and original CSV cells", openpyxl=excel.__version__)
    elif name in {"ArrowReader", "ParquetReader"}:
        arrow = pytest.importorskip("pyarrow")
        table = arrow.table(dict(zip(fields, zip(*values, strict=True), strict=True)))
        if name == "ArrowReader":
            with arrow.ipc.new_file(str(path), table.schema) as stream:
                stream.write_table(table)
            check = arrow.ipc.open_file(str(path)).read_all()
        else:
            import pyarrow.parquet as parquet
            parquet.write_table(table, path)
            with parquet.ParquetFile(path) as source:
                check = source.read()
        assert check.column_names == fields and [[r[k] for k in fields] for r in check.to_pylist()] == values
        reference.update(method="pyarrow independent read and original CSV cells", pyarrow=arrow.__version__)
    elif name == "MtxReader":
        from scipy import io, sparse
        ids = [f"row-{i:03}" for i in range(len(values))]
        labels["sample"] = _labels(ids)
        options["labels"]["sample"] = "builtin"
        (tmp_path / "features.tsv").write_bytes(("\n".join(ids) + "\n").encode())
        (tmp_path / "barcodes.tsv").write_bytes(("\n".join(fields) + "\n").encode())
        with path.open("xb") as stream:
            io.mmwrite(stream, sparse.coo_matrix(values), field="integer", symmetry="general")
        assert io.mmread(BytesIO(path.read_bytes())).toarray().tolist() == values
        reference.update(method="scipy.io.mmread with original CSV and both label files", scipy=version("scipy"))
    elif name == "NpyReader":
        np.save(path, np.asfortranarray(values, dtype=">i4"), allow_pickle=False)
        labels["feature"] = _labels(range(4))
        assert np.load(path, allow_pickle=False).tolist() == values
        reference.update(method="numpy.load and original CSV cells")
    else:
        assert name == "ValuesReader"
        provenance.update(fields=fields[:1])
        values = [r[0] for r in values]
        path.write_bytes(("id length\n" + "".join(f"{i} {v}\n" for i, v in enumerate(values))).encode())
        assert np.loadtxt(path, skiprows=1, usecols=1).tolist() == values
        options = dict(dims=["value"], labels={}, column=1, header=True)
        labels = dict(value=_labels(range(len(values))))
        info["n_values"] = len(values)
        reference.update(method="numpy.loadtxt and original sepal lengths")
    expected = dict(data=values, dims=options["dims"], labels=labels, info=info, axis_info={})
    _measure(name, "iris_mm", path, options, expected, reference, provenance, record_property)


def _camera():
    skimage = pytest.importorskip("skimage")
    from skimage import data
    path = Path(os.getenv("OPERONSI_PUBLIC_INPUTS", Path(skimage.__file__).parent / "data")) / "camera.png"
    if not path.exists():
        path = Path(skimage.__file__).parent / "data" / "camera.png"
    assert _sha(path) == "b0793d2adda0fa6ae899c03989482bff9a42d3d5690fc7e3648f2795d730c23a"
    image = data.camera()
    assert image.shape == (512, 512) and image.dtype == np.uint8
    return path, image, skimage


def test_public_camera_png(record_property):
    path, image, skimage = _camera()
    dims = ["row", "column"]
    expected = dict(data=image.tolist(), dims=dims, labels={d: _labels(range(1, 513)) for d in dims},
                    info=dict(mode="L", format="PNG", width=512, height=512, missing_code=None), axis_info={})
    reference = dict(method="skimage.data.camera", skimage=skimage.__version__, pillow=version("pillow"))
    source = dict(file="skimage/data/camera.png", sha256=_sha(path), license="CC0", creator="Lav Varshney")
    _measure("PngReader", "camera", path, dict(dims=dims, labels={}), expected, reference, source, record_property)


def _public_form():
    _, frame, fields, _, details = observations("penguins")
    form = Form(frame[fields].to_numpy(dtype=float), DIMS.copy(),
                dict(sample=_labels(frame[ID]), feature=_labels(fields)),
                info=dict(missing_code=np.nan, unit=[details["source"]["units"][k] for k in fields],
                          island=frame.Island.tolist()), axis_info={"feature": ["unit"], "sample": ["island"]})
    form.validate()
    return form, dict(details["source"], row_key=details["key"], selection=fields)


@pytest.mark.parametrize("fmt", ["csv", "tsv", "npy"])
def test_penguin_files_reread(fmt, tmp_path, record_property):
    import pandas as pd

    step, proof = _proof("export_results")
    form, source = _public_form()
    before = deepcopy(_snapshot(form))
    ctx = Context(tmp_path / "task", {})
    params = dict(output="stored", format=fmt, include_labels=True)
    ctx.step_params = params.copy()
    try:
        step.run(ctx, [form])
        path = Path(ctx["stored"].files["data"])
        lost = ["axis_info", "unit", "island", "missing_code"]
        expected = dict(data=before["data"])
        observed = {}
        if fmt == "npy":
            actual = np.load(path, allow_pickle=False)
            lost += ["labels", "dims"]
            method = "numpy.load"
        else:
            frame = pd.read_csv(path, sep="," if fmt == "csv" else "\t", float_precision="round_trip",
                                dtype={"sample": str})
            observed.update(sample=frame.pop("sample").tolist(), feature=frame.columns.tolist())
            expected.update(sample=list(before["labels"]["sample"]), feature=list(before["labels"]["feature"]))
            actual = frame.to_numpy()
            lost.append("column_dimension_name")
            method = "pandas.read_csv round_trip"
        observed["data"] = np.where(np.isnan(actual), None, actual).tolist()
        assert before == _snapshot(form) and expected == observed
        _emit(record_property, proof, case="penguins", parameters=params, provenance=source, input=before,
              file_sha256=_sha(path), reference=dict(method=method, pandas=pd.__version__, numpy=np.__version__),
              expected=expected, observed=observed, metric="exact cells, missingness and representable IDs",
              tolerance=0, deviation=0, lost=lost, conclusion="pass",
              limitations="Typed units and island annotations are absent from the exported file.")
    finally:
        ctx.finalize()


@pytest.mark.parametrize("fmt", ["csv", "json"])
def test_penguin_report_reread(fmt, tmp_path, record_property):
    step, proof = _proof("result_report")
    form, source = _public_form()
    before = deepcopy(_snapshot(form))
    params = dict(format=fmt, title="Palmer penguins")
    ctx = _Context(**params)
    ctx.task_dir, ctx.artifacts = tmp_path, {}
    step.run(ctx, [form])
    artifact, = ctx.artifacts["native_results"]["report"]["files"]
    path = Path(artifact["path"])
    data = path.read_bytes()
    assert len(data) == artifact["bytes"] and before == _snapshot(form)
    if fmt == "csv":
        actual = list(csv.reader(StringIO(data.decode(), newline=""), strict=True))
        expected = [["item", "value"], ["shape", "344x6"], ["dims", "sample, feature"], ["dtype", "float64"],
                    ["labels[sample]", "344 entries"], ["labels[feature]", "6 entries"],
                    ["info[missing_code]", "nan"], ["info[unit]", str(form.info["unit"])],
                    ["info[island]", str(form.info["island"])[:120]], ["preview", json.dumps(form.data[:5].tolist())]]
    else:
        actual = json.loads(data)
        expected = dict(title=params["title"], shape=[344, 6], dims=DIMS, dtype="float64")
    assert actual == expected
    _emit(record_property, proof, case="penguins", parameters=params, provenance=source, input=before,
          file_sha256=_sha(path), reference=dict(method="csv.reader(strict) or json.loads", python=python_version()),
          expected=expected, observed=actual, metric="exact summary fields", tolerance=0, deviation=0,
          lost=["full matrix", "sample identifiers", "feature identifiers", "axis bindings", "full annotations"],
          conclusion="pass", limitations="Summary only. CSV includes five preview rows and truncated metadata.")


def _pack(array):
    raw = np.asarray(array, dtype="<f8").tobytes(order="C")
    return dict(dtype="<f8", shape=array.shape, order="C", sha256=sha256(raw).hexdigest(),
                zlib_base64=b64encode(zlib.compress(raw)).decode("ascii"))


@pytest.mark.parametrize("name", ["image_sobel_gradient", "image_otsu_threshold", "image_gaussian_blur",
                                  "image_connected_components", "image_histogram_equalization"])
def test_public_camera_pixels(name, record_property):
    path, image, skimage = _camera()
    from scipy import ndimage
    from skimage import filters, measure

    a = image.astype(float)
    params = dict(output="result")
    ids = [f"line-{i}" for i in range(len(image))]
    dims = ["row", "field"]
    labels = dict(row=_labels(ids), field=_labels(range(512)))
    info = dict(missing_code=np.nan, original_id=ids)
    axes = {"row": ["original_id"]}
    provenance = dict(file="skimage/data/camera.png", sha256=_sha(path), license="CC0", creator="Lav Varshney",
                      selection="all pixels as float64")
    tol = 1e-11
    if name == "image_gaussian_blur":
        params.update(sigma=1.25, truncate=3.)
        expected = ndimage.gaussian_filter(a, sigma=1.25, truncate=3., mode="reflect")
        reference = "scipy.ndimage.gaussian_filter"
    elif name == "image_sobel_gradient":
        expected = np.hypot(ndimage.sobel(a, axis=0), ndimage.sobel(a, axis=1))
        expected[[0, -1], :] = expected[:, [0, -1]] = 0
        reference = "scipy.ndimage.sobel, Euclidean magnitude with zeroed border"
    elif name == "image_histogram_equalization":
        expected = np.searchsorted(np.sort(image.ravel()), image, side="right") / image.size
        reference = "Empirical CDF from all ranks at 256 integer levels"
        tol = 0.
    elif name == "image_connected_components":
        a = (image > 128).astype(float)
        provenance.update(selection="all pixels binarized strictly above 128")
        params.update(min_area=12)
        objects = measure.regionprops(measure.label(a.astype(int), connectivity=1))
        expected = np.array([[r.label, r.area, *r.centroid, *r.bbox[:2], r.bbox[2]-1, r.bbox[3]-1]
                             for r in objects if r.area >= params["min_area"]])
        reference = "skimage.measure.label and regionprops with 4-neighbor connectivity, inclusive maximum corners"
    else:
        assert name == "image_otsu_threshold"
        split = int(filters.threshold_otsu(image))
        low, high = a[a <= split], a[a > split]
        fraction = len(high) / a.size
        expected = np.array([[(low.max()+high.min())/2, fraction*(1-fraction)*(high.mean()-low.mean())**2, fraction]])
        reference = "skimage.filters.threshold_otsu on uint8, midpoint and variance from the two pixel classes"
    form = Form(a.copy(), list(dims), deepcopy(labels), info=deepcopy(info), axis_info=deepcopy(axes))
    step, proof = _proof(name)
    ctx = _Context(**params)
    step.run(ctx, [form])
    assert list(ctx) == ["result"] and ctx.step_params == params
    assert np.array_equal(form.data, a) and form.labels == labels and form.dims == dims
    assert form.info == info and form.axis_info == axes
    out = ctx["result"]
    out.validate()
    if name in ("image_otsu_threshold", "image_connected_components"):
        if name == "image_otsu_threshold":
            dims = ["entry", "statistic"]
            labels = dict(entry={"otsu": 0},
                          statistic=_labels(["threshold", "between_class_variance", "foreground_fraction"]))
            assert np.array_equal(a > split, a > out.data[0, 0])
        else:
            dims = ["component", "statistic"]
            labels = dict(component=_labels([f"c{int(i)}" for i in expected[:, 0]]),
                          statistic=_labels(["label", "area", "centroid_y", "centroid_x",
                                             "bbox_y0", "bbox_x0", "bbox_y1", "bbox_x1"]))
        info, axes = dict(missing_code=np.nan), {}
    assert out.dims == dims and out.labels == labels and out.axis_info == axes
    assert out.info.keys() == info.keys() and np.isnan(out.info["missing_code"])
    assert out.info.get("original_id") == info.get("original_id")
    assert out.data.shape == expected.shape and out.data.dtype == expected.dtype == np.float64
    err = np.abs(out.data - expected)
    assert err.max() <= tol
    _emit(record_property, proof, case="camera", provenance=provenance, reference=reference, parameters=params,
          versions=dict(numpy=np.__version__, scipy=version("scipy"), skimage=skimage.__version__),
          input=_pack(a), expected=_pack(expected), observed=_pack(out.data), dims=dims, labels=labels,
          info=dict(info, missing_code=None), axis_info=axes, comparison_count=int(err.size),
          tolerance=tol, metric="Maximum absolute cell error with exact axes and metadata",
          deviation=float(err.max()), conclusion="pass",
          limitations="One complete 8-bit image, no claim for other bit depths, physical scales or color.")
