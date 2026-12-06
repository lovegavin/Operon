"""Check for, download and apply an Operon Studio update.

The installer is the only component allowed to replace the application: this
module prepares a verified payload and then hands the install directory to
``Operon_Setup_<version>_<platform>_<arch>.exe --quiet --force``.  Every call
returns a receipt dict with an explicit ``state`` and ``message`` so the CLI,
the HTTP API and the UI can show the user what happened instead of failing
silently.
"""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path

from . import __version__ as _application_version
from .github_release import (
    Asset,
    Client,
    DigestMismatch,
    GitHubError,
    NotFound,
    Offline,
    UnsupportedAsset,
    current_platform,
    version_key,
)

FORMAT = 'operon-update-state/1'
CHANNELS = ('stable', 'beta')
STATES = (
    'up_to_date',
    'update_available',
    'no_release',
    'unsupported_platform',
    'offline',
    'disabled',
)
_INSTALLER_PATTERNS = (
    'Operon_Setup_{version}_{platform}_{arch}.exe',
    'Operon_Setup_{version}.exe',
    'Operon-Setup-{version}.exe',
    'Operon_Setup.exe',
)


class UpdateError(Exception):
    """An update could not be checked, prepared or applied."""

    code = 'update_error'

    def __init__(self, message, *, detail=None):
        super().__init__(message)
        self.detail = detail


class UnsupportedPlatform(UpdateError):
    code = 'unsupported_platform'


class ReleaseMissing(UpdateError):
    code = 'no_release'


class InstallerMissing(UpdateError):
    code = 'installer_missing'


class JobsRunning(UpdateError):
    code = 'jobs_running'


class UpdatesDisabled(UpdateError):
    code = 'updates_disabled'


@dataclass(frozen=True)
class Identity:
    """What the running application believes about itself and its install."""

    install_root: Path
    workspace: Path
    version: str
    build: str
    platform: str
    arch: str

    @property
    def root(self):
        return self.install_root


def _now():
    return time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())


def _env_flag(name, default=True):
    value = os.environ.get(name)
    if value is None:
        return default
    return str(value).strip().lower() not in {'0', 'false', 'no', 'off', 'disable', 'disabled'}


def updates_enabled():
    return _env_flag('OPERON_UPDATES', True)


def _application_build():
    try:
        from . import build_info

        return str(build_info.build() or '')
    except Exception:  # pragma: no cover - build identity is optional
        return ''


def install_root():
    """Return the install root that owns this package, or ``None`` in a checkout."""
    explicit = os.environ.get('OPERON_INSTALL_ROOT', '').strip()
    if explicit:
        return Path(explicit).expanduser().resolve()
    package = Path(__file__).resolve()
    for parent in package.parents:
        if (parent / 'installation.json').is_file():
            return parent
    return None


def _default_workspace(root):
    if root is None:
        return None
    candidate = Path(root) / 'workspace'
    if candidate.is_dir():
        return candidate
    return None


def identity(install_root=None):
    """Return the running identity, honouring explicit overrides for tests."""
    root = Path(install_root).resolve() if install_root is not None else globals()['install_root']()
    workspace = _default_workspace(root)
    platform_name, arch = current_platform()
    return Identity(
        install_root=root if root is not None else Path.cwd(),
        workspace=workspace or (Path(root) / 'workspace' if root is not None else Path.cwd() / 'workspace'),
        version=_application_version,
        build=_application_build(),
        platform=platform_name,
        arch=arch,
    )


def update_directory(identity):
    return Path(identity.workspace) / 'tmp' / 'updates'


def state_path(identity):
    return update_directory(identity) / 'state.json'


def read_state(identity):
    path = state_path(identity)
    try:
        payload = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}
    if not isinstance(payload, dict) or payload.get('format') != FORMAT:
        return {}
    return payload


def _write_state(identity, payload):
    directory = update_directory(identity)
    directory.mkdir(parents=True, exist_ok=True)
    payload = dict(payload, format=FORMAT, updated_at=_now())
    temporary = directory / 'state.json.tmp'
    temporary.write_text(json.dumps(payload, indent=2, sort_keys=True) + '\n', encoding='utf-8')
    os.replace(temporary, state_path(identity))


def _receipt(identity, state, message, **extra):
    payload = {
        'format': FORMAT,
        'state': state,
        'message': message,
        'installed_version': identity.version,
        'installed_build': identity.build,
        'platform': identity.platform,
        'arch': identity.arch,
        'install_root': str(identity.install_root),
        'checked_at': _now(),
    }
    payload.update(extra)
    return payload


def _platform_setup_asset(release, identity):
    """Return the setup asset for this platform, preferring an arch match."""
    for attempt in (
        {'platform': identity.platform, 'arch': identity.arch},
        {'platform': identity.platform},
    ):
        try:
            return release.asset('setup', **attempt)
        except UnsupportedAsset:
            continue
    return None


def check(*, identity=None, client=None, repository=None, channel='stable', refresh=False,
          offline=False, timeout=None):
    """Ask GitHub whether a newer application exists; never raises for offline."""
    identity = identity or globals()['identity']()
    if not updates_enabled():
        return _receipt(identity, 'disabled', 'Update checks are disabled by OPERON_UPDATES.')
    if channel not in CHANNELS:
        raise UpdateError(f'unknown update channel {channel!r}; expected one of {CHANNELS}')
    client = client or Client(repository=repository, cache_dir=update_directory(identity),
                              offline=offline, timeout=timeout)
    try:
        release = client.latest_release(channel=channel, refresh=refresh)
    except NotFound:
        return _receipt(identity, 'no_release',
                        f'Repository {client.repository} publishes no {channel} release yet.')
    except Offline as error:
        return _receipt(identity, 'offline', f'GitHub is unreachable: {error}')
    except GitHubError as error:
        return _receipt(identity, 'offline', f'GitHub request failed: {error}',
                        error=str(error))
    asset = _platform_setup_asset(release, identity)
    downloaded = read_state(identity)
    try:
        available_key = version_key(release.version)
        installed_key = version_key(identity.version)
    except ValueError:
        available_key, installed_key = (0,), (0,)
    common = dict(
        repository=client.repository,
        channel=channel,
        latest_version=release.version,
        release_tag=release.tag,
        published_at=release.published_at,
        release_url=f'https://github.com/{client.repository}/releases/tag/{release.tag}',
        stale_cache=bool(getattr(client, 'last_fetch_stale', False)),
        cache_age=getattr(client, 'cache_age', None),
        download=downloaded.get('download') if downloaded.get('version') == release.version else None,
    )
    if asset is None:
        return _receipt(identity, 'unsupported_platform',
                        f'Release {release.tag} has no setup package for '
                        f'{identity.platform}/{identity.arch}.', **common)
    setup = {
        'name': asset.name,
        'url': asset.url,
        'sha256': asset.sha256,
        'size_bytes': asset.size_bytes,
        'platform': asset.platform[0] or None,
        'arch': asset.platform[1] or None,
    }
    if available_key > installed_key:
        return _receipt(identity, 'update_available',
                        f'Operon Studio {release.version} is available '
                        f'(installed {identity.version}).', asset=setup, **common)
    return _receipt(identity, 'up_to_date',
                    f'Operon Studio {identity.version} is the latest {channel} release.',
                    asset=setup, **common)


def _resolve_installer(identity, version, installer=None):
    if installer is not None:
        path = Path(installer).expanduser()
        if not path.is_file():
            raise InstallerMissing(f'Installer not found: {path}')
        return path
    explicit = os.environ.get('OPERON_UPDATE_INSTALLER', '').strip()
    if explicit:
        path = Path(explicit).expanduser()
        if not path.is_file():
            raise InstallerMissing(f'OPERON_UPDATE_INSTALLER points to a missing file: {path}')
        return path
    for pattern in _INSTALLER_PATTERNS:
        name = pattern.format(version=version, platform=identity.platform, arch=identity.arch)
        candidate = Path(identity.install_root) / name
        if candidate.is_file():
            return candidate
    searched = ', '.join(pattern.format(version=version, platform=identity.platform, arch=identity.arch)
                         for pattern in _INSTALLER_PATTERNS)
    raise InstallerMissing(
        f'The setup executable for {version} is not next to the application '
        f'({identity.install_root}). Looked for: {searched}. '
        'Download it from the release page and retry, or set OPERON_UPDATE_INSTALLER.'
    )


def prepare(*, identity=None, client=None, repository=None, channel='stable', refresh=False,
            offline=False, destination=None, progress=None, timeout=None):
    """Download and verify the setup package for the newest release."""
    identity = identity or globals()['identity']()
    if not updates_enabled():
        raise UpdatesDisabled('Update checks are disabled by OPERON_UPDATES.')
    client = client or Client(repository=repository, cache_dir=update_directory(identity),
                              offline=offline, timeout=timeout)
    status = check(identity=identity, client=client, channel=channel, refresh=refresh,
                   offline=offline)
    if status['state'] != 'update_available':
        raise UpdateError(status['message'], detail=status['state'])
    asset_doc = status['asset']
    asset = Asset(name=asset_doc['name'], url=asset_doc['url'],
                  size_bytes=asset_doc['size_bytes'], sha256=asset_doc['sha256'])
    version = status['latest_version']
    target = Path(destination) if destination else (
        update_directory(identity) / version / asset.name)
    path = client.download(asset, target, progress=progress)
    digest = hashlib.sha256(Path(path).read_bytes()).hexdigest()
    download = {
        'version': version,
        'release_tag': status['release_tag'],
        'asset': asset.name,
        'path': str(path),
        'sha256': digest,
        'size_bytes': Path(path).stat().st_size,
        'downloaded_at': _now(),
    }
    _write_state(identity, dict(read_state(identity), state='ready', download=download))
    return dict(status, state='ready', download=download,
                message=f'Downloaded {asset.name} ({download["size_bytes"]} bytes) '
                        f'and verified its sha256.')


def running_jobs(identity):
    """Return job ids that are still executing under this install, if known."""
    root = Path(identity.install_root) / 'workspace' / 'jobs'
    if not root.is_dir():
        return []
    running = []
    for entry in root.iterdir():
        record = entry / 'job.json'
        if not record.is_file():
            continue
        try:
            payload = json.loads(record.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            continue
        state = str(payload.get('state') or payload.get('status') or '').lower()
        if state in {'running', 'queued', 'pending', 'starting'}:
            running.append(entry.name)
    return running


def apply(*, identity=None, installer=None, result_path=None, close_jobs=False,
          timeout=1800, command_prefix=None, extra_args=()):
    """Hand the verified payload to the installer and report the outcome."""
    identity = identity or globals()['identity']()
    if not updates_enabled():
        raise UpdatesDisabled('Update checks are disabled by OPERON_UPDATES.')
    state = read_state(identity)
    download = state.get('download') or {}
    if not download.get('path'):
        raise UpdateError('No update has been downloaded yet; run the download step first.')
    payload = Path(download['path'])
    if not payload.is_file():
        raise UpdateError(f'The downloaded update is missing: {payload}. Download it again.')
    digest = hashlib.sha256(payload.read_bytes()).hexdigest()
    if digest != str(download.get('sha256') or '').lower():
        raise DigestMismatch(f'{payload.name} changed after it was verified; download it again.')
    active = running_jobs(identity)
    if active and not close_jobs:
        raise JobsRunning('Operator jobs are still running: ' + ', '.join(active[:5]) +
                          '. Wait for them or phrase the update as close_jobs=True.')
    if installer:
        executable = Path(installer)
    elif os.environ.get('OPERON_UPDATE_INSTALLER'):
        executable = Path(os.environ['OPERON_UPDATE_INSTALLER'])
    elif payload.suffix.lower() == '.exe':
        executable = payload
    else:
        executable = _resolve_installer(identity, download['version'], installer)
    result = Path(result_path) if result_path else update_directory(identity) / 'install-result.json'
    result.parent.mkdir(parents=True, exist_ok=True)
    argv = [
        *([] if not command_prefix else list(command_prefix)),
        str(executable),
        '--quiet',
        '--install-dir',
        str(identity.install_root),
        '--force',
        '--result',
        str(result),
        *extra_args,
    ]
    try:
        completed = subprocess.run(argv, capture_output=True, text=True, errors='replace', timeout=timeout,
                                   encoding='utf-8')
    except (OSError, subprocess.TimeoutExpired) as error:
        raise UpdateError(f'The installer did not finish: {error}') from None
    tail = '\n'.join((completed.stdout or '').strip().splitlines()[-8:] +
                     (completed.stderr or '').strip().splitlines()[-8:]).strip()
    record = {}
    if result.is_file():
        try:
            record = json.loads(result.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            record = {}
    installed_after = ''
    manifest = Path(identity.install_root) / 'installation.json'
    if manifest.is_file():
        try:
            installed_after = str(json.loads(manifest.read_text(encoding='utf-8')).get('version') or '')
        except (OSError, ValueError):
            installed_after = ''
    receipt = dict(state, state='applied' if completed.returncode == 0 else 'failed',
                   installed_version_before=identity.version,
                   installer=str(executable),
                   exit_code=completed.returncode,
                   result=record,
                   installed_version_after=installed_after or None,
                   log_tail=tail,
                   applied_at=_now())
    _write_state(identity, receipt)
    if completed.returncode != 0:
        raise UpdateError(
            f'The installer exited with code {completed.returncode}. '
            f'{(tail or "No output was captured.")[-800:]}', detail=receipt)
    if installed_after and installed_after != str(download['version']):
        # A clean exit is not proof of a switch: the installer can return 0 after
        # skipping the replacement (locked files, missing payload).  The manifest
        # written by the install engine is the ground truth, so refuse to claim a
        # restart will load the new version when it still names the old one.
        raise UpdateError(
            f'The installer exited cleanly but installation.json still points at '
            f'{installed_after}; the update to {download["version"]} did not take '
            f'effect.', detail=receipt)
    return dict(receipt, message=f'Installer accepted Operon Studio {download["version"]}; '
                                 'restart the application to load it.')


def status(*, identity=None):
    """Return the remembered update state without touching the network."""
    identity = identity or globals()['identity']()
    payload = read_state(identity)
    if not payload:
        return _receipt(identity, 'idle', 'No update has been checked or downloaded yet.')
    if not payload.get('state'):
        payload = dict(payload, state='ready' if payload.get('download') else 'idle')
    return payload
