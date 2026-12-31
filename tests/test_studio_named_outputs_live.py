"""Live Studio final-output handoff under docs/protocol/{graph,capsule-run}.md."""

import asyncio
import hashlib
import json
import subprocess
import sys
import time

import httpx
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
import pytest

from operonsi.analysis import Workspace
from test_analysis_named_outputs import INPUTS, SALES, _check_branches, _graph, _json, _supply, _verify
from test_studio_analysis_live import live_studio, studio_chrome


@pytest.fixture
def named_run(live_studio, tmp_path):
    observations, resume, accounts, url = live_studio
    ready = observations.get(timeout=35)
    assert ready == {'lease': 'ready'}, ready
    base = ['-B', '-X', 'utf8', '-m', 'operonsi.entry', '--root', str(tmp_path)]

    def cli(*args, stdin=''):
        proc = subprocess.run([sys.executable, *base, '--json', *args], input=stdin, capture_output=True,
                              encoding='utf-8', timeout=25, check=True)
        return json.loads(proc.stdout)

    assert cli('login', '--user', 'alice', '--password-stdin', stdin='Alice-Test-12345\n')['logged_in']
    revision = cli('analysis', 'save', '--graph', _json(_graph()))['revision']
    with httpx.Client(base_url=url, timeout=20, trust_env=False) as client:
        login = client.post('/api/auth/login', json={'account': 'alice', 'password': 'Alice-Test-12345'})
        client.headers['Authorization'] = 'Bearer ' + login.raise_for_status().json()['token']

        def api(verb, **args):
            reply = client.post('/api/execute', json={'command': 'analysis.' + verb, 'args': args})
            data = reply.raise_for_status().json()
            assert data['ok'], data
            return data['result']

        capsule = api('build', revision=revision, inputs=_json(INPUTS))['capsule_id']
        asset, = api('assets', capsule=capsule)['files']
        owner = Workspace(accounts.data_root, accounts.list(only='owner')[0])
        owner.link(_supply(tmp_path, 'owner', asset))

        async def run_and_export(key):
            config = StdioServerParameters(command=sys.executable, args=[*base, 'mcp', 'serve'],
                                           env={'OPERONSI_MCP_TOKEN': key})
            async with stdio_client(config) as streams, ClientSession(*streams) as session:
                await session.initialize()
                assert {t.name for t in (await session.list_tools()).tools} == {'analysis__run', 'analysis__export'}
                reply = await session.call_tool('analysis__run', {'capsule': capsule})
                assert not reply.isError
                record = json.loads(reply.content[0].text)
                reply = await session.call_tool('analysis__export', {
                    'capsule': capsule, 'run': record['run_id'], 'format': 'json'})
                assert not reply.isError
                return record, json.loads(reply.content[0].text)

        issued = accounts.issue_mcp_key('alice', scope='analysis.run,analysis.export')
        try:
            initial, bundle = asyncio.run(asyncio.wait_for(run_and_export(issued['key']), timeout=35))
        finally:
            accounts.revoke_mcp_key(issued['key_id'])
        _check_branches(initial)
        _verify(initial, bundle)
        from test_cli_output_files import verify_saved

        flags = ('analysis', 'export', '--capsule', capsule, '--run', initial['run_id'], '--format', 'json')
        assert cli(*flags) == bundle
        dest = tmp_path / 'CLI 副本'
        verify_saved(cli(*flags, '--output-dir', str(dest)), dest, bundle)
        resume.set()
        yield observations, resume, api, initial, bundle


DRIVER = r"""
  const panel = field('named'), names = field('output-names'), value = field('output-value');
  const link = field('download-outputs'), status = field('status'), win = doc.defaultView;
  const cleared = () => panel.hidden && !names.options.length && !value.textContent && !link.hasAttribute('href');
  const empty = () => cleared() && field('result').hidden && !field('download-chart').hasAttribute('href');
  const language = locale => {
    const picker = doc.querySelector('#lang');
    picker.value = locale;
    picker.dispatchEvent(new Event('change', {bubbles:true}));
  };
  const send = win.fetch, reads = [];
  let change;
  win.fetch = async (url, init) => {
    const reply = await send.call(win, url, init);
    const body = JSON.parse(init?.body || '{}');
    if (body.command !== 'analysis.export') return reply;
    const data = await reply.clone().json();
    reads.push({args:body.args, code:data.ok ? 'ok' : data.error.code});
    if (change && body.args.format === 'json' && data.ok) {
      change(data.result, data.result.files['outputs.json']);
      return win.Response.json(data);
    }
    return reply;
  };
  async function named(button) {
    reads.length = 0;
    await click(button);
    const run = field('run-id').value;
    check(!panel.hidden && panel.getClientRects().length && field('result').hidden &&
      !field('download-chart').hasAttribute('href') && !field('chart').hasAttribute('src'), 'named view');
    check(reads.length === 2 && reads[0].code === 'unsupported_export' && !('format' in reads[0].args) &&
      reads[1].code === 'ok' && reads[1].args.format === 'json' &&
      reads.every(r => r.args.capsule === capsule && r.args.run === run), 'read-only fallback for this run');
    check(names.options.length === 4 && names.selectedIndex === 0 && value.textContent &&
      link.download === 'outputs.json' && link.href.startsWith('blob:'), 'first output selected');
    return run;
  }
  await observe({lease:'ready'});
  await click('refresh');
  check(options('capsules').length === 1 && empty(), 'one saved plan');
  const [capsule] = options('capsules');
  input('capsule', capsule);
  check(options('runs').length === 1, 'one run');
  const [first] = options('runs');
  input('run-id', first);
  check(await named('lookup') === first, 'original lookup');
"""


ROUND_TRIP = DRIVER + r"""
  const displayed = {}, images = {};
  const preview = field('output-chart'), source = field('output-source');
  for (const key of options('output-names')) {
    names.value = key;
    names.dispatchEvent(new Event('change', {bubbles:true}));
    check(names.selectedOptions[0].text === key && value.childElementCount === 0, 'inert output ' + key);
    displayed[key] = value.textContent;
    if (key.endsWith('_figure')) {
      check(preview && !preview.hidden && !source.hidden && !source.open && source.contains(value) &&
            !value.checkVisibility(), 'preview named chart before source ' + key);
      await preview.decode();
      check(preview.naturalWidth === 850 && preview.getClientRects().length &&
            (await (await fetch(preview.src)).text()) === displayed[key], 'chart matches named result ' + key);
      images[key] = preview.src;
      for (const [locale, label] of [['en','View SVG source'],['zh','查看 SVG 原文']]) {
        language(locale);
        check(source.querySelector('summary').innerText === label && preview.src === images[key] &&
              !source.open && value.textContent === displayed[key], 'keep named chart ' + locale);
      }
      source.querySelector('summary').click();
      check(source.open && value.getClientRects().length, 'expand named source');
    } else {
      check(source.hidden && !source.open && !preview.hasAttribute('src') && value.getClientRects().length,
            'restore plain output ' + key);
    }
  }
  check(!panel.querySelector('svg,iframe,object') && Object.keys(images).length === 2, 'isolated named charts');
  for (const url of Object.values(images)) {
    check(await fetch(url).then(() => false, () => true), 'revoke prior named chart');
  }
  const selected = names.value, text = value.textContent;
  for (const [locale, label, notice] of [['en','Download all outputs','final graph outputs'],
                                          ['zh','下载全部输出','最终输出']]) {
    language(locale);
    check(link.innerText.includes(label) && status.textContent.includes(notice) && names.value === selected &&
      value.textContent === text && reads.length === 2, 'local language change ' + locale);
  }
  link.click();
  await observe({downloading:true, capsule, first, displayed});
  const replay = await named('run');
  check(replay !== first && options('runs').length === 2, 'explicit rerun');
  const raw = await (await fetch(link.href)).text();
  await click('queue');
  const job = field('jobs').value;
  check(job && job !== replay && empty(), 'queued without a stale output');
  await observe({lease:'queued', job, replay, raw});
  await click('job-refresh');
  check(field('jobs').selectedOptions[0].dataset.state === 'succeeded', 'completed job');
  reads.length = 0;
  await click('job-open');
  check(field('run-id').value === job && empty() && !reads.length, 'open only fills IDs');
  check(await named('lookup') === job && await (await fetch(link.href)).text() === raw, 'background outputs');

  input('csv', 'group,value\nA,5\n');
  check(empty(), 'input clears prior output');
  reads.length = 0;
  await click('quick');
  check((await result()).rows[0].join() === 'A,1,5,5' && cleared() &&
    reads.length === 1 && reads[0].code === 'ok' && !reads[0].args.format, 'standard grouped view');
  input('capsule', capsule); input('run-id', first);
  await named('lookup');
  const old = link.href, oldImage = preview.src;
  check(oldImage.startsWith('blob:'), 'first named chart loaded');
  await logout();
  check(empty() && !preview.hasAttribute('src') && source.hidden &&
        await fetch(oldImage).then(() => false, () => true) &&
        await fetch(old).then(() => false, () => true), 'sign-out revokes both URLs');
  await login('Bob');
  check(empty() && !options('capsules').length, 'separate history');
  input('capsule', capsule); input('run-id', first);
  reads.length = 0;
  await click('lookup');
  check(empty() && reads.length === 1 && reads[0].code === 'not_found' &&
    status.textContent.includes('当前账户找不到这条记录'), 'denied without JSON fallback');
  language('en');
  check(empty() && reads.length === 1 && status.textContent.includes('No such analysis record'), 'localized denial');
  language('zh');
  await logout(); await login('Alice');
  input('capsule', capsule); input('run-id', first);
  check(await named('lookup') === first, 'read on return');
  // Pause only verification of the real response until the next account has signed in.
  const subtle = win.crypto.subtle;
  const digest = subtle.digest.bind(subtle);
  let release;
  subtle.digest = async (...args) => {
    const result = await digest(...args);
    subtle.digest = digest;
    return new Promise(done => { release = () => done(result); });
  };
  field('lookup').click();
  const deadline = Date.now() + 15000;
  while (!release) {
    check(Date.now() < deadline, 'verification did not start');
    await new Promise(done => setTimeout(done, 25));
  }
  await logout();
  await login('Bob');
  release();
  await new Promise(done => setTimeout(done, 0));
  check(empty() && !options('capsules').length && !field('run-id').value, 'discard prior account verification');
  await observe({restored:first, job, replay});
"""


@pytest.mark.parametrize('live_studio', [ROUND_TRIP], indirect=True, ids=['handoff'])
def test_named_outputs_lookup_rerun_download_background_and_account_switch(named_run, tmp_path, record_property):
    observations, resume, api, initial, bundle = named_run
    info = observations.get(timeout=35)
    assert info == {'downloading': True, 'capsule': initial['capsule_id'], 'first': initial['run_id'],
                    'displayed': initial['result']}, info
    file = tmp_path / 'Downloads/outputs.json'
    deadline = time.monotonic() + 10
    while not file.is_file() and time.monotonic() < deadline:
        time.sleep(.05)
    assert list(file.parent.iterdir()) == [file]
    data = file.read_bytes()
    assert data == (tmp_path / 'CLI 副本/outputs.json').read_bytes() == bundle['files']['outputs.json']['content'].encode()
    assert hashlib.sha256(data).hexdigest() == initial['result_sha256']
    record_property('download_sha256', initial['result_sha256'])
    record_property('named_copy', json.dumps({'run': initial['run_id'], 'capsule': initial['capsule_id'],
                                              'outputs': sorted(initial['result']), 'bytes': len(data)}))
    resume.set()
    queued = observations.get(timeout=35)
    assert queued.get('lease') == 'queued', queued
    assert queued['raw'].encode() == data
    job, replay = queued['job'], queued['replay']
    deadline = time.monotonic() + 25
    while (row := api('status', run=job))['state'] in ('queued', 'started'):
        assert time.monotonic() < deadline
        time.sleep(.1)
    assert row['state'] == 'succeeded'
    resume.set()
    assert observations.get(timeout=45) == {'restored': initial['run_id'], 'job': job, 'replay': replay}
    for run in (job, replay):
        assert api('export', capsule=initial['capsule_id'], run=run, format='json') == {**bundle, 'run_id': run}
    plans = api('list')['capsules']
    assert len(plans) == 2
    original, = [p for p in plans if p['capsule_id'] == initial['capsule_id']]
    assert original['runs'] == sorted([initial['run_id'], replay, job])


REJECTION = DRIVER + r"""
  language('en');
  const faults = [
    (r, f) => { f.sha256 = '0'.repeat(64); },
    (r, f) => { f.content = f.content.replace('Africa','Europe'); },
    (r, f) => { f.bytes++; },
    (r, f) => { f.media_type = 'text/plain'; },
    r => { r.result_sha256 = '0'.repeat(64); },
    r => { r.revision = '0'.repeat(64); },
    (r, f) => { r.files['unrequested.json'] = f; },
    r => { r.run_id = 'run_' + '0'.repeat(32); },
    r => { r.capsule_id = 'cap_' + '0'.repeat(64); }
  ];
  for (change of faults) {
    reads.length = 0;
    await click('lookup');
    check(reads.length === 2 && reads[1].code === 'ok' && empty() &&
      status.textContent.includes('Download verification failed') && field('run-id').value === first,
      'reject damaged output ' + faults.indexOf(change));
  }
  change = faults[0];
  await click('run');
  const replay = field('run-id').value;
  check(replay && replay !== first && empty() && field('recovery').hidden &&
    status.textContent.includes('Look up result'), 'retain successful run on export failure');
  change = null;
  check(await named('lookup') === replay, 'recover by reading only');
  await observe({lease:'failed-input', replay});
  await click('refresh');
  const bad = options('capsules').find(id => id !== capsule);
  input('capsule', bad);
  check(bad && empty(), 'select the other plan');
  const runRevision = Array.from(field('capsules').options).find(o => o.value === bad).text;
  const visible = el => el.checkVisibility({visibilityProperty:true}) && !!el.getClientRects().length;
  const ready = key => visible(field(key)) && !field(key).matches(':disabled');
  const noFiles = () => empty() && field('steps').hidden &&
    ['groups','report'].every(key => !field('download-' + key).hasAttribute('href'));
  const noCheckpoint = () => field('checkpoint').hidden && field('resume').disabled && !field('resume-note').textContent;
  const view = () => ({
    lang:doc.querySelector('#lang').value, text:status.innerText, note:field('resume-note').innerText,
    visible:visible(status), lookup:ready('lookup'), noFiles:noFiles(), noCheckpoint:noCheckpoint(),
    canResume:ready('resume') && visible(field('resume-note')),
    sameRun:field('capsule').value === bad && field('run-id').value === failed
  });
  function languages() {
    const en = view();
    language('zh');
    const zh = view();
    language('en');
    return {en,zh,back:view(),exports:reads.length};
  }
  reads.length = 0;
  await click('run');
  const failed = field('run-id').value, submitted = languages();
  await click('lookup');
  const lookup = languages();
  await observe({lease:'failure',failed,bad,runRevision,submitted,lookup,reads});

  const originalFetch = win.fetch, wrong = '0'.repeat(64);
  let simulatedRevision = null;
  win.fetch = async (url, init) => {
    const response = await originalFetch(url, init);
    if (JSON.parse(init?.body || '{}').command !== 'analysis.export') return response;
    const data = await response.clone().json();
    if (data.error?.detail?.revision !== runRevision) return response;
    data.error.detail.revision = wrong;
    simulatedRevision = wrong;
    return win.Response.json(data);
  };
  try { await click('lookup'); } finally { win.fetch = originalFetch; }
  const rejected = view(), afterFault = reads.length;
  await click('lookup');
  const restored = view();
  input('run-id', first);
  const clearedAfterSwitch = field('run-id').value === first && !status.textContent && noCheckpoint() && noFiles();
  await observe({simulatedRevision,rejected,afterFault,restored,cleared:clearedAfterSwitch,reads});
"""


@pytest.mark.parametrize('live_studio', [REJECTION], indirect=True, ids=['rejection'])
def test_named_outputs_reject_mismatched_files_and_failed_runs(named_run, tmp_path, record_property):
    observations, resume, api, initial, _ = named_run
    seen = observations.get(timeout=45)
    assert seen.get('lease') == 'failed-input', seen
    plan, = api('list')['capsules']
    assert plan['runs'] == sorted([initial['run_id'], seen['replay']])
    bad = api('build', revision=initial['revision'], inputs=_json({**INPUTS, 'sales': SALES.replace('002,5', '002,x')}))
    resume.set()
    failed = observations.get(timeout=35)
    record_property('studio_failed_run', _json(failed))
    assert failed.get('lease') == 'failure', failed
    resume.set()
    recovery = observations.get(timeout=35)
    record_property('studio_failure_recovery', _json(recovery))
    assert failed['bad'] == bad['capsule_id'] and failed['failed']
    actual, = [p for p in api('list')['capsules'] if p['capsule_id'] == bad['capsule_id']]
    assert actual['runs'] == [failed['failed']]
    assert actual['revision'] == failed['runRevision'] == initial['revision']
    assert not list((tmp_path / 'Downloads').iterdir())
    assert failed['reads'] == [dict(args=dict(capsule=bad['capsule_id'], run=failed['failed']), code='step_failed')]
    for index, stage in enumerate(('submitted', 'lookup')):
        views = failed[stage]
        assert views['exports'] == index and views['back'] == views['en']
        for lang in ('en', 'zh'):
            view = views[lang]
            assert view['lang'] == lang and view['visible'] and view['lookup'] and view['sameRun'] and view['noFiles']
            text, zh = view['text'], lang == 'zh'
            assert "CSV line 4: expected a number in '收入'" in text
            assert ('失败节点 · regions' if zh else 'Failed node · regions') in text
            assert ('本次运行的图修订 · ' if zh else 'Run revision · ') + initial['revision'] in text
            assert ('修改数据或连线后，请重新打包胶囊。' if zh else
                    'Build a new capsule after changing the data or connections.') in text
            if stage == 'submitted':
                assert view['noCheckpoint'] and not view['canResume']
            else:
                assert view['canResume'] and failed['failed'] in view['note'] and '1/6' in view['note']
                assert ('可从头运行或从已核验的断点继续。' if zh else 'Start over or resume from the verified checkpoint.') in text
                assert ('续算仍使用原图和原数据。' if zh else 'Resuming uses the original graph and inputs.') in text
    assert recovery.get('simulatedRevision') == '0' * 64, recovery
    rejected = recovery['rejected']
    assert rejected['sameRun'] and rejected['noFiles'] and rejected['noCheckpoint'] and not rejected['canResume']
    assert 'regions' not in rejected['text'] and recovery['simulatedRevision'] not in rejected['text']
    assert recovery['afterFault'] == 2 and recovery['reads'] == failed['reads'] * 3
    assert recovery['restored'] == failed['lookup']['en'] and recovery['cleared']


STEP_LOOKUP = DRIVER + r"""
  const card = field('steps'), load = field('load-steps'), detail = field('step-detail');
  check(card && !card.hidden && detail.hidden && !options('step').length, 'step viewer starts empty');
  const prior = link.href, requests = [];
  const real = win.fetch;
  let mismatch = '', unblock;
  win.fetch = async (url, init) => {
    const body = JSON.parse(init?.body || '{}');
    const reply = await real.call(win, url, init);
    if (body.command !== 'analysis.result') return reply;
    requests.push(body.args);
    const data = await reply.clone().json();
    check(data.ok, 'persisted run returned');
    if (mismatch === 'pause') await new Promise(done => { unblock = done; });
    else if (mismatch === 'forbidden') return win.Response.json({ok:false, error:{code:'permission_denied'}});
    else if (mismatch === 'plain') {
      const chart = data.result.steps.find(item => item.id === 'sales_chart');
      chart.outputs = {svg:'<svg>not a chart</svg>', other:chart.outputs.svg};
      const report = data.result.steps.find(item => item.id === 'cost_report');
      report.outputs = {svg:chart.outputs.other};
      const hash = async value => {
        const encoded = new TextEncoder().encode(JSON.stringify(value));
        const bytes = new Uint8Array(await win.crypto.subtle.digest('SHA-256', encoded));
        return Array.from(bytes, byte => byte.toString(16).padStart(2,'0')).join('');
      };
      for (const step of [chart, report]) {
        step.port_sha256 = {};
        for (const [port, value] of Object.entries(step.outputs)) step.port_sha256[port] = await hash(value);
        step.outputs_sha256 = await hash(Object.fromEntries(Object.entries(step.outputs).sort()));
      }
    }
    else if (mismatch === 'output') data.result.result.sales_summary = 'changed';
    else if (mismatch === 'duplicate') data.result.steps[1].id = data.result.steps[0].id;
    else if (mismatch === 'incomplete') delete data.result.steps[1].outputs_sha256;
    else if (mismatch) data.result[mismatch] = 'invalid';
    return win.Response.json(data);
  };
  const open = async () => {
    load.click();
    await wait('run steps', () => !load.disabled);
  };
  const pick = (fieldName, id) => {
    field(fieldName).value = id;
    field(fieldName).dispatchEvent(new Event('change', {bubbles:true}));
  };
  const emptySteps = () => detail.hidden && !options('step').length && !options('step-output').length &&
    ['value','operator','version','outputs-sha256','source-sha256','metadata-sha256'].every(
      key => !field('step-' + key).textContent);
  await open();
  check(!detail.hidden && options('step').length === 6 && requests.length === 1, 'one on-demand lookup');
  const shown = [];
  for (const id of options('step')) {
    pick('step', id);
    const outputs = {}, port_sha256 = {};
    for (const port of options('step-output')) {
      pick('step-output', port);
      const text = field('step-value').textContent;
      check(field('step-value').childElementCount === 0, 'outputs are inert text');
      const preview = field('step-chart'), source = field('step-source');
      if (port === 'svg') {
        await preview.decode();
        check(!source.hidden && !source.open && preview.naturalWidth && !field('step-value').checkVisibility(),
              'show chart before source');
        for (const [locale, label] of [['en','View SVG source'],['zh','查看 SVG 原文']]) {
          language(locale);
          check(source.querySelector('summary').textContent === label && field('step-value').textContent === text,
                'translate preview without changing SVG');
        }
        source.querySelector('summary').click();
      } else {
        check(source.hidden && !source.open && !preview.hasAttribute('src') && field('step-value').getClientRects().length,
              'show text again');
      }
      const hash = field('step-port-digest').textContent;
      check(/^SHA-256 [a-f0-9]{64}$/.test(hash), 'verified port digest');
      port_sha256[port] = hash.slice(8);
      if (port === 'form') check(/未保留|not retained/.test(text), 'dropped intermediate');
      else outputs[port] = port === 'groups' ? JSON.parse(text) : text;
    }
    const [library_id, library_version] = field('step-version').textContent.split('@');
    const item = {id, outputs, port_sha256, operator:{library_id, library_version, operator_id:field('step-operator').textContent}};
    for (const key of ['outputs', 'source', 'metadata']) item[key + '_sha256'] = field('step-' + key + '-sha256').textContent;
    shown.push(item);
  }
  pick('step','regions');
  for (const [locale,label] of [['en','Hide steps'],['zh','收起步骤']]) {
    language(locale);
    check(load.textContent === label && JSON.parse(field('step-value').textContent)[0].group === 'Africa', 'language change');
  }
  check(requests.length === 1 && link.href === prior, 'local selection only');
  load.click();
  check(emptySteps() && !card.hidden, 'collapse clears intermediate values');
  for (mismatch of ['capsule_id','run_id','revision','status','result_sha256','output','duplicate','incomplete','forbidden']) {
    await open();
    check(emptySteps() && field('step-status').textContent && link.href === prior, 'reject ' + mismatch);
  }
  mismatch = 'plain';
  await open();
  for (const [step, port] of [['sales_chart','svg'], ['sales_chart','other'], ['cost_report','svg']]) {
    pick('step',step);
    pick('step-output',port);
    check(field('step-source').hidden && !field('step-chart').hasAttribute('src') &&
      field('step-value').textContent.startsWith('<svg') && !field('step-value').childElementCount &&
      field('step-value').getClientRects().length && link.href === prior, 'plain text fallback ' + step + port);
  }
  load.click();
  mismatch = '';
  await open();
  check(!detail.hidden && !field('step-status').textContent, 'retry after a failed read');
  const image = field('step-chart');
  const source = field('step-source'), raw = field('step-value');
  for (const decode of [undefined, () => Promise.reject(new Error('decode failed'))]) {
    image.decode = decode;
    pick('step','sales_chart');
    await wait('native image load', () => image.complete);
    check(!image.hidden && image.naturalWidth === 850 && !source.open && source.contains(raw) &&
          !raw.checkVisibility(), 'a missing or rejected decode does not discard a valid chart');
    delete image.decode;
  }
  // A broken image URL should leave the values readable and the verified source collapsed.
  const create = win.URL.createObjectURL;
  try {
    win.URL.createObjectURL = () => create(new win.Blob(['broken'], {type:'image/svg+xml'}));
    pick('step','sales_chart');
  } finally {
    win.URL.createObjectURL = create;
  }
  await wait('unavailable chart', () => image.hidden && !image.hasAttribute('src'));
  const labels = field('step-labels'), warning = field('step-chart-error');
  check(!warning.hidden && labels.getClientRects().length && labels.textContent.includes('Africa: 4') &&
        !source.hidden && !source.open && !raw.checkVisibility() &&
        raw.textContent === shown.find(row => row.id === 'sales_chart').outputs.svg &&
        link.href === prior, 'chart load failure preserves values, source and download');
  for (const [locale, text] of [['en','Chart preview unavailable'],['zh','图表暂时无法显示']]) {
    language(locale);
    check(warning.innerText.includes(text), 'localized chart fallback');
  }
  source.querySelector('summary').click();
  check(raw.getClientRects().length && !raw.childElementCount, 'source available after failure');
  pick('step','cost_chart');
  await image.decode();
  check(warning.hidden && !source.open && !image.hidden && !raw.checkVisibility(),
        'next chart clears the prior error');
  input('run-id','');
  check(emptySteps() && card.hidden && empty(), 'switch clears step data');
  input('run-id',first);
  await named('lookup');
  mismatch = 'pause';
  load.click();
  await wait('previous read', () => unblock);
  await logout();
  await login('Bob');
  unblock();
  await new Promise(done => setTimeout(done, 50));
  check(card.hidden && emptySteps() && empty() && !options('capsules').length, 'no cross-account response');
  check(requests.length === 13 && requests.every(args => args.capsule === capsule && args.run === first), 'exact run reads');
  await observe({shown, reads:requests.length, run:first});
"""


@pytest.mark.parametrize('live_studio', [STEP_LOOKUP], indirect=True, ids=['step-lookup'])
def test_studio_reads_actual_steps_on_demand_and_discards_stale_replies(named_run, record_property):
    observations, _, api, initial, _ = named_run
    info = observations.get(timeout=40)
    assert 'shown' in info, info
    assert info['run'] == initial['run_id']
    assert info['shown'] == [{k: v for k, v in step.items() if k != 'status'} for step in initial['steps']]
    assert api('list')['capsules'][0]['runs'] == [info['run']]
    record_property('studio_steps', json.dumps({
        'capsule': initial['capsule_id'], 'run': info['run'], 'revision': initial['revision'],
        'result_sha256': initial['result_sha256'], 'requests': info['reads'],
        'steps': [{k: v for k, v in row.items() if k != 'outputs'} for row in info['shown']],
    }))


HISTORY_DRIVER = r"""
  await observe({lease:'ready'});
  await click('refresh');
  const win = doc.defaultView, send = win.fetch, commands = [], searches = [];
  const matches = field('matches'), link = field('download-outputs'), rows = [];
  const change = (el, value) => {
    el.value = value;
    el.dispatchEvent(new win.Event('change', {bubbles:true}));
  };
  const identity = () => ['revision','capsule','run'].map(key => field('result-' + key).textContent);
  const empty = () => field('result').hidden && field('named').hidden && !options('output-names').length &&
    !field('output-value').textContent && !link.hasAttribute('href') && field('steps').hidden &&
    !options('step').length && !field('step-value').textContent && identity().every(v => !v);
  win.fetch = async (url, init) => {
    if (url !== '/api/execute') return send.call(win, url, init);
    const {command, args} = JSON.parse(init.body);
    if (command.startsWith('analysis.')) commands.push(command);
    const reply = await send.call(win, url, init);
    if (command === 'analysis.list' && args.group) {
      const data = await reply.clone().json();
      searches.push({group:args.group, value:args.value, matched_steps:data.result?.matches?.[0]?.matched_steps});
    }
    return reply;
  };
  const guide = (ids, placeholder) => {
    const before = commands.length;
    for (const [locale, hint, choose] of [['en','canvas',/choose|select|pick/i],['zh','画布',/选/]]) {
      change(doc.querySelector('#lang'), locale);
      const notice = ['status','step-status'].map(field).filter(el => el.getClientRects().length)
        .map(el => el.innerText).join(' ');
      check(ids.every(id => notice.includes(id)) && notice.toLowerCase().includes(hint), 'keep guidance ' + locale);
      if (placeholder) {
        const picker = field(placeholder);
        check(!picker.value && choose.test(picker.selectedOptions[0]?.text || ''), 'choose ' + placeholder + ' ' + locale);
      }
    }
    check(commands.length === before, 'local language changes');
  };
  const digest = async () => {
    const bytes = await (await win.fetch(link.href)).arrayBuffer();
    const hash = await win.crypto.subtle.digest('SHA-256', bytes);
    return Array.from(new Uint8Array(hash), n => n.toString(16).padStart(2,'0')).join('');
  };
  const toggle = async () => {
    await click('load-steps');
    await wait('run steps', () => !field('load-steps').disabled);
  };
  const noPreview = prefix => !field(prefix + '-value').textContent && !field(prefix + '-chart').hasAttribute('src') &&
    !field(prefix + '-labels').textContent;
"""


NAMED_HISTORY = HISTORY_DRIVER + r"""
  for (const [group, value, step] of [['门店','支出','cost_total'], ['地区','收入','regions']]) {
    const start = commands.length;
    input('group', group);
    input('value', value);
    await click('find');
    const [run] = options('matches');
    check(matches.getClientRects().length && options('matches').length === 1 && !matches.value &&
      !field('capsule').value && !field('run-id').value && empty(), 'one unselected match for ' + step);
    change(matches, run);
    const capsule = field('capsule').value, languages = [];
    for (const [locale, hint] of [['en','canvas'],['zh','画布']]) {
      change(doc.querySelector('#lang'), locale);
      const label = matches.selectedOptions[0].text;
      const notice = field('status').innerText;
      check(matches.value === run && capsule && field('capsule').value === capsule && field('run-id').value === run &&
        field('open-match').disabled &&
        field('status').getClientRects().length && notice.toLowerCase().includes(hint) &&
        (label.includes(step) || notice.includes(step)), 'matched step and canvas guidance ' + locale);
      languages.push(locale);
    }
    check(empty() && !commands.slice(start).some(cmd => ['analysis.result','analysis.export'].includes(cmd)),
      'wait for explicit lookup');
    await click('lookup');
    check(field('named').getClientRects().length && field('result').hidden && link.href.startsWith('blob:') &&
      field('open-match').disabled &&
      field('result-identity').getClientRects().length, 'named result and identity');
    const names = field('output-names'), picker = field('step'), prior = link.href;
    const initialOutput = names.value;
    check(!initialOutput && noPreview('output'), 'do not show an unrelated first output for ' + step);
    const sha256 = await digest();
    guide([step], 'output-names');
    const before = commands.length;
    for (const name of options('output-names')) {
      change(names, name);
      check(names.value === name && field('output-value').textContent && link.href === prior, 'choose ' + name);
    }
    check(commands.length === before && commands.slice(start).join() === 'analysis.list,analysis.export,analysis.export',
      'steps still private');
    await toggle();
    const focused = picker.value, firstGroups = field('step-value').textContent;
    check(focused === step && field('step-output').value === 'groups' && field('step-value').getClientRects().length,
      'first visible step for ' + step);
    guide([step]);
    check(picker.value === step && field('step-value').textContent === firstGroups, 'focus survives translation');
    change(picker, step === 'cost_total' ? 'regions' : 'cost_total');
    check(picker.value !== step && field('step-value').textContent !== firstGroups, 'inspect other branch');
    change(field('step'), step);
    check(field('step').value === step && field('step-value').getClientRects().length &&
      field('step-output').value === 'groups', 'matched groups');
    const groups = JSON.parse(field('step-value').textContent);
    await toggle();
    check(field('step-detail').hidden && noPreview('step') && commands.length === before + 1, 'collapse locally');
    guide([step]);
    await toggle();
    guide([step]);
    check(picker.value === step && field('step-value').textContent === firstGroups && link.href === prior &&
      commands.slice(before).join() === 'analysis.result,analysis.result', 'refocus only on explicit reads');
    rows.push({capsule, run, identity:identity(), languages, names:options('output-names'), sha256,
      steps:options('step'), initialOutput, focused, firstGroups:JSON.parse(firstGroups), groups});
    input(step === 'cost_total' ? 'group' : 'value', '');
    check(!field('status').textContent.includes(step) && !field('step-status').textContent.includes(step) &&
      field('history').hidden && !options('matches').length && field('open-match').disabled &&
      !field('capsule').value && !field('run-id').value && empty(), 'column edit clears ' + step);
  }
  const submissions = commands.filter(cmd =>
    ['analysis.run','analysis.group','analysis.submit','analysis.delegate'].includes(cmd));
  await observe({searches, rows, submissions});
"""


@pytest.mark.parametrize('live_studio', [NAMED_HISTORY], indirect=True, ids=['named-history'])
def test_studio_matches_named_run_by_both_column_pairs(named_run, record_property):
    observations, _, api, initial, _ = named_run
    seen = observations.get(timeout=40)
    assert 'rows' in seen, seen
    assert seen['submissions'] == []
    assert seen['searches'] == [
        {'group': '门店', 'value': '支出', 'matched_steps': ['cost_total']},
        {'group': '地区', 'value': '收入', 'matched_steps': ['regions']},
    ]
    capsule, run, revision = initial['capsule_id'], initial['run_id'], initial['revision']
    steps = {item['id']: item['outputs'] for item in initial['steps']}
    assert len(seen['rows']) == 2
    for row, match in zip(seen['rows'], seen['searches']):
        step, = match['matched_steps']
        assert row['capsule'] == capsule and row['run'] == run
        assert row['identity'] == [revision, capsule, run]
        assert row['languages'] == ['en', 'zh']
        assert sorted(row['names']) == sorted(initial['result'])
        assert row['initialOutput'] == '' and row['focused'] == step
        assert row['firstGroups'] == steps[step]['groups']
        assert row['sha256'] == initial['result_sha256']
        assert row['steps'] == list(steps) and row['groups'] == steps[step]['groups']
    plan, = api('list')['capsules']
    assert plan['capsule_id'] == capsule and plan['revision'] == revision and plan['runs'] == [run]
    record_property('studio_named_history', json.dumps({
        'capsule': capsule, 'run': run, 'revision': revision, 'result_sha256': initial['result_sha256'],
        'searches': seen['searches'], 'steps': list(steps), 'canvas_languages': seen['rows'][0]['languages'],
        'initial_outputs': [row['initialOutput'] for row in seen['rows']],
        'focused_steps': [row['focused'] for row in seen['rows']],
        'step_reads_per_search': 2,
        'explicit_lookup': True, 'cleared_on_column_edit': True, 'submissions': seen['submissions'],
    }, ensure_ascii=False))


SAME_COLUMNS = r"""
  input('group', '部门');
  input('value', '实收');
  await click('find');
  check(options('matches').length === 1 && !matches.value && empty(), 'one unselected run');
  change(matches, options('matches')[0]);
  await click('lookup');
  const prior = link.href;
  check(field('open-match').disabled && prior.startsWith('blob:') && !field('output-names').value &&
    noPreview('output') && !commands.includes('analysis.result'), 'keep the full export, no default data');
  await toggle();
"""


MULTIPLE = HISTORY_DRIVER + SAME_COLUMNS + r"""
  const picker = field('step'), ids = ['branch_a','branch_z'], groups = {};
  check(!field('step-detail').hidden && !picker.value && !field('step-output').value && noPreview('step'),
    'multiple matches wait for a choice');
  guide(ids, 'step');
  for (const id of ids) {
    change(picker, id);
    check(picker.value === id && field('step-output').value === 'groups' && field('step-value').getClientRects().length,
      'inspect matched step ' + id);
    groups[id] = JSON.parse(field('step-value').textContent);
  }
  check(link.href === prior, 'keep download');
  await observe({searches, commands, identity:identity(), groups, sha256:await digest()});
"""


MISDIRECTED = HISTORY_DRIVER + r"""
  // Simulate only a bad match ID in the filtered history. Preserve the real export and run.
  const read = win.fetch;
  win.fetch = async (url, init) => {
    const response = await read(url, init);
    if (url !== '/api/execute') return response;
    const {command, args} = JSON.parse(init.body);
    if (command !== 'analysis.list' || !args.group) return response;
    const data = await response.clone().json();
    data.result.matches[0].matched_steps = ['c1'];
    return win.Response.json(data);
  };
""" + SAME_COLUMNS + r"""
  check(noPreview('step') && !options('step').length && field('step-status').innerText &&
    !field('named').hidden && link.href === prior, 'reject a chart as a grouping without losing the export');
  await observe({searches, commands, identity:identity(), rejected:'c1', sha256:await digest()});
"""


@pytest.mark.parametrize(('live_studio', 'simulated'), [(MULTIPLE, False), (MISDIRECTED, True)],
                         indirect=['live_studio'], ids=['multiple', 'simulated-wrong-step'])
def test_studio_same_column_history_shows_only_explicit_group_choices(live_studio, simulated, record_property):
    from test_analysis_named_outputs import _node

    observations, resume, accounts, _ = live_studio
    assert observations.get(timeout=35) == {'lease': 'ready'}
    ws = Workspace(accounts.data_root, accounts.list(only='alice')[0])
    inputs = {'x': '部门,实收,预算\nA,4,8\nA,,8\n', 'y': '部门,实收,预算\nA,3,8\nA,5,8\n'}
    graph = {'graph_id': 'same_columns', 'inputs': {k: {'file': k + '.csv', 'type': 'text'} for k in inputs},
             'nodes': [_node('branch_a', 'table.group', {'csv': 'input.x'}, group='部门', value='实收'),
                       _node('branch_z', 'table.group', {'csv': 'input.y'}, group='部门', value='实收'),
                       _node('c1', 'chart.bar', {'groups': 'branch_z.form'}),
                       _node('c2', 'chart.bar', {'groups': 'branch_a.form'})],
             'outputs': {'one': 'c1.svg', 'two': 'c2.svg'}}
    revision = ws.save(_json(graph))['revision']
    capsule = ws.build(revision, _json(inputs))['capsule_id']
    record = ws.run(capsule)
    assert record['result']['one'] == record['result']['two']
    history = ws.list()
    resume.set()
    seen = observations.get(timeout=40)
    assert 'identity' in seen, seen
    assert seen['identity'] == [revision, capsule, record['run_id']]
    assert seen['searches'] == [{'group': '部门', 'value': '实收', 'matched_steps': ['branch_a', 'branch_z']}]
    assert seen['commands'] == ['analysis.list', 'analysis.export', 'analysis.export', 'analysis.result']
    assert seen['sha256'] == record['result_sha256'] and ws.list() == history
    if simulated:
        assert seen['rejected'] == 'c1'
    else:
        assert seen['groups'] == {'branch_a': [dict(group='A', count=1, sum=4, mean=4)],
                                  'branch_z': [dict(group='A', count=2, sum=8, mean=4)]}
    record_property('studio_same_columns', _json(dict(seen, simulated_wrong_step=simulated)))


GROUPED_FOCUS = HISTORY_DRIVER + r"""
  input('group', '部门');
  input('value', '实收');
  await click('find');
  const unselected = options('matches').length === 1 && !matches.value && empty();
  change(matches, options('matches')[0]);
  const blocked = field('open-match').disabled;
  await click('lookup');
  const shown = await result(), files = {};
  check(!field('download-groups').hasAttribute('href') && field('groups-log').innerText.includes('z.groups'),
    'verified group source');
  const links = ['chart','report'].map(key => field('download-' + key));
  const urls = links.map(el => el.href);
  const capture = () => ({id:field('step').value, port:field('step-output').value,
    visible:!!field('step-value').getClientRects().length,
    groups:field('step-output').value === 'groups' ? JSON.parse(field('step-value').textContent) : null});
  const before = [...commands];
  await toggle();
  const first = capture();
  change(field('step'), 'a');
  const manual = capture();
  await toggle();
  const collapsed = field('step-detail').hidden && noPreview('step');
  await toggle();
  const reopened = capture(), guidance = {};
  for (const [locale, hint] of [['en','canvas'],['zh','画布']]) {
    change(doc.querySelector('#lang'), locale);
    const notice = ['status','step-status'].map(field).filter(el => el.getClientRects().length)
      .map(el => el.innerText).join(' ');
    guidance[locale] = /\bz\b/.test(notice) && notice.toLowerCase().includes(hint) &&
      field('step').value === reopened.id && field('open-match').disabled;
  }
  for (const el of links) {
    const bytes = await (await win.fetch(el.href)).arrayBuffer();
    const hash = await win.crypto.subtle.digest('SHA-256', bytes);
    files[el.download] = Array.from(new Uint8Array(hash), n => n.toString(16).padStart(2, '0')).join('');
  }
  await observe({identity:identity(), searches, unselected, blocked, before, commands, first, manual, collapsed,
    reopened, guidance, table:shown.rows, files, retained:links.every((el,i) => el.href === urls[i]) &&
      field('named').hidden && field('chart').src === urls[0] && !!field('chart').naturalWidth &&
      shown.report === await (await win.fetch(urls[1])).text()});
"""


@pytest.mark.parametrize('live_studio', [GROUPED_FOCUS], indirect=True, ids=['grouped-focus'])
def test_studio_grouped_history_focuses_the_source_of_the_export(live_studio, record_property):
    from test_analysis_named_outputs import _grouped_focus_case

    observations, resume, accounts, _ = live_studio
    assert observations.get(timeout=35) == {'lease': 'ready'}
    ws = Workspace(accounts.data_root, accounts.list(only='alice')[0])
    graph, inputs = _grouped_focus_case()
    revision = ws.save(_json(graph))['revision']
    capsule = ws.build(revision, _json(inputs))['capsule_id']
    record = ws.run(capsule)
    history = ws.list()
    resume.set()
    seen = observations.get(timeout=40)
    assert 'first' in seen, seen
    record_property('studio_grouped_focus', _json(dict(seen, result_sha256=record['result_sha256'])))
    assert seen['identity'] == [revision, capsule, record['run_id']] and ws.list() == history
    assert seen['unselected'] and seen['before'] == ['analysis.list', 'analysis.export', 'analysis.result']
    assert seen['commands'] == seen['before'] + ['analysis.result']
    assert seen['table'] == [['A', '2', '8', '4']] and seen['retained']
    files = ws.export(capsule, record['run_id'])['files']
    assert seen['files'] == {name: item['sha256'] for name, item in files.items()}
    target = dict(id='z', port='groups', visible=True, groups=[dict(group='A', count=2, sum=8, mean=4)])
    assert seen['first'] == target and seen['reopened'] == target
    other = dict(id='a', port='groups', visible=True, groups=[dict(group='A', count=1, sum=4, mean=4)])
    assert seen['manual'] == other
    assert seen['searches'] == [{'group': '部门', 'value': '实收', 'matched_steps': ['z']}]
    assert seen['collapsed'] and seen['blocked'] and seen['guidance'] == {'en': True, 'zh': True}


GROUPED_DIRECT = HISTORY_DRIVER + r"""
  input('capsule', options('capsules')[0]);
  input('run-id', options('runs')[0]);
  await click('lookup');
  const shown = await result(), files = {}, before = [...commands];
  check(!field('download-groups').hasAttribute('href') && field('groups-log').innerText.includes('z.groups'),
    'verified group source');
  const links = ['chart','report'].map(k => field('download-' + k));
  const urls = links.map(el => el.href), picker = field('step');
  const capture = () => ({
    id:picker.value, port:field('step-output').value, operator:field('step-operator').textContent,
    preview:!noPreview('step'), value:field('step-value').textContent,
    outputs_sha256:field('step-outputs-sha256').textContent,
    visible:!!field('step-value').getClientRects().length
  });
  function inspect() {
    const initial = capture(), prompts = {};
    for (const locale of ['en','zh']) {
      change(doc.querySelector('#lang'), locale);
      prompts[locale] = {id:picker.value, prompt:picker.selectedOptions[0]?.text || '',
        visible:!!picker.getClientRects().length, preview:!noPreview('step')};
    }
    return {initial, prompts, steps:options('step')};
  }
  await toggle();
  const first = inspect(), manual = {};
  for (const key of ['a','z']) {
    change(picker,key);
    manual[key] = capture();
  }
  await toggle();
  const collapsed = field('step-detail').hidden && noPreview('step') && !options('step').length;
  await toggle();
  const reopened = inspect();
  for (const el of links) {
    const bytes = await (await win.fetch(el.href)).arrayBuffer();
    const hash = await win.crypto.subtle.digest('SHA-256', bytes);
    files[el.download] = Array.from(new Uint8Array(hash), n => n.toString(16).padStart(2,'0')).join('');
  }
  await observe({identity:identity(), searches, before, commands, first, manual, collapsed, reopened,
    table:shown.rows, files, retained:links.every((el,i) => el.href === urls[i]) &&
      field('named').hidden && field('chart').src === urls[0] && !!field('chart').naturalWidth &&
      shown.report === await (await win.fetch(urls[1])).text()});
"""


@pytest.mark.parametrize('live_studio', [GROUPED_DIRECT], indirect=True, ids=['grouped-direct'])
def test_studio_direct_lookup_does_not_assume_the_first_group_is_the_source(live_studio, record_property):
    from test_analysis_named_outputs import _grouped_focus_case

    observations, resume, accounts, _ = live_studio
    assert observations.get(timeout=35) == {'lease': 'ready'}
    ws = Workspace(accounts.data_root, accounts.list(only='alice')[0])
    graph, inputs = _grouped_focus_case()
    revision = ws.save(_json(graph))['revision']
    capsule = ws.build(revision, _json(inputs))['capsule_id']
    record = ws.run(capsule)
    history = ws.list()
    resume.set()
    seen = observations.get(timeout=40)
    assert 'first' in seen, seen
    unchanged = ws.list() == history
    record_property('studio_grouped_direct', _json(dict(
        seen, outputs=graph['outputs'], result_sha256=record['result_sha256'], history_unchanged=unchanged)))
    assert seen['identity'] == [revision, capsule, record['run_id']] and unchanged
    assert not seen['searches'] and seen['before'] == ['analysis.export', 'analysis.result']
    assert seen['commands'] == ['analysis.export', 'analysis.result', 'analysis.result']
    assert seen['table'] == [['A', '2', '8', '4']] and seen['retained'] and seen['collapsed']
    files = ws.export(capsule, record['run_id'])['files']
    assert seen['files'] == {name: item['sha256'] for name, item in files.items()}
    steps = {step['id']: step for step in record['steps']}
    for key, count, total in [('a', 1, 4), ('z', 2, 8)]:
        picked = seen['manual'][key]
        assert (picked['id'], picked['port'], picked['operator']) == (key, 'groups', 'table.group')
        assert picked['visible'] and picked['preview'] and picked['outputs_sha256'] == steps[key]['outputs_sha256']
        assert json.loads(picked['value']) == steps[key]['outputs']['groups'] == [
            dict(group='A', count=count, sum=total, mean=4)]
    assert ws.export(capsule, record['run_id'])['groups_source'] == 'z.groups'
    assert record['result'].keys() == {'chart', 'report'}
    for panel in (seen['first'], seen['reopened']):
        assert panel['steps'] == list(steps)
        assert not any(panel['initial'][key] for key in ('id', 'port', 'operator', 'preview', 'value', 'outputs_sha256'))
        for locale, state in panel['prompts'].items():
            assert state['visible'] and not state['id'] and not state['preview']
            prompt = state['prompt'].lower()
            if locale == 'en':
                assert 'step' in prompt and ('choose' in prompt or 'select' in prompt) and 'match' not in prompt
            else:
                assert '选' in prompt and '步骤' in prompt and '匹配' not in prompt
