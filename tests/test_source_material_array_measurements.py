"""Array readers on public radiographs and weather measurements. See docs/protocol/operator.md."""

from copy import deepcopy
import csv
from functools import lru_cache
from importlib import import_module
import inspect
from io import StringIO
import json
from pathlib import Path
import struct
import warnings

import numpy as np
import pytest

from field_observations import BASE, SOURCES
from scripts.build_official_library import SEED
from src.core import ReaderError
from test_source_array_measurements import _observations
from test_source_file_measurements import _labels, _sha
from test_source_observation_measurements import _pack, _snap


MRC, H5, ZARR = "MrcReader", "H5Reader", "ZarrReader"
AXES = ["frame", "pixel"]
TYPES = {"i8": "i1", "i16": "i2", "half": "f2", "float": "f4", "missing": "f4",
         "big_endian": ">u2", "big_float": ">f4"}
VOLUMES = (*TYPES, "original", "range", "permuted", "extended", "alternate_stamp",
           "no_labels", "two_labels")
MRC_BAD = ("bad_id", "bad_stamp", "bad_mode", "negative_spacing", "negative_grid", "bad_mapping",
           "bad_count", "label_gap", "truncated", "trailing", "bad_origin", "bad_header_size",
           "bad_dim", "same_dim", "fractional_start", "float_stop", "flag_limit", "zero_limit",
           "negative_start", "outside", "over_budget", "infinite", "wrong_stack",
           "empty_dim", "float_limit", "short_header")
TABLES = ("weather", "nested", "wide_exact", "int32", "auto")
BAD_TABLES = ("complex", "bool", "empty", "inf", "rounded_integer", "wrong_dim", "max_uint64",
              "same_dim", "absent", "not_matrix", "wrong_key_type", "corrupt")
BAD_LABELS = ("short_labels", "nested_labels", "string_labels", "missing_label", "wrong_root")


def _measure(name, case, path, params, provenance, reference, expected, lost, record):
    entry, = [r for r in json.loads((SEED / "reader_index.json").read_bytes()) if r["id"] == name]
    module, cls = entry["entry_point"].split(":")
    op = getattr(import_module(module), cls)()
    source = Path(inspect.getfile(type(op))).resolve()
    assert source == SEED / entry["doc"] and op.definition["id"] == name
    assert op.definition["version"] == entry["version"]

    def hashes():
        paths = path.rglob("*") if path.is_dir() else [path]
        return {p.relative_to(path.parent).as_posix(): _sha(p) for p in paths if p.is_file()}

    helpers = [SEED.parents[1] / "src/core/numeric.py", source.parent / "_array_values.py"]
    implementation = import_module(module)
    for helper in (implementation.numeric_matrix, implementation.require_axes):
        assert Path(inspect.getfile(helper)).resolve() == helpers[1]
    if name == ZARR:
        helpers.append(source.parent / "_labels.py")
    proof = dict(operator=name, entry_point=entry["entry_point"], version=entry["version"], case=case,
                 source=entry["doc"], source_sha256=_sha(source), parameters=params,
                 parameters_sha256=_sha(source.parent / op.parameters_file), test_sha256=_sha(Path(__file__)),
                 reader_helpers={p.relative_to(SEED.parents[1]).as_posix(): _sha(p) for p in helpers},
                 input_sha256=hashes(), reference=reference, provenance=provenance, lost=lost,
                 scope="source_unit", protocol_identity=None, acceptance=False, expected=_pack(expected),
                 metric="Exact shape, cells, missingness, labels, header fields, dtype and axis annotations",
                 tolerance=0, limitations="Source-only array projections. No calibration, inferred depth, "
                 "measurement accuracy or release claim. Format-specific attributes outside the selection omitted.")
    try:
        if expected is None:
            with pytest.raises(ReaderError) as caught:
                op.read(path, **deepcopy(params))
            proof.update(conclusion="rejected", rejected=dict(fault=case, reason=str(caught.value)))
        else:
            actual = op.read(path, **deepcopy(params))
            proof["observed"] = _snap(actual)
            actual.validate()
            assert proof["observed"] == proof["expected"]
            proof.update(conclusion="matched", deviation=0)
        assert proof["input_sha256"] and hashes() == proof["input_sha256"]
    except (Exception, pytest.fail.Exception) as exc:
        proof.update(conclusion="failure", issue=str(exc)[:800])
        raise
    finally:
        record("source_material_array", json.dumps(_pack(proof), ensure_ascii=False, allow_nan=False, sort_keys=True))


@lru_cache
def _nickel():
    tif = pytest.importorskip("tifffile")
    original, provenance = _observations("nickel_solidification.tif")
    frames = tif.imread(original)
    assert frames.shape == (11, 384, 512) and frames.dtype == np.uint16
    return frames[:, 168:184, 220:244].copy(), dict(provenance, original_shape=list(frames.shape),
        projection="All eleven frames, rows 168:184, columns 220:244. Axis three indexes time frames. "
                   "Header geometry is a controlled format probe, not physical calibration."), tif.__version__


def _mrc_file(path, case, library):
    crop, src, version = _nickel()
    dtype = TYPES.get(case, "u2")
    offset, divisor = {"i8": (20480., 32.), "i16": (20480., 1.), "half": (20480., 256.),
                       "float": (20480., 256.), "big_float": (20480., 256.)}.get(case, (0., 1.))
    encoded = ((crop.astype(float)-offset)/divisor).astype(dtype)
    if case == "missing":
        encoded[2, 4, 6] = np.nan
    with library.new(path) as f:
        f.set_data(encoded.copy())
        f.set_image_stack()
        f.voxel_size = (.25, 1.5, 1.)
        h = f.header
        h.label[0] = b"Nickel frame index"
        if case == "no_labels":
            h.nlabl = 0
            h.label[0] = b""
        if case == "two_labels":
            f.add_label("Frame spacing is artificial")
        h.origin = (7., -2., 0.)
        h.nxstart, h.nystart, h.nzstart = 220, 168, 0
        if case == "permuted":
            h.mapc, h.mapr = 2, 1
        if case == "extended":
            f.set_extended_header(np.arange(32, dtype="u1"))
            h.exttyp = b"CCP4"
        if case in ("missing", "half"):
            f.reset_header_stats()
    provenance = dict(src, requested_dtype=dtype, offset=offset, divisor=divisor, case=case,
                      transform="(uint16 crop - offset) / divisor then dtype cast; missing injects NaN at [2,4,6]")
    error = np.abs(encoded.astype(float) * divisor + offset - crop)
    provenance.update(projection_max_abs=float(np.nanmax(error)),
                      quantized_cells=int(np.count_nonzero(error > 0)))
    raw = bytearray(path.read_bytes())
    for issue, (pos, fmt, val) in {
        "bad_id": (208, "4s", b"XXXX"), "bad_stamp": (212, "4s", bytes([68, 9, 0, 0])),
        "alternate_stamp": (212, "4s", bytes([68, 65, 0, 0])), "bad_mode": (12, "i", 5),
        "negative_spacing": (40, "f", -1.), "negative_grid": (28, "i", -1),
        "bad_mapping": (64, "i", 2), "bad_count": (220, "i", 11),
        "label_gap": (220, "i", 2), "bad_origin": (196, "f", np.inf),
        "bad_header_size": (92, "i", -4),
    }.items():
        if case == issue:
            struct.pack_into("<"+fmt, raw, pos, val)
    if case == "wrong_stack":
        struct.pack_into("<i", raw, 88, 401)
        struct.pack_into("<i", raw, 36, 3)
    if case == "short_header":
        del raw[900:]
    if case == "truncated":
        del raw[-1:]
    if case == "trailing":
        raw.extend(b"unexpected")
    if case == "infinite":
        struct.pack_into("<i", raw, 12, 2)
        raw[1024:] = encoded.astype("<f4").tobytes()
        struct.pack_into("<f", raw, 1024, np.inf)
    path.write_bytes(raw)
    return encoded, provenance, dict(tifffile=version, mrcfile=library.__version__, numpy=np.__version__,
        method="tifffile.imread, direct projected cells, mrcfile.open and MrcFile.validate")


@pytest.mark.parametrize("case", VOLUMES+MRC_BAD)
def test_nickel_frames(case, tmp_path, record_property):
    mrc = pytest.importorskip("mrcfile")
    path = tmp_path / "nickel.mrc"
    encoded, src, ref = _mrc_file(path, case, mrc)
    params = dict(dims=AXES, labels={})
    params.update(dict(range=dict(slice_start=3, slice_stop=7), bad_dim=dict(dims=["frame"]),
                       same_dim=dict(dims=["index", "index"]), fractional_start=dict(slice_start=1.5),
                       empty_dim=dict(dims=["", "pixel"]), float_limit=dict(max_cells=5000.5),
                       float_stop=dict(slice_stop=4.5), flag_limit=dict(max_cells=True), zero_limit=dict(max_cells=0),
                       negative_start=dict(slice_start=-1), outside=dict(slice_stop=12),
                       over_budget=dict(max_cells=20)).get(case, {}))
    lost = ["TIFF metadata", "pixels outside crop"]
    if src["quantized_cells"]:
        lost.append("cast quantization")
    if case == "extended":
        lost.append("extended header payload")
    expected = None
    if case in VOLUMES:
        with mrc.open(path) as f:
            assert f.validate()
            np.testing.assert_array_equal(f.data, encoded)
            h = f.header
            start, stop = params.get("slice_start", 0), params.get("slice_stop", len(encoded))
            values = np.vstack([f.data[i].ravel(order="C") for i in range(start, stop)])
            meta = {k: int(h[k]) for k in ("nx", "ny", "nz", "mx", "my", "mz", "nxstart", "nystart", "nzstart",
                                             "mapc", "mapr", "maps", "ispg", "mode", "nsymbt", "nlabl")}
            meta.update(missing_code=None, format="MRC", layout="ccp4", mode_name=f.data.dtype.name,
                        byte_order="big" if mrc.utils.byte_order_from_machine_stamp(h.machst) == ">" else "little",
                        rms=float(h.rms),
                        cella=list(h.cella.tolist()), cellb=list(h.cellb.tolist()), origin=list(h.origin.tolist()),
                        voxel_size=list(f.voxel_size.tolist()), machine_stamp=h.machst.tobytes().hex(),
                        label=(f.get_labels() or [""])[0], slice_start=start, slice_stop=stop)
            if h.nlabl > 1:
                meta["header_labels"] = f.get_labels()
            expected = dict(data=values, dims=AXES, labels=dict(frame=_labels(range(start, stop)),
                            pixel=_labels(range(values.shape[1]))), info=meta, axis_info={}, dtype="float32")
            ref["header_validation"] = True
    elif case in ("bad_id", "bad_stamp", "negative_spacing", "negative_grid", "bad_mapping",
                  "bad_count", "label_gap", "trailing"):
        diag = StringIO()
        with warnings.catch_warnings(record=True) as notes:
            ref["header_validation"] = mrc.validate(path, print_file=diag)
        ref.update(validation_messages=diag.getvalue(), warnings=[str(w.message) for w in notes])
        assert not ref["header_validation"]
    _measure(MRC, case, path, params, src, ref, expected, lost, record_property)


def _weather(case):
    src = SOURCES["huairou"]
    original = BASE / src["file"]
    assert _sha(original) == src["sha256"]
    fields = ["PM2.5", "NO2", "TEMP", "PRES"]
    with original.open(encoding="utf-8", newline="") as stream:
        rows = list(csv.DictReader(stream, strict=True))
    ids = [row["station"]+"-"+row["No"] for row in rows]
    data = np.array([[np.nan if row[k] == "NA" else float(row[k]) for k in fields] for row in rows])
    assert data.shape == (168, 4) and np.isnan(data).any()
    if case in ("wide_exact", "rounded_integer", "int32"):
        data = np.rint(10*data[np.isfinite(data).all(axis=1)]).astype(np.int64)
        ids = [k for k, row in zip(ids, rows, strict=True) if not any(row[f] == "NA" for f in fields)]
        if case == "int32":
            data = (data + 2**25).astype(">i4")
        else:
            data = data * 2 + 2**53
            if case == "rounded_integer":
                data[0, 0] += 1
    if case == "max_uint64":
        data = np.rint(np.abs(np.nan_to_num(data))).astype(np.uint64)
        data[0, 0] = np.iinfo(np.uint64).max
    if case == "complex":
        data = data.astype(complex)+1j
    if case == "bool":
        data = np.isfinite(data)
    if case == "inf":
        data[0, 0] = np.inf
    if case == "empty":
        data = data[:0]
        ids = []
    if case == "not_matrix":
        data = data[:, 0]
    if case == "duplicate":
        ids[:3] = ["site", "site#2", "site"]
    if case == "short_labels":
        ids = ids[:-1]
    if case == "nested_labels":
        ids[0] = [ids[0]]
    if case == "string_labels":
        ids = "Q"*len(ids)
    if case == "missing_label":
        ids[0] = None
    return data, ids, fields, dict(src, selected_fields=fields, case=case, key=["station", "No"],
        transformations="Wide controls use complete rows: round(10 * measurement) + 2**25 for int32, "
                        "or 2 * round(10 * measurement) + 2**53. Rounded integer adds 1 at [0,0].")


@pytest.mark.parametrize("name,case", [(name, case) for name in (H5, ZARR) for case in TABLES+BAD_TABLES]
                         + [(ZARR, case) for case in ("root", "duplicate", *BAD_LABELS)])
def test_weather_array_boundaries(name, case, tmp_path, record_property):
    x, ids, fields, src = _weather(case)
    path = tmp_path / ("air.hdf5" if name == H5 else "air.zarr")
    key = "station/readings" if case == "nested" else "readings"
    dims = ["hour", "variable"]
    opts = dict(dims=dims, labels={})
    if case == "wrong_dim":
        opts["dims"] = ["hour"]
    if case == "same_dim":
        opts["dims"] = ["sample", "sample"]
    expected = None
    lost = ["unselected fields", "units"]
    ref = dict(numpy=np.__version__, source="csv.DictReader with explicit NA replacement")
    field = "dataset" if name == H5 else "array"
    if case not in ("auto", "root"):
        opts[field] = "unknown" if case in ("absent", "wrong_root") else 3 if case == "wrong_key_type" else key
    units = [src["units"][k] for k in fields]
    if name == H5:
        h5 = pytest.importorskip("h5py")
        ref.update(method="h5py.Dataset.read_direct and original CSV cells", h5py=h5.__version__)
        with h5.File(path, "w") as f:
            ds = f.create_dataset(key, data=x, chunks=True, compression="gzip")
            if ids:
                ds.attrs.update(rows=ids, columns=fields, units=units)
        info = dict(dataset="/"+key, missing_code=None)
        lost.extend(["rows", "columns"])
        if x.ndim == 2 and x.size:
            with h5.File(path, "r") as f:
                back = np.empty_like(x)
                f[key].read_direct(back)
                np.testing.assert_array_equal(back, x)
                assert list(f[key].attrs["rows"]) == ids and list(f[key].attrs["columns"]) == fields
                assert list(f[key].attrs["units"]) == units
            names = _labels(range(len(ids))), _labels(range(len(fields)))
    else:
        zarr = pytest.importorskip("zarr", minversion="3")
        ref.update(method="zarr.open_array and orthogonal indexing against CSV", zarr=zarr.__version__)
        root = case in ("root", "wrong_root")
        if root:
            ds = zarr.create_array(store=str(path), data=x)
        else:
            ds = zarr.open_group(str(path), mode="w").create_array(key, data=x)
        ds.attrs.update(rows=ids, columns=fields, units=units)
        info = dict(format="Zarr", array="/" if root else key, missing_code=None)
        if x.ndim == 2 and x.size:
            fetched = zarr.open_array(str(path if root else path / key), mode="r")
            back = fetched.get_orthogonal_selection((slice(None), slice(None)))
            np.testing.assert_array_equal(back, x)
            assert fetched.attrs["rows"] == ids and fetched.attrs["columns"] == fields
            assert fetched.attrs["units"] == units
            if case == "duplicate":
                ids[2] = "site#2#2"
                lost.append("third row label was a duplicate; renamed with collision avoidance")
            if case not in BAD_LABELS:
                names = _labels(ids), _labels(fields)
    if case == "corrupt":
        if name == H5:
            path.write_bytes(path.read_bytes()[:20])
        else:
            (path / "zarr.json").write_bytes(b"invalid")
    if case in TABLES or case in ("root", "duplicate"):
        expected = dict(data=x, dims=dims, axis_info={}, info=info, dtype="float64",
                        labels=dict(zip(dims, names, strict=True)))
    _measure(name, case, path, opts, src, ref, expected, lost, record_property)
