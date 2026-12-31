"""Destination-only queue recovery with frozen M49 inputs and account changes."""

from datetime import datetime
import hashlib
import json
from pathlib import Path
import subprocess
import sys

import pytest

from operonsi import analysis, analysis_files
from operonsi.accounts import Accounts
from operonsi.analysis_queue import work_once
from operonsi.capsules import interpreter
from operonsi.workspace_actions import perform
from test_analysis_named_outputs import _supply
from test_analysis_queue import failure, snapshot, stored
from test_table_library_status import tables
from test_workspace_actions import PATH, PRIVATE, _build, _call, _denied, local


REGIONAL = f'\ufeff地区,收入,备注\r\n142,7,{PRIVATE}\r\n002,-2,\r\n142,4,\r\n009,,\r\n'.encode()
EXPECTED = [{'group': 'Africa', 'sum': -2.0, 'mean': -2.0, 'count': 1},
            {'group': 'Asia', 'sum': 11.0, 'mean': 5.5, 'count': 2}]


@pytest.fixture
def frozen_region(local):
    accounts, ws, source = local
    source.write_bytes(REGIONAL)
    capsule = _build(accounts, analysis._region_graph('地区', '收入'))
    assert ws._verified(capsule)[1]['csv'].encode() == REGIONAL
    source.unlink()
    return accounts, ws, capsule


def _supply_on_destination(accounts, ws, capsule):
    admin = analysis.Workspace(ws.data, accounts.create('curator', role='admin')['account'])
    required, = ws.assets(capsule)['files']
    assert required['error'] == 'asset_not_found' and not required['verified']
    assert admin.assets()['files'] == [required]
    failure('not_found', admin.assets, capsule)
    sources = _supply(ws.data.parent, 'curator', required)
    _denied('invalid_argument', _call, accounts, 'link', sources=sources)
    failure('forbidden', ws.link, sources)
    receipt, = admin.link(sources)['files']
    assert receipt['sha256'] == required['selector']['sha256']
    assert ws.assets(capsule)['files'][0]['verified']
    return ws.data / 'assets/blobs' / receipt['sha256']


def _submit_without_reply(accounts, capsule, request_id):
    # Exit after durable admission, before the caller receives any run identifier.
    script = """
import os, sys
from pathlib import Path
from operonsi import analysis
from operonsi.accounts import Accounts
from operonsi.workspace_actions import perform
accounts = Accounts(sys.argv[1], sys.argv[2])
analysis.TABLES = Path(sys.argv[3])
args = {'capsule': sys.argv[4], 'request_id': sys.argv[5]}
generation = accounts.peer_generation('alice')
queued = perform(accounts, 'alice', 'submit', args, expected_generation=generation)
if queued['state'] == 'queued':
    os._exit(73)
"""
    process = subprocess.run(
        [sys.executable, '-B', '-c', script, str(accounts.data_root), str(accounts.secrets_root),
         str(analysis.TABLES), capsule, request_id],
        cwd=Path(__file__).resolve().parents[1], capture_output=True, timeout=30,
    )
    assert process.returncode == 73 and not process.stdout
    return Accounts(accounts.data_root, accounts.secrets_root)


def _no_steps(ws, capsule, run):
    record = stored(ws, capsule, run)
    assert record['status'] == 'failed' and record['error']['code'] == 'environment_failed'
    assert record['steps'] == [] and 'result' not in record and 'result_sha256' not in record
    assert not list((ws.base / 'cache').iterdir())


def test_missing_region_asset_recover_same_plan_after_library_removal_and_lost_reply(
        tables, frozen_region, monkeypatch):
    accounts, ws, capsule = frozen_region
    directory = ws.capsules / capsule
    plan = directory / 'plan.json'
    before = (plan.stat().st_mtime_ns, plan.read_bytes())
    first = _call(accounts, 'submit', capsule=capsule, request_id='original')
    with monkeypatch.context() as patch:
        patch.setattr(interpreter, '_run', lambda *a: pytest.fail('operator started without every environment'))
        assert work_once(accounts)
    failed = {**first, 'state': 'failed'}
    assert _call(accounts, 'status', run=first['run_id']) == failed
    _no_steps(ws, capsule, first['run_id'])
    _denied('environment_failed', _call, accounts, 'export', capsule=capsule, run=first['run_id'])
    first_record = directory / 'runs' / (first['run_id'] + '.json')
    failure_bytes = first_record.read_bytes()

    artifact = _supply_on_destination(accounts, ws, capsule)
    tables.rename(tables.with_name('uninstalled'))
    assert analysis.table_library()['state'] == 'absent'
    assert ws.assets(capsule)['files'][0]['verified']
    assert _call(accounts, 'submit', capsule=capsule, request_id='original') == failed
    assert not work_once(accounts)

    reopened = _submit_without_reply(accounts, capsule, 'after-supply')
    previous, pending = _call(reopened, 'list')['jobs']
    assert previous == failed and pending['state'] == 'queued'
    run = pending['run_id']
    assert run != first['run_id']
    assert _call(reopened, 'submit', capsule=capsule, request_id='after-supply') == pending
    assert work_once(reopened) and not work_once(accounts)
    finished = {**pending, 'state': 'succeeded'}
    assert _call(accounts, 'status', run=run) == finished
    assert _call(reopened, 'submit', capsule=capsule, request_id='after-supply') == finished
    record = stored(ws, capsule, run)
    assert [step['id'] for step in record['steps']] == ['regions', 'chart', 'summary']
    region = record['steps'][0]
    assert region['outputs'] == {'groups': EXPECTED}
    assert region['port_sha256']['groups'] == analysis._digest(EXPECTED)
    assert record['result'].keys() == {'chart', 'report'} and PRIVATE not in json.dumps(record)
    assert not list((ws.base / 'cache').iterdir())

    # A new run must verify assets again. Existing exports need no installed artifacts.
    artifact.write_bytes(artifact.read_bytes().replace(b'Asia', b'asia'))
    damaged = _call(accounts, 'submit', capsule=capsule, request_id='after-damage')
    assert work_once(accounts) and not work_once(reopened)
    _no_steps(ws, capsule, damaged['run_id'])
    before_reads = snapshot(ws.base)
    history = _call(reopened, 'list')
    assert history['jobs'] == [failed, finished, {**damaged, 'state': 'failed'}]
    assert history['capsules'][0]['runs'] == sorted(job['run_id'] for job in history['jobs'])
    exported = _call(reopened, 'export', capsule=capsule, run=run)
    assert exported == dict(ws.export(capsule, run), group_log={'groups': EXPECTED, 'sha256': analysis._digest(EXPECTED)})
    assert exported['groups_source'] == 'regions.groups' and exported['files'].keys() == {'chart.svg', 'report.txt'}
    assert exported['revision'] == record['revision']
    for name, expected in [('chart.svg', record['result']['chart']), ('report.txt', record['result']['report'])]:
        item = exported['files'][name]
        assert item['content'] == expected and item['bytes'] == len(expected.encode())
        assert item['sha256'] == hashlib.sha256(expected.encode()).hexdigest()
    assert PRIVATE not in json.dumps([history, exported])
    _denied('environment_failed', _call, reopened, 'export', capsule=capsule, run=first['run_id'])
    assert snapshot(ws.base) == before_reads
    assert first_record.read_bytes() == failure_bytes
    assert (plan.stat().st_mtime_ns, plan.read_bytes()) == before


@pytest.mark.parametrize('event', ['reset', 'disable'])
def test_account_change_after_region_conversion_keeps_partial_form_local(frozen_region, monkeypatch, event):
    accounts, ws, capsule = frozen_region
    _supply_on_destination(accounts, ws, capsule)
    generation = accounts.peer_generation('alice')
    queued = _call(accounts, 'submit', capsule=capsule, request_id='before-change')
    run = queued['run_id']
    original = interpreter._run

    def change_account(*args):
        outputs = original(*args)
        assert outputs.keys() == {'form', 'groups'} and outputs['groups'] == EXPECTED
        assert outputs['form']['data'] == [[1, -2.0, -2.0], [2, 11.0, 5.5]]
        assert PRIVATE not in json.dumps(outputs)
        getattr(accounts, event)('alice')
        return outputs

    with monkeypatch.context() as patch:
        patch.setattr(interpreter, '_run', change_account)
        assert work_once(accounts)
    if event == 'disable':
        _denied('permission_denied', perform, accounts, 'alice', 'list', {})
        accounts.enable('alice')
    _denied('permission_denied', perform, accounts, 'alice', 'status', {'run': run}, expected_generation=generation)
    cancelled = {**queued, 'state': 'cancelled'}
    assert _call(accounts, 'status', run=run) == cancelled
    assert _call(accounts, 'submit', capsule=capsule, request_id='before-change') == cancelled
    assert not work_once(accounts)
    record = stored(ws, capsule, run)
    step, = record['steps']
    assert step['id'] == 'regions' and step['outputs']['groups'] == EXPECTED
    assert step['outputs']['form']['data'] == [[1, -2.0, -2.0], [2, 11.0, 5.5]]
    assert step['port_sha256'] == {k: analysis._digest(value) for k, value in step['outputs'].items()}
    assert step['outputs_sha256'] == analysis._digest(step['outputs'])
    assert PRIVATE not in json.dumps(record)
    assert 'result' not in record and not list((ws.base / 'cache').iterdir())
    _denied('cancelled', _call, accounts, 'export', capsule=capsule, run=run)
    assert PRIVATE not in json.dumps(_call(accounts, 'list'))
    current = _call(accounts, 'submit', capsule=capsule, request_id='after-change')
    assert work_once(accounts) and not work_once(accounts)
    assert current['run_id'] != run
    bundle = _call(accounts, 'export', capsule=capsule, run=current['run_id'])
    assert bundle['groups_source'] == 'regions.groups' and bundle['files'].keys() == {'chart.svg', 'report.txt'}
    assert bundle['group_log'] == {'groups': EXPECTED, 'sha256': analysis._digest(EXPECTED)}
    assert PRIVATE not in json.dumps(bundle)


def test_recreated_account_can_reuse_request_and_plan_but_not_the_pending_run(local):
    accounts, previous, source = local
    capsule = _build(accounts)
    generation = accounts.peer_generation('alice')
    reopened = _submit_without_reply(accounts, capsule, 'same-request')
    old, = _call(reopened, 'list')['jobs']
    before = snapshot(previous.base)

    created = datetime.fromisoformat(accounts._peer_account('alice')['created_at'])
    accounts.delete('alice')
    accounts = Accounts(accounts.data_root, accounts.secrets_root, now=created)
    current = analysis.Workspace(accounts.data_root, accounts.create('alice')['account'])
    assert current.base != previous.base
    fresh = analysis_files.directory(current) / PATH
    fresh.parent.mkdir(parents=True)
    fresh.write_bytes(source.read_bytes())
    assert _build(accounts) == capsule
    _denied('permission_denied', perform, reopened, 'alice', 'list', {}, expected_generation=generation)
    _denied('not_found', _call, reopened, 'status', run=old['run_id'])
    assert _call(reopened, 'list')['jobs'] == []
    queued = _call(reopened, 'submit', capsule=capsule, request_id='same-request')
    assert queued['run_id'] != old['run_id']
    assert work_once(accounts) and not work_once(reopened)
    assert _call(accounts, 'list')['jobs'] == [{**queued, 'state': 'succeeded'}]
    assert snapshot(previous.base) == before
