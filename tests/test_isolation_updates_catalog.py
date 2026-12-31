"""Isolation tests for the update and catalogue features.

The update flow must hand the verified payload to the installer with the
documented arguments and must never touch anything outside the workspace; the
catalogue flow must download below ``<workspace>/tmp/catalog`` and hand exactly
that verified file to the library installer.
"""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

import pytest

import operonsi.library_catalog as catalog
import operonsi.updates as updates


def _hash(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def _identity(tmp_path: Path) -> tuple[updates.Identity, Path, Path]:
    root = tmp_path / 'OperonSI'
    workspace = root / 'workspace'
    installed = root / 'versions' / '5.12.25-abc'
    installed.mkdir(parents=True)
    (installed / 'marker.txt').write_text('current version', encoding='utf-8')
    (root / 'current').write_text('versions/5.12.25-abc', encoding='utf-8')
    (root / 'installation.json').write_text(json.dumps({
        'owner': 'OperonSI.Studio.Install.v1', 'version': '5.12.25',
        'current': 'versions/5.12.25-abc'}), encoding='utf-8')
    workspace.mkdir()
    identity = updates.Identity(install_root=root, workspace=workspace, version='5.12.25',
                                build='abc', platform='windows', arch='x64')
    return identity, root, workspace


def _seed_download(identity: updates.Identity, payload: bytes, version='5.12.26') -> Path:
    directory = updates.update_directory(identity)
    directory.mkdir(parents=True, exist_ok=True)
    setup = directory / f'OperonSI_Setup_{version}_windows_x64.exe'
    setup.write_bytes(payload)
    updates._write_state(identity, {
        'format': updates.FORMAT,
        'state': 'ready',
        'download': {
            'version': version,
            'path': str(setup),
            'sha256': _hash(payload),
            'asset': {'name': setup.name, 'url': 'https://github.com/lovegavin/OperonSI/releases/download/v5.12.26/' + setup.name,
                      'sha256': _hash(payload), 'size_bytes': len(payload)},
        },
    })
    return setup


def _stub_installer(record: Path) -> bytes:
    return (
        'import json, pathlib, sys\n'
        f'record = pathlib.Path({str(record) !r})\n'
        'record.write_text(json.dumps(sys.argv[1:]), encoding="utf-8")\n'
        'args = sys.argv[1:]\n'
        'manifest = pathlib.Path(args[args.index("--install-dir") + 1]) / "installation.json"\n'
        'info = json.loads(manifest.read_text(encoding="utf-8"))\n'
        'info["version"] = "5.12.26"\n'
        'manifest.write_text(json.dumps(info), encoding="utf-8")\n'
        'result = pathlib.Path(args[args.index("--result") + 1])\n'
        'result.parent.mkdir(parents=True, exist_ok=True)\n'
        'result.write_text(json.dumps({"status": "ok"}), encoding="utf-8")\n'
    ).encode('utf-8')


def test_apply_uses_the_documented_installer_arguments_and_keeps_the_current_version(tmp_path):
    identity, root, workspace = _identity(tmp_path)
    argv_record = tmp_path / 'argv.json'
    payload = _stub_installer(argv_record)
    _seed_download(identity, payload)

    receipt = updates.apply(identity=identity, command_prefix=[sys.executable], close_jobs=True)

    assert receipt['state'] == 'applied'
    assert receipt['verified'] is True
    assert receipt['installed_version_after'] == '5.12.26'
    assert receipt['executed_sha256'] == receipt['download']['sha256'] == _hash(payload)
    assert 'restart' in receipt['message']
    argv = json.loads(argv_record.read_text(encoding='utf-8'))
    assert '--quiet' in argv
    assert argv[argv.index('--install-dir') + 1] == str(root)
    assert '--force' in argv
    assert '--result' in argv
    # the previously installed version is untouched and no staging is left behind
    assert (root / 'versions' / '5.12.25-abc' / 'marker.txt').read_text(encoding='utf-8') == 'current version'
    assert list((root / 'versions').iterdir()) == [root / 'versions' / '5.12.25-abc']
    # the whole state lives inside the workspace
    state = updates.state_path(identity)
    assert state.is_file()
    assert state.is_relative_to(workspace)
    assert json.loads(state.read_text(encoding='utf-8'))['state'] == 'applied'


def test_apply_refuses_a_payload_that_changed_after_download(tmp_path):
    identity, root, _ = _identity(tmp_path)
    setup = _seed_download(identity, b'MZ' + b'0' * 64)
    setup.write_bytes(b'tampered')

    with pytest.raises(updates.DigestMismatch):
        updates.apply(identity=identity, command_prefix=[sys.executable], close_jobs=True)
    # nothing ran and the current version is untouched
    assert not (updates.update_directory(identity) / 'install-result.json').exists()
    assert (root / 'versions' / '5.12.25-abc' / 'marker.txt').is_file()


def test_apply_refuses_a_different_installer_while_download_is_selected(tmp_path):
    identity, _, _ = _identity(tmp_path)
    record = tmp_path / 'argv.json'
    selected = _seed_download(identity, _stub_installer(record))
    other = selected.with_name('other.exe')
    other.write_bytes(selected.read_bytes())
    with pytest.raises(updates.UpdateError, match='already selected'):
        updates.apply(identity=identity, installer=other, command_prefix=[sys.executable])
    assert not record.exists()
    assert updates.read_state(identity)['download']['path'] == str(selected)


class _FakeClient:
    def __init__(self, payload: bytes):
        self.payload = payload
        self.calls: list[Path] = []

    def download(self, asset, destination, expected_sha256=None, progress=None):
        destination = Path(destination)
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(self.payload)
        self.calls.append(destination)
        return destination


def _entry(version='2.6.15', minimum='1.0.0', payload_sha='a' * 64):
    name = f'OperonSI-Library-v{version}-Windows.operon-library.zip'
    return {
        'name': 'main',
        'channel': 'stable',
        'release_tag': f'library-v{version}',
        'library_version': version,
        'minimum_application': minimum,
        'operator_count': 1079,
        'reader_count': 111,
        'environment_count': 20,
        'packages': [{'name': 'main', 'version': version}],
        'annotations': {'name': 'main', 'display_name': 'Main', 'summary': 'Built in',
                        'tags': ['protein'], 'categories': ['structural-biology'],
                        'license': 'Apache-2.0', 'author': 'OperonSI'},
        'description_path': 'library/README.md',
        'description_markdown': '# main',
        'assets': [{'platform': 'windows', 'name': name,
                    'url': f'https://github.com/lovegavin/OperonSI/releases/download/library-v{version}/{name}',
                    'sha256': payload_sha, 'size_bytes': 12}],
    }


def _index(entry):
    return {'format': catalog.INDEX_FORMAT, 'generated_at': '2026-12-03T00:00:00Z',
            'repository': 'lovegavin/OperonSI', 'libraries': [entry]}


def test_catalogue_install_stays_inside_the_workspace(tmp_path):
    workspace = tmp_path / 'workspace'
    workspace.mkdir()
    payload = b'PK\x03\x04' + b'library-bytes'
    entry = _entry(payload_sha=_hash(payload))
    seen: list[Path] = []

    def installer(path: Path) -> dict:
        path = Path(path)
        assert path.is_relative_to(workspace), path
        seen.append(path)
        return {'state': 'installed', 'name': 'main', 'library_version': '2.6.15'}

    receipt = catalog.install(_index(entry), 'main', installer=installer, workspace=workspace,
                              client=_FakeClient(payload), platform='windows', arch='x64')

    assert receipt['state'] == 'installed'
    downloaded = Path(receipt['path'])
    assert downloaded.is_relative_to(workspace / 'tmp' / 'catalog')
    assert downloaded.read_bytes() == payload
    assert seen == [downloaded]
    # nothing was created next to the workspace
    assert [p.name for p in tmp_path.iterdir()] == ['workspace']


def test_catalogue_install_rejects_a_tampered_download(tmp_path):
    workspace = tmp_path / 'workspace'
    workspace.mkdir()
    entry = _entry(payload_sha=_hash(b'expected'))

    def installer(path: Path) -> dict:  # pragma: no cover - must not be reached
        raise AssertionError('tampered download reached the installer')

    with pytest.raises(catalog.DigestMismatch):
        catalog.install(_index(entry), 'main', installer=installer, workspace=workspace,
                        client=_FakeClient(b'tampered'), platform='windows', arch='x64')
