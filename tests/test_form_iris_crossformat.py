"""Reader and Form units only, excluding capsule execution under docs/protocol/capsule-run.md."""

from collections import Counter
from decimal import Decimal
from hashlib import sha256
import inspect
import json
from pathlib import Path
from statistics import mean, pstdev

import numpy as np
import pytest

from src.core.forms import Form
from src.reader import pick_reader, read_source
from src.task.step.steps.describe import DescribeStep


ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "tests/fixtures/observations/bezdekIris.data"
FIELDS = ("sepal_length", "sepal_width", "petal_length", "petal_width")


def _source(cls):
    path = Path(inspect.getfile(cls)).resolve()
    return dict(path=path.relative_to(ROOT).as_posix(), sha256=sha256(path.read_bytes()).hexdigest())


def _describe(form):
    form.validate()
    form.data.flags.writeable = False
    step = DescribeStep()
    step.run(None, [form])
    output = step.export(None)
    assert output["shape"] == list(form.data.shape) and output["dims"] == form.dims
    assert output["labels"] == form.labels and output["axis_info"] == form.axis_info
    assert output["info"]["species"] == form.info["species"]
    return output["global"]


def _reference(values):
    return dict(n_valid=len(values), n_missing=0, min=float(min(values)), max=float(max(values)),
                mean=float(mean(values)), std=float(pstdev(values)))


def _summaries(form, members):
    summaries = {"all": _describe(form)}
    for name, positions in members.items():
        subset = form.subset_axis("sample", positions)
        assert subset.labels["sample"] == {str(pos): i for i, pos in enumerate(positions)}
        assert subset.info["species"] == [name] * len(positions)
        for j, field in enumerate(FIELDS):
            summaries[name + "/" + field] = _describe(subset.subset_axis("feature", [j]))
    return summaries


def test_tsv_reader_registration():
    from operonsi.packages import bundled_entries
    from operonsi.registry import scan_sources, stamp_environments

    entries, errors = scan_sources(sources={"src/reader/readers/tsv_reader.py"})
    assert not errors
    stamp_environments(entries)
    (compiled, _, _), = entries
    installed, = (d for _, d in bundled_entries("reader") if d["id"] == "TsvReader")
    assert installed == compiled
    index = json.loads((ROOT / "library/seed/reader_index.json").read_bytes())
    entry, = (item for item in index if item["id"] == "TsvReader")
    assert entry["version"] == installed["version"] == "1.0.1"


@pytest.mark.parametrize("unit,dtype", [("cm", np.float64), ("mm", np.float32)])
def test_form_iris_crossformat(tmp_path, request, unit, dtype):
    raw = DATA.read_bytes()
    spec = json.loads(DATA.with_name("expected.json").read_bytes())["iris"]
    assert sha256(raw).hexdigest() == spec["sha256"]
    assert sha256(raw + b"\n").hexdigest() == spec["member_sha256"]
    assert spec["fields"] == [*FIELDS, "species"] and spec["units"] == "cm"
    rows = [line.split(",") for line in raw.decode("ascii").splitlines()]
    species = [row[-1] for row in rows]
    assert Counter(species) == dict.fromkeys(spec["groups"], 50) and len(rows) == 150
    # Integer millimetres test lossless compaction on the same observations.
    scale = 10 if unit == "mm" else 1
    values = [[Decimal(cell) * scale for cell in row[:-1]] for row in rows]
    exact = np.asarray(values, dtype=np.float64)
    members = {name: [i for i, label in enumerate(species) if label == name] for name in spec["groups"]}
    expected = {"all": _reference([x for row in values for x in row])}
    for name, positions in members.items():
        for j, field in enumerate(FIELDS):
            expected[name + "/" + field] = _reference([values[i][j] for i in positions])

    proof = dict(scope="reader_form_describe", capsule_execution=False, acceptance=False,
                 source=DATA.name, source_sha256=spec["sha256"], doi=spec["doi"], unit=unit,
                 form=_source(Form), operator=DescribeStep.definition["id"], version=DescribeStep.definition["version"],
                 implementation=_source(DescribeStep), expected_dtype=dtype.__name__, expected=expected,
                 summary_tolerance_ulp=4, formats={}, passed=False)
    try:
        for extension, delimiter, reader_id in (("csv", ",", "CsvReader"), ("tsv", "\t", "TsvReader")):
            path = tmp_path / ("iris." + extension)
            lines = [delimiter.join(spec["fields"])]
            lines.extend(delimiter.join([*map(str, row), name]) for row, name in zip(values, species, strict=True))
            path.write_bytes(("\n".join(lines) + "\n").encode("ascii"))
            reader = pick_reader(path)
            assert type(reader).__name__ == reader_id
            form = read_source(path, ["sample", "feature"], {}, info_columns={"species": "species"})
            assert isinstance(form, Form) and form.dims == ["sample", "feature"] and form.data.shape == (150, 4)
            assert form.labels == {"sample": {str(i): i for i in range(150)},
                                   "feature": {field: j for j, field in enumerate(FIELDS)}}
            assert form.axis_info == {"sample": ["species"]} and form.info["species"] == species
            assert np.isnan(form.info["missing_code"])
            actual = _summaries(form, members)
            implementation = reader.implementation()
            proof["formats"][extension] = dict(
                reader=reader_id, version=implementation.version, implementation=_source(type(implementation)),
                input_sha256=sha256(path.read_bytes()).hexdigest(), dims=form.dims, labels=form.labels,
                shape=list(form.data.shape), dtype=str(form.data.dtype), species=form.info["species"],
                unequal_cells=int(np.count_nonzero(form.data != exact)),
                max_absolute_error=float(np.max(np.abs(form.data - exact))), actual=actual)
            np.testing.assert_array_equal(form.data, exact)
            assert form.data.dtype == dtype
            for key, target in expected.items():
                assert actual[key].keys() == target.keys()
                for metric, value in target.items():
                    limit = 4 * float(np.spacing(dtype(value))) if metric in ("mean", "std") else 0
                    assert abs(actual[key][metric] - value) <= limit, (key, metric)
        assert proof["formats"]["csv"]["actual"] == proof["formats"]["tsv"]["actual"]
        proof["passed"] = True
    finally:
        request.node.user_properties.append(("iris_form", json.dumps(proof, allow_nan=False, sort_keys=True)))
