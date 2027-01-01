"""Connected readbacks for docs/protocol/form-info.md and operator-library.md."""

from hashlib import sha256
import json
import os
from pathlib import Path
import sys

import pytest

from operonsi.capsules import interpreter, validation
from operonsi.libraries.package import file_sha256
from runtime_assets import install
from scripts import build_tabular_roundtrip_library as writer
from scripts import independent_library as issued
from scripts.verify_operator_assets import operators
from test_tabular_chains import _call, _load
from test_tabular_roundtrip import readback


@pytest.mark.skipif(not os.getenv("OPERONSI_TEST_VARIANCE_COMPARISON_PUBLIC"), reason="Needs previous public wheels")
def test_tabular_roundtrip_upstream_and_downstream(tmp_path):
    pd = pytest.importorskip("pandas")
    archive = Path(os.environ["OPERONSI_TEST_VARIANCE_COMPARISON_PUBLIC"])
    data = tmp_path / "assets"
    data.mkdir()
    runtime = install(data)
    producers = {}
    for name in (issued.ITEMS, issued.RATINGS):
        wheel = archive / name
        issued.check_package(wheel)
        producers.update(_load(wheel, tmp_path, data))
    assert len(producers) == 3
    package = writer.build(tmp_path / "release")
    (key, (write, env, saved, _)), = _load(package, tmp_path, data)
    assert key == writer.KEY
    generated, rows = {}, []
    for row in saved:
        request = row["input"]
        origin = request["origin"]
        if "identity" not in origin:
            continue
        ref = origin["identity"]
        ident = ref["library_id"], ref["library_version"], ref["operator_id"]
        pair, upstream_env, samples, pin = producers[ident]
        assert origin["validation_sha256"] == pin
        index = origin["case_index"]
        if (ident, index) not in generated:
            case = samples[index]
            result = _call(pair, upstream_env, case["input"]["form"], case["parameters"])
            assert result["summary"] == case["input"]["observed_summary"]
            generated[ident, index] = result["form"]
        form = generated[ident, index]
        assert validation.canonical(form) == validation.canonical(request["form"])
        output = _call(write, env, form, row["parameters"])
        assert output == row["observed"]
        observed = readback(pd, tmp_path / request["case"], output, form, row["parameters"])
        assert observed == request["readback"]
        rows.append(dict(producer=ref, index=index, case=request["case"], params=row["parameters"],
                         form_sha256=sha256(validation.canonical(form)).hexdigest(), file=observed))
    assert len(generated) == 12 and len(rows) == 96
    assert all(sum(k == name for k, _ in generated) == 4 for name in producers)

    seed, = archive.glob("*-operonsi-seed-2.7.1-*.whl")
    assert file_sha256(seed) == "8245e9579e3dfd7dea82d60c3f3f970f778c85a572c04a59219531c8f29dcd62"
    meta, files = next((m, f) for m, f in operators(seed) if m["operator_id"] == "operonsi-seed.read_table")
    reader = meta, files["operator.py"].decode()
    reading = interpreter._prepare(tmp_path / "reader", meta, data)
    assert tuple(interpreter._verify_environment(reading, *reader, 30)) == (3, 12, 16)

    def parse(text, fmt):
        opts = dict(format=fmt+"_header", info_columns="sample_id")
        out = interpreter._run(reading, reader, {"text": text}, opts)
        interpreter._validate_values(out, meta["outputs"])
        return out["form"]

    upstream = 'sample_id,x,y\r\n001,1.25,\r\n"甲,乙",,3\r\nNaN,,\r\n04,0.0125,0.05\r\n'
    resolved = parse(upstream, "csv")
    assert resolved["info"]["sample_id"] == ["001", "甲,乙", "NaN", "04"]
    assert resolved["data"] == [[1.25, None], [None, 3], [None, None], [0.0125, 0.05]]
    roundtrips = {}
    for fmt in ("csv", "tsv"):
        opts = dict(format=fmt, row_key="sample_id", missing="empty")
        output = _call(write, env, resolved, opts)
        observed = readback(pd, tmp_path / ("roundtrip."+fmt), output, resolved, opts)
        assert parse(output["text"], fmt) == resolved
        defaults = _call(write, env, resolved, dict(format=fmt, row_key="sample_id"))
        assert defaults["summary"]["missing_token"] == "nan"
        with pytest.raises(ValueError, match="finite numeric data"):
            parse(defaults["text"], fmt)
        roundtrips[fmt] = dict(original=resolved, params=opts, file=observed, default_rejected=True)
    if destination := os.getenv("OPERONSI_TABULAR_ROUNDTRIP_CHAINS"):
        report = dict(platform=sys.platform, wheel=file_sha256(package), runtime=runtime["sha256"],
                      computations=len(generated), files=rows, seed=file_sha256(seed), roundtrips=roundtrips,
                      capsule_run=False)
        with Path(destination).open("xb") as stream:
            stream.write(validation.canonical(report))
