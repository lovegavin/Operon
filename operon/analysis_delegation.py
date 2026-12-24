"""Account-scoped handoff of docs/protocol/capsule.md plans."""

from __future__ import annotations

from contextlib import contextmanager
import os
import uuid

from .accounts import LIMIT_FIELDS, AccountsError
from .assets.plan import _exclusive as _asset_writer
from .engine.fs import FileLock
from .analysis import (AnalysisError, Workspace, _CAPSULE, _RUN, _RunStorage, _create, _digest,
                       _encode, _id, _local_paths, _publish, _read, _regular_file, _request_claim, _retire_cache,
                       _run_cache, _worker_lease)


def can_submit(quota, *, steps=1, plan_bytes=0, previously_collected=False):
    """Preflight a free compute allocation. The receiver reserves actual usage under lock."""
    if not isinstance(quota, dict) or quota.keys() != {'limits', 'usage'}:
        raise ValueError('Invalid compute allocation')
    limits, usage = quota['limits'], quota['usage']
    if (not isinstance(limits, dict) or limits.keys() != set(LIMIT_FIELDS)
            or not isinstance(usage, dict)
            or usage.keys() != {'stored_plan_bytes', 'accepted_runs', 'running', 'queued',
                                'reserved_steps', 'recorded_steps', 'interrupted_steps'}
            or any(type(n) is not int or not 0 <= n < 2**53 for n in (*limits.values(), *usage.values()))):
        raise ValueError('Invalid compute counters')
    used = usage['reserved_steps'] + usage['recorded_steps'] + usage['interrupted_steps']
    stored = usage['stored_plan_bytes']
    additional = 0 if previously_collected and stored >= plan_bytes else plan_bytes
    return (all(limits.values()) and usage['accepted_runs'] < limits['max_runs']
            and usage['running'] + usage['queued'] < limits['max_running']
            and used + steps <= limits['step_budget']
            and stored + additional <= limits['max_plan_bytes'])


def _entries(directory):
    try:
        if directory.is_symlink():
            raise AnalysisError('integrity_error', 'Unexpected link in compute records')
        return list(directory.iterdir())
    except FileNotFoundError:
        return []
    except OSError as exc:
        raise AnalysisError('integrity_error', 'Cannot inspect compute records') from exc


def _check_request(request, target):
    if not isinstance(request, dict) or request.keys() != {'target', 'capsule_id', 'run_id'}:
        raise AnalysisError('invalid_argument', 'Expected a single capsule run request')
    if request['target'] != target:
        raise AnalysisError('target_changed', 'Compute root or authorized account changed')
    return _id(_CAPSULE, request['capsule_id']), _id(_RUN, request['run_id'])


def _check_claim(base, request):
    """Do not reclassify existing execution evidence as a fresh submission."""
    run = request['run_id']
    claim = base / 'jobs' / run / 'claim.json'
    if claim.exists():
        return
    cache = _run_cache(base / 'cache' / run, _digest(request))
    result = base / 'capsules' / request['capsule_id'] / 'runs' / (run + '.json')
    pending = _RunStorage(base)._staging(run)
    if (cache.exists() or result.exists() or pending.exists()) and not claim.exists():
        raise AnalysisError('integrity_error', 'Missing worker claim for existing execution')


def _result_state(record):
    return 'cancelled' if record.get('error', {}).get('code') == 'cancelled' else record['status']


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

    def transfer(self, adapter, action, *, target, expected_root_id, expected_account,
                 capsule=None, run=None, request_id=None, confirmation=None):
        """Review locally first. Only an explicit, matching delegation can send a frozen plan."""
        from .root_remote import RemoteError

        if action == 'delegate' and (request_id is None) == (run is None):
            raise AnalysisError('invalid_argument', 'Provide a request_id or a pending run, but not both')
        if action in ('review', 'delegate'):
            review = self.workspace.preview(capsule, require_approved=True)
        else:
            # Reject unknown or mismatched local runs before contacting any service.
            previous = self._outgoing(run)
            destination = previous['target']
            if (destination.get('root_id'), destination.get('account')) != (expected_root_id, expected_account):
                raise AnalysisError('target_changed', 'This run belongs to another compute account')
        access = adapter.check(target, expected_root_id=expected_root_id, expected_account=expected_account)
        selected = {k: access[k] for k in ('name', 'root_id', 'account')}
        if action in ('review', 'delegate'):
            review.update(target=selected, signed_in=access['signed_in'], compute_granted=access['compute_granted'],
                          analysis_submission=False, quota=access['quota'], cost=access['cost'], sent=False)
        if not access.get('binding') or not access['compute_granted'] or access['cost'] != 0 or not access['quota']:
            if action == 'review':
                return review
            raise AnalysisError('permission_denied', 'Verify sign-in, compute permission and allocation')
        peer = {k: access[k] for k in ('root_id', 'account', 'binding')}
        if action in ('review', 'delegate'):
            quota = access['quota']
            graph, _, operators = self.workspace._verified(capsule)
            steps = len(graph['nodes'])
            pending, collected = self._history(capsule, peer, graph, operators)
            available = access['analysis_submission'] and can_submit(
                quota, steps=steps, plan_bytes=review['plan_bytes'], previously_collected=collected)
            # Bind confirmation to the frozen inputs and destination. Live occupancy varies on retries.
            approval = _digest([self.workspace.base.name, capsule, target, peer, quota['limits'], access['cost']])
            if action == 'review':
                review.update(steps=steps, analysis_submission=available)
                if collected:
                    review['previously_collected'] = True
                if pending:
                    review['pending_runs'] = pending
                if available:
                    review['confirmation'] = approval
                return review
            if confirmation != approval:
                raise AnalysisError('confirmation_required', 'Review this capsule and compute account again')
            retry = run is not None
            if run is None:
                run, retry = self._prepare(capsule, peer, request_id, allow_new=available)
            elif _id(_RUN, run) not in pending:
                raise AnalysisError('not_found', 'No pending run for this capsule and compute account')
            request = self.request(run, peer)
            if retry:
                # A missing local receipt says nothing about whether the peer accepted the plan.
                try:
                    status = adapter.compute(target, 'status', request, expected_limits=quota['limits'])
                except RemoteError as error:
                    if error.code != 'not_found':
                        raise
                    if not available:
                        raise AnalysisError('quota_exceeded', 'No capacity for a new run') from None
                else:
                    return {**status, 'target': selected}
            plan, _ = self.workspace._plan(capsule)
            status = adapter.compute(target, 'submit', request, plan, expected_limits=quota['limits'],
                                     previously_collected=collected)
        else:
            _check_request(previous, peer)
            try:
                status = adapter.compute(target, 'cancel' if action == 'cancel-remote' else 'status', previous)
            except RemoteError as error:
                if error.code != 'not_found':
                    raise
                raise AnalysisError('not_found', 'The remote root has no record of this run. Review the capsule '
                                     'and confirm a retry using the same pending run ID.') from None
        result = {**status, 'target': selected}
        if action == 'collect':
            result['collected'] = status['state'] in ('succeeded', 'failed', 'cancelled')
            if result['collected']:
                reply = adapter.compute(target, 'fetch', previous)
                self.collect(run, peer, reply, expected_state=status['state'])
        return result

    def prepare(self, capsule, target, request_id=None, *, allow_new=True):
        run, _ = self._prepare(capsule, target, request_id, allow_new=allow_new)
        return run

    def _prepare(self, capsule, target, request_id, *, allow_new):
        # The caller provides an explicitly approved destination, not a connection alias.
        if (not isinstance(target, dict) or target.keys() != {'root_id', 'account', 'binding'}
                or not all(isinstance(v, str) and v.strip() for v in target.values())):
            raise AnalysisError('invalid_argument', 'A verified compute account is required')
        target = dict(target)
        self.workspace._verified(capsule)
        claim = None
        if request_id is None:
            run = 'run_' + uuid.uuid4().hex
        else:
            # A lost first response must not create a second run on the executing root.
            with self.workspace._locked_request(request_id, ['delegate', capsule, target]) as (key, signature, claim):
                if claim:
                    if claim['capsule_id'] != capsule:
                        raise AnalysisError('integrity_error', 'Wrong outgoing capsule identity')
                    run = claim['run_id']
                else:
                    if not allow_new:
                        raise AnalysisError('quota_exceeded', 'No capacity for a new run')
                    run = 'run_' + uuid.uuid4().hex
                    job = self.workspace._request_directory(key)
                    _publish(job / 'claim.json', _request_claim(key, signature, capsule, run))
        request = {'target': target, 'capsule_id': capsule, 'run_id': run}
        path = self.directory / (run + '.json')
        _local_paths(self.directory, path)
        _publish(path, _stored(request))
        return run, claim is not None

    def _history(self, capsule, target, graph, operators):
        # No capsule identifiers go to the peer during review. Credit an existing plan
        # only after verifying a result collected from this exact compute account.
        runs = self.workspace.capsules / capsule / 'runs'
        _local_paths(self.directory, runs)
        pending, collected = [], False
        for path in _entries(self.directory):
            if path.suffix != '.json' or not _RUN.fullmatch(path.stem):
                continue
            request = self._outgoing(path.stem)
            if request['capsule_id'] != capsule or request['target'] != target:
                continue
            result = runs / path.name
            if not result.exists():
                pending.append(path.stem)
            elif not collected:
                self.workspace._verify_record(capsule, path.stem, graph, operators, self.workspace._published(result))
                collected = True
        return sorted(pending), collected

    def _outgoing(self, run):
        path = self.directory / (_id(_RUN, run) + '.json')
        _local_paths(self.directory, path)
        request = _load(path)
        if not isinstance(request.get('target'), dict):
            raise AnalysisError('integrity_error', 'Missing compute destination')
        _, stored = _check_request(request, request['target'])
        if stored != run:
            raise AnalysisError('integrity_error', 'Wrong outgoing run identity')
        return request

    def request(self, run, verified_target):
        request = self._outgoing(run)
        _check_request(request, verified_target)
        return request

    def submission(self, run, verified_target):
        request = self.request(run, verified_target)
        plan, _ = self.workspace._plan(request['capsule_id'])
        return request, plan

    def collect(self, run, verified_target, reply, *, expected_state=None):
        request = self.request(run, verified_target)
        if (not isinstance(reply, dict) or reply.keys() != {'request', 'envelope'}
                or reply['request'] != request):
            raise AnalysisError('integrity_error', 'Unexpected delegation reply')
        capsule = request['capsule_id']
        graph, _, operators = self.workspace._verified(capsule)
        obj = reply['envelope']
        try:
            record = self.workspace._verify_record(capsule, run, graph, operators, obj)
            if expected_state is not None and expected_state != _result_state(record):
                raise AnalysisError('integrity_error', 'Conflicting remote status and outcome')
            data = _encode(obj)
        except (ValueError, TypeError, RecursionError) as exc:
            raise AnalysisError('integrity_error', 'Invalid delegated outcome') from exc
        path = self.workspace.capsules / capsule / 'runs' / (run + '.json')
        lock = self.directory / 'collect.lock'
        _local_paths(self.directory, lock)
        with FileLock(lock, timeout=15):
            # A locally staged record belongs to a different execution.
            if self.workspace._staging(run).exists():
                raise AnalysisError('integrity_error', 'Run already has a local pending record')
            self._receive(path, data)
        return record if expected_state is not None else self.workspace._outcome(record)

    @staticmethod
    def _receive(path, data):
        # Stage beside the destination so a retry can finish the same atomic link.
        staged = path.with_suffix('.receiving')
        _local_paths(path.parent, path, staged)
        path.parent.mkdir(mode=0o700, exist_ok=True)

        def matches(file):
            _regular_file(file)
            if file.read_bytes() != data:
                raise AnalysisError('integrity_error', 'Conflicting delegated run record')

        resuming = staged.exists()
        if resuming:
            matches(staged)
        if path.exists():
            matches(path)
            if resuming:
                staged.unlink()
            return
        if not resuming:
            fd = os.open(staged, os.O_CREAT | os.O_EXCL | os.O_WRONLY | getattr(os, 'O_BINARY', 0), 0o600)
            try:
                with os.fdopen(fd, 'wb') as stream:
                    stream.write(data)
                    stream.flush()
                    os.fsync(stream.fileno())
            except OSError:
                staged.unlink(missing_ok=True)
                raise
        try:
            os.link(staged, path)
        except FileExistsError:
            matches(path)
        except OSError:
            # Leave a previous interrupted attempt intact if its retry also fails.
            if not resuming:
                matches(staged)
                staged.unlink()
            raise
        staged.unlink()


class Inbox:
    """Local worker for an explicitly granted account. Keep incoming plans out of authoring."""

    def __init__(self, accounts, root_id, session):
        self.accounts = accounts
        self.session = session
        if not isinstance(root_id, str) or not root_id.strip():
            raise AnalysisError('invalid_argument', 'Verified compute root required')
        self.target = self._authorized_target(root_id)
        self.directory = accounts.data_root / 'incoming' / self.target['binding']
        self._runs = _RunStorage(self.directory)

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

    @staticmethod
    def _snapshot(base, target, terminal):
        # Rebuild occupancy from the same durable records used for retries and recovery.
        # A plan can outlive a failed queue publication. Count its bytes exactly once.
        usage = dict(stored_plan_bytes=0, accepted_runs=0, running=0, queued=0,
                     reserved_steps=0, recorded_steps=0, interrupted_steps=0)
        plans, results = {}, set()
        pending = {item.stem for item in _entries(base / 'running') if item.suffix == '.pending'}
        for directory in _entries(base / 'capsules'):
            if directory.is_symlink() or not _CAPSULE.fullmatch(directory.name):
                raise AnalysisError('integrity_error', 'Unexpected incoming capsule directory')
            capsule = directory.name
            results.update((capsule, item.stem) for item in _entries(directory / 'runs')
                           if item.suffix == '.json')
            path = directory / 'plan.json'
            if not path.exists():
                continue
            plan = _read(path)
            graph, _, operators = Workspace._verify_plan(capsule, plan)
            plans[capsule] = graph, operators
            usage['stored_plan_bytes'] += len(_encode(plan))
        for job in _entries(base / 'jobs'):
            if job.is_symlink() or not _RUN.fullmatch(job.name):
                raise AnalysisError('integrity_error', 'Unexpected incoming job directory')
            path = job / 'request.json'
            claimed = (job / 'claim.json').exists()
            if not claimed and not path.exists():
                # A crash before the final link never published a runnable request.
                continue
            request = _load(path)
            capsule, run = _check_request(request, target)
            if run != job.name or capsule not in plans:
                raise AnalysisError('integrity_error', 'Invalid compute queue identity')
            usage['accepted_runs'] += 1
            graph, operators = plans[capsule]
            steps = len(graph['nodes'])
            if not claimed:
                _check_claim(base, request)
                usage['queued'] += 1
                usage['reserved_steps'] += steps
                continue
            pending.discard(run)
            results.discard((capsule, run))
            directory = base / 'capsules' / capsule
            obj = terminal(request, job, directory, verified=(graph, operators))
            if obj is None:
                if _read(job / 'claim.json') == {'action': 'cancel'}:
                    # Cancellation won before execution, even if its record is still pending.
                    continue
                usage['running'] += 1
                usage['reserved_steps'] += steps
            elif obj['record'].get('error', {}).get('code') == 'worker_interrupted':
                # Progress was lost. Do not grant a second budget for steps that may have run.
                usage['interrupted_steps'] += steps
            else:
                usage['recorded_steps'] += len(obj['record']['steps'])
        if results or pending:
            raise AnalysisError('integrity_error', 'Run records without matching claimed requests')
        return usage, plans

    @contextmanager
    def _allocation(self):
        binding = self.target['binding']
        with self.accounts._limits_lock(binding):
            self._check_access()
            yield self.accounts._compute_limits(binding)

    def usage(self):
        """Count retained plans, all accepted requests and execution steps, without pricing."""
        self._check_access()
        with self._allocation() as limits:
            usage, _ = self._snapshot(self.directory, self.target, self._terminal)
            self._check_access()
            return {'limits': limits, 'usage': usage, 'cost': None}

    def _reserve(self, limits, *, plan=None, steps=0, starting=False, immediate=False):
        if limits is None:
            raise AnalysisError('quota_unavailable', 'The owner must allocate compute resources')
        usage, plans = self._snapshot(self.directory, self.target, self._terminal)
        if plan is not None:
            usage['accepted_runs'] += 1
            if plan['capsule_id'] not in plans:
                usage['stored_plan_bytes'] += len(_encode(plan))
        if usage['stored_plan_bytes'] > limits['max_plan_bytes']:
            raise AnalysisError('quota_exceeded', 'Stored plan byte limit exceeded')
        if usage['accepted_runs'] > limits['max_runs']:
            raise AnalysisError('quota_exceeded', 'Total accepted run limit exceeded')
        # The HTTPS gateway dispatches on receipt. Reserve capacity for any prior pending dispatch.
        occupied = usage['running'] + (usage['queued'] + 1 if immediate else int(starting))
        if not limits['max_running'] or occupied > limits['max_running']:
            raise AnalysisError('quota_exceeded', 'Concurrent run limit reached')
        required = usage['recorded_steps'] + usage['interrupted_steps'] + usage['reserved_steps'] + steps
        if required > limits['step_budget']:
            raise AnalysisError('budget_exhausted', 'Insufficient operator steps remaining')
        self._check_access()

    def _cancelled(self, job, allocation):
        if (job / 'cancel.json').exists():
            return True
        try:
            self._check_access()
            if self.accounts._compute_limits(self.target['binding']) != allocation:
                # A reduction can freeze queued claims and stop active runs at a step boundary.
                with self._allocation() as limits:
                    self._reserve(limits)
        except (AccountsError, AnalysisError):
            # Stop at the next step boundary; keep the terminal record local.
            return True
        return False

    def _paths(self, request, *, new=False):
        self._check_access()
        capsule, run = _check_request(request, self.target)
        job = self.directory / 'jobs' / run
        if not new:
            if _load(job / 'request.json') != request:
                raise AnalysisError('request_conflict', 'Run already bound to another capsule')
            _check_claim(self.directory, request)
        return job, self.directory / 'capsules' / capsule

    def submit(self, request, plan, *, immediate=False):
        job, directory = self._paths(request, new=True)
        graph, _, _ = Workspace._verify_plan(request['capsule_id'], plan)
        if (job / 'request.json').exists():
            return self.status(request)
        with self._allocation() as limits:
            if not (job / 'request.json').exists():
                self._reserve(limits, plan=plan, steps=len(graph['nodes']), immediate=immediate)
                with _asset_writer(self.accounts.data_root):
                    _publish(directory / 'plan.json', plan)
                # Publish the queue entry last. Only an admitted plan can become runnable.
                self._check_access()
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
            state = _result_state(obj['record'])
        return {**request, 'state': state}

    def _terminal(self, request, job, directory, *, verified=None):
        capsule, run = request['capsule_id'], request['run_id']
        path = directory / 'runs' / (run + '.json')
        pending = self._runs._staging(run)
        _local_paths(directory, path.parent, path)
        if verified is None:
            graph, _, operators = Workspace._verify_plan(capsule, _read(directory / 'plan.json'))
            verified = graph, operators
        claim = _read(job / 'claim.json')
        if claim == {'action': 'cancel'}:
            if pending.exists():
                raise AnalysisError('integrity_error', 'Cancelled claim has an execution outcome')
            if not path.exists():
                error = {'code': 'cancelled', 'message': 'Cancelled before execution'}
                record = {'capsule_id': capsule, 'run_id': run, 'revision': _digest(verified[0]),
                          'status': 'failed', 'steps': [], 'error': error}
                _publish(path, {'record': record, 'sha256': _digest(record)})
        elif claim == {'action': 'execute'} and (not path.exists() or pending.exists()):
            with _worker_lease(job) as acquired:
                if acquired:
                    # A claimed run is never replayed. Recover only its verified outcome.
                    binding = _digest(request)
                    cache = self.directory / 'cache' / run
                    if pending.exists():
                        obj = self._runs._pending_outcome(pending, binding)
                        Workspace._verify_record(capsule, run, *verified, obj)
                        _retire_cache(cache, binding)
                        if not path.exists():
                            _publish(path, obj)
                        elif _encode(_read(path)) != _encode(obj):
                            raise AnalysisError('integrity_error', 'Published and pending run records disagree')
                        pending.unlink()
                    elif not path.exists():
                        _retire_cache(cache, binding)
                        Workspace._interrupted(path, capsule, run, _digest(verified[0]))
        return _published(request, job, directory, verified=verified)

    def cancel(self, request):
        job, _ = self._paths(request)
        if not _create(job / 'claim.json', {'action': 'cancel'}):
            if self.status(request)['state'] == 'started':
                _publish(job / 'cancel.json', {'requested': True})
        return self.status(request)

    def execute(self, request):
        self.dispatch(request)
        return self.status(request)

    def dispatch(self, request):
        """A background worker may publish a cancellation after its session has ended."""
        job, directory = self._paths(request)
        capsule, run = request['capsule_id'], request['run_id']
        verified = Workspace._verify_plan(capsule, _read(directory / 'plan.json'))
        with _worker_lease(job) as acquired:
            if acquired and not (job / 'claim.json').exists():
                cache = self.directory / 'cache' / run
                binding = _digest(request)
                environment = _run_cache(cache, binding, fresh=True)
                with self._allocation() as limits:
                    self._reserve(limits, starting=True)
                    try:
                        self._runs._check_destination(directory / 'runs' / (run + '.json'))
                    except (AnalysisError, OSError):
                        # Cancellation may have won while the execution claim was still open.
                        if (job / 'claim.json').exists():
                            return
                        raise
                    if not _create(job / 'claim.json', {'action': 'execute'}):
                        return
                obj = Workspace._execute(capsule, run, *verified, environment, data=self.accounts.data_root,
                                         cancelled=lambda: self._cancelled(job, limits))
                pending = self._runs._stage(cache, binding, obj)
                path = directory / 'runs' / (run + '.json')
                _local_paths(directory, path.parent, path)
                _publish(path, obj)
                if pending is not None:
                    pending.unlink()

    def fetch(self, request):
        job, directory = self._paths(request)
        obj = self._terminal(request, job, directory)
        if obj is None:
            raise AnalysisError('not_found', 'Run has no published result yet')
        self._check_access()
        return {'request': request, 'envelope': obj}


def _published(request, job, directory, *, verified):
    """Read an existing outcome without probing worker locks or recovering a claim."""
    capsule, run = request['capsule_id'], request['run_id']
    claim = _read(job / 'claim.json')
    if claim not in ({'action': 'cancel'}, {'action': 'execute'}):
        raise AnalysisError('integrity_error', 'Unknown worker claim')
    path = directory / 'runs' / (run + '.json')
    _local_paths(directory, path.parent, path)
    storage = _RunStorage(directory.parent.parent)
    pending = storage._staging(run)
    if claim['action'] == 'cancel' and pending.exists():
        raise AnalysisError('integrity_error', 'Cancelled claim has an execution outcome')
    if not path.exists():
        # Keep a full reservation until the worker or normal recovery publishes its outcome.
        return None
    obj = _read(path)
    if pending.exists():
        try:
            outcome = storage._pending_outcome(pending, _digest(request))
        except AnalysisError as exc:
            # The publishing worker may have just retired its temporary copy.
            if exc.code != 'not_found':
                raise
        else:
            if _encode(outcome) != _encode(obj):
                raise AnalysisError('integrity_error', 'Published and pending run records disagree')
    record = Workspace._verify_record(capsule, run, *verified, obj)
    if claim['action'] == 'cancel' and (record.get('error', {}).get('code') != 'cancelled' or record['steps']):
        raise AnalysisError('integrity_error', 'Inconsistent cancellation record')
    return obj


def compute_usage(accounts, root_id, username):
    """Read only the authenticated account's counters, never starting recovery or creating a lock."""
    try:
        binding = accounts.compute_binding(username, root_id)
        result = {'username': username, 'compute_granted': bool(binding), 'limits': None, 'usage': None,
                  'exceeded': None, 'cost': None, 'analysis_submission': False}
        if not binding:
            return result
        target = {'root_id': root_id, 'account': username, 'binding': binding}
        limits = accounts._compute_limits(binding)
        usage, _ = Inbox._snapshot(accounts.data_root / 'incoming' / binding, target, _published)
        if accounts.compute_binding(username, root_id) != binding or accounts._compute_limits(binding) != limits:
            raise AnalysisError('target_changed', 'Compute allocation changed')
    except (AnalysisError, AccountsError, OSError) as exc:
        raise AnalysisError('usage_unavailable', 'Cannot verify the current compute allocation') from exc
    result.update(limits=limits, usage=usage)
    if limits is not None:
        counts = {
            'max_plan_bytes': usage['stored_plan_bytes'], 'max_runs': usage['accepted_runs'],
            'max_running': usage['running'],
            'step_budget': usage['recorded_steps'] + usage['interrupted_steps'] + usage['reserved_steps'],
        }
        result['exceeded'] = [key for key, value in counts.items() if value > limits[key]]
    return result
