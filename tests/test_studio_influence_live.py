"""Exercise regression diagnostics in Studio under docs/protocol/{operator,capsule-run}.md."""

from hashlib import sha256
import json

import pytest

from operonsi.capsules import frozen, interpreter, validation
from operonsi.libraries import install_library
from runtime_assets import install
from scripts import build_influence_library as library
from scripts.build_operator_runtime import runtime_declaration
from test_influence_evidence import verify
from test_influence_graph import check_csv, raw
from test_studio_analysis_live import live_studio, studio_chrome
from test_studio_canvas_validation_live import DRIVER
from test_studio_operator_catalog_live import official_library, tables


@pytest.fixture
def influence_root(official_library, tmp_path):
    data = tmp_path / "data"
    install(data)
    receipt = install_library(data, library.build(tmp_path / "influence"))
    return dict(seed=official_library[1]["sha256"], influence=receipt["digest"])


INFLUENCE = DRIVER + r"""
  const choose = key => q('#canvas-sources [data-source="' + key + '"]').click();
  choose('reader');
  op('operonsi-seed.read_table').click();
  enterText('text', OBSERVATIONS);
  edit(port('text'), 'input.source1', 'change');
  edit(param('format'), 'csv_header');
  edit(param('info_columns'), 'sid');
  choose('compute');
  edit(c('search'), 'operonsi-influence');
  const items = [...c('palette').querySelectorAll('button[data-operator]')];
  check(items.length === 8 && items.every(enabled), 'all eight regression diagnostics selectable');
  const catalog = items.map(item => [item.dataset.library,item.dataset.version,item.dataset.operator]);
  op('influence.dfbetas').click();
  edit(port('form'), 'n1.form', 'change');
  edit(param('response'), 'response');
  edit(param('sample_key'), 'sid');
  const details = {};
  for (const language of ['zh', 'en']) {
    if (q('#lang').value !== language) {
      await workspacePage('preferences');
      edit(q('#lang'), language, 'change');
      await workspacePage('canvas');
      await wait('translated response prompt', () => enabled(param('response')));
    }
    check(param('response').value === 'response' && param('sample_key').value === 'sid' &&
      port('form').value === 'n1.form', 'preserve response and sample IDs');
    details[language] = {runtime:control('[data-runtime]').innerText,
      response:param('response').closest('label').innerText, key:param('sample_key').closest('label').innerText};
  }
  await wait('reload palette', () => enabled(op('influence.dfbetas')));
  edit(c('search'), '');
  await wait('writer category', () => enabled(q('#canvas-sources [data-source="writer"]')));
  choose('writer');
  op('operonsi-seed.to_csv').click();
  edit(port('form'), 'n2.form', 'change');
  edit(output('csv'), 'coefficients');
  const saved = await saveGraph();
  await perform('build');
  const capsule = c('result').textContent.trim();
  await wait('review', () => enabled(c('confirm-submit')));
  c('retain-forms').click();
  c('confirm-submit').click();
  const card = () => q('#canvas-output-cards [data-output="coefficients"]');
  await wait('finished', () => enabled(card()));
  card().click();
  const link = () => q('#canvas-downloads a[download="result.csv"]');
  await wait('CSV output', () => enabled(link()));
  const csv = await (await win.fetch(link().href)).text();
  check(saves.length === 1 && builds.length === 1, 'one graph and capsule');
  await observe({saved,capsule,run:c('receipt').dataset.run,details,csv,catalog});
""".replace("OBSERVATIONS", json.dumps(raw("missing")["observations"].replace("\r\n", "\n")))


@pytest.mark.parametrize("live_studio", [INFLUENCE], indirect=True, ids=["dfbetas"])
def test_studio_influence_csv(influence_root, live_studio, tmp_path, record_property):
    seen = live_studio[0].get(timeout=65)
    assert "csv" in seen, seen
    expected = [(library.LIBRARY["name"], library.LIBRARY["version"], "influence." + name)
                for name in sorted(library.TITLES)]
    assert sorted(map(tuple, seen["catalog"])) == expected
    for lang, text in [("zh", "连续响应变量"), ("en", "Continuous response")]:
        details = seen["details"][lang]
        assert text in details["response"] and "info_columns" in details["key"]
        assert details["runtime"] == "Python 3.12.16 · cpython_3_12_16_x86_64"
    path, = (tmp_path / "data/analysis").glob("*/capsules/*/runs/*.json")
    record = json.loads(path.read_bytes())["record"]
    assert record["status"] == "succeeded" and record["run_id"] == seen["run"] and record["retain_forms"]
    assert record["revision"] == seen["saved"] and record["capsule_id"] == seen["capsule"]
    plan = json.loads((path.parent.parent / "plan.json").read_bytes())
    graph, _, ops = frozen.verify(plan, check_operators=interpreter.check_trusted)
    interpreter.verify_record(record, graph, ops)
    assert all(runtime_declaration().items() <= metadata.items() for metadata, _ in ops.values())
    reader, diagnostic, writer = record["steps"]
    assert diagnostic["operator"]["operator_id"] == "influence.dfbetas"
    measured = verify("dfbetas", reader["outputs"], dict(response="response", sample_key="sid"),
                      diagnostic["outputs"], "missing")
    assert diagnostic["outputs"]["summary"]["excluded_ids"] == ["001", "甲", "j"]
    assert record["result"] == {"coefficients": seen["csv"]} and writer["outputs"]["csv"] == seen["csv"]
    check_csv(seen["csv"], diagnostic["outputs"]["form"])
    assert sha256(seen["csv"].encode()).hexdigest() == record["file_sha256"]["coefficients"]
    record_property("influence_studio", validation.canonical(dict(acceptance=False, wheels=influence_root,
                    ui=seen, measurement=measured, record=record)).decode())
