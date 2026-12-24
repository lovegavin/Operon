"""Interrupted setup through Studio, loopback HTTP, CLI and a real stdio MCP client."""

import asyncio
import json
import subprocess
import sys

import httpx
import pytest

from test_analysis_stdio_live import stdio
from test_studio_analysis_live import live_studio, studio_chrome, verify_exports, wait_for_downloads
from test_studio_queue_live import QUEUE_DRIVER, _alice, _wait_for


RUN_CHECK = QUEUE_DRIVER + r"""
  const win = doc.defaultView, send = win.fetch;
  const submissions = [];
  win.fetch = (url, options) => {
    const body = JSON.parse(options?.body || '{}');
    if (body.command === 'analysis.submit') submissions.push(body.args.request_id);
    return send.call(win, url, options);
  };
  const first = await start();
  check(submissions.length === 1 && submissions[0], 'request identity');
  await observe({lease:'submitted', run:first, id:submissions[0]});
  await click('job-refresh');
  await requireState(first, 'failed');
  await openRun(first);
  check(field('status').textContent && field('result').hidden &&
    ['groups','report','chart'].every(k => !field('download-' + k).hasAttribute('href')),
    'failure cannot be exported');
  const second = await start();
  check(first !== second && submissions.length === 2 && submissions[0] !== submissions[1], 'new request');
  await observe({lease:'retry', run:second});
  await click('job-refresh');
  await requireState(second, 'succeeded');
  await openRun(second);
  const output = await result();
  for (const kind of ['groups','chart','report']) field('download-' + kind).click();
  await observe({downloading:true});
  await openRun(first);
  check(field('result').hidden && !field('download-chart').hasAttribute('href'),
    'failed job cannot borrow successful result');
  await observe({output});
"""


@pytest.mark.parametrize('live_studio', [RUN_CHECK], indirect=True, ids=['cache-retry'])
def test_preparation_failure_retry_and_clean_exports(live_studio, tmp_path, record_property):
    observations, resume, accounts, url = live_studio
    ready = observations.get(timeout=35)
    assert ready.get('lease') == 'ready', ready
    queue, capsule = _alice(accounts), ready['capsule']
    cache = queue.base / 'cache'
    cache.write_bytes(b'keep')
    resume.set()
    submitted = observations.get(timeout=35)
    assert submitted.get('lease') == 'submitted', submitted
    ident = dict(capsule=capsule, run=submitted['run'])
    same = dict(capsule=capsule, request_id=submitted['id'])
    failed = _wait_for(queue, ident['run'], 'failed')
    assert cache.read_bytes() == b'keep'
    cache.unlink()
    # With storage available again, all clients must see the original terminal failure.
    with httpx.Client(base_url=url, trust_env=False, timeout=15) as client:
        auth = client.post('/api/auth/login', json={'account': 'alice', 'password': 'Alice-Test-12345'})
        client.headers['Authorization'] = 'Bearer ' + auth.raise_for_status().json()['token']

        def api(verb, args):
            reply = client.post('/api/execute', json={'command': 'analysis.' + verb, 'args': args})
            return reply.raise_for_status().json()

        assert api('submit', same)['result'] == failed
        reason = api('result', ident)['error']
        assert reason['code'] == 'environment_failed' and str(cache) not in str(reason)
        assert reason['detail']['run_id'] == ident['run'] and reason['detail']['failed_step'] is None
        assert api('export', ident)['error'] == reason

    base = ['-B', '-m', 'operon.entry', '--root', str(tmp_path)]

    def cli(*args, stdin='', error=False):
        proc = subprocess.run([sys.executable, *base, '--json', *args], input=stdin,
                              encoding='utf-8', capture_output=True, timeout=20)
        assert (proc.returncode != 0) == error
        return json.loads(proc.stderr if error else proc.stdout)

    assert cli('login', '--user', 'alice', '--password-stdin', stdin='Alice-Test-12345\n')['logged_in']
    assert cli('analysis', 'submit', '--capsule', capsule, '--request-id', same['request_id']) == failed
    error = cli('analysis', 'export', '--capsule', capsule, '--run', ident['run'], error=True)['error']
    assert error['code'] == reason['code'] and error['details'] == reason['detail']

    async def reconnect():
        key = accounts.issue_mcp_key('alice', scope='analysis.*,analysis.submit,analysis.status')['key']
        async with stdio(base, key) as (session, call):
            assert await call('submit', **same) == failed
            assert await call('status', run=ident['run']) == failed
            reply = await session.call_tool('analysis__export', ident)
            assert reply.isError
            failure = json.loads(reply.content[0].text)['error']
            assert failure['code'] == reason['code'] and failure['details'] == reason['detail']

    asyncio.run(asyncio.wait_for(reconnect(), timeout=30))
    assert queue.jobs() == {'jobs': [failed]} and not cache.exists()
    resume.set()
    retry = observations.get(timeout=35)
    assert retry.get('lease') == 'retry', retry
    finished = _wait_for(queue, retry['run'], 'succeeded')
    assert queue.jobs() == {'jobs': [failed, finished]} and not any(cache.iterdir())
    resume.set()
    download = observations.get(timeout=35)
    assert download == {'downloading': True}, download
    files = wait_for_downloads(tmp_path)
    resume.set()
    observed = observations.get(timeout=35)
    assert 'output' in observed, observed
    output = observed['output']
    assert output['run'] == retry['run'] and output['capsule'] == capsule
    assert output['rows'] == [['市场,华南', '1', '-2', '-2'], ['研发', '2', '12', '6']]
    history = verify_exports(tmp_path, accounts, url, output, files)
    assert history['capsules'][0]['runs'] == sorted([ident['run'], retry['run']])
    record_property('cache_retry', json.dumps([failed, finished]))
