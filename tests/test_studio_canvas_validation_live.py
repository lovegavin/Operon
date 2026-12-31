"""Canvas validation and recovery through Chromium under docs/protocol/{graph,capsule}.md."""

from contextlib import contextmanager
from hashlib import sha256
import json
from math import exp

import httpx
import pytest

from test_studio_analysis_live import _studio_ca, live_studio, studio_chrome
from test_studio_canvas_capsule_live import runtime
from test_studio_operator_catalog_live import official_library, tables
from test_fixed_library_package import make_package
from operonsi.libraries import build_library_wheel, install_library
from library_fixtures import _fixture_environment, _measured


@contextmanager
def _alice(url, tmp_path):
    with httpx.Client(base_url=url, trust_env=False, timeout=15, verify=_studio_ca(tmp_path)) as web:
        auth = web.post('/api/auth/login', json={'account': 'alice', 'password': 'Alice-Test-12345'})
        web.headers['Authorization'] = 'Bearer ' + auth.raise_for_status().json()['token']

        def api(verb, **args):
            response = web.post('/api/execute', json={'command': 'analysis.' + verb, 'args': args})
            data = response.raise_for_status().json()
            assert data['ok'], data
            return data['result']

        yield api


DRIVER = r"""/* canvas */
  const win = doc.defaultView, q = selector => doc.querySelector(selector);
  const c = id => q('#canvas-' + id);
  const enabled = el => el?.getClientRects().length && !el.matches(':disabled') && !el.closest('[inert]');
  const menuAction = action => {
    const menu = q('.canvas-edit-menu'), toggle = menu.querySelector('summary');
    if (!menu.open) toggle.click();
    check(enabled(c(action)), 'visible edit menu item ' + action);
    c(action).click();
    if (menu.open) toggle.click();
  };
  const control = selector => c('inspector').querySelector(selector);
  const node = id => q('.workflow-node[data-node="' + id + '"]');
  const op = name => q('#canvas-palette [data-operator="' + name + '"]');
  const raw = () => fileField();
  const param = key => control('[data-param="' + key + '"]');
  const output = key => control('[data-final="' + key + '"]');
  const port = key => control('[data-connection="' + key + '"]');
  const revision = () => c('revision').textContent.trim();
  const edit = (target, text, event = 'input') => {
    check(enabled(target), 'editable field');
    target.value = text;
    check(target.value === text, 'available choice');
    target.dispatchEvent(new win.Event(event, {bubbles:true}));
  };
  const send = win.fetch, saves = [], builds = [];
  win.fetch = async (url, init) => {
    if (url === '/api/execute') {
      const {command,args} = JSON.parse(init.body);
      if (command === 'analysis.save') saves.push(args);
      if (command === 'analysis.build-files' || command === 'analysis.build') builds.push(args);
    }
    return send.call(win, url, init);
  };
  async function perform(action) {
    await wait(action + ' enabled', () => enabled(c(action)) && !c('review-dialog').open);
    c(action).click();
    await wait(action, () => !q('#page-canvas').inert);
  }
  async function saveGraph() {
    await perform('save');
    check(/^[a-f0-9]{64}$/.test(revision()), 'revision saved: ' + c('result').textContent);
    return revision();
  }
  async function build() {
    await perform('build');
    const id = c('result').textContent.trim(), preview = c('review-dialog');
    check(/^cap_[a-f0-9]{64}$/.test(id) && preview.open && preview.dataset.view === 'preview' &&
      preview.innerText.includes(id) && preview.innerText.includes(revision()) && enabled(c('close-review')),
      'capsule built and previewed');
    c('close-review').click();
    check(!preview.open && enabled(c('submit')) && !c('receipt').dataset.run, 'ready but not submitted');
    return id;
  }
  async function group(text = original) {
    op('table.group').click();
    await bindFixture('csv', text);
    check(fileField('csv').value && node('input.source1') && !port('csv'), 'connected by reader');
    edit(param('group'), '门店');
    edit(param('value'), '金额');
    check(!output('groups') && !output('form'), 'reader has no file aliases');
  }
  await wait('enabled canvas', () => enabled(op('table.group')));
  doc.getElementById('canvas-details').click();
  edit(c('graph-id'), 'branch');
  doc.getElementById('canvas-details').click();
  const original = '门店,金额\n旧店,1\n', replacement = '门店,金额\n新店,9\n';
"""


DUPLICATE = DRIVER + r"""
  await group();
  const first = await saveGraph();
  const editor = () => control('[data-params-json]');
  for (const key of ['value', '\\u0076alue']) {
    if (!control('.canvas-advanced').open) control('.canvas-advanced summary').click();
    const invalid = '{"group":"门店","value":"金额","' + key + '":"收入"}';
    edit(editor(), invalid);
    editor().dispatchEvent(new win.Event('change', {bubbles:true}));
    check(!revision() && c('build').disabled && editor().value === invalid, 'keep duplicate draft');
    if (enabled(c('save'))) await perform('save');
    check(saves.length === 1 && !revision(), 'no duplicate sent');
  }
  const label = 'literal "value": 23, { \\ }';
  edit(editor(), JSON.stringify({group:label, value:'金额'}));
  editor().dispatchEvent(new win.Event('change', {bubbles:true}));
  check(param('group').value === label, 'do not treat quoted text as keys');
  await observe({first, saved:await saveGraph(), label});
"""


@pytest.mark.parametrize('live_studio', [DUPLICATE], indirect=True, ids=['duplicate-fields'])
def test_duplicate_json_parameters_cannot_overwrite_a_saved_revision(live_studio, tmp_path):
    observed, _, _, url = live_studio
    seen = observed.get(timeout=35)
    assert 'saved' in seen and seen['saved'] != seen['first'], seen
    with _alice(url, tmp_path) as api:
        assert len(api('list')['graphs']) == 2
        assert api('show', revision=seen['saved'])['graph']['nodes'][0]['params']['group'] == seen['label']


@pytest.fixture
def numeric_library(tmp_path):
    from contextlib import closing
    import sqlite3

    from operonsi.assets import local_files, plan
    from operonsi.capsules import interpreter, validation
    from operonsi.libraries.manifest import operator_declaration

    folder, manifest = make_package(tmp_path)
    manifest['operators'].pop()  # Only the three-output writer is used by these editor tests.
    (folder / 'operators/length.py').unlink()
    manifest['operators'][0].update(inputs={'form': 'form'},
                                    outputs={'rows': 'text', '__proto__': 'text', 'constructor': 'text'})
    (folder / 'operators/count.py').write_text(
        'def run(inputs, params):\n    return {"rows": str(len(inputs["form"]["data"])), '
        '"__proto__": "extra", "constructor": "other"}\n', encoding='utf-8')
    fields = manifest['operators'][0]['parameters']
    fields.update({name: dict(type='number', required=False) for name in ('threshold', 'zero', 'power')})
    fields['__proto__'] = dict(type='integer', required=False)
    (folder / 'library.json').write_text(json.dumps(manifest), encoding='utf-8')
    form = dict(dims=['sample', 'feature'], data=[[2], [3], [5]],
                labels={'sample': {'001': 0, '1': 1, '002': 2}, 'feature': {'value': 0}},
                info={'missing_code': None}, axis_info={})
    with closing(sqlite3.connect(':memory:')) as db:
        db.execute('CREATE TABLE points (value INTEGER)')
        db.executemany('INSERT INTO points VALUES (?)', form['data'])
        count, = db.execute('SELECT CAST(COUNT(*) AS TEXT) FROM points').fetchone()
    expected = {'rows': count, '__proto__': 'extra', 'constructor': 'other'}
    parameters = dict(limit=9007199254740993, threshold=5.0, zero=-0.0, power=1e20)
    entry = 'operators/count.py'
    metadata = operator_declaration(manifest['operators'][0], manifest['library'])
    source = (folder / entry).read_bytes().decode()
    with _fixture_environment(metadata, source) as (env, _):
        observed = interpreter._run(env, (metadata, source), {'form': form}, parameters)
    assert observed == expected
    case = dict(reference=dict(implementation='SQLite COUNT(*)', version=sqlite3.sqlite_version),
                input=dict(source='Three labelled synthetic integer measurements', form=form),
                parameters=parameters, expected=expected, observed=observed, metric='exact',
                tolerance=0, deviation=0, scope='Decimal row count and two fixed text outputs.',
                limitations='The editor accepts numeric parameters this fixture does not use for the count.')
    target = _measured(folder, entry, metadata, case)
    assets = [local_files._entry(asset, asset['mount']) for asset in metadata['assets']]
    document = plan.finalize_plan({'schema': 'asset-plan', 'entries': assets,
                                   'source': {'type': 'operator', 'operator': metadata['operator_id']}})
    (target / 'asset-plan.json').write_bytes(validation.canonical(document))
    install_library(tmp_path / 'data', build_library_wheel(folder))


NUMERIC = DRIVER + r"""
  await group();
  op('prices.count').click();
  edit(port('form'), 'n1.form', 'change');
  edit(output('rows'), 'counts');
  const huge = '1000000000000000000001', larger = '9'.repeat(320);
  const editor = () => control('[data-params-json]');
  check(!output('__proto__').value && !output('constructor').value, 'no inherited output names');
  edit(output('__proto__'), 'extra,again');
  edit(param('limit'), huge);
  edit(param('threshold'), '5.0');
  edit(param('zero'), '-0.0');
  edit(param('power'), '1e20');
  edit(param('__proto__'), larger);
  check([huge, larger, '5.0', '-0.0', '1e20'].every(x => editor().value.includes(x)), 'literal JSON');
  const first = await saveGraph();
  c('open').click();
  const load = () => q('[data-canvas-graph-load="' + first + '"]');
  await wait('revision row', () => enabled(load()));
  load().click();
  await wait('reloaded', () => !q('#page-canvas').inert && !c('saved-pool').matches(':popover-open'));
  node('n2').click();
  check(param('limit').value === huge && param('threshold').value === '5.0' &&
    param('zero').value === '-0.0' && param('__proto__').value === larger, 'exact fields on reload');
  check(output('__proto__').value.split(/,\s*/).sort().join() === 'again,extra', 'keep both output aliases');
  check((await saveGraph()) === first, 'resave must not change revision');
  edit(param('threshold'), '5');
  check(!revision(), 'integer is not identical to float');
  menuAction('undo');
  check(revision() === first, 'undo restores saved float and other exact numbers');
  menuAction('redo');
  node('n2').click();
  check(!revision() && param('threshold').value === '5', 'redo restores integer');
  check(!output('constructor').value && output('__proto__').value.includes('extra'), 'output aliases after redo');
  const second = await saveGraph();
  for (const [field, invalid] of [['limit','5.0'], ['threshold','1e'], ['threshold','1e999']]) {
    edit(param(field), invalid);
    check(!param(field).validity.valid && c('save').disabled && !revision(), 'reject ' + invalid);
    node('input.source1').click();
    node('n2').click();
    check(param(field).value === invalid && !param(field).validity.valid, 'keep incomplete number');
    edit(param(field), field === 'limit' ? huge : '5');
    check(revision() === second && enabled(c('save')), 'corrected field');
  }
  control('.canvas-advanced summary').click();
  edit(editor(), '{"limit":9007199254740993,"threshold":5.0,"zero":-0.0,"power":1e20}');
  editor().dispatchEvent(new win.Event('change', {bubbles:true}));
  check(param('limit').value === '9007199254740993', 'from advanced editor');
  edit(output('rows'), 'renamed');
  await observe({first, second, third:await saveGraph()});
"""


@pytest.mark.parametrize('live_studio', [NUMERIC], indirect=True, ids=['numbers'])
def test_exact_number_fields_and_revision_identity(numeric_library, live_studio, record_property, tmp_path):
    observed, _, _, url = live_studio
    seen = observed.get(timeout=45)
    assert 'third' in seen and len(set(seen.values())) == 3, seen
    with _alice(url, tmp_path) as api:
        assert len(api('list')['graphs']) == 3
        for stage in ('first', 'second', 'third'):
            doc = api('show', revision=seen[stage])['graph']
            alias = 'renamed' if stage == 'third' else 'counts'
            assert doc['outputs'] == {alias: 'n2.rows', 'extra': 'n2.__proto__', 'again': 'n2.__proto__'}
            params = doc['nodes'][1]['params']
            expected = dict(limit=9007199254740993, threshold=5.0, zero=-0.0, power=1e20)
            if stage != 'third':
                expected.update(limit=1000000000000000000001, __proto__=int('9' * 320))
            if stage == 'second':
                expected['threshold'] = 5
            assert json.dumps(params, sort_keys=True) == json.dumps(expected, sort_keys=True)
    record_property('revisions', json.dumps(seen))


NUMERIC_LOSS = DRIVER + r"""
  await group();
  op('prices.count').click();
  edit(port('form'), 'n1.form', 'change');
  edit(output('rows'), 'counts');
  const editor = () => control('[data-params-json]');
  const rejected = ['1e-500','-1e-500','9007199254740993.0','1.00000000000000001','1e999'];
  for (const token of rejected) {
    edit(param('threshold'), token);
    check(!param('threshold').validity.valid && c('save').disabled && editor().disabled, 'field ' + token);
  }
  edit(param('threshold'), '5e-324');
  check(param('threshold').validity.valid && enabled(c('save')), 'minimum subnormal');
  control('.canvas-advanced summary').click();
  for (const token of rejected) {
    const draft = '{"threshold":' + token + '}';
    edit(editor(), draft);
    editor().dispatchEvent(new win.Event('change', {bubbles:true}));
    check(editor().value === draft && c('save').disabled && !revision(), 'draft ' + token);
  }
  check(!saves.length, 'no rounded number sent');
  edit(editor(), '{"threshold":5e-324,"power":-120.00E-2,"zero":-0e-500}');
  editor().dispatchEvent(new win.Event('change', {bubbles:true}));
  const first = await saveGraph();
  edit(param('threshold'), '1.25');
  const originalFetch = win.fetch;
  win.fetch = async (url, init) => {
    const response = await originalFetch(url, init);
    if (url !== '/api/execute' || JSON.parse(init.body).command !== 'analysis.save') return response;
    const text = (await response.text()).replace(/"threshold":\s*1\.25/, '"threshold":1.5');
    return new win.Response(text, {headers:{'Content-Type':'application/json'}});
  };
  await perform('save');
  check(!revision() && c('build').disabled && param('threshold').value === '1.25', 'mismatched receipt');
  await observe({first, rejected, requests:saves.length});
"""


@pytest.mark.parametrize('live_studio', [NUMERIC_LOSS], indirect=True, ids=['numeric-loss'])
def test_numbers_that_would_change_are_not_marked_saved(numeric_library, live_studio, record_property, tmp_path):
    observed, _, _, url = live_studio
    seen = observed.get(timeout=45)
    assert seen.get('requests') == 2, seen
    with _alice(url, tmp_path) as api:
        assert len(api('list')['graphs']) == 2
        params = api('show', revision=seen['first'])['graph']['nodes'][1]['params']
        assert json.dumps(params, sort_keys=True) == '{"power": -1.2, "threshold": 5e-324, "zero": -0.0}'
    record_property('rejected_numbers', json.dumps(seen))


HEADERLESS = DRIVER + r"""
  op('operonsi-seed.read_table').click();
  await bindFixture('text', '001,2\n1,8\n001,4\n');
  check(!output('form'), 'reader Form is only a connection');
  check(param('format').tagName === 'SELECT' && param('format').value === '' &&
    param('format').selectedOptions[0].disabled && c('inspector').innerText.includes('001'),
    'format requires a choice and identifiers have a hint');
  check([...param('format').options].slice(1).map(o => o.value).join() ===
    'csv_header,csv_no_header,tsv_header,tsv_no_header,json', 'declared layouts');
  if (enabled(c('save'))) await perform('save');
  check(saves.length === 0 && builds.length === 0 && c('result').textContent.includes('表头'),
    'no implicit header and a table-specific hint');
  edit(param('format'), 'csv_no_header');
  edit(param('column_names'), 'batch,value');
  edit(param('info_columns'), 'batch');
  const saved = await saveGraph(), capsule = await build();
  await observe({saved, capsule});
"""


@pytest.mark.parametrize('live_studio', [HEADERLESS], indirect=True, ids=['headerless'])
def test_canvas_reader_requires_layout_and_keeps_text_ids(runtime, official_library, live_studio, record_property, tmp_path):
    observed, _, _, url = live_studio
    seen = observed.get(timeout=45)
    assert 'capsule' in seen, seen
    with _alice(url, tmp_path) as api:
        node, = api('show', revision=seen['saved'])['graph']['nodes']
        assert node['params'] == {'format': 'csv_no_header', 'column_names': 'batch,value',
                                  'info_columns': 'batch'}
        run = api('run', capsule=seen['capsule'], retain_forms=True)
    assert run['result'] == {}
    form = run['steps'][0]['outputs']['form']
    assert form['data'] == [[2], [8], [4]] and form['info']['batch'] == ['001', '1', '001']
    record_property('headerless_canvas', json.dumps(dict(**seen, result=run['result_sha256'])))


TRANSFORMS = DRIVER + r"""
  const choose = key => q('#canvas-sources [data-source="' + key + '"]').click();
  const language = async lang => {
    if (q('#lang').value === lang) return;
    await workspacePage('preferences');
    edit(q('#lang'), lang, 'change');
    await workspacePage('canvas');
    await wait('translated inspector', () => enabled(op('operonsi-seed.impute')) && enabled(param('method')));
  };
  choose('reader');
  op('operonsi-seed.read_table').click();
  await bindFixture('text', '001,2,10\n1,,8\n002,4,6\n2,4,4\n003,10,2\n');
  edit(param('format'), 'csv_no_header');
  edit(param('column_names'), 'id,x,y');
  edit(param('info_columns'), 'id');
  choose('compute');
  op('operonsi-seed.impute').click();
  edit(port('form'), 'n1.form', 'change');
  edit(param('dim'), 'feature');
  check(!output('summary'), 'imputation summary is a log entry');
  const methods = {}, errors = {};
  for (const lang of ['zh','en']) {
    await language(lang);
    const method = param('method');
    check(method.required && method.value === '' && method.selectedOptions[0].disabled &&
      !method.selectedOptions[0].text.includes('format'), 'no implicit imputation method');
    methods[lang] = [...method.options].slice(1).map(option => [option.value, option.text]);
    await perform('save');
    errors[lang] = c('result').textContent;
    check(!saves.length && !builds.length && errors[lang].includes('method') &&
      !/header|表头/i.test(errors[lang]), 'method failure names its field');
  }
  edit(param('method'), 'median');
  await language('zh');
  check(param('method').value === 'median' && param('dim').value === 'feature',
    'language switch preserves both method and dimension');
  op('operonsi-seed.min_max_scale').click();
  edit(port('form'), 'n2.form', 'change');
  check(param('dim').closest('label').innerText.includes('sample 可按列计算'), 'column scaling hint');
  edit(param('dim'), 'sample');
  op('operonsi-seed.softmax').click();
  edit(port('form'), 'n3.form', 'change');
  check(param('dim').closest('label').innerText.includes('默认 feature 按行计算'), 'default row normalization hint');
  choose('writer');
  op('operonsi-seed.to_csv').click();
  edit(port('form'), 'n4.form', 'change');
  edit(output('csv'), 'probabilities');
  const saved = await saveGraph();
  await perform('build');
  const capsule = c('result').textContent.trim();
  await wait('ready', () => enabled(c('confirm-submit')));
  c('retain-forms').click();
  c('confirm-submit').click();
  const card = () => q('#canvas-output-cards [data-output="probabilities"]');
  await wait('finished', () => enabled(card()));
  card().click();
  c('prepare-output').click();
  const link = () => q('#canvas-downloads a[download="result.csv"]');
  await wait('CSV output', () => enabled(link()));
  const csv = await (await win.fetch(link().href)).text();
  const ids = [...q('.csv-preview table').rows].map(row => row.cells[2].innerText);
  check(saves.length === 1 && builds.length === 1, 'only valid graph saved and built');
  await observe({saved,capsule,run:c('receipt').dataset.run,methods,errors,csv,ids});
"""


@pytest.mark.parametrize('live_studio', [TRANSFORMS], indirect=True, ids=['transform-writer'])
def test_canvas_transform_choices_and_csv(runtime, official_library, live_studio, tmp_path, record_property):
    seen = live_studio[0].get(timeout=45)
    assert 'csv' in seen, seen
    assert seen['methods'] == {
        'zh': [['median', '中位数'], ['mean', '均值'], ['min', '全表最小值乘以倍率']],
        'en': [['median', 'Median'], ['mean', 'Mean'], ['min', 'Global minimum times scale']],
    }
    path, = (tmp_path / 'data/analysis').glob('*/capsules/*/runs/*.json')
    record = json.loads(path.read_bytes())['record']
    assert record['run_id'] == seen['run'] and record['capsule_id'] == seen['capsule']
    assert record['revision'] == seen['saved'] and record['status'] == 'succeeded'
    steps = record['steps']
    assert [step['operator'] for step in steps] == [
        dict(library_id='operonsi-seed', library_version=official_library[1]['version'],
             operator_id='operonsi-seed.' + name)
        for name in ('read_table', 'impute', 'min_max_scale', 'softmax', 'to_csv')]
    ids = ['001', '1', '002', '2', '003']
    assert seen['ids'] == ['id', *ids]
    original, filled, scaled, probabilities = [step['outputs']['form'] for step in steps[:-1]]
    assert all(form['info']['id'] == ids for form in (original, filled, scaled, probabilities))
    assert original['data'][1] == [None, 8] and filled['data'][1] == [4, 8]
    assert record['result'].keys() == {'probabilities'}
    summary = steps[1]['outputs']['summary']
    assert summary['method'] == 'median' and summary['n_imputed'] == 1
    assert scaled['data'] == [[0, 1], [.25, .75], [.25, .5], [.25, .25], [1, 0]]
    lines = ['x,y,id']
    for key, (x, y), (p, q) in zip(ids, scaled['data'], probabilities['data'], strict=True):
        expected = 1 / (1 + exp(y - x))
        assert (p, q) == pytest.approx((expected, 1 - expected), abs=5e-8)
        lines.append(f'{p},{q},{key}')
    assert seen['csv'] == record['result']['probabilities'] == '\r\n'.join(lines) + '\r\n'
    record_property('canvas_transforms', json.dumps(dict(
        **seen, result_sha256=record['result_sha256'], wheel=official_library[1]['sha256'], acceptance=False)))


WRITER_PREVIEW = DRIVER + r"""
  const choose = key => q('#canvas-sources [data-source="' + key + '"]').click();
  const card = key => q('#canvas-output-cards [data-output="' + key + '"]');
  const link = () => q('#canvas-downloads a[download="result.csv"]');
  choose('reader');
  op('operonsi-seed.read_table').click();
  await bindFixture('text', '001,2,甲\n1,,"西,""侧""\n乙"\n1,3,<b>原文</b>\n001,4,=1+2\n');
  edit(param('format'), 'csv_no_header');
  edit(param('column_names'), 'id,value,note');
  edit(param('info_columns'), 'id,note');
  check(!output('form'), 'no final output name for a Form');
  choose('writer');
  op('operonsi-seed.to_csv').click();
  edit(port('form'), 'n1.form', 'change');
  edit(output('csv'), 'result_table');
  const saved = await saveGraph();
  await perform('build');
  const capsule = c('result').textContent.trim();
  await wait('ready', () => enabled(c('confirm-submit')));
  c('retain-forms').click();
  c('confirm-submit').click();
  await wait('successful completion', () => enabled(card('result_table')));
  const run = c('receipt').dataset.run, expected = JSON.parse(c('outputs').textContent).result_table;
  const read = win.fetch, calls = [];
  let damage, release;
  win.fetch = async (url, init) => {
    const reply = await read.call(win, url, init);
    if (url !== '/api/execute') return reply;
    const {command,args} = JSON.parse(init.body);
    if (command.startsWith('analysis.') && !['analysis.jobs', 'analysis.status'].includes(command)) calls.push({command,args});
    if (command !== 'analysis.export' || !damage) return reply;
    const doc = await reply.json();
    await damage(doc.result, doc.result.files['result.csv']);
    return win.Response.json(doc);
  };
  q('#canvas-log-cards [data-source="n1.form"]').click();
  check(!c('downloads') && !q('.csv-preview'), 'no writer controls on an ordinary Form');
  c('close-review').click();
  damage = () => new Promise(done => { release = done; });
  card('result_table').click();
  check(!calls.length, 'preview does not start a transfer');
  c('prepare-output').click();
  await wait('export held', () => release);
  c('close-review').click();
  q('#canvas-log-cards [data-source="n1.form"]').click();
  release();
  await new Promise(done => setTimeout(done, 60));
  check(!link() && !c('downloads') && c('review-title').textContent === 'form', 'no late link in new dialog');
  c('close-review').click();
  const invalid = [(doc, file) => file.sha256 = '0'.repeat(64), doc => doc.output = 'other',
    doc => doc.run_id = 'run_' + '0'.repeat(32), doc => doc.result_sha256 = '0'.repeat(64),
    doc => doc.files.extra = doc.files['result.csv'], async (doc,file) => {
      file.content = 'different\r\n12\r\n';
      const bytes = new TextEncoder().encode(file.content);
      file.bytes = bytes.length;
      file.sha256 = Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256', bytes)),
        x => x.toString(16).padStart(2,'0')).join('');
    }];
  for (const corrupt of invalid) {
    damage = corrupt;
    if (!c('review-dialog').open) card('result_table').click();
    c('prepare-output').click();
    await wait('refused export', () => enabled(c('prepare-output')));
    check(!link() && c('downloads').innerText.includes('核验失败'), 'no mismatched CSV download');
  }
  damage = null;
  c('prepare-output').click();
  await wait('retry verified download', link);
  const table = q('#canvas-output-view .csv-preview table');
  check(enabled(table) && !table.querySelector('b, img, a, input'), 'inert, visible table');
  const cells = [...table.rows].map(row => [...row.cells].map(cell => cell.innerText));
  check(!q('#canvas-output-view details').open, 'source folded by default');
  q('#canvas-output-view summary').click();
  const source = q('#canvas-output-view pre');
  const url = link().href;
  const response = await win.fetch(url);
  check(enabled(source) && source.textContent === expected && await response.text() === expected &&
    response.headers.get('content-type') === 'text/csv', 'original CRLF and UTF-8 preserved');
  c('close-review').click();
  check(await win.fetch(url).then(() => false, () => true), 'URL revoked');
  check(calls.length === invalid.length + 2 && calls.every(({command,args}) => command === 'analysis.export' &&
    args.run === run && args.capsule === capsule && args.output === 'result_table'), 'only read exact writer output');
  await observe({saved,capsule,run,cells,expected,rejected:invalid.length});
"""


@pytest.mark.parametrize('live_studio', [WRITER_PREVIEW], indirect=True, ids=['writer-preview'])
def test_verified_csv_preview_and_download_without_resubmission(runtime, official_library, live_studio, tmp_path, record_property):
    seen = live_studio[0].get(timeout=45)
    assert 'cells' in seen, seen
    assert seen['cells'] == [['value', 'id', 'note'], ['2.0', '001', '甲'], ['', '1', '西,"侧"\n乙'],
                             ['3.0', '1', '<b>原文</b>'], ['4.0', '001', '=1+2']]
    path, = (tmp_path / 'data/analysis').glob('*/capsules/*/runs/*.json')
    record = json.loads(path.read_bytes())['record']
    assert record['run_id'] == seen['run'] and record['capsule_id'] == seen['capsule']
    assert record['result']['result_table'] == seen['expected']
    assert record['revision'] == seen['saved'] and seen['rejected'] == 6
    record_property('writer_preview', json.dumps(dict(**seen, acceptance=False)))


NUMERIC_PREVIEW = DRIVER + r"""
  op('operonsi-seed.read_table').click();
  await bindFixture('text', original);
  edit(param('format'), 'csv_header');
  edit(param('columns'), '金额');
  op('operonsi-seed.scale_features').click();
  edit(port('form'), 'n1.form', 'change');
  check(!output('form'), 'no naming of intermediate Forms');
  edit(param('dim'), 'sample');
  edit(param('max_value'), '5.0');
  const saved = await saveGraph();
  await perform('build');
  const dialog = c('review-dialog'), capsule = c('result').textContent.trim();
  const exact = () => [...dialog.querySelectorAll('pre')].some(pre =>
    /"max_value":\s*5\.0\b/.test(pre.textContent));
  check(dialog.open && dialog.dataset.view === 'preview' && exact(), 'preview shows the frozen float');
  c('download-plan').click();
  const picker = () => q('.personal-picker[open]');
  const path = '~/capsules/' + capsule + '.opcapsule';
  await wait('personal destination', () => enabled(picker()?.querySelector('[data-accept]')));
  check(picker().querySelector('code').textContent + picker().querySelector('[data-name]').value === path, 'single-file capsule');
  picker().querySelector('[data-accept]').click();
  await wait('saved to personal workspace', () => c('downloads').textContent.includes(path) && enabled(c('download-plan')));
  const digest = c('downloads').textContent.match(/SHA-256\s+([a-f0-9]{64})/)[1];
  c('close-review').click();
  node('n2').click();
  edit(param('max_value'), '5');
  check(!revision() && c('build').disabled && c('submit').disabled, 'stale plan discarded');
  menuAction('undo');
  check(revision() === saved && c('submit').disabled, 'undo restores revision, not a pending submission');
  c('open-capsule').click();
  await selectImport(c('transfer-file'), path);
  c('read-file').click();
  await wait('inspect', () => dialog.dataset.view === 'inspect');
  check(exact() && !c('confirm-submit'), 'offline import review shows the same numeric type');
  await observe({saved, capsule, digest});
"""


@pytest.mark.parametrize('live_studio', [NUMERIC_PREVIEW], indirect=True, ids=['numeric-preview'])
def test_exact_parameter_in_preview_and_capsule_review(official_library, live_studio, tmp_path, record_property):
    seen = live_studio[0].get(timeout=45)
    assert 'capsule' in seen, seen
    plan, = (tmp_path / 'data/analysis').glob('*/capsules/*/plan.json')
    assert plan.parent.name == seen['capsule']
    archive, = (tmp_path / 'data/workspaces').glob('*/capsules/*.opcapsule')
    assert sha256(archive.read_bytes()).hexdigest() == seen['digest']
    document = json.loads(plan.read_bytes())
    assert document['manifest']['graph.json'] == seen['saved']
    scale = json.loads(document['files']['graph.json'])['nodes'][1]
    value = scale['params']['max_value']
    assert type(value) is float and value == 5.0
    assert not list((plan.parent / 'runs').glob('*.json'))
    record_property('frozen_numeric_parameter', json.dumps(dict(**seen, value=value)))


UNDO = DRIVER + r"""
  await group();
  const saved = await saveGraph();
  check(!c('build').disabled, 'original ready');
  if (clearAll) menuAction('clear');
  else node('input.source1').querySelector('[data-remove]').click();
  check(!node('input.source1') && c('build').disabled, 'removed old input');
  if (clearAll) op('table.group').click();
  else node('n1').click();
  check(!raw().value, 'new input starts empty');
  const changedFile = await bindFixture('csv', replacement);
  menuAction('undo');
  check(!node('input.source1'), 'undo replacement input');
  if (clearAll) menuAction('undo');
  menuAction('undo');
  check(node('input.source1') && node('n1') && revision() === saved, 'restore original graph');
  node('input.source1').click();
  check(raw().value !== changedFile && (!raw().value || raw().value === saves[0].files.source1.path),
    'undo must never attach the new input to the original node');
  menuAction('redo');
  if (clearAll) menuAction('redo');
  menuAction('redo');
  node('input.source1').click();
  check(raw().value === changedFile, 'redo must not attach old input to the new node');
  menuAction('undo');
  if (clearAll) menuAction('undo');
  menuAction('undo');
  node('input.source1').click();
  if (!raw().value) await bindFixture('',original);
  if (!revision()) check(await saveGraph() === saved, 'preserve graph after rebinding');
  const capsule = await build();
  check(builds.length === 1 && !!builds[0].binding_sha256 && !builds[0].inputs,
    'build after deliberate input confirmation');
  await observe({capsule, saved});
"""


@pytest.mark.parametrize('live_studio', ['const clearAll = ' + flag + ';\n' + UNDO for flag in ('false', 'true')],
                         indirect=True, ids=['remove-node', 'clear-canvas'])
def test_undo_does_not_reuse_replacement_file_under_same_input_name(live_studio, tmp_path):
    observed = live_studio[0].get(timeout=35)
    assert 'capsule' in observed, observed
    plan, = (tmp_path / 'data/analysis').glob('*/capsules/*/plan.json')
    assert plan.parent.name == observed['capsule']
    files = json.loads(plan.read_bytes())['files']
    assert '门店,金额\n旧店,1\n' in files.values() and '新店' not in plan.read_text(encoding='utf-8')


LINKS = DRIVER + r"""
  const choose = key => node(key).click();
  const connect = (source, target) => {
    const out = node(source).querySelector('.port-out'), into = node(target).querySelector('.port-in');
    check(out && into, 'connectable nodes');
    for (const [type, el] of [['mousedown', out], ['mousemove', into], ['mouseup', into]]) {
      const rect = el.getBoundingClientRect();
      el.dispatchEvent(new win.MouseEvent(type, {bubbles:true, cancelable:true, buttons:type === 'mouseup' ? 0 : 1,
        clientX:rect.left + rect.width / 2, clientY:rect.top + rect.height / 2}));
    }
  };
  const edges = () => c('edges').querySelectorAll('path.canvas-edge').length;
  const choices = key => [...port(key).options].map(row => row.value).filter(Boolean);
"""


RENAME = LINKS + r"""
  const id = () => control('[data-node-id]');
  const rename = key => edit(id(), key);
  op('table.group').click();
  const changedFile = await bindFixture('csv', replacement);
  choose('input.source1');
  check(!control('input[type=file]') && enabled(control('[data-server-input]')), 'server input only');
  rename('source');
  check(raw().value === changedFile, 'raw data follows renamed input');
  choose('n1');
  check(node('input.source') && fileField('csv').value === changedFile, 'renamed edge');
  edit(param('group'), '门店');
  edit(param('value'), '金额');
  check(!output('groups'), 'log has no file name');
  op('chart.bar').click();
  edit(port('groups'), 'n1.form', 'change');
  edit(output('svg'), 'chart');
  const before = await saveGraph(), old = await build();
  choose('n1');
  for (const invalid of ['input','-x','a.b','n2','']) {
    rename(invalid);
    check(!id().validity.valid && node('n1') && c('save').disabled &&
          c('submit').disabled && !revision() && edges() === 2, 'reject ID: ' + invalid);
  }
  rename('summary');
  check(node('summary') && !node('n1') && edges() === 2 && !revision(), 'rename in place');
  menuAction('undo');
  check(node('n1') && revision() === before && c('submit').disabled, 'undo without stale plan');
  menuAction('redo');
  choose('n2');
  check(port('groups').value === 'summary.form', 'outgoing edge migrated');
  choose('input.source');
  rename('measurements');
  menuAction('undo');
  choose('input.source');
  check(raw().value === changedFile, 'raw input on undo');
  menuAction('redo');
  choose('input.measurements');
  check(raw().value === changedFile, 'raw input on redo');
  choose('summary');
  check(node('input.measurements') && fileField('csv').value === changedFile, 'raw after rename');
  choose('n2');
  check(output('svg').value === 'chart', 'writer alias after rename');
  const saved = await saveGraph(), capsule = await build();
  check(old !== capsule && before !== saved, 'new revision and plan');
  await observe({old, capsule, saved});
"""


@pytest.mark.parametrize('live_studio', [RENAME], indirect=True, ids=['connected-ids'])
def test_rename_keeps_inputs_connections_and_final_outputs(runtime, live_studio, tmp_path):
    observed, _, _, url = live_studio
    seen = observed.get(timeout=45)
    assert 'capsule' in seen, seen
    with _alice(url, tmp_path) as api:
        records = [api('run', capsule=seen[key]) for key in ['old', 'capsule']]
    assert records[0]['result'] == records[1]['result']
    assert records[1]['steps'][0]['outputs']['groups'][0]['group'] == '新店'
    assert records[1]['result'].keys() == {'chart'}
    assert [step['id'] for step in records[1]['steps']] == ['summary', 'n2']


OPTIONAL = LINKS + r"""
  const id = () => control('[data-node-id]');
  const params = () => JSON.parse(control('[data-params-json]').value);
  const unset = key => control('[data-unset="' + key + '"]');
  op('operonsi-seed.read_table').click();
  await bindFixture('text', original);
  op('operonsi-seed.read_table').click();
  await bindFixture('text', replacement);
  choose('input.source2');
  edit(id(), 'source1');
  check(!id().validity.valid && node('input.source2'), 'duplicate raw ID');
  choose('input.source1');
  edit(id(), 'first');
  choose('input.source2');
  check(control('[data-id-error]').checkVisibility(), 'confirmation required when conflict disappears');
  id().dispatchEvent(new win.KeyboardEvent('keydown', {key:'Enter', bubbles:true}));
  check(node('input.source1') && node('input.first') && !node('input.source2'), 'apply available ID');
  choose('n1');
  edit(param('columns'), '金额');
  edit(param('columns'), '');
  check(params().columns === '' && enabled(unset('columns')), 'explicit empty string');
  unset('columns').click();
  check(!Object.hasOwn(params(), 'columns') && unset('columns').disabled, 'omit optional string');
  op('operonsi-seed.rank_transform').click();
  const key = 'normal_score';
  check(!Object.hasOwn(params(), key) && unset(key).disabled, 'omitted flag');
  for (const expected of [true,false]) {
    param(key).click();
    check(params()[key] === expected && enabled(unset(key)), 'explicit boolean');
  }
  unset(key).click();
  check(!Object.hasOwn(params(), key) && unset(key).disabled, 'restore omitted flag');
  node('n1').querySelector('.node-body').dispatchEvent(
    new win.KeyboardEvent('keydown', {key:'Enter', bubbles:true}));
  check(doc.activeElement === id() && id().value === 'n1', 'keyboard selection');
  await observe({selected:id().value, params:params()});
"""


@pytest.mark.parametrize('live_studio', [OPTIONAL], indirect=True, ids=['unset'])
def test_canvas_unset_distinguishes_omitted_values_from_empty_and_false(official_library, live_studio):
    seen = live_studio[0].get(timeout=40)
    assert seen == {'selected': 'n1', 'params': {}}


FORM_LINKS = LINKS + r"""
  await group('门店,金额\n甲,1\n乙,2\n丙,3\n');
  op('operonsi-seed.read_table').click();
  edit(param('format'), 'csv_header');
  dragInput('input.source1','n2','text');
  edit(param('columns'), '金额');
  op('operonsi-seed.describe').click();
  edit(port('form'), 'n2.form', 'change');
  check(!output('summary') && !node('n3').querySelector('[data-port="summary"]'), 'summary has no connector');
  edit(c('search'), 'operonsi-seed.zscore');
  op('operonsi-seed.zscore').click();
  edit(param('dim'), 'sample');
  check(!output('form'), 'no naming of intermediate Forms');
  check(choices('form').join() === 'n1.form,n2.form,n3.form', 'exclude JSON logs and raw text');
  connect('n2', 'n4');
  check(edges() === 4 && port('form').value === 'n2.form', 'drag Form to Form');
  connect('input.source1', 'n4');
  check(edges() === 4 && port('form').value === 'n2.form' && c('status').textContent.includes('类型'),
    'reject raw file and preserve previous Form connection');
  connect('n3', 'n4');
  choose('n3');
  connect('n4', 'n3');
  check(edges() === 4 && port('form').value === 'n2.form' && c('status').textContent.includes('环路'),
    'reject Form cycle and retain the input');
  choose('n4');
  connect('n2', 'n4');
  const saved = await saveGraph(), capsule = await build();
  c('open').click();
  const load = () => q('#canvas-saved-rows [data-canvas-graph-load="' + saved + '"]');
  await wait('select saved graph', () => enabled(load()));
  load().click();
  await wait('reload graph', () => !q('#page-canvas').inert && revision() === saved);
  choose('n4');
  check(revision() === saved && choices('form').join() === 'n1.form,n2.form,n3.form' &&
    port('form').value === 'n2.form', 'restored typed binding');
  await observe({saved, capsule, choices:choices('form')});
"""


@pytest.mark.parametrize('live_studio', [FORM_LINKS], indirect=True, ids=['form-links'])
def test_canvas_form_ports_exclude_plain_json(runtime, official_library, live_studio, record_property, tmp_path):
    observed, _, _, url = live_studio
    seen = observed.get(timeout=45)
    assert seen.get('choices') == ['n1.form', 'n2.form', 'n3.form'], seen
    with _alice(url, tmp_path) as api:
        graph = api('show', revision=seen['saved'])['graph']
        nodes = {node['id']: node for node in graph['nodes']}
        assert nodes['n3']['inputs'] == nodes['n4']['inputs'] == {'form': 'n2.form'}
        record = api('run', capsule=seen['capsule'], retain_forms=True)
    assert record['status'] == 'succeeded' and record['revision'] == seen['saved']
    assert not record['result']
    outputs = {step['id']: step['outputs'] for step in record['steps']}
    assert outputs['n3']['summary']['global']['mean'] == 2
    assert outputs['n4']['form']['data'] == [[-1], [0], [1]]
    record_property('form_links', json.dumps(dict(
        **seen, run=record['run_id'], wheel=official_library[1]['sha256'], acceptance=False)))


CONNECTIONS = LINKS + r"""
  const rejected = async reason => {
    await perform('save');
    check(!revision() && !c('result').hidden && c('result').textContent && c('build').disabled &&
      !q('#canvas-saved-rows [data-canvas-graph-load]'), 'reject ' + reason);
  };
  const drop = new win.DataTransfer();
  const drag = (el, type) => el.dispatchEvent(new win.DragEvent(type,
    {bubbles:true, cancelable:true, dataTransfer:drop, clientX:350, clientY:200}));
  drag(op('table.group'), 'dragstart');
  drag(q('#canvas'), 'dragover');
  drag(q('#canvas'), 'drop');
  check(node('n1') && !fileField('csv').value, 'dropped group');
  const originalFile = await bindFixture('csv', original);
  edit(param('group'), '门店');
  check(!output('groups'), 'group values cannot be exposed as files');
  check(edges() === 1 && !!fileField('csv').value && !!node('input.source1'), 'text to text');
  await rejected('missing measure');
  check(param('group').value === '门店' && !output('groups'), 'preserve incomplete draft');
  edit(param('value'), '金额');
  const editor = () => control('[data-params-json]');
  const broken = '{"group":"门店",';
  const attempts = saves.length;
  control('.canvas-advanced summary').click();
  edit(editor(), broken);
  editor().dispatchEvent(new win.Event('change', {bubbles:true}));
  check(c('save').disabled && c('build').disabled && !revision() && !q('#canvas-saved-rows [data-canvas-graph-load]') &&
    c('status').textContent.includes('JSON') && saves.length === attempts, 'block malformed parameters locally');
  choose('input.source1');
  check(raw().value === originalFile, 'invalid draft leaves CSV intact');
  choose('n1');
  check(editor().value === broken && param('value').disabled && enabled(control('[data-discard-params]')),
    'keep the draft until corrected or explicitly discarded');
  control('[data-discard-params]').click();
  edit(param('value'), '金额');
  check(JSON.parse(editor().value).group === '门店', 'resume structured editing after discarding invalid JSON');
  op('chart.bar').click();
  check(choices('groups').join() === 'n1.form', 'incompatible text excluded');
  connect('input.source1', 'n2');
  check(edges() === 1 && !port('groups').value && c('status').textContent, 'reject dragged type mismatch');
  edit(output('svg'), 'chart');
  await rejected('missing connection');
  connect('n1', 'n2');
  check(edges() === 2 && port('groups').value === 'n1.form', 'Form to Form');
  choose('n1');
  check(!port('csv') && fileField('csv').value === originalFile, 'descendant and self excluded');
  check(!node('n2').querySelector('.port-out') && edges() === 2 &&
    !!fileField('csv').value && !!node('input.source1'), 'a writer cannot feed a reader');
  c('edges').querySelector('path.canvas-edge[data-edge="1"]').dispatchEvent(
    new win.MouseEvent('click', {bubbles:true}));
  check(edges() === 1, 'remove edge');
  menuAction('undo');
  check(edges() === 2, 'restore removed edge');
  choose('n2');
  edit(output('svg'), 'alias, alias');
  await rejected('duplicate final name');
  check(output('svg').value === 'alias, alias' && port('groups').value === 'n1.form', 'retain bindings after duplicate');
  edit(output('svg'), 'chart, alias');
  const first = await saveGraph();
  const capsule = await build();
  c('open').click();
  const load = () => q('#canvas-saved-rows [data-canvas-graph-load="' + first + '"]');
  await wait('visible revision', () => enabled(load()));
  load().click();
  await wait('load without input', () => !q('#page-canvas').inert && !c('saved-pool').matches(':popover-open') &&
    !c('build').disabled && c('submit').disabled);
  choose('n2');
  check(output('svg').value.split(',').map(x => x.trim()).sort().join() === 'alias,chart', 'reload aliases');
  choose('n1');
  check(revision() === first && param('value').value === '金额', 'reload parameters');
  edit(param('value'), '含税');
  check(!revision() && c('build').disabled && c('submit').disabled, 'editing invalidates prior plan');
  choose('input.source1');
  check(raw().value === originalFile, 'saved path without contents');
  await bindFixture('', '门店,含税\n新店,9\n新店,5\n');
  const second = await saveGraph();
  const rebuilt = await build();
  check(first !== second && capsule !== rebuilt && builds.length === 2 &&
    saves.at(-1).base_revision === first && !JSON.stringify(saves).includes('旧店'), 'new graph and frozen inputs');
  await observe({first, capsule, second, rebuilt});
"""


@pytest.mark.parametrize('live_studio', [CONNECTIONS], indirect=True, ids=['links-and-validation'])
def test_canvas_reject_invalid_draft_repair_save_and_rebuild(runtime, live_studio, tmp_path):
    observations, _, _, url = live_studio
    seen = observations.get(timeout=45)
    assert 'rebuilt' in seen, seen
    with _alice(url, tmp_path) as api:

        history = api('list')
        assert len(history['graphs']) == len(history['capsules']) == 2
        for version, key, column, label, count, total in [
                ('first', 'capsule', '金额', '旧店', 1, 1), ('second', 'rebuilt', '含税', '新店', 2, 14)]:
            revision = seen[version]
            graph = api('show', revision=revision)['graph']
            first, second = graph['nodes']
            assert first['params'] == {'group': '门店', 'value': column}
            assert first['inputs'] == {'csv': 'input.source1'} and second['inputs'] == {'groups': 'n1.form'}
            assert graph['outputs'] == {'alias': 'n2.svg', 'chart': 'n2.svg'}
            record = api('run', capsule=seen[key])
            assert record['status'] == 'succeeded' and record['revision'] == revision
            data = record['result']
            groups = record['steps'][0]['outputs']['groups']
            assert groups == [{'group': label, 'sum': total, 'count': count, 'mean': total / count}]
            assert data['chart'] == data['alias']
            assert label in data['chart']


FILES = DRIVER + r"""
  await group();
  const saved = await saveGraph();
  const first = await build();
  node('input.source1').click();
  await observe({lease:'server'});
  const rejected = [], previous = raw().value;
  for (const kind of ['empty','whitespace','crlf','bom','bom_crlf','mixed','next_line','file_separator','nul','utf8']) {
    edit(raw(), 'bad-' + kind + '.csv');
    raw().dispatchEvent(new win.Event('change',{bubbles:true}));
    await wait('rejected ' + kind, () => !raw().validity.valid);
    check(!control('[data-input-text]') && c('build').disabled, 'no manual source or build for ' + kind);
    rejected.push(kind);
  }
  edit(raw(), previous);
  await bindPath('large.csv');
  check(c('submit').disabled && !revision() && c('build').disabled, 'server selection clears old result');
  check(await saveGraph() === saved, 'binding changes separately from graph ID');
  await perform('check');
  check(c('confirm-build').disabled && enabled(c('local-inputs')) && builds.length === 1, 'large requires local');
  c('close-review').click();
  const originalFetch = win.fetch;
  let release;
  win.fetch = async (url, init) => {
    const reply = await originalFetch(url, init);
    if (url === '/api/files/inspect' || (url === '/api/execute' && JSON.parse(init.body).command === 'analysis.inspect'))
      await new Promise(resolve => {release=resolve});
    return reply;
  };
  edit(raw(), 'slow.csv');
  raw().dispatchEvent(new win.Event('change',{bubbles:true}));
  await wait('pending inspection', () => release);
  win.fetch = originalFetch;
  const changedFile = await bindFixture('', replacement);
  release();
  await new Promise(done => setTimeout(done, 100));
  check(raw().value === changedFile, 'newer selection wins');
  await saveGraph();
  const typed = await build();
  await bindFixture('', '\ufeff门店,金额\r\n确认,7\r\n');
  await saveGraph();
  const loaded = await build();
  check(builds.length === 3 && builds.every(b => b.binding_sha256 && !b.inputs && !Object.keys(b.files).length),
    'use verified graph bindings directly');
  await observe({first, typed, loaded, rejected});
"""


@pytest.mark.parametrize('live_studio', [FILES], indirect=True, ids=['server-files'])
def test_canvas_recover_invalid_or_late_server_file_before_building(live_studio, tmp_path, record_property):
    from operonsi.analysis import Workspace
    from test_analysis_files import put
    observed, resume, accounts, _ = live_studio
    assert observed.get(timeout=45) == {'lease': 'server'}
    ws = Workspace(accounts.data_root, accounts._peer_account('alice'), root=tmp_path)
    invalid = {'empty': '', 'whitespace': ' \t\u3000', 'crlf': '\r\n', 'bom': '\ufeff', 'bom_crlf': '\ufeff\r\n',
               'mixed': ' \ufeff\t\u3000\ufeff\r\n', 'next_line': '\u0085', 'file_separator': '\u001c', 'nul': 'a\x00b'}
    for kind, text in invalid.items():
        put(ws, 'bad-' + kind + '.csv', text.encode())
    put(ws, 'bad-utf8.csv', b'\xff')
    put(ws, 'large.csv', b'a' * 1048577)
    put(ws, 'slow.csv', b'old response')
    resume.set()
    seen = observed.get(timeout=45)
    assert seen.get('rejected') == [*invalid, 'utf8'], seen
    assert 'loaded' in seen, seen
    expected = {seen['first']: '门店,金额\n旧店,1\n', seen['typed']: '门店,金额\n新店,9\n',
                seen['loaded']: '\ufeff门店,金额\r\n确认,7\r\n'}
    plans = list((tmp_path / 'data/analysis').glob('*/capsules/*/plan.json'))
    assert len(expected) == len(plans) == 3
    for plan in plans:
        frozen = json.loads(plan.read_bytes())
        path, = [name for name in frozen['files'] if name.startswith('inputs/')]
        content = frozen['files'][path].encode()
        assert content == expected[plan.parent.name].encode()
        assert frozen['manifest'][path] == sha256(content).hexdigest()
        assert not list((plan.parent / 'runs').glob('*.json'))
    record_property('canvas_input_files', json.dumps(dict(
        seen, bom_crlf_sha256=sha256(expected[seen['loaded']].encode()).hexdigest())))


FIRST_SAVE = DRIVER + r"""
  await group();
  const drafts = () => param('value').value === '金额' && !output('groups') &&
    !!fileField('csv').value && !!node('input.source1');
  check(!q('#canvas-saved-rows [data-canvas-graph-load]') && drafts(), 'start from a new graph');
  await observe({lease:'first-save'});
  await perform('save');
  check(!revision() && !c('compare').hidden && c('keep').hidden && c('save').disabled &&
    c('build').disabled && drafts(), 'concurrent creation requires explicit comparison');
  check(saves.length === 1 && saves[0].create_only === true && !('base_revision' in saves[0]),
    'atomic first save');
  await perform('compare');
  check(!c('result').hidden && c('result').textContent.includes('抢先保存') && drafts() &&
    !c('keep').hidden && !c('keep').disabled, 'compare without replacing draft');
  node('input.source1').click();
  check(raw().value === saves[0].files.source1.path, 'local binding retained');
  await observe({lease:'compared'});
  await perform('keep');
  const kept = revision();
  check(saves.length === 2 && !saves[1].create_only && kept && !c('build').disabled &&
    c('compare').hidden && c('keep').hidden, 'reviewed save');
  check(q('#canvas-saved-rows [data-canvas-graph-load="' + kept + '"]') &&
    !JSON.stringify(saves).includes('旧店'), 'saved the graph only');
  const capsule = await build();
  await observe({kept, base:saves[1].base_revision, capsule});
"""


@pytest.mark.parametrize('live_studio', [FIRST_SAVE], indirect=True, ids=['concurrent-creation'])
def test_canvas_first_save_collision_requires_review_before_a_new_revision(runtime, live_studio, tmp_path):
    observations, resume, _, url = live_studio
    assert observations.get(timeout=35) == {'lease': 'first-save'}
    with _alice(url, tmp_path) as api:

        graph = api('discover')['example']['graph']
        graph.update(graph_id='branch', name='抢先保存')
        initial = api('save', graph=json.dumps(graph), create_only=True)
        before = api('list')
        resume.set()
        assert observations.get(timeout=35) == {'lease': 'compared'}
        assert api('list') == before
        resume.set()
        seen = observations.get(timeout=35)
        assert seen.get('base') == initial['revision'], seen
        assert api('show', revision=initial['revision']) == initial
        history = api('list')
        assert len(history['graphs']) == 2
        assert [row['revision'] for row in history['graphs'] if row['current']] == [seen['kept']]
        assert history['capsules'] == [{'capsule_id': seen['capsule'], 'revision': seen['kept'], 'runs': []}]
        record = api('run', capsule=seen['capsule'])
        assert not record['result']
        assert record['steps'][0]['outputs']['groups'] == [{'group': '旧店', 'count': 1, 'sum': 1, 'mean': 1}]
