"""Compare generic source readers with independent file decoders under docs/protocol/operator.md."""

from copy import deepcopy
import gzip
from importlib import import_module
import inspect
from io import BytesIO
import json
import os
from pathlib import Path
import struct

import numpy as np
import pytest

from scripts.build_official_library import SEED
from src.core import ReaderError
from test_source_file_measurements import _labels, _sha, _snapshot


VERTICES = [[0, 0, 0.5], [2, 0, 0.5], [2, 1, 0.5], [0, 1, 0.5]]
FACES = [[0, 1, 2], [0, 2, 3]]
FIELDS = ["x", "y", "z", "v0", "v1", "v2"]
AXES = ["slice", "voxel"]
AFFINE = [[0, -2, 0, 10], [1, 0, 0, -3], [0, 0, 4, 5], [0, 0, 0, 1]]
DATA = np.arange(-12, 12, dtype=np.int16).reshape(4, 2, 3)
ARRAY = [[1.25, None], [2.5, -2], [3, -0.25]]


def _measure(path, name, case, params, reference, expected, invalid, record_property, lost=(), provenance=None):
    item, = [i for i in json.loads((SEED / "reader_index.json").read_bytes()) if i["id"] == name]
    module, cls = item["entry_point"].split(":")
    reader = getattr(import_module(module), cls)()
    source = Path(inspect.getfile(type(reader))).resolve()
    assert source == SEED / item["doc"]
    assert reader.definition["id"] == name and reader.definition["version"] == item["version"]

    def files():
        paths = path.rglob("*") if path.is_dir() else [path]
        return {p.relative_to(path.parent).as_posix(): _sha(p) for p in paths if p.is_file()}

    before = files()
    assert before
    actual = _snapshot(reader.read(path, **deepcopy(params)))
    outcome = dict(metric="exact_cells_labels_and_metadata", deviation=0, conclusion="matched")
    assert actual == expected
    rejected = {}
    for fault, (change, pattern) in invalid.items():
        options = dict(deepcopy(params), **change)
        with pytest.raises(ReaderError, match=pattern) as caught:
            reader.read(path, **options)
        rejected[fault] = dict(parameters=options, reason=str(caught.value))
    assert before == files()
    proof = dict(operator=name, version=item["version"], source=item["doc"], entry_point=item["entry_point"],
                 source_sha256=_sha(source), parameters_sha256=_sha(source.parent / reader.parameters_file),
                 test_sha256=_sha(Path(__file__)), case=case, scope="source_unit", protocol_identity=None,
                 acceptance=False, input_sha256=before, parameters=params, reference=reference,
                 observed=actual, expected=expected, rejected=rejected, tolerance=0, lost=list(lost),
                 provenance=provenance, limitations="Specified projection of one public file. No domain claim."
                 if provenance else "Synthetic files only. No scale or domain claims.", **outcome)
    record_property("source_array", json.dumps(proof, ensure_ascii=False, allow_nan=False, sort_keys=True))


def _encode_mesh(kind):
    points = [" ".join(map(str, v)) for v in VERTICES]
    coords = ["3 " + " ".join(map(str, v)) for v in FACES]
    if kind == "obj":
        lines = ["o plane", *("v " + p for p in points), "f 1 2 3", "f -4 -2 -1"]
    elif kind == "off":
        lines = ["OFF", "4 2 5", *points, *coords]
    elif kind == "ply":
        lines = ["ply", "format ascii 1.0", "element vertex 4", "property float x", "property float y",
                 "property float z", "element face 2", "property list uchar int vertex_indices", "end_header",
                 *points, *coords]
    elif kind == "binary":
        vertices = np.array(VERTICES)[FACES]
        facets = [struct.pack("<12fH", 0, 0, 1, *triangle.ravel(), 0) for triangle in vertices]
        return b"plane".ljust(80, b"\0") + struct.pack("<I", len(facets)) + b"".join(facets)
    else:
        assert kind == "ascii"
        lines = ["solid plane"]
        for face in FACES:
            lines.extend(["facet normal 0 0 1", "outer loop", *("vertex " + points[i] for i in face),
                          "endloop", "endfacet"])
        lines.append("endsolid plane")
    return ("\n".join(lines) + "\n").encode("ascii")


@pytest.mark.parametrize("kind", ("obj", "off", "ply", "ascii", "binary"))
def test_source_mesh_coordinates_and_connectivity(kind, tmp_path, record_property):
    trimesh = pytest.importorskip("trimesh")
    ext = "stl" if kind in ("ascii", "binary") else kind
    name = ext.capitalize() + "Reader"
    path = tmp_path / ("plane." + ext)
    path.write_bytes(_encode_mesh(kind))
    mesh = trimesh.load_mesh(BytesIO(path.read_bytes()), file_type=ext, process=False)
    assert mesh.triangles.tolist() == np.asarray(VERTICES)[FACES].tolist()
    dims = ["element", "field"]
    params = dict(dims=dims, labels={}, max_faces=2)
    info = dict(missing_code=None, n_vertices=4, n_faces=2)
    if ext == "stl":
        params.update(merge_vertices=True)
        info.update(format=kind, merge_vertices=True, name="plane")
    else:
        params.update(triangulate=True)
        info.update(polygons=0, triangulated=True, format="ascii" if ext != "obj" else "obj")
        if ext == "obj":
            info["objects"] = ["plane"]
        elif ext == "off":
            info["variant"] = "OFF"
        else:
            info.update(elements=["vertex", "face"], face_property="vertex_indices")
    data = [v + [None] * 3 for v in VERTICES] + [[None] * 3 + f for f in FACES]
    indices = [f"vertex{i}" for i in range(4)] + ["face0", "face1"]
    labels = dict(element=_labels(indices), field=_labels(FIELDS))
    expected = dict(dims=dims, data=data, info=info, labels=labels, axis_info={})
    ref = dict(method="trimesh.load_mesh(process=False).triangles and explicit indices", version=trimesh.__version__)
    errors = dict(faces=({"max_faces": 1}, "max_faces"), axes=({"dims": ["only"]}, "dims"))
    _measure(path, name, kind, params, ref, expected, errors, record_property,
             lost=["facet_normals"] if ext == "stl" else [])


@pytest.mark.parametrize("kind", ("raw", "gzip", "nii", "scaled", "full_width"))
@pytest.mark.parametrize("bounds", ((0, 4), (1, 3)))
def test_source_volume_order_spacing_and_slices(kind, bounds, tmp_path, record_property):
    start, stop = bounds
    dims = AXES.copy()
    params = dict(dims=dims, labels={}, slice_start=start, slice_stop=stop)
    info = dict(missing_code=None, slice_start=start, slice_stop=stop, affine=AFFINE)
    if kind in ("raw", "gzip"):
        name = "NrrdReader"
        nrrd = pytest.importorskip("nrrd")
        path = tmp_path / "grid.nrrd"
        header = ("NRRD0005\ntype: int16\ndimension: 3\nspace: right-anterior-superior\nsizes: 3 2 4\n"
                  "space directions: (0,1,0) (-2,0,0) (0,0,4)\nkinds: domain domain domain\n"
                  "space origin: (10,-3,5)\nendian: big\nencoding: " + kind + "\n\n")
        payload = DATA.astype(">i2").tobytes()
        path.write_bytes(header.encode("ascii") + (gzip.compress(payload, mtime=0) if kind == "gzip" else payload))
        values, meta = nrrd.read(str(path), index_order="F")
        assert np.array_equal(values.T, DATA)
        assert meta["sizes"].tolist() == list(values.shape)
        assert meta["space directions"].T.tolist() == np.array(AFFINE)[:3, :3].tolist()
        assert meta["space origin"].tolist() == [10, -3, 5]
        info.update(format="NRRD", type="int16", datatype="int16", dimension=3, byte_order="big",
                    sizes=meta["sizes"].tolist(), space=meta["space"], space_origin=[meta["space origin"].tolist()],
                    encoding=kind, space_directions=meta["space directions"].tolist(),
                    kinds=meta["kinds"], line_skip=0, byte_skip=0)
        ref = dict(method="nrrd.read(index_order=F)", version=nrrd.__version__)
    else:
        name = "NiftiReader"
        nib = pytest.importorskip("nibabel")
        path = tmp_path / "grid.nii"
        image = nib.Nifti1Image(DATA.T.copy(), np.asarray(AFFINE))
        slope, intercept = (0.5, 3.25) if kind == "scaled" else (1.0, 0.0)
        image.header.set_slope_inter(slope, intercept)
        description = b"grid" * (20 if kind == "full_width" else 1)
        image.header["descrip"] = description
        nib.save(image, path)
        decoded = nib.load(path)
        values = decoded.get_fdata()
        assert decoded.affine.tolist() == AFFINE
        assert np.array_equal(values.T, DATA * slope + intercept)
        hdr = decoded.header
        assert hdr["descrip"].item() == description
        info.update(format="NIfTI-1", ndim=3, nx=3, ny=2, nz=4, datatype=4, datatype_name="int16",
                    byte_order="little", pixdim=hdr["pixdim"].tolist(), voxel_size=list(map(float, hdr.get_zooms())),
                    qform_code=int(hdr["qform_code"]), sform_code=int(hdr["sform_code"]), vox_offset=decoded.dataobj.offset,
                    scl_slope=slope, scl_inter=intercept, scaled=True, intent_code=0, cal_min=0, cal_max=0,
                    description=hdr["descrip"].item().decode("ascii"))
        ref = dict(method="nibabel.load().get_fdata()", version=nib.__version__)
    selected = [values[:, :, i].flatten(order="F").tolist() for i in range(start, stop)]
    expected = dict(data=selected, dims=dims, info=info, axis_info={},
                    labels=dict(slice=_labels(range(start, stop)), voxel=_labels(range(6))))
    bad = dict(bounds=({"slice_stop": 5}, "slice range"), limit=({"max_cells": 1}, "max_cells"),
               shape=({"dims": ["only"]}, "dims"))
    _measure(path, name, f"{kind}_{start}_{stop}", params, ref, expected, bad, record_property)


@pytest.mark.parametrize("name", ("H5Reader", "ZarrReader"))
def test_source_named_array_with_missing_and_additional_dataset(name, tmp_path, record_property):
    data = np.array(ARRAY, dtype="float64")
    params = dict(dims=["sample", "feature"], labels={})
    invalid = dict(wrong_axes=({"dims": ["sample"]}, "dims"))
    if name == "H5Reader":
        h5 = pytest.importorskip("h5py")
        path = tmp_path / "named.h5"
        with h5.File(path, "w") as f:
            f.create_dataset("matrix/values", data=data, chunks=(1, 2), compression="gzip")
            f.create_dataset("other", data=np.ones((7, 4)))
            f.create_dataset("vector", data=[1, 2])
            f["matrix/values"].attrs["units"] = "mm"
        with h5.File(path, "r") as f:
            output = np.empty_like(data)
            f["matrix/values"].read_direct(output)
            assert f["matrix/values"].attrs["units"] == "mm"
        params.update(dataset="matrix/values")
        info = dict(missing_code=None, dataset="/matrix/values")
        labels = dict(sample=_labels(range(3)), feature=_labels(range(2)))
        invalid.update(absent=({"dataset": "absent"}, "not found"), vector=({"dataset": "vector"}, "2D"))
        ref = dict(method="h5py.Dataset.read_direct", version=h5.__version__)
    else:
        zarr = pytest.importorskip("zarr", minversion="3")
        path = tmp_path / "named.zarr"
        group = zarr.open_group(str(path), mode="w")
        ds = group.create_array("values", data=data, chunks=(1, 2))
        ds.attrs.update(dict(rows=["001", "1", "last"], columns=["x", "y"], units="mm"))
        group.create_array("other", data=np.ones((7, 4)))
        other = zarr.open_group(str(path), mode="r")["values"]
        assert other.attrs["units"] == "mm"
        output = np.array([[other[i, j] for j in range(2)] for i in range(3)])
        params.update(array="values")
        info = dict(missing_code=None, array="values", format="Zarr")
        labels = dict(sample=_labels(other.attrs["rows"]), feature=_labels(other.attrs["columns"]))
        invalid.update(ambiguous=({"array": None}, "choose one"), absent=({"array": "absent"}, "not found"))
        ref = dict(method="zarr.open_group and cellwise indexing", version=zarr.__version__)
    np.testing.assert_array_equal(output, data)
    expected = dict(data=ARRAY, dims=params["dims"], labels=labels, info=info, axis_info={})
    _measure(path, name, "named", params, ref, expected, invalid, record_property, lost=["units"])


BUNNY_MEMBER = "bunny/reconstruction/bun_zipper_res4.ply"
BUNNY_PLY = "2ca4b1c9206eb2768f10eeb06f30d2dcf576c21f69243335660c896605d1f0ab"


def _observations(filename):
    from public_table_pins import PUBLIC_ARRAYS

    location = os.getenv("OPERONSI_PUBLIC_INPUTS")
    if not location:
        pytest.skip("Set OPERONSI_PUBLIC_INPUTS to the pinned public files")
    path = Path(location) / filename
    url, pin = PUBLIC_ARRAYS[filename]
    assert _sha(path) == pin
    return path, dict(file=filename, url=url, sha256=pin)


@pytest.mark.parametrize("kind", ("ply", "obj", "off", "stl", "stl_corners"))
def test_stanford_mesh(kind, tmp_path, record_property):
    import tarfile
    from hashlib import sha256

    trimesh = pytest.importorskip("trimesh")
    source, provenance = _observations("bunny.tar.gz")
    with tarfile.open(source, "r:gz") as archive:
        member = archive.getmember(BUNNY_MEMBER)
        assert member.isfile() and member.size < 100000
        raw = archive.extractfile(member).read()
    assert sha256(raw).hexdigest() == BUNNY_PLY
    original = trimesh.load_mesh(BytesIO(raw), file_type="ply", process=False, maintain_order=True)
    parts = raw.split(b"end_header\n", 1)[1].decode("ascii").splitlines()
    xyz = np.loadtxt(parts[:453], usecols=(0, 1, 2))
    faces = np.loadtxt(parts[453:], dtype=int)
    assert faces.shape == (948, 4) and np.all(faces[:, 0] == 3)
    faces = faces[:, 1:]
    np.testing.assert_array_equal(original.faces, faces)
    np.testing.assert_array_equal(original.vertices, xyz.astype(np.float32))
    kind_ext = kind.split("_")[0]
    path = tmp_path / ("bunny." + kind_ext)
    params = dict(dims=["element", "field"], labels={}, max_faces=948)
    lost = ["PLY vertex confidence", "PLY vertex intensity", "comments"]
    info = dict(missing_code=None, n_faces=948)
    if kind_ext == "stl":
        merge = kind == "stl"
        path.write_bytes(trimesh.exchange.stl.export_stl(original))
        points = original.triangles.reshape(-1, 3)
        if merge:
            _, first, inv = np.unique(points, axis=0, return_index=True, return_inverse=True)
            order = first.argsort()
            xyz = points[first[order]]
            faces = order.argsort()[inv].reshape(-1, 3)
        else:
            xyz, faces = points, np.arange(len(points)).reshape(-1, 3)
        info.update(format="binary", merge_vertices=merge, name="")
        params.update(merge_vertices=merge)
        lost.extend(["PLY vertex indexing", "facet normals", "source text beyond binary32 precision"])
    else:
        info.update(triangulated=True, polygons=0)
        params.update(triangulate=True)
        positions = [" ".join(row.split()[:3]) for row in parts[:453]]
        if kind == "obj":
            lines = ["o bunny", *("v "+s for s in positions), *("f "+" ".join(map(str, f+1)) for f in faces)]
            path.write_bytes(("\n".join(lines)+"\n").encode())
            info.update(format="obj", objects=["bunny"])
        elif kind == "off":
            lines = ["OFF", "453 948 0", *positions, *parts[453:]]
            path.write_bytes(("\n".join(lines)+"\n").encode())
            info.update(format="ascii", variant="OFF")
        else:
            assert kind == "ply"
            path.write_bytes(raw)
            info.update(format="ascii", elements=["vertex", "face"], face_property="vertex_indices")
    mesh = trimesh.load_mesh(BytesIO(path.read_bytes()), file_type=kind_ext, process=False, maintain_order=True)
    # The PLY declaration stores binary32 coordinates. Compare those and the original ASCII tokens separately.
    np.testing.assert_array_equal(mesh.triangles.astype(np.float32), original.triangles)
    np.testing.assert_array_equal(xyz[faces].astype(np.float32), original.triangles)
    info.update(n_vertices=len(xyz))
    data = [v+[None]*3 for v in xyz.tolist()] + [[None]*3+f for f in faces.tolist()]
    indices = [f"vertex{i}" for i in range(len(xyz))] + [f"face{i}" for i in range(948)]
    labels = dict(element=_labels(indices), field=_labels(FIELDS))
    expected = dict(data=data, dims=params["dims"], labels=labels, info=info, axis_info={})
    ref = dict(method="trimesh.load_mesh(process=False, maintain_order=True), numpy.loadtxt original PLY, "
                      "and stable indexing of binary corners", version=trimesh.__version__, numpy=np.__version__,
               triangle_count=948, max_abs_xyz_against_trimesh=float(np.max(abs(mesh.triangles-xyz[faces]))))
    provenance.update(dataset="Stanford 3D Scanning Repository, Stanford Bunny", credit="Stanford Computer Graphics Laboratory",
                      member=BUNNY_MEMBER, member_sha256=BUNNY_PLY, conversion=kind,
                      scope="Original PLY or a geometry projection. No physical unit assumed.")
    invalid = dict(limit=({"max_faces": 947}, "max_faces"), axes=({"dims": ["only"]}, "dims"))
    _measure(path, kind_ext.capitalize()+"Reader", kind, params, ref, expected, invalid, record_property,
             lost=lost, provenance=provenance)


@pytest.mark.parametrize("kind", ("nii", "nrrd"))
def test_nickel_radiographs(kind, tmp_path, record_property):
    tif = pytest.importorskip("tifffile")
    source, provenance = _observations("nickel_solidification.tif")
    all_frames = tif.imread(source)
    assert all_frames.dtype == np.uint16 and all_frames.shape == (11, 384, 512)
    crop = all_frames[:, 160:224, 208:304]
    provenance.update(dataset="scikit-image nickel solidification", original_shape=list(all_frames.shape),
                      projection="Rows 160:224, columns 208:304 of each frame. Frame index as third array "
                                 "axis, identity index affine only. No spatial depth or physical spacing assumed.")
    path = tmp_path / ("frames." + kind)
    params = dict(dims=AXES.copy(), labels={}, slice_start=0, slice_stop=11)
    info = dict(missing_code=None, byte_order="little", slice_start=0, slice_stop=11, affine=np.eye(4).tolist())
    ref = dict(tifffile=tif.__version__, numpy=np.__version__)
    if kind == "nii":
        name = "NiftiReader"
        nib = pytest.importorskip("nibabel")
        image = nib.Nifti1Image(crop.T.copy(), np.eye(4))
        image.header["descrip"] = "frame index only"
        nib.save(image, path)
        decoded = nib.load(path)
        values = decoded.get_fdata()
        hdr = decoded.header
        assert decoded.affine.tolist() == info["affine"]
        info.update(format="NIfTI-1", ndim=3, nx=96, ny=64, nz=11, datatype=512, datatype_name="uint16",
                    pixdim=hdr["pixdim"].tolist(), voxel_size=list(map(float, hdr.get_zooms())),
                    qform_code=int(hdr["qform_code"]), sform_code=int(hdr["sform_code"]), vox_offset=decoded.dataobj.offset,
                    scl_slope=1.0, scl_inter=0.0, scaled=True, intent_code=0, cal_min=0, cal_max=0,
                    description=hdr["descrip"].item().decode("ascii"))
        ref.update(method="nibabel.load().get_fdata and TIFF frame comparison", version=nib.__version__)
    else:
        name = "NrrdReader"
        nrrd = pytest.importorskip("nrrd")
        nrrd.write(str(path), crop.T.copy(), header={"encoding": "gzip", "kinds": ["domain", "domain", "time"]},
                   index_order="F")
        values, hdr = nrrd.read(str(path), index_order="F")
        info.update(format="NRRD", type=hdr["type"], datatype="uint16", dimension=3, sizes=[96, 64, 11],
                    space="", space_origin=[], space_directions=[], encoding="gzip", line_skip=0, byte_skip=0,
                    kinds=["domain", "domain", "time"])
        ref.update(method="nrrd.read(index_order=F) and TIFF frame comparison", version=nrrd.__version__)
    np.testing.assert_array_equal(values.T, crop)
    expected = dict(dims=AXES, info=info, axis_info={}, data=crop.reshape(11, -1).tolist(),
                    labels=dict(slice=_labels(range(11)), voxel=_labels(range(64*96))))
    invalid = dict(bounds=({"slice_stop": 12}, "slice range"), limit=({"max_cells": 256}, "max_cells"))
    _measure(path, name, "nickel", params, ref, expected, invalid, record_property, provenance=provenance,
             lost=["TIFF-specific metadata", "pixels outside crop"])


@pytest.mark.parametrize("name", ("H5Reader", "ZarrReader"))
def test_penguin_chunked_arrays(name, tmp_path, record_property):
    from field_observations import ID, observations

    _, frame, fields, _, details = observations("penguins")
    x = frame[fields].to_numpy(dtype=float)
    ids = frame[ID].tolist()
    units = [details["source"]["units"][k] for k in fields]
    assert x.shape == (344, 6) and int(np.isnan(x).sum()) == 35
    params = dict(dims=["sample", "feature"], labels={})
    lost = ["units", "nonnumeric columns during projection"]
    invalid = dict(wrong_axes=({"dims": ["only"]}, "dims"))
    if name == "H5Reader":
        h5 = pytest.importorskip("h5py")
        path = tmp_path / "penguin.h5"
        with h5.File(path, "w") as f:
            ds = f.create_dataset("data", data=x, chunks=(29, 2), compression="gzip")
            ds.attrs.update(dict(rows=ids, columns=fields, units=units))
            f.create_dataset("other", data=x[:, 0])
        with h5.File(path, "r") as f:
            actual = np.empty_like(x, order="C")
            f["data"].read_direct(actual)
            assert list(f["data"].attrs["units"]) == units and list(f["data"].attrs["rows"]) == ids
        params.update(dataset="data")
        labels = dict(sample=_labels(range(344)), feature=_labels(range(6)))
        info = dict(dataset="/data", missing_code=None)
        invalid["vector"] = ({"dataset": "other"}, "2D")
        ref = dict(method="h5py.Dataset.read_direct and Palmer CSV", version=h5.__version__)
        lost.extend(["rows", "columns"])
    else:
        zarr = pytest.importorskip("zarr", minversion="3")
        path = tmp_path / "penguin.zarr"
        group = zarr.open_group(str(path), mode="w")
        ds = group.create_array("data", data=x, chunks=(29, 2))
        ds.attrs.update(dict(rows=ids, columns=fields, units=units))
        group.create_array("other", data=x[:, 0])
        other = zarr.open_group(str(path), mode="r")["data"]
        actual = other.get_orthogonal_selection((slice(None), slice(None)))
        assert other.attrs["units"] == units and other.attrs["rows"] == ids and other.attrs["columns"] == fields
        params.update(array="data")
        info = dict(missing_code=None, array="data", format="Zarr")
        labels = dict(sample=_labels(ids), feature=_labels(fields))
        invalid["ambiguous"] = ({"array": None}, "choose one")
        ref = dict(method="zarr.open_group and orthogonal selection, Palmer CSV", version=zarr.__version__)
    np.testing.assert_array_equal(actual, x)
    expected = dict(dims=params["dims"], labels=labels, axis_info={}, info=info, data=np.where(np.isnan(x), None, x).tolist())
    provenance = dict(details["source"], key=details["key"], fields=fields, original_order=ids, chunks=[29, 2])
    _measure(path, name, "penguins", params, ref, expected, invalid, record_property, lost=lost, provenance=provenance)
