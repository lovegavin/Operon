"""Inspect writer files from real Studio runs. See docs/protocol/capsule-run.md."""

import csv
from hashlib import sha256
from io import StringIO
import json
import os
from pathlib import Path

import pytest

from operon.capsules import frozen, interpreter, validation
from scripts.build_operator_runtime import runtime_declaration
from test_studio_analysis_live import live_studio, studio_chrome
from test_studio_canvas_capsule_live import runtime
from test_studio_canvas_validation_live import DRIVER
from test_studio_operator_catalog_live import official_library, tables


LAYOUTS = [(101, 25, "zh"), (100, 24, "en"), (50, 12, "zh"), (51, 11, "en"), (49, 13, "zh")]


def _table(n, m):
    columns = [f"x{i}" for i in range(1, m - 1)]
    notes = ["东,西", '"quoted"', "上\n下", '甲, "A"\n乙', "A\rB", "A\r\nB", "", "<b>literal</b>", "=1+2"]
    rows = []
    for i in range(n):
        values = [i * 100 + j for j in range(m - 2)]
        if i in (49, 50, 99, 100):
            values[0], values[-1] = 9007199254740993, None
        note = notes[i % len(notes)]
        if n == 101 and i < 90:
            note += "文" * 2900
        if i == 49:
            note = 'A\r\nB,"001"'
        if i == 50:
            note = "A\nB"
        if i == 99:
            note = ""
        if i == 100:
            note = '末,"1"\r\n甲'
        rows.append([*values, "001" if i == 0 else str(i), note])
    buf = StringIO(newline="")
    csv.writer(buf).writerows([[*columns, "sid", "note"], *rows])
    return buf.getvalue(), columns, rows


def _scenario(n, m, language):
    source, names, _ = _table(n, m)
    data = dict(n=n, m=m, language=language, text=source, names=",".join(names))
    return DRIVER + "const sample = " + json.dumps(data, ensure_ascii=False) + r""";
  if (sample.language === 'en') {
    await workspacePage('profile');
    edit(q('#lang'), 'en', 'change');
    await workspacePage('canvas');
    await wait('palette', () => enabled(op('operon-seed.read_table')));
  }
  const picker = control('[data-input-file]'), transfer = new win.DataTransfer();
  transfer.items.add(new win.File([sample.text], 'records.csv', {type:'text/csv'}));
  picker.files = transfer.files;
  picker.dispatchEvent(new win.Event('change', {bubbles:true}));
  await wait('read local file', () => !picker.isConnected && raw().value.startsWith('x1,'));
  op('operon-seed.read_table').click();
  edit(port('text'), 'input.csv1', 'change');
  edit(param('format'), 'csv_header');
  edit(param('columns'), sample.names);
  edit(param('info_columns'), 'sid,note');
  op('operon-seed.to_csv').click();
  edit(port('form'), 'n1.form', 'change');
  edit(output('csv'), 'written');
  const saved = await saveGraph();
  await perform('build');
  const capsule = c('result').textContent.trim();
  await wait('submit', () => enabled(c('confirm-submit')));
  c('retain-forms').click();
  c('confirm-submit').click();
  const card = () => q('#canvas-output-cards [data-output="written"]');
  await wait('result', () => enabled(card()));
  card().click();
  const link = () => q('#canvas-downloads a[download="result.csv"]');
  await wait('verified CSV', () => enabled(link()));
  const url = link().href;
  const calls = [], prior = win.fetch;
  win.fetch = (...args) => { calls.push(String(args[0])); return prior(...args); };
  const axis = key => q('[data-csv-axis="' + key + '"]');
  const panel = q('.csv-preview');
  const pages = [];
  const nr = Math.ceil(sample.n / 50), nc = Math.ceil(sample.m / 12);
  const fieldFor = key => axis(key).querySelector('input');
  function controls(key, current, total) {
    if (total === 1) return check(!axis(key), 'no redundant controls');
    const input = fieldFor(key);
    const [back, next] = axis(key).querySelectorAll('button');
    check(input.valueAsNumber === current && Number(input.max) === total, 'page position');
    check(back.disabled === (current === 1) && next.disabled === (current === total), 'page limits');
    for (const el of [input, back, next]) {
      const label = el.getAttribute('aria-label');
      check(label && /[一-龥]/.test(label) === (sample.language === 'zh'), 'localized name');
    }
  }
  const forward = key => axis(key).querySelector('button:last-child').click();
  function jump(key, n) {
    const input = fieldFor(key);
    edit(input, String(n));
    input.dispatchEvent(new win.KeyboardEvent('keydown', {key:'Enter', bubbles:true}));
  }
  check(enabled(panel), 'visible preview');
  for (let i = 1; i <= nr; ++i) {
    if (i > 1) {
      forward('rows');
      controls('columns', nc, nc);
      if (nc > 1) jump('columns', 1);
    }
    for (let j = 1; j <= nc; ++j) {
      if (j > 1) forward('columns');
      controls('rows', i, nr);
      controls('columns', j, nc);
      check(!panel.scrollLeft && !panel.scrollTop, 'new page starts at its origin');
      const table = panel.querySelector('table');
      check(!table.querySelector('b,input,button'), 'values are plain text');
      const cells = [...table.rows].map(r => [...r.cells].map(cell => cell.textContent));
      check(cells.length <= 51 && cells.every(r => r.length <= 12), 'bounded table');
      pages.push({i, j, caption:table.caption.textContent, cells});
      panel.scrollTop = panel.scrollLeft = 25;
    }
  }
  for (const [key, total] of [['rows', nr], ['columns', nc]]) {
    if (total === 1) continue;
    for (const v of [0, total + 1, 1.5, ""]) {
      edit(fieldFor(key), String(v), 'change');
      controls(key, total, total);
    }
    axis(key).querySelector('button').click();
    controls(key, total - 1, total);
    jump(key, 1);
    jump(key, total);
    controls(key, total, total);
    jump(key, 1);
  }
  const lookup = [];
  const bar = q('#canvas-output-view .csv-find');
  if (nr + nc === 2) check(!bar, 'compact preview');
  if (nr + nc > 2) {
    check(panel.querySelector('caption').textContent === pages[0].caption, 'first page restored');
    const find = bar.querySelector('input[type=search]'), exact = bar.querySelector('input[type=checkbox]');
    const [prev, next] = bar.querySelectorAll('button');
    const status = bar.querySelector('[role=status]');
    const marked = () => panel.querySelector('[aria-current=true]');
    check(prev.disabled && next.disabled && !exact.checked, 'empty search disabled');
    for (const el of [find, prev, next]) {
      const label = el.getAttribute('aria-label');
      check(label && /[一-龥]/.test(label) === (sample.language === 'zh'), 'localized search');
    }
    function enter(shiftKey=false, isComposing=false) {
      find.dispatchEvent(new win.KeyboardEvent('keydown', {key:'Enter', shiftKey, isComposing, bubbles:true}));
    }
    function capture(direction) {
      if (direction === 'prev') prev.click();
      if (direction === 'next') next.click();
      if (direction === 'enter' || direction === 'shift') enter(direction === 'shift');
      const cell = marked();
      check(cell && panel.querySelectorAll('[aria-current=true]').length === 1, 'one highlighted match');
      const i = nr > 1 ? fieldFor('rows').valueAsNumber : 1;
      const j = nc > 1 ? fieldFor('columns').valueAsNumber : 1;
      controls('rows', i, nr);
      controls('columns', j, nc);
      const row = cell.parentElement.rowIndex;
      const col = cell.cellIndex;
      const a = cell.getBoundingClientRect(), b = panel.getBoundingClientRect();
      check(a.top < b.bottom && a.bottom > b.top && a.left < b.right && a.right > b.left, 'match visible');
      lookup.push({query:find.value, whole:exact.checked, direction, i, j, row, col,
                   value:cell.textContent, status:status.textContent});
    }
    edit(find, 'note');
    enter(false, true);
    check(!marked(), 'IME composition');
    capture('enter');
    exact.click();
    check(!marked() && !status.textContent, 'clear stale match');
    edit(find, '001');
    capture('next');
    edit(find, '1');
    capture('prev');
    if (sample.n >= 51) {
      edit(find, '9007199254740993');
      for (const mode of ['enter', 'next', 'prev', 'shift', 'next']) capture(mode);
    }
    edit(find, 'not-in-this-table');
    next.click();
    check(!marked() && status.textContent === (sample.language === 'zh' ? '未找到匹配项' : 'No matches'), 'no match');
    exact.click();
    edit(find, '"quoted"');
    capture('enter');
    edit(find, '<b>literal</b>');
    capture('prev');
    check(!marked().querySelector('b'), 'search preserves literal markup');
    if (sample.n === 101) {
      edit(find, '末,"1"');
      capture('enter');
    }
    const key = nc > 1 ? 'columns' : 'rows';
    jump(key, fieldFor(key).valueAsNumber === 1 ? 2 : 1);
    check(!marked() && !status.textContent, 'paging clears search position');
    edit(find, '');
    check(prev.disabled && next.disabled, 'clear search');
    const frame = document.querySelector('iframe');
    frame.width = 385;
    await new Promise(resolve => setTimeout(resolve, 80));
    const dialog = c('review-dialog');
    check(dialog.scrollWidth <= dialog.clientWidth + 1, 'narrow dialog contains controls');
  }
  check(link().href === url && calls.length === 0 && saves.length === 1 && builds.length === 1,
    'local browsing without new requests');
  const csv = await (await prior.call(win, url)).text();
  check(q('#canvas-output-view pre').textContent === csv, 'complete source available');
  await observe({saved, capsule, run:c('receipt').dataset.run, pages, csv, lookup});
"""


def _check_lookup(cells, language, steps):
    n, m = len(cells) - 1, len(cells[0])
    paged = n > 50 or m > 12
    assert len(steps) == (5 + 5 * (n >= 51) + (n == 101) if paged else 0)
    previous, pos = None, None
    for step in steps:
        query, whole = step["query"], step["whole"]
        hits = [(i, j, v) for i, row in enumerate(cells) for j, v in enumerate(row)
                if (v == query if whole else query in v)]
        delta = -1 if step["direction"] in ("prev", "shift") else 1
        if previous != (query, whole):
            pos = -1 if delta > 0 else 0
        previous = query, whole
        pos = (pos + delta) % len(hits)
        r, c, value = hits[pos]
        assert step["value"] == value
        assert step["i"] == ((r - 1) // 50 + 1 if r else 1)
        assert step["j"] == c // 12 + 1
        assert step["row"] == ((r - 1) % 50 + 1 if r else 0) and step["col"] == c % 12
        if language == "zh":
            where = (f"第 {r} 行" if r else "表头") + f"，第 {c + 1} 列"
        else:
            where = (f"Row {r}" if r else "Header") + f", column {c + 1}"
        assert step["status"] == f"{pos + 1} / {len(hits)} · {where}"


@pytest.mark.parametrize("live_studio,n,m,language", [(_scenario(*p), *p) for p in LAYOUTS],
                         indirect=["live_studio"], ids=[f"{n}x{m}-{lang}" for n, m, lang in LAYOUTS])
def test_csv_result_pages(runtime, official_library, live_studio, n, m, language, tmp_path, record_property):
    seen = live_studio[0].get(timeout=85)
    assert "pages" in seen, str(seen)[:500]
    path, = (tmp_path / "data/analysis").glob("*/capsules/*/runs/*.json")
    record = json.loads(path.read_bytes())["record"]
    assert record["run_id"] == seen["run"] and record["capsule_id"] == seen["capsule"]
    assert record["status"] == "succeeded" and record["revision"] == seen["saved"] and record["retain_forms"]
    plan = (path.parent.parent / "plan.json").read_bytes()
    graph, raw, operators = frozen.verify(json.loads(plan), check_operators=interpreter.check_trusted)
    interpreter.verify_record(record, graph, operators)
    assert all(runtime_declaration().items() <= meta.items() for meta, _ in operators.values())
    source, columns, rows = _table(n, m)
    assert raw == {"csv1": source}
    csv_text = record["result"]["written"]
    assert seen["csv"] == csv_text and record["file_sha256"]["written"] == sha256(csv_text.encode()).hexdigest()
    if n == 101:
        assert len(csv_text) > 262144
    header, *actual = csv.reader(StringIO(csv_text, newline=""), strict=True)
    assert header == [*columns, "sid", "note"] and len(actual) == n
    for original, line in zip(rows, actual, strict=True):
        assert line[-2:] == original[-2:]
        assert [None if not v else int(v) if "." not in v else float(v) for v in line[:-2]] == original[:-2]
    _check_lookup([header, *actual], language, seen["lookup"])
    pages = seen["pages"]
    assert [(p["i"], p["j"]) for p in pages] == [
        (i + 1, j + 1) for i in range((n + 49) // 50) for j in range((m + 11) // 12)]
    for page in pages:
        start, col = (page["i"] - 1) * 50, (page["j"] - 1) * 12
        assert page["cells"] == [line[col:col + 12] for line in [header, *actual[start:start + 50]]]
        assert page["caption"].startswith("CSV 预览" if language == "zh" else "CSV preview")
        assert "101–101" not in page["caption"] and "25–25" not in page["caption"]
    if n == 101:
        assert "第 101 行" in pages[-1]["caption"] and "第 25 列" in pages[-1]["caption"]
    if n == 51:
        assert "Row 51 of 51" in pages[-1]["caption"]
    proof = dict(acceptance=False, language=language, lookup=seen["lookup"],
                 wheel_sha256=official_library[1]["sha256"],
                 run=record["run_id"], capsule=record["capsule_id"], shape=[n, m], checked_cells=n * m,
                 captions=[p["caption"] for p in pages], input_sha256=sha256(source.encode()).hexdigest(),
                 file_sha256=record["file_sha256"]["written"], pages_sha256=sha256(validation.canonical(pages)).hexdigest())
    if directory := os.getenv("OPERON_CSV_OBSERVATIONS"):
        folder = Path(directory) / f"{n}x{m}-{language}"
        folder.mkdir()
        for name, data in {"plan.json": plan, "record.json": path.read_bytes(), "pages.json": validation.canonical(pages),
                           "input.csv": source.encode(), "written.csv": csv_text.encode()}.items():
            with (folder / name).open("xb") as out:
                out.write(data)
    record_property("csv_preview", validation.canonical(proof).decode())
