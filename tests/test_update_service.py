"""Contract tests for ``operon.updates`` (check, prepare, apply)."""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

import pytest

import operon.updates as updates
from operon.github_release import Asset, NotFound, Offline, Release, version_key

VERSION = '5.12.26'
PAYLOAD = b'new-operon-payload' * 128


def sha(data):
    return hashlib.sha256(data).hexdigest()


def make_identity(tmp_path, version='5.12.22'):
    return updates.Identity(
        install_root=tmp_path,
        workspace=tmp_path / 'workspace',
        version=version,
        build='abc123',
        platform='windows',
        arch='x64',
    )


def setup_asset(platform='Windows', arch='x64'):
    name = f'Operon_Setup_{VERSION}_{platform}_{arch}.exe'
    url = f'https://github.com/acme/operon/releases/download/v{VERSION}/{name}'
    return Asset(name, url, len(PAYLOAD), sha(PAYLOAD))


def release(*assets, version=VERSION, prerelease=False):
    return Release(
        tag=f'v{version}',
        name=f'Operon Studio {version}',
        version=version,
        draft=False,
        prerelease=prerelease,
        published_at='2026-12-03T00:00:00Z',
        assets=tuple(assets),
    )


class FakeClient:
    repository = 'acme/operon'

    def __init__(self, value=None, error=None):
        self.value = value
        self.error = error
        self.calls = []
        self.last_fetch_stale = False
        self.cache_age = 12.5

    def latest_release(self, *, channel='stable', refresh=False):
        self.calls.append((channel, refresh))
        if self.error is not None:
            raise self.error
        return self.value

    def download(self, asset, destination, *, expected_sha256=None, progress=None):
        destination = Path(destination)
        destination.parent.mkdir(parents=True, exist_ok=True)
        data = PAYLOAD
        destination.write_bytes(data)
        if progress is not None:
            progress(len(data), len(data))
        return destination


def test_check_reports_up_to_date(tmp_path):
    client = FakeClient(release(setup_asset()))
    status = updates.check(identity=make_identity(tmp_path, VERSION), client=client)
    assert status['state'] == 'up_to_date'
    assert status['format'] == updates.FORMAT
    assert 'is the latest stable release' in status['message']
    assert status['asset']['sha256'] == sha(PAYLOAD)


def test_check_reports_update_available(tmp_path):
    client = FakeClient(release(setup_asset()))
    status = updates.check(identity=make_identity(tmp_path), client=client)
    assert status['state'] == 'update_available'
    # The asset is JSON-serialised for the API: platform/arch must be strings,
    # never the (platform, arch) tuple the Asset helper exposes.
    assert status['asset']['platform'] == 'windows'
    assert status['asset']['arch'] == 'x64'
    assert status['latest_version'] == VERSION
    assert status['release_tag'] == f'v{VERSION}'
    assert status['download'] is None
    assert VERSION in status['message']


def test_check_reports_unsupported_platform(tmp_path):
    linux = setup_asset('Linux', 'x64')
    client = FakeClient(release(linux))
    status = updates.check(identity=make_identity(tmp_path), client=client)
    assert status['state'] == 'unsupported_platform'
    assert 'windows/x64' in status['message']


def test_check_reports_offline_without_raising(tmp_path):
    client = FakeClient(error=Offline('no network', detail='dns'))
    status = updates.check(identity=make_identity(tmp_path), client=client)
    assert status['state'] == 'offline'
    assert 'unreachable' in status['message']


def test_check_reports_no_release(tmp_path):
    client = FakeClient(error=NotFound('404'))
    status = updates.check(identity=make_identity(tmp_path), client=client)
    assert status['state'] == 'no_release'


def test_check_can_be_disabled(tmp_path, monkeypatch):
    monkeypatch.setenv('OPERON_UPDATES', 'off')
    client = FakeClient(release(setup_asset()))
    status = updates.check(identity=make_identity(tmp_path), client=client)
    assert status['state'] == 'disabled'
    assert client.calls == []


def test_check_rejects_unknown_channel(tmp_path):
    with pytest.raises(updates.UpdateError):
        updates.check(identity=make_identity(tmp_path), client=FakeClient(), channel='nightly')


def test_prepare_downloads_and_records_state(tmp_path):
    client = FakeClient(release(setup_asset()))
    identity = make_identity(tmp_path)
    status = updates.prepare(identity=identity, client=client)
    download = status['download']
    assert Path(download['path']).is_file()
    assert download['sha256'] == sha(PAYLOAD)
    assert download['size_bytes'] == len(PAYLOAD)
    assert 'verified' in status['message']
    stored = json.loads((tmp_path / 'workspace' / 'tmp' / 'updates' / 'state.json')
                        .read_text(encoding='utf-8'))
    assert stored['download']['sha256'] == sha(PAYLOAD)
    assert stored['format'] == updates.FORMAT


def test_prepare_refuses_when_already_latest(tmp_path):
    client = FakeClient(release(setup_asset()))
    with pytest.raises(updates.UpdateError):
        updates.prepare(identity=make_identity(tmp_path, VERSION), client=client)


def _write_installer(path, exit_code=0, result=None):
    payload = json.dumps(result or {'success': True, 'version': VERSION})
    path.write_text(
        'import json, sys\n'
        'argv = sys.argv[1:]\n'
        "target = argv[argv.index('--result') + 1] if '--result' in argv else None\n"
        f'payload = {payload!r}\n'
        'if target:\n'
        "    open(target, 'w', encoding='utf-8').write(payload)\n"
        f'sys.exit({exit_code})\n',
        encoding='utf-8',
    )
    return path


def test_apply_runs_installer_and_reports_result(tmp_path):
    client = FakeClient(release(setup_asset()))
    identity = make_identity(tmp_path)
    updates.prepare(identity=identity, client=client)
    installer = _write_installer(tmp_path / 'setup.py')
    receipt = updates.apply(identity=identity, installer=installer,
                            command_prefix=[sys.executable])
    assert receipt['state'] == 'applied'
    assert receipt['exit_code'] == 0
    assert receipt['result']['version'] == VERSION
    assert 'restart the application' in receipt['message']
    assert receipt['installer'].endswith('setup.py')


def test_apply_rejects_a_clean_installer_that_did_not_switch_version(tmp_path):
    client = FakeClient(release(setup_asset()))
    identity = make_identity(tmp_path)
    updates.prepare(identity=identity, client=client)
    (tmp_path / 'installation.json').write_text(
        json.dumps({'version': '5.12.22'}), encoding='utf-8')
    installer = _write_installer(tmp_path / 'setup.py')
    with pytest.raises(updates.UpdateError) as error:
        updates.apply(identity=identity, installer=installer,
                      command_prefix=[sys.executable])
    assert 'did not take effect' in str(error.value)
    assert error.value.detail['installed_version_after'] == '5.12.22'


def test_apply_records_the_installed_version_after_a_successful_switch(tmp_path):
    client = FakeClient(release(setup_asset()))
    identity = make_identity(tmp_path)
    updates.prepare(identity=identity, client=client)
    installer = _write_installer(
        tmp_path / 'setup.py', result={'success': True, 'version': VERSION})
    (tmp_path / 'installation.json').write_text(
        json.dumps({'version': VERSION}), encoding='utf-8')
    receipt = updates.apply(identity=identity, installer=installer,
                            command_prefix=[sys.executable])
    assert receipt['installed_version_after'] == VERSION
    assert receipt['state'] == 'applied'


def test_apply_reports_the_version_that_was_running_before(tmp_path):
    client = FakeClient(release(setup_asset()))
    identity = make_identity(tmp_path, version='5.12.22')
    updates.prepare(identity=identity, client=client)
    installer = _write_installer(tmp_path / 'setup.py')
    receipt = updates.apply(identity=identity, installer=installer,
                            command_prefix=[sys.executable])
    assert receipt['installed_version_before'] == '5.12.22'
    assert receipt['download']['version'] == VERSION


def test_apply_surfaces_installer_failure(tmp_path):
    client = FakeClient(release(setup_asset()))
    identity = make_identity(tmp_path)
    updates.prepare(identity=identity, client=client)
    installer = _write_installer(tmp_path / 'setup.py', exit_code=3)
    with pytest.raises(updates.UpdateError) as error:
        updates.apply(identity=identity, installer=installer, command_prefix=[sys.executable])
    assert 'exited with code 3' in str(error.value)


def test_apply_requires_a_download(tmp_path):
    with pytest.raises(updates.UpdateError):
        updates.apply(identity=make_identity(tmp_path), installer=tmp_path / 'missing.exe')


def test_apply_rejects_a_tampered_payload(tmp_path):
    client = FakeClient(release(setup_asset()))
    identity = make_identity(tmp_path)
    status = updates.prepare(identity=identity, client=client)
    Path(status['download']['path']).write_bytes(b'corrupted')
    with pytest.raises(Exception) as error:
        updates.apply(identity=identity, installer=tmp_path / 'missing.exe')
    assert 'changed after it was verified' in str(error.value)


def test_apply_refuses_while_jobs_run(tmp_path):
    client = FakeClient(release(setup_asset()))
    identity = make_identity(tmp_path)
    updates.prepare(identity=identity, client=client)
    job = tmp_path / 'workspace' / 'jobs' / 'job-1'
    job.mkdir(parents=True)
    (job / 'job.json').write_text(json.dumps({'state': 'running'}), encoding='utf-8')
    installer = _write_installer(tmp_path / 'setup.py')
    with pytest.raises(updates.JobsRunning):
        updates.apply(identity=identity, installer=installer, command_prefix=[sys.executable])


def test_running_jobs_ignores_finished_records(tmp_path):
    identity = make_identity(tmp_path)
    for name, state in (('done', 'completed'), ('live', 'running'), ('bad', '')):
        entry = tmp_path / 'workspace' / 'jobs' / name
        entry.mkdir(parents=True)
        (entry / 'job.json').write_text(json.dumps({'state': state}), encoding='utf-8')
    assert updates.running_jobs(identity) == ['live']


def test_apply_uses_environment_installer(tmp_path, monkeypatch):
    client = FakeClient(release(setup_asset()))
    identity = make_identity(tmp_path)
    updates.prepare(identity=identity, client=client)
    installer = _write_installer(tmp_path / 'setup.py')
    monkeypatch.setenv('OPERON_UPDATE_INSTALLER', str(installer))
    receipt = updates.apply(identity=identity, command_prefix=[sys.executable])
    assert receipt['state'] == 'applied'


def test_status_without_state_is_explicit(tmp_path):
    status = updates.status(identity=make_identity(tmp_path))
    assert status['state'] == 'idle'
    assert 'No update has been checked' in status['message']


def test_version_key_orders_versions_for_the_check(tmp_path):
    assert version_key('5.12.26') > version_key('5.12.22')
    assert version_key('5.12.26-rc1') < version_key('5.12.26')
    assert version_key('5.13.0-rc1') > version_key('5.12.26')


def test_prepare_and_status_report_the_ready_state(tmp_path):
    client = FakeClient(release(setup_asset()))
    identity = make_identity(tmp_path)
    receipt = updates.prepare(identity=identity, client=client)
    assert receipt['state'] == 'ready'
    assert updates.status(identity=identity)['state'] == 'ready'


def test_apply_runs_the_downloaded_payload_without_a_copy_beside_the_app(tmp_path, monkeypatch):
    """A verified download is the installer; the user must not need to move it."""
    blob = b'MZ-setup'
    payload = (tmp_path / 'workspace' / 'tmp' / 'updates' / VERSION
               / f'Operon-Setup-{VERSION}.exe')
    payload.parent.mkdir(parents=True)
    payload.write_bytes(blob)
    identity = make_identity(tmp_path)
    updates._write_state(identity, {
        'format': updates.FORMAT,
        'state': 'ready',
        'download': {'version': VERSION, 'path': str(payload),
                     'sha256': sha(blob), 'size_bytes': len(blob)},
    })
    seen = {}

    class Finished:
        returncode = 0
        stdout = ''
        stderr = ''

    def fake_run(argv, **kwargs):
        seen['argv'] = list(argv)
        result = Path(argv[argv.index('--result') + 1])
        result.parent.mkdir(parents=True, exist_ok=True)
        result.write_text(json.dumps({'success': True}), encoding='utf-8')
        return Finished()

    monkeypatch.setattr(updates.subprocess, 'run', fake_run)
    receipt = updates.apply(identity=identity)
    assert seen['argv'][0] == str(payload)
    assert '--install-dir' in seen['argv']
    assert receipt['state'] == 'applied'
