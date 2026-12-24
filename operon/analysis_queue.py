"""Durable local admission and dispatch for docs/protocol/capsule-run.md."""

from __future__ import annotations

from functools import wraps
import time
import uuid

from .accounts import AccountsError, _peer_generation
from .analysis import (AnalysisError, Workspace, _CAPSULE, _REQUEST, _REVISION, _RUN, _create, _digest,
                       _id, _local_paths, _publish, _read, _retire_cache, _run_cache, _worker_lease)


def _api(method):
    @wraps(method)
    def invoke(*args, **kwargs):
        try:
            return method(*args, **kwargs)
        except AccountsError as exc:
            raise AnalysisError('permission_denied', 'Local account unavailable') from exc
        except OSError as exc:
            raise AnalysisError('storage_error', 'Cannot access the analysis queue') from exc

    return invoke


def _damaged():
    raise AnalysisError('integrity_error', 'Damaged analysis queue entry')


def _present(path):
    if path.is_symlink():
        _damaged()
    return path.exists()


def _entries(directory):
    return list(directory.iterdir()) if _present(directory) else []


def _ticket(path, owner):
    obj = _read(path)
    entry = obj.get('entry')
    if (not isinstance(entry, dict)
            or entry.keys() != {'key', 'owner', 'generation', 'capsule_id', 'run_id', 'revision', 'submitted'}
            or entry['key'] != path.parent.name or entry['owner'] != owner
            or type(entry['submitted']) is not int or entry['submitted'] < 0
            or not all(isinstance(entry[k], str) and pattern.fullmatch(entry[k])
                       for k, pattern in (('key', _REVISION), ('generation', _REVISION), ('revision', _REVISION),
                                          ('capsule_id', _CAPSULE), ('run_id', _RUN)))
            or obj != {'entry': entry, 'sha256': _digest(entry)}):
        _damaged()
    return entry


def _action(job, entry):
    if not _present(job / 'action.json'):
        _damaged()
    obj = _read(job / 'action.json')
    if (obj.keys() != {'action', 'sha256'} or obj['action'] not in ('execute', 'cancel')
            or obj['sha256'] != _digest(entry)):
        _damaged()
    return obj['action']


def _failure(entry, code, message):
    record = {'capsule_id': entry['capsule_id'], 'run_id': entry['run_id'], 'revision': entry['revision'],
              'status': 'failed', 'steps': [], 'error': {'code': code, 'message': message}}
    return {'record': record, 'sha256': _digest(record)}


def _cancelled(entry):
    return _failure(entry, 'cancelled', 'Cancelled before execution')


def _invalid(entry):
    return _failure(entry, 'invalid_plan', 'Cannot verify the frozen plan before execution')


class LocalQueue:
    def __init__(self, accounts, account):
        self.accounts = accounts
        self.workspace = Workspace(accounts.data_root, account)
        self.base = self.workspace.base

    def _generation(self, *, initialize=False):
        account = self.accounts._peer_account(self.workspace.username, initialize=initialize)
        generation = _peer_generation(account)
        if Workspace(self.accounts.data_root, account).base != self.base:
            raise AnalysisError('permission_denied', 'Local account changed')
        return _digest([self.base.name, generation]) if generation else None

    def _job(self, key):
        if not isinstance(key, str) or not _REVISION.fullmatch(key):
            _damaged()
        return self.workspace._request_directory(key)

    def _lookup(self, run, *, entry=None):
        index = self.base / 'queue' / (_id(_RUN, run) + '.json')
        if index.parent.is_symlink():
            _damaged()
        if entry is not None and not _present(index):
            _damaged()
        link = _read(index)
        job = self._job(link.get('key'))
        if entry is None:
            entry = _ticket(job / 'queue.json', self.base.name)
        if (run != entry['run_id'] or link != {'key': entry['key'], 'sha256': _digest(entry)}
                or _present(job / 'claim.json')):
            _damaged()
        return entry

    @_api
    def submit(self, capsule, request_id):
        _id(_REQUEST, request_id)
        _id(_CAPSULE, capsule)
        generation = self._generation(initialize=True)
        key = _digest([self.base.name, request_id])
        job = self._job(key)
        job.mkdir(parents=True, exist_ok=True, mode=0o700)
        with _worker_lease(job) as acquired:
            if not acquired:
                raise AnalysisError('request_in_progress', 'Request is active. Retry with the same request_id')
            if _present(job / 'claim.json'):
                raise AnalysisError('request_conflict', 'Request ID already used for synchronous analysis')
            if self.workspace._request_marker(key).exists():
                _damaged()
            path = job / 'queue.json'
            if _present(path):
                entry = _ticket(path, self.base.name)
                if entry['capsule_id'] != capsule:
                    raise AnalysisError('request_conflict', 'Request ID already used with another capsule')
                return self._status(self._lookup(entry['run_id'], entry=entry))
            if _present(job / 'action.json') or _present(job / 'cancel.json'):
                _damaged()
            graph, _, _ = self.workspace._verified(capsule)
            run = 'run_' + uuid.uuid4().hex
            entry = {'key': key, 'owner': self.base.name, 'generation': generation,
                     'capsule_id': capsule, 'run_id': run, 'revision': _digest(graph), 'submitted': time.time_ns()}
            if (self.base / 'pending').is_symlink() or (self.base / 'queue').is_symlink():
                _damaged()
            self.workspace._check_destination(self._result(entry))
            # Neither index can admit work by itself. Link the complete binding last.
            _publish(self.base / 'queue' / (run + '.json'), {'key': key, 'sha256': _digest(entry)})
            _publish(self.base / 'pending' / key, {'key': key})
            if self._generation() != generation:
                raise AnalysisError('permission_denied', 'Local account changed')
            _publish(path, {'entry': entry, 'sha256': _digest(entry)})
            return self._status(entry)

    def _result(self, entry):
        directory = self.workspace.capsules / entry['capsule_id']
        result = directory / 'runs' / (entry['run_id'] + '.json')
        _local_paths(self.base.parent, self.base, directory.parent, directory, result.parent, result)
        return result

    def _status(self, entry):
        capsule, run = entry['capsule_id'], entry['run_id']
        job = self._job(entry['key'])
        result = self._result(entry)
        # Publication can race a read of the transient pending index.
        if not _present(result):
            try:
                if ((self.base / 'pending').is_symlink()
                        or _read(self.base / 'pending' / entry['key']) != {'key': entry['key']}):
                    _damaged()
            except AnalysisError as exc:
                if exc.code != 'not_found' or not _present(result):
                    _damaged()
        if not _present(job / 'action.json') and not _present(result):
            # A lost action must not turn an interrupted execution into a fresh job.
            # Check the action again in case a worker just started during this read.
            private = _run_cache(self.base / 'cache' / run, _digest(entry))
            if (private.exists() or self.workspace._staging(run).exists()) and not _present(job / 'action.json'):
                _damaged()
            state = 'queued'
        else:
            action = _action(job, entry)
            if action == 'cancel' and self.workspace._staging(run).exists():
                _damaged()
            if _present(result):
                obj = self.workspace._published(result)
                if action == 'cancel' and obj != _cancelled(entry):
                    _damaged()
                if obj == _invalid(entry):
                    state = 'failed'
                else:
                    graph, _, operators = self.workspace._verified(capsule)
                    record = self.workspace._verify_record(capsule, run, graph, operators, obj)
                    state = record['status']
                    if record.get('error', {}).get('code') == 'cancelled':
                        state = 'cancelled'
            elif action == 'cancel' or _present(job / 'cancel.json'):
                state = 'cancel_requested'
            else:
                state = 'started'
        return {'capsule_id': capsule, 'run_id': run, 'state': state}

    @_api
    def status(self, run):
        self._generation()
        return self._status(self._lookup(run))

    @_api
    def jobs(self):
        self._generation()
        rows = []
        unavailable = 0
        # Only a published ticket admits a run. Ignore index files from aborted submissions.
        for job in _entries(self.base / 'requests'):
            if not _REVISION.fullmatch(job.name):
                continue
            try:
                job = self._job(job.name)
                path = job / 'queue.json'
                if not _present(path):
                    if _present(job / 'action.json'):
                        _damaged()
                    continue
                entry = _ticket(path, self.base.name)
                self._lookup(entry['run_id'], entry=entry)
                rows.append((entry['submitted'], entry['run_id'], self._status(entry)))
            except (AnalysisError, OSError):
                unavailable += 1
        result = {'jobs': [job for _, _, job in sorted(rows)]}
        if unavailable:
            result['unavailable_count'] = unavailable
        return result

    def _finish(self, entry, obj, staged=None):
        _publish(self._result(entry), obj)
        if staged is not None:
            staged.unlink()
        if (self.base / 'pending').is_symlink():
            _damaged()
        (self.base / 'pending' / entry['key']).unlink(missing_ok=True)

    @_api
    def cancel(self, run):
        self._generation()
        entry = self._lookup(run)
        job = self._job(entry['key'])
        status = self._status(entry)
        if status['state'] not in ('queued', 'started', 'cancel_requested'):
            return status
        if (_create(job / 'action.json', {'action': 'cancel', 'sha256': _digest(entry)})
                or _action(job, entry) == 'cancel'):
            self._finish(entry, _cancelled(entry))
        elif self._status(entry)['state'] == 'started' and not self.workspace._staging(run).exists():
            _publish(job / 'cancel.json', {'requested': True})
        return self._status(entry)

    def _pending(self):
        rows = []
        for index in _entries(self.base / 'pending'):
            if not _REVISION.fullmatch(index.name):
                continue
            try:
                job = self._job(index.name)
                entry = _ticket(job / 'queue.json', self.base.name)
                if _read(index) != {'key': index.name}:
                    _damaged()
                if _present(job / 'action.json'):
                    _action(job, entry)
                if _present(self._result(entry)) and not self.workspace._staging(entry['run_id']).exists():
                    # A worker can die between result publication and index removal.
                    index.unlink(missing_ok=True)
                    continue
                rows.append(entry)
            except (AnalysisError, OSError):
                continue
        return sorted(rows, key=lambda e: (e['submitted'], e['key']))

    def _stop(self, entry):
        try:
            return (_present(self._job(entry['key']) / 'cancel.json')
                    or self._generation() != entry['generation'])
        except (AccountsError, AnalysisError, OSError):
            return True

    def _claim(self, entry):
        job = self._job(entry['key'])
        if self._lookup(entry['run_id']) != entry:
            _damaged()
        cache = self.base / 'cache' / entry['run_id']
        binding = _digest(entry)
        fresh = not _present(job / 'action.json')
        _run_cache(cache, binding, fresh=fresh)
        if fresh:
            self.workspace._check_destination(self._result(entry))
        if fresh and _create(job / 'action.json', {'action': 'execute', 'sha256': binding}):
            return 'start'
        if _action(job, entry) == 'execute':
            return 'recover'
        if self.workspace._staging(entry['run_id']).exists():
            _damaged()
        return 'cancel'

    def _work(self, entry, action):
        capsule, run = entry['capsule_id'], entry['run_id']
        cache = self.base / 'cache' / run
        binding = _digest(entry)
        staged = None
        if action == 'recover':
            # Only the root lease holder can reach here. Never replay an interrupted step.
            _retire_cache(cache, binding)
            path = self.workspace._staging(run)
            if path.exists():
                obj = self.workspace._staged(path, binding, capsule, run, entry['revision'],
                                             expected=(_invalid(entry), _cancelled(entry)))
                staged = path
            else:
                obj = _failure(entry, 'worker_interrupted',
                               'Worker exited without a published result; execution progress unknown')
        elif action == 'cancel' or self._stop(entry):
            obj = _cancelled(entry)
        else:
            try:
                verified = self.workspace._verified(capsule)
            except AnalysisError:
                obj = _invalid(entry)
            else:
                environment = _run_cache(cache, binding, fresh=True)
                obj = self.workspace._execute(capsule, run, *verified, environment,
                                              data=self.accounts.data_root, cancelled=lambda: self._stop(entry))
        if action == 'start':
            staged = self.workspace._stage(cache, binding, obj)
        self._finish(entry, obj, staged)


@_api
def work_once(accounts):
    """Dispatch or recover at most one local run, rotating between account incarnations."""
    directory = accounts.data_root / 'analysis-queue'
    if directory.is_symlink():
        _damaged()
    directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    with _worker_lease(directory) as acquired:
        if not acquired:
            return False
        cursor = directory / 'last.json'
        try:
            previous = _read(cursor).get('owner')
        except AnalysisError:
            previous = None
        queues = {}
        for username, account in accounts._load_accounts()['accounts'].items():
            if (not username or not isinstance(account, dict) or account.get('username') != username
                    or not isinstance(account.get('created_at'), str) or not account['created_at']):
                continue
            queue = LocalQueue(accounts, account)
            queues[queue.base.name] = queue
        order = sorted(queues)
        if previous in order:
            offset = order.index(previous) + 1
            order = order[offset:] + order[:offset]
        for owner in order:
            queue = queues[owner]
            try:
                if queue.workspace._recover_one():
                    if previous != owner:
                        _create(cursor, {'owner': owner}, replace=True)
                    return True
            except (AnalysisError, OSError):
                pass
            try:
                entries = queue._pending()
            except (AnalysisError, OSError):
                continue
            for entry in entries:
                if previous != owner:
                    _create(cursor, {'owner': owner}, replace=True)
                    previous = owner
                try:
                    action = queue._claim(entry)
                except (AnalysisError, OSError):
                    continue
                try:
                    queue._work(entry, action)
                except (AnalysisError, OSError):
                    if action == 'start':
                        # A step may have run. Yield the lease before any further dispatch.
                        raise
                    continue
                return True
        return False
