"""Alignment checks on separately supplied wheels and assets under docs/protocol/operator.md."""

from copy import deepcopy
from hashlib import sha256
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

import pytest

from operonsi.capsules import interpreter, python_runtime
from operonsi.capsules.validation import canonical
from operonsi.libraries.package import wheel_filename
from runtime_assets import install
from test_codex_portable_peer_live import _release_sums
from test_delivered_operator_inventory import _contents, _delivered
import test_statistics_observation_evidence as observations
import test_twosample_evidence as two


@pytest.fixture(scope="module")
def alignment_wheels(tmp_path_factory):
    if not os.environ.get("OPERONSI_TEST_SUMS_SHA256"):
        pytest.skip("Requires pinned statistics and two-sample wheels")
    root = tmp_path_factory.mktemp("alignment")
    folder = Path(os.environ["OPERONSI_TEST_LIBRARY_DIR"])
    digest = sha256((folder / "SHA256SUMS.txt").read_bytes()).hexdigest()
    assert digest == os.environ["OPERONSI_TEST_SUMS_SHA256"]
    pins = _release_sums(folder)
    packages = {}
    for identity in (("operonsi-statistics", "1.5.0"), ("operonsi-twosample", "1.0.0")):
        name = wheel_filename(*identity)
        content = (folder / name).read_bytes()
        assert sha256(content).hexdigest() == pins[name]
        path = root / name
        with path.open("xb") as stream:
            stream.write(content)
        packages[name] = _contents(path)
    rows = _delivered(root / name for name in packages)
    data = root / "data"
    data.mkdir()
    asset = install(data)
    return packages, rows, digest, data, asset["sha256"]


def _check(name, run, table, params):
    result = run(table)
    if name in two.REFERENCES:
        check = two.verify(name, "asymmetric", {"form": table}, params, result)
        expected, actual, ref = check["expected"], check["observed"], check["reference"]
    else:
        ref, _, groups, sizes, expected = observations.reference(name, table, params)
        actual = observations.check_outputs(name, params, result, groups, sizes)
    err = observations.compare(expected, actual)
    deviations = []
    for i, (pair, measured) in enumerate(zip(expected, actual, strict=True)):
        for j, (x, y) in enumerate(zip(pair, measured, strict=True)):
            deviations.append(dict(row=i, column=j, expected=x, observed=y, absolute=abs(x-y),
                                   relative=abs(x-y)/abs(x) if x else None))
    return dict(form=table, output=result, reference=ref, errors=deviations, maximum=err)


def _reverse(table):
    other = deepcopy(table)
    other["data"].reverse()
    for k in table["axis_info"]["sample"]:
        other["info"][k].reverse()
    return other


def _invalid(table, params):
    missing = deepcopy(table)
    missing["data"][1][0] = None
    yield "missing_value", missing, "complete finite"
    duplicate = deepcopy(table)
    ids = duplicate["info"][params["sample_key"]]
    ids[1] = ids[0]
    yield "duplicate_id", duplicate, "Duplicate observation"
    short = deepcopy(table)
    short["info"][params.get("group_key", params["sample_key"])].pop()
    yield "misaligned_annotation", short, "annotation"
    if "group_key" in params:
        blank = deepcopy(table)
        blank["info"][params["group_key"]][0] = " "
        yield "missing_group", blank, "distinct sample"
    if "pair_key" in params:
        unpaired = deepcopy(table)
        unpaired["info"][params["pair_key"]][0] = "outside"
        yield "unpaired_block", unpaired, "Every block"


@pytest.mark.parametrize("name", sorted(set(observations.METHODS) | set(two.REFERENCES)))
def test_packaged_group_alignment(name, alignment_wheels, record_property):
    packages, rows, manifest, data, runtime = alignment_wheels
    if name in two.REFERENCES:
        key = "operonsi-twosample", "1.0.0", "twosample."+name
        inputs, params = two.fixture(name, "asymmetric")
        table = inputs["form"]
    else:
        key = "operonsi-statistics", "1.5.0", "statistics."+name
        params = next(observations.settings(name))
        if "alternative" in params:
            params["alternative"] = "less"
        table = observations.fixture(name, seed=473, count=18)
    row = rows[key]
    files = packages[row["wheel"]]
    meta = json.loads(files[name+"/operator.json"])
    source = files[name+"/operator.py"].decode("utf8")
    declaration = meta["python_runtime"]
    assert meta["environment"] == [declaration["asset"]]
    assert len(meta["assets"]) == 1 and meta["assets"][0]["selector"]["sha256"] == runtime
    with TemporaryDirectory() as temp:
        directory = Path(temp) / "cache"
        env = interpreter._prepare(directory, meta, data)
        version = interpreter._verify_environment(env, meta, source, 30)
        assert declaration["version"] == ".".join(map(str, version)) == "3.12.16"
        assert not python_runtime.executable(directory).samefile(sys.executable)

        def run(form):
            before = deepcopy((form, params))
            try:
                return interpreter._run(env, (meta, source), {"form": form}, params)
            finally:
                assert (form, params) == before

        original = _check(name, run, table, params)
        reversed_rows = _check(name, run, _reverse(table), params)
        assert original["output"] == reversed_rows["output"]
        rejected = {}
        for issue, malformed, reason in _invalid(table, params):
            with pytest.raises(ValueError, match=reason) as exc:
                run(malformed)
            rejected[issue] = dict(input=malformed, expected=reason, observed=str(exc.value).splitlines()[-1])
    assert not directory.exists()
    proof = dict(identity=key, manifest=manifest, wheel=row["wheel"], wheel_sha256=row["wheel_sha256"],
                 files=row["files"], parameters=params, runtime=runtime, declaration=declaration,
                 test_sha256=sha256(Path(__file__).read_bytes()).hexdigest(), baseline=original,
                 reversed=reversed_rows, rejected=rejected, acceptance=False,
                 absolute_limit=observations.ABS_TOL, probability_relative_limit=observations.REL_TOL,
                 scope="Packaged quantitative observations, row alignment and rejection. Synthetic inputs only.")
    record_property("packaged_alignment", canonical(proof).decode())
