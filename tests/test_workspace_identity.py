"""Creation identity survives credential changes and cannot be reassigned on deletion."""

from datetime import datetime, timedelta, timezone
import hashlib
import json
import os

import pytest

from operonsi import analysis, analysis_files
from operonsi.accounts import Accounts, AccountsError
from operonsi.workspace_actions import perform
from runtime_assets import install


NOW = datetime(2026, 1, 1, tzinfo=timezone.utc)


def _accounts(root, now=NOW):
    return Accounts(root / 'data', root / 'secrets', now=now)


def _error(code, method, *args):
    with pytest.raises(AccountsError) as caught:
        method(*args)
    assert caught.value.code == code


def test_fixed_and_rewound_clocks_cannot_reuse_names_after_restart_even_without_files(tmp_path):
    accounts = _accounts(tmp_path)
    password = accounts.create('user')['password']
    first = accounts.list()[0]['created_at']
    assert datetime.fromisoformat(first) == NOW
    assert not (accounts.data_root / 'analysis').exists()
    accounts.delete('user')
    times = {first}
    for offset in (0, 0, -86400, 0):
        accounts = _accounts(tmp_path, lambda: NOW + timedelta(seconds=offset))
        actor = accounts.create('user', password=password)['account']
        assert actor['created_at'] not in times
        times.add(actor['created_at'])
        assert _accounts(tmp_path).list()[0]['created_at'] == actor['created_at']
        accounts.delete('user')
    assert len(times) == 5
    assert not (accounts.data_root / 'analysis').exists()
    assert _accounts(tmp_path).create('other')['account']['created_at'] == first
    assert accounts.verify_audit_chain()


def test_legacy_store_keeps_existing_workspace_and_skips_previously_deleted_directories(tmp_path):
    accounts = _accounts(tmp_path)
    password = accounts.create('user')['password']
    original = json.loads(accounts.accounts_path.read_bytes())
    record = original['accounts']['user']
    record['created_at'] = NOW.isoformat(timespec='seconds')
    record.pop('peer_generation')
    legacy = {'schema': original['schema'], 'accounts': {'user': record}}
    accounts.accounts_path.write_text(json.dumps(legacy), encoding='utf-8')
    started = analysis.Workspace(accounts.data_root, record)
    source = analysis_files.directory(started) / 'old.csv'
    assert source.parent.is_dir()
    source.write_bytes(b'group,value\nA,2\n')
    install(accounts.data_root)
    example = analysis.discover()['example']
    revision = started.save(json.dumps(example['graph']))['revision']
    item = analysis_files.inspect_file(started, '~/data/old.csv', graph_inputs=True)
    capsule = analysis_files.build(started, revision, {'csv': item})['capsule_id']
    result = started.run(capsule, 'before-account-migration')
    args = {'run': result['run_id'], 'capsule': result['capsule_id']}
    expected = started.export(**args)
    accounts = _accounts(tmp_path)
    assert analysis.Workspace(accounts.data_root, accounts.list()[0]).export(**args) == expected
    token = accounts.login_remote('user', password)['session_token']
    assert accounts.verify_remote_binding(token) == ('user', accounts.peer_generation('user'))
    accounts.change_password('user', password, 'replacement-password')
    _error('remote_session_invalid', accounts.verify_remote_binding, token)
    accounts.disable('user')
    accounts.enable('user')
    assert _accounts(tmp_path).list()[0]['created_at'] == record['created_at']
    reopened = _accounts(tmp_path)
    assert analysis.Workspace(reopened.data_root, reopened.list()[0]).export(**args) == expected

    # Simulate a prior deletion from a store that did not track retired names.
    accounts.accounts_path.write_text(json.dumps({'schema': original['schema'], 'accounts': {}}))
    for offset in range(3):
        identity = {'username': 'user', 'created_at': (NOW + timedelta(microseconds=offset)).isoformat(
            timespec='microseconds')}
        workspace = analysis.Workspace(accounts.data_root, identity)
        folder = workspace.base / 'inputs'
        folder.mkdir(parents=True)
        (folder / 'old.csv').write_bytes(b'group,value\nB,3\n')
    created = _accounts(tmp_path).create('user')['account']
    assert datetime.fromisoformat(created['created_at']) == NOW + timedelta(microseconds=3)
    assert perform(accounts, 'user', 'files', {}) == {'files': [], 'directories': []}
    assert perform(accounts, 'user', 'list', {}) == {'graphs': [], 'capsules': [], 'jobs': []}
    assert started.export(**args) == expected


def test_bootstrap_honours_the_deleted_accounts_last_workspace_and_precision(tmp_path):
    accounts = _accounts(tmp_path)
    previous = accounts.create('admin')['account']
    folder = analysis_files.directory(analysis.Workspace(accounts.data_root, previous))
    assert folder.is_dir()
    (folder / 'not-mine.csv').write_bytes(b'group,value\nA,2\n')
    accounts.delete('admin')
    accounts = _accounts(tmp_path)
    accounts.mint_bootstrap_token()
    new = accounts.bootstrap()['account']
    assert new['role'] == 'admin' and new['is_owner']
    assert datetime.fromisoformat(new['created_at']) == NOW + timedelta(microseconds=1)
    assert perform(accounts, 'admin', 'files', {}) == {'files': [], 'directories': []}


def test_session_binding_checks_expiry_revocation_and_active_generation_without_changing_public_record(tmp_path):
    accounts = _accounts(tmp_path)
    password = accounts.create('user')['password']
    live = accounts.login_remote('user', password)['session_token']
    assert accounts.verify_remote_binding(live) == ('user', accounts.peer_generation('user'))
    assert accounts.verify_remote_session(live).keys() == {'sub', 'role', 'created_at', 'expires_at', 'revoked_at'}
    later = _accounts(tmp_path, NOW + timedelta(days=7))
    _error('remote_session_expired', later.verify_remote_binding, live)
    accounts.revoke_remote_session(live)
    _error('remote_session_revoked', accounts.verify_remote_binding, live)
    fresh = accounts.issue_remote_session('user')['session_token']
    accounts.delete('user')
    accounts.create('user', password=password)
    _error('remote_session_invalid', accounts.verify_remote_binding, fresh)


def test_interrupted_deletion_is_atomic_and_an_old_snapshot_cannot_restore_the_account(tmp_path, monkeypatch):
    accounts = _accounts(tmp_path)
    before = accounts.create('user')['account']
    stale = accounts._load_accounts()
    original = accounts.accounts_path.read_bytes()
    replace = os.replace

    def interrupted(src, dst):
        if dst == accounts.accounts_path:
            raise OSError('test write failure')
        return replace(src, dst)

    with monkeypatch.context() as patch:
        patch.setattr(os, 'replace', interrupted)
        with pytest.raises(OSError, match='test write failure'):
            accounts.delete('user')
    assert accounts.accounts_path.read_bytes() == original
    assert _accounts(tmp_path).list() == [before]
    accounts.delete('user')
    retired = accounts.accounts_path.read_bytes()
    _error('account_changed', accounts._save_accounts, stale)
    assert accounts.accounts_path.read_bytes() == retired
    new = _accounts(tmp_path).create('user')['account']
    assert new['created_at'] != before['created_at']
    _error('account_changed', accounts._save_accounts, stale)
    assert _accounts(tmp_path).list() == [new]


def test_creation_time_cannot_overflow_and_reuse_a_retired_name(tmp_path):
    maximum = datetime.max.replace(tzinfo=timezone.utc)
    accounts = _accounts(tmp_path, maximum)
    accounts.create('user')
    accounts.delete('user')
    retired = accounts.accounts_path.read_bytes()
    _error('state_corrupt', _accounts(tmp_path).create, 'user')
    assert accounts.accounts_path.read_bytes() == retired and accounts.list() == []


@pytest.mark.parametrize('value', ['2026-12-31T23:59:60.000000+00:00', '2026-01-01', {}, None])
def test_invalid_retired_identity_cannot_silently_reset_the_clock(tmp_path, value):
    accounts = _accounts(tmp_path)
    accounts.create('user')
    accounts.delete('user')
    document = json.loads(accounts.accounts_path.read_bytes())
    key = hashlib.sha256(b'user').hexdigest()
    document.setdefault('retired_created_at', {})[key] = value
    before = json.dumps(document).encode()
    accounts.accounts_path.write_bytes(before)
    _error('state_corrupt', _accounts(tmp_path).create, 'user')
    assert accounts.accounts_path.read_bytes() == before
