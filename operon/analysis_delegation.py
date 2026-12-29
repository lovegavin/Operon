"""Account-scoped handoff of docs/protocol/capsule.md plans."""

from __future__ import annotations

from collections import OrderedDict
from contextlib import contextmanager
from threading import Lock
import hashlib
import os
import time
import uuid

from .accounts import LIMIT_FIELDS, USERNAME_PATTERN, AccountsError
from .assets import blob_store
from .assets.plan import _exclusive as _asset_writer
from .capsules.frozen import ASSET_PLAN, historical
from .engine.fs import FileLock
from .nodes import placement_fields
from .analysis import (AnalysisError, Workspace, MAX_ANALYSIS_NODES, _CAPSULE, _REVISION, _RUN, _RunStorage, _create, _digest,
                       _encode, _id, _local_paths, _missing_execution_evidence, _publish, _read, _regular_file,
                       _request_claim, _retire_cache, _retention, _run_cache, _worker_lease)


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
    fields = {'target', 'capsule_id', 'run_id'}
    if (not isinstance(request, dict) or not fields <= request.keys() <= fields | {'resume', 'retain_forms'}
            or ('retain_forms' in request and request['retain_forms'] is not True)):
        raise AnalysisError('invalid_argument', 'Expected a single capsule run request')
    if request['target'] != target:
        raise AnalysisError('target_changed', 'Compute root or authorized account changed')
    if 'resume' in request:
        source = request['resume']
        if (not isinstance(source, dict) or source.keys() != {'run_id', 'sha256', 'count'}
                or type(source['count']) is not int or not 1 <= source['count'] <= MAX_ANALYSIS_NODES
                or source['run_id'] == request['run_id']):
            raise AnalysisError('invalid_argument', 'Expected a distinct source run and completed steps')
        _id(_RUN, source['run_id'])
        _id(_REVISION, source['sha256'])
    return _id(_CAPSULE, request['capsule_id']), _id(_RUN, request['run_id'])


def _valid_progress(value, request, graph=None):
    if (not isinstance(value, dict) or value.keys() != {'completed', 'total', 'current', 'operator', 'reused'}
            or any(type(value[key]) is not int for key in ('completed', 'total', 'reused'))):
        return False
    done, total = value['completed'], value['total']
    if (not 0 <= value['reused'] <= done <= total <= MAX_ANALYSIS_NODES or not total
            or (graph is not None and total != len(graph['nodes']))
            or value['reused'] != request.get('resume', {}).get('count', 0)):
        return False
    if value['current'] is None:
        return done > 0 and value['operator'] is None
    from .graphs.bindings import _identity, operator_ref

    try:
        if operator_ref(_identity(value['operator'])) != value['operator']:
            return False
    except (ValueError, TypeError, KeyError):
        return False
    return (done < total and type(value['current']) is int and value['current'] == done + 1
            and (graph is None or value['operator'] == graph['nodes'][done]['operator']))


def _check_claim(base, request):
    """Do not reclassify existing execution evidence as a fresh submission."""
    run = request['run_id']
    claim = base / 'jobs' / run / 'claim.json'
    if claim.exists():
        return
    cache = _run_cache(base / 'cache' / run, _digest(request))
    result = base / 'capsules' / request['capsule_id'] / 'runs' / (run + '.json')
    storage = _RunStorage(base)
    if ((cache.exists() or result.exists() or storage._staging(run).exists() or storage._progress(run).exists()
         or _was_published(claim.parent, request))
            and not claim.exists()):
        raise AnalysisError('integrity_error', 'Missing worker claim for existing execution')


def _result_state(record):
    return 'cancelled' if record.get('error', {}).get('code') == 'cancelled' else record['status']


def _asset_failure(record, plan):
    # Only a locally verified record identifies why preparation failed.
    if record.get('error', {}).get('reason') == 'asset_not_found' and ASSET_PLAN in plan['manifest']:
        return {'reason': 'asset_not_found', 'asset_plan_sha256': plan['manifest'][ASSET_PLAN]}
    return {}


def _check_checkpoint_binding(record, request):
    if 'checkpoint_sha256' in record and record['checkpoint_scope'] != _digest(request['target']['binding']):
        raise AnalysisError('integrity_error', 'Checkpoint belongs to another compute account')


def _stored(request, *, bind_retention=True):
    # The wire request omits a false choice. Persist the actual choice on both
    # roots so an old outcome cannot stand in for a new run (docs/protocol/capsule-run.md).
    if not bind_retention:
        return {'request': request, 'sha256': _digest(request)}
    binding = {'request': request, 'retain_forms': request.get('retain_forms', False)}
    return {**binding, 'sha256': _digest(binding)}


def _load(path, *, require_unbound=False):
    obj = _read(path)
    request = obj.get('request')
    bound = 'retain_forms' in obj
    if (not isinstance(request, dict) or (bound and type(obj['retain_forms']) is not bool)
            or obj != _stored(request, bind_retention=bound)):
        raise AnalysisError('integrity_error', 'Damaged delegation request')
    if bound and require_unbound:
        raise AnalysisError('integrity_error', 'Missing execution evidence for this delegation')
    return request


def _check_historical_request(storage, record, request):
    """Only an original delegation receipt can accompany an older result."""
    run = record['run_id']
    if isinstance(storage, Workspace):
        if 'retain_forms' in (Outbox(storage)._submission_receipt(request) or {}):
            raise AnalysisError('integrity_error', 'Missing execution evidence for this submission')
        path = storage.base / 'outgoing' / (run + '.json')
    else:
        path = storage.base / 'jobs' / run / 'request.json'
    _local_paths(path.parent.parent, path.parent, path)
    saved = _load(path, require_unbound=True)
    if _encode(saved) != _encode(request):
        raise AnalysisError('integrity_error', 'Inconsistent historical delegation request')


class Outbox:
    """Persist the intended destination and run before handing bytes to a transport."""

    def __init__(self, workspace: Workspace):
        self.workspace = workspace
        self.directory = workspace.base / 'outgoing'

    def transfer(self, adapter, action, *, target, expected_root_id, expected_account,
                 capsule=None, run=None, request_id=None, confirmation=None, resume_from=None, retain_forms=False):
        """Review locally first. Only an explicit, matching delegation can send a frozen plan."""
        from .root_remote import RemoteError

        retention = _retention(retain_forms)
        if retention and action not in ('review', 'delegate'):
            raise AnalysisError('invalid_argument', 'Existing run options cannot be changed')
        if action == 'request_assets' and any(v is not None for v in (capsule, confirmation, request_id, resume_from)):
            raise AnalysisError('invalid_argument', 'Select only an existing delegated run')
        if action == 'delegate' and (request_id is None) == (run is None):
            raise AnalysisError('invalid_argument', 'Provide a request_id or a pending run, but not both')
        if action in ('review', 'delegate'):
            review = self.workspace.preview(capsule, require_approved=True)
            review.update(retention)
        else:
            # Reject unknown or mismatched local runs before contacting any service.
            request = self._outgoing(run)
            destination = request['target']
            if (destination.get('root_id'), destination.get('account')) != (expected_root_id, expected_account):
                raise AnalysisError('target_changed', 'This run belongs to another compute account')
            if action == 'collect':
                return self._collect_remote(adapter, target, request)
            if action == 'request_assets':
                digest = self._asset_request_digest(request)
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
            verified = self.workspace._verified(capsule)
            graph, _, operators = verified
            resume = self._source(capsule, peer, verified, resume_from, retain_forms=retain_forms)
            steps = len(graph['nodes']) - (resume['count'] if resume else 0)
            pending, collected = self._history(capsule, peer, graph, operators, resume, retain_forms=retain_forms)
            available = (access['analysis_submission'] or steps == 0) and can_submit(
                quota, steps=steps, plan_bytes=review['plan_bytes'], previously_collected=collected)
            # Bind confirmation to the frozen inputs and destination. Live occupancy varies on retries.
            selection = [self.workspace.base.name, capsule, target, peer, quota['limits'], access['cost']]
            if resume:
                selection.append(resume)
                review.update(resume_from=resume_from, reused_steps=resume['count'])
            if retention:
                selection.append(retention)
            approval = _digest(selection)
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
                run, retry = self._prepare(capsule, peer, request_id, allow_new=available, resume=resume,
                                           retain_forms=retain_forms)
            elif _id(_RUN, run) not in pending:
                raise AnalysisError('not_found', 'No pending run for this capsule and compute account')
            request = self.request(run, peer)
            if request.get('resume') != resume or request.get('retain_forms', False) is not retain_forms:
                raise AnalysisError('request_conflict', 'Retry must keep the original source and run options')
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
                    return {**self._observe(request, status), 'target': selected}
            plan, _ = self.workspace._plan(capsule)
            status = adapter.compute(target, 'submit', request, plan, expected_limits=quota['limits'],
                                     previously_collected=collected)
        else:
            _check_request(request, peer)
            if action == 'request_assets':
                reply = adapter.compute(target, 'request_assets', request)
                expected = {'request': request, 'asset_plan_sha256': digest, 'submitted': True}
                if _encode(reply) != _encode(expected):
                    raise AnalysisError('integrity_error', 'Unexpected asset request receipt')
                return {'target': selected, 'capsule_id': request['capsule_id'], 'run_id': run,
                        'asset_plan_sha256': digest, 'submitted': True}
            status = self._query(adapter, target, 'cancel' if action == 'cancel-remote' else 'status', request)
        return {**self._observe(request, status), 'target': selected}

    @staticmethod
    def _query(adapter, target, method, request):
        from .root_remote import RemoteError

        try:
            return adapter.compute(target, method, request)
        except RemoteError as error:
            if error.code != 'not_found':
                raise
            raise AnalysisError('not_found', 'The remote root has no record of this run. Review the capsule '
                                 'and confirm a retry using the same pending run ID.') from None

    def _collect_remote(self, adapter, target, request):
        from .root_remote import ComputeAccessError

        # Each transport call verifies the saved destination and current grant independently.
        try:
            status = self._query(adapter, target, 'status', request)
        except ComputeAccessError as error:
            if error.code == 'permission_denied':
                raise AnalysisError('permission_denied', 'Verify sign-in, compute permission and allocation') from None
            if error.code == 'remote_target_changed':
                raise AnalysisError('target_changed', 'Compute root or authorized account changed') from None
            raise
        peer = request['target']
        selected = {'name': target, 'root_id': peer['root_id'], 'account': peer['account']}
        result = {**self._observe(request, status), 'target': selected}
        terminal = ('succeeded', 'failed', 'cancelled')
        result['collected'] = result['state'] in terminal
        if status['state'] in terminal:
            reply = adapter.compute(target, 'fetch', request)
            record = self.collect(request['run_id'], peer, reply, expected_state=status['state'],
                                  expected_placement=placement_fields(status))
            if 'reason' in record.get('error', {}):
                result.update(_asset_failure(record, self.workspace._plan(request['capsule_id'], history=True)[0]))
        return result

    def _asset_request_digest(self, request):
        capsule, run = request['capsule_id'], request['run_id']
        plan, verified = self.workspace._plan(capsule)
        path = self.workspace.capsules / capsule / 'runs' / (run + '.json')
        _local_paths(path.parent, path)
        obj = self.workspace._published(path)
        record = Workspace._verify_record(capsule, run, verified[0], verified[2], obj)
        self.workspace._verify_reuse(record, verified[0], verified[2], request)
        if 'resume' in request:
            prior = self._source(capsule, request['target'], verified, request['resume']['run_id'],
                                 retain_forms=request.get('retain_forms', False))
            if prior != request['resume']:
                raise AnalysisError('resume_unavailable', 'Original source changed')
        failure = _asset_failure(record, plan)
        if not failure:
            raise AnalysisError('asset_request_unavailable', 'No collected missing asset failure')
        return failure['asset_plan_sha256']

    def _source(self, capsule, peer, verified, resume_from, *, retain_forms=False):
        if resume_from is None:
            return None
        try:
            prior = self.request(resume_from, peer)
        except AnalysisError as exc:
            if exc.code != 'not_found':
                raise
            raise AnalysisError('resume_unavailable', 'No matching outgoing run') from exc
        if prior['capsule_id'] != capsule:
            raise AnalysisError('resume_unavailable', 'Source run belongs to another capsule')
        return self.workspace._resume(capsule, resume_from, verified, scope=peer['binding'], retain_forms=retain_forms)

    def prepare(self, capsule, target, request_id=None, *, allow_new=True, resume_from=None, retain_forms=False):
        _retention(retain_forms)
        resume = self._source(capsule, target, self.workspace._verified(capsule), resume_from,
                              retain_forms=retain_forms)
        run, _ = self._prepare(capsule, target, request_id, allow_new=allow_new, resume=resume,
                               retain_forms=retain_forms)
        return run

    def _submission_path(self, run):
        path = self.workspace.base / 'queue' / (_id(_RUN, run) + '.submitted')
        _local_paths(self.workspace.base.parent, self.workspace.base, path.parent, path)
        return path

    def _submission_stamp(self, request, stamp, *, bind_retention=True):
        identity = [self.workspace.base.name, request, stamp]
        if not bind_retention:
            return {'submitted': stamp, 'sha256': _digest(identity)}
        choice = request.get('retain_forms', False)
        return {'submitted': stamp, 'retain_forms': choice, 'sha256': _digest([*identity, choice])}

    def _submitted(self, request):
        receipt = self._submission_receipt(request)
        return receipt['submitted'] if receipt else None

    def _submission_receipt(self, request):
        path = self._submission_path(request['run_id'])
        if not path.exists():
            return None  # Historical requests have no reliable clock reading.
        obj = _read(path)
        stamp = obj.get('submitted')
        bound = 'retain_forms' in obj
        if (type(stamp) is not int or not 0 < stamp < 2**63
                or (bound and type(obj['retain_forms']) is not bool)
                or obj != self._submission_stamp(request, stamp, bind_retention=bound)):
            raise AnalysisError('integrity_error', 'Damaged delegation submission time')
        return obj

    def _prepare(self, capsule, target, request_id, *, allow_new, resume=None, retain_forms=False):
        # The caller provides an explicitly approved destination, not a connection alias.
        if (not isinstance(target, dict) or target.keys() != {'root_id', 'account', 'binding'}
                or not all(isinstance(v, str) and v.strip() for v in target.values())):
            raise AnalysisError('invalid_argument', 'A verified compute account is required')
        target = dict(target)
        self.workspace._verified(capsule)
        retention = _retention(retain_forms)
        request = {'target': target, 'capsule_id': capsule, **retention}
        if resume:
            request['resume'] = resume

        def reserve():
            # Bind the initiator's first submission time before publishing the claim.
            # Neither retries nor the peer can change it; the wire request stays identical.
            run = 'run_' + uuid.uuid4().hex
            _publish(self._submission_path(run), self._submission_stamp(dict(request, run_id=run), time.time_ns()))
            return run

        claim = None
        if request_id is None:
            run = reserve()
        else:
            # A lost first response must not create a second run on the executing root.
            arguments = ['delegate', capsule, target]
            if resume:
                arguments.append(resume)
            if retention:
                arguments.append(retention)
            with self.workspace._locked_request(request_id, arguments) as (key, signature, claim):
                if claim:
                    if claim['capsule_id'] != capsule or claim.get('retain_forms', False) is not retain_forms:
                        raise AnalysisError('integrity_error', 'Wrong outgoing capsule or run options')
                    run = claim['run_id']
                else:
                    if not allow_new:
                        raise AnalysisError('quota_exceeded', 'No capacity for a new run')
                    run = reserve()
                    job = self.workspace._request_directory(key)
                    _publish(job / 'claim.json', _request_claim(key, signature, capsule, run, **retention))
        request['run_id'] = run
        path = self.directory / (run + '.json')
        _local_paths(self.directory, path)
        if claim is not None and path.exists():
            # A retry may refer to an earlier receipt. Never upgrade it in place.
            if _encode(_load(path)) != _encode(request):
                raise AnalysisError('integrity_error', 'Wrong outgoing request')
        else:
            # Recreate a lost outgoing receipt with the original binding, even after restart.
            bound = claim is None or 'retain_forms' in (self._submission_receipt(request) or {})
            _publish(path, _stored(request, bind_retention=bound))
        return run, claim is not None

    def _history(self, capsule, target, graph, operators, resume=None, *, retain_forms=False):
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
                if request.get('resume') == resume and request.get('retain_forms', False) is retain_forms:
                    pending.append(path.stem)
            elif not collected:
                record = self.workspace._verify_record(capsule, path.stem, graph, operators,
                                                       self.workspace._published(result))
                self.workspace._verify_reuse(record, graph, operators, request)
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

    @staticmethod
    def _progress_receipt(request, state, value, placement):
        binding = [request, state, value]
        if placement:
            binding.append(placement)
        return {'state': state, 'progress': value, **placement, 'sha256': _digest(binding)}

    @staticmethod
    def _read_progress(path, request, graph):
        if not path.exists():
            return None, None, {}
        saved = _read(path)
        state, value = saved.get('state'), saved.get('progress')
        try:
            placement = placement_fields(saved)
        except ValueError as exc:
            raise AnalysisError('integrity_error', 'Damaged remote placement') from exc
        if (state not in ('started', 'cancel_requested') or (value is not None and not _valid_progress(value, request, graph))
                or saved != Outbox._progress_receipt(request, state, value, placement)):
            raise AnalysisError('integrity_error', 'Damaged remote progress')
        return state, value, placement

    def _observe(self, request, status):
        """Retain only verified progress counters, serialized with terminal publication."""
        if (('retain_forms' in status) != ('retain_forms' in request)
                or status.get('retain_forms') is not request.get('retain_forms')):
            raise AnalysisError('integrity_error', 'Unexpected Form retention in remote receipt')
        run, capsule = request['run_id'], request['capsule_id']
        path = self.directory / (run + '.progress')
        lock = self.directory / 'collect.lock'
        result = self.workspace.capsules / capsule / 'runs' / (run + '.json')
        _local_paths(self.directory, lock, path, result.parent.parent, result.parent, result)
        with FileLock(lock, timeout=15):
            state = status['state']
            published = result.exists()
            if not published and (state in ('succeeded', 'failed', 'cancelled')
                                  or (state == 'queued' and not path.exists())):
                return status
            plan, (graph, _, operators) = self.workspace._plan(capsule, history=published)
            if published:
                record = self.workspace._verify_record(capsule, run, graph, operators, self.workspace._published(result))
                self.workspace._verify_reuse(record, graph, operators, request)
                _check_checkpoint_binding(record, request)
                return {**request, 'state': _result_state(record), **placement_fields(record), **_asset_failure(record, plan)}
            value = status.get('progress')
            if 'progress' in status and not _valid_progress(value, request, graph):
                raise AnalysisError('integrity_error', 'Invalid remote progress')
            previous, prior, prior_placement = self._read_progress(path, request, graph)
            placement = placement_fields(status) or prior_placement
            if prior_placement and placement != prior_placement:
                raise AnalysisError('integrity_error', 'Compute node changed during execution')
            if previous == 'cancel_requested' or state == 'queued':
                state = previous
            if prior is not None and (value is None or value['completed'] < prior['completed']
                                      or (value['completed'] == prior['completed'] and prior['current'] is not None)):
                value = prior
            if (state, value, placement) != (previous, prior, prior_placement):
                saved = self._progress_receipt(request, state, value, placement)
                _create(path, saved, replace=True)
            return {**request, 'state': state, **placement, **({'progress': value} if value is not None else {})}

    def collect(self, run, verified_target, reply, *, expected_state=None, expected_placement=None):
        request = self.request(run, verified_target)
        capsule = request['capsule_id']
        plan, verified = self.workspace._plan(capsule, history=True)
        graph, _, operators = verified
        try:
            if (not isinstance(reply, dict) or reply.keys() != {'request', 'envelope'}
                    or _encode(reply['request']) != _encode(request)):
                raise AnalysisError('integrity_error', 'Unexpected delegation reply')
            obj = reply['envelope']
            record = self.workspace._verify_record(capsule, run, graph, operators, obj)
            self.workspace._verify_reuse(record, graph, operators, request)
            if 'checkpoint_sha256' in record:
                if historical(plan, graph, operators):
                    _check_checkpoint_binding(record, request)
                else:
                    self.workspace._resume(capsule, run, verified, scope=verified_target['binding'], obj=obj,
                                           retain_forms=request.get('retain_forms', False))
            if expected_state is not None and expected_state != _result_state(record):
                raise AnalysisError('integrity_error', 'Conflicting remote status and outcome')
            if expected_placement is not None and expected_placement != placement_fields(record):
                raise AnalysisError('integrity_error', 'Conflicting remote compute node and outcome')
            data = _encode(obj)
        except (ValueError, TypeError, RecursionError) as exc:
            raise AnalysisError('integrity_error', 'Invalid delegated outcome') from exc
        path = self.workspace.capsules / capsule / 'runs' / (run + '.json')
        lock = self.directory / 'collect.lock'
        _local_paths(self.directory, lock)
        with FileLock(lock, timeout=15):
            # A locally staged record belongs to a different execution.
            if self.workspace._staging(run).exists() or self.workspace._progress(run).exists():
                raise AnalysisError('integrity_error', 'Run already has a local pending record')
            progress = self.directory / (run + '.progress')
            _local_paths(progress)
            _, value, placement = self._read_progress(progress, request, graph)
            if placement and placement != placement_fields(record):
                raise AnalysisError('integrity_error', 'Terminal compute node contradicts progress')
            if value is not None and value['completed'] > sum(s['status'] == 'succeeded' for s in record['steps']):
                raise AnalysisError('integrity_error', 'Terminal record contradicts progress')
            self._receive(path, data)
            progress.unlink(missing_ok=True)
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


def _remaining(base, request, verified):
    """Reserve only verified work left on this particular receiving account."""
    steps = len(verified[0]['nodes'])
    resume = request.get('resume')
    if not resume:
        return steps
    capsule, source = request['capsule_id'], resume['run_id']
    job = base / 'jobs' / source
    _local_paths(base, job.parent, job)
    try:
        original = _load(job / 'request.json')
        if (_check_request(original, request['target']) != (capsule, source)
                or _read(job / 'claim.json') != {'action': 'execute'}
                or _RunStorage(base)._resume(capsule, source, verified, request=original,
                                             retain_forms=request.get('retain_forms', False)) != resume):
            raise AnalysisError('resume_unavailable', 'Cannot verify the selected source on this root')
    except AnalysisError as exc:
        if exc.code != 'not_found':
            raise
        raise AnalysisError('resume_unavailable', 'Source run not found on this root') from exc
    return steps - resume['count']


def _early_failure(request, claim):
    if claim == {'action': 'execute'}:
        return None
    if claim == {'action': 'cancel'}:
        return {'code': 'cancelled', 'message': 'Cancelled before execution'}
    if claim == {'action': 'resume_unavailable'} and 'resume' in request:
        return {'code': 'resume_unavailable', 'message': 'Cannot verify prior checkpoint before execution'}
    raise AnalysisError('integrity_error', 'Unknown worker claim')


def _was_published(job, request):
    """A finished request cannot become a new interruption (docs/protocol/capsule-run.md)."""
    receipt = job / 'published.json'
    _local_paths(job.parent, job, receipt)
    if receipt.exists():
        if _read(receipt) != {'request_sha256': _digest(request)}:
            raise AnalysisError('integrity_error', 'Publication belongs to another request')
        return True
    return (job / 'asset-request.json').exists()


def _check_unpublished(job, request):
    if _was_published(job, request):
        raise AnalysisError('integrity_error', 'Previously published run record is missing')
    # Earlier receivers left no separate receipt. A child could only be admitted
    # after verifying this exact parent on this account. Scan only on recovery.
    for child in _entries(job.parent):
        if child == job:
            continue
        _local_paths(child)
        path = child / 'request.json'
        if not path.exists():
            continue
        other = _load(path)
        capsule, run = _check_request(other, request['target'])
        if run != child.name:
            raise AnalysisError('integrity_error', 'Invalid compute queue identity')
        if capsule == request['capsule_id'] and other.get('resume', {}).get('run_id') == request['run_id']:
            raise AnalysisError('integrity_error', 'Previously published source run is missing')


def _publish_outcome(job, request, path, obj):
    _publish(path, obj)
    # Do not mark a failed first publication as finished. Keep staging until both links exist.
    _publish(job / 'published.json', {'request_sha256': _digest(request)})


# A read-only quota poll may count an already verified success under docs/protocol/capsule-run.md.
# Keep only request and envelope digests. Never reuse permission, an execution result or a checkpoint.
_COUNTED = OrderedDict()
_COUNTED_LOCK = Lock()
_COUNTED_LIMIT = 1024


def _same_completion(base, job, directory, key):
    with _COUNTED_LOCK:
        digest = _COUNTED.get(key)
    if digest is None:
        return False
    run = job.name
    storage = _RunStorage(base)
    if (storage._staging(run).exists() or storage._progress(run).exists()
            or _read(job / 'claim.json') != {'action': 'execute'}):
        return False
    path = directory / 'runs' / (run + '.json')
    _local_paths(directory, path.parent, path)
    try:
        _regular_file(path)
        with path.open('rb') as stream:
            return hashlib.file_digest(stream, 'sha256').hexdigest() == digest
    except FileNotFoundError:
        return False


def _remember_completion(key, digest):
    with _COUNTED_LOCK:
        _COUNTED[key] = digest
        _COUNTED.move_to_end(key)
        if len(_COUNTED) > _COUNTED_LIMIT:
            _COUNTED.popitem(last=False)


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
        plans, results, archived = {}, set(), set()
        pending = {item.stem for item in _entries(base / 'running') if item.suffix in ('.pending', '.progress')}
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
            plans[capsule] = Workspace._verify_plan(capsule, plan, history=True)
            if historical(plan, plans[capsule][0], plans[capsule][2]):
                archived.add(capsule)
            usage['stored_plan_bytes'] += len(_encode(plan))
        jobs, sources = {}, set()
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
            jobs[capsule, run] = job, request, claimed
            if 'resume' in request:
                sources.add((capsule, request['resume']['run_id']))
        for source in sources:
            if source not in jobs or _read(jobs[source][0] / 'claim.json') != {'action': 'execute'}:
                raise AnalysisError('integrity_error', 'Missing original execution claim')
        usage['accepted_runs'] = len(jobs)
        for (capsule, run), (job, request, claimed) in jobs.items():
            verified = plans[capsule]
            # A reservation was verified at admission. Counting it neither grants
            # reuse nor requires the original checkpoint to remain available.
            steps = len(verified[0]['nodes']) - request.get('resume', {}).get('count', 0)
            if steps < 0:
                raise AnalysisError('integrity_error', 'Invalid reserved step count')
            if not claimed:
                _check_claim(base, request)
                # Read-only history has no dispatchable work (docs/protocol/capsule-run.md).
                if capsule not in archived:
                    usage['queued'] += 1
                    usage['reserved_steps'] += steps
                continue
            pending.discard(run)
            results.discard((capsule, run))
            directory = base / 'capsules' / capsule
            # An admitted child proves its parent had a published outcome. Never
            # replace a lost parent with a newly synthesized interruption.
            missing = (not (directory / 'runs' / (run + '.json')).exists() and _was_published(job, request))
            read_only = capsule in archived or (capsule, run) in sources or missing
            if terminal is _published and not read_only and 'resume' not in request:
                key = _digest([str(base), request])
                if _same_completion(base, job, directory, key):
                    usage['recorded_steps'] += steps
                    continue
                obj = _published(request, job, directory, verified=verified, quota_key=key)
            else:
                read = _published if read_only else terminal
                obj = read(request, job, directory, verified=verified)
            if obj is None and _early_failure(request, _read(job / 'claim.json')):
                # No execution can start, even if its record is still pending.
                continue
            record = obj['record'] if obj else None
            interrupted = record is not None and record.get('error', {}).get('code') == 'worker_interrupted'
            if capsule not in archived and (record is None or interrupted or record['steps']):
                steps = _remaining(base, request, verified)
            if interrupted or (record is None and read_only):
                # This claim cannot run again, but it may have spent its full budget.
                usage['interrupted_steps'] += steps
            elif record is None:
                usage['running'] += 1
                usage['reserved_steps'] += steps
            else:
                usage['recorded_steps'] += len(record['steps']) - record.get('reused_steps', 0)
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
            if _encode(_load(job / 'request.json')) != _encode(request):
                raise AnalysisError('request_conflict', 'Run already bound to another capsule')
            _check_claim(self.directory, request)
        return job, self.directory / 'capsules' / capsule

    def submit(self, request, plan, *, immediate=False):
        job, directory = self._paths(request, new=True)
        verified = Workspace._verify_plan(request['capsule_id'], plan)
        if (job / 'request.json').exists():
            return self.status(request)
        with self._allocation() as limits:
            if not (job / 'request.json').exists():
                steps = _remaining(self.directory, request, verified)
                self._reserve(limits, plan=plan, steps=steps, immediate=immediate)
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
        capsule, run = request['capsule_id'], request['run_id']
        obj, verified = self._read_outcome(request, job, directory)
        if obj is not None:
            return {**request, 'state': _result_state(obj['record']), **placement_fields(obj['record'])}
        state = 'cancel_requested' if (job / 'cancel.json').exists() else 'started'
        progress = self._runs._live(capsule, run, verified[0], verified[2], request)
        return {**request, 'state': state, **(progress or {})}

    def _read_outcome(self, request, job, directory):
        plan = _read(directory / 'plan.json')
        verified = Workspace._verify_plan(request['capsule_id'], plan, history=True)
        if historical(plan, verified[0], verified[2]):
            # An old claim must never be recovered or promoted from pending storage.
            obj = _published(request, job, directory, verified=verified)
            if obj is None:
                raise AnalysisError('invalid_plan', 'Archived run has no published outcome')
            return obj, verified
        return self._terminal(request, job, directory, verified=verified), verified

    def _terminal(self, request, job, directory, *, verified):
        capsule, run = request['capsule_id'], request['run_id']
        path = directory / 'runs' / (run + '.json')
        pending = self._runs._staging(run)
        _local_paths(directory, path.parent, path)
        graph, _, operators = verified
        progress = self._runs._progress(run)
        claim = _read(job / 'claim.json')
        error = _early_failure(request, claim)
        if error:
            if pending.exists() or progress.exists():
                raise AnalysisError('integrity_error', 'Unstarted claim has an execution outcome')
            if not path.exists() and not _was_published(job, request):
                failure = {'status': 'failed', 'steps': [], 'error': error}
                obj = self._runs._envelope(capsule, run, _digest(graph), failure, request.get('resume'),
                                           retain_forms=request.get('retain_forms', False))
                _publish_outcome(job, request, path, obj)
        elif claim == {'action': 'execute'} and (not path.exists() or pending.exists() or progress.exists()):
            with _worker_lease(job) as acquired:
                if acquired:
                    # A claimed run is never replayed. Recover only its verified outcome.
                    if not path.exists():
                        _check_unpublished(job, request)
                    binding = _digest(request)
                    cache = self.directory / 'cache' / run
                    if pending.exists():
                        obj = self._runs._pending_outcome(pending, binding)
                        record = Workspace._verify_record(capsule, run, graph, operators, obj)
                        self._runs._verify_reuse(record, graph, operators, request)
                        _retire_cache(cache, binding)
                        if path.exists() and _encode(_read(path)) != _encode(obj):
                            raise AnalysisError('integrity_error', 'Published and pending run records disagree')
                        if not _was_published(job, request):
                            _publish_outcome(job, request, path, obj)
                        pending.unlink()
                    elif not path.exists():
                        _retire_cache(cache, binding)
                        self._runs._discard_draft(run, binding)
                        obj = self._runs._lost(capsule, run, graph, operators, binding, request)
                        _publish_outcome(job, request, path, obj)
                    self._runs._retire_progress(run)
        published = _was_published(job, request)
        obj = _published(request, job, directory, verified=verified)
        if published and obj is None:
            raise AnalysisError('integrity_error', 'Previously published run record is missing')
        if obj is not None and not published:
            # A worker may have stopped after linking the record but before its receipt.
            _publish(job / 'published.json', {'request_sha256': _digest(request)})
        return obj

    def cancel(self, request):
        job, directory = self._paths(request)
        Workspace._reject_archived(directory)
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
                    # Only the selected source can fail this accepted run before
                    # execution. Keep quota checks for any actual worker start.
                    action = 'execute'
                    if 'resume' in request:
                        try:
                            _remaining(self.directory, request, verified)
                        except (AnalysisError, OSError):
                            action = 'resume_unavailable'
                    if action == 'execute':
                        self._reserve(limits, starting=True)
                    else:
                        self._check_access()
                    try:
                        self._runs._check_destination(directory / 'runs' / (run + '.json'), binding)
                    except (AnalysisError, OSError):
                        # Cancellation may have won while the execution claim was still open.
                        if (job / 'claim.json').exists():
                            return
                        raise
                    if not _create(job / 'claim.json', {'action': action}):
                        return
                if action != 'execute':
                    self._terminal(request, job, directory, verified=verified)
                    return
                obj = self._runs._execute(capsule, run, *verified, environment, binding=binding,
                                          resume=request.get('resume'), data=self.accounts.data_root,
                                          retain_forms=request.get('retain_forms', False),
                                          cancelled=lambda: self._cancelled(job, limits))
                pending = self._runs._stage(cache, binding, obj)
                path = directory / 'runs' / (run + '.json')
                _local_paths(directory, path.parent, path)
                _publish_outcome(job, request, path, obj)
                if pending is not None:
                    pending.unlink()
                self._runs._retire_progress(run)

    def request_assets(self, request):
        """Refer the original asset instructions to the local administrator, without starting work."""
        _, run = _check_request(request, self.target)
        with self._allocation() as limits:
            if limits is None:
                raise AnalysisError('quota_unavailable', 'Compute allocation required')
            _, _, marker, operators = _asset_material(self.directory, self.target['root_id'], run, expected=request)
            path = self.directory / 'jobs' / run / 'asset-request.json'
            _local_paths(path)
            if path.exists():
                _check_marker(path, marker)
            else:
                data = self.accounts.data_root
                try:
                    blob_store._check_paths(data)
                    with _asset_writer(data / 'assets'):
                        missing = False
                        for metadata, _ in operators.values():
                            for item in metadata['assets']:
                                try:
                                    blob_store.supply(data, item['selector'], None)
                                except blob_store.BlobStoreError as exc:
                                    if exc.code != 'asset_not_found':
                                        raise
                                    missing = True
                        if not missing:
                            raise AnalysisError('asset_request_unavailable', 'No assets currently missing')
                        self._check_access()
                        _publish(path, marker)
                except blob_store.BlobStoreError as exc:
                    raise AnalysisError('integrity_error', 'Cannot verify shared assets') from exc
            self._check_access()
            return {'request': request, 'asset_plan_sha256': marker['asset_plan_sha256'], 'submitted': True}

    def fetch(self, request):
        job, directory = self._paths(request)
        obj, _ = self._read_outcome(request, job, directory)
        if obj is None:
            raise AnalysisError('not_found', 'Run has no published result yet')
        self._check_access()
        return {'request': request, 'envelope': obj}


def _published(request, job, directory, *, verified, quota_key=None):
    """Read an existing outcome without probing worker locks or recovering a claim."""
    capsule, run = request['capsule_id'], request['run_id']
    claim = _read(job / 'claim.json')
    error = _early_failure(request, claim)
    path = directory / 'runs' / (run + '.json')
    _local_paths(directory, path.parent, path)
    storage = _RunStorage(directory.parent.parent)
    pending = storage._staging(run)
    if error and (pending.exists() or storage._progress(run).exists()):
        raise AnalysisError('integrity_error', 'Unstarted claim has an execution outcome')
    if not path.exists():
        # Keep a full reservation until the worker or normal recovery publishes its outcome.
        return None
    if quota_key is None:
        obj = _read(path)
    else:
        obj, digest = _read(path, with_digest=True)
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
    record = Workspace._verify_record(capsule, run, verified[0], verified[2], obj)
    storage._verify_reuse(record, verified[0], verified[2], request)
    _check_checkpoint_binding(record, request)
    if error and (record.get('error', {}).get('code') != error['code'] or record['steps']):
        raise AnalysisError('integrity_error', 'Inconsistent failure before execution')
    if quota_key is not None and record['status'] == 'succeeded' and not _missing_execution_evidence(record):
        _remember_completion(quota_key, digest)
    return obj


def _asset_material(base, root_id, run, *, expected=None):
    """Check the stored execution and derive the only valid pointer to its asset instructions."""
    job = base / 'jobs' / _id(_RUN, run)
    _local_paths(base.parent, base, job.parent, job)
    request = _load(job / 'request.json')
    target = request.get('target')
    account = target.get('account') if isinstance(target, dict) else None
    if not isinstance(account, str) or not USERNAME_PATTERN.fullmatch(account):
        raise AnalysisError('integrity_error', 'Invalid compute account')
    capsule, stored_run = _check_request(request, {'root_id': root_id, 'binding': base.name, 'account': account})
    if run != stored_run or (expected is not None and _encode(expected) != _encode(request)):
        raise AnalysisError('request_conflict', 'Run does not match the delegated request')
    directory = base / 'capsules' / capsule
    _local_paths(directory.parent, directory, job / 'claim.json')
    if not (job / 'claim.json').exists() or _read(job / 'claim.json') != {'action': 'execute'}:
        raise AnalysisError('asset_request_unavailable', 'No execution claim')
    plan = _read(directory / 'plan.json')
    verified = Workspace._verify_plan(capsule, plan)
    _remaining(base, request, verified)
    obj = _published(request, job, directory, verified=verified)
    if not obj or not _asset_failure(obj['record'], plan):
        raise AnalysisError('asset_request_unavailable', 'No published missing asset failure')
    marker = {'request_sha256': _digest(request), 'record_sha256': obj['sha256'],
              'asset_plan_sha256': plan['manifest'][ASSET_PLAN]}
    return request, plan['files'][ASSET_PLAN], marker, verified[2]


def _check_marker(path, expected):
    if _read(path) != expected:
        raise AnalysisError('integrity_error', 'Inconsistent asset request')


def read_asset_request(accounts, root_id, binding, run, *, admin, root=None):
    """Read a delivered request for the authenticated local administrator, including after sign-out."""
    from .authorization import is_admin
    from .paths import data_dir
    from .root_state import runtime_fingerprint

    root = accounts.data_root.parent if root is None else root

    def authorize():
        if (not is_admin(admin) or admin.get('locked') or not admin.get('username') or not admin.get('created_at')
                or admin.get('status') != 'active' or not root_id or runtime_fingerprint(root, accounts.data_root) != root_id
                or data_dir(root).resolve() != accounts.data_root.resolve()):
            raise AnalysisError('permission_denied', 'An active administrator of this root is required')
        rows = accounts.list(only=admin['username'])
        if (not rows or not is_admin(rows[0]) or rows[0]['locked'] or rows[0]['role'] != admin['role']
                or rows[0]['created_at'] != admin['created_at']):
            raise AnalysisError('permission_denied', 'Administrator changed')

    authorize()
    base = accounts.data_root / 'incoming' / _id(_REVISION, binding)
    request, content, marker, _ = _asset_material(base, root_id, run)
    _check_marker(base / 'jobs' / run / 'asset-request.json', marker)
    authorize()
    return {'root_id': root_id, 'account': request['target']['account'],
            'capsule_id': request['capsule_id'], 'run_id': run,
            'frozen_asset_plan': {'content': content, 'sha256': marker['asset_plan_sha256']}}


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
