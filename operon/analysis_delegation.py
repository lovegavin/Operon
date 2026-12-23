"""Account-scoped handoff of docs/protocol/capsule.md plans; no network listener."""

from __future__ import annotations

from contextlib import contextmanager
import errno
import os
import shutil
import uuid

from .accounts import AccountsError
from .analysis import AnalysisError, Workspace, _CAPSULE, _RUN, _create, _digest, _id, _publish, _read


@contextmanager
def _worker_lease(job):
    """A separate non-reentrant handle per probe. Close releases the OS lock."""
    with (job / 'worker.lock').open('a+b') as handle:
        try:
            if os.name == 'nt':
                import msvcrt
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            if exc.errno not in (errno.EACCES, errno.EAGAIN):
                raise
            yield False
        else:
            yield True


def _clear_cache(path):
    # Only the lease holder can remove this run's private cache.
    try:
        shutil.rmtree(path)
    except FileNotFoundError:
        pass
    except OSError as exc:
        raise AnalysisError('cleanup_failed', 'Cannot remove the run environment cache') from exc


def _check_request(request, target):
    if not isinstance(request, dict) or request.keys() != {'target', 'capsule_id', 'run_id'}:
        raise AnalysisError('invalid_argument', 'Expected a single capsule run request')
    if request['target'] != target:
        raise AnalysisError('target_changed', 'Compute root or authorized account changed')
    return _id(_CAPSULE, request['capsule_id']), _id(_RUN, request['run_id'])


def _stored(request):
    return {'request': request, 'sha256': _digest(request)}


def _load(path):
    obj = _read(path)
    request = obj.get('request')
    if not isinstance(request, dict) or obj != _stored(request):
        raise AnalysisError('integrity_error', 'Damaged delegation request')
    return request


class Outbox:
    """Persist the intended destination and run before handing bytes to a transport."""

    def __init__(self, workspace: Workspace):
        self.workspace = workspace
        self.directory = workspace.base / 'outgoing'

    def prepare(self, capsule, target):
        # The caller provides an explicitly approved destination, not a connection alias.
        if (not isinstance(target, dict) or target.keys() != {'root_id', 'account', 'binding'}
                or not all(isinstance(v, str) and v.strip() for v in target.values())):
            raise AnalysisError('invalid_argument', 'A verified compute account is required')
        self.workspace._verified(capsule)
        run = 'run_' + uuid.uuid4().hex
        request = {'target': target, 'capsule_id': capsule, 'run_id': run}
        _publish(self.directory / (run + '.json'), _stored(request))
        return run

    def request(self, run, verified_target):
        request = _load(self.directory / (_id(_RUN, run) + '.json'))
        _, stored = _check_request(request, verified_target)
        if stored != run:
            raise AnalysisError('integrity_error', 'Wrong outgoing run identity')
        return request

    def submission(self, run, verified_target):
        request = self.request(run, verified_target)
        plan, _ = self.workspace._plan(request['capsule_id'])
        return request, plan

    def collect(self, run, verified_target, reply):
        request = self.request(run, verified_target)
        if (not isinstance(reply, dict) or reply.keys() != {'request', 'envelope'}
                or reply['request'] != request):
            raise AnalysisError('integrity_error', 'Unexpected delegation reply')
        capsule = request['capsule_id']
        graph, _, operators = self.workspace._verified(capsule)
        obj = reply['envelope']
        record = self.workspace._verify_record(capsule, run, graph, operators, obj)
        _publish(self.workspace.capsules / capsule / 'runs' / (run + '.json'), obj)
        return self.workspace._outcome(record)


class Inbox:
    """Local worker for an explicitly granted account. Keep incoming plans out of authoring."""

    def __init__(self, accounts, root_id, session):
        self.accounts = accounts
        self.session = session
        if not isinstance(root_id, str) or not root_id.strip():
            raise AnalysisError('invalid_argument', 'Verified compute root required')
        self.target = self._authorized_target(root_id)
        self.directory = accounts.data_root / 'incoming' / self.target['binding']

    def _authorized_target(self, root_id):
        user = self.accounts.verify_remote_session(self.session)['sub']
        binding = self.accounts.compute_binding(user, root_id)
        if not binding:
            raise AnalysisError('permission_denied', 'No compute grant for this account')
        # Recheck the session after resolving the account generation.
        if self.accounts.verify_remote_session(self.session)['sub'] != user:
            raise AnalysisError('permission_denied', 'Peer account changed')
        return {'root_id': root_id, 'account': user, 'binding': binding}

    def _check_access(self):
        target = self._authorized_target(self.target['root_id'])
        if target != self.target:
            raise AnalysisError('target_changed', 'Peer account changed')

    def _cancelled(self, job):
        if (job / 'cancel.json').exists():
            return True
        try:
            self._check_access()
        except (AccountsError, AnalysisError):
            # Stop at the next step boundary; keep the terminal record local.
            return True
        return False

    def _paths(self, request, *, new=False):
        self._check_access()
        capsule, run = _check_request(request, self.target)
        job = self.directory / 'jobs' / run
        if not new and _load(job / 'request.json') != request:
            raise AnalysisError('request_conflict', 'Run already bound to another capsule')
        return job, self.directory / 'capsules' / capsule

    def submit(self, request, plan):
        job, directory = self._paths(request, new=True)
        Workspace._verify_plan(request['capsule_id'], plan)
        if (job / 'request.json').exists():
            return self.status(request)
        self._check_access()
        _publish(directory / 'plan.json', plan)
        # Publish the queue entry last. Only an admitted plan can become runnable.
        _create(job / 'request.json', _stored(request))
        return self.status(request)

    def status(self, request):
        job, directory = self._paths(request)
        if not (job / 'claim.json').exists():
            return {**request, 'state': 'queued'}
        obj = self._terminal(request, job, directory)
        if obj is None:
            state = 'cancel_requested' if (job / 'cancel.json').exists() else 'started'
        else:
            record = obj['record']
            state = record['status']
            if record.get('error', {}).get('code') == 'cancelled':
                state = 'cancelled'
        return {**request, 'state': state}

    def _terminal(self, request, job, directory):
        capsule, run = request['capsule_id'], request['run_id']
        path = directory / 'runs' / (run + '.json')
        claim = _read(job / 'claim.json')
        if claim == {'action': 'cancel'}:
            error = {'code': 'cancelled', 'message': 'Cancelled before execution'}
        elif claim == {'action': 'execute'}:
            error = None
            if not path.exists():
                with _worker_lease(job) as acquired:
                    # Publication can race the first check. Never replay a claimed run.
                    if not path.exists():
                        if not acquired:
                            return None
                        _clear_cache(self.directory / 'cache' / run)
                        error = {'code': 'worker_interrupted',
                                 'message': 'Worker exited without a published result; execution progress unknown'}
        else:
            raise AnalysisError('integrity_error', 'Unknown worker claim')
        graph, _, operators = Workspace._verify_plan(capsule, _read(directory / 'plan.json'))
        if error:
            # The claim is immutable; concurrent recovery publishes identical bytes.
            record = {'capsule_id': capsule, 'run_id': run, 'revision': _digest(graph),
                      'status': 'failed', 'steps': [], 'error': error}
            _publish(path, {'record': record, 'sha256': _digest(record)})
        obj = _read(path)
        Workspace._verify_record(capsule, run, graph, operators, obj)
        return obj

    def cancel(self, request):
        job, _ = self._paths(request)
        if not _create(job / 'claim.json', {'action': 'cancel'}):
            if self.status(request)['state'] == 'started':
                _publish(job / 'cancel.json', {'requested': True})
        return self.status(request)

    def execute(self, request):
        job, directory = self._paths(request)
        capsule, run = request['capsule_id'], request['run_id']
        verified = Workspace._verify_plan(capsule, _read(directory / 'plan.json'))
        with _worker_lease(job) as acquired:
            if acquired and _create(job / 'claim.json', {'action': 'execute'}):
                cache = self.directory / 'cache' / run
                obj = Workspace._execute(capsule, run, *verified, cache, data=self.accounts.data_root,
                                         cancelled=lambda: self._cancelled(job))
                _clear_cache(cache)
                _publish(directory / 'runs' / (run + '.json'), obj)
        return self.status(request)

    def fetch(self, request):
        job, directory = self._paths(request)
        obj = self._terminal(request, job, directory)
        if obj is None:
            raise AnalysisError('not_found', 'Run has no published result yet')
        self._check_access()
        return {'request': request, 'envelope': obj}
