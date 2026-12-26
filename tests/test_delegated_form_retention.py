"""Remote run selection and receipts under docs/protocol/capsule-run.md."""

from copy import deepcopy
import json

import pytest

from operon import analysis
from operon.capsules import interpreter
from operon.libraries import install_library
from scripts.build_official_library import build
from test_analysis_delegation import check, pair
from test_analysis_surfaces import analysts
from test_compute_receiver_restart_live import _connect, _receiver, restart_case
from test_compute_send import refused, transport
from test_compute_transfer_live import _collect
from test_official_form_formats import _node


def _graph():
    return dict(graph_id='retain_forms', inputs={'raw': {'file': 'samples.csv', 'type': 'text'}},
                nodes=[_node('read_table', 'input.raw', format='csv_no_header',
                             column_names='id,x,y', info_columns='id'),
                       _node('impute', 'read_table.form', method='median', dim='feature'),
                       _node('to_csv', 'impute.form')],
                outputs={'table': 'to_csv.csv'})


_INPUTS = {'raw': '001,2,8\n1,,4\n009,6,\n'}


def _forms(record):
    first, second, last = record['steps']
    assert record['retain_forms'] is True
    assert first['outputs']['form']['info']['id'] == ['001', '1', '009']
    assert first['outputs']['form']['data'] == [[2, 8], [None, 4], [6, None]]
    assert second['outputs']['form']['data'] == [[2, 8], [4, 4], [6, 6]]
    assert last['outputs']['csv'] == record['result']['table']
    for step in record['steps']:
        assert step['port_sha256'] == {key: analysis._digest(v) for key, v in step['outputs'].items()}


def test_selection_binds_confirmation_pending_runs_and_request_id(transport):
    adapter, peer, request, _ = transport
    out, capsule, target = peer.out, request['capsule_id'], request['target']
    dest = dict(target='lab', expected_root_id=target['root_id'], expected_account='worker', capsule=capsule)
    default = out.transfer(adapter, 'review', **dest)
    assert default == out.transfer(adapter, 'review', **dest, retain_forms=False)
    assert 'retain_forms' not in default and default['pending_runs'] == [request['run_id']]
    assert default['confirmation'] == analysis._digest(
        [out.workspace.base.name, capsule, 'lab', target, peer.access['quota']['limits'], 0])
    assert out.prepare(capsule, target, 'pending', retain_forms=False) == request['run_id']
    audit = out.transfer(adapter, 'review', **dest, retain_forms=True)
    assert audit['retain_forms'] is True and 'pending_runs' not in audit
    assert audit['confirmation'] != default['confirmation']
    for mode, other in [(True, default), (False, audit)]:
        check('confirmation_required', lambda: out.transfer(
            adapter, 'delegate', **dest, retain_forms=mode, confirmation=other['confirmation'], request_id='new'))
    check('request_conflict', lambda: out.prepare(capsule, target, 'pending', retain_forms=True))
    run = out.prepare(capsule, target, 'audit', retain_forms=True)
    assert run == out.prepare(capsule, target, 'audit', retain_forms=True)
    check('request_conflict', out.prepare, capsule, target, 'audit')
    assert out.request(run, target) == dict(request, run_id=run, retain_forms=True)
    assert out.transfer(adapter, 'review', **dest, retain_forms=True)['pending_runs'] == [run]
    assert out.transfer(adapter, 'review', **dest)['pending_runs'] == [request['run_id']]
    for mode, review, wrong in [(True, audit, request['run_id']), (False, default, run)]:
        check('not_found', lambda: out.transfer(
            adapter, 'delegate', **dest, retain_forms=mode, confirmation=review['confirmation'], run=wrong))
    assert set(peer.calls) <= {'root.info', 'compute.access'}


def test_option_types_and_transport_receipts(transport):
    adapter, peer, request, plan = transport
    out, capsule, target = peer.out, request['capsule_id'], request['target']
    for value in [1, 0, None, 'true', {}, []]:
        check('invalid_argument', lambda: out.prepare(capsule, target, retain_forms=value))
        check('invalid_argument', lambda: out.transfer(
            adapter, 'review', capsule=capsule, target='lab', expected_root_id=target['root_id'],
            expected_account='worker', retain_forms=value))
        refused('invalid_request', adapter.compute, 'lab', 'submit', dict(request, retain_forms=value), plan)
    assert not peer.calls
    for mode in (False, True):
        if mode:
            request['retain_forms'] = True
        changed = dict(request, state='started')
        if mode:
            del changed['retain_forms']
        else:
            changed['retain_forms'] = True
        check('integrity_error', out._observe, request, changed)
        peer.replies.append(changed)
        refused('remote_protocol_error', adapter.compute, 'lab', 'status', request)
        peer.replies.append(dict(request=request, envelope={'record': {} if mode else {'retain_forms': True}}))
        refused('remote_protocol_error', adapter.compute, 'lab', 'fetch', request)
        valid = dict(request, state='queued')
        peer.replies.append(valid)
        assert adapter.compute('lab', 'submit', request, plan) == valid


@pytest.mark.parametrize('early', ['cancelled', 'worker_interrupted', 'environment_failed'])
def test_early_failure_keeps_remote_audit_choice_and_rejects_flag_changes(pair, early):
    out, peer, (plain, _) = pair
    cap = plain['capsule_id']
    if early == 'environment_failed':
        revision = out.workspace.save(json.dumps(analysis._region_graph('region', 'value')))['revision']
        cap = out.workspace.build(revision, json.dumps({'csv': 'region,value\n142,7\n002,1\n'}))['capsule_id']
    child = out.prepare(cap, peer.target, retain_forms=True)
    request, plan = out.submission(child, peer.target)
    for invalid in (0, 1, 'true', None, False):
        check('invalid_argument', peer.submit, dict(request, retain_forms=invalid), plan)
    assert not peer.directory.exists()
    assert peer.submit(request, plan) == dict(request, state='queued')
    wrong = dict(request)
    del wrong['retain_forms']
    check('request_conflict', peer.submit, wrong, plan)
    check('request_conflict', peer.status, wrong)
    if early == 'cancelled':
        assert peer.cancel(request)['state'] == early
    elif early == 'environment_failed':
        assert peer.execute(request)['state'] == 'failed'
        assert peer.request_assets(request) == dict(
            request=request, asset_plan_sha256=plan['manifest']['asset-plan.json'], submitted=True)
        assert peer.usage()['usage']['recorded_steps'] == 0
    else:
        analysis._publish(peer.directory / 'jobs' / child / 'claim.json', {'action': 'execute'})
        assert peer.status(request)['state'] == 'failed'
    reply = peer.fetch(request)
    record = reply['envelope']['record']
    assert record['retain_forms'] is True and record['error']['code'] == early and not record['steps']
    if early == 'environment_failed':
        assert record['error']['reason'] == 'asset_not_found'
    altered = deepcopy(reply)
    del altered['envelope']['record']['retain_forms']
    altered['envelope']['sha256'] = analysis._digest(altered['envelope']['record'])
    check('integrity_error', out.collect, child, peer.target, altered)
    assert not (out.workspace.capsules / cap / 'runs' / (child + '.json')).exists()
    check(early, out.collect, child, peer.target, reply)
    assert out.workspace.result(cap, child, include_failed=True)['record']['retain_forms'] is True


def test_audited_resume_requires_complete_forms_on_both_roots(pair, tmp_path, monkeypatch, record_property):
    out, peer, _ = pair
    ws = out.workspace
    install_library(ws.data, build(tmp_path / 'wheel'))
    revision = ws.save(json.dumps(_graph()))['revision']
    capsule = ws.build(revision, json.dumps(_INPUTS))['capsule_id']
    original = interpreter._run
    calls, observed = [], []

    def track(*args):
        calls.append(args[1][0]['operator_id'])
        return original(*args)

    def stop(*args):
        if args[1][0]['operator_id'] == 'operon-seed.to_csv':
            raise ValueError('interrupted writer')
        return track(*args)

    for mode in (False, True):
        parent = out.prepare(capsule, peer.target, retain_forms=mode)
        request, plan = out.submission(parent, peer.target)
        peer.submit(request, plan)
        calls.clear()
        monkeypatch.setattr(interpreter, '_run', stop)
        assert peer.execute(request)['state'] == 'failed'
        assert calls == ['operon-seed.read_table', 'operon-seed.impute']
        previous = peer.fetch(request)
        failed = previous['envelope']['record']
        assert ('form' in failed['steps'][0]['outputs']) is mode
        assert 'form' in failed['steps'][1]['outputs']
        check('step_failed', out.collect, parent, peer.target, previous)
        if not mode:
            check('resume_unavailable', lambda: out.prepare(
                capsule, peer.target, resume_from=parent, retain_forms=True))
        child = out.prepare(capsule, peer.target, resume_from=parent, retain_forms=mode)
        resumed = out.request(child, peer.target)
        if not mode:
            check('resume_unavailable', peer.submit, dict(resumed, retain_forms=True), plan)
            assert not (peer.directory / 'jobs' / child).exists()
        assert peer.submit(resumed, plan)['state'] == 'queued'
        calls.clear()
        monkeypatch.setattr(interpreter, '_run', track)
        assert peer.execute(resumed)['state'] == 'succeeded'
        assert calls == ['operon-seed.to_csv']
        result = out.collect(child, peer.target, peer.fetch(resumed))
        assert result['reused_steps'] == 2 and result['resume_from'] == parent
        assert peer.fetch(request) == previous
        if mode:
            _forms(result)
        else:
            assert 'retain_forms' not in result
            assert all('form' not in step['outputs'] for step in result['steps'])
        observed.append(dict(run=child, parent=parent, retain_forms=mode, executed=list(calls),
                             reused=result['reused_steps'], result_sha256=result['result_sha256']))
    assert observed[0]['result_sha256'] == observed[1]['result_sha256']
    assert peer.usage()['usage']['recorded_steps'] == 8
    record_property('delegated_form_resume', json.dumps(observed))


def test_remote_forms_across_tls_cli_http_mcp(restart_case, tmp_path, record_property):
    alice, peer, accounts, _, _ = restart_case
    install_library(tmp_path / 'data', build(tmp_path / 'wheel'))
    revision = alice.cli('save', graph=json.dumps(_graph()))['revision']
    cap = alice.mcp('build', revision=revision, inputs=json.dumps(_INPUTS))['capsule_id']
    observed = []
    with _receiver(peer) as (_, _, port):
        dest = _connect(tmp_path, peer, accounts, port, runs=2, steps=6)
        for mode in (False, True):
            options = {'retain_forms': True} if mode else {}
            selected = dict(dest, capsule=cap, **options)
            review = alice.http('review', **selected)
            assert review.get('retain_forms', False) is mode and review['analysis_submission'] and not review['sent']
            args = dict(selected, request_id='audit' if mode else 'ordinary', confirmation=review['confirmation'])
            job = alice.cli('delegate', **args)
            run = job['run_id']
            assert job.get('retain_forms', False) is mode
            pending = alice.mcp('review', **selected)
            assert pending['pending_runs'] == [run]
            assert alice.http('delegate', **selected, confirmation=review['confirmation'], run=run)['run_id'] == run
            receipt = _collect(alice.mcp, dest, run)
            assert receipt['state'] == 'succeeded' and receipt.get('retain_forms', False) is mode
            assert alice.http('delegate', **args)['run_id'] == run
            record = alice.mcp('result', capsule=cap, run=run)
            assert record == alice.cli('result', capsule=cap, run=run)
            assert record['revision'] == revision
            if mode:
                _forms(record)
            else:
                assert 'retain_forms' not in record
                assert all('form' not in step['outputs'] for step in record['steps'])
            observed.append(dict(run=run, retain_forms=mode, result_sha256=record['result_sha256'],
                                 steps=[dict(id=s['id'], ports=s['port_sha256'], kept=sorted(s['outputs']))
                                        for s in record['steps']]))
    assert observed[0]['result_sha256'] == observed[1]['result_sha256']
    assert [s['ports'] for s in observed[0]['steps']] == [s['ports'] for s in observed[1]['steps']]
    assert (peer / 'steps').read_text().splitlines() == [
        'operon-seed.read_table', 'operon-seed.impute', 'operon-seed.to_csv'] * 2
    record_property('delegated_form_tls', json.dumps(dict(capsule=cap, revision=revision, records=observed)))
