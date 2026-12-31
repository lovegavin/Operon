"""Verify two-sample controls and writer files under docs/protocol/{operator,capsule-run}.md."""

import csv
from hashlib import sha256
from io import StringIO
import json

import pytest

from operonsi.capsules import frozen, interpreter, validation
from operonsi.libraries import install_library
from runtime_assets import install
from scripts import build_twosample_library as library
from scripts.build_operator_runtime import runtime_declaration
from test_analysis_surfaces import analysts, provisioned
from test_official_form_formats import official
from test_studio_analysis_live import live_studio, studio_chrome
from test_studio_canvas_validation_live import DRIVER
from test_studio_operator_catalog_live import official_library, tables
from test_twosample_evidence import FEATURES, REFERENCES, fixture, verify
from test_twosample_graph import check_run, graph_and_inputs


@pytest.mark.usefixtures("provisioned")
def test_same_capsule_through_three_interfaces(analysts, official, tmp_path, record_property):
    pytest.importorskip("scipy.stats")
    alice, _ = analysts
    for wheel in (official[0], library.build(tmp_path / "dist")):
        install_library(tmp_path / "data", wheel)
    filters = dict(library_id=library.LIBRARY["name"], library_version=library.LIBRARY["version"])
    listing = alice.cli("discover", **filters)
    assert listing == alice.http("discover", **filters) == alice.mcp("discover", **filters)
    assert {meta["operator_id"] for meta in listing["operators"]} == {"twosample." + name for name in REFERENCES}
    for meta, desc in zip(listing["operators"], listing["operator_descriptions"], strict=True):
        assert runtime_declaration().items() <= meta.items()
        assert desc["parameter_help"].keys() == meta["parameters"].keys()
        assert all(desc["form_info"][lang] and desc[lang] for lang in ("zh", "en"))
    graph, inputs = graph_and_inputs("outliers")
    revision = alice.mcp("save", graph=json.dumps(graph))["revision"]
    capsule = alice.http("build", revision=revision, inputs=json.dumps(inputs))["capsule_id"]
    records = {}
    for call in (alice.cli, alice.http, alice.mcp):
        row = call("run", capsule=capsule, retain_forms=True)
        assert row == alice.http("result", capsule=capsule, run=row["run_id"])
        records[call.__name__] = row
    assert len({r["run_id"] for r in records.values()}) == 3
    assert all(r == dict(records["cli"], run_id=r["run_id"]) for r in records.values())
    deviations = check_run(graph, "outliers", records["cli"])
    record_property("twosample_interfaces", validation.canonical(dict(
        acceptance=False, records=records, deviations=deviations, capsule=capsule, revision=revision)).decode())


@pytest.fixture
def installed_tests(official_library, tmp_path):
    install(tmp_path / "data")
    return install_library(tmp_path / "data", library.build(tmp_path / "tests"))["digest"]


CANVAS = DRIVER + r"""
  const choose = key => q('#canvas-sources [data-source="' + key + '"]').click();
  edit(raw(), OBSERVATIONS);
  choose('reader');
  op('operonsi-seed.read_table').click();
  edit(port('text'), 'input.source1', 'change');
  edit(param('format'), 'csv_header');
  edit(param('info_columns'), 'sid,arm');
  choose('compute');
  edit(c('search'), 'operonsi-twosample');
  const methods = [...c('palette').querySelectorAll('button[data-operator]')];
  check(methods.length === 4 && methods.every(enabled), 'all four two-sample methods available');
  const catalog = methods.map(item => [item.dataset.library,item.dataset.version,item.dataset.operator]);
  op('twosample.yuen_test').click();
  edit(port('form'), 'n1.form', 'change');
  const params = SETTINGS;
  for (const [key,value] of Object.entries(params))
    edit(param(key), String(value));
  const hints = {};
  for (const lang of ['zh', 'en']) {
    if (q('#lang').value !== lang) {
      await workspacePage('profile');
      edit(q('#lang'), lang, 'change');
      await workspacePage('canvas');
      await wait('translated trim prompt', () => enabled(param('trim')));
    }
    for (const [key,value] of Object.entries(params))
      check(param(key).value === String(value), 'preserve ' + key);
    hints[lang] = {runtime:control('[data-runtime]').innerText,trim:param('trim').closest('label').innerText};
  }
  await wait('reload palette', () => enabled(op('twosample.yuen_test')));
  edit(c('search'), '');
  choose('writer');
  op('operonsi-seed.to_csv').click();
  edit(port('form'), 'n2.form', 'change');
  edit(output('csv'), 'probabilities');
  const saved = await saveGraph();
  await perform('build');
  const capsule = c('result').textContent.trim();
  await wait('review capsule', () => enabled(c('confirm-submit')));
  c('retain-forms').click();
  c('confirm-submit').click();
  const card = () => q('#canvas-output-cards [data-output="probabilities"]');
  await wait('finished', () => enabled(card()));
  card().click();
  const link = () => q('#canvas-downloads a[download="result.csv"]');
  await wait('CSV result', () => enabled(link()));
  const csv = await (await win.fetch(link().href)).text();
  check(saves.length === 1 && builds.length === 1, 'one graph and capsule');
  await observe({saved,capsule,run:c('receipt').dataset.run,hints,csv,catalog});
""".replace("OBSERVATIONS", json.dumps(graph_and_inputs("ties")[1]["table"].replace("\r\n", "\n"))).replace(
    "SETTINGS", json.dumps(fixture("yuen_test", "ties")[1]))


@pytest.mark.parametrize("live_studio", [CANVAS], indirect=True, ids=["trimmed-means"])
def test_yuen_studio_csv(installed_tests, live_studio, tmp_path, record_property):
    pytest.importorskip("scipy.stats")
    seen = live_studio[0].get(timeout=65)
    assert "csv" in seen, seen
    assert sorted(seen["catalog"]) == [["operonsi-twosample", "1.0.0", "twosample." + n] for n in sorted(REFERENCES)]
    for lang, hint in [("zh", "每端截去"), ("en", "each tail")]:
        assert hint in seen["hints"][lang]["trim"]
        assert seen["hints"][lang]["runtime"] == "Python 3.12.16 · cpython_3_12_16_x86_64"
    path, = (tmp_path / "data/analysis").glob("*/capsules/*/runs/*.json")
    record = json.loads(path.read_bytes())["record"]
    assert record["status"] == "succeeded" and record["run_id"] == seen["run"] and record["retain_forms"]
    assert record["revision"] == seen["saved"] and record["capsule_id"] == seen["capsule"]
    plan = json.loads((path.parent.parent / "plan.json").read_bytes())
    graph, _, ops = frozen.verify(plan, check_operators=interpreter.check_trusted)
    interpreter.verify_record(record, graph, ops)
    assert all(runtime_declaration().items() <= meta.items() for meta, _ in ops.values())
    reader, method, writer = record["steps"]
    assert method["operator"]["operator_id"] == "twosample.yuen_test"
    params = fixture("yuen_test", "ties")[1]
    assert graph["nodes"][1]["params"] == params
    check = verify("yuen_test", "ties", reader["outputs"], params, method["outputs"])
    assert writer["outputs"]["csv"] == record["result"]["probabilities"] == seen["csv"]
    assert sha256(seen["csv"].encode()).hexdigest() == record["file_sha256"]["probabilities"]
    header, *rows = csv.reader(StringIO(seen["csv"]))
    assert header == ["yuen_test_p", "test_id"] and [k for _, k in rows] == FEATURES
    assert [[float(p)] for p, _ in rows] == method["outputs"]["form"]["data"]
    record_property("twosample_studio", validation.canonical(dict(
        acceptance=False, wheel=installed_tests, observed=seen, record=record, measurement=check)).decode())
