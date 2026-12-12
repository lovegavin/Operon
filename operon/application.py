"""Transport-independent application services shared by Studio, CLI and MCP.

The scientific worker, host admission ledger, streaming store and SSH execution
coordinator remain the single execution implementation. No canvas is required.
"""
from copy import deepcopy
from datetime import datetime, timezone
import base64
import hashlib
import json
from pathlib import Path
import threading
import uuid
from urllib.parse import urlencode

from .documents import CommandError, layout
from .task_files import TaskFiles
from .bytecode import io_path
from .engine.contracts import CommitOutcomeUnknown
from src.web.models import Graph, SaveWorkflow
from src.web.storage import FileLock, atomic_json
from src.web.service import JobService, read_json
from .libraries.binding import backfill_graph, installed_versions, validate_graph_bindings

ACTIVE = {'queued', 'preparing', 'uploading', 'running', 'waiting_connection'}


class Application:
    """Profile-scoped composition root; adapters do not own scientific state."""
    def __init__(self, settings, catalog=None, *, storage_mounts=None, storage_limits=None,
                 storage_credentials=None):
        from src.web.operator_catalog import catalog_from_descriptors
        from src.web.remote_service import RemoteManager
        from src.web.execution import ExecutionService
        from .storage import StorageService
        from .storage.configuration import configured_mounts
        from .storage.dispatch import StorageDispatch
        if storage_mounts is None:
            storage_mounts, configured_limits = configured_mounts(
                Path(settings.data_dir) / 'storage-mounts.json', credentials=storage_credentials)
            if storage_limits is None:
                storage_limits = configured_limits
        self.storage = StorageService(storage_mounts, limits=storage_limits)
        self.storage_dispatch = StorageDispatch(self.storage.limits)
        from .storage.inputs import StorageInputBindings
        self.storage_inputs = StorageInputBindings(self)
        self.service = JobService(settings, catalog or catalog_from_descriptors())
        self.service.application = self
        self.service.remotes = RemoteManager(self.service)
        self.executions = self.service.executions = ExecutionService(self.service)
        self.service.routes.catalog_for = self.catalog_for
        self.requests = self.service.directory / 'submissions'
        self.requests.mkdir(exist_ok=True)
        self.submission_guard = threading.RLock()
        self.stopping = False
        self.engine = getattr(self.service, 'engine', None)
        self.workflows = WorkflowService(self)
        self.jobs = TaskService(self)
        from .plan_service import PlanService
        self.plans = PlanService(self)
        from .plan_export_service import PlanExportService
        self.plan_exports = PlanExportService(self.service.root, self.service.directory / 'plan-exports')
        self.task_files = TaskFiles(self)
        self.artifacts = ArtifactService(self)
        from .viewers import ViewerService
        self.viewers = ViewerService(self)
        from .operator_docs import OperatorDocs
        self.operator_docs = OperatorDocs(self.service.plugins)
        from .readiness import ReadinessService
        self.readiness = ReadinessService(self)
        from .canvas_plans import CanvasPlans
        self.canvas_plans = CanvasPlans(self)

    def catalog_for(self, graph):
        return self.executions.catalog(graph) if self.executions.applies(graph) else self.service.graph_catalog(graph)

    def compile_plan(self, graph, values=None, *, require_files=False):
        """Compile a versioned RunPlan through the shared planning service.

        The application supplies the existing graph compiler as an injected
        compatibility adapter; ``operon.planning`` itself remains free of web and
        scientific imports.
        """
        from .contracts.workflow import WorkflowSpec
        from .planning import WorkflowCompiler
        # Resolve reader selection/defaults once at the shared preparation
        # boundary. The compiled graph now carries the saved values explicitly.
        prepared = (self.prepare(graph) if values is None else
                    Graph.model_validate(layout(graph)) if isinstance(graph, dict) else graph)
        spec = WorkflowSpec.from_graph(prepared)
        return WorkflowCompiler().compile(
            spec, values, self.catalog_for(prepared), root=self.service.root,
            require_files=require_files, freeze_defaults=values is None)

    def run_plan(self, plan, *, root=None, run_id=None, **kwargs):
        """Submit a checked plan through the authoritative task/pool service."""
        from .execution import InvocationRunner
        directory = root or (self.service.directory / 'plans')
        return InvocationRunner(directory, application=self).execute(plan, run_id=run_id, **kwargs)

    def prepare(self, graph):
        graph = Graph.model_validate(layout(graph)) if isinstance(graph, dict) else graph
        # Metadata only, like the web prepare endpoint: absolute base_dir is
        # enforced when a remote execution is actually bound.
        self.storage_inputs.authorize(graph)
        return self.executions.prepare(graph) if self.executions.applies(graph) else self.service.prepare_graph(graph)

    def binding_installed(self):
        """Installed ``library -> version`` map used by graph binding checks."""
        try:
            packages = self.service.plugins.state().get("packages") or ()
        except Exception:  # noqa: BLE001 - a broken registry must not hide validation
            packages = ()
        return installed_versions(packages) if packages else installed_versions(None)

    def validate(self, graph, *, require_files=False, repair=False):
        graph = Graph.model_validate(layout(graph)) if isinstance(graph, dict) else graph
        bindings = validate_graph_bindings(graph, installed=self.binding_installed())

        bound = self.storage_inputs.bind(graph)
        result = (self.executions.validate(bound, require_files=require_files) if self.executions.applies(bound)
                  else self.service.validate_graph(bound, require_files=require_files))
        readiness = self.readiness.validate(bound, result, require_files=require_files, repair=repair)
        if bound is not graph:
            from .readiness import _digest, semantic_graph
            readiness = {**readiness, 'bound_graph_digest': readiness['graph_digest'],
                         'graph_digest': _digest(semantic_graph(graph))}
        return {**result, 'graph': graph.model_dump(mode='json'), 'readiness': readiness,
                'bindings': bindings}

    def _execution_binding(self, graph, checked):
        """Keep logical preflight identity and its checked execution projection."""
        self.readiness.require_ready(checked)
        from .readiness import _digest, semantic_graph
        logical = checked.get('readiness', {}).get('graph_digest')
        if logical is not None and logical != _digest(semantic_graph(graph)):
            raise CommandError('environment_stale', 'The graph changed after preflight. Check the run conditions again.', 409)
        bound = self.storage_inputs.bind(graph)
        if bound is not graph:
            expected = checked.get('readiness', {}).get('bound_graph_digest')
            if expected != _digest(semantic_graph(bound)):
                raise CommandError('environment_stale',
                    'The configured input binding changed after preflight. Check the run conditions again.', 409)
        return bound

    def check_environment(self, graph, *, repair=False):
        graph = Graph.model_validate(layout(graph)) if isinstance(graph, dict) else graph
        plan = self.executions.dependency_plan(graph)
        result = {'execution_plan': plan}
        readiness = self.readiness.validate(graph, result, dependencies_only=True, repair=repair)
        response = {**result, 'scope': 'dependencies', 'graph': graph.model_dump(mode='json'), 'readiness': readiness}
        if repair:
            from src.web.source_paths import remote_profile
            if remote_profile(graph) is None:
                response['environments'] = self.prepare_isolated_environments(graph=graph)
            else:
                # Remote readiness repair already installs on the target; repeating it locally only wastes minutes.
                response['environments'] = []
        return response

    def _library_source(self):
        """The imported library root, or None for an installed library."""
        try:
            source = self.service.plugins.source_root
        except Exception:
            return None
        return None if source is None else str(source)

    def environment_operations(self):
        """Preparation jobs with live progress, for polling clients."""
        from . import environment_install
        operations = []
        for job in list((getattr(self, '_environment_jobs', None) or {}).values())[-20:]:
            value = {key: job.get(key) for key in
                     ('id', 'name', 'status', 'error', 'started_at', 'finished_at')}
            if value.get('status') == 'running':
                info = environment_install.read_progress(value['name'])
                value.update({'phase': info.get('phase'), 'bytes': info.get('bytes', 0),
                              'files': info.get('files', 0), 'detail': info.get('detail', ''),
                              'updated_at': info.get('updated_at')})
            operations.append(value)
        return operations

    def isolated_environments(self):
        """Declared isolated environments for the active library, without installing."""
        from . import environment_install
        from .environments import manifest_path, root
        source = self._library_source()
        descriptors = self.service.plugins.state().get('descriptors') or []
        path = manifest_path(source)
        return {'root': str(root()), 'manifest': {'path': str(path), 'present': path.is_file()},
                'environments': environment_install.plan(root(), descriptors, source=source),
                'operations': self.environment_operations()}

    def prepare_isolated_environments(self, names=None, *, graph=None):
        """Install isolated environments, optionally limited to those a graph uses."""
        from . import environment_install
        from .environments import root
        source = self._library_source()
        descriptors = self.service.plugins.state().get('descriptors') or []
        plan = environment_install.plan(root(), descriptors, source=source)
        wanted = list(names) if names else [name for name, item in plan.items()
                                            if environment_install.needs_preparation(item['status'])]
        if graph is not None:
            used = {getattr(node, 'operator', None) for node in graph.nodes}
            wanted = [name for name in wanted if used.intersection(plan.get(name, {}).get('used_by') or [])]
        prepared = []
        for name in wanted:
            try:
                result = environment_install.prepare(name, root(), source=source)
                prepared.append({'name': name, 'status': result.get('status'), 'error': result.get('error')})
            except Exception as exc:
                prepared.append({'name': name, 'status': 'failed', 'error': str(exc)})
        return prepared

    def start_isolated_environments(self, names=None, *, graph=None, dependencies=False):
        """Start installation in the background and return immediately."""
        import threading
        import time
        import uuid
        from . import environment_install
        from .environments import root
        source = self._library_source()
        descriptors = self.service.plugins.state().get('descriptors') or []
        plan = environment_install.plan(root(), descriptors, source=source)
        wanted = list(names) if names else [name for name, item in plan.items()
                                            if environment_install.needs_preparation(item['status'])]
        if graph is not None:
            used = {getattr(node, 'operator', None) for node in graph.nodes}
            wanted = [name for name in wanted if used.intersection(plan.get(name, {}).get('used_by') or [])]
        jobs = getattr(self, '_environment_jobs', None)
        if jobs is None:
            jobs = self._environment_jobs = {}
        running = {job['name'] for job in jobs.values() if job['status'] == 'running'}
        started = []
        if dependencies:
            ids = sorted({str(item) for name in wanted
                          for item in (plan.get(name, {}).get('used_by') or [])})
            if ids:
                def repair(ids=ids):
                    try:
                        self.service.dependencies.check(
                            repair=True, repair_r=True, ids=ids)
                    except Exception:
                        pass
                threading.Thread(target=repair, name='dependency-repair',
                                 daemon=True).start()
        for name in wanted:
            if name in running:
                continue
            key = uuid.uuid4().hex
            job = {'id': key, 'name': name, 'status': 'running', 'error': None,
                   'started_at': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())}
            jobs[key] = job
            def work(name=name, job=job):
                try:
                    result = environment_install.prepare(name, root(), source=source)
                    job['status'] = 'complete' if (result or {}).get('status') == 'ready' else 'failed'
                    job['error'] = (result or {}).get('error') or None
                except Exception as exc:
                    job['status'] = 'failed'
                    job['error'] = str(exc)
                finally:
                    job['finished_at'] = time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())
            job['thread'] = threading.Thread(target=work, daemon=True, name=f'environment-{name}')
            job['thread'].start()
            started.append({'name': name, 'job': key, 'status': 'running'})
        return started

    def shutdown(self):
        self.canvas_plans.close()
        self.plan_exports.close()
        self.storage.close()
        self.storage_dispatch.close()
        self.service.dependencies.cancel.set()
        self.executions.shutdown()
        self.service.shutdown()

    def environment_status(self):
        """Describe the active service, not the shell that happened to call it."""
        import platform
        import sys
        from . import __version__
        from .environments import root
        return {'version': __version__, 'python': sys.executable,
                'python_version': platform.python_version(), 'system': platform.system(),
                'workspace': str(self.service.root), 'data_dir': str(self.service.directory),
                'application_root': str(self.service.settings.code_root or self.service.root),
                'environment_root': str(root()),
                'dependency_policy': 'explicit-route-preparation',
                'resources': self.service.resources(),
                'engine': self.engine_status()}

    def engine_status(self):
        if getattr(self.service, 'pool_remote', False):
            return self.service._engine_status()
        engine = getattr(self, 'engine', None)
        if engine is None:
            return {'available': False, 'mode': getattr(self.service.settings, 'engine_mode', 'legacy')}
        try:
            return engine.status()
        except Exception as exc:  # noqa: BLE001 - report, never hide
            return {'available': False, 'error': f'{type(exc).__name__}: {exc}'}

    def events(self, after=0, *, run_id=None, limit=200):
        """Durable lifecycle events shared by desktop, CLI and MCP adapters."""
        if getattr(self.service, 'pool_remote', False):
            return self.service.events(after, run_id=run_id, limit=limit)
        engine = getattr(self, 'engine', None)
        journal = getattr(engine, 'journal', None) if engine else None
        if journal is None:
            return {'events': [], 'cursor': after, 'has_more': False, 'available': False}
        page = journal.page(after, limit=limit, run_id=run_id)
        return {**page.to_json(), 'available': True}


def brief_workflow(item):
    """Describe a saved workflow without its full interface contracts.

    `interface` carries one contract per input and output; that is the bulk of
    the saved-route payload. An agent choosing a route needs the labels, then
    asks for the picked one.
    """
    value = deepcopy(item)
    interface = value.get('interface') or {}

    def labels(section):
        return [entry.get('label') or entry.get('node_id')
                for entry in interface.get(section) or [] if isinstance(entry, dict)]

    nodes = value.pop('nodes', 0)
    value['node_count'] = len(nodes) if isinstance(nodes, list) else nodes
    value.pop('interface', None)
    value['inputs'] = labels('inputs')
    value['outputs'] = labels('outputs')
    return value


class WorkflowService:
    def __init__(self, application):
        self.app = application
        self.library = application.service.routes

    def list(self, view='full'):
        items = self.library.list_saved()
        if view == 'full':
            return items
        if view != 'brief':
            raise CommandError('invalid_view', 'view must be brief or full')
        return [brief_workflow(item) for item in items]

    def get(self, key):
        return self.library.get(key)

    def save(self, graph, *, workflow_id=None, expected_version=None):
        # Use the same lock and version check as the desktop's saved routes.
        with self.library.lock:
            if workflow_id:
                previous = self.get(workflow_id)
                if previous['version'] != expected_version:
                    raise CommandError('revision_conflict', 'Workflow changed before save', 409,
                                       {'expected_version': expected_version, 'actual_version': previous['version']})
            graph, backfilled, unresolved = backfill_graph(graph)
            prepared = self.app.prepare(graph)
            result = self.library.save(SaveWorkflow(id=workflow_id, expected_version=expected_version, graph=prepared))
            if backfilled:
                result['bindings_backfilled'] = backfilled
            if unresolved:
                result['bindings_unresolved'] = unresolved
            return result

    def graph(self, payload):
        if ('graph' in payload) == bool(payload.get('workflow_id')):
            raise CommandError('invalid_request', 'Provide exactly one of graph or workflow_id')
        if payload.get('workflow_id'):
            item = self.get(payload['workflow_id'])
            if payload.get('expected_version') != item['version']:
                raise CommandError('revision_conflict', 'Workflow changed before submission', 409,
                                   {'actual_version': item['version']})
            return item['graph']
        return payload['graph']


class TaskService:
    def __init__(self, application):
        self.app = application
        self.service = application.service

    _BINDING_ERRORS = {
        'missing': 'graph_binding_required',
        'library_not_installed': 'library_not_installed',
        'version_mismatch': 'library_version_mismatch',
        'operator_unknown': 'operator_unknown',
        'operator_ambiguous': 'operator_ambiguous',
    }

    def _require_bindings(self, graph, *, allow_version_mismatch=False):
        """Reject a run whose operator nodes are not bound to an installed release.

        Reading an old graph backfills uniquely resolvable operators, so legacy
        workflows keep working; anything still unresolved (or pinned to a release
        that is not installed) must be fixed before execution.
        """
        graph, _backfilled, _unresolved = backfill_graph(graph)
        report = validate_graph_bindings(
            graph, installed=self.app.binding_installed(),
            allow_version_mismatch=bool(allow_version_mismatch))
        problems = [row for row in report if row['status'] != 'bound']
        if problems:
            first = problems[0]
            code = self._BINDING_ERRORS.get(first['status'], 'graph_binding_required')
            details = {'nodes': [{'node_id': row['node_id'], 'status': row['status'],
                                  'reasons': row['reasons']} for row in problems],
                       'protocol': 'operon.graph/1'}
            raise CommandError(code, f"Graph binding rejected for {first['node_id']}: {first['status']}",
                               422, details)
        return graph

    def backend(self, key):
        if self.app.executions.owns(key):
            return self.app.executions
        if self.service.remotes.owns(key):
            return self.service.remotes
        return self.service

    def details(self, key):
        backend = self.backend(key)
        return backend.job(key) if backend is self.service.remotes else backend.details(key)

    def list(self):
        parents = self.app.executions.history()
        child_ids = {child.get('id') or child.get('job_id') for job in parents for child in job.get('children', [])}
        # Refresh using the existing worker lifecycle, then expose all records.
        # The desktop history's 60-row presentation limit is not an API limit.
        self.service.history()
        with self.service.lock:
            local = [{**{k: value.get(k) for k in ('id', 'name', 'status', 'created_at', 'finished_at', 'error')},
                      'progress': self.service._progress(value), 'allocation': value.get('allocation'),
                      'execution_parent_id': value.get('graph', {}).get('runtime', {}).get('execution_parent_id'),
                      'queued_reason': value.get('queued_reason')} for value in self.service.jobs.values()]
        children = [j for j in local + self.service.remotes.history() if not j.get('execution_parent_id') and j['id'] not in child_ids]
        return sorted(parents + children, key=lambda job: job['created_at'], reverse=True)

    def cancel(self, key):
        return self.backend(key).cancel(key)

    def active_ids(self):
        # A task list is a bounded UI view; lifecycle safety must include every
        # durable record, including an old long-running task below that view.
        self.service.history()
        local = [j['id'] for j in self.service.jobs.values() if j['status'] in ACTIVE]
        coordinated = [j['id'] for j in self.app.executions.history() if j['status'] in ACTIVE]
        remote = [key for key, j in self.service.remotes.state.get('jobs', {}).items()
                  if j.get('summary', {}).get('status') in ACTIVE]
        return sorted(set(local + coordinated + remote))

    def _recover(self, request_key):
        # Only needed after an interrupted response/publication, not on polling.
        for folder in (self.app.executions.directory, self.service.jobs_dir):
            for path in folder.glob('*/job.json'):
                value = read_json(path, {})
                runtime = value.get('graph', {}).get('runtime', {})
                if runtime.get('submission_key') == request_key and not runtime.get('execution_parent_id'):
                    return self.details(value['id'])
        for record in self.service.remotes.state.get('jobs', {}).values():
            value = record.get('job') or record.get('last_job') or {}
            if value.get('graph', {}).get('runtime', {}).get('submission_key') == request_key:
                return self.details(value['id'])
        return None

    def launch(self, graph, *, allow_version_mismatch=False):
        """Compatibility entry for a user click without an idempotency key.

        A graph is not an execution unit: when the caller is outside a capsule
        execution (the canvas Run button, operon run through the bridge, a
        script), the graph is frozen into an ephemeral capsule and that capsule
        is dispatched.  A build failure is a 422; there is no direct fallback.
        """
        from .capsule import provenance, session_run

        if provenance.current() is None:
            return session_run.launch_graph_as_capsule(
                self.app, graph, allow_version_mismatch=allow_version_mismatch)
        with self.app.submission_guard:
            if self.app.stopping:
                raise CommandError('service_stopping', 'The service is stopping; retry after it restarts', 503)
            graph = Graph.model_validate(layout(graph)) if isinstance(graph, dict) else graph
            result = self._launch(graph, allow_version_mismatch=allow_version_mismatch)
            return {**result, 'binding_override': True} if allow_version_mismatch else result

    def _launch(self, graph, *, validated=False, allow_version_mismatch=False):
        from .capsule.provenance import require as _require_capsule_origin

        _require_capsule_origin()
        graph = self._require_bindings(graph, allow_version_mismatch=allow_version_mismatch)
        if not validated:
            graph = self.app._execution_binding(graph, self.app.validate(graph, require_files=True))
        else:
            graph = self.app.storage_inputs.bind(graph)
        if getattr(self.service, 'pool_remote', False) and not self.app.executions.applies(graph):
            try:
                return self.service.launch(graph)
            except Exception as exc:  # noqa: BLE001 - pool authority failure is explicit
                raise _pool_error(exc) from exc
        try:
            return (self.app.executions.launch(graph) if self.app.executions.applies(graph)
                    else self.service.launch(graph))
        except Exception as exc:  # noqa: BLE001 - pool authority failure is explicit
            if getattr(self.service, 'pool_remote', False):
                raise _pool_error(exc) from exc
            raise

    def _prepare_submission(self, graph, *, allow_version_mismatch=False):
        original = Graph.model_validate(layout(graph)) if isinstance(graph, dict) else graph
        original = self._require_bindings(original, allow_version_mismatch=allow_version_mismatch)
        from src.web.source_paths import remote_profile
        remote = remote_profile(original)
        prepared = self.app.prepare(original.model_copy(deep=True))
        # Freeze values while retaining historical implementation requirements.
        # The worker-launch snapshot must resolve those pins itself so its
        # migration receipt remains attached to this run's immutable evidence.
        def retain_pins(before, after):
            after.plugin_lock.update(before.plugin_lock)
            nodes = {node.id: node for node in after.nodes}
            for node in before.nodes:
                if node.kind == 'route':
                    retain_pins(node.route.graph, nodes[node.id].route.graph)
        # Placement does not grant permission to replace executable identities.
        retain_pins(original, prepared)
        return self.app._execution_binding(prepared, self.app.validate(prepared, require_files=True))

    def submit(self, payload):
        # A bare graph payload is a request to run, not a run.  Freeze it into a
        # capsule first; the capsule runner re-enters this method with a
        # provenance marker to start the ordinary job.
        from .capsule import provenance, session_run

        if provenance.current() is None:
            return session_run.submit_payload_as_capsule(self.app, payload)
        # Serialize durable acceptance with shutdown; scientific jobs still run
        # concurrently under the existing admission/memory coordinator.
        with self.app.submission_guard:
            if self.app.stopping:
                raise CommandError('service_stopping', 'The service is stopping; retry after it restarts', 503)
            return self._submit(payload)

    def _submit(self, payload):
        from .capsule.provenance import require as _require_capsule_origin

        _require_capsule_origin(payload=payload)
        allow_version_mismatch = bool(payload.get('allow_version_mismatch'))
        tree_fp = str(payload.get('tree_fp') or '')
        request_id = payload.get('request_id') or uuid.uuid4().hex
        if not isinstance(request_id, str) or not 1 <= len(request_id) <= 200:
            raise CommandError('invalid_request', 'request_id must be a nonempty string of at most 200 characters')
        request = {k: payload[k] for k in ('graph', 'workflow_id', 'expected_version') if k in payload}
        digest = hashlib.sha256(json.dumps(request, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()).hexdigest()
        request_key = hashlib.sha256(request_id.encode()).hexdigest()
        receipt_path = self.app.requests / (request_key + '.json')
        if getattr(self.service, 'pool_remote', False):
            if getattr(self.service, 'pool_client', None) is None:
                raise CommandError(
                    'engine_unavailable',
                    'The shared pool address/token is invalid; no local executor fallback was used',
                    503, {'reason': self.service.pool_error or 'invalid pool configuration'})
            graph = self.app.workflows.graph(payload)
            if self.app.executions.applies(Graph.model_validate(layout(graph)) if isinstance(graph, dict) else graph):
                # The workflow journal owns orchestration; each scientific unit
                # is submitted idempotently to its execution host's pool.
                return self._submit_file(payload, request_id, request_key, digest,
                                         allow_version_mismatch=allow_version_mismatch)
            prepared = self._prepare_submission(graph, allow_version_mismatch=allow_version_mismatch)
            prepared.runtime['submission_key'] = request_key
            try:
                result = self.service.launch(self.app.storage_inputs.bind(prepared), request_id=request_id)
            except Exception as exc:  # noqa: BLE001 - pool failure is explicit
                code = getattr(exc, 'code', None)
                if code == 'idempotency_conflict':
                    raise CommandError('idempotency_conflict',
                                       'request_id was already used for a different graph', 409) from exc
                raise CommandError(
                    'engine_unavailable',
                    'The shared pool is unavailable; no local executor fallback was used',
                    503, {'request_id': request_id,
                          'reason': f'{type(exc).__name__}: {exc}'}) from exc
            try:
                atomic_json(receipt_path, {
                    'request_id': request_id, 'digest': digest, 'state': 'submitted',
                    'run_id': result.get('id'), 'authority': 'pool', 'tree_fp': tree_fp,
                    'created_at': datetime.now(timezone.utc).isoformat()})
            except OSError as exc:
                # The pool submission already committed; a compatibility mirror
                # failure must not turn it into an apparent submission failure.
                self.service.pool_error = f'receipt mirror: {type(exc).__name__}: {exc}'
            return result
        journal = self._journal
        if journal is None:
            return self._submit_file(payload, request_id, request_key, digest)
        # Fast path: a durable engine claim is the idempotency authority.
        try:
            existing = journal.request(request_key)
        except Exception as exc:  # noqa: BLE001 - the durable outcome must be classified
            # The request index cannot answer.  An existing legacy receipt can
            # still be recovered safely; otherwise no new work may start.
            if read_json(receipt_path) is not None:
                return self._submit_file(payload, request_id, request_key, digest)
            self.app.service.engine_error = f'{type(exc).__name__}: {exc}'
            raise CommandError(
                'submission_uncertain',
                'The durable request index is unavailable; the submission outcome is unknown',
                503, {'request_id': request_id, 'reason': f'{type(exc).__name__}: {exc}'}) from exc
        if existing is not None:
            return self._reuse(existing, request_id, digest, request_key)
        graph = self.app.workflows.graph(payload)
        prepared = self._prepare_submission(graph, allow_version_mismatch=allow_version_mismatch)
        prepared.runtime['submission_key'] = request_key
        try:
            claim = journal.claim(request_key, digest, operation='submit',
                                  receipt={'request_id': request_id})
        except CommitOutcomeUnknown as exc:
            # The transaction may have committed.  Probe and recover, but never
            # launch again under an uncertain claim.
            try:
                existing = journal.request(request_key)
            except Exception as probe:
                self.app.service.engine_error = f'{type(probe).__name__}: {probe}'
                raise CommandError(
                    'submission_uncertain',
                    'The submission transaction outcome is unknown and could not be verified',
                    503, {'request_id': request_id,
                          'reason': f'{type(exc).__name__}: {exc}',
                          'probe': f'{type(probe).__name__}: {probe}'}) from exc
            if existing is not None:
                if existing.get('run_id'):
                    return self._reuse(existing, request_id, digest, request_key)
                if existing['state'] not in ('claimed', 'launching'):
                    return self._reuse(existing, request_id, digest, request_key)
                raise CommandError(
                    'submission_uncertain',
                    'The submission transaction outcome is unknown; inspect jobs before retrying',
                    409, {'request_id': request_id, 'reason': str(exc)}) from exc
            raise CommandError(
                'submission_uncertain',
                'The submission transaction outcome is unknown; inspect jobs before retrying',
                409, {'request_id': request_id, 'reason': str(exc)}) from exc
        except Exception as exc:  # noqa: BLE001 - every other rollback is definite
            code = getattr(exc, 'code', None)
            if code == 'idempotency_conflict':
                raise CommandError('idempotency_conflict',
                                   'request_id was already used for a different graph', 409) from exc
            # The transaction rolled back before commit.  Do not fall back to a
            # second submission path: that would create two authorities for one
            # request while the engine is enabled.
            self.app.service.engine_error = f'{type(exc).__name__}: {exc}'
            raise CommandError(
                'engine_unavailable',
                'The durable request store is temporarily unavailable; retry the same request_id',
                503, {'request_id': request_id, 'reason': f'{type(exc).__name__}: {exc}'}) from exc
        if not claim.created:
            return self._reuse(claim.record, request_id, digest, request_key)
        # Compatibility mirror for older binaries and manual recovery.
        path = receipt_path
        receipt = {'request_id': request_id, 'digest': digest, 'state': 'pending',
                   'tree_fp': tree_fp,
                   'created_at': datetime.now(timezone.utc).isoformat()}
        atomic_json(path, receipt)
        try:
            result = self._launch(prepared, validated=True, allow_version_mismatch=allow_version_mismatch)
        except Exception as error:
            recovered = self._recover(request_key)
            if recovered:
                try:
                    journal.bind(request_key, recovered['id'],
                                 receipt={'request_id': request_id, 'digest': digest})
                except Exception as bind_error:  # noqa: BLE001 - recovery evidence is still returned
                    self.app.service.engine_error = f'{type(bind_error).__name__}: {bind_error}'
                atomic_json(path, {**receipt, 'state': 'submitted', 'job_id': recovered['id']})
                return {**recovered, 'request_id': request_id, 'reused': True}
            try:
                journal.fail(request_key, str(error))
            except Exception as journal_error:  # noqa: BLE001 - the original failure is authoritative
                self.app.service.engine_error = f'{type(journal_error).__name__}: {journal_error}'
            atomic_json(path, {**receipt, 'state': 'pending', 'error': str(error)})
            raise
        try:
            journal.bind(request_key, result['id'],
                         receipt={'request_id': request_id, 'digest': digest})
        except Exception as bind_error:  # noqa: BLE001 - the launched job is the durable evidence
            # The worker is running and its submission_key is in job.json; a
            # later retry can recover and bind it.  Do not report a false failure.
            self.app.service.engine_error = f'{type(bind_error).__name__}: {bind_error}'
        atomic_json(path, {**receipt, 'state': 'submitted', 'job_id': result['id']})
        return {**result, 'request_id': request_id, 'reused': False}

    @property
    def _journal(self):
        runtime = getattr(self.service, 'engine', None)
        if runtime is None or getattr(runtime, 'error', None):
            return None
        return getattr(runtime, 'journal', None)

    def _reuse(self, record, request_id, digest, request_key):
        if record['digest'] != digest:
            raise CommandError('idempotency_conflict', 'request_id was already used for a different graph', 409)
        if record.get('run_id'):
            try:
                return {**self.details(record['run_id']), 'request_id': request_id, 'reused': True}
            except (KeyError, CommandError):
                pass
        if record['state'] in ('claimed', 'launching'):
            record = self._journal.wait(request_key, timeout=120) or record
            if record.get('run_id'):
                return {**self.details(record['run_id']), 'request_id': request_id, 'reused': True}
        recovered = self._recover(request_key)
        if recovered:
            self._journal.bind(request_key, recovered['id'],
                               receipt={'request_id': request_id, 'digest': digest})
            receipt_path = self.app.requests / (request_key + '.json')
            receipt = read_json(receipt_path, {})
            atomic_json(receipt_path, {**receipt, 'request_id': request_id, 'digest': digest,
                                       'state': 'submitted', 'job_id': recovered['id']})
            return {**recovered, 'request_id': request_id, 'reused': True}
        if record['state'] in ('claimed', 'launching', 'pending'):
            raise CommandError('submission_uncertain',
                               'Submission was interrupted; inspect jobs before using a new request_id', 409,
                               {'request_id': request_id})
        raise CommandError('submission_failed',
                           (record.get('receipt') or {}).get('error') or
                           'Submission failed; use a new request_id after fixing the cause')

    def _submit_file(self, payload, request_id, request_key, digest, *, prepared=None,
                     allow_version_mismatch=False):
        path = self.app.requests / (request_key + '.json')
        with FileLock(path.with_suffix('.lock'), timeout=120):
            receipt = read_json(path)
            if receipt:
                if receipt['digest'] != digest:
                    raise CommandError('idempotency_conflict', 'request_id was already used for a different graph', 409)
                if receipt.get('job_id'):
                    return {**self.details(receipt['job_id']), 'request_id': request_id, 'reused': True}
                recovered = self._recover(request_key)
                if recovered:
                    atomic_json(path, {**receipt, 'state': 'submitted', 'job_id': recovered['id']})
                    return {**recovered, 'request_id': request_id, 'reused': True}
                # A crash before/around submission must never silently duplicate
                # work. The retained receipt is evidence for manual reconciliation.
                if receipt['state'] == 'pending':
                    raise CommandError('submission_uncertain', 'Submission was interrupted; inspect jobs before using a new request_id', 409,
                                       {'request_id': request_id})
                raise CommandError('submission_failed', receipt.get('error', 'Submission failed; use a new request_id after fixing the cause'))
            if prepared is None:
                graph = self.app.workflows.graph(payload)
                prepared = self._prepare_submission(graph, allow_version_mismatch=allow_version_mismatch)
            prepared.runtime['submission_key'] = request_key
            receipt = {'request_id': request_id, 'digest': digest, 'state': 'pending',
                       'created_at': datetime.now(timezone.utc).isoformat()}
            atomic_json(path, receipt)
            try:
                result = self._launch(prepared, validated=True, allow_version_mismatch=allow_version_mismatch)
            except Exception as error:
                recovered = self._recover(request_key)
                if recovered:
                    atomic_json(path, {**receipt, 'state': 'submitted', 'job_id': recovered['id']})
                    return {**recovered, 'request_id': request_id, 'reused': True}
                # A transport exception can arrive after a remote worker was
                # accepted. Without durable job evidence this remains uncertain;
                # never advise a blind resubmission under a fresh identity.
                atomic_json(path, {**receipt, 'state': 'pending', 'error': str(error)})
                raise
            atomic_json(path, {**receipt, 'state': 'submitted', 'job_id': result['id']})
            return {**result, 'request_id': request_id, 'reused': False}

    def logs(self, key, *, offset=0, limit=65536):
        if type(offset) is not int or offset < 0 or type(limit) is not int or not 1 <= limit <= 1048576:
            raise CommandError('invalid_request', 'Invalid byte offset or limit (1..1048576)')
        job = self.details(key)
        backend = self.backend(key)
        if backend is self.service.remotes:
            ref = backend.reference(key)
            result = backend.call(ref['profile_id'], 'console', {'job_id': ref['job_id'], 'offset': offset, 'limit': limit})
            data = base64.b64decode(result['base64']) if 'base64' in result else result.get('text', '').encode()
            # Older remote agents return a fixed 64 KiB chunk. Honor this API's
            # requested window and cursor without losing the unread remainder.
            if 'base64' in result:
                start = max(0, result['offset'] - len(data))
                selected = data[:limit]
                end = start + len(selected)
                eof = result['done'] and len(selected) == len(data)
            else:
                selected = data[offset:offset + limit]
                end = offset + len(selected)
                eof = end >= len(data)
            return {'text': selected.decode('utf-8', errors='replace'), 'base64': base64.b64encode(selected).decode(),
                    'offset': end, 'eof': eof, 'reset': end < offset,
                    'done': eof and job['status'] not in ACTIVE, 'status': job['status']}
        path = backend.console_path(key) if backend is self.app.executions else self.service.jobs_dir / key / 'console.log'
        if io_path(path).is_file():
            with io_path(path).open('rb') as stream:
                size = io_path(path).stat().st_size
                reset = offset > size
                stream.seek(0 if reset else offset)
                data = stream.read(limit)
                end = stream.tell()
            return {'text': data.decode('utf-8', errors='replace'), 'base64': base64.b64encode(data).decode(),
                    'offset': end, 'eof': end >= size, 'reset': reset,
                    'done': end >= size and job['status'] not in ACTIVE and job.get('logs_complete', True), 'status': job['status']}
        return {'text': '', 'base64': '', 'offset': 0, 'eof': True, 'done': job['status'] not in ACTIVE,
                'status': job['status'], 'error': job.get('error')}






def _pool_error(exc: Exception) -> CommandError:
    """Translate a pool authority failure into a command error clients can act on."""

    if getattr(exc, 'code', None) == 'pool_upgrade_required':
        return CommandError(
            'pool_busy',
            'Another Operon version still has active tasks in the shared pool; retry shortly',
            503, {'retryable': True, 'reason': f'{type(exc).__name__}: {exc}'})
    return CommandError(
        'engine_unavailable',
        'The shared pool is unavailable; no local executor fallback was used',
        503, {'reason': f'{type(exc).__name__}: {exc}'})



class ArtifactService:
    """Bounded metadata and controlled files; never eager-load a dataset."""
    def __init__(self, application):
        self.app = application

    def list(self, job_id):
        job = self.app.jobs.details(job_id)
        artifacts = []
        for item in (job.get('report') or {}).get('artifacts', []):
            artifact_id = item.get('artifact_id') or item.get('id')
            if not artifact_id:
                # Legacy reports can carry a bare descriptor; listing must stay
                # readable instead of failing the whole index with a KeyError.
                artifacts.append({**item, 'job_id': job_id, 'available': False, 'href': ''})
                continue
            artifacts.append({**item, 'artifact_id': artifact_id, 'job_id': job_id,
                              'available': bool(item.get('disk_uri')),
                              'href': f'/api/v1/jobs/{job_id}/artifacts/{artifact_id}/file'})
        reports, figures = [], []
        for index, step in enumerate((job.get('summary') or {}).get('steps', [])):
            if not step.get('export_path'):
                continue
            href = f'/api/v1/jobs/{job_id}/reports/{index}'
            reports.append({'index': index, 'name': step.get('name'), 'inputs': step.get('inputs', []),
                            'parameters': step.get('params', {}), 'href': href})
            for figure in step.get('figures', []):
                if not isinstance(figure, dict) or not figure.get('format'):
                    continue
                query = {'format': figure['format']}
                if figure.get('id') is not None:
                    query['figure_id'] = figure['id']
                figures.append({**figure, 'job_id': job_id, 'report_index': index,
                                'producer': step.get('name'), 'href': href + '/figure?' + urlencode(query)})
        return {'schema_version': 1, 'job_id': job_id, 'status': job['status'],
                'artifacts': artifacts, 'reports': reports, 'figures': figures,
                'provenance': {'graph': f'/api/v1/jobs/{job_id}',
                               'operator_generation': (job.get('plugins') or {}).get('generation'),
                               'parameters': f'/api/v1/jobs/{job_id}/parameters',
                               'execution': job.get('graph', {}).get('runtime', {}).get('execution'),
                               'run_id': (job.get('summary') or {}).get('run_id')}}

    def metadata(self, job_id, artifact_id):
        found = next((item for item in self.list(job_id)['artifacts'] if item['artifact_id'] == artifact_id), None)
        if found is None:
            raise KeyError('Unknown artifact')
        return found

    def file(self, job_id, artifact_id, role=None):
        backend = self.app.jobs.backend(job_id)
        if role:
            return backend.artifact_file(job_id, artifact_id, role)
        path, descriptor = backend.artifact(job_id, artifact_id)
        if descriptor.get('kind') != 'file':
            return path
        # A file artifact's cached payload is the export manifest (files.json), not
        # the file a user asked to download. Resolve a concrete role so /file always
        # streams data and an explicit ?role= still selects another export.
        try:
            payload = read_json(path)
        except (OSError, ValueError):
            return path
        files = payload.get('files') if isinstance(payload, dict) else None
        if not isinstance(files, dict) or not files:
            return path
        preferred = 'data' if 'data' in files else sorted(files)[0]
        return backend.artifact_file(job_id, artifact_id, preferred)

    def preview(self, job_id, artifact_id, offset=0, limit=20):
        return self.app.jobs.backend(job_id).preview(job_id, artifact_id, offset=offset, limit=limit)

    def report(self, job_id, index):
        return self.app.jobs.backend(job_id).export_file(job_id, index)

    def figure(self, job_id, index, format=None, figure_id=None):
        return self.app.jobs.backend(job_id).figure_file(job_id, index, format=format, figure_id=figure_id)

    def results(self, job_id):
        return self.app.jobs.backend(job_id).result_files(job_id)

    def result(self, job_id, path):
        return self.app.jobs.backend(job_id).result_file(job_id, path)
