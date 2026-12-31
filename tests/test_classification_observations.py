"""Public numerical fixtures for the frozen score graph, docs/protocol/operator.md."""

import csv
from hashlib import sha256
from io import StringIO
import json
import os
from pathlib import Path
import sys

import pytest

from operonsi.capsules import validation
from operonsi.libraries import install_library
from runtime_assets import install
from test_classification_evidence import ATOL, library, proc_reference
from test_classification_graph import graph, verify_run
from test_official_form_formats import official, workspace
from test_partition_graph import save
from test_public_case_matrix import _hash, _write


OBS = Path(__file__).parent / "fixtures" / "observations"


def _rows(dataset):
    item = json.loads((OBS / "expected.json").read_bytes())[dataset]
    original = (OBS / item["file"]).read_bytes()
    assert sha256(original).hexdigest() == item["sha256"]
    data = list(csv.DictReader(StringIO(original.decode("ascii")), fieldnames=item["fields"]))
    if dataset == "iris":
        y = [int(r["species"] == "Iris-virginica") for r in data]
        a = [float(r["petal_length"])/8 for r in data]
        b = [float(r["petal_width"])/4 for r in data]
        assert (len(y), sum(y)) == (150, 50)
        rule = "species == Iris-virginica, petal_length / 8, petal_width / 4"
    else:
        assert dataset == "abalone"
        y = [int(int(r["rings"]) >= 10) for r in data]
        a = [float(r["length"]) for r in data]
        b = [float(r["diameter"]) for r in data]
        assert (len(y), sum(y)) == (4177, 2081)
        rule = "rings >= 10, length, diameter"
    ids = [f"{dataset}-{i:04d}" for i in range(1, len(y)+1)]
    note = dict(file=item["file"], doi=item["doi"], sha256=item["sha256"], truth_a_b=rule,
                identifiers="Dataset and one-based row number, second input reversed.",
                scope="Numerical fixtures only. Scores are uncalibrated. No predictive or decision claim.")
    return ids, y, a, b, note


def _csv(header, rows):
    stream = StringIO(newline="")
    writer = csv.writer(stream)
    writer.writerow(header)
    writer.writerows(rows)
    return stream.getvalue()


@pytest.mark.parametrize("dataset", ("iris", "abalone"))
def test_public_scores_through_csv(dataset, workspace, tmp_path, record_property):
    import mpmath as mp

    ids, y, a, b, provenance = _rows(dataset)
    inputs = dict(labels=_csv(["sid", "truth", "a"], zip(ids, y, a, strict=True)),
                  scores_b=_csv(["sid", "b"], zip(ids[::-1], b[::-1], strict=True)))
    wheel = library.build(tmp_path / "dist")
    install_library(workspace.data, wheel)
    install(workspace.data)
    g = graph()
    doc = workspace.export_graph(json.dumps(g))
    revision = workspace.save(json.dumps(g))["revision"]
    cap = workspace.build(revision, json.dumps(inputs))["capsule_id"]
    record = workspace.run(cap, retain_forms=True)
    outputs = {s["id"]: s["outputs"] for s in record["steps"]}
    for key, columns, order, values in [
        ("labels", ["truth", "a"], ids, zip(y, a, strict=True)),
        ("scores_b", ["b"], ids[::-1], zip(b[::-1])),
    ]:
        form = outputs[key]["form"]
        assert form["info"] == dict(missing_code=None, sid=order)
        assert form["labels"]["feature"] == {v: i for i, v in enumerate(columns)}
        assert form["data"] == list(map(list, values))
    checks = verify_run(record, g, observations=(dataset, provenance, ids))
    direct, tails = {}, {}
    for name in library.AUC:
        row = outputs[name]["form"]["data"][0][:-2]
        z, prob = checks[name]["expected"][0][-4:-2]
        with mp.workdps(90):
            exact = mp.erfc(abs(mp.mpf(z))/mp.sqrt(2))
            if prob:
                assert row[-1] > 0 and abs(row[-1]/exact - 1) <= 5e-12
            else:
                assert 0 < exact < mp.mpf(2)**-1075 and row[-1] == 0
            tails[name] = dict(reference_z=z, p=mp.nstr(exact, 32), binary64_underflow=not prob,
                               mpmath=mp.__version__, digits=90, relative_tolerance=5e-12)
        if os.getenv("OP_RSCRIPT"):
            request = dict(y=y, a=a, b=b, paired=name == "roc_comparison",
                           confidence=checks[name]["parameters"]["confidence"])
            report = proc_reference(request)
            deviation = validation._difference(report["result"], row)
            assert deviation <= ATOL
            direct[name] = dict(reference=report, observed=row, tolerance=ATOL, deviation=deviation)
    folder = Path(os.getenv("OPERONSI_SCORES_PUBLIC", tmp_path / "out")) / dataset
    proof = dict(save(workspace, folder, record, g, doc["document"].encode(), inputs=inputs),
                 system=sys.platform, acceptance=False, extra_public_task_credit=0, source=provenance,
                 n=len(y), positive=sum(y), dataset=dataset, wheel=_hash(wheel), proc=direct, tails=tails)
    for name, check in checks.items():
        original = check["input"]
        check["input"] = dict(source=provenance, case=dataset, layout=original["layout"],
                              included_ids_sha256=sha256(validation.canonical(original["included_ids"])).hexdigest(),
                              forms_sha256={k: sha256(validation.canonical(original[k])).hexdigest()
                                            for k in ("labels", "scores", "scores_b") if k in original})
    proof["checks"] = checks
    _write(folder / "proof.json", proof)
    record_property("scores_public", validation.canonical(proof).decode())
