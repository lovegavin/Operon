"""Saving the same server twice must reuse its profile instead of adding one."""
from types import SimpleNamespace

from src.web.remote_service import RemoteManager


def manager(tmp_path):
    return RemoteManager(SimpleNamespace(directory=tmp_path))


BASE = {
    'name': 'srv',
    'host': '172.22.148.93',
    'username': 'lihj',
    'auth': 'key',
    'key_path': '/home/lihj/.ssh/id_rsa',
    'environment': 'managed',
    'managed_root': '/public/home/lihj/OperonSI',
}


def test_saving_the_same_server_reuses_one_profile(tmp_path):
    remote = manager(tmp_path)
    first = remote.save(dict(BASE, name='srv'))
    second = remote.save(dict(BASE, name='srv renamed'))
    assert first['id'] == second['id']
    assert list(remote.state['profiles']) == [first['id']]
    assert remote.state['profiles'][first['id']]['name'] == 'srv renamed'


def test_a_different_managed_root_stays_a_separate_profile(tmp_path):
    remote = manager(tmp_path)
    first = remote.save(dict(BASE))
    second = remote.save(dict(BASE, name='other root', managed_root='/data/lihj/OperonSI'))
    assert first['id'] != second['id']
    assert len(remote.state['profiles']) == 2


def test_a_different_account_is_not_merged(tmp_path):
    remote = manager(tmp_path)
    first = remote.save(dict(BASE))
    second = remote.save(dict(BASE, name='other user', username='other'))
    assert first['id'] != second['id']
