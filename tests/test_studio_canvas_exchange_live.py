"""Single-file Studio exchange per docs/protocol/{capsule,capsule-run}.md."""

from base64 import b64decode
from hashlib import sha256
import json
import time

import pytest

from operonsi.accounts import Accounts
from operonsi.analysis import Workspace, _encode, _graph_catalog, _group_graph, _publish
from operonsi.capsules import exchange, frozen
from operonsi.capsules.exchange import unpack
from historical_capsule import seed_250_plan
from test_official_form_formats import _node
from test_studio_analysis_live import live_studio, studio_chrome
from test_studio_canvas_capsule_live import BUILD, CHART, SETUP, _digest, runtime
from test_studio_canvas_validation_live import DRIVER as CANVAS
from test_studio_catalog_geometry_live import _studio_source
from test_studio_operator_catalog_live import official_library, tables


# Keep fractional values exactly representable across Python and browser JSON encoders.
CSV = '门店,金额\n北店,7.25\n北店,5\n'
FILES = r"""
  win.frameElement.width = 1280;
  win.frameElement.height = 900;
  const view = name => dialog.open && dialog.dataset.view === name;
  const links = () => [...c('downloads').querySelectorAll('a[download]')];
  const choices = () => [...c('available-plans').querySelectorAll('[data-frozen]')];
  const locked = el => el.matches(':disabled') || !!el.closest('[inert]');
  const canPick = () => {
    const field = c('transfer-file');
    return field?.type === 'file' && !locked(field) && (visible(field) || [...field.labels].some(visible));
  };
  const mime = 'application/vnd.operonsi.capsule', prefix = 'data:' + mime + ';base64,';
  const fromBase64 = data => Uint8Array.from(atob(data), ch => ch.charCodeAt(0));
  function drop(target, ...files) {
    const data = new win.DataTransfer();
    for (const file of files) data.items.add(file);
    for (const type of ['dragover', 'drop']) {
      const event = new win.DragEvent(type, {dataTransfer:data, bubbles:true, cancelable:true});
      check(!target.dispatchEvent(event), 'prevent default file handling for ' + type);
    }
  }
  function selectFile(content, filename, rejected = false) {
    const field = c('transfer-file'), data = new win.DataTransfer();
    check(canPick(), 'enabled file input with visible picker');
    const type = filename.endsWith('.opcapsule') ? 'application/zip' : 'application/json';
    data.items.add(new win.File([content], filename, {type}));
    field.files = data.files;
    field.dispatchEvent(new win.Event('change', {bubbles:true}));
    if (rejected) {
      check(c('review-note').textContent.includes('.opcapsule') && c('read-file').disabled, 'wrong file type blocked');
    } else {
      check(!c('review-note').textContent && visible(c('read-file')), 'new file is ready; old notice cleared');
    }
  }
"""


PACKAGED_NOTES = CANVAS + r"""
  const visible = enabled, dialog = c('review-dialog');
  const commands = [], api = win.fetch;
  win.fetch = (url, init) => {
    if (url === '/api/execute') commands.push(JSON.parse(init.body).command);
    return api(url, init);
  };
  function reader(source) {
    op('operonsi-seed.read_table').click();
    if (!node(source)) enterText('text', 'spot,value\n001,7\n');
    else edit(port('text'), source, 'change');
    edit(param('format'), 'csv_header');
    edit(param('columns'), 'value');
    edit(param('info_columns'), 'spot');
  }
  reader('input.source1');
  op('operonsi-seed.to_csv').click();
  edit(port('form'), 'n1.form', 'change');
  reader('input.source1');
  check(!Array.from(port('text').options).some(o => o.value === 'n2.csv'), 'no writer file as reader input');
  await saveGraph();
  await perform('build');
  await wait('local preview', () => enabled(c('confirm-submit')));
  const capsule = c('result').textContent.trim();
""" + FILES + r"""
  const snapshots = [];
  const digest = async text => Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',
    new TextEncoder().encode(text))), byte => byte.toString(16).padStart(2, '0')).join('');
  const paths = plan => Object.keys(plan.files).filter(name => name.endsWith('/operator.md'));
  async function snapshot(stage, host, plan) {
    const rows = [...host.querySelectorAll('.frozen-operator')];
    check(rows.length === 2 && host.textContent.includes(plan.capsule_id) && !host.querySelector('.form-info-table'),
      'one row per exact identity and no live definitions');
    if (host === dialog) rows[0].closest('details').querySelector('summary').click();
    const lang = q('#lang').value, notes = {}, evidence = {}, sizes = [];
    for (const row of rows) {
      const section = row.querySelector('.frozen-validation'), missing = row.querySelector('.frozen-validation-missing');
      if (Object.keys(plan.files).some(path => path.endsWith('/validation.json'))) {
        const raw = section.querySelector('details'), body = raw.querySelector('.frozen-json');
        const [path,hash] = Array.from(raw.querySelectorAll('code'), item => item.textContent);
        const text = plan.files[path], bytes = new TextEncoder().encode(text).length;
        const {operator,cases} = JSON.parse(text);
        check(!missing && enabled(section) && !raw.open && !section.innerText.includes(path) && !evidence[path] &&
          row.firstElementChild.textContent.includes(operator.operator_id), 'identity and collapsed original');
        const fields = lang === 'zh' ? ['参照实现','输入来源','判据','容差','实测偏差','验证范围','未覆盖情形'] :
          ['Reference','Input source','Metric','Tolerance','Deviation','Scope','Limitations'];
        const comparisons = [...section.querySelectorAll('.frozen-comparison')];
        check(cases.length === comparisons.length && comparisons.every((item, index) => {
          const sample = cases[index];
          const [ref,source,metric,tolerance,deviation,scope,limitations] = [...item.querySelectorAll('dd')];
          return [...item.querySelectorAll('dt')].map(el => el.innerText).join() === fields.join() &&
            enabled(scope) && enabled(limitations) && ref.innerText === sample.reference.implementation + ' · ' +
            sample.reference.version && source.innerText === sample.input.source && metric.innerText.includes(sample.metric) &&
            tolerance.innerText === String(sample.tolerance) && deviation.innerText === String(sample.deviation) &&
            scope.innerText === sample.scope && limitations.innerText === sample.limitations &&
            item.querySelector('[data-conclusion="pass"]').innerText === (lang === 'zh' ? '通过' : 'Pass');
        }), 'all comparisons visible in the selected language before opening JSON');
        raw.querySelector('summary').click();
        check(enabled(body) && !body.childElementCount && body.textContent === text && raw.innerText.includes(bytes + ' B') &&
          hash === plan.manifest[path] && hash === await digest(text), 'verbatim evidence, UTF-8 byte count and digest');
        evidence[path] = {sha256:hash, bytes, cases:cases.length};
      } else {
        check(!section && enabled(missing) && missing.innerText ===
          (lang === 'zh' ? '未封装验证证据' : 'No validation evidence packaged'), 'no backfill from current library');
      }
      const note = row.querySelector('.frozen-note'), absent = row.querySelector('.frozen-note-missing');
      if (!paths(plan).length) {
        check(!note && enabled(absent) && absent.innerText ===
          (lang === 'zh' ? '未封装说明' : 'No operator notes packaged'), 'explicit absence on legacy plan');
        continue;
      }
      const summary = note.querySelector('summary');
      check(!absent && !note.open && enabled(summary) && summary.innerText ===
        (lang === 'zh' ? '冻结算子说明' : 'Frozen operator notes'), 'collapsed summary');
      summary.click();
      const [path, hash] = Array.from(note.querySelectorAll('code'), item => item.innerText);
      const body = note.querySelector('.frozen-markdown'), bytes = new TextEncoder().encode(body.textContent);
      const meta = JSON.parse(plan.files[path.replace(/\.md$/, '.json')]);
      check(row.firstElementChild.textContent.includes(meta.operator_id) && enabled(body) && !body.childElementCount &&
        body.textContent === plan.files[path] && !notes[path] && note.innerText.includes(bytes.length + ' B') &&
        hash === plan.manifest[path] && hash === await digest(body.textContent), 'verbatim plain text and digest');
      notes[path] = {sha256:hash, bytes:bytes.length, operator:meta.operator_id};
    }
    for (const width of [320, 1280]) {
      win.frameElement.width = width;
      await doc.fonts.ready;
      await new Promise(resolve => win.requestAnimationFrame(resolve));
      const parts = host.querySelectorAll('.frozen-operator, .frozen-note, .frozen-note div, .frozen-note-missing, ' +
        '.frozen-validation, .frozen-validation-missing, .frozen-validation :is(dl, dd, div, summary)');
      sizes.push({width:win.innerWidth, overflow:Math.max(...Array.from(parts, el => el.scrollWidth - el.clientWidth))});
    }
    snapshots.push({stage, lang, capsule:plan.capsule_id, notes, evidence, sizes});
  }
  const exported = await win.runQuery('analysis.export-capsule', {capsule, compression_level:0});
  const stored = fromBase64(exported.files['capsule.opcapsule'].content);
  const header = new DataView(stored.buffer);
  check(header.getUint16(8, true) === 0, 'uncompressed capsule');
  const start = 30 + header.getUint16(26, true) + header.getUint16(28, true);
  const plan = JSON.parse(new TextDecoder().decode(stored.slice(start, start + header.getUint32(22, true))));
  await snapshot('local', dialog, plan);
  c('download-plan').click();
  await wait('archive', () => links().length === 1);
  const archive = await (await win.fetch(links()[0].href)).arrayBuffer();
  c('close-review').click();
  async function language(value) {
    q('#profile-menu-toggle').click();
    check(enabled(q('#menu-preferences')), 'personal preferences menu');
    q('#menu-preferences').click();
    await wait('language picker', () => enabled(q('#lang')));
    edit(q('#lang'), value, 'change');
    await wait('language changed', () => doc.documentElement.lang.startsWith(value));
  }
  await language('en');
  await workspacePage('canvas');
  async function inspect(content, name, readOnly = false) {
    c('open-capsule').click();
    selectFile(content, name);
    c('read-file').click();
    await wait('inspect ' + name, () => view('inspect') && (readOnly || enabled(c('import-plan'))));
    if (readOnly) {
      check(!c('import-plan') && !c('confirm-submit') && dialog.innerText.includes('lacks Python runtime declarations') &&
        c('review-note').innerText.includes('Import and execution are unavailable'), 'historical file is read-only');
    }
  }
  await inspect(archive, 'snapshot.opcapsule');
  await snapshot('archive', dialog, plan);
  c('close-review').click();

  await inspect(fromBase64(historicalFile), 'historical.opcapsule', true);
  await snapshot('legacy-inspect', dialog, historical);
  c('close-review').click();
  const entries = [plan, historical];
  for (const path of paths(plan)) {
    const incoming = {files:structuredClone(plan.files), manifest:{}};
    const lines = incoming.files[path].split('\n');
    lines[4] = '说明 <em>原文</em> & ![图](./image.png) [更多](./more)';
    incoming.files[path] = lines.join('\n');
    for (const key of Object.keys(incoming.files).sort()) incoming.manifest[key] = await digest(incoming.files[key]);
    incoming.capsule_id = 'cap_' + await digest(JSON.stringify(incoming.manifest));
    entries.push(incoming);
    const kind = JSON.parse(incoming.files[path.replace(/\.md$/, '.json')]).operator_id;
    check(variants[path].capsule_id === incoming.capsule_id, 'independent capsule identity ' + kind);
    await inspect(fromBase64(variants[path].content), kind + '.opcapsule');
    await snapshot(kind + '-inspect', dialog, incoming);
    c('import-plan').click();
    await wait('import ' + kind, () => view('preview') && enabled(c('confirm-submit')));
    await snapshot(kind + '-imported', dialog, incoming);
    c('close-review').click();
  }
  await language('zh');
  await workspacePage('capsules');
  const detail = q('#capsule-detail');
  for (const entry of entries) {
    const row = () => q('#capsule-rows [data-capsule="' + entry.capsule_id + '"]');
    await wait('listed', row);
    row().click();
    await wait('verified', () => detail.textContent.includes(entry.capsule_id) && detail.querySelector('.frozen-operator'));
    await snapshot('saved', detail, entry);
  }
  await observe({capsule, snapshots, commands});
"""


def _packaged_notes(request):
    reader = _node('read_table', 'input.csv1', format='csv_header', columns='value', info_columns='spot')
    graph = dict(graph_id='previous_csv', inputs={'csv1': {'type': 'text', 'file': 'spots.csv'}},
                 nodes=[reader, _node('to_csv', 'read_table.form'), dict(reader, id='second')],
                 outputs={'table': 'to_csv.csv'})
    root = request.getfixturevalue('tmp_path')
    catalog = _graph_catalog(graph, data=root / 'data')
    previous = seed_250_plan(graph, {'csv1': 'spot,value\n001,7\n'}, catalog)
    alice, = Accounts(root / 'data', root / 'secrets').list(only='alice')
    workspace = Workspace(root / 'data', alice)
    _publish(workspace.capsules / previous['capsule_id'] / 'plan.json', previous)
    # Construct the same draft independently and package each single-note edit.
    reader = dict(reader, inputs={'text': 'input.source1'})
    graph.update(graph_id='branch', inputs={'source1': {'type': 'text'}},
                 nodes=[dict(reader, id='n1'), dict(_node('to_csv', 'n1.form'), id='n2'),
                        dict(reader, id='n3')], outputs={})
    sources = {}
    selected = _graph_catalog(graph, data=root / 'data', building=True, sources=sources)
    for node in graph['nodes']:
        ref = node['operator']
        key = tuple(ref[k] for k in ('library_id', 'library_version', 'operator_id'))
        params = selected[key][0]['parameters']
        node['params'] = {**{k: v['default'] for k, v in params.items() if 'default' in v}, **node['params']}
    plan = frozen.freeze(graph, {'source1': 'spot,value\n001,7\n'}, selected, sources=sources)
    variants = {}
    for path, text in plan['files'].items():
        if not path.endswith('/operator.md'):
            continue
        lines = text.split('\n')
        lines[4] = '说明 <em>原文</em> & ![图](./image.png) [更多](./more)'
        files = {**plan['files'], path: '\n'.join(lines)}
        manifest = frozen._manifest(files)
        variant = dict(files=files, manifest=manifest, capsule_id=frozen._identity(manifest))
        variants[path] = dict(capsule_id=variant['capsule_id'], content=exchange.attachment(_encode(variant))['content'])
    data = dict(historical=previous, historicalFile=exchange.attachment(_encode(previous))['content'], variants=variants)
    return 'const {historical,historicalFile,variants} = ' + json.dumps(data).replace('<', r'\u003c') + ';\n' + PACKAGED_NOTES


@pytest.mark.parametrize("live_studio", [_packaged_notes], indirect=True, ids=["frozen-operator-notes"])
def test_studio_shows_only_packaged_operator_notes(official_library, live_studio, tmp_path, record_property):
    seen = live_studio[0].get(timeout=60)
    assert 'snapshots' in seen, seen
    paths = (tmp_path / 'data/analysis').glob('*/capsules/*/plan.json')
    entries = {p.parent.name: json.loads(p.read_bytes()) for p in paths}
    assert len(entries) == 4 and not list((tmp_path / 'data/analysis').glob('*/capsules/*/runs/*.json'))
    assert seen['commands'].count('analysis.import-capsule') == 2
    assert not {'analysis.submit', 'analysis.delegate', 'analysis.run'}.intersection(seen['commands'])
    stages = [row['stage'] for row in seen['snapshots']]
    assert stages[:3] == ['local', 'archive', 'legacy-inspect'] and stages[7:] == ['saved'] * 4
    assert {row['capsule'] for row in seen['snapshots'][7:]} == entries.keys()
    legacy = seen['snapshots'][2]['capsule']
    original = entries[seen['capsule']]['files']
    assert legacy != seen['capsule']
    edited = set()
    for before, after in ((3, 4), (5, 6)):
        incoming = seen['snapshots'][before]['capsule']
        assert incoming == seen['snapshots'][after]['capsule'] != legacy
        files = entries[incoming]['files']
        assert files.keys() == original.keys()
        path, = [k for k, text in files.items() if text != original[k]]
        assert path.endswith('/operator.md') and '<em>原文</em>' in files[path]
        name = json.loads(files[path.removesuffix('.md') + '.json'])['operator_id']
        assert stages[before:after + 1] == [name + '-inspect', name + '-imported']
        edited.add(name)
    assert edited == {'operonsi-seed.read_table', 'operonsi-seed.to_csv'}
    for row in seen['snapshots']:
        plan = entries[row['capsule']]
        assert 'cap_' + _digest(plan['manifest']) == plan['capsule_id'] == row['capsule']
        assert [s['width'] for s in row['sizes']] == [320, 1280] and max(s['overflow'] for s in row['sizes']) <= 1, row
        current = row['capsule'] != legacy
        evidence = {path: text for path, text in plan['files'].items() if path.endswith('/validation.json')}
        assert len(evidence) == (2 if current else 0) and evidence.keys() == row['evidence'].keys()
        for path, text in evidence.items():
            raw = text.encode()
            assert row['evidence'][path] == dict(bytes=len(raw), sha256=sha256(raw).hexdigest(),
                                                cases=len(json.loads(raw)['cases']))
        nodes = json.loads(plan['files']['graph.json'])['nodes']
        assert {n['operator']['library_version'] for n in nodes} == {official_library[1]['version'] if current else '2.5.0'}
        names = {path for path in plan['files'] if path.endswith('/operator.md')}
        assert row['notes'].keys() == names and len(names) == (2 if current else 0)
        if not names:
            continue
        assert len(nodes) == 3
        readers = [n for n in nodes if n['operator']['operator_id'] == 'operonsi-seed.read_table']
        assert [n['params']['info_columns'] for n in readers] == ['spot', 'spot']
        for path, entry in row['notes'].items():
            text = plan['files'][path]
            # A CSV round trip alone does not establish the spatial meaning of this column.
            assert '| `spot` |' not in text and 'info.spot' not in text
            assert '| `missing_code` | - |' in text
            if entry['operator'] == 'operonsi-seed.to_csv':
                assert '| `transform` | - |' in text and 'CSV omits' in text
            assert len(text.encode()) == entry['bytes']
            assert sha256(text.encode()).hexdigest() == entry['sha256'] == plan['manifest'][path]
    record_property('studio_packaged_notes', json.dumps(dict(
        **_studio_source(live_studio[3], tmp_path), wheel=official_library[1]['sha256'], **seen), ensure_ascii=False))


EXCHANGE = SETUP + r"""
  q('.workflow-node[data-node="input.source1"]').click();
  edit(inspector('[data-input-text]'), """ + json.dumps(CSV) + r""");
""" + CHART + BUILD + FILES + r"""
  const list = () => Array.from(c('job-list').querySelectorAll('[data-run]'), row => row.dataset.run);
  const ready = () => receipt.dataset.state === 'succeeded' && receipt.dataset.capsule === capsule &&
    c('outputs')?.textContent && visible(c('compare-record')) && visible(c('export'));
  const digest = async content => Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',
    typeof content === 'string' ? new TextEncoder().encode(content) : content)),
    byte => byte.toString(16).padStart(2, '0')).join('');
  async function download(id) {
    const archive = id === capsule;
    const link = links().find(a => a.download === id + (archive ? '.opcapsule' : '.json'));
    check(visible(link) && link.href.startsWith('blob:'), 'visible download ' + id);
    const response = await win.fetch(link.href);
    const bytes = new Uint8Array(await response.arrayBuffer());
    check(response.headers.get('content-type') === (archive ? mime : 'application/json') &&
      link.innerText.includes(bytes.length + ' B') && c('downloads').innerText.includes(await digest(bytes)),
      'verified binary download digest and length');
    return archive ? btoa(String.fromCharCode(...bytes)) : new TextDecoder().decode(bytes);
  }
  async function revoked(url) {
    try { await win.fetch(url); } catch (error) { return error.name === 'TypeError'; }
    return false;
  }

  async function readEvidence() {
    const sections = [...dialog.querySelectorAll('.frozen-validation')];
    check(sections.length === 2 && !dialog.querySelector('.frozen-validation-missing'), 'both comparisons packaged');
    sections[0].closest('details').querySelector('summary').click();
    const hashes = {};
    for (const section of sections) {
      const raw = section.querySelector('details'), body = raw.querySelector('.frozen-json');
      const {operator,cases} = JSON.parse(body.textContent);
      const entries = [...section.querySelectorAll('.frozen-comparison')];
      check(!raw.open && !section.innerText.includes(body.textContent) && entries.length === cases.length && entries.every((el,i) =>
        visible(el) && el.innerText.includes(cases[i].reference.implementation) &&
        el.innerText.includes(cases[i].scope) && el.innerText.includes(cases[i].limitations) &&
        el.innerText.includes(String(cases[i].deviation))), 'multiple references and fractional deviations');
      raw.querySelector('summary').click();
      hashes[operator.operator_id] = await digest(body.textContent);
      check(visible(body) && raw.innerText.includes(hashes[operator.operator_id]), 'frozen validation raw bytes');
    }
    return hashes;
  }
  const evidence = await readEvidence();
  press('download-plan');
  await wait('plan-only export', () => links().length === 1);
  const before = await download(capsule), url = links()[0].href;
  check(!calls('submit').length && !list().length, 'preparation does not submit');
  press('retain-forms');
  press('confirm-submit');
  await wait('Alice result', ready);
  const first = receipt.dataset.run;
  check(await revoked(url), 'close invalidated preview download');
  press('export');
  await wait('two separate downloads', () => view('export') && links().length === 2);
  const plan = await download(capsule), reference = await download(first), urls = links().map(a => a.href);
  check(before === plan && list().join() === first && calls('export-capsule').every(call =>
    call.args.format === 'operonsi' && call.args.capsule === capsule), 'unchanged capsule after running');
  press('close-review');
  await logout();
  check(!dialog.open && !dialog.textContent && !list().length &&
    (await Promise.all(urls.map(revoked))).every(Boolean), 'Alice links and queue cleared');
  await login('Bob', 'canvas');
  await wait('Bob workspace', () => visible(operator('table.group')) && !c('reload-jobs').disabled);
  check(!list().length && !revision() && !receipt.textContent && !q('.workflow-node'),
    'no inherited graph, jobs or results');

  const draft = 'bob_draft', raw = '草稿字段,数值\n只在浏览器中,31\n';
  doc.getElementById('canvas-details').click();
  edit(c('graph-id'), draft);
  doc.getElementById('canvas-details').click();
  check(!c('palette').querySelector('[data-add-input]') && !q('.workflow-node'), 'choose a reader first');
  operator('table.group').click();
  inspector('[data-reader-port="csv"] [data-reader-text]').click();
  edit(inspector('[data-input-text]'), raw);
  q('.workflow-node[data-node="n1"]').click();
  check(inspector('[data-connection="csv"]').value === 'input.source1', 'reader port attached');
  edit(inspector('[data-param="group"]'), '草稿字段');
  const node = id => q('.workflow-node[data-node="' + id + '"]');
  function keptDraft() {
    check(!dialog.open && c('graph-id').value === draft && !revision() && visible(c('save')) &&
      c('submit').disabled && c('build').disabled && !node('n2'), 'draft still unsaved');
    node('n1').click();
    check(inspector('[data-param="group"]').value === '草稿字段' &&
      inspector('[data-connection="csv"]').value === 'input.source1', 'draft binding intact');
    node('input.source1').click();
    check(inspector('[data-input-text]').value === raw, 'draft input intact');
  }
  function pick(content, filename) {
    selectFile(content, filename);
    press('read-file');
  }
  const choosePlan = data => pick(fromBase64(data), capsule + '.opcapsule');
  const chooseReference = data => pick(data, first + '.json');
  const retryFile = () => visible(c('read-file')) && canPick() && c('review-note').innerText;
  async function browseEmpty() {
    press('open-capsule');
    await wait('no account plans', () => view('browse') &&
      /暂无|No runnable/.test(c('available-plans').textContent));
    check(!choices().length && c('read-file').disabled && !c('transfer-file').files.length,
      'no plans or stale file selection');
  }
  await browseEmpty();
  selectFile(reference, 'plan.json', true);
  check(!calls('inspect-capsule').length, 'plain JSON stays local');
  pick(reference, 'plan.opcapsule');
  await wait('wrong document rejected', retryFile);
  check(calls('inspect-capsule').length === 1 && !c('import-plan') && !choices().length,
    'reference cannot serve as plan');
  choosePlan(plan);
  await wait('review before import', () => view('inspect') && visible(c('import-plan')));
  check([capsule,saved].every(id => dialog.innerText.includes(id)) && !dialog.textContent.includes('北店') &&
    !c('confirm-submit') && !calls('import-capsule').length, 'verified summary only');
  press('close-review');
  keptDraft();
  drop(q('#canvas'), new win.File([fromBase64(plan)], 'selected.OPCAPSULE'));
  check(view('browse') && canPick() && visible(c('read-file')) && !calls('import-capsule').length &&
    calls('inspect-capsule').length === 2 && c('transfer-file').files[0].name === 'selected.OPCAPSULE',
    'dropping an archive on the canvas selects, but does not send or import it');
  press('read-file');
  await wait('second inspection', () => view('inspect') && visible(c('import-plan')));
  check(JSON.stringify(await readEvidence()) === JSON.stringify(evidence), 'original comparisons before import');
  await observe({lease:'inspected', first, capsule, saved, plan, reference, evidence});
  press('import-plan');
  await wait('imported, awaiting confirmation', preview);
  check(JSON.stringify(await readEvidence()) === JSON.stringify(evidence), 'identical comparisons after import');
  check(c('target').value === 'local' && dialog.innerText.includes(capsule) && !list().length,
    'import neither runs nor edits a graph');
  press('close-review');
  keptDraft();
  press('open-capsule');
  await wait('imported capsule listed', () => view('browse') && choices().length === 1);
  const [entry] = choices();
  check(visible(entry) && entry.dataset.frozen === capsule && entry.innerText.trim(),
    'reopen exact saved plan');
  entry.click();
  await wait('detached preview', preview);
  check([capsule, saved].every(id => dialog.innerText.includes(id)) && c('target').value === 'local' &&
    calls('submit').length === 1 && !list().length, 'still requires explicit confirmation');
  await observe({lease:'imported'});
  press('retain-forms');
  press('confirm-submit');
  await wait('Bob independent execution', ready);
  const second = receipt.dataset.run, output = c('outputs').textContent;
  check(first !== second && list().join() === second, 'only Bob owns this run');
  keptDraft();

  const original = JSON.parse(reference).record;
  async function compare(content, expected) {
    check(view('compare') && !c('comparison') && c('read-file').disabled &&
      !c('transfer-file').files.length, 'fresh comparison dialog');
    chooseReference(content);
    await wait('comparison shown', () => view('comparison') || retryFile());
    check(view('comparison') && [capsule,first,second].every(id => dialog.innerText.includes(id)) &&
      /未经认证|not authenticated/.test(dialog.innerText), 'comparison names both runs; no claim of origin');
    const rows = [...c('comparison').querySelectorAll('details[data-match]')];
    const flags = rows.map(row => row.dataset.match === 'true');
    check(c('comparison').dataset.match === String(expected) && flags.join() === [expected,true,true].join(),
      'individual step and final status');
    const incoming = JSON.parse(content).record;
    for (const [i, row] of rows.entries()) {
      const here = original.steps[i]?.outputs_sha256 || await digest(JSON.stringify(original.result.chart));
      const there = incoming.steps[i]?.outputs_sha256 || await digest(JSON.stringify(incoming.result.chart));
      const summary = row.querySelector('summary');
      if (i < 2) check(summary.innerText.includes(original.steps[i].operator.operator_id) &&
        summary.innerText.includes('tables@' + original.steps[i].operator.library_version), 'step label');
      else check(['chart','n2.svg'].every(name => summary.innerText.includes(name)), 'graph output and source');
      summary.click();
      const pre = row.querySelector('pre');
      check(visible(pre) && pre.innerText.includes(here) && pre.innerText.includes(there), 'both digests');
    }
    const ports = [...c('comparison').querySelectorAll('[data-port-difference]')];
    const note = c('review-note').innerText;
    check(ports.length === (expected ? 0 : 1), 'only changed output ports');
    if (!expected) {
      check(/最终结果一致|Final results match/.test(note) &&
        rows[0].querySelector('summary .changed-ports')?.innerText.includes('groups') &&
        ports[0].dataset.portDifference === 'n1.groups' && ports[0].innerText.includes('n1.groups · json') &&
        ports[0].innerText.includes(await digest(JSON.stringify(original.steps[0].outputs.groups))) &&
        ports[0].innerText.includes(await digest(JSON.stringify(incoming.steps[0].outputs.groups))),
        'name and digests for changed intermediate groups');
    }
    return {flags, note, ports:ports.map(p => p.dataset.portDifference), output:rows.at(-1).querySelector('summary').innerText};
  }
  press('compare-record');
  check(!c('transfer-file').accept.includes('.opcapsule'), 'reference picker only accepts JSON');
  chooseReference('{}');
  await wait('wrong reference rejected', retryFile);
  check(!c('comparison') && view('compare'), 'plan cannot serve as a reference');
  press('close-review');
  press('compare-record');
  const matched = await compare(reference, true);

  // A different intermediate value, with consistent digests and unchanged final chart.
  const external = JSON.parse(reference), step = external.record.steps[0];
  step.outputs.groups[0].group = '南店';
  step.port_sha256.groups = await digest(JSON.stringify(step.outputs.groups));
  step.outputs_sha256 = await digest(JSON.stringify(step.outputs));
  external.sha256 = await digest(JSON.stringify(external.record));
  press('compare-again');
  const changed = await compare(JSON.stringify(external), false);
  press('compare-again');
  const restored = await compare(reference, true);
  check(restored.note === matched.note && restored.note !== changed.note, 'clear stale comparison');
  press('close-review');
  keptDraft();
  check(c('outputs').textContent === output && receipt.dataset.run === second && list().join() === second &&
    !JSON.stringify(trace).includes('只在浏览器中') && !JSON.stringify(trace).includes(draft),
    'comparison leaves result alone and draft stays private');
  check(calls('import-capsule').length === 1 && calls('import-capsule')[0].args.plan === prefix + plan &&
    calls('inspect-capsule').slice(-2).every(row => row.args.plan === prefix + plan) &&
    calls('import-capsule')[0].args.capsule === capsule && calls('save').length === 1 &&
    calls('build').length === 1 && calls('submit').length === 2 && !calls('delegate').length &&
    !calls('run').length && calls('compare').length === 4 &&
    calls('compare').every(call => call.args.capsule === capsule && call.args.run === second),
    'inspect, import, compare never submit');
  await logout();
  await login('Alice', 'canvas');
  await wait('only Alice job restored', () => list().join() === first);
  check(!dialog.open && !dialog.textContent && !page.innerHTML.includes(second) && !q('.workflow-node'),
    'Bob result and draft cleared');
  await observe({second, output, matched, changed, restored, commands:trace.map(row => row.command)});
"""


BROWSE = SETUP + CHART + BUILD + FILES + r"""
  press('download-plan');
  await wait('download original capsule', () => links().length === 1);
  const plan = await (await win.fetch(links()[0].href)).arrayBuffer();
  press('close-review');
  await observe({lease:'prepared', saved, capsule});

  // Delay consumption of real responses, preserving their status, body and ordering at the server.
  const post = win.fetch.bind(win), deferred = new Map();
  function hold(verb) {
    const gate = {};
    deferred.set('analysis.' + verb, gate);
    return gate;
  }
  win.fetch = async (url, init) => {
    const command = url === '/api/execute' && JSON.parse(init.body).command;
    const gate = deferred.get(command);
    if (!gate) return post(url, init);
    deferred.delete(command);
    const response = await post(url, init);
    for (const method of ['json', 'text']) {
      const read = response[method].bind(response);
      response[method] = async () => {
        const body = await read();
        await new Promise(resolve => gate.release = resolve);
        return body;
      };
    }
    return response;
  };
  const loaded = () => view('browse') && choices().length === 2;
  const other = () => choices().find(row => row.dataset.frozen !== capsule);
  const select = () => selectFile(plan, capsule + '.opcapsule');
  const locks = [];
  function assertBusy(phase) {
    check(loaded() && visible(c('close-review')), 'busy dialog remains dismissible: ' + phase);
    const state = {phase, file:locked(c('transfer-file')), read:locked(c('read-file')),
      rows:choices().map(locked)};
    check(state.file && state.read && state.rows.every(Boolean), JSON.stringify(state));
    locks.push(state);
  }
  async function reopen() {
    press('close-review');
    press('open-capsule');
    await wait('fresh browse list', loaded);
    check(canPick() && choices().every(visible) && !c('transfer-file').files.length &&
      c('read-file').disabled && !c('review-note').textContent, 'all usable choices reset');
  }
  async function stale(gate) {
    const picker = c('transfer-file');
    gate.release();
    await new Promise(resolve => win.requestAnimationFrame(() => win.requestAnimationFrame(resolve)));
    check(picker.isConnected && picker === c('transfer-file'), 'old dialog reply ignored');
  }

  const listing = hold('list'), firstFile = hold('inspect-capsule');
  press('open-capsule');
  await wait('waiting for list', () => listing.release && canPick());
  select();
  press('read-file');
  await wait('waiting for file', () => firstFile.release);
  listing.release();
  await wait('late plans', loaded);
  assertBusy('plans arrived during file inspection');
  drop(c('capsule-drop'), new win.File(['{}'], 'ignored.json'));
  check(c('transfer-file').files[0].name === capsule + '.opcapsule', 'ignore drops while verifying');
  const warning = c('available-plans').innerText;
  check(/历史记录不完整，有 1 项无法核验|History is incomplete\. 1 entry could not be verified/.test(warning),
    'one invalid plan reported alongside runnable plans');

  await reopen();
  selectFile('{}', 'invalid.opcapsule');
  press('read-file');
  await wait('invalid file unlocks all choices', () => loaded() && choices().every(visible) &&
    canPick() && visible(c('read-file')) && c('review-note').innerText);
  check(c('transfer-file').files[0].name === 'invalid.opcapsule' && !c('import-plan'), 'failed choice is retryable');
  select();
  const previewGate = hold('preview'), second = other().dataset.frozen;
  other().click();
  await wait('slow workspace preview', () => previewGate.release);
  assertBusy('selected existing plan with file ready');
  await stale(firstFile);
  assertBusy('old inspection returned');
  previewGate.release();
  await wait('selected workspace plan', preview);
  check(dialog.innerText.includes(second) && !dialog.innerText.includes(capsule), 'only selected plan preview');

  await reopen();
  const oldPlan = hold('preview');
  other().click();
  await wait('pending preview', () => oldPlan.release);
  await reopen();
  const newFile = hold('inspect-capsule');
  select();
  press('read-file');
  await wait('file inspection with listed plans', () => newFile.release);
  assertBusy('file selected while plans visible');
  await stale(oldPlan);
  assertBusy('old workspace preview returned');
  newFile.release();
  await wait('inspected original file', () => view('inspect') && visible(c('import-plan')));
  check(dialog.innerText.includes(capsule) && !dialog.innerText.includes(second), 'only current file inspected');
  press('close-review');
  check(!calls('submit').length && !calls('import-capsule').length && !calls('run').length &&
    calls('preview').length === 3 && calls('inspect-capsule').length === 3, 'preview only');
  await observe({second, warning, locks, commands:trace.map(row => row.command)});
"""


@pytest.mark.parametrize("live_studio", [BROWSE], indirect=True, ids=["slow-browse"])
def test_canvas_browse_serializes_file_and_saved_plans(live_studio, tmp_path, record_property):
    observed, resume, accounts, _ = live_studio
    prepared = observed.get(timeout=45)
    assert prepared.get("lease") == "prepared", prepared
    actor, = accounts.list(only="alice")
    workspace = Workspace(tmp_path / "data", actor)
    second = workspace.build(prepared["saved"], json.dumps({"source1": CSV}))["capsule_id"]
    assert second != prepared["capsule"]
    (workspace.capsules / ("cap_" + "0" * 64)).mkdir()
    before = workspace.list()
    assert before["unavailable_count"] == 1 and len(before["capsules"]) == 2
    resume.set()
    done = observed.get(timeout=45)
    assert done.get("second") == second, done
    assert workspace.list() == before and not list((workspace.base / "queue").glob("*.json"))
    record_property("canvas_browse", json.dumps(done, ensure_ascii=False))


@pytest.mark.parametrize("live_studio", [EXCHANGE], indirect=True, ids=["alice-to-bob"])
def test_canvas_offline_exchange_preserves_draft_and_compares_steps(runtime, live_studio, tmp_path, record_property):
    observed, resume, accounts, _ = live_studio

    def workspace(username):
        actor, = accounts.list(only=username)
        return Workspace(tmp_path / "data", actor)

    alice, bob = workspace("alice"), workspace("bob")
    inspected = observed.get(timeout=45)
    assert inspected.get("lease") == "inspected", inspected
    capsule, first = inspected["capsule"], inspected["first"]
    original, imported = alice.capsules / capsule, bob.capsules / capsule
    archive = b64decode(inspected["plan"], validate=True)
    plan, reference = unpack(archive), inspected["reference"].encode()
    assert plan == (original / "plan.json").read_bytes()
    assert reference == (original / "runs" / (first + ".json")).read_bytes()
    files = json.loads(plan)["files"]
    assert [text for name, text in files.items() if name.startswith("inputs/")] == [CSV]
    assert json.loads(files["graph.json"])["outputs"] == {"chart": "n2.svg"}
    validations = {json.loads(text)["operator"]["operator_id"]: sha256(text.encode()).hexdigest()
                   for name, text in files.items() if name.endswith("/validation.json")}
    assert set(validations) == {"chart.bar", "table.group"} and inspected["evidence"] == validations
    assert not imported.exists() and bob.list() == {"graphs": [], "capsules": []}
    resume.set()
    stage = observed.get(timeout=35)
    assert stage == {"lease": "imported"}, stage
    assert (imported / "plan.json").read_bytes() == plan
    saved = dict(capsule_id=capsule, revision=inspected["saved"], runs=[])
    assert bob.list() == dict(graphs=[], capsules=[saved])
    assert not list((bob.base / "queue").glob("*.json"))
    resume.set()
    done = observed.get(timeout=35)
    assert "second" in done, done
    second = done["second"]
    assert first != second and done["matched"]["flags"] == done["restored"]["flags"] == [True, True, True]
    assert done["changed"]["flags"] == [False, True, True]
    assert done["changed"]["ports"] == ["n1.groups"]
    assert done["matched"]["ports"] == done["restored"]["ports"] == []
    assert bob.list() == dict(graphs=[], capsules=[dict(saved, runs=[second])])
    assert alice.list()["capsules"] == [dict(saved, runs=[first])]
    assert (original / "runs" / (first + ".json")).read_bytes() == reference
    assert (original / "plan.json").read_bytes() == (imported / "plan.json").read_bytes() == plan
    record = bob.result(capsule, second)
    assert record == dict(json.loads(reference)["record"], run_id=second)
    assert record["result"] == json.loads(done["output"]) and record["result_sha256"] == _digest(record["result"])
    record_property("canvas_exchange", json.dumps(dict(
        capsule=capsule, revision=saved["revision"], source_run=first, new_run=second, commands=done["commands"],
        archive_sha256=sha256(archive).hexdigest(), archive_bytes=len(archive),
        plan_sha256=sha256(plan).hexdigest(), reference_sha256=sha256(reference).hexdigest(), validations=validations,
        result_sha256=record["result_sha256"], matched=done["matched"], changed=done["changed"],
        restored=done["restored"], draft_preserved=True, import_submitted=False, separate_accounts=True)))


VERIFICATION = SETUP + CHART + BUILD + FILES + r"""
  const api = win.fetch, defects = [
    file => file.bytes++,
    file => file.sha256 = '0'.repeat(64),
    file => file.media_type = 'application/json',
    file => file.encoding = 'utf-8',
    file => file.content = '!' + file.content.slice(1),
    file => file.content = (file.content.startsWith('A') ? 'B' : 'A') + file.content.slice(1),
  ];
  const noteDefects = [
    plan => plan.operators[0].documentation.bytes++,
    plan => plan.operators[0].documentation.sha256 = '0'.repeat(64),
    plan => plan.operators[0].documentation.markdown = '!' + plan.operators[0].documentation.markdown.slice(1),
    plan => delete plan.operators[0].documentation,
    plan => {
      const {documentation} = plan.operators[0];
      plan.files = plan.files.filter(item => item.path !== documentation.path);
      delete plan.operators[0].documentation;
    },
    plan => {
      const [a,b] = plan.operators;
      [a.documentation, b.documentation] = [b.documentation, a.documentation];
    },
  ];
  const digest = async text => Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',
    new TextEncoder().encode(text))), byte => byte.toString(16).padStart(2, '0')).join('');
  // Change only the preview projection to exercise checks beyond the raw file digest.
  const edited = alter => async plan => {
    const file = plan.operators[0].validation, data = JSON.parse(file.json);
    alter(data);
    file.json = JSON.stringify(data);
    file.bytes = new TextEncoder().encode(file.json).length;
    file.sha256 = await digest(file.json);
    Object.assign(plan.files.find(row => row.path === file.path), {bytes:file.bytes,sha256:file.sha256});
    const manifest = Object.fromEntries(plan.files.map(row => [row.path,row.sha256]));
    plan.capsule_id = 'cap_' + await digest(JSON.stringify(manifest));
  };
  const validationDefects = {
    length: plan => plan.operators[0].validation.bytes++,
    digest: plan => plan.operators[0].validation.sha256 = '0'.repeat(64),
    body: plan => {
      const file = plan.operators[0].validation;
      file.json = file.json.replace('scope', 'other');
    },
    missing: plan => delete plan.operators[0].validation,
    partial: plan => {
      const op = plan.operators[0];
      plan.files = plan.files.filter(row => row.path !== op.validation.path);
      delete op.validation;
    },
    swapped: plan => {
      const [a,b] = plan.operators;
      [a.validation,b.validation] = [b.validation,a.validation];
    },
    implementation: plan => plan.operators[0].source_sha256 = '0'.repeat(64),
    declaration: plan => plan.operators[0].metadata_file.sha256 = '0'.repeat(64),
    identity: edited(data => data.operator.library_version = '1.2.0'),
    source: edited(data => data.source_sha256 = '0'.repeat(64)),
    metadata: edited(data => data.metadata_sha256 = '0'.repeat(64)),
    scope: edited(data => delete data.cases[0].scope),
    limits: edited(data => data.cases[0].limitations = ''),
    comparison: edited(data => data.cases = []),
    conclusion: edited(data => data.cases[0].conclusion = 'fail'),
  };
  let defect, previewDefect;
  win.fetch = async (url, init) => {
    const reply = await api(url, init);
    if (url !== '/api/execute') return reply;
    const {command} = JSON.parse(init.body);
    if (command === 'analysis.inspect-capsule' && previewDefect) {
      const body = await reply.json();
      await previewDefect(body.result);
      return win.Response.json(body);
    }
    if (command !== 'analysis.export-capsule' || !defect) return reply;
    const body = await reply.json();
    defect(body.result.files['capsule.opcapsule']);
    return new win.Response(JSON.stringify(body), {headers:{'Content-Type':'application/json'}});
  };
  for (defect of defects) {
    press('download-plan');
    await wait('invalid export', () => !c('downloads').hasAttribute('aria-busy') && visible(c('download-plan')));
    check(!links().length && c('downloads').innerText, 'reject incorrect binary before creating a URL');
  }
  defect = null;
  press('download-plan');
  await wait('valid archive', () => links().length === 1);
  const [link] = links();
  const blob = await (await win.fetch(link.href)).blob();
  check(link.download === capsule + '.opcapsule' && blob.type === mime, 'verified filename');
  link.click();
  press('close-review');
  press('open-capsule');
  const area = c('capsule-drop');
  check(visible(area) && c('transfer-file').accept === '.opcapsule', 'archive-only file picker');
  const file = new win.File([blob], 'first.opcapsule');
  const local = () => !calls('inspect-capsule').length && !calls('import-capsule').length &&
    !calls('submit').length && !calls('run').length;
  drop(area, file);
  check(canPick() && visible(c('read-file')) && local(), 'one file selected locally');
  for (const files of [
      [file,file], [new win.File([], 'empty.opcapsule')], [new win.File(['{}'], 'other.txt')],
      [new win.File(['{}'], 'plan.json')],
      [new win.File([new Uint8Array(8*1024*1024+1)], 'huge.json')]]) {
    drop(area, ...files);
    check(c('read-file').disabled && c('review-note').innerText && local(), 'reject bad drop locally');
  }
  drop(area, new win.File([blob.slice(1)], 'damaged.opcapsule'));
  press('read-file');
  await wait('reject truncated archive', () => canPick() && visible(c('read-file')) && c('review-note').innerText);
  check(view('browse') && !c('import-plan') && !calls('import-capsule').length, 'failed inspection is retryable');
  for (previewDefect of [...noteDefects,...Object.values(validationDefects)]) {
    drop(area, file);
    press('read-file');
    await wait('reject inconsistent packaged file', () => canPick() && visible(c('read-file')) && c('review-note').innerText);
    check(view('browse') && !c('import-plan') && !dialog.querySelector('.frozen-note, .frozen-validation'), 'no partial review');
  }
  previewDefect = null;
  drop(area, file);
  press('read-file');
  await wait('verified', () => view('inspect') && visible(c('import-plan')));
  check(dialog.innerText.includes(capsule) && !c('confirm-submit'), 'inspect without import');
  // Check rendering of ordinary text containing markup and of a failed comparison in an isolated element.
  const sample = JSON.parse(dialog.querySelector('.frozen-json').textContent);
  const literal = '<em>对照</em> & "Reference"';
  Object.assign(sample.cases[0], {scope:literal, conclusion:'fail', tolerance:0, deviation:1});
  const previewText = JSON.stringify(sample, null, 2).replaceAll('\n','\r\n');
  const detached = doc.createElement('div');
  detached.innerHTML = win.frozenValidation({validation:{json:previewText}});
  check(!detached.querySelector('em') && detached.querySelector('dd:nth-last-child(3)').textContent === literal &&
    detached.querySelector('.frozen-json').textContent === previewText &&
    detached.querySelector('[data-conclusion="fail"]').textContent === '未通过', 'plain text and distinct failure label');
  press('close-review');
  const exported = await win.runQuery('analysis.export-capsule', {capsule});
  check(Object.keys(exported.files).join() === 'capsule.opcapsule', 'default export is a single archive');
  press('open-capsule');
  const large = await (await fetch(prefix + largeArchive.content)).blob();
  check(large.size === largeArchive.bytes && large.size > 9 * 1024 * 1024, 'above former archive limit');
  drop(c('capsule-drop'), new win.File([large], 'large.opcapsule'));
  press('read-file');
  await wait('large archive', () => view('inspect') && visible(c('import-plan')));
  check(dialog.innerText.includes(largeArchive.capsule_id) && !calls('import-capsule').length &&
    !calls('submit').length && !calls('run').length && calls('inspect-capsule').length ===
    3 + noteDefects.length + Object.keys(validationDefects).length, 'large archive inspection is read only');
  await observe({capsule, saved, rejected: defects.length, rejectedNoteReplies:noteDefects.length,
    rejectedValidationReplies:Object.keys(validationDefects),
    bytes:blob.size, filename:link.download, largeBytes:large.size, largeCapsule:largeArchive.capsule_id});
"""


def _verification(request):
    graph = _group_graph("group", "value")
    sources = {}
    catalog = _graph_catalog(graph, data=request.getfixturevalue("tmp_path") / "data", building=True, sources=sources)
    csv = "group,value,unused\n" + ("A,2," + ("0123456789" * 1024) + "\n") * 1024
    plan = frozen.freeze(graph, {"csv": csv}, catalog, sources=sources)
    archive = dict(exchange.attachment(_encode(plan), 0), capsule_id=plan["capsule_id"])
    return 'const largeArchive = ' + json.dumps(archive) + ';\n' + VERIFICATION


@pytest.mark.parametrize("live_studio", [_verification], indirect=True, ids=["binary-integrity"])
def test_studio_capsule_download_integrity_archive_only_and_large_file(live_studio, tmp_path, record_property):
    seen = live_studio[0].get(timeout=45)
    assert "filename" in seen, seen
    assert seen["filename"] == seen["capsule"] + ".opcapsule" and seen["rejected"] == 6
    assert seen["largeBytes"] > 9 << 20 and seen["largeCapsule"] != seen["capsule"]
    assert seen["rejectedNoteReplies"] == 6
    assert set(seen["rejectedValidationReplies"]) == {
        "length", "digest", "body", "missing", "partial", "swapped", "implementation", "declaration",
        "identity", "source", "metadata", "scope", "limits", "comparison", "conclusion",
    }
    plan, = (tmp_path / "data/analysis").glob("*/capsules/*/plan.json")
    assert plan.parent.name == seen["capsule"] and not list((plan.parent / "runs").glob("*.json"))
    downloaded = tmp_path / "Downloads" / seen["filename"]
    deadline = time.monotonic() + 10
    while not downloaded.is_file() and time.monotonic() < deadline:
        time.sleep(.05)
    archive = downloaded.read_bytes()
    assert len(archive) == seen["bytes"] and unpack(archive) == plan.read_bytes()
    record_property("binary_verification", json.dumps(dict(**seen, acceptance=False,
                    archive=sha256(archive).hexdigest(), plan=sha256(plan.read_bytes()).hexdigest())))
