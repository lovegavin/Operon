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

from operon.analysis import Workspace
from test_analysis_named_outputs import INPUTS, SALES, _check_branches, _graph, _json, _supply, _verify
from test_studio_analysis_live import live_studio, studio_chrome


@pytest.fixture
def named_run(live_studio, tmp_path):
    observations, resume, accounts, url = live_studio
    ready = observations.get(timeout=35)
    assert ready == {'lease': 'ready'}, ready
    base = ['-B', '-X', 'utf8', '-m', 'operon.entry', '--root', str(tmp_path)]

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
                                           env={'OPERON_MCP_TOKEN': key})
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
    check(names.options.length === 7 && names.selectedIndex === 0 && value.textContent &&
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
  const displayed = {};
  for (const key of options('output-names')) {
    names.value = key;
    names.dispatchEvent(new Event('change', {bubbles:true}));
    check(names.selectedOptions[0].text === key && value.childElementCount === 0, 'plain text ' + key);
    displayed[key] = key.endsWith('_rows') ? JSON.parse(value.textContent) : value.textContent;
  }
  check(!panel.querySelector('svg,img,iframe,object') && displayed.sales_figure.includes('<svg'), 'inert SVG');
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
  const old = link.href;
  await logout();
  check(empty() && await fetch(old).then(() => false, () => true), 'sign-out revokes the download');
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
  await click('run');
  const failed = field('run-id').value;
  check(failed && empty() && status.textContent.includes('CSV line 4'), 'failed step');
  reads.length = 0;
  await click('lookup');
  check(empty() && reads.length === 1 && reads[0].code === 'step_failed' &&
    status.textContent.includes('CSV line 4'), 'failed lookup without fallback');
  await observe({failed, bad});
"""


@pytest.mark.parametrize('live_studio', [REJECTION], indirect=True, ids=['rejection'])
def test_named_outputs_reject_mismatched_files_and_failed_runs(named_run, tmp_path):
    observations, resume, api, initial, _ = named_run
    seen = observations.get(timeout=45)
    assert seen.get('lease') == 'failed-input', seen
    plan, = api('list')['capsules']
    assert plan['runs'] == sorted([initial['run_id'], seen['replay']])
    bad = api('build', revision=initial['revision'], inputs=_json({**INPUTS, 'sales': SALES.replace('002,5', '002,x')}))
    resume.set()
    failed = observations.get(timeout=35)
    assert failed.get('bad') == bad['capsule_id'], failed
    actual, = [p for p in api('list')['capsules'] if p['capsule_id'] == bad['capsule_id']]
    assert actual['runs'] == [failed['failed']]
    assert not list((tmp_path / 'Downloads').iterdir())
