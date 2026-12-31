"""Provision isolated operator environments declared by the imported library.

The library bundle is the only dependency source. ``sources/operonsi/environments.json``
declares the interpreter, package list and import probes; nothing here invents
versions or reads an external manifest. Creation is staged, locked per environment
and committed by receipt, so a failed attempt never replaces a working runtime.
"""
from __future__ import annotations
import re

import hashlib
import json
import os
import platform
import shutil
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
import urllib.request
import uuid
from datetime import datetime, timezone
from pathlib import Path

from . import environment_estimates as estimates
from . import environments

PIP_TRANSFER = ['--disable-pip-version-check', '--no-input', '--timeout', '120', '--retries', '3', '--progress-bar', 'off']
PIP_FALLBACK_INDEX = 'https://pypi.org/simple'
# The complete index catalogue this installer knows: the official index first,
# then every public mirror.  Each entry carries its own probe endpoint (see
# ``_probe_url`` and ``pip_index_catalog``) so a host can measure them all and
# install from whichever answers fastest; unreachable entries stay in the
# catalogue with a failed probe instead of disappearing.
PIP_INDEX_CATALOG: tuple[tuple[str, str], ...] = (
    ('pypi', 'https://pypi.org/simple'),
    ('tuna', 'https://pypi.tuna.tsinghua.edu.cn/simple'),
    ('aliyun', 'https://mirrors.aliyun.com/pypi/simple'),
    ('tencent', 'https://mirrors.cloud.tencent.com/pypi/simple'),
    ('huawei', 'https://repo.huaweicloud.com/repository/pypi/simple'),
    ('ustc', 'https://mirrors.ustc.edu.cn/pypi/simple'),
    ('bfsu', 'https://mirrors.bfsu.edu.cn/pypi/web/simple'),
    ('douban', 'https://pypi.doubanio.com/simple'),
    ('netease', 'https://mirrors.163.com/pypi/simple'),
    ('pythonhosted', 'https://pypi.python.org/simple'),
)
# CUDA wheel roots, same rule: official first, mirrors probed.  The version tag
# decides which sub-directory carries the pinned build.
CUDA_INDEX_CATALOG: tuple[tuple[str, str], ...] = (
    ('pytorch', 'https://download.pytorch.org/whl'),
    ('aliyun', 'https://mirrors.aliyun.com/pytorch-wheels'),
    ('sjtu', 'https://mirror.sjtu.edu.cn/pytorch-wheels'),
    ('bfsu', 'https://mirrors.bfsu.edu.cn/pytorch-wheels'),
)
PIP_PROBE_SECONDS = 3.0
_PIP_PROBES: dict[str, float | None] = {}
_PIP_INDEX_ORDER: list[str] | None = None
_CUDA_PROBES: dict[str, float | None] = {}
_CUDA_ORDERS: dict[str, list[str]] = {}


def _probe_url(index_url: str) -> str:
    """Endpoint the probe asks for: a small, always-present package listing."""
    return f"{index_url.rstrip('/')}/pip/"


def _probe_index(url: str, timeout: float = PIP_PROBE_SECONDS) -> float | None:
    """Seconds an index needed to answer a small request, or ``None`` on failure."""
    request = urllib.request.Request(_probe_url(url), method='HEAD')
    started = time.monotonic()
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            response.read(1)
    except Exception:
        return None
    return time.monotonic() - started


def _index_order(log=None) -> list[str]:
    """Indexes ordered by the latency this host actually measured.

    The official index is authoritative and always in the list, but a mirror that
    answers faster on this machine is tried first; an index that does not carry a
    pinned requirement is skipped by the resolver, so measured speed decides what
    is used and availability decides what falls through.  Probes are cached for
    the life of the process: one environment install resolves several times.
    """
    global _PIP_INDEX_ORDER
    if _PIP_INDEX_ORDER is not None:
        return _PIP_INDEX_ORDER
    measured: list[tuple[float, str]] = []
    for url in (url for _, url in PIP_INDEX_CATALOG):
        if url not in _PIP_PROBES:
            _PIP_PROBES[url] = _probe_index(url)
        latency = _PIP_PROBES[url]
        if latency is not None:
            measured.append((latency, url))
    measured.sort(key=lambda item: item[0])
    ordered = [url for _, url in measured]
    if PIP_FALLBACK_INDEX not in ordered:
        ordered.append(PIP_FALLBACK_INDEX)
    _PIP_INDEX_ORDER = ordered
    if log is not None and len(ordered) > 1:
        _emit(log, 'pip indexes by measured latency: ' + ', '.join(ordered))
    return ordered


def pip_index_catalog(log=None) -> list[dict]:
    """Every known index with the latency its probe measured on this host."""
    order = _index_order(log)
    reachable = {url: latency for url, latency in _PIP_PROBES.items() if latency is not None}
    position = {url: rank for rank, url in enumerate(order)}
    rows = []
    for name, url in PIP_INDEX_CATALOG:
        latency = _PIP_PROBES.get(url)
        rows.append({
            'name': name,
            'index_url': url,
            'probe_url': _probe_url(url),
            'reachable': latency is not None,
            'latency_ms': None if latency is None else round(latency * 1000),
            'rank': position.get(url),
        })
    rows.sort(key=lambda row: (row['rank'] is None, row['rank'] if row['rank'] is not None else 0))
    return rows


def _pip_index_attempts(log=None) -> list[list[str]]:
    """Index flags for one pip resolution, best measured link first.

    The process environment cannot silently redirect this: a machine-wide
    ``pip.ini`` pointing at a regional mirror is a known failure source (mirrors
    lag, drop pinned wheels, and serve CPU builds where a CUDA wheel was
    declared), so the installer always names its own index.  ``OPERONSI_PIP_INDEX``
    is the only supported override, for hosts without public egress.
    """
    declared = os.environ.get('OPERONSI_PIP_INDEX') or ''
    if declared:
        attempts = [['--index-url', declared]]
        if declared.rstrip('/') != PIP_FALLBACK_INDEX:
            attempts.append(['--index-url', PIP_FALLBACK_INDEX])
        return attempts
    return [['--index-url', url] for url in _index_order(log)]


_INDEX_MISS_MARKERS = ('Could not find a version that satisfies',
                       'No matching distribution found',
                       'from versions: none')


def _index_fallback_worthwhile(message: str) -> bool:
    """Whether a failure looks like a mirror that does not carry the wheel.

    A mirror can also answer ``403 Client Error: Forbidden`` for the wheel URL
    itself (the Tsinghua WAF blocks the campus egress path for some files while
    the index still lists them).  That is a per-index failure, not a missing
    requirement, so the next index in the measured order has to be tried.
    """
    text = str(message)
    if any(marker in text for marker in _INDEX_MISS_MARKERS):
        return True
    return 'Client Error: Forbidden' in text or 'HTTP error 403' in text


def _wheel_family(requirement: str) -> str | None:
    """Operating system a wheel requirement was built for, or None.

    A ``pip_wheels`` entry may name a platform-tagged wheel file (the compiled
    extensions that PyPI does not serve).  Declarations list one wheel per
    platform, so the installer has to drop the ones this host cannot load
    instead of letting pip reject the whole command: a Linux-only
    ``torch_scatter`` link made ``esm2`` report that a Windows environment had
    no supported wheel at all.
    """
    name = str(requirement).split('#', 1)[0].split('?', 1)[0].rstrip('/').rsplit('/', 1)[-1]
    if not name.lower().endswith('.whl'):
        return None
    tag = name[:-4].split('-')[-1].lower()
    if not tag or tag == 'any':
        return None
    if tag.startswith('win'):
        return 'windows'
    if tag.startswith(('manylinux', 'musllinux', 'linux')):
        return 'linux'
    if tag.startswith('macosx'):
        return 'darwin'
    return None


def _host_wheel_family() -> str:
    if sys.platform == 'win32':
        return 'windows'
    if sys.platform == 'darwin':
        return 'darwin'
    return 'linux'


def _wheel_requirements(wheels: list[str], log) -> list[str]:
    """Keep only the wheels built for this host; report the skipped ones."""
    host = _host_wheel_family()
    kept: list[str] = []
    for requirement in wheels:
        family = _wheel_family(requirement)
        if family is None or family == host:
            kept.append(requirement)
        else:
            _emit(log, f'skipping wheel built for {family}: {requirement}')
    return kept


def _pip_run(command, specs, *, log, env, timeout, progress=None, control=None,
             stall=None, startup=None, watch=None, flags=()):
    """Run one pip install, retrying an index miss through the public index."""
    stall = BUILD_STALL_SECONDS if stall is None else stall
    startup = PIP_STARTUP_SECONDS if startup is None else startup
    attempts = _pip_index_attempts(log)
    if len(attempts) == 1:
        # A single transient miss (proxy hiccup, index cache warm-up) must not
        # turn a declared dependency into "no versions", so retry once.
        attempts = attempts + attempts
    failure = None
    for position, extra in enumerate(attempts):
        try:
            return _run([*command, *flags, *extra, *PIP_TRUSTED, *specs], log=log, env=env,
                        timeout=timeout, progress=progress, control=control, stall=stall,
                        startup=startup, watch=watch)
        except RuntimeError as error:  # noqa: PERF203 - the retry is the point
            failure = error
            if position + 1 == len(attempts) or not _index_fallback_worthwhile(str(error)):
                raise
            _emit(log, f'pip index {extra or "configured"} does not carry the requirement: {error}')
    raise failure
PIP_TRUSTED = ['--trusted-host', os.environ['OPERONSI_PIP_TRUSTED_HOST']] if os.environ.get('OPERONSI_PIP_TRUSTED_HOST') else []
CONDA_FORGE = 'conda-forge'
CONDA_BIOCONDA = 'bioconda'
BIOCONDA_MARKERS = ('hmmer', 'infernal', 'prodigal', 'amrfinder', 'antismash')

PLATFORM = 'windows' if os.name == 'nt' else ('darwin' if sys.platform == 'darwin' else 'linux')
UNSUPPORTED_HINT = (
    '该环境依赖的命令行工具只有 Linux/macOS 构建（bioconda 与 conda-forge 都没有 win-64 包）。'
    '请在远程 Linux 服务器上准备该环境，或在本机手动安装后把目录链接进资源库。'
)
STALL_SECONDS = 60.0
BUILD_STALL_SECONDS = STALL_SECONDS
# A transfer makes progress as file growth, not as log lines, so its stall
# window is wider than a command that talks to the console.
# A 2.4 GB CUDA wheel over a slow mirror can stall for minutes; a transfer
# window that trips at three minutes restarts the download instead of
# finishing it. Fifteen minutes tolerates the gap and still ends a real hang.
TRANSFER_STALL_SECONDS = 900.0
# A conda/mamba solver reads package metadata for minutes before it writes
# anything into the watched trees. Give it its own, much wider margin so a slow
# solve is never mistaken for a hang.
SOLVE_STALL_SECONDS = 900.0
# The first line can take a while: pip resolves a large dependency graph before it
# prints anything, and micromamba unpacks its payload before the first progress bar.
# Only the silence *after* the command started talking is limited by ``stall``.
STARTUP_SECONDS = 300.0
# micromamba writes nothing to a pipe while it resolves and unpacks packages,
# so conda steps get a longer silent start-up window than pip steps.
CONDA_STARTUP_SECONDS = 1800.0
_CONDA_MISSING = re.compile(r'[\u251c\u2514]\S*\s*([A-Za-z0-9_.+\-]+)\s*=?\s*\S*\s*\*?\s*does not exist')


def platform_supported(entry) -> bool:
    """Return False when the manifest restricts an environment to other systems."""
    if not isinstance(entry, dict):
        return True
    platforms = entry.get('platforms') or ()
    if not platforms:
        return True
    return PLATFORM in {str(item).strip().lower() for item in platforms}


def unsupported_reason(entry) -> str:
    """Readable explanation for an environment that cannot run on this system."""
    if platform_supported(entry):
        return ''
    platforms = ', '.join(str(item) for item in (entry.get('platforms') or ()))
    title = str(entry.get('title') or 'this environment')
    return f'{title} 仅支持 {platforms}，当前系统为 {PLATFORM}。{UNSUPPORTED_HINT}'


def readable_conda_error(text: str) -> str:
    """Turn micromamba's solver dump into a short, actionable message."""
    value = str(text or '')
    if 'does not exist' not in value:
        return value
    missing: list[str] = []
    for line in value.splitlines():
        match = _CONDA_MISSING.search(line)
        if match:
            name = match.group(1).strip()
            if name and name not in missing and 'critical' not in name:
                missing.append(name)
    if not missing:
        return value
    listed = '、'.join(missing)
    return (
        f'当前系统找不到这些 conda 包：{listed}。'
        f'它们通常只有 Linux/macOS 的 bioconda 构建，Windows 没有对应包。{UNSUPPORTED_HINT}'
    )
LOGS = '.operonsi-environment-logs'
ERRORS = '.operonsi-environment-errors'
PROGRESS = '.operonsi-environment-progress'
MAMBA_MIN_BYTES = 1_000_000
# Concurrent preparations share one micromamba binary and one disk. Without
# these guards, six environments download it six times and replace an image a
# sibling process is already running, which Windows rejects with
# ``[WinError 5] access denied``.
_MAMBA_LOCK = threading.Lock()
_PREPARE_SLOTS: dict[str, threading.BoundedSemaphore] = {}
_PREPARE_SLOTS_LOCK = threading.Lock()


def _slot_for(root) -> threading.BoundedSemaphore:
    """Return the installation slot for one environment root.

    Local installs and remote-agent installs run against different roots and
    must not block each other, so the in-process serialisation is keyed by the
    resolved root instead of being global.
    """
    key = str(base(root))
    with _PREPARE_SLOTS_LOCK:
        slot = _PREPARE_SLOTS.get(key)
        if slot is None:
            slot = threading.BoundedSemaphore(1)
            _PREPARE_SLOTS[key] = slot
        return slot


def base(root=None) -> Path:
    return environments.root() if root is None else environments._native_path(Path(root).expanduser())


def target(name: str, root=None) -> Path:
    return base(root) / name


def spec_sha256(entry: dict) -> str:
    return hashlib.sha256(json.dumps(entry, sort_keys=True, ensure_ascii=True).encode('utf-8')).hexdigest()


def _read(path: Path):
    try:
        return json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}


def receipt(name: str, root=None) -> dict:
    return _read(target(name, root) / 'receipt.json')


def _error_path(name: str, root=None) -> Path:
    return base(root) / ERRORS / f'{name}.json'


def log_path(name: str, root=None) -> Path:
    """Persistent, append-only log for every operation on one environment."""
    return base(root) / LOGS / f'{name}.log'


def append_log(name: str, line: str, root=None) -> None:
    """Write one timestamped line; never let logging break an install."""
    try:
        target = log_path(name, root)
        target.parent.mkdir(parents=True, exist_ok=True)
        stamp = time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())
        with target.open('a', encoding='utf-8') as handle:
            handle.write(f'[{stamp}] {line}\n')
    except OSError:
        pass


def progress_path(name: str, root=None) -> Path:
    return base(root) / PROGRESS / f'{name}.json'


def read_progress(name: str, root=None) -> dict:
    return _read(progress_path(name, root))


def _write_progress(name: str, root, value: dict) -> None:
    path = progress_path(name, root)
    path.parent.mkdir(parents=True, exist_ok=True)
    if value.get('phase') == 'failed' and read_progress(name, root).get('phase') == 'cancelled':
        # A cancellation recorded by the request thread must not be replayed as a
        # failure by the worker that was stopped halfway.
        return
    if value.get('phase') in ('ready', 'failed', 'cancelled'):
        # Transient download bookkeeping must not outlive the run: a ready
        # environment that still advertises "stage: downloading" confuses the panel.
        value = {key: item for key, item in value.items()
                 if key not in ('stage', 'fetched', 'pid', 'command')}
    temporary = path.with_name(
        f'.{path.name}.{os.getpid()}-{threading.get_ident()}-{uuid.uuid4().hex[:6]}.tmp'
    )
    temporary.write_text(json.dumps(value, indent=2), encoding='utf-8')
    for attempt in range(5):
        try:
            os.replace(temporary, path)
            return
        except PermissionError:
            if attempt == 4:
                raise
            time.sleep(0.05 * (attempt + 1))


def _usage(*directories) -> tuple[int, int]:
    size = files = 0
    for directory in directories:
        for parent, _, names in os.walk(directory):
            for item in names:
                try:
                    size += (Path(parent) / item).stat().st_size
                    files += 1
                except OSError:
                    pass
    return size, files


def mark_cancelled(name: str, root=None) -> bool:
    """Report a cancelled preparation immediately instead of waiting for the worker.

    Returns ``False`` when the environment already finished, so callers can tell the
    difference between a cancelled preparation and one that was committed first.
    """
    progress = read_progress(name, root)
    phase = str(progress.get('phase') or '')
    if phase not in {'queued', 'creating', 'installing', 'probing', 'committing'}:
        return False
    progress.update({'phase': 'cancelled', 'detail': 'cancelled by user', 'error': '',
                     'updated_at': _now()})
    _write_progress(name, root, progress)
    return True


def mark_failed(name: str, root, error) -> bool:
    """Record why a preparation stopped so the panel can show it.

    The worker used to swallow the exception, which left a request that returned
    200 with the last recorded phase still in place: pressing "prepare" again
    looked like a no-op.  A failure is a state, so it belongs in the progress file.
    """
    progress = read_progress(name, root) or {'name': name}
    if str(progress.get('phase') or '') == 'ready':
        return False
    message = f'{type(error).__name__}: {error}'
    progress.update({'phase': 'failed', 'detail': message[:400], 'error': message[:4000],
                     'updated_at': _now()})
    _write_progress(name, root, progress)
    return True



def _split_dependency_counts(rows) -> dict:
    """Count required dependencies apart from the optional ones.

    Only a missing *required* dependency makes an environment unusable, and the
    panel derives that from these two counters.  An optional binding that cannot
    be installed (``vina`` has no cp311 wheel) used to hold the card at
    "依赖缺失" even when every required dependency was in place.
    """
    required = [row for row in rows if not row.get('optional')]
    optional = [row for row in rows if row.get('optional')]
    return {
        'dependency_total': len(required),
        'dependency_installed': sum(1 for row in required if row.get('installed')),
        'optional_total': len(optional),
        'optional_installed': sum(1 for row in optional if row.get('installed')),
        'optional_missing': [str(row.get('name')) for row in optional if not row.get('installed')][:8],
    }


def dependency_counts(rows) -> dict:
    """Public form of the required/optional split for callers outside this module.

    The remote snapshot used to overwrite ``dependency_total`` with the combined
    count, which is why a ready environment with one optional binding still read
    as "依赖缺失" in the panel.
    """
    return _split_dependency_counts(rows)


def _dependency_fields(result: dict, entry: dict, directory: Path) -> None:
    """Attach declared-dependency counts even when the environment is not built yet.

    A brand new install has no interpreter, so the card used to hide "0 of 19"
    and the only visible state was "not installed" with no hint about what an
    install would bring.  Reporting the counts here keeps every state honest.
    """
    try:
        installed, total, rows = dependency_status(entry, directory)
    except Exception:
        return
    result['dependencies'] = rows
    result.update(_split_dependency_counts(rows))
    result['missing_dependencies'] = [str(row.get('name')) for row in rows
                                      if not row.get('installed') and not row.get('optional')][:8]


PREPARABLE_STATUSES = frozenset({'missing', 'failed', 'stale', 'incomplete'})


def needs_preparation(status: str) -> bool:
    """Return True when an environment in ``status`` should be prepared."""
    return status in PREPARABLE_STATUSES


def state(name: str, root=None, source=None, *, alive=None) -> dict:
    """Report one environment without creating or probing anything."""
    entry = environments.describe(name, source)
    directory = target(name, root)

    def interpreter():
        for layout in ('bin/python', 'Scripts/python.exe', 'python.exe'):
            candidate = directory / layout
            if candidate.is_file() and os.access(candidate, os.X_OK):
                return candidate
        return None

    python = interpreter()
    if python is None and _restore_previous(name, root):
        # An interrupted commit left the working tree in ``.previous-*``.
        python = interpreter()
    if python is None and entry.get('venv_shared') and directory.is_dir():
        # A new server build replaces the interpreter this venv inherits from, so
        # its links dangle until they are pointed at the running interpreter.
        try:
            if rebind_venv(str(directory)):
                python = interpreter()
        except OSError:
            python = None
    expected = spec_sha256(entry)
    recorded = receipt(name, root)
    error = _read(_error_path(name, root))
    result = {
        'name': name,
        'python': str(entry.get('python', '3.11')),
        'spec_sha256': expected,
        'interpreter': str(python) if python else '',
        'location': str(directory),
        'imports': list(entry.get('imports') or []),
    }
    if not platform_supported(entry):
        # An environment the current platform cannot build is not a failed install:
        # it is simply not available here, and the reason travels with the note.
        result['status'] = 'missing'
        result['error'] = error.get('message') or unsupported_reason(entry)
        _dependency_fields(result, entry, directory)
    elif python is None:
        if error.get('message'):
            result['status'] = 'failed'
            result['error'] = error['message']
        elif directory.is_dir():
            # The directory exists but cannot start: call that failed rather than
            # "not installed", which hid a broken interpreter behind a fresh-install
            # button that would have refused to run.
            result['status'] = 'failed'
            result['error'] = 'the environment directory exists but its interpreter cannot start'
        else:
            result['status'] = 'missing'
            result['error'] = ''
        _dependency_fields(result, entry, directory)
    elif recorded.get('spec_sha256') != expected:
        result['status'] = 'stale'
        result['error'] = ''
    else:
        # Being installed is not the same as being usable: an environment whose
        # declared dependencies are missing still reports a working interpreter,
        # which used to surface as "ready" next to "0 of 19 installed" and then
        # failed every operator at run time.
        installed, total, rows = dependency_status(entry, directory)
        result['dependencies'] = rows
        result.update(_split_dependency_counts(rows))
        missing = [str(row.get('name')) for row in rows
                   if not row.get('installed') and not row.get('optional')]
        optional = [str(row.get('name')) for row in rows
                    if not row.get('installed') and row.get('optional')]
        result['missing_dependencies'] = missing[:8]
        result['optional_missing'] = optional[:8]
        if missing:
            detail = ', '.join(missing[:5])
            if len(missing) > 5:
                detail += f' (+{len(missing) - 5} more)'
            result['status'] = 'incomplete'
            result['error'] = (f'{installed} of {total} declared dependencies are installed; '
                               f'missing: {detail}')
        else:
            # A ready environment must not inherit the message from an older,
            # interrupted attempt: the error file survives a later successful
            # prepare and used to make healthy environments look broken.
            result['status'] = 'ready'
            result['error'] = ''
    result['used_by'] = []
    reap_stale(name, root, alive=alive)
    progress = read_progress(name, root)
    result['progress'] = progress
    if progress.get('phase') == 'queued':
        result['status'] = 'queued'
        result['error'] = ''
    elif progress.get('phase') in {'creating', 'installing', 'probing', 'committing'}:
        result['status'] = 'installing'
        result['error'] = ''
    return result


def plan(root=None, descriptors=None, source=None, alive=()) -> dict:
    """Plan every declared environment, optionally annotating operator owners."""
    owners = {}
    for descriptor in descriptors or ():
        name = (descriptor.get('resources') or {}).get('environment')
        if name:
            owners.setdefault(name, []).append(descriptor.get('id'))
    result = {}
    for name in sorted(environments.load(source)):
        item = state(name, root, source, alive=name in alive)
        item['used_by'] = sorted(owners.get(name, []))
        result[name] = item
    return result


def _now() -> str:
    return time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())


_ACTIVE_PHASES = frozenset({'queued', 'creating', 'installing', 'probing', 'committing'})
_STALE_AFTER = 180.0


def _age_seconds(stamp) -> float:
    """Seconds since an ``updated_at`` marker; unknown stamps count as stale."""
    try:
        moment = datetime.strptime(str(stamp), '%Y-%m-%dT%H:%M:%SZ').replace(tzinfo=timezone.utc)
    except (TypeError, ValueError):
        return float('inf')
    return (datetime.now(timezone.utc) - moment).total_seconds()


def progress_stale(progress: dict, stale_after: float = _STALE_AFTER) -> bool:
    """True when an active phase was last touched too long ago to still be running."""
    if str(progress.get('phase') or '') not in _ACTIVE_PHASES:
        return False
    return _age_seconds(progress.get('updated_at')) > stale_after


def mark_ready(name: str, root, progress: dict) -> dict:
    """Record a finished preparation and forget why the previous one failed.

    Reporting a ready environment next to the error of an older attempt made the
    panel look broken even though every dependency was installed.
    """
    progress = dict(progress or {})
    progress.pop('error', None)
    progress.pop('detail', None)
    progress['phase'] = 'ready'
    progress['updated_at'] = _now()
    _write_progress(name, root, progress)
    return progress


def reap_stale(name: str, root=None, *, alive=None) -> str:
    """Turn an orphaned active phase into a readable failure; return its message.

    ``alive`` says the caller still holds a job for this environment.  An install
    that waits for the shared bootstrap lock writes ``queued`` and then stays
    silent for minutes, so age alone would turn a healthy queue into a wall of
    "the last install was interrupted" failures.
    """
    if alive:
        return ''
    progress = read_progress(name, root)
    if not progress_stale(progress):
        return ''
    message = '上次安装已中断（安装进程已退出），请重新准备该环境。'
    base(root).mkdir(parents=True, exist_ok=True)
    path = _error_path(name, root)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({'message': message, 'at': _now()}, indent=2), encoding='utf-8')
    _write_progress(name, root, {**progress, 'phase': 'failed', 'detail': 'interrupted',
                                 'error': message, 'updated_at': _now()})
    return message


def _emit(log, message):
    if log is not None:
        log(message)
    else:
        print(message, flush=True)


class Cancelled(RuntimeError):
    """Raised when the user cancels an environment preparation."""


class _Control:
    """Cooperative cancellation handle shared by the web layer and the installer."""

    def __init__(self, event=None):
        self.event = event or threading.Event()
        self.process = None

    @property
    def stopped(self):
        return self.event.is_set()

    def check(self):
        if self.event.is_set():
            raise Cancelled('preparation was cancelled')

    def stop(self):
        self.event.set()
        process = self.process
        if process is not None and process.poll() is None:
            try:
                process.kill()
            except OSError:
                pass



_PIP_BYTES = re.compile(r'\(\s*(\d+(?:\.\d+)?)(?:\s*/\s*\d+(?:\.\d+)?)?\s*([kKmMgG]i?[bB])\s*\)')


def _gpu_available() -> bool:
    """True when a CUDA device is visible on this machine."""
    if shutil.which('nvidia-smi') is None:
        return False
    try:
        probe = subprocess.run(['nvidia-smi', '-L'], capture_output=True, text=True, errors='replace', timeout=20)
    except (OSError, subprocess.SubprocessError):
        return False
    return probe.returncode == 0 and 'GPU' in (probe.stdout or '')


def _cpu_entry(entry: dict) -> dict:
    """Drop CUDA torch pins and let the installer fetch the CPU wheel instead."""
    def wanted(value: str) -> bool:
        return not re.match(r'^\s*torch[a-z]*([=<>!~ ]|$)', str(value), re.IGNORECASE)

    updated = dict(entry)
    for key in ('requirements', 'pip_wheels', 'pip_pypi', 'no_deps'):
        values = entry.get(key)
        if isinstance(values, list):
            updated[key] = [item for item in values if wanted(item)]
    updated['torch_cpu'] = True
    updated['torch_cuda'] = False
    return updated


def _track_line(line: str, progress: dict) -> None:
    text = line.strip()
    if not text:
        return
    match = _PIP_BYTES.search(text)
    if match and 'ownloading' in text:
        scale = {'kb': 1024.0, 'kib': 1024.0, 'mb': 1024.0 ** 2, 'mib': 1024.0 ** 2,
                 'gb': 1024.0 ** 3, 'gib': 1024.0 ** 3}.get(match.group(2).lower())
        if scale:
            fetched = int(progress.get('fetched') or 0) + int(float(match.group(1)) * scale)
            progress['fetched'] = fetched
            progress['bytes'] = max(int(progress.get('bytes') or 0), fetched)
            progress['stage'] = 'downloading'
            progress['files'] = int(progress.get('files') or 0) + 1
            progress['detail'] = text[:200]
            progress['updated_at'] = _now()
        return
    if text.startswith('Collecting ') or text.startswith('Requirement already satisfied'):
        progress['files'] = int(progress.get('files') or 0) + 1
        progress['updated_at'] = _now()


def _flush_progress(progress: dict) -> None:
    name = progress.get('name')
    root = progress.get('root')
    if not name or not root:
        return
    payload = {key: value for key, value in progress.items() if key != 'root'}
    try:
        _write_progress(name, root, payload)
    except OSError:
        pass

def _mamba_cache(root) -> Path | None:
    """Return the micromamba package cache when it lives outside the environment root."""

    override = os.environ.get('OPERONSI_MAMBA_CACHE') or os.environ.get('MAMBA_ROOT_PREFIX')
    candidates = []
    if override:
        candidates.append(Path(override).expanduser() / 'pkgs')
    try:
        candidates.append(base(root).parent / 'mamba-cache' / 'pkgs')
    except Exception:
        pass
    for candidate in candidates:
        try:
            if candidate.is_dir():
                return candidate
        except OSError:
            continue
    return None

def _process_io(pid):
    """Return a strictly growing activity counter for one process.

    Linux exposes byte counters in /proc; Windows has no equivalent, so the
    process CPU time is used there.  Either way a solver that is busy reading
    metadata looks different from a process that is hung, even when it has not
    written a byte into the watched trees yet.
    """

    try:
        with open(f'/proc/{pid}/io', 'rb') as handle:
            total = 0
            for line in handle.read().decode('ascii', 'replace').splitlines():
                key, _, value = line.partition(':')
                if key in ('read_bytes', 'write_bytes', 'rchar', 'wchar'):
                    total += int(value.strip())
            return total
    except (OSError, ValueError):
        pass
    try:
        import psutil
        times = psutil.Process(pid).cpu_times()
        return int((times.user + times.system) * 1_000_000)
    except Exception:  # psutil unavailable, or the process already exited
        return None


_WATCH_ENTRY_LIMIT = 20000
_WATCH_DEPTH = 8


def _directory_bytes(path):
    """Return (total bytes, entry count) below ``path`` within a fixed budget."""

    total = 0
    entries = 0
    stack = [(Path(path), 0)]
    while stack:
        current, depth = stack.pop()
        try:
            for entry in os.scandir(current):
                entries += 1
                if entries > _WATCH_ENTRY_LIMIT:
                    return total, entries
                try:
                    if entry.is_file(follow_symlinks=False):
                        total += entry.stat(follow_symlinks=False).st_size
                    elif depth < _WATCH_DEPTH and entry.is_dir(follow_symlinks=False):
                        stack.append((Path(entry.path), depth + 1))
                except OSError:
                    continue
        except OSError:
            continue
    return total, entries


def _activity_signature(paths):
    """Summarise the byte-level progress of files and directories a child writes.

    An entry count alone cannot tell a growing 3 GB download from a stalled one:
    pip keeps the same temporary files while the payload grows. Summing the bytes
    below each watched path is what lets the watchdog distinguish "still
    downloading" from "hung"; the entry count stays as a cheap tie-breaker.
    """

    signature = []
    for path in paths:
        try:
            if not path.exists():
                signature.append((str(path), -1))
                continue
            if path.is_file():
                stat = path.stat()
                signature.append((str(path), 'file', stat.st_size, stat.st_mtime_ns))
                continue
            size, entries = _directory_bytes(path)
            signature.append((str(path), 'dir', size, entries))
        except OSError:
            signature.append((str(path), 'missing', -1, -1))
    return tuple(signature)


def _pip_volume_base(command):
    """Return cache/scratch directories on the environment's own volume.

    ``command[0]`` is the staging interpreter (``<staging>/python.exe`` on
    Windows, ``<staging>/bin/python`` elsewhere), so the library root and the
    environment entry are both reachable from it without threading more state
    through the installer.
    """
    try:
        python = Path(str(command[0]))
        staging = python.parent if os.name == 'nt' else python.parent.parent
        environments = staging.parent
        library = environments.parent
        if not library.is_dir():
            return None
        cache = library / '.pip-cache'
        cache.mkdir(parents=True, exist_ok=True)
        return {'cache': cache, 'scratch': staging}
    except (OSError, ValueError, IndexError):
        return None


def _ensure_free_space(path, needed_bytes, *, label='installation'):
    """Fail fast with a clear message instead of an errno-28 deep in pip."""
    import shutil as _shutil
    try:
        free = _shutil.disk_usage(str(path)).free
    except OSError:
        return
    if free < int(needed_bytes):
        raise EnvironmentError(
            f'{label} needs about {int(needed_bytes) / 1e9:.1f} GB free, but '
            f'{path} has {free / 1e9:.1f} GB. Free disk space and prepare the '
            f'environment again.')


def _is_pip(command):
    names = {Path(str(part)).name.lower().removesuffix('.exe') for part in command}
    return bool(names & {'pip', 'pip3'})


def _pip_progress_environment(command, env):
    """Give one pip run a private cache and temp directory the watchdog can watch.

    pip reports a download as file growth, never as console output, so a stalled
    transfer used to look exactly like a healthy one: the process kept writing
    bytes and the kernel I/O counters kept resetting the watchdog (the esm2 torch
    download sat that way for forty-five minutes). A directory only this run
    writes to turns real progress into a cheap signal, and it also bounds what
    has to be removed afterwards.
    """

    if not _is_pip(command):
        return env, [], None
    volume = _pip_volume_base(command)
    prepared = dict(env or os.environ)
    # Keep pip's caches and scratch on the volume that owns the environment.
    # The old default (the user profile cache) filled a small system drive with
    # a 2.4 GB CUDA wheel and its extracted copy, so torch installs died with
    # "No space left on device" while the install volume had hundreds of GB.
    if volume is not None:
        scratch = Path(tempfile.mkdtemp(prefix='.pip-tmp-', dir=volume['scratch']))
    else:
        scratch = Path(tempfile.mkdtemp(prefix='operonsi-pip-progress-'))
    # One shared wheel cache makes a 2.4 GB CUDA wheel download once instead of
    # once per environment; only the temp directory stays private to this run.
    cache = Path(os.environ.get('OPERONSI_PIP_CACHE_DIR')
                 or (volume['cache'] if volume is not None
                     else (Path.home() / '.cache' / 'operonsi' / 'pip')))
    prepared['PIP_CACHE_DIR'] = str(cache)
    for name in ('TEMP', 'TMP', 'TMPDIR'):
        prepared[name] = str(scratch / 'tmp')
    cache.mkdir(parents=True, exist_ok=True)
    (scratch / 'tmp').mkdir(parents=True, exist_ok=True)
    return prepared, [scratch, cache], scratch


def _run(argv, *, log, env=None, timeout=3600, progress=None, control=None,
         stall=BUILD_STALL_SECONDS, watch=None, deadline=None, startup=None):
    command = [str(part) for part in argv]
    if control is not None:
        control.check()
    watched = [Path(item) for item in (watch or ()) if item]
    scratch = None
    if not watched:
        env, watched, scratch = _pip_progress_environment(command, env)
        if scratch is not None and float(stall or 0.0) >= BUILD_STALL_SECONDS:
            stall = TRANSFER_STALL_SECONDS
    _emit(log, '$ ' + ' '.join(command))
    if progress is not None:
        progress.update({'command': ' '.join(command)[:400], 'pid': None, 'updated_at': _now()})
    process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                               bufsize=0, env=env)
    if progress is not None:
        progress['pid'] = process.pid
        progress['updated_at'] = _now()
    if control is not None:
        control.process = process
    deadline = time.monotonic() + timeout if timeout else None
    chunks: list[str] = []
    last_flush = [time.monotonic()]
    started_at = time.monotonic()
    last_output = [started_at]
    first_output = [0.0]

    def drain():
        buffer = b''
        try:
            stream = process.stdout
            while True:
                block = stream.read(4096)
                if not block:
                    break
                last_output[0] = time.monotonic()
                buffer += block
                while True:
                    cut = min((index for index in (buffer.find(b'\r'), buffer.find(b'\n'))
                               if index >= 0), default=-1)
                    if cut < 0:
                        break
                    raw, buffer = buffer[:cut], buffer[cut + 1:]
                    line = raw.decode('utf-8', 'replace').strip()
                    if not line:
                        continue
                    if not first_output[0]:
                        first_output[0] = time.monotonic()
                    chunks.append(line)
                    if progress is not None:
                        _track_line(line, progress)
                        if time.monotonic() - last_flush[0] > 1.5:
                            last_flush[0] = time.monotonic()
                            _flush_progress(progress)
            if buffer:
                line = buffer.decode('utf-8', 'replace').strip()
                if line:
                    if not first_output[0]:
                        first_output[0] = time.monotonic()
                    chunks.append(line)
        except Exception:
            pass

    reader = threading.Thread(target=drain, name='operonsi-run-reader', daemon=True)
    reader.start()
    activity = _activity_signature(watched)
    sampled = time.monotonic()
    sample_interval = min(5.0, max(0.25, (float(stall) if stall else 5.0) / 4.0))
    sampled_io = [time.monotonic()]
    io_mark = [_process_io(process.pid)]
    try:
        while process.poll() is None:
            if control is not None and control.stopped:
                process.kill()
                raise Cancelled(f'preparation was cancelled during {" ".join(command[:2])}')
            if watched and time.monotonic() - sampled > sample_interval:
                sampled = time.monotonic()
                current = _activity_signature(watched)
                if current != activity:
                    activity = current
                    last_output[0] = time.monotonic()
                else:
                    # A solver spends minutes reading metadata before it writes
                    # anything into the watched trees; the kernel counters
                    # still show that the process is working.
                    current_io = _process_io(process.pid)
                    if current_io is not None:
                        if io_mark[0] is not None and current_io > io_mark[0]:
                            last_output[0] = time.monotonic()
                        io_mark[0] = current_io
            if not watched and time.monotonic() - sampled_io[0] > 1.0:
                sampled_io[0] = time.monotonic()
                current_io = _process_io(process.pid)
                if current_io is not None:
                    if io_mark[0] is not None and current_io > io_mark[0]:
                        last_output[0] = time.monotonic()
                    io_mark[0] = current_io
            waited = time.monotonic() - last_output[0]
            if first_output[0]:
                limit, what = stall, (f'made no file progress or output for {stall:.0f}s'
                                      if watched else f'produced no output for {stall:.0f}s')
            else:
                grace = STARTUP_SECONDS if startup is None else startup
                limit, what = grace, f'printed nothing in {grace:.0f}s'
            if limit and waited > limit:
                process.kill()
                detail = (f'aborted instead of waiting for the {timeout}s limit'
                          if timeout else
                          f'aborted after {waited:.0f}s without progress')
                raise RuntimeError(f'{" ".join(command[:2])} {what}; {detail}')
            if deadline is not None and time.monotonic() > deadline:
                process.kill()
                raise RuntimeError(f'{" ".join(command[:3])} timed out after {timeout}s')
            if progress is not None:
                progress['updated_at'] = _now()
            time.sleep(0.4)
    finally:
        if control is not None:
            control.process = None
        if scratch is not None:
            shutil.rmtree(scratch, ignore_errors=True)
    reader.join(timeout=10)
    output = '\n'.join(chunks)
    if progress is not None:
        _flush_progress(progress)
    if control is not None and control.stopped:
        raise Cancelled(f'preparation was cancelled during {" ".join(command[:2])}')
    tail = output or ''
    for line in [line for line in tail.splitlines() if line.strip()][-25:]:
        _emit(log, '  ' + line)
    if process.returncode:
        detail = " | ".join(line for line in tail.splitlines() if line.strip())[-600:]
        readable = readable_conda_error(detail)
        if readable != detail:
            raise RuntimeError(readable)
        raise RuntimeError(f'{" ".join(command[:2])} exited with {process.returncode}: {detail}')
    return tail


_SPACE_MARGIN = 1.25
_SPACE_FLOOR = 512 * 1024 * 1024


def require_space(root, needed, *, what='installation') -> int:
    """Refuse to start when the destination volume cannot hold ``needed`` bytes."""

    destination = base(root)
    try:
        destination.mkdir(parents=True, exist_ok=True)
        usage = shutil.disk_usage(str(destination))
    except OSError:
        return 0
    required = int(max(needed, 0) * _SPACE_MARGIN) + _SPACE_FLOOR
    if needed and usage.free < required:
        raise RuntimeError(
            f'not enough free space for {what}: {required} bytes required, '
            f'{usage.free} bytes available at {destination}')
    return usage.free


def _validate(spec: dict):
    if not isinstance(spec, dict):
        raise ValueError('invalid environment declaration')
    version = str(spec.get('python', '3.11'))
    if not version.replace('.', '').isdigit():
        raise ValueError(f'invalid Python version: {version}')
    for field in ('requirements', 'pip_pypi', 'pip_wheels', 'no_build_isolation', 'no_deps', 'conda_packages'):
        value = spec.get(field) or []
        if not isinstance(value, list) or any(not isinstance(item, str) for item in value):
            raise ValueError(f'invalid environment field: {field}')
    for value in (spec.get('requirements') or []) + (spec.get('pip_pypi') or []) + (spec.get('pip_wheels') or []):
        lowered = value.lower()
        if 'file:' in lowered or 'ssh:' in lowered or lowered.startswith(('/', '.')) or 'git@' in lowered:
            raise ValueError(f'unsupported package source: {value}')
    patches = spec.get('patches') or []
    if not isinstance(patches, list) or any(not isinstance(item, dict) for item in patches):
        raise ValueError('invalid environment field: patches')
    for item in patches:
        if not isinstance(item.get('path'), str) or not item['path'].strip():
            raise ValueError('invalid environment patch path')
        if not isinstance(item.get('content'), str) or not item['content'].strip():
            raise ValueError('invalid environment patch content')
        if str(item.get('mode') or 'append').lower() not in {'append', 'write'}:
            raise ValueError('invalid environment patch mode')
        relative = Path(item['path'])
        if relative.is_absolute() or '..' in relative.parts:
            raise ValueError('environment patch path must stay inside site-packages')
    build_env = spec.get('build_env') or {}
    if not isinstance(build_env, dict) or any(
            not isinstance(key, str) or not isinstance(value, str) for key, value in build_env.items()):
        raise ValueError('invalid environment field: build_env')
    for value in spec.get('no_build_isolation') or []:
        candidate = value.split(' @ ', 1)[1].strip() if ' @ ' in value else value.strip()
        if '://' not in candidate:
            # A bare requirement names a package that the environment already
            # declares; building it without isolation is the whole point of the
            # field, so there is no remote source to vet here.
            continue
        if not (candidate.startswith('https://') or candidate.startswith('git+https://')):
            raise ValueError(f'only https package sources are allowed: {value}')


def _mamba_usable(path: Path) -> bool:
    """A micromamba download only counts once the whole binary is on disk."""
    try:
        return path.is_file() and path.stat().st_size >= MAMBA_MIN_BYTES
    except OSError:
        return False


_INSTALL_LOCK = '.operonsi-install.lock'
_LOCK_STATE: dict[str, object] = {'handle': None}


def _lock_handle(handle) -> None:
    if os.name == 'nt':
        import msvcrt

        handle.seek(0)
        msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
    else:
        import fcntl

        fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)


def _unlock_handle(handle) -> None:
    if os.name == 'nt':
        import msvcrt

        handle.seek(0)
        try:
            msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
        except OSError:
            pass
    else:
        import fcntl

        try:
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
        except OSError:
            pass


def _acquire_slot(control, root=None) -> None:
    """Hold the single installation slot shared by every process.

    Environments are created by several processes at once (desktop API, remote
    agent, CLI). A threading semaphore only serialises one process, so the slot
    is also backed by an OS file lock under the environment root: two installs
    can never unpack into the same disk region concurrently.
    """
    slot = _slot_for(root)
    while not slot.acquire(timeout=0.5):
        control.check()
    try:
        directory = base(root)
        directory.mkdir(parents=True, exist_ok=True)
        handle = (directory / _INSTALL_LOCK).open('a+b')
        waited = False
        while True:
            try:
                _lock_handle(handle)
                break
            except OSError:
                if not waited:
                    waited = True
                    control.check()
                control.check()
                time.sleep(2.0)
        _LOCK_STATE['handle'] = handle
        _LOCK_STATE['slot'] = slot
    except BaseException:
        slot.release()
        raise


def _release_slot() -> None:
    handle = _LOCK_STATE.pop('handle', None)
    if handle is not None:
        try:
            _unlock_handle(handle)
        finally:
            try:
                handle.close()
            except OSError:
                pass
    try:
        slot = _LOCK_STATE.pop('slot', None)
        if slot is None:
            slot = _slot_for(None)
        slot.release()
    except ValueError:
        pass


def _download(url: str, destination: Path, log, control=None, *, timeout: float = 45.0,
              deadline: float | None = None) -> int:
    """Stream one HTTPS payload with cooperative cancellation.

    The socket timeout only bounds one unresponsive read; as long as bytes keep
    arriving the transfer runs for as long as it needs. Chunked reads keep the
    control flag live, so cancelling the job still stops it promptly.
    """
    started = time.monotonic()
    request = urllib.request.Request(url, headers={'User-Agent': 'operonsi-environment/1'})
    written = 0
    with urllib.request.urlopen(request, timeout=timeout) as source, destination.open('wb') as output:
        while True:
            if control is not None:
                control.check()
            if deadline is not None and time.monotonic() - started > deadline:
                raise RuntimeError(f'download exceeded {deadline:.0f}s: {url}')
            chunk = source.read(1 << 20)
            if not chunk:
                break
            output.write(chunk)
            written += len(chunk)
    return written


def _conda_channels(environment) -> list[str]:
    """Conda builds of the CLI tools (hmmer, samtools, viennarna, minimap2…) live on bioconda.

    bioconda can only add resolution candidates, and strict channel priority keeps
    conda-forge ahead of it, so it is enabled whenever the environment installs any
    conda package at all instead of guessing from the package names.
    """
    packages = environment.get('conda_packages', ()) if isinstance(environment, dict) else environment or ()
    channels = [CONDA_FORGE]
    if packages:
        channels.append(CONDA_BIOCONDA)
    return channels


def _conda_flags(environment) -> list[str]:
    """Channel flags for one environment's conda packages."""

    # Operators on restricted networks can point conda at a mirror without
    # editing the library manifest: OPERONSI_CONDA_CHANNELS=https://mirror/conda-forge
    override = os.environ.get('OPERONSI_CONDA_CHANNELS')
    if override:
        channels = [item.strip() for item in override.split(',') if item.strip()]
    else:
        channels = _conda_channels(environment)
    flags: list[str] = []
    for channel in channels:
        flags.extend(['-c', channel])
    flags.append('--override-channels')
    return flags


def _micromamba(directory: Path, log, control=None) -> Path:
    override = os.environ.get('OPERONSI_MAMBA')
    if override and Path(override).is_file():
        return Path(override)
    system, machine = platform.system(), platform.machine().lower()
    target_name = {('Windows', 'amd64'): 'win-64', ('Windows', 'x86_64'): 'win-64',
                   ('Linux', 'x86_64'): 'linux-64', ('Linux', 'aarch64'): 'linux-aarch64'}.get((system, machine))
    if target_name is None:
        raise ValueError('automatic environment creation is unavailable on this platform; set OPERONSI_MAMBA')
    executable = directory / ('micromamba.exe' if system == 'Windows' else 'micromamba')
    if _mamba_usable(executable):
        return executable
    directory.mkdir(parents=True, exist_ok=True)
    # Serialise the download: replacing a running micromamba.exe fails on Windows.
    with _MAMBA_LOCK:
        if _mamba_usable(executable):
            return executable
        _emit(log, f'downloading micromamba ({target_name})')
        with tempfile.TemporaryDirectory(dir=directory) as temporary:
            archive = Path(temporary) / 'micromamba.tar.bz2'
            _download(f'https://micro.mamba.pm/api/micromamba/{target_name}/latest', archive, log, control)
            if archive.stat().st_size < MAMBA_MIN_BYTES:
                raise RuntimeError('micromamba download was incomplete')
            with tarfile.open(archive) as bundle:
                member = bundle.getmember('Library/bin/micromamba.exe' if system == 'Windows' else 'bin/micromamba')
                if not member.isfile():
                    raise ValueError('invalid micromamba archive')
                staged = Path(temporary) / executable.name
                with bundle.extractfile(member) as source, staged.open('wb') as output:
                    shutil.copyfileobj(source, output)
                staged.chmod(0o755)
                for attempt in range(6):
                    try:
                        staged.replace(executable)
                        break
                    except OSError as error:
                        if _mamba_usable(executable):
                            _emit(log, f'reusing the existing micromamba at {executable}')
                            break
                        if attempt == 5:
                            raise RuntimeError(
                                f'could not install micromamba at {executable}: {error}') from error
                        time.sleep(0.5 * (attempt + 1))
    return executable


def _python(directory: Path) -> Path:
    for layout in ('Scripts/python.exe', 'bin/python', 'python.exe'):
        candidate = directory / layout
        if candidate.is_file():
            return candidate
    raise RuntimeError('environment creation produced no interpreter')


def _mamba_env(directory: Path) -> dict:
    env = dict(os.environ)
    env['MAMBA_ROOT_PREFIX'] = str(directory / 'mamba')
    env['CONDA_PKGS_DIRS'] = str(directory / 'packages')
    env.setdefault('HOME', str(directory / 'home'))
    env.setdefault('USERPROFILE', str(directory / 'home'))
    # micromamba/libmamba negotiate the conda channels on their own and do not
    # honour NO_PROXY the way pip does.  A desktop proxy left in the launcher
    # environment made every solve fail with "Could not connect to server ...
    # over proxy 127.0.0.1" even though conda.anaconda.org was reachable
    # directly.  Keep the package-facing children off the desktop proxy unless
    # the site opts in through OPERONSI_ENV_PROXY.
    explicit = (env.get('OPERONSI_ENV_PROXY') or '').strip()
    for name in ('HTTP_PROXY', 'HTTPS_PROXY', 'ALL_PROXY',
                 'http_proxy', 'https_proxy', 'all_proxy'):
        env.pop(name, None)
        if explicit:
            env[name] = explicit
    return env


def _rewrite_shebangs(root: Path, stale: Path | None = None) -> int:
    """Point entry-point scripts at the promoted tree instead of the staging copy."""

    replacement = str(root).replace('\\', '/')
    needle = str(stale).replace('\\', '/') if stale is not None else ''
    if needle and needle == replacement:
        return 0
    changed = 0
    for folder in ('Scripts', 'bin'):
        directory = root / folder
        if not directory.is_dir():
            continue
        for script in directory.rglob('*'):
            if not script.is_file():
                continue
            try:
                with script.open('rb') as handle:
                    head = handle.readline(512)
            except OSError:
                continue
            if not head.startswith(b'#!'):
                continue
            first, separator, rest = b'', b'', b''
            try:
                data = script.read_bytes()
                first, separator, rest = data.partition(b'\n')
            except OSError:
                continue
            original = first.decode('utf-8', 'replace')
            if needle:
                if needle not in original:
                    continue
                updated = original.replace(needle, replacement)
            else:
                marker = '.staging-'
                index = original.find(marker)
                if index < 0:
                    continue
                tail = original.find('/', index)
                if tail < 0:
                    continue
                if not original.startswith('#!'):
                    continue
                updated = original[:2] + replacement + original[tail:]
            if updated == original:
                continue
            try:
                script.write_bytes(updated.encode('utf-8') + separator + rest)
                changed += 1
            except OSError:
                continue
    return changed


STAGING_MARKER = re.compile(r'\.staging-[^/\s:;\'"()]+')


def _relocate(root: Path, stale: Path | None = None) -> int:
    """Replace a staging prefix that a promoted tree still mentions.

    Conda packages bake their build prefix into generated wrappers, ``.pc``
    files, Perl module loaders and configuration files, not only into shebangs.
    Renaming the staging directory leaves those references dangling, so an
    environment can read as ready and still fail the moment a helper runs.
    """

    replacement = str(root).replace('\\', '/')
    literal = str(stale).replace('\\', '/') if stale is not None else None
    if literal is not None and literal == replacement:
        return 0
    changed = 0
    for entry in root.rglob('*'):
        try:
            if entry.is_symlink():
                text = os.readlink(entry).replace('\\', '/')
                if literal is not None and literal in text:
                    entry.unlink()
                    entry.symlink_to(text.replace(literal, replacement))
                    changed += 1
                continue
            if not entry.is_file() or entry.suffix in {'.pyc', '.so', '.dylib', '.a'}:
                continue
            if entry.stat().st_size > TEXT_LIMIT:
                continue
            data = entry.read_bytes()
            if b'\x00' in data[:8192]:
                continue
            if literal is not None:
                current = literal.encode('utf-8')
                if current not in data:
                    continue
                updated = data.replace(current, replacement.encode('utf-8'))
            else:
                original = data.decode('utf-8', 'surrogateescape')
                rewritten = STAGING_MARKER.sub(replacement, original)
                if rewritten == original:
                    continue
                updated = rewritten.encode('utf-8', 'surrogateescape')
            mode = entry.stat().st_mode
            entry.write_bytes(updated)
            os.chmod(entry, mode)
            changed += 1
        except OSError:
            continue
    return changed


def _site_package_roots(directory) -> list[Path]:
    """Every site-packages tree an environment prefix carries."""
    folder = Path(directory)
    found = []
    for pattern in ('lib/python*/site-packages', 'Lib/site-packages', 'lib/site-packages'):
        found.extend(path for path in folder.glob(pattern) if path.is_dir())
    return sorted(set(found))


def apply_patches(directory, entry, log=None) -> list:
    """Apply the declarative site-packages patches an environment declares.

    Some upstream tools import a module layout that a package no longer exposes
    (AlphaFold-2 expects ``simtk.openmm.app.internal`` from OpenMM 7, while
    OpenMM 8 ships a thin compatibility package).  Declaring the extra lines in
    the environment keeps the fix reproducible: a rebuilt environment applies it
    again instead of depending on a hand-edited file.
    """
    patches = (entry or {}).get('patches') or []
    applied = []
    roots = _site_package_roots(directory)
    for patch in patches:
        relative = str(patch.get('path') or '').strip()
        content = str(patch.get('content') or '')
        if not relative or not content:
            continue
        marker = str(patch.get('marker') or '').strip() or content.strip().splitlines()[0]
        mode = str(patch.get('mode') or 'append').strip().lower()
        for root in roots:
            target = root / relative
            try:
                current = target.read_text(encoding='utf-8', errors='replace') if target.is_file() else ''
            except OSError:
                current = ''
            if marker and marker in current:
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            if mode == 'write':
                updated = content
            else:
                updated = current + ('' if not current or current.endswith('\n') else '\n') + content
            target.write_text(updated, encoding='utf-8')
            applied.append(target.relative_to(directory).as_posix())
            if log is not None:
                log(f'patched {target.relative_to(directory).as_posix()}')
    return applied


def repair(name: str, root=None, source=None) -> dict:
    """Rewrite stale staging shebangs in an environment that is already installed."""

    directory = base(root) / name
    if not directory.is_dir():
        raise ValueError(f'environment {name!r} is not installed')
    changed = _rewrite_shebangs(directory)
    changed += _relocate(directory)
    try:
        entry = environments.describe(name, source)
    except Exception:  # noqa: BLE001 - repairing an undeclared environment is still useful
        entry = {}
    applied = apply_patches(directory, entry)
    return {'name': name, 'directory': str(directory), 'rewritten': changed, 'patches': applied}


def rebind_venv(location) -> int:
    """Point a ``--system-site-packages`` venv back at the running interpreter.

    These environments inherit everything from the interpreter that created them,
    which lives under the deployment directory.  Installing a new server build
    replaces that directory, so the recorded ``pyvenv.cfg`` home and the
    ``bin/python*`` links end up dangling: the environment still holds its own
    packages, but no interpreter can start, and the panel reported it as
    "not installed".  Rebinding rewrites the three paths and repairs the links.
    """
    root = Path(location)
    config = root / 'pyvenv.cfg'
    changed = 0
    if config.is_file():
        home = Path(sys.executable).parent
        lines = []
        for line in config.read_text(encoding='utf-8', errors='replace').splitlines():
            key = line.partition('=')[0].strip().lower()
            if key == 'home':
                lines.append(f'home = {home}')
            elif key == 'executable':
                lines.append(f'executable = {sys.executable}')
            elif key == 'command':
                lines.append(f'command = {sys.executable} -m venv --system-site-packages {root}')
            else:
                lines.append(line)
        updated = '\n'.join(lines) + '\n'
        if updated != config.read_text(encoding='utf-8', errors='replace'):
            config.write_text(updated, encoding='utf-8')
            changed += 1
    bin_dir = root / 'bin'
    if not bin_dir.is_dir():
        return changed
    for name in ('python3.11', 'python3.12', 'python3.13'):
        if (bin_dir / name).is_symlink() or (bin_dir / name).exists():
            link = bin_dir / name
            try:
                link.unlink()
            except OSError:
                pass
            link.symlink_to(sys.executable)
            changed += 1
            break
    for name in ('python', 'python3'):
        link = bin_dir / name
        if link.is_symlink() and os.readlink(link).endswith('python3.11'):
            continue
        if link.exists() and not link.is_symlink():
            continue
        try:
            if link.is_symlink():
                link.unlink()
        except OSError:
            continue
        link.symlink_to('python3.11')
        changed += 1
    return changed


def _rename_with_retry(source: Path, target: Path, attempts: int = 8,
                       wait: float = 0.5, cap: float = 8.0) -> None:
    """Rename a directory, waiting out the short lock an antivirus or probe holds.

    Windows answers ``WinError 5`` (access denied) while any handle is open on a
    file below the directory or a scanner is mid-scan.  A single attempt turned
    that transient condition into a reported environment failure; retrying for a
    few seconds resolves it and the caller still gets the error when it does not.
    """
    for attempt in range(attempts):
        try:
            source.rename(target)
            return
        except OSError:
            if attempt == attempts - 1:
                raise
            time.sleep(min(cap, wait * (1.6 ** attempt)))


def _sweep_previous(name: str, root=None) -> None:
    """Remove hidden trees earlier replacements left behind.

    Only called once the environment is committed again: while the target is
    missing a ``.previous-*`` tree is the only complete copy and must stay.
    """
    final = target(name, root)
    if not final.exists():
        return
    try:
        candidates = list(base(root).glob(f'.previous-{name}-*'))
    except OSError:
        return
    for candidate in candidates:
        if not candidate.is_dir():
            continue
        for _ in range(3):
            shutil.rmtree(candidate, ignore_errors=True)
            if not candidate.exists():
                break
            time.sleep(0.3)


def _commit(name: str, staging: Path, final: Path) -> None:
    """Swap a finished staging tree into place without losing the working copy.

    Windows refuses to rename a directory while any process keeps it as its
    working directory. Probes run from the system temporary directory, but a
    task may still hold the old environment. Retry briefly; if the swap still
    fails, restore the previous environment instead of leaving the name empty.
    """
    previous = None
    if final.exists():
        previous = final.with_name(f'.previous-{name}-{uuid.uuid4().hex[:8]}')
        try:
            _rename_with_retry(final, previous)
        except OSError as error:
            raise RuntimeError(
                f'could not commit environment {name}: its directory is still in use '
                f'by a running probe or task; stop the task and retry ({error})') from error
    try:
        for attempt in range(12):
            try:
                staging.rename(final)
                break
            except OSError:
                if attempt == 11:
                    raise
                time.sleep(0.25)
    except OSError as error:
        if previous is not None and not final.exists():
            _rename_with_retry(previous, final)
        raise RuntimeError(
            f'could not commit environment {name}: its directory is still in use '
            f'by a running probe or task; stop the task and retry ({error})') from error
    _rewrite_shebangs(final, staging)
    _relocate(final, staging)
    if previous is not None:
        for _ in range(3):
            shutil.rmtree(previous, ignore_errors=True)
            if not previous.exists():
                break
            time.sleep(0.5)


def _restore_previous(name: str, root=None) -> bool:
    """Restore the tree an interrupted commit left behind as ``.previous-*``.

    ``_commit`` renames the working tree to ``.previous-<name>-<token>`` and then
    renames the staged tree into place.  A crash between the two renames leaves
    no environment at the expected path while a complete tree sits in the hidden
    directory; the panel then reported the environment as ``failed`` with
    "0 of N declared dependencies installed" although everything was there.
    Reading the state repairs that, unless a preparation is still alive.
    """
    final = target(name, root)
    if final.exists():
        return False
    progress = read_progress(name, root)
    if str(progress.get('phase') or '') in _ACTIVE_PHASES and not progress_stale(progress):
        return False
    try:
        candidates = sorted(
            (path for path in base(root).glob(f'.previous-{name}-*') if path.is_dir()),
            key=lambda path: path.stat().st_mtime, reverse=True)
    except OSError:
        return False
    for candidate in candidates:
        try:
            candidate.rename(final)
        except OSError:
            continue
        return True
    return False


TEXT_LIMIT = 8 * 1024 * 1024


PIP_STARTUP_SECONDS = 3600.0
# No total cap: a large wheel over a slow link may need hours.  The stall
# watchdog still aborts a transfer that stops making progress.
PIP_TRANSFER_SECONDS = 0
# Downloads, pip installs and conda solves are bounded by progress, not by
# wall-clock time: a 100 GB payload over a 200 KB/s link is still progress.
TRANSFER_SECONDS = 0


def _pip_env(python: Path, extra: dict[str, str] | None = None) -> dict[str, str]:
    """Return the environment for one pip run.

    pip's progress bar writes carriage returns and only flushes when its buffer
    fills, so over a pipe a long resolve or download can look silent long enough
    to trip the launch grace even though work is progressing. Unbuffered output
    keeps the log alive so the grace only fires on a real stall.
    """
    env = _probe_environment(python)
    env['PYTHONUNBUFFERED'] = '1'
    # The progress bar repaints one line with carriage returns, so over a pipe
    # the whole download looks like one unfinished line: nothing reaches the
    # log until it ends. Plain lines are what a captured log wants.
    env['PIP_PROGRESS_BAR'] = 'off'
    env['PIP_DISABLE_PIP_VERSION_CHECK'] = '1'
    for name, value in (extra or {}).items():
        env[str(name)] = str(value)
    return env


def _pip_prefix(staging: Path) -> list[str]:
    """Return the pip ``--prefix`` flags for one staging environment.

    pip appends relative segments such as ``../../Scripts/<name>`` to the
    prefix; Windows rejects that join with Errno 22 when the prefix carries the
    extended ``\\\\?\\`` form, so prefer the plain path unless the location is
    long enough to need the extended form.
    """
    if os.name != "nt":
        return []
    plain = str(staging)
    if len(plain) <= 200:
        return ["--prefix", plain]
    from .bytecode import filesystem_path
    return ["--prefix", filesystem_path(staging)]


def _create(entry: dict, staging: Path, log, root=None, progress=None, control=None):
    if entry.get('venv_shared'):
        _run([sys.executable, '-m', 'venv', '--system-site-packages', staging], log=log, timeout=900,
             progress=progress, control=control)
        return
    mamba = _micromamba(base(root), log, control)
    env = _mamba_env(base(root))
    if entry.get('clone_shared'):
        _run([mamba, '--no-rc', 'create', '-y', '-p', staging, '--clone', sys.prefix], log=log, env=env,
             timeout=TRANSFER_SECONDS, progress=progress, control=control, stall=SOLVE_STALL_SECONDS,
             startup=CONDA_STARTUP_SECONDS, watch=[base(root), staging, _mamba_cache(root)])
    else:
        _run([mamba, '--no-rc', 'create', '-y', '-p', staging, *_conda_flags(entry),
              '--strict-channel-priority', 'python=' + str(entry.get('python', '3.11')), 'pip'],
             log=log, env=env, timeout=TRANSFER_SECONDS, progress=progress, control=control, stall=SOLVE_STALL_SECONDS,
             startup=CONDA_STARTUP_SECONDS, watch=[base(root), staging, _mamba_cache(root)])


def _attempt_best_effort(items, attempt, log):
    """Install each optional requirement on its own and report what failed.

    A single source-only binding (vina needs SWIG) used to fail the whole batch,
    which silently left the other optional imports, including the binary reader
    dependencies, uninstalled.
    """
    skipped = []
    for item in items or []:
        try:
            attempt(item)
        except Exception as exc:  # noqa: BLE001 - best effort by contract
            skipped.append(item)
            log(f'best-effort dependency {item} was skipped: {exc}')
    return skipped



_PEP440 = re.compile(
    r'^(?:\d+!)?\d+(?:\.\d+)*'
    r'(?:[-_\.]?(?:a|b|c|rc|alpha|beta|pre|preview)[-_\.]?\d*)?'
    r'(?:-\d+|[-_\.]?(?:post|rev|r)[-_\.]?\d*)?'
    r'(?:[-_\.]?dev[-_\.]?\d*)?'
    r'(?:\+[a-z0-9]+(?:[-_\.][a-z0-9]+)*)?$',
    re.IGNORECASE,
)


def _version_is_pep440(text: str) -> bool:
    """Report whether ``text`` is a version ``packaging`` accepts."""

    value = str(text or '').strip()
    return bool(value) and bool(_PEP440.match(value))


def _site_packages_directories(prefix: Path) -> list[Path]:
    base = Path(prefix)
    found = [path for path in sorted(base.glob('lib/python*/site-packages')) if path.is_dir()]
    windows = base / 'Lib' / 'site-packages'
    if windows.is_dir():
        found.append(windows)
    return found


def _conda_package_version(prefix: Path, project: str) -> str:
    """Read the version conda recorded for ``project``."""

    meta = Path(prefix) / 'conda-meta'
    if not meta.is_dir():
        return ''
    wanted = _normalise_package(project)
    for item in sorted(meta.glob('*.json')):
        try:
            payload = json.loads(item.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            continue
        if _normalise_package(str(payload.get('name') or '')) != wanted:
            continue
        version = str(payload.get('version') or '').strip()
        if _version_is_pep440(version):
            return version
    return ''


def repair_metadata_versions(prefix: Path, log=None) -> int:
    """Rewrite non-PEP 440 metadata versions a conda build left behind.

    A conda package may ship legacy ``*.egg-info`` metadata whose ``Version`` is
    a build tag such as ``aafe735-mod`` (the AutoDock Vina bindings do). pip reads
    it through ``pkg_resources`` and aborts every later ``pip install`` in that
    environment with ``InvalidVersion`` before installing anything. The recipe
    knows the real version, so rewrite the metadata instead of failing.
    """

    repaired = 0
    for site in _site_packages_directories(Path(prefix)):
        try:
            entries = sorted(site.iterdir())
        except OSError:
            continue
        for entry in entries:
            suffix = next((text for text in ('.dist-info', '.egg-info') if entry.name.endswith(text)), '')
            if not suffix or not entry.is_dir():
                continue
            info = entry / ('METADATA' if suffix == '.dist-info' else 'PKG-INFO')
            try:
                lines = info.read_text(encoding='utf-8', errors='replace').splitlines()
            except OSError:
                continue
            project = version = ''
            for line in lines:
                if line.startswith('Name:') and not project:
                    project = line.split(':', 1)[1].strip()
                elif line.startswith('Version:') and not version:
                    version = line.split(':', 1)[1].strip()
            if not project or not version or _version_is_pep440(version):
                continue
            replacement = _conda_package_version(Path(prefix), project)
            if not replacement:
                continue
            updated = [
                f'Version: {replacement}' if line.startswith('Version:') else line
                for line in lines
            ]
            try:
                info.write_text('\n'.join(updated) + '\n', encoding='utf-8')
            except OSError:
                continue
            directory = f"{project.replace('-', '_').replace('.', '_')}-{replacement}{suffix}"
            target = site / directory
            try:
                if not target.exists():
                    entry.rename(target)
            except OSError:
                pass
            repaired += 1
            if log is not None:
                log(f'rewrote metadata version {version!r} as {replacement!r} for {project}')
    return repaired


CUDA_INDEX_BASE = 'https://download.pytorch.org/whl'


def _cuda_tag_for(version: str) -> str | None:
    """CUDA wheel tag (``cu121`` …) matching a torch release, when known."""
    matched = re.match(r'(\d+)\.(\d+)', str(version).strip())
    if not matched:
        return None
    table = {(2, 3): 'cu121', (2, 4): 'cu124', (2, 5): 'cu124', (2, 6): 'cu124',
             (2, 7): 'cu126', (2, 8): 'cu128', (2, 9): 'cu128'}
    return table.get((int(matched[1]), int(matched[2])))


def _cuda_index_for(version: str) -> str | None:
    """Official CUDA wheel index matching a torch release, when it is known."""
    tag = _cuda_tag_for(version)
    return f'{CUDA_INDEX_BASE}/{tag}' if tag else None


def _serves_cuda(url: str) -> bool:
    """True when an index publishes CUDA builds of torch."""
    text = str(url or '').rstrip('/').lower()
    return bool(re.search(r'/(?:whl|pytorch-wheels)/cu\d+', text)) or 'nvidia' in text


def _probe_cuda(url: str, timeout: float = PIP_PROBE_SECONDS) -> float | None:
    """Latency of the CUDA wheel directory for one tag, or ``None``."""
    request = urllib.request.Request(f"{url.rstrip('/')}/", method='HEAD')
    started = time.monotonic()
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            response.read(1)
    except Exception:
        return None
    return time.monotonic() - started


def _declared_cuda_index(tag: str, log=None) -> str | None:
    """Resolve ``OPERONSI_CUDA_INDEX`` to a CUDA wheel root that serves ``tag``.

    The value is an operator pin, so it may be the tagged directory itself or a
    root such as ``https://mirror/pytorch-wheels``; a root gains the tag here so
    pip never receives a URL that 404s.  A directory that does not serve CUDA
    wheels is ignored with a log line instead of breaking the install.
    """
    declared = (os.environ.get('OPERONSI_CUDA_INDEX') or '').strip().rstrip('/')
    if not declared:
        return None
    tail = declared.rsplit('/', 1)[-1]
    tagged = len(tail) > 2 and tail.startswith('cu') and tail[2:].isdigit()
    resolved = declared if tagged else f'{declared}/{tag}'
    if not _serves_cuda(resolved):
        if log is not None:
            log(f'OPERONSI_CUDA_INDEX={declared} does not serve CUDA wheels for {tag}; ignored')
        return None
    return resolved


def _cuda_index_order(version: str, log=None) -> list[str]:
    """CUDA wheel roots for one tag, fastest measured mirror first.

    The official PyTorch index is authoritative and always last-resort; every
    mirror in ``CUDA_INDEX_CATALOG`` is probed for the exact tag, so a host that
    reaches only one of them still installs a CUDA build instead of silently
    taking the CPU wheel from PyPI.  ``OPERONSI_CUDA_INDEX`` pins one root ahead
    of the measured order without removing the others.
    """
    tag = _cuda_tag_for(version)
    if tag is None:
        raise RuntimeError(f'no CUDA wheel index is known for torch {version or "(unpinned)"}')
    cached = _CUDA_ORDERS.get(tag)
    if cached is not None:
        return cached
    measured: list[tuple[float, str]] = []
    for name, base in CUDA_INDEX_CATALOG:
        url = f'{base}/{tag}'
        if url not in _CUDA_PROBES:
            _CUDA_PROBES[url] = _probe_cuda(url)
        latency = _CUDA_PROBES[url]
        if latency is not None:
            measured.append((latency, url))
    measured.sort(key=lambda item: item[0])
    ordered = [url for _, url in measured]
    official = f'{CUDA_INDEX_BASE}/{tag}'
    if official not in ordered:
        ordered.append(official)
    declared = _declared_cuda_index(tag, log)
    if declared:
        if declared in ordered:
            ordered.remove(declared)
        ordered.insert(0, declared)
        if log is not None:
            log(f'CUDA index pinned by OPERONSI_CUDA_INDEX: {declared}')
    _CUDA_ORDERS[tag] = ordered
    if log is not None:
        _emit(log, f'CUDA wheel indexes by measured latency: ' + ', '.join(ordered))
    return ordered



OFFICIAL_CPU_INDEX = 'https://download.pytorch.org/whl/cpu'


def _resolve_cpu_index(url: str) -> str:
    """Resolve a CPU torch wheel index from a mirror root or a full URL.

    ``OPERONSI_TORCH_CPU_INDEX`` accepts either a mirror root (``/cpu`` is
    appended) or a full ``.../whl/cpu`` URL.  A CUDA wheel index cannot serve
    the CPU build, so it is rejected instead of silently installing CUDA
    wheels into a CPU environment.
    """
    u = str(url or '').strip().rstrip('/')
    if not u:
        return ''
    if re.search(r'/cu\d+', u):
        raise ValueError(f'OPERONSI_TORCH_CPU_INDEX {url!r} is a CUDA index; a CUDA index cannot serve the CPU build')
    if u.endswith('/cpu') or u.endswith('/whl'):
        return u if u.endswith('/cpu') else u + '/cpu'
    if '/whl/' in u:
        return u
    return u + '/cpu'


def _cpu_index_order(log=None) -> list[str]:
    """CPU torch wheel indexes: an explicit pin, otherwise the official index.

    ``OPERONSI_TORCH_CPU_INDEX`` pins one source.  There is deliberately no
    automatic mirror fallback: an unpinned install must come from the official
    index, and a pinned install must fail rather than silently switch sources.
    """
    declared = _resolve_cpu_index(os.environ.get('OPERONSI_TORCH_CPU_INDEX') or '')
    if declared:
        if log is not None:
            log(f'OPERONSI_TORCH_CPU_INDEX is pinned to {declared}')
        return [declared]
    return [OFFICIAL_CPU_INDEX]


def _assert_flat_wheel_directory(url: str) -> None:
    """Reject a pinned source that is not a flat wheel directory.

    ``--find-links`` only follows links on the page it is given; a PEP 503
    project page (``.../torch/``) lists project links, not wheels, and would
    fail later as an unexplained "no matching distribution".
    """
    request = urllib.request.Request(url + '/', headers={'User-Agent': 'operonsi-installer'})
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            body = response.read(4 * 1024 * 1024).decode('utf-8', 'replace')
    except Exception as exc:  # noqa: BLE001 - report a pin that cannot be read
        raise RuntimeError(f'pinned torch source {url} could not be read: {exc}') from exc
    if not re.search(r'href\s*=\s*["\'][^"\']+\.whl["\']', body, re.IGNORECASE):
        raise RuntimeError(
            f'pinned torch source {url} is not a flat wheel directory: '
            'OPERONSI_TORCH_CPU_INDEX must point at a directory that lists *.whl files '
            'directly (not a PEP 503 project page)')


def _installed_requires(python: str, distribution: str) -> list[str]:
    """Return the requirements recorded by one installed distribution.

    Extras are dropped: an environment asks for the base wheel, not for the
    optional groups a pinned directory cannot satisfy.
    """
    code = (
        "import re, sys\n"
        "from importlib.metadata import requires\n"
        "for line in requires(sys.argv[1]) or []:\n"
        "    parts = line.split(';', 1)\n"
        "    if len(parts) > 1 and re.search(r'\\bextra\\s*==', parts[1]):\n"
        "        continue\n"
        "    name = re.split(r'[\\s<>=!~;\\[]', line.strip(), maxsplit=1)[0].lower()\n"
        "    if name == sys.argv[1].lower():\n"
        "        continue\n"
        "    print(line)\n"
    )
    result = subprocess.run(
        [python, '-X', 'utf8', '-c', code, distribution],
        capture_output=True, text=True, errors='replace', timeout=120)
    if result.returncode != 0:
        raise RuntimeError(
            f'could not read {distribution} requirements: {result.stderr.strip()[-300:]}')
    return [line.strip() for line in result.stdout.splitlines() if line.strip()]


def _install_wheel_dependencies(python: str, install: list, target: str, log,
                                *, progress=None, control=None) -> None:
    """Resolve a dependency-free wheel's requirements from the default index."""
    distribution = target.split('==', 1)[0].strip()
    requirements = _installed_requires(python, distribution)
    if not requirements:
        return
    if log is not None:
        log(f'{distribution} wheel installed without dependencies; '
            f'resolving {len(requirements)} requirement(s) from the default index')
    handle = tempfile.NamedTemporaryFile(
        'w', suffix='.txt', delete=False, encoding='utf-8', newline='\n')
    try:
        with handle:
            handle.write('\n'.join(requirements) + '\n')
        _run([*install, *PIP_TRANSFER, '-r', handle.name],
             log=log, timeout=TRANSFER_SECONDS, env=_pip_env(python),
             startup=PIP_STARTUP_SECONDS, progress=progress, control=control)
    finally:
        Path(handle.name).unlink(missing_ok=True)


def _install_cpu_torch(entry: dict, install: list, python: str, log, *, progress=None, control=None) -> None:
    """Install the CPU torch build from the pinned or the official index.

    ``OPERONSI_TORCH_CPU_INDEX`` pins the source: a pinned source that fails is
    an error, never a silent fallback to a different mirror.
    """
    version = str(entry.get('torch_version') or '').strip()
    target = f'torch=={version}' if version else 'torch'
    order = _cpu_index_order(log)
    pinned = bool((os.environ.get('OPERONSI_TORCH_CPU_INDEX') or '').strip())
    if pinned:
        _assert_flat_wheel_directory(order[0])
    last_error = None
    for index_url in order:
        if pinned:
            # A pinned mirror is a flat directory (``.../pytorch-wheels/cpu``),
            # not a PEP 503 project page, so ``--index-url`` cannot serve it:
            # ``--no-index --find-links`` keeps the wheel source single and
            # never falls back to a different mirror.  The directory carries
            # torch wheels only, so the wheel is installed without dependencies
            # and its recorded requirements are resolved afterwards from the
            # default index (pip would otherwise reject torch's own deps under
            # ``--no-index`` and backtrack through every wheel).
            args = [*install, *PIP_TRANSFER, target, '--no-index',
                    '--find-links', index_url, '--no-deps']
        else:
            args = [*install, *PIP_TRANSFER, target, '--index-url', index_url]
        try:
            _run(args,
                 log=log, timeout=TRANSFER_SECONDS, env=_pip_env(python),
                 startup=PIP_STARTUP_SECONDS, progress=progress, control=control)
        except Exception as exc:  # noqa: BLE001 - a pinned source must fail loudly
            last_error = exc
            if log is not None:
                log(f'CPU torch index {index_url} failed: {exc}')
            continue
        if pinned:
            try:
                _install_wheel_dependencies(python, install, target, log,
                                            progress=progress, control=control)
            except Exception as exc:  # noqa: BLE001 - a dependency failure is not a pin failure
                raise RuntimeError(
                    f'{target} was installed from {index_url}, but its dependencies '
                    f'could not be resolved from the default pip index: {exc}') from exc
        last_error = None
        break
    if last_error is not None:
        if pinned:
            raise RuntimeError(
                f'OPERONSI_TORCH_CPU_INDEX {order[0]} failed: {last_error} '
                '(unset it to use the default index)') from last_error
        raise last_error


def _install_torch(entry: dict, command: list, env: dict, log, *, progress=None, control=None) -> None:
    """Install torch from a CUDA wheel index when the environment asks for CUDA.

    A GPU environment must not end up with the CPU build that a PyPI mirror
    happens to serve, so a declared mirror that does not carry CUDA wheels is
    skipped instead of attempted, and the fallback is the official CUDA index
    rather than the interpreter default.  CPU environments keep the older
    behaviour: declared index first, then one retry on the public index.
    """
    version = str(entry.get('torch_version') or '').strip()
    target = f'torch=={version}' if version else 'torch'
    index = str(entry.get('torch_index_url') or '').strip()
    cuda = bool(entry.get('torch_cuda'))
    attempts: list[list[str]] = []
    if cuda:
        if index and _serves_cuda(index):
            attempts.append(['--index-url', index])
        elif index and log is not None:
            log(f'torch index {index} does not carry CUDA builds; probing CUDA wheel mirrors')
        declared = (os.environ.get('OPERONSI_CUDA_INDEX') or '').strip()
        if declared and log is not None:
            log(f'OPERONSI_CUDA_INDEX is pinned to {declared}')
        for url in _cuda_index_order(version, log):
            if all(url not in item for item in attempts):
                attempts.append(['--index-url', url])
        if not attempts:
            raise RuntimeError(f'no CUDA wheel index is known for torch {version or "(unpinned)"}')
    else:
        if index:
            attempts.append(['--index-url', index])
        for url in _index_order(log):
            if index and index.rstrip('/') == url:
                continue
            attempts.append(['--index-url', url])
        if not attempts:
            attempts.append([])
    failure = None
    for position, extra in enumerate(attempts):
        try:
            _run([*command, *PIP_TRANSFER, *extra, target], log=log, timeout=TRANSFER_SECONDS,
                 env=env, startup=PIP_STARTUP_SECONDS, progress=progress, control=control)
            return
        except Exception as error:  # noqa: BLE001 - the second attempt reports its own failure
            failure = error
            if position + 1 == len(attempts):
                break
            if log is not None:
                log(f'torch install through {index or "the default index"} failed: {error}')
    if failure is not None:
        if cuda:
            raise RuntimeError(
                f'CUDA build of torch {version or "(unpinned)"} could not be installed: '
                f'{failure}') from failure
        raise failure


def _conda_spec_name(spec: str) -> str:
    """Package name of a conda spec such as ``fpocket>=3.1`` or ``bwa=0.7.18``."""
    return re.split(r"[<>=!\s]", str(spec).strip(), maxsplit=1)[0].lower()


def _unavailable_conda(message: str, packages) -> list[str]:
    """Declared packages this platform has no conda build for.

    Cross-platform manifests declare tools that only exist for linux-64 (for
    example fpocket).  libmamba reports each one as ``<name> ... does not exist
    (perhaps a typo or a missing channel)``; skipping just those packages keeps
    the rest of the environment usable on Windows instead of failing the whole
    preparation.
    """
    text = str(message)
    reported = set()
    marker = "找不到这些 conda 包："
    if marker in text:
        listed = text.split(marker, 1)[1].split("。", 1)[0]
        for name in listed.replace("，", "、").split("、"):
            if name.strip():
                reported.add(_conda_spec_name(name))
    if "does not exist" not in text and not reported:
        return []
    for line in text.splitlines():
        if "does not exist" not in line:
            continue
        tail = line.split("\u2500")[-1].strip()
        if not tail:
            continue
        reported.add(_conda_spec_name(tail.split()[0]))
    known = {_conda_spec_name(spec): spec for spec in packages}
    return [known[name] for name in known if name in reported]


def _install_conda_packages(entry, staging, log, root, progress, control, mamba):
    """Install the environment's conda packages, dropping platform-only ones."""
    remaining = list(entry.get("conda_packages") or [])
    skipped: list[str] = []
    for _attempt in range(4):
        if not remaining:
            break
        try:
            _run([mamba, '--no-rc', 'install', '-y', '-p', staging, *_conda_flags(entry),
                  '--strict-channel-priority', *remaining], log=log, env=_mamba_env(base(root)),
                 timeout=TRANSFER_SECONDS, progress=progress, control=control, stall=SOLVE_STALL_SECONDS,
                 startup=CONDA_STARTUP_SECONDS, watch=[base(root), staging, _mamba_cache(root)])
            remaining = []
            break
        except RuntimeError as error:
            unavailable = _unavailable_conda(error, remaining)
            if not unavailable:
                raise
            skipped.extend(unavailable)
            remaining = [spec for spec in remaining if spec not in unavailable]
            _emit(log, 'conda packages have no build for this platform: ' + ', '.join(unavailable))
    if skipped:
        try:
            (Path(staging) / '.operonsi-conda-skipped.json').write_text(
                json.dumps(sorted(skipped), indent=1), encoding='utf-8')
        except OSError:
            pass
    return skipped


def _pip_install_plan(entry: dict, wheels: list[str]):
    """Return the pip groups in installation order.

    Pinned wheels and requirements are installed before the unpinned
    ``pip_pypi`` extras.  An extra such as ``fair-esm`` depends on numpy
    without a version bound, so installing it first lets pip resolve the
    newest numpy from the mirror and build it from source whenever the host
    compiler predates the meson build requirement (observed: NumPy 2.x needs
    GCC >= 9.3 while the CentOS 7 server ships 4.8.5).  With the pinned
    ``numpy==1.26.4`` already installed the extra resolves against it and pip
    keeps the wheel.
    """
    return [
        ('requirements', list(entry.get('requirements') or []), (*PIP_TRANSFER, '--prefer-binary')),
        ('wheels', list(wheels), (*PIP_TRANSFER, '--prefer-binary')),
        ('pip_pypi', list(entry.get('pip_pypi') or []), (*PIP_TRANSFER, '--prefer-binary')),
    ]


def _install(entry: dict, staging: Path, log, root=None, progress=None, control=None):
    # A CUDA torch wheel plus its extracted copy is around 7 GB; refusing up
    # front beats a half-written environment and an errno 28 the user cannot
    # interpret.
    needed = 9 * 1024 ** 3 if entry.get('torch_cuda') else 4 * 1024 ** 3
    _ensure_free_space(staging, needed, label=f"environment '{entry.get('name') or entry.get('id') or 'unknown'}'")
    python = _python(staging)
    # Use the extended prefix only for pip filesystem writes. Keep the actual
    # interpreter and DLL lookup paths native (the retained 5.1.9 loader fix).
    prefix = _pip_prefix(staging)
    install = [python, '-X', 'utf8', '-m', 'pip', 'install', *prefix]
    # Base build tooling must exist before any source build or `--no-build-isolation` install.
    # `pkg_resources` ships with setuptools below 81; some packages (pdbfixer) still import it.
    _pip_run(install, ['setuptools>=68,<81', 'wheel'], flags=(*PIP_TRANSFER, '--no-input'),
             log=log, timeout=900, env=_pip_env(python), startup=PIP_STARTUP_SECONDS,
             progress=progress, control=control, stall=BUILD_STALL_SECONDS)
    conda_packages = entry.get('conda_packages') or []
    if conda_packages:
        mamba = _micromamba(base(root), log, control)
        _install_conda_packages(entry, staging, log, root, progress, control, mamba)
        repair_metadata_versions(staging, log)
    if entry.get('torch_cpu'):
        _install_cpu_torch(entry, install, python, log, progress=progress, control=control)
    if entry.get('torch_cuda'):
        _install_torch(entry, install, _pip_env(python), log, progress=progress, control=control)
    for kind, specs, flags in _pip_install_plan(entry, _wheel_requirements(entry.get('pip_wheels') or [], log)):
        if not specs:
            continue
        _pip_run(install, specs, flags=flags, log=log,
                 timeout=TRANSFER_SECONDS if kind == 'requirements' else PIP_TRANSFER_SECONDS,
                 progress=progress, control=control, stall=BUILD_STALL_SECONDS,
                 env=_pip_env(python), startup=PIP_STARTUP_SECONDS,
                 watch=[base(root), staging])
    best_effort = entry.get('best_effort') or []
    if best_effort:
        # Declared, attempted, and reported, but never fatal: these are the
        # modules that need a compiler the host may not have.
        _attempt_best_effort(
            best_effort,
            lambda requirement: _pip_run(
                install, [requirement], flags=(*PIP_TRANSFER, '--prefer-binary'),
                log=log, timeout=TRANSFER_SECONDS, progress=progress, control=control,
                stall=BUILD_STALL_SECONDS, env=_pip_env(python), startup=PIP_STARTUP_SECONDS),
            log)
    no_deps = entry.get('no_deps') or []
    if no_deps:
        _pip_run(install, no_deps, flags=(*PIP_TRANSFER, '--no-deps'), log=log,
                 timeout=TRANSFER_SECONDS, progress=progress, control=control, stall=BUILD_STALL_SECONDS,
                 env=_pip_env(python), startup=PIP_STARTUP_SECONDS)
    no_build = entry.get('no_build_isolation') or []
    if no_build:
        # A source build that runs inside the environment must not resolve its own
        # build dependencies: pip would fetch numpy 2 headers while the environment
        # pins numpy 1.x, and a package such as scikit-learn would then be rebuilt
        # from source for no reason.  The environment declares every runtime
        # dependency next to the entry, so `--no-deps` keeps the tree untouched.
        # A declaration may carry build flags the host compiler needs: the
        # system gcc of an older server still defaults to C89, and a Cython
        # extension generated for C99 then fails to compile.
        _run([*install, *PIP_TRANSFER, '--no-build-isolation', '--no-deps', *no_build], log=log,
             timeout=TRANSFER_SECONDS, progress=progress, control=control, stall=BUILD_STALL_SECONDS,
             env=_pip_env(python, entry.get('build_env')), startup=PIP_STARTUP_SECONDS)


# Package hosts the environment installers talk to directly.  A desktop proxy is
# configured for the update and library channels (GitHub), and applies to every
# child process, so pip and conda inherited it and a proxy that blocks
# download.pytorch.org answered ``Tunnel connection failed: 403 Forbidden`` for
# every CUDA wheel.  Package managers reach these hosts on their own.
_PACKAGE_HOSTS = (
    'pypi.org', 'files.pythonhosted.org', 'download.pytorch.org',
    'download-r2.pytorch.org', 'storage.googleapis.com', 'mirrors.aliyun.com',
    'pypi.tuna.tsinghua.edu.cn', 'mirrors.cloud.tencent.com',
    'mirrors.huaweicloud.com', 'repo.anaconda.com', 'conda.anaconda.org',
    'anaconda.org', 'conda-forge.org',
)
# The CUDA wheel index redirects to download-r2.pytorch.org and the mirrors
# hand out their own CDN host names, so whole suffixes are bypassed as well.
_PACKAGE_SUFFIXES = (
    'pytorch.org', 'pythonhosted.org', 'googleapis.com', 'aliyun.com',
    'tuna.tsinghua.edu.cn', 'tencent.com', 'huaweicloud.com', 'anaconda.org',
    'conda-forge.org', 'pyg.org',
)


def _package_no_proxy(env: dict[str, str]) -> None:
    """Keep the desktop proxy out of package downloads for this interpreter.

    ``OPERONSI_ENV_PROXY`` opts an installation back in (an offline site whose
    only route to the internet is the desktop proxy); otherwise the package
    hosts bypass it.
    """
    explicit = (env.get('OPERONSI_ENV_PROXY') or os.environ.get('OPERONSI_ENV_PROXY') or '').strip()
    if explicit:
        for name in ('HTTP_PROXY', 'HTTPS_PROXY', 'ALL_PROXY',
                     'http_proxy', 'https_proxy', 'all_proxy'):
            env[name] = explicit
        return
    proxies = ('HTTP_PROXY', 'HTTPS_PROXY', 'ALL_PROXY',
               'http_proxy', 'https_proxy', 'all_proxy')
    if not any(env.get(name) for name in proxies):
        return
    current = [item.strip() for item in
               (env.get('NO_PROXY') or env.get('no_proxy') or '').split(',') if item.strip()]
    extra = [*_PACKAGE_HOSTS, *(f'.{suffix}' for suffix in _PACKAGE_SUFFIXES)]
    merged = list(dict.fromkeys([*current, *extra]))
    value = ','.join(merged)
    env['NO_PROXY'] = value
    env['no_proxy'] = value


def _probe_environment(python: Path) -> dict[str, str]:
    """The environment one environment-own interpreter needs.

    The launcher may carry ``PYTHONHOME``/``PYTHONPATH``/``PYTHONSTARTUP`` for the
    application runtime.  Inheriting them makes the environment's interpreter load
    the runtime's modules (and therefore the runtime's compiled wheels), so a
    conda environment reported ``WinError 126`` while loading a torch build that
    was never installed into it.  Only OS/DLL settings travel; module resolution
    belongs to the target interpreter.  ``Scripts`` sits on PATH because the pip
    console entry points of a conda environment link their DLLs from there.
    """
    env = os.environ.copy()
    for name in ('PYTHONHOME', 'PYTHONPATH', 'PYTHONSTARTUP', 'PYTHONUSERBASE'):
        env.pop(name, None)
    env['PYTHONNOUSERSITE'] = '1'
    base = python.parent.parent if python.parent.name.lower() in {'scripts', 'bin'} else python.parent
    folders = [python.parent, base, base / 'Scripts', base / 'Library' / 'bin', base / 'bin']
    env['PATH'] = os.pathsep.join(
        [*(str(item) for item in folders if item.is_dir()), env.get('PATH', '')])
    _package_no_proxy(env)
    return env


def _probe(python: Path, entry: dict, log, progress=None, control=None):
    python = environments._native_path(python)
    modules = entry.get('imports') or []
    if not modules:
        return ''
    script = ';'.join('import ' + module for module in modules)
    # The probe prints nothing on success, so a slow import chain (jax alone can
    # take minutes on a shared filesystem) looked like a stalled command and was
    # killed by the startup grace.  Announce every module first so the reader
    # keeps seeing output and the log names the slow import.
    narrated = ';'.join(
        ['import sys'] + [part for module in modules
                          for part in ('sys.stdout.write("import %s\\n");sys.stdout.flush()' % module,
                                       'import ' + module)])
    _run([python, '-X', 'utf8', '-c', narrated], log=log, env=_probe_environment(python),
         timeout=600, startup=600, progress=progress, control=control, stall=STALL_SECONDS)
    return script


def _force_remove(function, path, excinfo):
    """Retry a removal after making the entry writable (Windows keeps read-only flags)."""
    try:
        os.chmod(path, 0o700)
    except OSError:
        pass
    try:
        function(path)
    except OSError:
        pass


def _remove_tree(path, *, attempts=6, delay=0.3) -> bool:
    """Remove a staging tree even while a killed interpreter still holds handles."""
    path = Path(path)
    for attempt in range(attempts):
        if not path.exists():
            return True
        shutil.rmtree(path, onerror=_force_remove)
        if not path.exists():
            return True
        time.sleep(delay * (attempt + 1))
    shutil.rmtree(path, ignore_errors=True)
    return not path.exists()


_DEPENDENCY_TTL = 20.0
_dependency_cache: dict[str, tuple[float, dict, set, set]] = {}


def _normalise_package(name: str) -> str:
    return str(name).strip().lower().replace('_', '-').replace(' ', '-')


def _wheel_project(value: str) -> str:
    """Return the project of a wheel URL or path, or '' when this is not one."""
    head = str(value).strip()
    if not head.lower().endswith('.whl'):
        return ''
    base = head.replace('\\', '/').rsplit('/', 1)[-1]
    return base.split('-', 1)[0]


def _requirement_name(value: str) -> str:
    head = str(value).split(';')[0].strip()
    project = _wheel_project(head)
    if project:
        return _normalise_package(project)
    for marker in ('[', '=', '<', '>', '!', '~', ' '):
        head = head.split(marker)[0]
    return _normalise_package(head)


def metadata_name(filename: str) -> tuple[str, str]:
    """Split a ``.dist-info``/``.egg-info`` directory name into project and version.

    pip replaces runs of ``-``, ``.`` and ``_`` in the project name with ``_``
    before it names the ``.dist-info`` directory, so there the first hyphen
    separates project from version (``torch_geometric-2.4.0.dist-info``).
    Legacy ``.egg-info`` directories keep their hyphens, so the version starts
    at the first segment that begins with a digit.
    """
    for suffix in ('.dist-info', '.egg-info'):
        if not filename.endswith(suffix):
            continue
        stem = filename[:-len(suffix)]
        if suffix == '.dist-info':
            project, _, version = stem.partition('-')
            return project, version
        project, _, version = stem.rpartition('-')
        while project and not version[:1].isdigit():
            project, _, version = project.rpartition('-')
        return (project, version) if project else (stem, '')
    return '', ''


def _site_packages(location: str):
    base = Path(location)
    candidates = [base / 'Lib' / 'site-packages']
    candidates.extend(sorted(base.glob('lib/python*/site-packages')))
    for candidate in candidates:
        if candidate.is_dir():
            return candidate
    return None


def _inherited_site_packages(location: str):
    """Return the base interpreter's site-packages for a ``--system-site-packages`` venv.

    A venv created with system site packages only stores the packages installed
    into it; everything it inherits (``wheel``, ``setuptools``, ...) lives in the
    base interpreter.  Reporting those as missing made a finished environment look
    incomplete and kept it out of the ready set forever.
    """
    # A conda prefix reports its own packages through ``conda-meta``; only a venv
    # can inherit site-packages, and a leftover pyvenv.cfg must never widen the
    # scan of a conda environment to the application runtime.
    if (Path(location) / 'conda-meta').is_dir():
        return None
    try:
        text = (Path(location) / 'pyvenv.cfg').read_text(encoding='utf-8', errors='replace')
    except OSError:
        return None
    inherited = False
    home = ''
    for line in text.splitlines():
        key, _, value = line.partition('=')
        key = key.strip().lower()
        value = value.strip()
        if key == 'include-system-site-packages':
            inherited = value.lower() == 'true'
        elif key == 'home':
            home = value
    if not inherited or not home:
        return None
    # Windows venvs record the directory that holds python.exe (``...\\runtime\\python``),
    # while POSIX venvs record ``.../bin``.  Only deriving the parent directory
    # made every Windows ``--system-site-packages`` venv look empty, so a finished
    # environment could never leave "6 of 8 declared dependencies are installed".
    roots = [Path(home), Path(home).parent]
    candidates = []
    for root in roots:
        candidates.append(root / 'Lib' / 'site-packages')
        candidates.extend(sorted(root.glob('lib/python*/site-packages')))
    for candidate in candidates:
        if candidate.is_dir():
            return candidate
    return None


def _scan_site_packages(site, versions: dict, imports: set) -> None:
    if site is None:
        return
    try:
        entries = list(site.iterdir())
    except OSError:
        return
    for entry in entries:
        name = entry.name
        if name.endswith('.dist-info') or name.endswith('.egg-info'):
            project, version = metadata_name(name)
            if project:
                versions.setdefault(_normalise_package(project), version)
        imports.add(_normalise_package(name.split('.')[0].lower()))
        if name.endswith('.py'):
            imports.add(_normalise_package(name[:-3]))
        elif name.endswith('.pyc'):
            imports.add(_normalise_package(name[:-4]))


def installed_index(location: str):
    if not location:
        return {}, set(), set()
    stamp = time.monotonic()
    cached = _dependency_cache.get(location)
    if cached and stamp - cached[0] < _DEPENDENCY_TTL:
        return cached[1], cached[2], cached[3]
    versions: dict[str, str] = {}
    packages: set[str] = set()
    imports: set[str] = set()
    base = Path(location)
    _scan_site_packages(_site_packages(location), versions, imports)
    _scan_site_packages(_inherited_site_packages(location), versions, imports)
    meta = base / 'conda-meta'
    if meta.is_dir():
        for entry in meta.glob('*.json'):
            chunk = entry.stem.rsplit('-', 2)
            if len(chunk) >= 2:
                packages.add(_normalise_package(chunk[0]))
                versions.setdefault(_normalise_package(chunk[0]), chunk[1])
    _dependency_cache[location] = (stamp, versions, packages, imports)
    return versions, packages, imports


def dependency_rows(entry) -> list:
    """Flatten one environment declaration into the rows the UI reports.

    The same project can be declared twice (``wheel`` sits in both
    ``requirements`` and ``pip_wheels`` because the bootstrap wheel is also a
    runtime dependency).  Counting it twice inflated the total and repeated the
    name in "missing:", so installable declarations are de-duplicated by project
    name while ``imports`` and ``binaries`` stay separate checks.
    """
    rows = []
    entry = entry if isinstance(entry, dict) else {}
    declared: set[str] = set()
    for key, kind in (('requirements', 'requirements'), ('pip_wheels', 'wheel'),
                      ('pip_pypi', 'pypi'), ('conda_packages', 'conda')):
        for value in entry.get(key) or []:
            name = str(value)
            marker = _requirement_name(name)
            if marker and marker in declared:
                continue
            if marker:
                declared.add(marker)
            rows.append({'kind': kind, 'name': name})
    for value in entry.get('best_effort') or []:
        name = str(value)
        marker = _requirement_name(name)
        if marker and marker in declared:
            continue
        if marker:
            declared.add(marker)
        rows.append({'kind': 'best_effort', 'name': name, 'optional': True})
    seen_imports: set[str] = set()
    for value in entry.get('imports') or []:
        name = str(value)
        marker = _normalise_package(name.split('.')[0].lower())
        if marker in seen_imports:
            continue
        seen_imports.add(marker)
        rows.append({'kind': 'import', 'name': name})
    for value in entry.get('binaries') or []:
        rows.append({'kind': 'binary', 'name': str(value)})
    return rows


def dependency_installed(row: dict, location: str) -> bool:
    versions, packages, imports = installed_index(location)
    kind = str(row.get('kind') or '')
    name = str(row.get('name') or '')
    if kind in ('requirements', 'pypi', 'wheel'):
        return _requirement_name(name) in versions
    if kind == 'best_effort':
        marker = _requirement_name(name)
        return marker in versions or marker in imports
    if kind == 'conda':
        return _requirement_name(name) in packages or _requirement_name(name) in versions
    if kind == 'import':
        return _normalise_package(name.split('.')[0].lower()) in imports
    if kind == 'binary':
        if not location:
            return False
        base = Path(location)
        executable = name.split(' ')[0]
        for folder in ('Scripts', 'bin', ''):
            base_dir = (base / folder) if folder else base
            for suffix in ('', '.exe', '.cmd', '.bat'):
                if (base_dir / f'{executable}{suffix}').exists():
                    return True
        return False
    return False


def _skipped_conda(location: str) -> set:
    """Conda specs the installer recorded as having no build for this platform."""
    if not location:
        return set()
    try:
        data = json.loads((Path(location) / '.operonsi-conda-skipped.json').read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return set()
    return {str(item) for item in data if item} if isinstance(data, list) else set()


def dependency_status(entry, location: str):
    rows = dependency_rows(entry)
    skipped = _skipped_conda(location)
    flags = []
    for row in rows:
        flag = {**row, 'installed': bool(location) and dependency_installed(row, location)}
        if not flag['installed'] and row.get('kind') == 'conda' and str(row.get('name')) in skipped:
            # A package with no build for this platform was skipped on purpose at
            # install time; counting it as missing left the environment stuck on
            # "incomplete" even though everything declared for this platform works.
            flag['optional'] = True
            flag['skipped'] = 'no build for this platform'
        flags.append(flag)
    installed = sum(1 for flag in flags if flag['installed'])
    return installed, len(rows), flags


# The panel labels dependency rows with display kinds; the manifest buckets that
# actually carry installable requirements have their own names.  /api/v1 accepts
# both shapes, so resolve the display kinds before validating.
_KIND_ALIASES = {
    'wheel': 'pip_wheels',
    'pypi': 'pip_pypi',
    'conda': 'conda_packages',
}


def install_dependency(name: str, kind: str, requirement: str, root=None, log=None,
                       control=None, source=None) -> dict:
    """Install a single declared dependency, waiting for the installation slot."""
    control = control or _Control()
    _acquire_slot(control, root)
    try:
        return _install_dependency(name, kind, requirement, root, log, control, source)
    finally:
        _release_slot()


def _install_dependency(name: str, kind: str, requirement: str, root=None, log=None,
                        control=None, source=None) -> dict:
    """Install a single declared dependency into one environment."""
    control = control or _Control()
    entry = environments.describe(name, source)
    requirement = str(requirement or '').strip()
    if not requirement:
        raise ValueError('missing dependency name')
    declared = {
        'requirements': entry.get('requirements') or [],
        'pip_wheels': entry.get('pip_wheels') or [],
        'pip_pypi': entry.get('pip_pypi') or [],
        'conda_packages': entry.get('conda_packages') or [],
        'no_deps': entry.get('no_deps') or [],
        'no_build_isolation': entry.get('no_build_isolation') or [],
    }
    kind = _KIND_ALIASES.get(kind, kind)
    if kind not in declared:
        raise ValueError(f"dependency kind {kind!r} cannot be installed one by one")
    if requirement not in [str(item) for item in declared[kind]]:
        raise ValueError(f"dependency {requirement!r} is not declared by environment {name}")
    base(root).mkdir(parents=True, exist_ok=True)
    final = target(name, root)
    note = log or (lambda line: None)
    if not final.exists():
        require_space(root, 2 * 1024 ** 3, what=f'environment {name}')
        staging = base(root) / f'.staging-{name}-{uuid.uuid4().hex[:8]}'
        try:
            _create(entry, staging, note, root, control=control)
            _commit(name, staging, final)
            _sweep_previous(name)
        finally:
            if staging.exists():
                _remove_tree(staging, attempts=2)
    progress = {'name': name, 'phase': 'installing', 'detail': f'installing {requirement}',
                'bytes': 0, 'files': 0, 'started_at': _now(), 'updated_at': _now(),
                'expected_bytes': int(estimates.expected(name, entry, base(root)) or 0)}
    _write_progress(name, root, progress)
    control.check()
    if kind == 'conda_packages':
        mamba = _micromamba(base(root), note, control)
        _run([mamba, '--no-rc', 'install', '-y', '-p', str(final), *_conda_flags([requirement]),
              '--strict-channel-priority', requirement],
             log=note, env=_mamba_env(base(root)), timeout=TRANSFER_SECONDS, control=control,
             # A conda solve can stay silent for minutes while libmamba walks
             # the dependency graph; it writes no watched file in that time, so
             # the short transfer stall killed installs that were working.
             stall=SOLVE_STALL_SECONDS, startup=CONDA_STARTUP_SECONDS,
             watch=[base(root), final, _mamba_cache(root)])
    else:
        python = _python(final)
        prefix = _pip_prefix(final)
        flags = ['--no-deps'] if kind == 'no_deps' else []
        if kind == 'no_build_isolation':
            flags = ['--no-build-isolation']
        extra = ['--prefer-binary'] if kind == 'requirements' else []
        if kind == 'pip_wheels':
            extra = ['--prefer-binary']
        _pip_run([python, '-X', 'utf8', '-m', 'pip', 'install', *prefix], [requirement],
                 flags=(*PIP_TRANSFER, *(flags or []), *(extra or [])), log=note,
                 timeout=TRANSFER_SECONDS, progress=progress, control=control,
                 stall=BUILD_STALL_SECONDS, env=_pip_env(python), startup=PIP_STARTUP_SECONDS)
    progress['phase'] = 'complete'
    progress['detail'] = f'installed {requirement}'
    progress['updated_at'] = _now()
    progress['root'] = str(base(root))
    _write_progress(name, root, progress)
    return {'environment': name, 'kind': kind, 'requirement': requirement, 'status': 'installed'}


def prepare(name: str, root=None, source=None, log=None, control=None,
            force: bool = False) -> dict:
    """Create or refresh one declared environment; safe to call concurrently.

    A ready environment is left alone unless ``force`` is set: the retry route
    means "repair it", every other caller means "make sure it is installed".
    """
    control = control or _Control()
    manifest = environments.manifest_path(source)
    if not manifest.is_file():
        raise FileNotFoundError(
            f"Operator library does not declare isolated environments: {manifest}")
    entry = environments.describe(name, source)
    _validate(entry)
    if not force:
        # A ready environment already satisfies this call; rebuilding it would
        # drop the interpreter and start the whole install again.  Callers that
        # mean "repair it anyway" (the retry route) pass ``force``.
        current = state(name, root, source)
        if current.get('status') == 'ready':
            return {'name': name, 'status': 'ready', 'skipped': True,
                    'location': current.get('location')}
    if not platform_supported(entry):
        message = unsupported_reason(entry)
        base(root).mkdir(parents=True, exist_ok=True)
        path = _error_path(name, root)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({'message': message, 'at': _now()}, indent=2), encoding='utf-8')
        raise RuntimeError(message)
    if entry.get('torch_cuda') and not _gpu_available():
        entry = _cpu_entry(entry)
    base(root).mkdir(parents=True, exist_ok=True)
    require_space(root, estimates.expected(name, entry, base(root)),
                  what=f'environment {name}')
    from src.web.storage import FileLock
    lock = FileLock(base(root) / f'.{name}.lock', timeout=1)
    try:
        lock.__enter__()
    except TimeoutError:
        raise RuntimeError(f'environment {name} is already being prepared')
    for leftover in base(root).glob(f'.staging-{name}-*'):
        _remove_tree(leftover, attempts=1)
    staging = base(root) / f'.staging-{name}-{uuid.uuid4().hex[:8]}'
    now = lambda: time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())
    progress = {'name': name, 'phase': 'queued', 'detail': '', 'bytes': 0, 'files': 0,
                'started_at': now(), 'updated_at': now(),
                'expected_bytes': estimates.expected(name, entry, base(root))}
    _write_progress(name, root, progress)
    append_log(name, f'preparing isolated environment {name} at {base(root) / name}', root)
    stop = threading.Event()

    def note(line):
        progress['detail'] = str(line)[:400]
        progress['lines'] = progress.get('lines', 0) + 1
        append_log(name, str(line), root)
        if log is not None:
            log(line)

    def watch():
        while not stop.wait(2.0):
            try:
                size, files = _usage(staging, base(root) / 'packages')
            except OSError:
                continue
            progress['bytes'] = max(int(progress.get('bytes') or 0), int(size))
            progress.update({'files': max(int(progress.get('files') or 0), files),
                             'updated_at': _now()})
            _write_progress(name, root, progress)

    threading.Thread(target=watch, name=f'environment-progress-{name}', daemon=True).start()
    slot = False
    try:
        _acquire_slot(control, root)
        slot = True
        progress['phase'] = 'creating'
        _write_progress(name, root, progress)
        note(f'preparing isolated environment {name} at {target(name, root)}')
        control.check()
        _create(entry, staging, note, root, progress=progress, control=control)
        control.check()
        progress['phase'] = 'installing'
        _install(entry, staging, note, root, progress=progress, control=control)
        control.check()
        applied = apply_patches(staging, entry, note)
        control.check()
        progress['phase'] = 'probing'
        python = _python(staging)
        script = _probe(python, entry, note, progress=progress, control=control)
        control.check()
        progress['phase'] = 'committing'
        (staging / 'receipt.json').write_text(json.dumps({
            'schema': 1, 'name': name, 'python': str(entry.get('python', '3.11')),
            'spec_sha256': spec_sha256(entry), 'imports': script, 'patches': applied,
            'bootstrap': 'setuptools>=68,<81 wheel', 'installer': 'environment_install/2',
            'created_at': now(),
        }, indent=2), encoding='utf-8')
        environments.mark_environment(
            staging, spec_sha256=spec_sha256(entry))
        final = target(name, root)
        _commit(name, staging, final)
        _sweep_previous(name)
        _error_path(name, root).unlink(missing_ok=True)
        progress.update(mark_ready(name, root, progress))
        note(f'environment {name} is ready')
    except Cancelled:
        progress['phase'] = 'cancelled'
        progress.pop('error', None)
        _remove_tree(staging)
        try:
            _error_path(name, root).unlink(missing_ok=True)
        except OSError:
            pass
        raise
    except BaseException as error:
        if read_progress(name, root).get('phase') == 'cancelled':
            progress.update({'phase': 'cancelled', 'detail': 'cancelled by user', 'error': '',
                             'updated_at': _now()})
            try:
                _error_path(name, root).unlink(missing_ok=True)
            except OSError:
                pass
            raise
        progress['phase'] = 'failed'
        progress['error'] = str(error)
        for leftover in base(root).glob(f'.failed-{name}-*'):
            shutil.rmtree(leftover, ignore_errors=True)
        try:
            failed = base(root) / f'.failed-{name}-{uuid.uuid4().hex[:8]}'
            staging.rename(failed)
            progress['staging'] = str(failed)
        except OSError:
            shutil.rmtree(staging, ignore_errors=True)
        path = _error_path(name, root)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({'message': str(error), 'at': now()}, indent=2), encoding='utf-8')
        raise
    finally:
        stop.set()
        if slot:
            _release_slot()
        try:
            size, files = _usage(target(name, root), base(root) / 'packages')
            progress.update({'bytes': size, 'files': files, 'updated_at': _now()})
            _write_progress(name, root, progress)
            if progress.get('phase') == 'ready':
                estimates.record(name, size, base(root))
        except OSError:
            pass
        lock.__exit__(None, None, None)
    return state(name, root, source)


def main() -> int:
    import argparse
    parser = argparse.ArgumentParser(description='Prepare declared isolated operator environments.')
    parser.add_argument('name', nargs='?')
    parser.add_argument('--all', action='store_true')
    parser.add_argument('--json', action='store_true')
    args = parser.parse_args()
    names = [args.name] if args.name else sorted(environments.load())
    if not args.name and not args.all:
        print(json.dumps(plan(), indent=2))
        return 0
    failed = False
    for name in names:
        try:
            prepare(name)
        except Exception as error:  # keep going so every environment reports
            failed = True
            print(f'FAIL {name}: {error}', flush=True)
    return 1 if failed else 0


if __name__ == '__main__':
    raise SystemExit(main())
