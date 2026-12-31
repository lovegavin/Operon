"""Live session revocation while viewing a docs/protocol/capsule-run.md result."""

import json

import pytest

from operonsi.analysis_queue import LocalQueue
from test_studio_analysis_live import live_studio, studio_chrome
from test_studio_canvas_capsule_live import runtime
from test_studio_canvas_queue_live import READY


REVOKED = READY + r"""
  press('confirm-submit');
  await wait('one completed local job', () => rows().length === 1 &&
    state(selected()) === 'succeeded' && visible(detail('rerun')));
  const run = selected(), displayed = await read(run);
  check(displayed.steps.length === 2 && displayed.steps[0].outputs.groups[0].sum === 12 &&
    Object.keys(JSON.parse(displayed.content)).join() === 'chart' &&
    activeRow(run) && visible(get('reload-jobs')), 'selected result and refresh available');
  await observe({lease:'selected', run, steps:displayed.steps.length});

  // Observe the real server response without replacing it or recording headers.
  const transport = win.fetch, replies = [];
  win.fetch = async (url, options) => {
    const response = await transport.call(win, url, options);
    if (url === '/api/execute' && JSON.parse(options.body).command === 'analysis.jobs')
      replies.push(response.status);
    return response;
  };
  const boundary = trace.length;
  press('reload-jobs');
  await wait('unauthorized queue refresh', () => replies.length);
  check(replies.length === 1 && replies[0] === 401 && trace.length === boundary + 1 &&
    trace[boundary].args.expanded === true, 'one rejected expanded queue query');
  await wait('login after revoked session', () => visible(q('#login-view')) &&
    visible(q('#login-account')) && q('#app-view').hidden);
  check(!q('#whoami').textContent && !win.sessionStorage.getItem('operonsi.token'), 'signed out locally');
  check(get('queue').hidden && !get('job-list').childElementCount && !rows().length &&
    !selected() && !receipt.dataset.capsule && !receipt.dataset.state && !receipt.childNodes.length &&
    !detail('outputs') && !detail('steps') && !get('result').textContent, 'no old queue or result');
  check([run, capsule, '北店'].every(value => !get('queue').innerHTML.includes(value)),
    'no old identifiers or output in the hidden queue');
  await observe({status:replies[0], loginVisible:!!visible(q('#login-view')), jobs:rows().length,
    receiptNodes:receipt.childNodes.length, submissions:calls('submit').length});
"""


@pytest.mark.parametrize('live_studio', [REVOKED], indirect=True, ids=['revoked'])
def test_queue_refresh_after_server_revocation_clears_selected_result(runtime, live_studio, record_property):
    observed, resume, accounts, _ = live_studio
    ready = observed.get(timeout=40)
    assert ready.get('lease') == 'ready', ready
    queue = LocalQueue(accounts, accounts.list(only='alice')[0])
    resume.set()
    selected = observed.get(timeout=40)
    assert selected.get('lease') == 'selected' and selected['steps'] == 2, selected
    run, capsule = selected['run'], ready['capsule']
    status = queue.status(run)
    assert status['state'] == 'succeeded' and status['capsule_id'] == capsule
    result = queue.workspace.result(capsule, run)
    assert result['steps'][0]['outputs']['groups'][0]['sum'] == 12 and len(result['steps']) == selected['steps']
    assert accounts._revoke_sessions('alice') == 1
    resume.set()
    after = observed.get(timeout=40)
    assert after == {'status': 401, 'loginVisible': True, 'jobs': 0, 'receiptNodes': 0, 'submissions': 1}
    assert queue.jobs() == {'jobs': [status]} and queue.workspace.result(capsule, run) == result
    record_property('queue_session', json.dumps(dict(before={'steps': selected['steps'], 'state': status['state']},
                                                     after=after, stored_result_unchanged=True)))
