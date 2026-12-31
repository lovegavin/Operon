"""Verify score declarations and a downloaded threshold table per docs/protocol/operator.md."""

from hashlib import sha256
import json

import pytest

from operonsi.capsules import frozen, interpreter, validation
from operonsi.libraries import install_library
from runtime_assets import install
from scripts import build_classification_library as library
from scripts.build_operator_runtime import runtime_declaration
from test_classification_evidence import params, verify
from test_classification_graph import raw
from test_studio_analysis_live import live_studio, studio_chrome
from test_studio_canvas_validation_live import DRIVER
from test_studio_operator_catalog_live import official_library, tables


@pytest.fixture
def scores_root(official_library, tmp_path):
    data = tmp_path / "data"
    install(data)
    wheel = library.build(tmp_path / "scores")
    receipt = install_library(data, wheel)
    return dict(seed=official_library[1]["sha256"], scores=receipt["digest"])


SCORES = DRIVER + r"""
  const choose = key => q('#canvas-sources [data-source="' + key + '"]').click();
  choose('reader');
  op('operonsi-seed.read_table').click();
  enterText('text', RAW_LABELS);
  edit(port('text'), 'input.source1', 'change');
  edit(param('format'), 'csv_header');
  edit(param('info_columns'), 'sid');
  choose('compute');
  edit(c('search'), 'operonsi-classification');
  const items = [...c('palette').querySelectorAll('button[data-operator]')];
  check(items.length === 7 && items.every(enabled), 'all seven class metrics selectable');
  const catalog = items.map(item => [item.dataset.library,item.dataset.version,item.dataset.operator]);
  op('classification.roc_curve').click();
  edit(port('labels'), 'n1.form', 'change');
  edit(port('scores'), 'n1.form', 'change');
  for (const [k,v] of Object.entries(PARAMS)) edit(param(k),v);
  const runtime = () => control('[data-runtime]').innerText;
  const details = {};
  for (const language of ['zh', 'en']) {
    if (q('#lang').value !== language) {
      await workspacePage('preferences');
      edit(q('#lang'), language, 'change');
      await workspacePage('canvas');
      await wait('translated positive label selection', () => enabled(param('positive_label')));
    }
    check(param('positive_label').value === '1' && port('labels').value === port('scores').value,
      'preserve explicit class and matched inputs');
    details[language] = {runtime:runtime(),hint:param('positive_label').closest('label').innerText};
  }
  await wait('reload palette', () => enabled(op('classification.roc_curve')));
  edit(c('search'), '');
  await wait('writer category', () => enabled(q('#canvas-sources [data-source="writer"]')));
  choose('writer');
  op('operonsi-seed.to_csv').click();
  edit(port('form'), 'n2.form', 'change');
  edit(output('csv'), 'curve');
  const saved = await saveGraph();
  await perform('build');
  const capsule = c('result').textContent.trim();
  await wait('review', () => enabled(c('confirm-submit')));
  c('retain-forms').click();
  c('confirm-submit').click();
  const card = () => q('#canvas-output-cards [data-output="curve"]');
  await wait('finished', () => enabled(card()));
  card().click();
  const link = () => q('#canvas-downloads a[download="result.csv"]');
  await wait('CSV output', () => enabled(link()));
  const csv = await (await win.fetch(link().href)).text();
  check(saves.length === 1 && builds.length === 1, 'one graph and capsule');
  await observe({saved,capsule,run:c('receipt').dataset.run,details,csv,catalog});
""".replace("RAW_LABELS", json.dumps(raw()["labels"].replace("\r\n", "\n"))).replace("PARAMS", json.dumps(params("roc_curve")))


@pytest.mark.parametrize("live_studio", [SCORES], indirect=True, ids=["binary-roc"])
def test_studio_binary_roc_reader_and_csv(scores_root, live_studio, tmp_path, record_property):
    seen = live_studio[0].get(timeout=65)
    assert "csv" in seen, seen
    expected = [(library.LIBRARY["name"], library.LIBRARY["version"], "classification."+name)
                for name in sorted(library.TITLES)]
    assert sorted(map(tuple, seen["catalog"])) == expected
    for lang, text in [("zh", "正类"), ("en", "Positive class")]:
        assert text in seen["details"][lang]["hint"]
        assert seen["details"][lang]["runtime"] == "Python 3.12.16 · cpython_3_12_16_x86_64"
    path, = (tmp_path / "data/analysis").glob("*/capsules/*/runs/*.json")
    record = json.loads(path.read_bytes())["record"]
    assert record["status"] == "succeeded" and record["run_id"] == seen["run"] and record["retain_forms"]
    assert record["revision"] == seen["saved"] and record["capsule_id"] == seen["capsule"]
    plan = json.loads((path.parent.parent / "plan.json").read_bytes())
    graph, _, ops = frozen.verify(plan, check_operators=interpreter.check_trusted)
    interpreter.verify_record(record, graph, ops)
    assert all(runtime_declaration().items() <= metadata.items() for metadata, _ in ops.values())
    reader, score, writer = record["steps"]
    assert score["operator"]["operator_id"] == "classification.roc_curve"
    data = reader["outputs"]["form"]
    measured = verify("roc_curve", dict(labels=data, scores=data), params("roc_curve"), score["outputs"], "studio")
    assert score["outputs"]["summary"]["missing_excluded"] == 2
    assert record["result"] == {"curve": seen["csv"]} and writer["outputs"]["csv"] == seen["csv"]
    assert seen["csv"].splitlines()[:2] == ["fpr,tpr,threshold", "0.0,0.0,"]
    assert sha256(seen["csv"].encode()).hexdigest() == record["file_sha256"]["curve"]
    record_property("scores_studio", validation.canonical(dict(acceptance=False, wheels=scores_root, ui=seen,
                    measurement=measured, record=record)).decode())
