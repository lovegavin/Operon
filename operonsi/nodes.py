"""Discover compute nodes and rank them by free capacity.

The pool service is the only allocator inside one physical capacity domain.
This module measures the domains the desktop can dispatch to (the local host
and every configured SSH server) so automatic placement can prefer the node
with the most headroom instead of the first one listed. A probe is read-only:
it allocates nothing, reserves nothing and transfers nothing.
"""
from __future__ import annotations

import os
import platform
import re
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

CACHE_SECONDS = 20.0
PROBE_TIMEOUT = 8.0
WEIGHT_MEMORY = 0.5
WEIGHT_CPU = 0.3
WEIGHT_DISK = 0.2
GPU_BONUS = 0.15
SLURM_NODE_LIMIT = 256
NODE_CAPACITY = WEIGHT_MEMORY + WEIGHT_CPU + GPU_BONUS
READY_HALF = 0.5
IDLE_FACTOR = 1.0
MIXED_FACTOR = 0.8
_NODE_NAME = re.compile(r'[A-Za-z0-9_][A-Za-z0-9_.-]{0,119}')
_PLACEMENT = ('compute_node', 'compute_node_selection', 'compute_node_score')

_CACHE: dict[int, tuple[float, list]] = {}
_READY_CACHE: dict[tuple[str, str, tuple[str, ...], str], tuple[float, bool]] = {}
_LOCK = threading.Lock()


def _as_int(text) -> int:
    text = str(text).strip()
    return int(text) if text.isdigit() else 0


def _cpu_counts(text) -> tuple[int, int, int, int]:
    parts = [part.strip() for part in str(text).split('/')]
    if len(parts) != 4 or not all(part.isdigit() for part in parts):
        return (0, 0, 0, 0)
    allocated, idle, other, total = (int(part) for part in parts)
    if allocated + idle + other != total:
        return (0, 0, 0, 0)
    return allocated, idle, other, total


def _node_gpus(gres) -> int:
    # %G reports configured resources. Device models and socket IDs are not counts.
    resources = re.sub(r'\([^)]*\)', '', str(gres or '').lower())
    return sum(int(match[1]) for entry in resources.split(',')
               if (match := re.fullmatch(r'gpu:(?:[^:,]+:)?([0-9]+)', entry.strip())))


def _state_factor(state) -> float:
    text = str(state or '').strip().lower()
    if text.startswith('idle'):
        return IDLE_FACTOR
    if text.startswith('mix'):
        return MIXED_FACTOR
    if text.startswith(('alloc', 'drain', 'down', 'fail', 'maint', 'power')):
        return 0.0
    return MIXED_FACTOR


def capacity(node: dict) -> float:
    """Raw capacity of one batch node from its own idle CPU and free memory."""
    total_memory = int(node.get('memory_mb') or 0)
    free_memory = int(node.get('memory_free_mb') or 0)
    # Physical free memory can exceed Slurm's configured usable memory.
    memory_ratio = min(1.0, max(0.0, free_memory / total_memory)) if total_memory > 0 else 0.0
    total_cpu = int(node.get('cpus') or 0)
    idle_cpu = int(node.get('cpus_idle') or 0)
    cpu_ratio = (idle_cpu / total_cpu) if total_cpu else 0.0
    total = (WEIGHT_MEMORY * memory_ratio + WEIGHT_CPU * cpu_ratio) * _state_factor(node.get('state'))
    if int(node.get('gpus') or 0) > 0:
        total += GPU_BONUS
    return round(min(total, NODE_CAPACITY), 4)


def readiness_score(node: dict) -> float:
    """Capacity folded into the readiness bands: unready nodes stay below 0.5."""
    base = capacity(node) / NODE_CAPACITY if NODE_CAPACITY else 0.0
    base = max(0.0, min(base, 1.0))
    if node.get('env_ready') is False:
        return round(READY_HALF * base, 4)
    return round(READY_HALF + READY_HALF * base, 4)


class ComputeNodeError(ValueError):
    """A scheduler failure must never authorize local execution."""


def scheduler_environment() -> dict[str, str]:
    """Use the root's config even when srun starts inside a private run directory."""
    config = os.environ.get('SLURM_CONF')
    return {'SLURM_CONF': os.path.abspath(config)} if config else {}


def _node_ready(name: str, marker: str | tuple[str, ...], partition: str = '', *, directory=None) -> bool:
    env = scheduler_environment()
    programs = (marker,) if isinstance(marker, str) else marker
    key = (name, partition, programs, env.get('SLURM_CONF', ''))
    now = time.monotonic()
    cached = _READY_CACHE.get(key) if directory is None else None
    if cached and cached[0] > now:
        return cached[1]
    if not programs or not _NODE_NAME.fullmatch(name):
        return False
    try:
        check = ['/usr/bin/test', '-x', programs[0]]
        if directory is not None:
            # A scheduler-visible executable alone cannot supply the root's private cache.
            check.extend(['-a', '-d', str(directory)])
        for program in programs[1:]:
            check.extend(['-a', '-x', program])
        command = srun_command(check, name, partition=partition, immediate=True)
        done = subprocess.run(command, check=False, capture_output=True, env=env,
                              cwd=directory, timeout=PROBE_TIMEOUT)
        ready = done.returncode == 0
    except (RuntimeError, OSError, subprocess.TimeoutExpired):
        ready = False
    if directory is None:
        _READY_CACHE[key] = (now + CACHE_SECONDS, ready)
    return ready


def _eligible(item: dict) -> bool:
    ready = item.get('env_ready')
    return (isinstance(item.get('name'), str) and bool(_NODE_NAME.fullmatch(item['name']))
            and isinstance(item.get('partition', ''), str)
            and (not item.get('partition') or bool(_NODE_NAME.fullmatch(item['partition'].removesuffix('*'))))
            and item.get('available', True) is True and (ready is True or ready is None)
            and item.get('state') in ('idle', 'mix', 'mixed')
            and 0 < item.get('cpus_idle', 0) <= item.get('cpus', 0))


def rank_compute(items) -> list:
    """Score batch nodes and return them best first; readiness lives in the score."""
    ranked = []
    for node in items:
        item = dict(node)
        item['capacity'] = capacity(item)
        item['score'] = readiness_score(item)
        item['selectable'] = _eligible(item)
        item['reason'] = '' if item['selectable'] else ('环境未就绪' if item.get('env_ready') is False else '节点不可用')
        ranked.append(item)
    ranked.sort(key=lambda item: (not item['selectable'], -float(item['score']), str(item.get('name') or '')))
    for index, item in enumerate(ranked, 1):
        item['rank'] = index
    return ranked


def select_compute_node(items, *, requested: str = '', ready_marker: str | tuple[str, ...] | None = None,
                        directory=None) -> dict | None:
    """Probe candidates in descending score order until one can run the root's worker."""
    for node in rank_compute(items):
        if not node['selectable'] or (requested and node['name'] != requested):
            continue
        if ready_marker and (directory is not None or node.get('env_ready') is None):
            partition = node.get('partition', '').removesuffix('*')
            if not _node_ready(node['name'], ready_marker, partition, directory=directory):
                continue
            node['env_ready'] = True
        return node
    return None


def select_for_run(data: Path, directory: Path, programs: tuple[str, ...] = ()) -> dict | None:
    """Only a root with no scheduler uses the local process directly."""
    inventory = snapshot(data, node_limit=None)['slurm']
    if inventory.get('error'):
        raise ComputeNodeError('Cannot read the compute node inventory')
    if not inventory['available'] and not inventory['nodes']:
        return None
    chosen = select_compute_node(inventory['nodes'], ready_marker=programs or sys.executable, directory=directory)
    if chosen is None:
        raise ComputeNodeError('No eligible compute node is ready')
    return chosen


def placement_fields(record: dict) -> dict:
    """Validate placement as a unit in progress, terminal records and remote receipts."""
    fields = {key: record[key] for key in _PLACEMENT if key in record}
    if not fields:
        return {}
    name, score = fields.get('compute_node'), fields.get('compute_node_score')
    if (not isinstance(name, str) or not _NODE_NAME.fullmatch(name)
            or fields.get('compute_node_selection') != 'auto'
            or type(score) not in (float, int) or not READY_HALF <= score <= 1):
        raise ValueError('Invalid compute node placement')
    return fields


def _slurm_nodes(ready_marker: str | None = None) -> dict:
    """Read the batch inventory when this host runs Slurm; empty otherwise."""
    binary = shutil.which('sinfo')
    if not binary:
        if shutil.which('srun') or os.environ.get('SLURM_CONF'):
            return {'available': False, 'nodes': [], 'idle': 0, 'error': 'sinfo unavailable'}
        return {'available': False, 'nodes': [], 'idle': 0}
    try:
        done = subprocess.run(
            [binary, '-h', '-N', '-o', '%N|%P|%a|%t|%C|%m|%e|%G'],
            check=False, capture_output=True, text=True, errors='replace',
            env=scheduler_environment(), timeout=PROBE_TIMEOUT)
        if getattr(done, 'returncode', 0):
            raise OSError('sinfo failed')
        output = done.stdout
    except (OSError, subprocess.TimeoutExpired):
        return {'available': False, 'nodes': [], 'idle': 0, 'error': 'sinfo unavailable'}
    nodes = []
    for line in output.splitlines():
        parts = line.strip().split('|')
        if len(parts) < 8:
            continue
        name, partition, availability, state, cpu_states, memory, memory_free, gres = parts[:8]
        _allocated, idle, _other, total = _cpu_counts(cpu_states)
        node = {'name': name, 'partition': partition, 'available': availability.lower() == 'up',
                'state': state.strip().lower(), 'cpus': total, 'cpus_idle': idle,
                'memory_mb': _as_int(memory), 'memory_free_mb': _as_int(memory_free),
                'gpus': _node_gpus(gres), 'env_ready': None}
        if ready_marker and _eligible(node):
            node['env_ready'] = _node_ready(name, ready_marker, partition.removesuffix('*'))
        nodes.append(node)
    idle = sum(1 for node in nodes if node['state'].startswith('idle'))
    return {'available': True, 'nodes': rank_compute(nodes), 'idle': idle}


def _gpu_count() -> int:
    try:
        return sum(1 for _ in Path('/dev').glob('nvidia[0-9]*'))
    except OSError:
        return 0


def snapshot(root='.', ready_marker: str | None = None, *, node_limit: int | None = SLURM_NODE_LIMIT) -> dict:
    """Measure one host: CPU, load, memory, disk, GPUs and batch inventory."""
    cpu = os.cpu_count() or 1
    try:
        load = float(os.getloadavg()[0])
    except (AttributeError, OSError):
        load = None
    memory = {'total_bytes': 0, 'available_bytes': 0}
    disk = {'total_bytes': 0, 'free_bytes': 0}
    try:
        import psutil
        usage = psutil.virtual_memory()
        memory = {'total_bytes': int(usage.total), 'available_bytes': int(usage.available)}
    except Exception:  # noqa: BLE001 - a probe never fails the caller
        pass
    try:
        usage = shutil.disk_usage(str(Path(root).expanduser().resolve()))
        disk = {'total_bytes': int(usage.total), 'free_bytes': int(usage.free)}
    except OSError:
        pass
    # Limit the public inventory only. Dispatch must probe past any number of unready nodes.
    slurm = _slurm_nodes(ready_marker)
    if node_limit is not None:
        slurm['nodes'] = slurm['nodes'][:node_limit]
    return {'host': platform.node(), 'platform': f'{platform.system().lower()}-{platform.machine()}',
            'cpu_count': cpu, 'load': load, 'memory': memory, 'disk': disk,
            'gpus': _gpu_count(), 'slurm': slurm}


def score(value: dict) -> float:
    """Rank a snapshot: more free memory, CPU and disk headroom scores higher."""
    memory = value.get('memory') or {}
    disk = value.get('disk') or {}
    total_memory = int(memory.get('total_bytes') or 0)
    total_disk = int(disk.get('total_bytes') or 0)
    memory_ratio = (int(memory.get('available_bytes') or 0) / total_memory) if total_memory else 0.0
    load = value.get('load')
    cpu = max(int(value.get('cpu_count') or 1), 1)
    cpu_free = 1.0 - min(float(load) / cpu, 1.0) if load is not None else 0.5
    disk_ratio = (int(disk.get('free_bytes') or 0) / total_disk) if total_disk else 0.0
    total = WEIGHT_MEMORY * memory_ratio + WEIGHT_CPU * cpu_free + WEIGHT_DISK * disk_ratio
    if int(value.get('gpus') or 0) > 0:
        total += GPU_BONUS
    return round(total, 4)


def order(nodes) -> list[str]:
    """Target keys in preferred dispatch order: available first, then capacity."""
    return [node['target'] for node in sorted(
        nodes, key=lambda node: (not node.get('available'), -float(node.get('score') or 0.0)))]


def _local(service) -> dict:
    root = getattr(service, 'root', None) or '.'
    node = {'target': 'local', 'kind': 'local', 'name': '本机', 'connected': True,
            'available': True, 'error': ''}
    try:
        marker = Path(root).expanduser().parent / 'environments' / 'core' / 'bin' / 'python'
        node.update(snapshot(root, ready_marker=str(marker) if marker.is_file() else None))
    except Exception as exc:  # noqa: BLE001 - keep the node visible when a probe fails
        node.update({'host': platform.node(), 'platform': platform.system().lower(),
                     'cpu_count': os.cpu_count() or 1, 'load': None,
                     'memory': {'total_bytes': 0, 'available_bytes': 0},
                     'disk': {'total_bytes': 0, 'free_bytes': 0}, 'gpus': 0,
                     'slurm': {'available': False, 'nodes': [], 'idle': 0},
                     'error': f'{type(exc).__name__}: {exc}'})
    node['score'] = score(node)
    return node


def _remote(remotes, item: dict) -> dict:
    profile = item.get('profile') or {}
    key = str(profile.get('id') or '')
    node = {'target': key, 'kind': 'ssh', 'name': str(profile.get('name') or key),
            'host': str(profile.get('host') or ''), 'platform': '',
            'connected': bool(item.get('connected')), 'available': False, 'error': '',
            'cpu_count': 0, 'load': None,
            'memory': {'total_bytes': 0, 'available_bytes': 0},
            'disk': {'total_bytes': 0, 'free_bytes': 0}, 'gpus': 0,
            'slurm': {'available': False, 'nodes': [], 'idle': 0}, 'score': 0.0}
    if not node['connected']:
        node['error'] = '服务器未连接'
        return node
    try:
        value = remotes.call(key, 'host_capacity', {})
    except Exception as exc:  # noqa: BLE001 - one unreachable node must not break the list
        node['error'] = f'{type(exc).__name__}: {exc}'
        return node
    if not isinstance(value, dict):
        node['error'] = 'host_capacity returned no measurement'
        return node
    for field in ('host', 'platform', 'cpu_count', 'load', 'memory', 'disk', 'gpus', 'slurm'):
        if field in value:
            node[field] = value[field]
    node['available'] = True
    node['score'] = score(node)
    return node


def inventory(service, *, refresh: bool = False) -> list[dict]:
    """List this desktop and every configured server with its free capacity."""
    key = id(service)
    now = time.monotonic()
    if not refresh:
        with _LOCK:
            entry = _CACHE.get(key)
            if entry and entry[0] > now:
                return entry[1]
    nodes = [_local(service)]
    remotes = getattr(service, 'remotes', None)
    if remotes is not None:
        for item in remotes.status():
            nodes.append(_remote(remotes, item))
    with _LOCK:
        _CACHE[key] = (now + CACHE_SECONDS, nodes)
    return nodes

def execution_node(graph: dict) -> str:
    """Return the compute node requested by a graph runtime, if any."""
    runtime = (graph or {}).get('runtime') or {}
    execution = runtime.get('execution') or {}
    value = execution.get('node')
    return str(value).strip() if isinstance(value, str) else ''


def srun_command(command, node: str, cpus: int = 1, *, partition: str = '', immediate: bool = False):
    """Wrap a job command so Slurm runs it on the requested compute node."""
    node = str(node or '').strip()
    parts = [str(part) for part in command]
    if not node:
        return parts
    if not _NODE_NAME.fullmatch(node):
        raise RuntimeError(f'invalid compute node name {node!r}')
    if partition and not _NODE_NAME.fullmatch(partition):
        raise RuntimeError('invalid compute partition')
    srun = shutil.which('srun')
    if not srun:
        raise RuntimeError(f'execution node {node!r} was requested but slurm (srun) is not available on this host')
    cores = max(1, int(cpus or 1))
    duration = ['--time', '1', '--immediate=2'] if immediate else ['--time', '1440']
    return [srun, '-N', '1', '-n', '1', '--nodelist', node, '-c', str(cores), *duration,
            *(['--partition', partition] if partition else []), '--export=ALL', *parts]

