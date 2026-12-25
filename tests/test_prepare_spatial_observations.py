"""Check compact observational inputs (docs/protocol/capsule.md) using only synthetic data."""

import csv
from hashlib import sha256
from io import BytesIO, StringIO
import json
from math import log1p
from statistics import pvariance

import pytest

h5py = pytest.importorskip("h5py")
np = pytest.importorskip("numpy")
pytest.importorskip("scipy")

from scripts import prepare_spatial_observations as prep


SPOTS = ["d", "a", "outside", "c"]
# 32 identical rows compete for the last 30 seats; an off-tissue outlier must not contribute.
FEATURES = {f"f{i:02d}": [1, 2, 0, 3] for i in reversed(range(32))}
FEATURES.update(f34=[9, 0, 0, 2], f33=[0, 7, 0, 4], f32=[0, 0, 1000, 0])
POSITIONS = b"c,1,3,4,300,400\noutside,0,0,0,0,0\nd,1,5,6,500,600\na,1,1,2,100,200\n"
HEADER = b"sample_name,spot_name,layer\n"
LABELS = HEADER + b"151673,d,Layer 3\n151673,a,WM\n"


def matrix(order=SPOTS, *, invalid=None):
    stream = BytesIO()
    with h5py.File(stream, "w") as f:
        f.attrs["library_ids"] = np.array([b"151673"])
        group = f.create_group("matrix")
        group.create_dataset("features/id", data=np.array(list(FEATURES), dtype="S"))
        group["barcodes"] = np.array(order, dtype="S")
        group["shape"] = [len(FEATURES), len(order)]
        indices, data, pointers = [], [], [0]
        for spot in order:
            for i, row in enumerate(FEATURES.values()):
                value = row[SPOTS.index(spot)]
                if value and not (invalid == "zero" and spot == "a"):
                    indices.append(i)
                    data.append(value)
            pointers.append(len(data))
        if invalid == "duplicate":
            indices[1] = indices[0]
        if invalid == "negative":
            data[0] = -1
        if invalid == "pointer":
            pointers[-1] -= 1
        group["indices"], group["data"], group["indptr"] = indices, data, pointers
    return stream.getvalue()


def test_raw_integer_counts_use_full_totals_and_tissue_population_variance():
    counts, spots, stats = prep.build_counts(matrix(), POSITIONS)
    assert spots == ["a", "c", "d"]
    assert stats == dict(matrix_features=35, matrix_spots=4, in_tissue=3, outside_tissue=1,
                         exported_features=32)
    parsed = list(csv.reader(StringIO(counts)))
    assert [row[:5] for row in parsed] == [
        ["spot", "row", "col", "x", "y"],
        ["a", "1", "2", "200", "100"],
        ["c", "3", "4", "400", "300"],
        ["d", "5", "6", "600", "500"],
    ]
    columns = [SPOTS.index(spot) for spot in spots]
    totals = {i: sum(row[i] for row in FEATURES.values()) for i in columns}
    scores = {key: pvariance(log1p(10000 * row[i] / totals[i]) for i in columns)
              for key, row in FEATURES.items()}
    selected = sorted(scores, key=lambda key: (-scores[key], key))[:32]
    assert set(FEATURES) - set(selected) == {"f30", "f31", "f32"}
    assert parsed[0][5:] == ["total", *selected]
    for row, i in zip(parsed[1:], columns, strict=True):
        assert list(map(int, row[5:])) == [totals[i], *(FEATURES[key][i] for key in selected)]
    reversed_positions = b"\n".join(reversed(POSITIONS.splitlines()))
    assert prep.build_counts(matrix(sorted(SPOTS)), reversed_positions)[0] == counts


@pytest.fixture
def source(tmp_path, monkeypatch):
    path = tmp_path / "originals"
    path.mkdir()
    for name, data in [(prep.MATRIX, matrix()), (prep.POSITIONS, POSITIONS), (prep.ANNOTATION, LABELS)]:
        (path / name).write_bytes(data)
        monkeypatch.setitem(prep.DIGESTS, name, sha256(data).hexdigest())
    return path


def test_counts_frozen_before_annotations_and_labels_never_filter_spots(source, tmp_path, monkeypatch):
    out = tmp_path / "inputs"
    order = []
    original_counts, original_check = prep.build_counts, prep._checked

    def observe_counts(*args):
        result = original_counts(*args)
        order.append("counted")
        return result

    def observe_read(folder, name):
        order.append(name)
        return original_check(folder, name)

    monkeypatch.setattr(prep, "build_counts", observe_counts)
    monkeypatch.setattr(prep, "_checked", observe_read)
    prep.prepare(source, out)
    assert order == [prep.MATRIX, prep.POSITIONS, "counted", prep.ANNOTATION]
    counts = (out / "counts.csv").read_bytes()
    assert (out / "reference.csv").read_bytes() == b"spot,label\na,WM\nc,\nd,Layer 3\n"
    new_labels = HEADER + b"151673,c,Layer 1\n"
    (source / prep.ANNOTATION).write_bytes(new_labels)
    monkeypatch.setitem(prep.DIGESTS, prep.ANNOTATION, sha256(new_labels).hexdigest())
    record = prep.prepare(source, out)
    assert (out / "counts.csv").read_bytes() == counts
    assert (out / "reference.csv").read_bytes() == b"spot,label\na,\nc,Layer 1\nd,\n"
    assert record["annotated"] == 1 and record["unannotated"] == 2
    assert json.loads((out / "provenance.json").read_bytes()) == record
    inputs = {}
    for name, info in record["outputs"].items():
        data = (out / name).read_bytes()
        assert not data.startswith(b"\xef\xbb\xbf") and b"\r" not in data
        assert info == {"sha256": sha256(data).hexdigest(), "bytes": len(data)}
        inputs[name.removesuffix(".csv")] = data.decode("utf-8")
    encoded = json.dumps(inputs, sort_keys=True, separators=(",", ":")).encode("utf-8")
    assert len(encoded) == record["inputs_json_bytes"] < 1 << 20
    assert sha256(encoded).hexdigest() == record["inputs_json_sha256"]


@pytest.mark.parametrize("invalid", ["negative", "duplicate", "pointer", "zero"])
def test_corrupt_matrix_or_zero_tissue_total_rejected(invalid):
    with pytest.raises(ValueError, match="CSC|Nonpositive total"):
        prep.build_counts(matrix(invalid=invalid), POSITIONS)


@pytest.mark.parametrize("positions", [
    POSITIONS.replace(b"d,1,", b"a,1,"),
    POSITIONS.replace(b"d,1,", b"x,1,"),
    POSITIONS.replace(b"d,1,", b"d,2,"),
    POSITIONS.replace(b"5,6,", b"3,4,"),
])
def test_invalid_positions_rejected(positions):
    with pytest.raises(ValueError, match="barcode sets|tissue flag|duplicate position"):
        prep.build_counts(matrix(), positions)


@pytest.mark.parametrize("annotation", [
    LABELS + b"151673,d,WM\n", LABELS + b"151673,outside,WM\n",
    HEADER + b"000000,c,WM\n", HEADER + b"151673,c,\n", b"spot,label\n",
])
def test_invalid_annotations_rejected(annotation):
    with pytest.raises(ValueError):
        prep.build_reference(annotation, ["a", "c", "d"])


def test_checks_fail_before_any_output_is_written(source, tmp_path, monkeypatch):
    out = tmp_path / "inputs"
    with pytest.raises(ValueError, match="separate"):
        prep.prepare(source, source)
    monkeypatch.setattr(prep, "MAX_INPUT_BYTES", 64)
    with pytest.raises(ValueError, match="1 MiB"):
        prep.prepare(source, out)
    (source / prep.ANNOTATION).write_bytes(HEADER)
    with pytest.raises(ValueError, match="SHA-256"):
        prep.prepare(source, out)
    assert not out.exists()
