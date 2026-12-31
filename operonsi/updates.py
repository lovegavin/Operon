"""Check for, download and apply an OperonSI Studio update.

Studio archives and setup programs are downloaded for manual installation.
Only installers supporting the managed installation contract are launched
with the install directory and verification arguments. Every call
returns a receipt dict with an explicit ``state`` and ``message`` so the CLI,
the HTTP API and the UI can show the user what happened instead of failing
silently.
"""

from __future__ import annotations

import hashlib
import calendar
import json
import os
import re
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path

from . import __version__ as _application_version
from . import version as product
from .github_release import (
    Asset,
    Client,
    DEFAULT_REPOSITORY,
    DigestMismatch,
    GitHubError,
    NotFound,
    Offline,
    RateLimited,
    UnsupportedAsset,
    current_platform,
    version_key,
)

FORMAT = 'operonsi-update-state/1'
CHANNELS = ('stable', 'beta')
_STUDIO_TAG = re.compile(r'studio-v([0-9]+\.[0-9]+\.[0-9]+)(?:-build\.([1-9][0-9]{0,17}))?')
STUDIO_RELEASES = f'https://github.com/{DEFAULT_REPOSITORY}/releases'
STUDIO_MAX_DOWNLOAD = 1024**3
STUDIO_TARGETS = {
    ('windows', 'x64'): 'windows-x86_64.zip',
    ('linux', 'x64'): 'linux-x86_64.tar.gz',
    ('darwin', 'x64'): 'macos-x86_64.tar.gz',
    ('darwin', 'arm64'): 'macos-arm64.tar.gz',
}
STATES = (
    'up_to_date',
    'update_available',
    'no_release',
    'unsupported_platform',
    'offline',
    'disabled',
)
_INSTALLER_PATTERNS = (
    'OperonSI_Setup_{version}_{platform}_{arch}.exe',
    'OperonSI_Setup_{version}.exe',
    'OperonSI-Setup-{version}.exe',
    'OperonSI_Setup.exe',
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
    return _env_flag('OPERONSI_UPDATES', True)


def _application_build():
    if build := product.build_int():
        return str(build)
    try:
        from . import build_info

        return str(build_info.build() or '')
    except Exception:  # pragma: no cover - build identity is optional
        return ''


def install_root():
    """Return the install root that owns this package, or ``None`` in a checkout."""
    explicit = os.environ.get('OPERONSI_INSTALL_ROOT', '').strip()
    if explicit:
        return Path(explicit).expanduser().resolve()
    package = Path(__file__).resolve()
    # 6.0 keeps the receipt in the stable data root; 5.x kept it next to the
    # application code.  Both name the installation root that owns this package.
    for parent in package.parents:
        if ((parent / 'installation.json').is_file()
                or (parent / 'data' / 'installation.json').is_file()):
            return parent
    return None


def _default_workspace(root):
    if root is None:
        return None
    # 6.0 moved the workspace into the stable data root; the old location is
    # still honoured so a 5.x installation can stage its own update.
    for candidate in (Path(root) / 'data' / 'workspace', Path(root) / 'workspace'):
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
        version=product.PRODUCT if product.build_int() else _application_version,
        build=_application_build(),
        platform=platform_name,
        arch=arch,
    )


def update_directory(identity):
    return Path(identity.workspace) / '.studio' / 'updates'


def legacy_update_directory(identity):
    return Path(identity.workspace) / 'tmp' / 'updates'


def state_path(identity):
    return update_directory(identity) / 'state.json'


def read_state(identity):
    path = state_path(identity)
    if not path.exists():
        legacy = legacy_update_directory(identity) / 'state.json'
        if legacy.exists():
            path = legacy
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
    """An unqualified setup can match any CPU, an explicit architecture must match."""
    try:
        return release.asset('setup', platform=identity.platform, arch=identity.arch)
    except UnsupportedAsset:
        return None


def studio_stamp(value: str) -> int:
    try:
        return product.release_stamp(value)
    except (ValueError, AttributeError) as exc:
        raise UpdateError('Invalid Studio version') from exc


@dataclass(frozen=True)
class StudioRelease:
    """Published identity alone conveys no permission to download or install."""

    tag: str
    product: str
    build: int

    def newer(self, installed: str | None = None) -> bool:
        return studio_stamp(self.product) > studio_stamp(product.PRODUCT if installed is None else installed)


def studio_release(client, release) -> StudioRelease:
    tag = _STUDIO_TAG.fullmatch(release.tag)
    if (not tag or release.draft or release.prerelease or getattr(client, 'last_fetch_stale', False)
            or client.repository != DEFAULT_REPOSITORY):
        raise UpdateError('Unverified Studio release')
    stamp = studio_stamp(tag[1])
    return StudioRelease(release.tag, tag[1], int(tag[2]) if tag[2] else stamp)


def studio_asset(release, name, max_bytes=STUDIO_MAX_DOWNLOAD) -> Asset:
    matches = [item for item in release.assets if item.name == name]
    if not matches:
        raise UnsupportedPlatform('No compatible package')
    if len(matches) != 1:
        raise UpdateError('Ambiguous package')
    asset, = matches
    if (asset.url != f'{STUDIO_RELEASES}/download/{release.tag}/{name}'
            or type(asset.size_bytes) is not int or not 0 < asset.size_bytes <= max_bytes):
        raise UpdateError('Unverified Studio package')
    if not isinstance(asset.sha256, str) or not re.fullmatch('[0-9a-f]{64}', asset.sha256):
        raise DigestMismatch(f'Missing SHA-256 for {asset.name}.')
    return asset


def _manual_asset(release, studio, identity):
    target = identity.platform, identity.arch
    if target == ('windows', 'x64'):
        try:
            return studio_asset(release, f'operonsi-{studio.product}-setup-windows-x86_64.exe')
        except UnsupportedPlatform:
            pass
    if suffix := STUDIO_TARGETS.get(target):
        try:
            return studio_asset(release, f'operonsi-{studio.product}-portable-{suffix}')
        except UnsupportedPlatform:
            pass
    return None


def check(*, identity=None, client=None, repository=None, channel='stable', refresh=False,
          offline=False, timeout=None):
    """Ask GitHub whether a newer application exists; never raises for offline."""
    identity = identity or globals()['identity']()
    if not updates_enabled():
        return _receipt(identity, 'disabled', 'Update checks are disabled by OPERONSI_UPDATES.')
    if channel not in CHANNELS:
        raise UpdateError(f'unknown update channel {channel!r}; expected one of {CHANNELS}')
    client = client or Client(repository=repository, cache_dir=update_directory(identity),
                              offline=offline, timeout=timeout)
    try:
        release = client.latest_release(channel=channel, refresh=refresh)
    except NotFound:
        return _receipt(identity, 'no_release',
                        f'Repository {client.repository} publishes no {channel} release yet.')
    except GitHubError as error:
        link = f'https://github.com/{client.repository}/releases'
        if channel == 'stable':
            link += '/latest'
        if isinstance(error, RateLimited):
            reason = 'GitHub rate limit reached.'
        elif isinstance(error, Offline):
            reason = 'GitHub is unreachable.'
        else:
            reason = 'GitHub request failed.'
        return _receipt(identity, 'offline', f'{reason} Check published releases at {link}',
                        error=str(error), release_url=link)
    if channel == 'stable' and getattr(client, 'last_fetch_stale', False):
        # Preserve the last observation without presenting a cached asset as the current release.
        link = f'https://github.com/{client.repository}/releases/latest'
        return _receipt(identity, 'offline', f'Unable to verify the latest release. Check {link}',
                        repository=client.repository, channel=channel, release_url=link,
                        cached_release_tag=release.tag, stale_cache=True, cache_age=getattr(client, 'cache_age', None))
    studio = studio_release(client, release) if release.tag.startswith('studio-') else None
    link = 'latest' if channel == 'stable' else f'tag/{release.tag}'
    common = dict(
        repository=client.repository,
        channel=channel,
        latest_version=studio.product if studio else release.version,
        release_tag=release.tag,
        published_at=release.published_at,
        release_url=f'https://github.com/{client.repository}/releases/{link}',
        stale_cache=bool(getattr(client, 'last_fetch_stale', False)),
        cache_age=getattr(client, 'cache_age', None),
    )
    if studio:
        common['installation'] = 'manual'
        if '-build.' in studio.tag:
            common['latest_build'] = studio.build
            message = (f'Installed OperonSI Studio {identity.version} (build {identity.build or "unknown"}). '
                       f'Published {studio.product} (build {studio.build}).')
        else:
            message = f'Installed OperonSI Studio {identity.version}. Published {studio.product}.'
        if not studio.newer(identity.version):
            return _receipt(identity, 'up_to_date', message, **common)
        try:
            asset = _manual_asset(release, studio, identity)
        except DigestMismatch as error:
            return _receipt(identity, 'no_release', str(error), error=error.code, **common)
    else:
        asset = _platform_setup_asset(release, identity)
    if asset is None:
        return _receipt(identity, 'unsupported_platform',
                        f'Release {release.tag} has no compatible package for '
                        f'{identity.platform}/{identity.arch}.', **common)
    downloaded = read_state(identity).get('download')
    common['download'] = (downloaded if isinstance(downloaded, dict)
                          and downloaded.get('release_tag') == release.tag
                          and downloaded.get('asset') == asset.name
                          and downloaded.get('sha256') == asset.sha256 else None)
    setup = {
        'name': asset.name,
        'url': asset.url,
        'sha256': asset.sha256,
        'size_bytes': asset.size_bytes,
        'platform': asset.platform[0] or None,
        'arch': asset.platform[1] or None,
    }
    if studio:
        message += f' Download and install manually from {common["release_url"]}'
        return _receipt(identity, 'update_available', message, asset=setup, **common)
    try:
        available_key = version_key(release.version)
        installed_key = version_key(identity.version)
    except ValueError:
        available_key, installed_key = (0,), (0,)
    if available_key > installed_key:
        return _receipt(identity, 'update_available',
                        f'OperonSI Studio {release.version} is available '
                        f'(installed {identity.version}).', asset=setup, **common)
    return _receipt(identity, 'up_to_date',
                    f'OperonSI Studio {identity.version} is the latest {channel} release.',
                    asset=setup, **common)


def _resolve_installer(identity, version, installer=None):
    if installer is not None:
        path = Path(installer).expanduser()
        if not path.is_file():
            raise InstallerMissing(f'Installer not found: {path}')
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
        'Download it from the release page and retry.'
    )


def prepare(*, identity=None, client=None, repository=None, channel='stable', refresh=False,
            offline=False, destination=None, progress=None, timeout=None):
    """Download and verify the setup package for the newest release."""
    identity = identity or globals()['identity']()
    if not updates_enabled():
        raise UpdatesDisabled('Update checks are disabled by OPERONSI_UPDATES.')
    client = client or Client(repository=repository, cache_dir=update_directory(identity),
                              offline=offline, timeout=timeout)
    status = check(identity=identity, client=client, channel=channel, refresh=refresh,
                   offline=offline)
    if status.get('error') == DigestMismatch.code:
        raise DigestMismatch(status['message'])
    if status['state'] != 'update_available':
        raise UpdateError(status['message'], detail=status['state'])
    asset_doc = status['asset']
    asset = Asset(name=asset_doc['name'], url=asset_doc['url'],
                  size_bytes=asset_doc['size_bytes'], sha256=asset_doc['sha256'])
    version = status['latest_version']
    target = Path(destination) if destination else (
        update_directory(identity) / version / asset.name)
    manual = status.get('installation') == 'manual'
    if manual and not re.fullmatch('[0-9a-f]{64}', asset.sha256):
        raise DigestMismatch(f'Missing SHA-256 for {asset.name}.')
    path = client.download(asset, target, progress=progress)
    digest = hashlib.sha256(Path(path).read_bytes()).hexdigest()
    if manual and (digest != asset.sha256 or Path(path).stat().st_size != asset.size_bytes):
        raise DigestMismatch(f'The downloaded package does not match {asset.name}.')
    download = {
        'version': version,
        'release_tag': status['release_tag'],
        'asset': asset.name,
        'path': str(path),
        'sha256': digest,
        'size_bytes': Path(path).stat().st_size,
        'downloaded_at': _now(),
        'recorded_at': _now(),
        'source': 'github',
    }
    if manual:
        download['installation'] = 'manual'
    _write_state(identity, dict(read_state(identity), state='ready', download=download))
    return dict(status, state='ready', download=download,
                message=f'Downloaded {asset.name} ({download["size_bytes"]} bytes) '
                        f'and verified its sha256.' + (' Install it manually.' if manual else ''))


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


def _declared_version(installer: Path) -> str:
    """Return the release version an installer filename declares, if any."""
    match = re.search(r'(\d+\.\d+\.\d+)', installer.stem)
    return match.group(1) if match else ''


def _stage_verified(identity, source: Path, digest: str, suffix: str) -> Path:
    """Copy the verified bytes to an O_EXCL staging file and return it.

    The digest is computed before this call; executing the copy instead of the
    original closes the hash-then-execute window: the bytes that run are the
    bytes written here, and O_EXCL stops a planted file from being reused.
    """
    staging = (update_directory(identity) / 'payloads').resolve()
    staging.mkdir(parents=True, exist_ok=True)
    target = staging / f'{digest}{suffix.lower()}'
    if target.is_symlink():
        # Never execute through a planted link: a payload is a regular file.
        try:
            target.unlink()
        except OSError as error:
            raise UpdateError(f'The staged update payload is unavailable: {target} ({error}).') from None
    for _attempt in range(2):
        try:
            fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o755)
        except FileExistsError:
            # A previous run staged this digest already; reuse it only when its
            # bytes still match, otherwise remove the partial copy and retry once.
            if (target.is_file() and not target.is_symlink()
                    and hashlib.sha256(target.read_bytes()).hexdigest() == digest):
                return target
            try:
                target.unlink()
            except OSError as error:
                raise UpdateError(
                    f'The staged update payload is unavailable: {target} ({error}).') from None
            continue
        try:
            with os.fdopen(fd, 'wb') as handle:
                handle.write(source.read_bytes())
        except OSError as error:
            try:
                target.unlink()
            except OSError:
                pass
            raise UpdateError(f'Cannot stage the verified update payload: {error}') from None
        try:
            if os.name != 'nt':
                os.chmod(target, 0o755)
        except OSError as error:
            try:
                target.unlink()
            except OSError:
                pass
            raise UpdateError(f'Cannot stage the verified update payload: {error}') from None
        return target
    raise UpdateError(f'The staged update payload is unavailable: {target}. Retry the update.')


def _manifest_path(root) -> Path:
    """Return the receipt that names the installed version.

    6.0 writes ``<root>/data/installation.json``; 5.x wrote it next to the
    application code.  Prefer the stable receipt so an upgrade is verified
    against what the new install engine actually committed.
    """
    root = Path(root)
    for candidate in (root / 'data' / 'installation.json', root / 'installation.json'):
        if candidate.is_file():
            return candidate
    return root / 'data' / 'installation.json'


def _manifest_version(manifest: Path) -> str:
    """Return the version installation.json declares, or '' when unreadable."""
    if not manifest.is_file():
        return ''
    try:
        return str(json.loads(manifest.read_text(encoding='utf-8')).get('version') or '')
    except (OSError, ValueError):
        return ''


def _persist_failure(identity, receipt):
    state = dict(receipt, state='failed', verified=False)
    _write_state(identity, state)
    return state


def apply(*, identity=None, installer=None, version=None, result_path=None, close_jobs=False,
          timeout=1800, command_prefix=None, extra_args=()):
    """Hand the verified payload to the installer and report the outcome.

    A clean installer exit is not proof that the release switched: the manifest
    the install engine writes is the ground truth.  ``state`` is persisted as
    ``applied`` only after that manifest names the requested version, so
    ``status()`` never reports a failed or unverifiable update as applied.
    """
    identity = identity or globals()['identity']()
    if not updates_enabled():
        raise UpdatesDisabled('Update checks are disabled by OPERONSI_UPDATES.')
    state = read_state(identity)
    pending_download = None
    download = state.get('download') or {}
    selected = download.get('path')
    if selected and download.get('installation') == 'manual':
        # Neither a portable archive nor StudioSetup.nsi uses the legacy installer's switches.
        raise UpdateError(f'This Studio package requires manual installation: {selected}')
    named = os.environ.get('OPERONSI_UPDATE_INSTALLER', '').strip()
    if installer is None and not selected and named:
        # An operator can name the installer through the environment; treat it
        # exactly like the explicit parameter so the digest is recorded and the
        # path is validated instead of executed on trust.
        installer = named
    if installer and selected:
        # A downloaded payload was already verified.  Executing a caller-supplied
        # file instead would run bytes the digest never covered, so refuse rather
        # than silently switching the source of truth.  Repeating the same
        # explicit installer after a failed attempt is not a switch, so allow a
        # retry of exactly the file already recorded.
        existing = state.get('download') or {}
        same = (existing.get('source') == 'explicit'
                and Path(str(existing.get('path') or '')).resolve()
                == Path(installer).expanduser().resolve())
        if not same:
            raise UpdateError('A downloaded update is already selected; clear the update '
                              'state before applying a different installer.')
    explicit = bool(installer) and not selected
    if explicit:
        # An operator can point the update at an installer built locally (a
        # release candidate, an offline mirror).  Record it exactly like a
        # downloaded payload so the digest and the result stay auditable, and
        # keep the executable inside a directory the install owns or one the
        # operator named explicitly: this parameter is not a general-purpose
        # command runner.
        executable_path = Path(installer).expanduser()
        if not executable_path.is_absolute():
            raise InstallerMissing(f'The update installer must be an absolute path: {executable_path}.')
        executable_path = executable_path.resolve()
        if not executable_path.is_file():
            raise InstallerMissing(f'The update installer is missing: {executable_path}.')
        suffix = executable_path.suffix.lower()
        if identity.platform.startswith('win'):
            if suffix != '.exe':
                raise InstallerMissing(
                    f'The Windows update installer must be an .exe file: {executable_path}.')
        elif suffix != '.sh':
            raise InstallerMissing(
                f'The POSIX update installer must be a .sh file: {executable_path}.')
        if executable_path.stat().st_size < 1024 * 1024:
            raise InstallerMissing(f'The update installer is too small to be a setup package: {executable_path}.')
        operator_dir = os.environ.get('OPERONSI_UPDATE_INSTALLER_DIR', '').strip()
        allowed = [update_directory(identity).resolve(), Path(identity.install_root).resolve()]
        if operator_dir:
            allowed.append(Path(operator_dir).expanduser().resolve())
        def inside(path):
            return any(path == base or base in path.parents for base in allowed)
        if not inside(executable_path):
            raise InstallerMissing(
                f'Refusing to run an installer outside {update_directory(identity)} or the '
                f'install root: {executable_path}. Move it there or set OPERONSI_UPDATE_INSTALLER_DIR.')
        versions = (Path(identity.install_root) / 'versions').resolve()
        if versions == executable_path or versions in executable_path.parents:
            raise InstallerMissing(
                f'Refusing to run an installer from the versions directory: {executable_path}.')
        declared = str(version or _declared_version(executable_path) or '').strip()
        if not declared:
            raise UpdateError('Cannot determine the installer version; pass version explicitly.')
        named_version = _declared_version(executable_path)
        if named_version and named_version != declared:
            raise UpdateError(
                f'The explicit version {declared} does not match the installer name '
                f'({executable_path.name} declares {named_version}).')
        digest = hashlib.sha256(executable_path.read_bytes()).hexdigest()
        download = {'path': str(executable_path), 'sha256': digest,
                    'version': declared, 'name': executable_path.name,
                    'size_bytes': executable_path.stat().st_size,
                    'recorded_at': _now(), 'source': 'explicit', 'explicit': True}
        pending_download = download
        expected = declared
        source = executable_path
        suffix = executable_path.suffix
    else:
        download = state.get('download') or {}
        if not download.get('path'):
            raise UpdateError('No update has been downloaded yet; run the download step first.')
        source = Path(download['path'])
        if not source.is_file():
            raise UpdateError(f'The downloaded update is missing: {source}. Download it again.')
        digest = hashlib.sha256(source.read_bytes()).hexdigest()
        if digest != str(download.get('sha256') or '').lower():
            raise DigestMismatch(f'{source.name} changed after it was verified; download it again.')
        workspace = Path(identity.workspace).resolve()
        trusted = update_directory(identity).resolve()
        resolved = source.resolve()
        if (resolved == workspace or workspace in resolved.parents) and not (
                resolved == trusted or trusted in resolved.parents):
            raise UpdateError(
                'The recorded update payload lives inside the workspace; refusing to run it. '
                'Download the update through the application.')
        expected = str(download['version'])
        suffix = source.suffix
        if suffix.lower() not in ('.exe', '.sh'):
            raise UpdateError(
                f'The downloaded update is not a runnable setup payload: {source.name}.')
    manifest = _manifest_path(identity.install_root)
    installed_before = _manifest_version(manifest)
    if installed_before and installed_before == expected:
        message = (f'installation.json already points at {installed_before}; applying '
                   f'{expected} would not switch the installation. Restart the application '
                   'and check the version.')
        if pending_download is None and state.get('download'):
            _persist_failure(identity, dict(state, state='failed', verified=False,
                                            download=None, error=message))
        raise UpdateError(message)
    if pending_download is not None:
        state = dict(state, state='ready', download=pending_download)
        _write_state(identity, state)
    active = running_jobs(identity)
    if active and not close_jobs:
        raise JobsRunning('Operator jobs are still running: ' + ', '.join(active[:5]) +
                          '. Wait for them or phrase the update as close_jobs=True.')
    try:
        executable = _stage_verified(identity, source, digest, suffix)
    except UpdateError as error:
        _persist_failure(identity, dict(state, installer=str(source),
                                        installed_version_before=identity.version,
                                        error=str(error)))
        raise
    executed_digest = hashlib.sha256(executable.read_bytes()).hexdigest()
    if executed_digest != digest:
        error = UpdateError(f'The staged update payload changed before it ran: {executable}.')
        _persist_failure(identity, dict(state, installer=str(executable),
                                        installed_version_before=identity.version,
                                        error=str(error)))
        raise error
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
    # The installer stops every process under the install root, including this
    # backend. Persist an in-flight marker first so a dead request still leaves
    # a state that the next start can reconcile with installation.json.
    _write_state(identity, dict(state, state='installing', installer=str(executable),
                                installed_version_before=identity.version,
                                executed_sha256=executed_digest,
                                started_at=_now()))
    try:
        completed = subprocess.run(argv, capture_output=True, text=True, errors='replace', timeout=timeout,
                                   encoding='utf-8')
    except (OSError, subprocess.TimeoutExpired) as failure:
        error = UpdateError(f'The installer did not finish: {failure}')
        _persist_failure(identity, dict(state, installer=str(executable),
                                        installed_version_before=identity.version,
                                        executed_sha256=executed_digest,
                                        error=str(error)))
        raise error from None
    tail = '\n'.join((completed.stdout or '').strip().splitlines()[-8:] +
                     (completed.stderr or '').strip().splitlines()[-8:]).strip()
    record = {}
    if result.is_file():
        try:
            record = json.loads(result.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            record = {}
    installed_after = ''
    manifest = _manifest_path(identity.install_root)
    if manifest.is_file():
        try:
            installed_after = str(json.loads(manifest.read_text(encoding='utf-8')).get('version') or '')
        except (OSError, ValueError):
            installed_after = ''
    receipt = dict(state, installed_version_before=identity.version,
                   installer=str(executable),
                   executed_sha256=executed_digest,
                   exit_code=completed.returncode,
                   result=record,
                   installed_version_after=installed_after or None,
                   log_tail=tail,
                   applied_at=_now())
    if completed.returncode != 0:
        receipt = _persist_failure(identity, receipt)
        raise UpdateError(
            f'The installer exited with code {completed.returncode}. '
            f'{(tail or "No output was captured.")[-800:]}', detail=receipt)
    if not installed_after:
        receipt = _persist_failure(identity, receipt)
        raise UpdateError(
            'The installer exited cleanly but wrote no version to installation.json; '
            'the update cannot be verified.', detail=receipt)
    if installed_after != expected:
        # A clean exit is not proof of a switch: the installer can return 0 after
        # skipping the replacement (locked files, missing payload).  The manifest
        # written by the install engine is the ground truth, so refuse to claim a
        # restart will load the new version when it still names another one.
        receipt = _persist_failure(identity, receipt)
        raise UpdateError(
            f'The installer exited cleanly but installation.json still points at '
            f'{installed_after}; the update to {expected} did not take '
            f'effect.', detail=receipt)
    receipt = dict(receipt, state='applied', verified=True)
    _write_state(identity, receipt)
    return dict(receipt, message=f'Installer accepted OperonSI Studio {expected}; '
                                 'restart the application to load it.')


def _reconcile_install(payload, identity):
    """Resolve an 'installing' state left by a backend the installer killed."""
    before = str(payload.get('installed_version_before') or '')
    manifest = _manifest_path(identity.install_root)
    after = ''
    if manifest.is_file():
        try:
            after = str(json.loads(manifest.read_text(encoding='utf-8')).get('version') or '')
        except (OSError, ValueError):
            after = ''
    if after and before and after != before:
        payload = dict(payload, state='applied', verified=True, installed_version_after=after)
        _write_state(identity, payload)
        return payload
    started = str(payload.get('started_at') or '')
    if started:
        try:
            age = time.time() - calendar.timegm(time.strptime(started, '%Y-%m-%dT%H:%M:%SZ'))
        except ValueError:
            age = 0
        # The installer kills this backend on purpose; if it also exited
        # without writing a result (crash, reboot, antivirus) the state would
        # otherwise stay 'installing' forever and block every later apply.
        if age > 30 * 60:
            return _persist_failure(identity, dict(
                payload,
                error='The installer did not report a result within 30 minutes; '
                      'the update is treated as failed. Check the install log and retry.'))
    result = Path(update_directory(identity)) / 'install-result.json'
    if result.is_file():
        try:
            record = json.loads(result.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            record = {}
        error = str(record.get('error') or '').strip()
        if error:
            payload = _persist_failure(identity, dict(payload, result=record, error=error))
            return payload
    return payload


def status(*, identity=None):
    """Return the remembered update state without touching the network."""
    identity = identity or globals()['identity']()
    payload = read_state(identity)
    if not payload:
        return _receipt(identity, 'idle', 'No update has been checked or downloaded yet.')
    if not payload.get('state'):
        payload = dict(payload, state='ready' if payload.get('download') else 'idle')
    if payload.get('state') == 'installing':
        payload = _reconcile_install(payload, identity)
    return payload
