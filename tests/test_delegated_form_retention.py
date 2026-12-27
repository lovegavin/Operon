"""Remote run selection and receipts under docs/protocol/capsule-run.md."""

from copy import deepcopy
import json

import pytest

from operon import analysis
from operon.capsules import interpreter
from operon.libraries import install_library
from runtime_assets import install as install_runtime
from scripts.build_official_library import build
from historical_capsule import current_two_writers, prior_form_pair, without_port_digests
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
        dest = _connect(tmp_path, peer, accounts, port, runs=3, steps=9)
        review = alice.http('review', **dest, capsule=cap)
        first = alice.cli('delegate', **dest, capsule=cap, request_id='unavailable',
                          confirmation=review['confirmation'])['run_id']
        assert _collect(alice.mcp, dest, first)['state'] == 'failed'
        alice.cli('result', capsule=cap, run=first, error='environment_failed')
        incoming = accounts.data_root / 'incoming' / accounts.compute_binding('worker', dest['expected_root_id'])
        blocked = incoming / 'capsules' / cap / 'runs' / (first + '.json')
        before = blocked.read_bytes()
        failure = json.loads(before)['record']
        assert failure['error']['reason'] == 'asset_not_found' and failure['steps'] == [] and 'result' not in failure
        assert not (peer / 'steps').exists() and not list((incoming / 'cache').glob('*'))
        asset = install_runtime(accounts.data_root)
        assert asset['sha256'] in failure['error']['message']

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
    assert blocked.read_bytes() == before and not list((incoming / 'cache').glob('*'))
    assert not list(incoming.parent.glob('.rt-*'))
    record_property('delegated_form_tls', json.dumps(dict(capsule=cap, revision=revision, records=observed,
        blocked=failure, runtime=asset['sha256'], acceptance=False)))


@pytest.mark.parametrize("case", ["collect", "result", "fetch", "pending", "resume"])
def test_current_delegation_rejects_prior_record_shape(pair, case, record_property):
    from operon.analysis_delegation import Outbox

    out, peer, _ = pair
    ws = out.workspace
    cap = current_two_writers(ws)
    raw = (ws.capsules / cap / "plan.json").read_bytes()
    original = ws.run(cap, retain_forms=True)
    run = out.prepare(cap, peer.target, "new")
    request, plan = out.submission(run, peer.target)
    assert "retain_forms" not in request
    peer.submit(request, plan)
    assert peer.execute(request)["state"] == "succeeded"
    reply = peer.fetch(request)
    current = reply["envelope"]["record"]
    assert current["result"] == original["result"] and set(current["result"]) == {"x", "summary.report"}
    assert all("port_sha256" in step for step in current["steps"])
    assert "form" not in current["steps"][0]["outputs"] and original["steps"][0]["outputs"]["form"]
    replaced = without_port_digests(original, run)
    envelope = dict(record=replaced, sha256=analysis._digest(replaced))
    local = ws.capsules / cap / "runs" / (run + ".json")
    remote = peer.directory / "capsules" / cap / "runs" / (run + ".json")
    again = Outbox(ws)
    assert again.prepare(cap, peer.target, "new") == run
    if case == "collect":
        check("integrity_error", again.collect, run, peer.target, dict(request=request, envelope=envelope))
        assert not local.exists()
        assert again.collect(run, peer.target, reply) == ws.result(cap, run) == current
    elif case == "result":
        again.collect(run, peer.target, reply)
        local.write_bytes(analysis._encode(envelope))
        check("integrity_error", ws.result, cap, run)
        check("integrity_error", ws.export_capsule, cap, run)
        assert ws.list(capsule=cap)["unavailable_count"] == 1
    elif case == "fetch":
        remote.write_bytes(analysis._encode(envelope))
        check("integrity_error", peer.fetch, request)
        check("integrity_error", peer.status, request)
        check("integrity_error", peer.usage)
    elif case == "pending":
        remote.unlink()
        job = peer.directory / "jobs" / run
        (job / "published.json").unlink()
        binding = analysis._digest(request)
        analysis._publish(peer._runs._staging(run), dict(outcome=envelope, sha256=analysis._digest([binding, envelope])))
        check("integrity_error", peer.fetch, request)
        assert not remote.exists()
    else:
        interrupted = peer._runs._interruption(cap, run, current["revision"], replaced["steps"][:1])
        remote.write_bytes(analysis._encode(interrupted))
        resume = dict(run_id=run, count=1, sha256=interrupted["sha256"])
        child = dict(request, run_id="run_" + "d" * 32, resume=resume)
        check("integrity_error", peer.submit, child, plan)
        assert not (peer.directory / "jobs" / child["run_id"] / "request.json").exists()
        local.parent.mkdir(exist_ok=True)
        local.write_bytes(analysis._encode(interrupted))
        check("integrity_error", lambda: again.prepare(cap, peer.target, resume_from=run))
    assert (ws.capsules / cap / "plan.json").read_bytes() == raw
    record_property("delegated_record_contract", json.dumps(dict(case=case, run=run, capsule=cap,
        original=original["run_id"], record_sha256=reply["envelope"]["sha256"], files=current["file_sha256"])))


def test_prior_delegation_keeps_original_bytes_and_refuses_new_jobs(pair, monkeypatch, record_property):
    from hashlib import sha256

    raw, old = prior_form_pair()
    out, peer, _ = pair
    original = json.loads(old)["record"]
    cap, run = original["capsule_id"], original["run_id"]
    request = dict(capsule_id=cap, run_id=run, target=peer.target)
    receipt = dict(request=request, sha256=analysis._digest(request))
    ws = out.workspace
    local = ws.capsules / cap
    local.mkdir()
    (local / "plan.json").write_bytes(raw)
    monkeypatch.setattr(interpreter, "_prepare", lambda *a, **kw: pytest.fail("prepared an archived plan"))
    monkeypatch.setattr(interpreter, "_run", lambda *a, **kw: pytest.fail("executed an archived plan"))
    check("invalid_plan", out.prepare, cap, peer.target)
    check("invalid_plan", peer.submit, request, json.loads(raw))
    job = peer.directory / "jobs" / run
    remote = peer.directory / "capsules" / cap
    outgoing = out.directory / (run + ".json")
    assert not job.exists() and not remote.exists() and not outgoing.exists()
    analysis._publish(outgoing, receipt)
    analysis._publish(job / "request.json", receipt)
    analysis._publish(job / "claim.json", {"action": "execute"})
    remote_run = remote / "runs" / (run + ".json")
    remote_run.parent.mkdir(parents=True)
    (remote / "plan.json").write_bytes(raw)
    remote_run.write_bytes(old)
    assert out.collect(run, peer.target, peer.fetch(request)) == original
    assert ws.result(cap, run) == original
    check("invalid_plan", lambda: out.prepare(cap, peer.target, resume_from=run))
    child = dict(request, run_id="run_" + "f" * 32, resume=dict(run_id=run, count=1, sha256=json.loads(old)["sha256"]))
    check("invalid_plan", peer.submit, child, json.loads(raw))
    assert not (peer.directory / "jobs" / child["run_id"]).exists()
    assert (local / "plan.json").read_bytes() == (remote / "plan.json").read_bytes() == raw
    assert (local / "runs" / (run + ".json")).read_bytes() == remote_run.read_bytes() == old
    assert (job / "request.json").read_bytes() == outgoing.read_bytes() == analysis._encode(receipt)
    outgoing.unlink()
    assert ws.result(cap, run) == original
    check("invalid_plan", out.prepare, cap, peer.target, "lost")
    assert not outgoing.exists()
    record_property("prior_delegated_read_only", json.dumps(dict(
        capsule=cap, run=run, plan_sha256=sha256(raw).hexdigest(), original_sha256=sha256(old).hexdigest(),
        unchanged=True, rejected=["prepare", "submit", "resume", "submit_resume", "retry"], executions=0)))


@pytest.mark.parametrize("audit", [False, True])
def test_both_local_receipts_bind_boolean_without_changing_wire_request(pair, audit):
    out, peer, (first, plan) = pair
    cap = first["capsule_id"]
    run = out.prepare(cap, peer.target, "retry", retain_forms=audit)
    request = out.request(run, peer.target)
    assert request == dict(first, run_id=run, **({"retain_forms": True} if audit else {}))
    peer.submit(request, plan)
    outgoing = out.directory / (run + ".json")
    incoming = peer.directory / "jobs" / run / "request.json"
    binding = dict(request=request, retain_forms=audit)
    receipt = analysis._encode(dict(binding, sha256=analysis._digest(binding)))
    assert outgoing.read_bytes() == incoming.read_bytes() == receipt
    stamp = out._submission_path(run)
    saved = analysis._read(stamp)
    assert saved["retain_forms"] is audit
    for wrong in (int(audit), not audit, None):
        stamp.write_bytes(analysis._encode(dict(saved, retain_forms=wrong)))
        check("integrity_error", out._submitted, request)
    stamp.write_bytes(analysis._encode(saved))
    assert out.prepare(cap, peer.target, "retry", retain_forms=audit) == run
    assert peer.submit(request, plan)["state"] == "queued"
    for wrong in (dict(binding, retain_forms=int(audit)), dict(binding, retain_forms=not audit), dict(request=request)):
        data = analysis._encode(dict(wrong, sha256=analysis._digest(binding)))
        incoming.write_bytes(data)
        outgoing.write_bytes(data)
        check("integrity_error", peer.status, request)
        check("integrity_error", out.request, run, peer.target)
    # Original receipts have no separate retention field. Matching retries must preserve them.
    unbound = analysis._encode(dict(request=request, sha256=analysis._digest(request)))
    stamp.write_bytes(analysis._encode(dict(submitted=saved["submitted"], sha256=analysis._digest(
        [out.workspace.base.name, request, saved["submitted"]]))))
    outgoing.write_bytes(unbound)
    incoming.write_bytes(unbound)
    assert out.prepare(cap, peer.target, "retry", retain_forms=audit) == run
    assert peer.submit(request, plan)["state"] == "queued"
    assert outgoing.read_bytes() == incoming.read_bytes() == unbound


@pytest.mark.parametrize("legacy", [False, True])
def test_missing_outgoing_receipt_cannot_change_an_existing_run(pair, legacy):
    out, peer, _ = pair
    ws = out.workspace
    cap = current_two_writers(ws)
    run = out.prepare(cap, peer.target, "lost")
    request, plan = out.submission(run, peer.target)
    outgoing = out.directory / (run + ".json")
    stamp = out._submission_path(run)
    if legacy:
        # A previous root stored only its submission time and request checksum.
        saved = analysis._read(stamp)["submitted"]
        stamp.write_bytes(analysis._encode(dict(submitted=saved, sha256=analysis._digest([ws.base.name, request, saved]))))
        outgoing.write_bytes(analysis._encode(dict(request=request, sha256=analysis._digest(request))))
    before = stamp.read_bytes(), outgoing.read_bytes()
    assert out._submitted(request) > 0
    peer.submit(request, plan)
    assert peer.execute(request)["state"] == "succeeded"
    original = out.collect(run, peer.target, peer.fetch(request))
    result = ws.capsules / cap / "runs" / (run + ".json")
    outgoing.unlink()
    if legacy:
        assert ws.result(cap, run) == original
    else:
        check("integrity_error", ws.result, cap, run)
    assert out.prepare(cap, peer.target, "lost") == run
    assert ws.result(cap, run) == original
    assert (stamp.read_bytes(), outgoing.read_bytes()) == before
    record = without_port_digests(ws.run(cap, retain_forms=True), run)
    envelope = dict(record=record, sha256=analysis._digest(record))
    result.write_bytes(analysis._encode(envelope))
    outgoing.unlink()
    check("integrity_error", ws.result, cap, run)
    check("integrity_error", ws.export_capsule, cap, run)
    assert out.prepare(cap, peer.target, "lost") == run
    assert (stamp.read_bytes(), outgoing.read_bytes()) == before
    check("integrity_error", ws.result, cap, run)
    outgoing.write_bytes(analysis._encode(dict(request=request, sha256=analysis._digest(request))))
    check("integrity_error", ws.result, cap, run)
    assert result.read_bytes() == analysis._encode(envelope)


def test_synchronous_dispatch_requires_attempt_on_current_plan(pair):
    out, _, _ = pair
    ws = out.workspace
    cap = current_two_writers(ws)
    current = ws.run(cap, "sync")
    run = current["run_id"]
    path = ws.capsules / cap / "runs" / (run + ".json")
    record = dict(run_id=run, capsule_id=cap, revision=current["revision"], status="failed", steps=[],
                  compute_node="n1", compute_node_selection="auto", compute_node_score=1,
                  error=dict(code="compute_node_unavailable", message="lost"))
    graph, _, operators = ws._verified(cap)
    with pytest.raises(ValueError, match="missing interrupted step"):
        interpreter.verify_record(record, graph, operators)
    path.write_bytes(analysis._encode(dict(record=record, sha256=analysis._digest(record))))
    check("integrity_error", lambda: ws.result(cap, run, include_failed=True))
    check("integrity_error", ws.run, cap, "sync")
    record["interrupted_step"] = interpreter.interrupted_step(graph["nodes"][0])
    path.write_bytes(analysis._encode(dict(record=record, sha256=analysis._digest(record))))
    assert ws.result(cap, run, include_failed=True)["record"] == record
