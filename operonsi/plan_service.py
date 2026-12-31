"""Read historical pool records. New runs require docs/protocol/capsule-run.md."""
from __future__ import annotations

from operonsi.contracts.base import ContractError
from operonsi.contracts.plan_operations import PlanLookupControl, PlanEventsQuery, PlanPageQuery, PlanLogsQuery
from operonsi.documents import capsule_required
from operonsi.engine.contracts import EngineError


class PlanOperationError(ContractError):
    """Preserve pool operation codes and evidence at application boundaries."""


class PlanService:
    def __init__(self, application):
        self.app = application

    def compile(self, request):
        raise capsule_required()

    def submit(self, request):
        raise capsule_required()

    def _call(self, operation, *, run_id, query=None):
        if operation not in ('details', 'cancel', 'events', 'attempts', 'artifacts', 'logs',
                             'artifact_files', 'artifact_preview', 'artifact_file'):
            raise capsule_required()
        service = self.app.service
        if run_id and run_id.startswith('remote-plan-'):
            reference = self.app.canvas_plans.remote_reference(run_id)
            result = service.remotes.call(reference['profile_id'], 'plan.read', {
                'run_id': reference['run_id'], 'operation': operation, 'query': query or {}})
            return {**result, 'run_id': run_id} if 'run_id' in result else result
        try:
            if getattr(service, 'pool_remote', False):
                try:
                    service._ensure_pool_session()
                except Exception as exc:
                    raise PlanOperationError(str(exc), code=getattr(exc, 'code', 'engine_unavailable'),
                                             details=getattr(exc, 'details', None)) from exc
                payload = {'workspace': str(service.root), 'principal': service.pool_principal,
                           'session_id': service.pool_session_id}
                payload['run_id'] = run_id
                payload.update(query or {})
                return service.pool_client.request('plan.' + operation, payload)
            pool = getattr(service, 'pool', None)
            if pool is None:
                raise PlanOperationError('Historical results require the shared host pool',
                                         code='engine_unavailable', next_actions=(
                                             {'action': 'connect_shared_pool'},))
            principal = getattr(service, '_pool_principal', None) or getattr(service.engine, 'principal', None)
            method = getattr(pool, 'plan_' + operation)
            return method(service.root, run_id, principal=principal, **(query or {}))
        except EngineError as exc:
            error = PlanOperationError(str(exc), code=exc.code, details=exc.details)
            error.status = exc.status
            error.retry_after = exc.retry_after
            raise error from exc
        except (OSError, EOFError) as exc:
            raise PlanOperationError('The shared pool is unavailable', code='engine_unavailable') from exc

    def details(self, run_id):
        PlanLookupControl(workspace=str(self.app.service.root), run_id=run_id)
        return self._brief(self._call('details', run_id=run_id))

    def cancel(self, run_id):
        PlanLookupControl(workspace=str(self.app.service.root), run_id=run_id)
        # The host authorizes ownership and the existing coordinator cancels.
        return self._brief(self._call('cancel', run_id=run_id))

    def _read(self, operation, run_id, model, query):
        PlanLookupControl(workspace=str(self.app.service.root), run_id=run_id)
        request = model.model_validate(query)
        return self._call(operation, run_id=run_id, query=request.model_dump(mode='json'))

    def events(self, run_id, **query):
        return self._read('events', run_id, PlanEventsQuery, query)

    def attempts(self, run_id, **query):
        return self._read('attempts', run_id, PlanPageQuery, query)

    def artifacts(self, run_id, **query):
        return self._read('artifacts', run_id, PlanPageQuery, query)

    def logs(self, run_id, **query):
        return self._read('logs', run_id, PlanLogsQuery, query)

    def artifact_files(self, run_id, **query):
        from .contracts.plan_artifacts import PlanArtifactFilesQuery
        return self._read('artifact_files', run_id, PlanArtifactFilesQuery, query)

    def artifact_preview(self, run_id, **query):
        from .contracts.plan_artifacts import PlanArtifactPreviewQuery
        return self._read('artifact_preview', run_id, PlanArtifactPreviewQuery, query)

    def open_artifact(self, run_id, **query):
        from .contracts.plan_artifacts import PlanArtifactFileQuery
        from .plan_artifacts import OpenedPlanResult
        service = self.app.service
        if run_id.startswith('remote-plan-'):
            from src.web.transfers import TransferClient
            from .engine.transport import transport_admission
            import uuid
            reference = self.app.canvas_plans.remote_reference(run_id)
            result = self._read('artifact_file', run_id, PlanArtifactFileQuery, query)
            client = TransferClient(lambda method, params=None: service.remotes.call(
                reference['profile_id'], method, params or {}), self.app.canvas_plans.directory / 'results')
            remote = result['transfer']
            from .environment_store.verification import confined
            from .contracts.base import ContractError
            import re
            if not re.fullmatch('[a-f0-9]{64}', remote['sha256']):
                raise ContractError('Invalid result content identity', code='invalid_artifact')
            destination = confined(client.cache_dir / remote['sha256'], result['descriptor']['name'])
            admission = transport_admission(service)
            ticket = 'plan-result-' + uuid.uuid4().hex
            if not admission.reserve(ticket, {'kind': 'transport', 'reserved_bytes': client.buffer_budget_bytes,
                                              'cpu_threads': 0}):
                raise PlanOperationError('Result transfer memory is temporarily occupied', code='busy')
            try:
                client.download(remote, destination)
            finally:
                admission.release(ticket)
            descriptor = {**result['descriptor'], 'relative_path': destination.relative_to(service.directory).as_posix()}
            return OpenedPlanResult(service.directory, descriptor)
        if getattr(service, 'pool_remote', False) and not getattr(service, 'pool_managed', False):
            raise PlanOperationError('Opening this file requires an explicit transfer from its host',
                code='artifact_transfer_required', next_actions=({'action': 'configure_artifact_transfer'},))
        descriptor = self._read('artifact_file', run_id, PlanArtifactFileQuery, query)
        try:
            return OpenedPlanResult(service.directory, descriptor)
        except EngineError as exc:
            error = PlanOperationError(str(exc), code=exc.code, details=exc.details)
            error.status = exc.status
            raise error from exc

    @staticmethod
    def _brief(result):
        value = {key: result[key] for key in ('run_id', 'state', 'revision', 'results',
                                             'unit_count', 'attempt_count') if key in result}
        for key in ('units', 'attempts'):
            if key in result:
                value[{'units': 'unit_count', 'attempts': 'attempt_count'}[key]] = len(result[key])
        return value
