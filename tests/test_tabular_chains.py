"""Exercise connected operators as required by docs/protocol/form-info.md."""

from hashlib import sha256
import json
import os
from pathlib import Path
import sys

import pytest

from operonsi.capsules import interpreter, validation
from operonsi.libraries.package import file_sha256
from runtime_assets import install
from scripts import build_tabular_library as writer
from scripts import independent_library as issued
from scripts.verify_operator_assets import operators
from test_tabular_library import readback


def _load(wheel, tmp_path, data):
    for meta, files in operators(wheel):
        key = meta["library_id"], meta["library_version"], meta["operator_id"]
        pair = meta, files["operator.py"].decode()
        validation.check_files(key, pair, files)
        path = tmp_path / key[2]
        env = interpreter._prepare(path, meta, data)
        assert tuple(interpreter._verify_environment(env, *pair, 30)) == (3, 12, 16)
        record = files["validation.json"]
        yield key, (pair, env, json.loads(record)["cases"], sha256(record).hexdigest())


def _call(pair, env, form, params):
    inputs = dict(form=form)
    before = validation.canonical([inputs, params])
    interpreter._validate_values(inputs, pair[0]["inputs"])
    result = interpreter._run(env, pair, inputs, params)
    interpreter._validate_values(result, pair[0]["outputs"])
    assert before == validation.canonical([inputs, params])
    return result


@pytest.mark.skipif(not os.getenv("OPERONSI_TEST_ITEMS_PUBLIC"), reason="Needs the published upstream libraries")
def test_published_statistics_to_files(tmp_path):
    pd = pytest.importorskip("pandas")
    archive = Path(os.environ["OPERONSI_TEST_ITEMS_PUBLIC"])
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
    assert len(generated) == 12 and len(rows) == 48
    assert all(sum(k == name for k, _ in generated) == 4 for name in producers)
    if destination := os.getenv("OPERONSI_TABULAR_CHAINS"):
        report = dict(platform=sys.platform, wheel=file_sha256(package), runtime=runtime["sha256"],
                      computations=len(generated), files=rows, capsule_run=False)
        with Path(destination).open("xb") as stream:
            stream.write(validation.canonical(report))
