"""Live Studio CSV workflow checks for docs/protocol/capsule-run.md."""

import json

from test_studio_canvas_validation_live import DRIVER


def csv_canvas(library, count, method, params, field, table, *, counts=False, info_columns="sid", columns=None):
    inputs = {"form": table} if isinstance(table, str) else table
    tables = [[port, value.replace("\r\n", "\n")] for port, value in inputs.items()]
    script = DRIVER + r"""
  const select = key => q('#canvas-sources [data-source="' + key + '"]').click();
  const tables = OBSERVATIONS;
  for (const [i, [, text]] of tables.entries()) {
    if (i) addInput();
    edit(raw(), text);
  }
  select('reader');
  for (let i = 1; i <= tables.length; i++) {
    op('operon-seed.read_table').click();
    edit(port('text'), 'input.csv' + i, 'change');
    edit(param('format'), 'csv_header');
    edit(param('info_columns'), INFO_COLUMNS);
    if (MEASUREMENTS !== null) edit(param('columns'), MEASUREMENTS);
    if (COUNTS) edit(param('representation'), 'counts');
  }
  select('compute');
  edit(c('search'), LIBRARY);
  const methods = [...c('palette').querySelectorAll('button[data-operator]')];
  check(methods.length === SIZE && methods.every(enabled), 'complete library available');
  const catalog = methods.map(item => [item.dataset.library,item.dataset.version,item.dataset.operator]);
  op(METHOD).click();
  for (const [i, [key]] of tables.entries()) edit(port(key), 'n' + (i + 1) + '.form', 'change');
  const params = SETTINGS;
  for (const [key,value] of Object.entries(params)) {
    if (typeof value === 'boolean') {
      const box = param(key);
      check(enabled(box) && box.type === 'checkbox' && !box.checked, 'opt in explicitly ' + key);
      if (value) box.click();
    } else edit(param(key), String(value));
  }
  const hints = {};
  for (const lang of ['zh', 'en']) {
    if (q('#lang').value !== lang) {
      await workspacePage('profile');
      edit(q('#lang'), lang, 'change');
      await workspacePage('canvas');
      await wait('translated parameter hint', () => enabled(param(FIELD)));
    }
    for (const [key,value] of Object.entries(params)) {
      const field = param(key);
      check(typeof value === 'boolean' ? field.checked === value : field.value === String(value), 'preserve ' + key);
    }
    const field = param(FIELD);
    hints[lang] = {runtime:control('[data-runtime]').innerText, argument:field.closest('label').innerText,
      choices:[...(field.options || [])].filter(o => o.value).map(o => [o.value,o.text])};
  }
  await wait('reload palette', () => enabled(op(METHOD)));
  edit(c('search'), '');
  await wait('writer category', () => enabled(q('#canvas-sources [data-source="writer"]')));
  select('writer');
  op('operon-seed.to_csv').click();
  edit(port('form'), 'n' + (tables.length + 1) + '.form', 'change');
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
    return (script.replace("METHOD", json.dumps(method)).replace("FIELD", json.dumps(field))
            .replace("LIBRARY", json.dumps(library)).replace("SIZE", str(count))
            .replace("COUNTS", json.dumps(counts)).replace("SETTINGS", json.dumps(params))
            .replace("MEASUREMENTS", json.dumps(columns)).replace("INFO_COLUMNS", json.dumps(info_columns))
            .replace("OBSERVATIONS", json.dumps(tables)))
