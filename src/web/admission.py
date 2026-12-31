"""Process-safe host admission. Capacity is frozen for a pool's live session.

The ledger is shared by Studio workspaces belonging to the same OS user. It
contains reservations, not measurements: polling never changes the capacity.
"""
from __future__ import annotations

from datetime import datetime, timezone
import json
import math
import os
from pathlib import Path
import socket
import subprocess
import uuid

import psutil

from .storage import FileLock, atomic_json

MIB = 1024 ** 2


class AdmissionConflict(RuntimeError):
    code = 'legacy_launchers_active'

    def __init__(self, clients, reservations):
        self.details = {'clients': clients, 'reservations': sorted(reservations)}
        pids = ', '.join(str(pid) for pid in sorted({c['pid'] for c in clients if c.get('pid')}))
        super().__init__('The shared pool cannot take over while previous launchers are still active'
                         + (f' (PID: {pids})' if pids else '')
                         + '. Finish their tasks and close the old Studio/server processes, then reconnect. '
                         'Do not delete the admission ledger or stop running workers.')


def process_identity(pid=None):
    process = psutil.Process(pid or os.getpid())
    return {"pid": process.pid, "created": process.create_time()}


def process_alive(identity):
    try:
        process = psutil.Process(identity["pid"])
        return (process.create_time() == identity["created"] and
                process.status() not in (psutil.STATUS_ZOMBIE, psutil.STATUS_DEAD))
    except (KeyError, psutil.NoSuchProcess):
        return False
    except psutil.AccessDenied:
        return True


def cpu_capacity():
    """Respect affinity and visible Linux cgroup CPU quotas where available."""
    try:
        count = len(psutil.Process().cpu_affinity())
    except (AttributeError, psutil.Error):
        count = os.cpu_count() or 1
    if os.name == "posix" and Path('/proc/self/cgroup').exists():
        groups = {}
        for line in Path('/proc/self/cgroup').read_text().splitlines():
            _, controllers, path = line.split(':', 2)
            if not controllers:
                groups['cgroup2'] = path
            elif 'cpu' in controllers.split(','):
                groups['cgroup'] = path
        for line in Path('/proc/self/mountinfo').read_text().splitlines():
            before, after = line.split(' - ', 1)
            fields, options = before.split(), after.split()
            kind = options[0]
            if kind not in groups or (kind == 'cgroup' and 'cpu' not in options[2].split(',')):
                continue
            try:
                relative = Path(groups[kind]).relative_to(fields[3])
            except ValueError:
                continue
            mount = Path(fields[4]); current = mount / relative
            while True:
                try:
                    if kind == 'cgroup2':
                        quota, period = (current / 'cpu.max').read_text().split()
                        if quota != 'max':
                            count = min(count, max(1, math.floor(int(quota) / int(period))))
                    else:
                        quota = int((current / 'cpu.cfs_quota_us').read_text())
                        period = int((current / 'cpu.cfs_period_us').read_text())
                        if quota > 0:
                            count = min(count, max(1, math.floor(quota / period)))
                except FileNotFoundError:
                    pass
                if current == mount:
                    break
                current = current.parent
    return max(1, count)


def gpu_capacity():
    """Return the number of visible NVIDIA devices (0 when unavailable)."""
    override = os.environ.get('OPERONSI_GPU_COUNT')
    if override is not None:
        try:
            return max(0, int(override))
        except ValueError:
            return 0
    try:
        result = subprocess.run(
            ['nvidia-smi', '--query-gpu=index', '--format=csv,noheader'],
            capture_output=True, text=True, errors='replace', timeout=8, check=False)
    except (OSError, subprocess.SubprocessError):
        return 0
    if result.returncode:
        return 0
    return len([line for line in result.stdout.splitlines() if line.strip()])

class HostAdmission:
    def __init__(self, directory=None, *, available_bytes=None, cpu_threads=None, gpu_devices=None,
                 preserve_snapshot=False):
        self.directory = Path(directory or os.environ.get('OPERONSI_ADMISSION_DIR') or
                              Path.home() / '.operonsi' / 'admission' / socket.gethostname())
        self.path = self.directory / 'resources.json'
        self.lock = FileLock(self.directory / 'resources.lock')
        self.identity = process_identity()
        self.client = uuid.uuid4().hex
        with self.lock:
            state = self._read()
            self._reconcile(state)
            if preserve_snapshot and not state.get('capacity_bytes'):
                raise ValueError('Active shared-pool recovery requires its original host capacity snapshot')
            if not state['clients'] and not state['reservations'] and not preserve_snapshot:
                capacity_error = None
                if available_bytes is None:
                    from src.task.memory.system import available_memory
                    try:
                        available_bytes = available_memory()
                    except (ImportError, OSError, RuntimeError) as exc:
                        capacity_error = f'Cannot scan host memory capacity: {exc}'
                cpu_warning = None
                if cpu_threads is None:
                    try:
                        cpu_threads = cpu_capacity()
                    except (OSError, ValueError) as exc:
                        # A single worker thread is the conservative fallback;
                        # never assume the host's whole core count in a container.
                        cpu_threads = 1
                        cpu_warning = f'CPU quota unavailable; using one CPU slot: {exc}'
                from src.task.memory.config import AUTO_BUDGET_FRACTION
                state = {'clients': {}, 'reservations': {},
                         'snapshot_at': datetime.now(timezone.utc).isoformat(),
                         'available_at_start_bytes': int(available_bytes) if available_bytes is not None else None,
                         'capacity_bytes': int((available_bytes or 0) * AUTO_BUDGET_FRACTION),
                         'cpu_threads': max(1, cpu_threads), 'capacity_error': capacity_error,
                         'cpu_warning': cpu_warning, 'coordinator': None,
                         'gpu_devices': list(range(gpu_devices if gpu_devices is not None else gpu_capacity()))}
                if 'gpu_devices' not in state:
                    state['gpu_devices'] = list(range(gpu_devices if gpu_devices is not None else gpu_capacity()))
                if state['capacity_bytes'] <= 0:
                    state['capacity_error'] = capacity_error or 'No available memory for the host execution pool'
            state['clients'][self.client] = self.identity
            atomic_json(self.path, state)
        self.capacity = state['capacity_bytes']
        self.cpus = state['cpu_threads']
        self.gpus = list(state.get('gpu_devices') or [])
        self.available_at_start = state['available_at_start_bytes']
        self.capacity_error = state.get('capacity_error')
        self.baseline_bytes = min(self.capacity // 4,
                                  max(256 * MIB, psutil.Process().memory_info().rss * 2))

    def _read(self):
        try:
            return json.loads(self.path.read_text(encoding='utf-8'))
        except FileNotFoundError:
            return {'clients': {}, 'reservations': {}}

    def _reconcile(self, state):
        state['clients'] = {k: v for k, v in state['clients'].items() if process_alive(v)}
        state['reservations'] = {k: v for k, v in state['reservations'].items()
                                 if process_alive(v.get('worker', v['owner']))}
        state.setdefault('coordinator', None)
        coordinator = state.get('coordinator')
        if coordinator and not process_alive(coordinator.get('owner') or {}):
            state['coordinator'] = None

    def coordinator_owner(self):
        """The live coordinator holding this admission domain, if any."""
        with self.lock:
            state = self._read(); self._reconcile(state)
            atomic_json(self.path, state)
            return dict(state['coordinator']) if state.get('coordinator') else None

    def claim_coordinator(self, owner):
        """Atomically deny legacy reservations to every launcher.

        Inventory and claim happen under the admission lock, so a legacy
        launcher that passed an earlier scan cannot reserve afterwards.  Older
        binaries that do not know this field are not protected; mixed-version
        operation must be blocked by the deployment/upgrade procedure.
        """
        with self.lock:
            state = self._read(); self._reconcile(state)
            active = state.get('coordinator')
            if active:
                current = active.get('owner') or {}
                if ((current.get('pid'), current.get('created'), current.get('service_id')) ==
                        (owner.get('pid'), owner.get('created'), owner.get('service_id'))):
                    return dict(active)
                raise RuntimeError('Another coordinator already owns this admission domain')
            others = [identity for client, identity in state['clients'].items()
                      if (identity.get('pid'), identity.get('created')) !=
                      (owner.get('pid'), owner.get('created'))]
            if others or state['reservations']:
                raise AdmissionConflict(others, state['reservations'])
            record = {'owner': dict(owner), 'claimed_at': datetime.now(timezone.utc).isoformat(),
                      'scope': 'host-user'}
            state['coordinator'] = record
            atomic_json(self.path, state)
            return dict(record)

    def release_coordinator(self, owner):
        with self.lock:
            state = self._read(); self._reconcile(state)
            active = state.get('coordinator')
            if not active:
                return False
            current = active.get('owner') or {}
            if (current.get('pid'), current.get('created'), current.get('service_id')) != \
                    (owner.get('pid'), owner.get('created'), owner.get('service_id')):
                return False
            state['coordinator'] = None
            atomic_json(self.path, state)
            return True

    def request(self, manifest):
        if self.capacity <= 0:
            raise ValueError(self.capacity_error or 'Host memory capacity is unavailable; restart Studio after resolving the scan error')
        memory = manifest.get('runtime', {}).get('memory', {})
        execution = manifest.get('runtime', {}).get('execution', {})
        parallel = execution.get('max_parallel_tasks', 2)
        if isinstance(parallel, bool) or not isinstance(parallel, int) or parallel < 0:
            raise ValueError('execution.max_parallel_tasks must be zero (unlimited) or a positive integer')
        # Zero is an explicit request for the whole host.
        slots = min(self.cpus, parallel or self.cpus)
        def resource(value, default=0):
            return value if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) and value > 0 else default
        steps = manifest.get('steps', [])
        requested_threads = max([1] + [int(resource(step.get('params', {}).get('threads'), 1))
                                       for step in steps])
        explicit_gpus = execution.get('gpu_count', execution.get('gpus', 0))
        try:
            requested_gpus = max(0, int(explicit_gpus or 0))
        except (TypeError, ValueError):
            requested_gpus = 0
        if requested_gpus == 0:
            for step in steps:
                device = str(step.get('params', {}).get('device', '')).strip().lower()
                if device in ('cuda', 'gpu'):
                    requested_gpus = 1
                    break
        if requested_gpus > len(self.gpus):
            raise ValueError(f'The graph requests {requested_gpus} GPU(s) but only {len(self.gpus)} are visible')
        # Larger graphs and GPU work get more CPU threads without asking every operator.
        difficulty_threads = 1 + max(0, len(steps) - 1) // 20 + (2 if requested_gpus else 0)
        requested_threads = max(requested_threads, min(self.cpus, difficulty_threads))
        enabled = memory.get('enabled', True)
        if not enabled:
            budget, reserved, cpus = 0, 0, self.cpus
        else:
            explicit = memory.get('budget_mb')
            workspace = max([0] + [resource(step.get('params', {}).get('memory_mb'))
                                   for step in manifest.get('steps', [])] +
                            [float(p.get('workspace_mb', 0)) for p in memory.get('profiles', {}).values()])
            if explicit is not None:
                budget = int(float(explicit) * MIB)
                reserved = min(self.capacity, budget + self.baseline_bytes)
            else:
                reserved = max(self.capacity // slots, int(workspace * MIB) + self.baseline_bytes)
                budget = max(1, reserved - self.baseline_bytes)
            cpus = min(self.cpus, max(1, requested_threads))
            if budget > self.capacity or reserved > self.capacity:
                raise ValueError('Requested job memory exceeds the frozen host capacity; lower the budget or workspace')
            if memory.get('process_limit_mb'):
                reserved = max(reserved, int(float(memory['process_limit_mb']) * MIB))
                if reserved > self.capacity:
                    raise ValueError('Requested process limit exceeds the frozen host capacity')
        return {'budget_bytes': budget, 'reserved_bytes': reserved,
                'process_limit_bytes': min(reserved, int(float(memory.get('process_limit_mb', reserved / MIB)) * MIB)),
                'cpu_threads': cpus, 'memory_enabled': enabled, 'gpu_count': requested_gpus,
                'available_at_start_bytes': self.available_at_start,
                'host_capacity_bytes': self.capacity,
                'policy': 'fixed-startup-pool', 'state': 'queued'}

    def reserve(self, key, allocation):
        with self.lock:
            state = self._read(); self._reconcile(state)
            coordinator = state.get('coordinator')
            if coordinator:
                owner = coordinator.get('owner') or {}
                if ((owner.get('pid'), owner.get('created')) !=
                        (self.identity.get('pid'), self.identity.get('created'))):
                    return False
            if key in state['reservations']:
                return state['reservations'][key]['client'] == self.client
            used = sum(v['reserved_bytes'] for v in state['reservations'].values())
            cpus = sum(v['cpu_threads'] for v in state['reservations'].values())
            gpu_count = max(0, int(allocation.get('gpu_count', 0) or 0))
            used_gpus = {d for v in state['reservations'].values() for d in (v.get('gpu_devices') or [])}
            free_gpus = [d for d in state.get('gpu_devices', []) if d not in used_gpus]
            fits = (used + allocation['reserved_bytes'] <= state['capacity_bytes'] and
                    cpus + allocation['cpu_threads'] <= state['cpu_threads'] and
                    len(free_gpus) >= gpu_count)
            if fits:
                if gpu_count:
                    allocation['gpu_devices'] = free_gpus[:gpu_count]
                state['reservations'][key] = {**allocation, 'owner': self.identity, 'client': self.client}
            atomic_json(self.path, state)
            return fits

    def started(self, key, pid):
        with self.lock:
            state = self._read()
            entry = state['reservations'][key]
            try:
                entry['worker'] = process_identity(pid)
            except psutil.NoSuchProcess:
                pass  # A very short worker is released by its watcher.
            atomic_json(self.path, state)

    def release(self, key):
        with self.lock:
            state = self._read()
            removed = state['reservations'].pop(key, None)
            atomic_json(self.path, state)
            return removed is not None

    def resources(self):
        with self.lock:
            state = self._read(); self._reconcile(state)
            atomic_json(self.path, state)
            used = sum(v['reserved_bytes'] for v in state['reservations'].values())
            cpu = sum(v['cpu_threads'] for v in state['reservations'].values())
            gpus = list(state.get('gpu_devices') or [])
            used_gpus = {d for v in state['reservations'].values() for d in (v.get('gpu_devices') or [])}
            return {k: state[k] for k in ('snapshot_at', 'available_at_start_bytes', 'capacity_bytes', 'cpu_threads')} | {
                'reserved_bytes': used, 'free_bytes': max(0, state['capacity_bytes'] - used),
                'available_bytes': max(0, state['capacity_bytes'] - used),
                'cpu_capacity': state['cpu_threads'], 'cpu_reserved': cpu,
                'reserved_cpu_threads': cpu, 'free_cpu_threads': max(0, state['cpu_threads'] - cpu),
                'gpu_capacity': len(gpus), 'gpu_reserved': len(used_gpus),
                'reserved_gpu_devices': sorted(used_gpus), 'free_gpu_devices': [d for d in gpus if d not in used_gpus],
                'gpu_devices': gpus,
                'running_jobs': len(state['reservations']), 'active_jobs': len(state['reservations']), 'scope': 'host-user',
                'capacity_error': state.get('capacity_error'),
                'cpu_warning': state.get('cpu_warning'),
                'pressure_policy': 'emergency-spill-then-stop', 'reservations': state['reservations']}

    def clients(self):
        """Live launcher identities sharing this admission domain."""
        with self.lock:
            state = self._read(); self._reconcile(state)
            atomic_json(self.path, state)
            return {key: dict(value) for key, value in state['clients'].items()}

    def close(self):
        with self.lock:
            state = self._read()
            state['clients'].pop(self.client, None)
            self._reconcile(state)
            atomic_json(self.path, state)
