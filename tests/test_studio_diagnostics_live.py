"""Check both Studio languages and download the result per docs/protocol/capsule-run.md."""

from hashlib import sha256
import json

import pytest

from operon.capsules import frozen, interpreter, validation
from operon.libraries import install_library
from runtime_assets import install
from scripts import build_diagnostics_library as library
from scripts.build_operator_runtime import runtime_declaration
from test_diagnostics_evidence import fixture, verify
from test_diagnostics_graph import graph_and_inputs
from test_influence_graph import check_csv
from test_studio_analysis_live import live_studio, studio_chrome
from test_studio_canvas_validation_live import DRIVER
from test_studio_operator_catalog_live import official_library, tables


@pytest.fixture
def diagnostics_root(official_library, tmp_path):
    install(tmp_path / "data")
    return install_library(tmp_path / "data", library.build(tmp_path / "diagnostics"))["digest"]


def canvas(name, field):
    script = DRIVER + r"""
  const select = key => q('#canvas-sources [data-source="' + key + '"]').click();
  edit(raw(), OBSERVATIONS);
  select('reader');
  op('operon-seed.read_table').click();
  edit(port('text'), 'input.csv1', 'change');
  edit(param('format'), 'csv_header');
  edit(param('info_columns'), 'sid');
  select('compute');
  edit(c('search'), 'operon-diagnostics');
  const methods = [...c('palette').querySelectorAll('button[data-operator]')];
  check(methods.length === 4 && methods.every(enabled), 'four diagnostics available');
  const catalog = methods.map(item => [item.dataset.library,item.dataset.version,item.dataset.operator]);
  op(METHOD).click();
  edit(port('form'), 'n1.form', 'change');
  const params = SETTINGS;
  for (const [key,value] of Object.entries(params)) edit(param(key), String(value));
  const hints = {};
  for (const lang of ['zh', 'en']) {
    if (q('#lang').value !== lang) {
      await workspacePage('profile');
      edit(q('#lang'), lang, 'change');
      await workspacePage('canvas');
      await wait('translated parameter hint', () => enabled(param(FIELD)));
    }
    for (const [key,value] of Object.entries(params)) check(param(key).value === String(value), 'preserve ' + key);
    hints[lang] = {runtime:control('[data-runtime]').innerText, argument:param(FIELD).closest('label').innerText};
  }
  await wait('reload palette', () => enabled(op(METHOD)));
  edit(c('search'), '');
  await wait('writer category', () => enabled(q('#canvas-sources [data-source="writer"]')));
  select('writer');
  op('operon-seed.to_csv').click();
  edit(port('form'), 'n2.form', 'change');
  edit(output('csv'), 'statistics');
  const saved = await saveGraph();
  await perform('build');
  const capsule = c('result').textContent.trim();
  await wait('review capsule', () => enabled(c('confirm-submit')));
  c('retain-forms').click();
  c('confirm-submit').click();
  const card = () => q('#canvas-output-cards [data-output="statistics"]');
  await wait('finished', () => enabled(card()));
  card().click();
  const link = () => q('#canvas-downloads a[download="result.csv"]');
  await wait('CSV result', () => enabled(link()));
  const csv = await (await win.fetch(link().href)).text();
  check(saves.length === 1 && builds.length === 1, 'one graph and capsule');
  await observe({saved,capsule,run:c('receipt').dataset.run,hints,csv,catalog});
"""
    table = graph_and_inputs("missing_x")[1]["table"].replace("\r\n", "\n")
    params = fixture(name, "missing_x")[1]
    return (script.replace("METHOD", json.dumps("diagnostics." + name)).replace("FIELD", json.dumps(field))
            .replace("SETTINGS", json.dumps(params)).replace("OBSERVATIONS", json.dumps(table)))


@pytest.mark.parametrize("live_studio,name,zh,en", [
    (canvas("breusch_godfrey", "lags"), "breusch_godfrey", "滞后阶数", "Number of lags"),
    (canvas("reset_test", "power"), "reset_test", "最高次数", "Highest power"),
], indirect=["live_studio"], ids=["godfrey", "reset"])
def test_diagnostics_csv(diagnostics_root, live_studio, name, zh, en, tmp_path, record_property):
    pytest.importorskip("statsmodels.stats.diagnostic")
    seen = live_studio[0].get(timeout=65)
    assert "csv" in seen, seen
    assert sorted(seen["catalog"]) == [["operon-diagnostics", "1.0.0", "diagnostics." + n] for n in sorted(library.METHODS)]
    for lang, text in [("zh", zh), ("en", en)]:
        assert text in seen["hints"][lang]["argument"]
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
    assert method["operator"]["operator_id"] == "diagnostics." + name
    params = fixture(name, "missing_x")[1]
    assert graph["nodes"][1]["params"] == params
    check = verify(name, "missing_x", reader["outputs"], params, method["outputs"])
    assert method["outputs"]["summary"]["excluded_ids"] == ["1", "s5", "s8", "s13"]
    assert writer["outputs"]["csv"] == record["result"]["statistics"] == seen["csv"]
    check_csv(seen["csv"], method["outputs"]["form"])
    assert sha256(seen["csv"].encode()).hexdigest() == record["file_sha256"]["statistics"]
    record_property("diagnostics_studio", validation.canonical(dict(
        acceptance=False, wheel=diagnostics_root, observed=seen, record=record, measurement=check)).decode())
