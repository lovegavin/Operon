"""Prepare a local observational test fixture for the capsule inputs (docs/protocol/capsule.md)."""

import argparse
import csv
from hashlib import sha256
from io import BytesIO, StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory

import h5py
import numpy as np
from scipy.sparse import csc_matrix


SECTION = "151673"
MATRIX = "151673_raw_feature_bc_matrix.h5"
POSITIONS = "tissue_positions_list.txt"
ANNOTATION = "151673_layer_guesses.csv"
COMMIT = "044446d6bd8fc154aa74f7be62ec67effb1ec376"
UPSTREAM = f"https://raw.githubusercontent.com/LieberInstitute/HumanPilot/{COMMIT}/"
SOURCES = {
    MATRIX: f"https://spatial-dlpfc.s3.us-east-2.amazonaws.com/h5/{MATRIX}",
    POSITIONS: UPSTREAM + f"10X/{SECTION}/{POSITIONS}",
    ANNOTATION: UPSTREAM + "Analysis/Layer_Guesses/First_Round/"
                "spatialLIBD_layerGuesses_2019-12-19%2017_14_24_151673.csv",
}
DIGESTS = {
    MATRIX: "cd33ca0792e2d2430864ba01a8fd5516ccea195cff068c602a8f89821e42f610",
    POSITIONS: "c1ce0eafc855982bb2a9773f147ce6c5aef68dfd06600caa8a7e7a0e6f7cc5e8",
    ANNOTATION: "146bd2d25e1464874db666f37ddcc1f57c33fb1290f3a3374c7124cafe3c3016",
}
HEAD = ["spot", "row", "col", "x", "y", "total"]
TOP = 32
MAX_INPUT_BYTES = 1 << 20


def _checked(source, name):
    data = (source / name).read_bytes()
    if sha256(data).hexdigest() != DIGESTS[name]:
        raise ValueError(f"Unexpected SHA-256 for {name}")
    return data


def _rows(data):
    return csv.reader(StringIO(data.decode("utf-8"), newline=""), strict=True)


def _coordinates(data):
    positions = {}
    array, pixels = set(), set()
    for spot, in_tissue, row, col, py, px in _rows(data):
        if not spot or spot in positions or in_tissue not in ("0", "1"):
            raise ValueError("Invalid tissue flag or duplicate spot")
        row, col, x, y = map(int, (row, col, px, py))
        if min(row, col, x, y) < 0 or (row, col) in array or (x, y) in pixels:
            raise ValueError("Negative or duplicate position")
        array.add((row, col))
        pixels.add((x, y))
        positions[spot] = (row, col, x, y) if in_tissue == "1" else None
    return positions


def _read_matrix(data):
    with h5py.File(BytesIO(data), "r") as f:
        if list(f.attrs["library_ids"]) != [SECTION.encode()]:
            raise ValueError("Wrong section ID")
        matrix = f["matrix"]
        ids = matrix["features/id"].asstr()[:].tolist()
        barcodes = matrix["barcodes"].asstr()[:].tolist()
        shape, values, indices, pointers = (matrix[key][:] for key in ("shape", "data", "indices", "indptr"))
    if (not all(ids) or not all(barcodes) or len(set(ids)) != len(ids) or set(ids) & set(HEAD)
            or len(set(barcodes)) != len(barcodes)):
        raise ValueError("Invalid or duplicate feature/spot ID")
    if (not all(v.ndim == 1 and v.dtype.kind in "iu" for v in (shape, values, indices, pointers))
            or tuple(shape) != (len(ids), len(barcodes)) or len(ids) < TOP
            or len(pointers) != len(barcodes) + 1 or pointers[0] != 0
            or pointers[-1] != len(values) or len(values) != len(indices)
            or np.any(pointers[1:] < pointers[:-1]) or np.any(values < 0)
            or np.any(indices < 0) or np.any(indices >= len(ids))):
        raise ValueError("Invalid CSC count matrix")
    counts = csc_matrix((values, indices, pointers), shape=tuple(shape))
    if not counts.has_canonical_format:
        raise ValueError("CSC row indices must be sorted and unique per spot")
    return counts, ids, barcodes


def _top_rows(counts, ids, totals):
    # Bound dense temporary storage; include the implicit zeros in each population.
    variances = np.empty(len(ids), dtype=np.float64)
    for first in range(0, len(ids), 256):
        block = counts[first:first + 256].toarray().astype(np.float64)
        block *= 10000
        block /= totals
        np.log1p(block, out=block)
        variances[first:first + len(block)] = block.var(axis=1, ddof=0)
    return sorted(range(len(ids)), key=lambda i: (-variances[i], ids[i]))[:TOP]


def build_counts(matrix_bytes, position_bytes):
    counts, ids, barcodes = _read_matrix(matrix_bytes)
    locations = _coordinates(position_bytes)
    if set(barcodes) != locations.keys():
        raise ValueError("Position and matrix barcode sets differ")
    columns = {spot: i for i, spot in enumerate(barcodes)}
    spots = sorted(key for key, value in locations.items() if value is not None)
    if not spots:
        raise ValueError("No tissue spots")
    tissue = counts[:, [columns[spot] for spot in spots]].tocsr()
    totals = tissue.sum(axis=0, dtype=np.int64).A1
    if np.any(totals <= 0):
        raise ValueError("Nonpositive total for tissue spot")
    selected = _top_rows(tissue, ids, totals)
    stream = StringIO(newline="")
    writer = csv.writer(stream, lineterminator="\n")
    writer.writerow(HEAD + [ids[i] for i in selected])
    # Selection uses log-normalized variances, but the fixture contains raw integers.
    for spot, total, row in zip(spots, totals, tissue[selected].toarray().T, strict=True):
        writer.writerow((spot, *locations[spot], total, *row))
    stats = {"matrix_features": len(ids), "matrix_spots": len(barcodes), "in_tissue": len(spots),
             "outside_tissue": len(barcodes) - len(spots), "exported_features": len(selected)}
    return stream.getvalue(), spots, stats


def build_reference(annotation_bytes, spots):
    rows = _rows(annotation_bytes)
    if next(rows, []) != ["sample_name", "spot_name", "layer"]:
        raise ValueError("Unexpected annotation header")
    labels = {}
    allowed = set(spots)
    for section, spot, label in rows:
        if section != SECTION or spot not in allowed or spot in labels or not label.strip():
            raise ValueError("Wrong section, unknown/duplicate spot or empty annotation")
        labels[spot] = label
    stream = StringIO(newline="")
    writer = csv.writer(stream, lineterminator="\n")
    writer.writerow(("spot", "label"))
    writer.writerows((spot, labels.get(spot, "")) for spot in spots)
    return stream.getvalue(), len(labels)


def prepare(source: Path, out: Path):
    if source.resolve() == out.resolve():
        raise ValueError("Keep inputs separate from source provenance")
    counts, spots, stats = build_counts(_checked(source, MATRIX), _checked(source, POSITIONS))
    # The annotation file is first opened after counts and their feature order are frozen.
    reference, n_labels = build_reference(_checked(source, ANNOTATION), spots)
    inputs = {"counts": counts, "reference": reference}
    encoded = json.dumps(inputs, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    if len(encoded) > MAX_INPUT_BYTES:
        raise ValueError("Combined inputs JSON exceeds 1 MiB")
    files = {f"{name}.csv": text.encode("utf-8") for name, text in inputs.items()}
    record = {
        "section": SECTION, "study_doi": "10.1038/s41593-020-00787-0",
        "upstream_commit": COMMIT,
        "repository_license": "Artistic-2.0", "s3_data_redistribution_license_confirmed": False,
        "sources": {key: {"url": url, "sha256": DIGESTS[key]} for key, url in SOURCES.items()},
        **stats, "annotated": n_labels, "unannotated": len(spots) - n_labels,
        "selection": "All in-tissue spots sorted by barcode; population variance of "
                     "log1p(10000*count/full_spot_total) descending, feature ID ascending on ties.",
        "counts": "Raw integers; x=pixel column, y=pixel row. No reference labels used.",
        "reference": "Same-section author annotations informed by expression, not independent ground truth. "
                     "Empty label means unannotated.",
        "inputs_json_bytes": len(encoded), "inputs_json_sha256": sha256(encoded).hexdigest(),
        "outputs": {name: {"bytes": len(data), "sha256": sha256(data).hexdigest()}
                    for name, data in files.items()},
    }
    files["provenance.json"] = (json.dumps(record, indent=2, sort_keys=True) + "\n").encode("utf-8")
    out.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=out) as directory:
        for name, data in files.items():
            (Path(directory) / name).write_bytes(data)
        for name in files:
            (Path(directory) / name).replace(out / name)
    return record


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(prepare(args.source, args.out), sort_keys=True))
