"""Contract tests for ``operonsi.updates`` (check, prepare, apply)."""

from __future__ import annotations

import hashlib
import json
import os
import sys
from pathlib import Path

import pytest

import operonsi.updates as updates
from operonsi.github_release import Asset, NotFound, Offline, Release, version_key

VERSION = '5.12.26'
PAYLOAD_SCRIPT = r'''
import json, os, sys
argv = sys.argv[1:]

def value(flag):
    return argv[argv.index(flag) + 1] if flag in argv else None

result = value('--result')
if result:
    open(result, 'w', encoding='utf-8').write(json.dumps({'success': True, 'version': '5.12.26'}))
manifest = value('--install-dir')
installed = os.environ.get('OPERONSI_TEST_INSTALLED_VERSION', '5.12.26')
if manifest and installed and installed != 'none' and int(os.environ.get('OPERONSI_TEST_EXIT', '0')) == 0:
    open(os.path.join(manifest, 'installation.json'), 'w', encoding='utf-8').write(
        json.dumps({'version': installed}))
sys.exit(int(os.environ.get('OPERONSI_TEST_EXIT', '0')))
'''.lstrip()
PAYLOAD = PAYLOAD_SCRIPT.encode()


def sha(data):
    return hashlib.sha256(data).hexdigest()


def make_identity(tmp_path, version='5.12.22', platform='windows'):
    return updates.Identity(install_root=tmp_path, workspace=tmp_path / 'workspace',
                            version=version, build='abc123', platform=platform,
                            arch='x64')


def setup_asset(platform='Windows', arch='x64'):
    name = f'OperonSI_Setup_{VERSION}_{platform}_{arch}.exe'
    url = f'https://github.com/acme/operonsi/releases/download/v{VERSION}/{name}'
    return Asset(name, url, len(PAYLOAD), sha(PAYLOAD))


def release(*assets, version=VERSION, prerelease=False):
    return Release(tag=f'v{version}', name=f'OperonSI Studio {version}', version=version,
                   draft=False, prerelease=prerelease,
                   published_at='2026-12-03T00:00:00Z', assets=tuple(assets))


class FakeClient:
    repository = 'acme/operonsi'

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
        destination.write_bytes(PAYLOAD)
        if progress is not None:
            progress(len(PAYLOAD), len(PAYLOAD))
        return destination


def run_apply(identity, **kwargs):
    kwargs.setdefault('command_prefix', [sys.executable])
    return updates.apply(identity=identity, **kwargs)


def prepare(identity):
    return updates.prepare(identity=identity, client=FakeClient(release(setup_asset())))


def _write_installer(path, size=1024 * 1024 + 16):
    path.parent.mkdir(parents=True, exist_ok=True)
    body = PAYLOAD_SCRIPT.encode() + b'\n#' + b'x' * max(0, size - len(PAYLOAD_SCRIPT) - 2)
    path.write_bytes(body)
    return path


# -- check ---------------------------------------------------------------------

def test_check_reports_up_to_date(tmp_path):
    client = FakeClient(release(setup_asset()))
    status = updates.check(identity=make_identity(tmp_path, VERSION), client=client)
    assert status['state'] == 'up_to_date'
    assert status['asset']['sha256'] == sha(PAYLOAD)


def test_check_reports_update_available(tmp_path):
    client = FakeClient(release(setup_asset()))
    status = updates.check(identity=make_identity(tmp_path), client=client)
    assert status['state'] == 'update_available'
    assert status['asset']['platform'] == 'windows'
    assert status['latest_version'] == VERSION


def test_check_reports_unsupported_platform(tmp_path):
    client = FakeClient(release(setup_asset('Linux')))
    status = updates.check(identity=make_identity(tmp_path), client=client)
    assert status['state'] == 'unsupported_platform'


def test_check_reports_offline_without_raising(tmp_path):
    client = FakeClient(error=Offline('no network', detail='dns'))
    assert updates.check(identity=make_identity(tmp_path), client=client)['state'] == 'offline'


def test_check_reports_no_release(tmp_path):
    client = FakeClient(error=NotFound('404'))
    assert updates.check(identity=make_identity(tmp_path), client=client)['state'] == 'no_release'


def test_check_can_be_disabled(tmp_path, monkeypatch):
    monkeypatch.setenv('OPERONSI_UPDATES', 'off')
    client = FakeClient(release(setup_asset()))
    assert updates.check(identity=make_identity(tmp_path), client=client)['state'] == 'disabled'
    assert client.calls == []


# -- prepare -------------------------------------------------------------------

def test_prepare_downloads_and_verifies(tmp_path):
    result = prepare(make_identity(tmp_path))
    assert result['state'] == 'ready'
    assert result['download']['sha256'] == sha(PAYLOAD)
    assert Path(result['download']['path']).is_file()


def test_apply_rejects_a_download_that_changed_after_prepare(tmp_path):
    identity = make_identity(tmp_path)
    status = prepare(identity)
    Path(status['download']['path']).write_bytes(b'evil')
    with pytest.raises(updates.DigestMismatch):
        run_apply(identity)


def test_prepare_refuses_when_already_latest(tmp_path):
    with pytest.raises(updates.UpdateError):
        updates.prepare(identity=make_identity(tmp_path, VERSION),
                        client=FakeClient(release(setup_asset())))


def test_prepare_and_status_report_the_ready_state(tmp_path):
    identity = make_identity(tmp_path)
    assert prepare(identity)['state'] == 'ready'
    assert updates.status(identity=identity)['state'] == 'ready'


def test_status_without_state_is_explicit(tmp_path):
    status = updates.status(identity=make_identity(tmp_path))
    assert status['state'] == 'idle'


def test_version_key_orders_versions_for_the_check():
    assert version_key('5.12.26') > version_key('5.12.22')
    assert version_key('5.12.26-rc1') < version_key('5.12.26')


# -- apply: downloaded payload ------------------------------------------------

def test_apply_executes_a_verified_staged_copy(tmp_path):
    identity = make_identity(tmp_path)
    download = prepare(identity)['download']
    seen = {}

    class Finished:
        returncode = 0
        stdout = stderr = ''

    def fake_run(argv, **kwargs):
        seen['argv'] = list(argv)
        result = Path(argv[argv.index('--result') + 1])
        result.parent.mkdir(parents=True, exist_ok=True)
        result.write_text(json.dumps({'success': True}), encoding='utf-8')
        Path(argv[argv.index('--install-dir') + 1], 'installation.json').write_text(
            json.dumps({'version': VERSION}), encoding='utf-8')
        return Finished()

    original = updates.subprocess.run
    updates.subprocess.run = fake_run
    try:
        receipt = run_apply(identity)
    finally:
        updates.subprocess.run = original
    executed = Path(seen['argv'][1])
    assert executed.parent.name == 'payloads'
    assert executed != Path(download['path'])
    assert hashlib.sha256(executed.read_bytes()).hexdigest() == download['sha256']
    assert receipt['state'] == 'applied'
    assert receipt['verified'] is True


def test_apply_reports_installer_failure_and_persists_failed_state(tmp_path, monkeypatch):
    identity = make_identity(tmp_path)
    prepare(identity)
    monkeypatch.setenv('OPERONSI_TEST_EXIT', '3')
    with pytest.raises(updates.UpdateError) as error:
        run_apply(identity)
    assert 'exited with code 3' in str(error.value)
    assert updates.status(identity=identity)['state'] == 'failed'
    assert updates.status(identity=identity)['verified'] is False


def test_apply_refuses_a_clean_run_that_did_not_switch_version(tmp_path, monkeypatch):
    identity = make_identity(tmp_path)
    prepare(identity)
    monkeypatch.setenv('OPERONSI_TEST_INSTALLED_VERSION', '5.12.22')
    with pytest.raises(updates.UpdateError) as error:
        run_apply(identity)
    assert 'did not take effect' in str(error.value)
    assert error.value.detail['installed_version_after'] == '5.12.22'
    assert updates.status(identity=identity)['state'] == 'failed'


def test_apply_refuses_when_the_installer_wrote_no_version(tmp_path, monkeypatch):
    identity = make_identity(tmp_path)
    prepare(identity)
    monkeypatch.setenv('OPERONSI_TEST_INSTALLED_VERSION', 'none')
    with pytest.raises(updates.UpdateError) as error:
        run_apply(identity)
    assert 'cannot be verified' in str(error.value)
    assert updates.status(identity=identity)['state'] == 'failed'


def test_apply_refuses_when_the_manifest_already_names_the_target(tmp_path):
    identity = make_identity(tmp_path)
    prepare(identity)
    (tmp_path / 'installation.json').write_text(json.dumps({'version': VERSION}),
                                                encoding='utf-8')
    with pytest.raises(updates.UpdateError) as error:
        run_apply(identity)
    assert 'already points at' in str(error.value)
    status = updates.status(identity=identity)
    assert status['state'] == 'failed'
    assert status.get('download') is None


def test_apply_requires_a_download(tmp_path):
    with pytest.raises(updates.InstallerMissing):
        updates.apply(identity=make_identity(tmp_path),
                      installer=tmp_path / 'missing.exe')


def test_apply_rejects_a_tampered_payload(tmp_path):
    identity = make_identity(tmp_path)
    status = prepare(identity)
    Path(status['download']['path']).write_bytes(b'corrupted')
    with pytest.raises(updates.DigestMismatch):
        run_apply(identity)


def test_apply_refuses_while_jobs_run(tmp_path):
    identity = make_identity(tmp_path)
    prepare(identity)
    job = tmp_path / 'workspace' / 'jobs' / 'job-1'
    job.mkdir(parents=True)
    (job / 'job.json').write_text(json.dumps({'state': 'running'}), encoding='utf-8')
    with pytest.raises(updates.JobsRunning):
        run_apply(identity)
    assert updates.status(identity=identity)['state'] == 'ready'


def test_running_jobs_ignores_finished_records(tmp_path):
    identity = make_identity(tmp_path)
    for name, state in (('done', 'completed'), ('live', 'running'), ('bad', '')):
        entry = tmp_path / 'workspace' / 'jobs' / name
        entry.mkdir(parents=True)
        (entry / 'job.json').write_text(json.dumps({'state': state}), encoding='utf-8')
    assert updates.running_jobs(identity) == ['live']


# -- apply: explicit installer ------------------------------------------------

def test_apply_accepts_an_explicit_installer_and_records_it(tmp_path):
    identity = make_identity(tmp_path)
    installer = _write_installer(tmp_path / f'OperonSI-Setup-{VERSION}.exe')
    receipt = run_apply(identity, installer=str(installer), version=VERSION)
    assert receipt['state'] == 'applied'
    assert receipt['download']['source'] == 'explicit'
    assert receipt['download']['sha256'] == hashlib.sha256(installer.read_bytes()).hexdigest()
    assert receipt['download']['size_bytes'] == installer.stat().st_size


def test_apply_rejects_a_second_installer_while_a_download_is_selected(tmp_path):
    identity = make_identity(tmp_path)
    prepare(identity)
    installer = _write_installer(tmp_path / f'OperonSI-Setup-{VERSION}.exe')
    with pytest.raises(updates.UpdateError) as error:
        run_apply(identity, installer=str(installer), version=VERSION)
    assert 'already selected' in str(error.value)
    assert updates.status(identity=identity)['download']['sha256'] == sha(PAYLOAD)


def test_apply_allows_retrying_the_same_explicit_installer(tmp_path, monkeypatch):
    identity = make_identity(tmp_path)
    installer = _write_installer(tmp_path / f'OperonSI-Setup-{VERSION}.exe')
    monkeypatch.setenv('OPERONSI_TEST_EXIT', '5')
    with pytest.raises(updates.UpdateError):
        run_apply(identity, installer=str(installer), version=VERSION)
    monkeypatch.delenv('OPERONSI_TEST_EXIT')
    receipt = run_apply(identity, installer=str(installer), version=VERSION)
    assert receipt['state'] == 'applied'


def test_state_lives_in_the_protected_studio_directory(tmp_path):
    identity = make_identity(tmp_path)
    directory = updates.update_directory(identity)
    assert directory == identity.workspace / '.studio' / 'updates'
    assert directory.is_relative_to(identity.workspace)


def test_apply_rejects_a_recorded_payload_inside_the_workspace(tmp_path):
    identity = make_identity(tmp_path)
    identity.workspace.mkdir(parents=True, exist_ok=True)
    evil = identity.workspace / 'evil.exe'
    evil.write_bytes(b'MZ' + b'\0' * (1024 * 1024))
    payload = updates.installer_payload(evil) if hasattr(updates, 'installer_payload') else {
        'path': str(evil), 'sha256': hashlib.sha256(evil.read_bytes()).hexdigest(),
        'version': '5.13.3', 'name': evil.name,
    }
    upstream = Path(identity.install_root) / 'updates'
    state = dict(updates.read_state(identity), state='ready', download=payload)
    updates._write_state(identity, state)
    with pytest.raises(updates.UpdateError) as raised:
        updates.apply(identity=identity, command_prefix=[sys.executable])
    assert 'inside the workspace' in str(raised.value)


def test_apply_rejects_a_relative_installer(tmp_path):
    with pytest.raises(updates.InstallerMissing) as error:
        updates.apply(identity=make_identity(tmp_path), installer='setup.exe', version=VERSION)
    assert 'absolute path' in str(error.value)


def test_apply_rejects_a_version_that_does_not_match_the_name(tmp_path):
    identity = make_identity(tmp_path)
    installer = _write_installer(tmp_path / 'OperonSI-Setup-5.13.3.exe')
    with pytest.raises(updates.UpdateError) as error:
        run_apply(identity, installer=str(installer), version='5.12.26')
    assert 'does not match the installer name' in str(error.value)


def test_apply_rejects_an_installer_in_the_versions_directory(tmp_path):
    identity = make_identity(tmp_path)
    installer = _write_installer(tmp_path / 'versions' / '5.12.22'
                                 / f'OperonSI-Setup-{VERSION}.exe')
    with pytest.raises(updates.InstallerMissing) as error:
        run_apply(identity, installer=str(installer), version=VERSION)
    assert 'versions directory' in str(error.value)


def test_apply_rejects_an_installer_outside_the_allowed_directories(tmp_path):
    outside = tmp_path.parent / 'elsewhere'
    installer = _write_installer(outside / f'OperonSI-Setup-{VERSION}.exe')
    with pytest.raises(updates.InstallerMissing) as error:
        run_apply(make_identity(tmp_path), installer=str(installer), version=VERSION)
    assert 'outside' in str(error.value)


def test_apply_rejects_an_installer_that_is_too_small(tmp_path):
    installer = _write_installer(tmp_path / f'OperonSI-Setup-{VERSION}.exe', size=512)
    with pytest.raises(updates.InstallerMissing) as error:
        run_apply(make_identity(tmp_path), installer=str(installer), version=VERSION)
    assert 'too small' in str(error.value)


def test_apply_rejects_a_windows_installer_without_an_exe_suffix(tmp_path):
    installer = _write_installer(tmp_path / f'OperonSI-Setup-{VERSION}.sh')
    with pytest.raises(updates.InstallerMissing) as error:
        run_apply(make_identity(tmp_path), installer=str(installer), version=VERSION)
    assert '.exe' in str(error.value)


def test_apply_rejects_a_posix_installer_without_a_shell_suffix(tmp_path):
    identity = make_identity(tmp_path, platform='linux')
    installer = _write_installer(tmp_path / f'OperonSI-Setup-{VERSION}.py')
    with pytest.raises(updates.InstallerMissing) as error:
        run_apply(identity, installer=str(installer), version=VERSION)
    assert '.sh' in str(error.value)


def test_apply_uses_environment_installer_without_a_download(tmp_path, monkeypatch):
    identity = make_identity(tmp_path)
    installer = _write_installer(tmp_path / f'OperonSI-Setup-{VERSION}.exe')
    monkeypatch.setenv('OPERONSI_UPDATE_INSTALLER', str(installer))
    receipt = run_apply(identity, version=VERSION)
    assert receipt['state'] == 'applied'


@pytest.mark.parametrize(('host_arch', 'expected'), [
    ('x64', 'update_available'), ('x86', 'unsupported_platform'), ('arm64', 'unsupported_platform'),
])
def test_setup_requires_compatible_architecture(tmp_path, host_arch, expected):
    from dataclasses import replace

    identity = replace(make_identity(tmp_path), arch=host_arch)
    asset = replace(setup_asset(), name='operonsi-1.0.0-setup-windows-x86_64.exe')
    client = FakeClient(release(asset))
    result = updates.check(identity=identity, client=client)
    assert result['state'] == expected
    if host_arch == 'x64':
        assert result['asset']['arch'] == 'x64'
    else:
        assert 'asset' not in result
        with pytest.raises(updates.UpdateError):
            updates.prepare(identity=identity, client=client)
        assert not updates.read_state(identity)


def test_setup_accepts_an_unspecified_architecture(tmp_path):
    from dataclasses import replace

    asset = replace(setup_asset(), name='OperonSI_Setup_Windows.exe')
    status = updates.check(identity=make_identity(tmp_path), client=FakeClient(release(asset)))
    assert status['state'] == 'update_available'
    assert status['asset']['arch'] is None
