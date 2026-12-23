"""Studio assets and job history. Execution requires docs/protocol/capsule-run.md."""
from dataclasses import dataclass
from datetime import datetime, timezone
import getpass
import json
import math
import os
import socket
from pathlib import Path, PurePosixPath, PureWindowsPath
import sys
import threading
import time
import uuid

from operon.run_log import append_event

from .graph import GraphError, compile_graph
from .models import Graph
from .routes import RouteLibrary
from .storage import FileLock, atomic_json, io_path
from .admission import HostAdmission


def safe_json(value):
    if isinstance(value, float) and not math.isfinite(value):
        return None
    if isinstance(value, dict):
        return {str(k): safe_json(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [safe_json(v) for v in value]
    numpy = sys.modules.get("numpy")
    scalar_type = vars(numpy).get("generic") if numpy is not None else None
    if scalar_type is not None and isinstance(value, scalar_type):
        return safe_json(value.item())
    return value


def read_json(path, default=None):
    target = io_path(path)
    # Windows reports a read that races an atomic replace as a permission error
    # (sharing violation), so a state file shared by the desktop and an MCP
    # window must be retried instead of crashing the reader.
    for attempt in range(6):
        try:
            return json.loads(target.read_text(encoding="utf-8"))
        except (FileNotFoundError, json.JSONDecodeError):
            return default
        except PermissionError:
            if attempt == 5:
                return default
            time.sleep(0.02 * (attempt + 1))
    return default


def write_json(path, value):
    atomic_json(path, safe_json(value))


def _glob_paths(directory, pattern):
    """Enumerate through native I/O, keeping service/public paths logical."""
    directory = Path(directory)
    native = io_path(directory)
    return (directory / path.relative_to(native) for path in native.glob(pattern))


# Upper bound for a text table preview; wide artifacts stay readable without
# flooding an HTTP/MCP response with a single row.
TABLE_PREVIEW_COLUMNS = 64


class PoolSubmissionError(GraphError):
    code = 'engine_unavailable'
    status = 503


@dataclass
class Settings:
    root: Path
    data_dir: Path
    dist_dir: Path
    max_upload: int | None = None
    testing: bool = False
    code_root: Path | None = None
    desktop: bool = False
    profile: dict | None = None
    builtin_routes: bool = False
    instance_url: str | None = None
    input_roots: list[Path] | None = None
    admission_dir: Path | None = None
    manifest_only_registry: bool = False
    # Tests can explicitly choose a real managed pool; old unit fixtures remain
    # in-process so they never create a daemon in the user's account.
    engine_mode: str | None = None
    engine_journal: bool = True
    engine_dir: Path | None = None
    pool_address: str | None = None
    pool_token: str | None = None
    pool_principal: str | None = None
    worker_python: str | None = None
    library_root: Path | None = None
    # Trusted browser origins; empty means loopback only. ``allow_remote`` is the
    # explicit ``operon serve --allow-remote`` opt-in, never a default.
    allowed_origins: tuple = ()
    allow_remote: bool = False


class JobService:
    def __init__(self, settings, catalog, *, pool=None, principal=None):
        self.settings, self.base_catalog = settings, catalog
        self.pool = pool
        self._pool_principal = principal
        self._configured_engine_mode = (os.environ.get('OPERON_ENGINE_MODE') or
                                        settings.engine_mode or ('legacy' if settings.testing else 'pool'))
        self.pool_address = None if pool is not None else (os.environ.get('OPERON_POOL_ADDRESS') or
                                                         settings.pool_address)
        self.pool_token = (os.environ.get('OPERON_POOL_TOKEN') or
                           settings.pool_token)
        self.pool_managed = (pool is None and not self.pool_address and
                             self._configured_engine_mode in ('auto', 'pool'))
        self.pool_remote = pool is None and (bool(self.pool_address) or self.pool_managed)
        self.pool_principal = (os.environ.get('OPERON_POOL_PRINCIPAL') or
                               settings.pool_principal or
                               os.environ.get('OPERON_ENGINE_PRINCIPAL') or
                               getpass.getuser())
        self.pool_client = None
        self.pool_session_id = None
        self.pool_error = None
        self._pool_session_lock = threading.RLock()
        self.remotes = None
        self.root = settings.root.resolve()
        if settings.input_roots is None:
            settings.input_roots = list(dict.fromkeys([self.root, (settings.code_root or self.root).resolve()]))
        self.directory = settings.data_dir.resolve()
        from operon.plugins import PluginManager
        self.plugins = PluginManager(self.directory, manifest_only=settings.manifest_only_registry,
                                     python=settings.worker_python,
                                     library_root=settings.library_root)
        self._start_base_library_bootstrap()
        try:
            from operon.library_install import ensure_environments
            ensure_environments(self.plugins)
        except Exception as error:
            print(f"warning: could not restore library environments: {error}", file=sys.stderr)
        from operon.dependencies import DependencySession
        self.dependencies = DependencySession(self.plugins)
        self.dependencies.sync(self.plugins.state())
        self.catalog = self.plugins.extend_catalog(catalog)
        self._catalog_stamp = None
        self._catalog_lock = threading.Lock()
        self._refresh_guard = threading.Lock()
        self._refreshing = False
        self._last_catalog_poll = 0.0
        self._catalog_version = 0
        if not self.directory.is_relative_to(self.root):
            raise ValueError("Studio data directory must be inside the project")
        self.jobs_dir = self.directory / "jobs"
        self.assets_dir = self.directory / "assets"
        io_path(self.jobs_dir).mkdir(parents=True, exist_ok=True)
        io_path(self.assets_dir).mkdir(exist_ok=True)
        self.lock = FileLock(self.directory / ".jobs.lock")
        self.processes, self.threads, self.jobs = {}, {}, {}
        self._closed = threading.Event()
        self.engine_error = None
        import psutil
        self.owner = {"pid": os.getpid(), "created": psutil.Process().create_time(), "service_id": uuid.uuid4().hex}
        admission_dir = settings.admission_dir or (self.root / '.admission' if settings.testing else None)
        self.admission = None if self.pool_remote else HostAdmission(admission_dir)
        self.engine = self.scheduler = self.coordinator = None
        self._engine_journal = None
        with self.lock:
            self._refresh_jobs()
            self.demo = self._demo()
            write_json(self.directory / "operators.json", self.catalog)
        self.routes = RouteLibrary(self.directory / "workflows", self.catalog, self.root,
                                   self.graph_catalog, input_roots=settings.input_roots)
        if settings.builtin_routes:
            self.routes.install_builtins()
        self.shadow_decisions = 0
        self.artifact_committer = None
        if self.pool_remote:
            self.engine_mode = 'pool'
            self.environment_error = None
            self.environment_guard = self._open_environment_guard()
            self._wrap_environment_mutations()
            from operon.pool_service import PoolClient
            try:
                if self.pool_managed:
                    from operon.managed_pool import ManagedPoolClient
                    self.pool_client = ManagedPoolClient(settings, principal=self.pool_principal)
                else:
                    host, port = self.pool_address.rsplit(':', 1)
                    self.pool_client = PoolClient((host, int(port)), self.pool_token,
                                                  timeout=60)
            except (ValueError, TypeError) as exc:
                self.pool_error = f'invalid pool address: {exc}'
        elif pool is not None:
            # The pool owns the shared journal and any outstanding leases.
            self.engine = pool.workspace_engine(self.root, self._pool_principal)
            self._engine_journal = self.engine.journal
            self.engine_mode = 'coordinator'
            self.environment_error = None
            self.environment_guard = pool.environment_guard
            self._wrap_environment_mutations()
            from operon.engine.artifacts import ArtifactCommitter
            self.artifact_committer = ArtifactCommitter(self.jobs_dir, self.engine.store)
        else:
            self.engine = self._open_engine(settings)
            self._engine_journal = getattr(self.engine, 'journal', None)
            self.engine_mode = getattr(self.engine, 'mode', self._configured_engine_mode)
            self.environment_error = None
            self.environment_guard = self._open_environment_guard()
            self._wrap_environment_mutations()

    def _open_environment_guard(self):
        try:
            from operon.engine.environment import EnvironmentGuard
            path = os.environ.get('OPERON_ENVIRONMENT_GATE')
            if not path:
                if self.admission is None:
                    path = self.directory / 'environment-gate.json'
                else:
                    # Sibling of the shared admission ledger, not a workspace path.
                    path = self.admission.directory.parent / 'environment-gate.json'
            return EnvironmentGuard(path)
        except Exception as exc:  # noqa: BLE001 - reported and fails closed at launch
            self.environment_error = f'{type(exc).__name__}: {exc}'
            return None

    def environment_identity(self, *, directory=None, plugins_lock=None):
        """Resolve the real interpreter/dependency generation, not a workspace.

        Workspaces and installation directories that use the same interpreter
        therefore share one exclusion domain.  The code root is intentionally
        excluded from the identity.
        """
        from operon.engine.environment import environment_identity
        lock = plugins_lock
        if lock is None:
            try:
                lock = read_json((directory or self.jobs_dir) / 'plugins.lock.json', {})
            except (OSError, TypeError):
                lock = {}
        python = None
        try:
            python = self.plugins.python_for(lock or {})
        except Exception as exc:
            from operon.engine.environment import EnvironmentGuardError
            raise EnvironmentGuardError('Cannot resolve the execution interpreter for environment locking') from exc
        return environment_identity(
            python or sys.executable)

    def _wrap_environment_mutations(self):
        """Serialize extension/environment replacement against running attempts."""
        guard = self.environment_guard
        if guard is None:
            return
        original = self.plugins._install_many

        def guarded(*args, **kwargs):
            guard = self.execution_environment_guard()
            with guard.maintenance(owner=self.owner, kind='plugin-install',
                                   environment=self.environment_identity()):
                return original(*args, **kwargs)

        self.plugins._install_many = guarded

    def _shared_environment_guard(self):
        """Open the pool gate file without registering this workspace.

        The gate lives beside the shared admission ledger, so installs can take
        their maintenance lock without a pool round-trip.  Asking the pool for
        it used to register the workspace first, and registration builds a
        JobService whose PluginManager waits for the plugin lock the install
        path already holds - that deadlocked every library install for a full
        client timeout while the pool had not seen this workspace yet.
        """
        from operon import managed_pool
        from operon.engine.environment import EnvironmentGuard
        path = os.environ.get('OPERON_ENVIRONMENT_GATE')
        if not path:
            try:
                admission, _ = managed_pool.locations(self.settings)
            except Exception:  # noqa: BLE001 - fall back to the documented default
                admission = Path.home() / '.operon' / 'admission' / socket.gethostname()
            path = Path(admission).parent / 'environment-gate.json'
        return EnvironmentGuard(path)

    def execution_environment_guard(self):
        if self.pool_remote and (self.environment_guard is None or
                                 str(getattr(self.environment_guard, 'path', '')).startswith(str(self.root))):
            self.environment_guard = self._shared_environment_guard()
        if self.environment_guard is None:
            raise PoolSubmissionError('The execution environment gate is unavailable')
        return self.environment_guard

    def _open_engine(self, settings):
        """Open the historical journal without claiming or scheduling work."""
        if os.environ.get('OPERON_ENGINE_DISABLE', '').strip().lower() in ('1', 'true', 'yes'):
            return None
        try:
            from operon.engine.facade import EngineRuntime
            runtime = EngineRuntime.open(
                data_dir=settings.engine_dir,
                workspace_root=self.root, admission=self.admission,
                mode=self._configured_engine_mode, journal=settings.engine_journal)
            if runtime.error:
                self.engine_error = runtime.error
            return runtime
        except Exception as exc:  # noqa: BLE001 - keep history available without the journal
            self.engine_error = f'{type(exc).__name__}: {exc}'
            return None

    def graph_catalog(self, graph):
        from .source_paths import remote_profile
        if self.remotes and remote_profile(graph):
            return self.remotes.catalog(graph)
        # Validation and dependency receipts must not observe a half-replaced
        # catalog while a background refresh is running.
        with self._catalog_lock:
            return self.plugins.catalog_for(graph, self.base_catalog)

    @property
    def catalog_version(self):
        return self._catalog_version

    def prepare_graph(self, graph):
        # Preparing is metadata only: it freezes parameters and reports the
        # interface. The absolute-local-folder rule governs copying inputs to a
        # remote host, so it belongs to validate/launch, not here.
        from .source_paths import remote_profile
        from .parameters import freeze_graph
        from .routes import prepare_interface
        if self.remotes and remote_profile(graph):
            return self.remotes.prepare(graph)
        graph = self.plugins.pin(graph)
        catalog = self.graph_catalog(graph)
        return prepare_interface(freeze_graph(graph, catalog, self.root, input_roots=self.settings.input_roots),
                                 catalog, self.root, input_roots=self.settings.input_roots)

    def validate_graph(self, graph, require_files=True):
        from .source_paths import remote_profile
        from .contracts import analyze_graph

        if self.remotes and remote_profile(graph):
            return self.remotes.call(remote_profile(graph), 'validate', {'graph': graph.model_dump(mode='json'),
                                                                       'require_files': require_files})
        catalog = self.graph_catalog(graph)
        manifest, order = compile_graph(graph, catalog, self.root, require_files=require_files,
                                        input_roots=self.settings.input_roots)
        return {'valid': True, 'order': order, 'manifest': manifest,
                'contracts': analyze_graph(graph, catalog, self.root, input_roots=self.settings.input_roots)}

    def refresh_catalog(self):
        stamp = self.plugins.catalog_stamp()
        if stamp is not None and stamp == self._catalog_stamp:
            return False
        # Record the stamp from BEFORE reading. A concurrent atomic replace
        # must invalidate the next read, rather than hiding its generation.
        state = self.plugins.state()
        changed = state["generation"] != self.catalog.get("plugin_generation")
        if not changed:
            self._catalog_stamp = stamp
            return False
        # Build the next generation before taking the catalog lock: requests
        # must keep reading the previous complete catalog while this runs
        # instead of blocking behind a multi-second rebuild.
        self.dependencies.sync(state)
        value = self.plugins._catalog(state, self.base_catalog)
        with self._catalog_lock:
            catalog = {**self.catalog, **value}
            self.catalog = catalog
            self.routes.catalog = catalog
            self._catalog_version += 1
            write_json(self.directory / "operators.json", self.catalog)
            if self.remotes is not None:
                self.remotes.invalidate_build()
        self._catalog_stamp = stamp
        return True

    def request_catalog_refresh(self, min_interval=1.0):
        """Schedule a background catalog refresh without blocking the request."""
        now = time.monotonic()
        with self._refresh_guard:
            if self._refreshing or now - self._last_catalog_poll < min_interval:
                return False
            self._last_catalog_poll = now
            self._refreshing = True

        def work():
            try:
                self.refresh_catalog()
            finally:
                with self._refresh_guard:
                    self._refreshing = False

        threading.Thread(target=work, name="operon-catalog-refresh", daemon=True).start()
        return True

    def _journal_run(self, job):
        engine = getattr(self, 'engine', None)
        if job.get('scheduling') != 'coordinator' or getattr(engine, 'store', None) is None:
            return None
        try:
            run = engine.store.run(job['id'])
        except KeyError:
            return None
        except Exception as exc:  # noqa: BLE001 - historical files remain readable
            self.engine_error = f'job journal: {type(exc).__name__}: {exc}'
            return None
        if (run.get('workspace_id') != engine.workspace_id or run.get('principal') != engine.principal
                or (job.get('principal') and job['principal'] != engine.principal)):
            return None
        return run

    def _job_snapshot(self, record):
        """Apply verified admission outcomes in memory only."""
        if any(io_path(p).is_symlink() or (hasattr(p, 'is_junction') and io_path(p).is_junction())
               for p in (record, record.parent, self.jobs_dir)):
            return None
        job = read_json(record)
        if (not isinstance(job, dict) or job.get('id') != record.parent.name
                or not isinstance(job.get('status'), str)):
            return None
        if job.get('status') in ('queued', 'preparing', 'running', 'recovery_required'):
            run = self._journal_run(job)
            if (run and job['status'] in ('queued', 'preparing')
                    and run.get('status') in ('failed', 'cancelled')):
                status = run['status']
                error = run.get('error') or ('The run was cancelled' if status == 'cancelled'
                                             else 'The run failed during admission')
                job.update(status=status, error=error, finished_at=run.get('finished_at'),
                           logs_complete=True, queued_reason=None,
                           admission={'status': status, 'reason': run.get('reason'), 'error': error})
                if status == 'cancelled':
                    job.update(cancel_requested=True, cancel_state='stopped')
            elif run and run.get('cancel_requested'):
                job.update(cancel_requested=True, cancel_state='requesting')
        return job

    def _refresh_jobs(self):
        # Reading an archive cannot confer authority over an old launcher or its children.
        jobs = {}
        for record in _glob_paths(self.jobs_dir, '*/job.json'):
            job = self._job_snapshot(record)
            if job:
                jobs[job['id']] = job
        self.jobs = jobs

    def _demo(self):
        path = self.assets_dir / "expression-demo.csv"
        if not io_path(path).exists():
            import csv, random
            rng = random.Random(42)
            with io_path(path).open('w', newline='', encoding='utf-8') as handle:
                writer = csv.writer(handle)
                writer.writerow(f"gene_{i+1:02d}" for i in range(24))
                for row in range(128):
                    writer.writerow('nan' if rng.random() < .015 else f"{rng.gauss(0, 1) + (2 if row < 64 and col < 6 else 0):.5f}" for col in range(24))
        return {
            "schema_version": 2, "name": "表达矩阵 · 质量控制与降维", "base_dir": ".",
            "memory": {"enabled": True, "auto_spill": True},
            "nodes": [
                {"id": "expression", "kind": "source", "title": "表达矩阵", "position": {"x": 60, "y": 160},
                 "source": {"path": str(path.relative_to(self.root)).replace("\\", "/"), "dims": ["sample", "feature"],
                            "labels": {"sample": "auto", "feature": "builtin"}, "args": {}}},
                {"id": "quality", "kind": "operator", "operator": "missing", "title": "缺失值过滤",
                 "position": {"x": 340, "y": 160}, "params": {"dim": "feature", "threshold": .05, "output": "clean"}},
                {"id": "pca", "kind": "operator", "operator": "pca", "title": "主成分分析",
                 "position": {"x": 620, "y": 60}, "params": {"dim": "feature", "n_components": 2, "output": "pcs"}},
                {"id": "summary", "kind": "operator", "operator": "describe", "title": "数据概览",
                 "position": {"x": 620, "y": 260}, "params": {}}
            ],
            "edges": [{"id": "expression-quality", "source": "expression", "target": "quality", "targetHandle": "in-0", "sourceHandle": "out"},
                      {"id": "quality-pca", "source": "quality", "target": "pca", "targetHandle": "in-0", "sourceHandle": "out"},
                      {"id": "quality-summary", "source": "quality", "target": "summary", "targetHandle": "in-0", "sourceHandle": "out"}]
        }

    def _ensure_pool_session(self):
        with self._pool_session_lock:
            if self._closed.is_set():
                raise PoolSubmissionError('The application service is closing; no new pool work was submitted')
            if self.pool_client is None:
                raise PoolSubmissionError(self.pool_error or
                                          'The shared pool is not configured for this service')
            if self.pool_session_id:
                return self.pool_session_id
            try:
                record = self.pool_client.open_session(self.root, principal=self.pool_principal)
                self.pool_session_id = record['session_id']
                self.pool_error = None
                return self.pool_session_id
            except Exception as exc:  # noqa: BLE001 - pool failure is explicit, never local fallback
                self.pool_error = f'{type(exc).__name__}: {exc}'
                error = PoolSubmissionError(f'The shared pool is unavailable: {type(exc).__name__}: {exc}')
                error.code = getattr(exc, 'code', error.code)
                error.details = getattr(exc, 'details', {})
                raise error from exc

    def launch(self, graph: Graph, *, request_id=None, principal=None):
        from operon.documents import capsule_required
        raise capsule_required()

    def _commit_job_artifacts(self, payload, result):
        """Publish the final JobService output as an immutable artifact receipt."""
        if self.artifact_committer is None:
            return {}
        run, unit = payload['run'], payload['unit']
        attempt = payload.get('attempt') or payload
        job_id = run['id']
        job = self.jobs.get(job_id) or {}
        output = Path(job.get('output_dir') or (self.jobs_dir / job_id / 'output'))
        if not output.is_dir():
            return {}
        files = []
        for base, directories, names in os.walk(io_path(output)):
            directories[:] = [name for name in directories
                              if not (Path(base) / name).is_symlink()]
            for name in names:
                path = Path(base) / name
                if path.is_symlink():
                    continue
                files.append(path.relative_to(io_path(output)).as_posix())
        if not files:
            return {}
        receipt = self.artifact_committer.commit_existing(
            attempt=attempt, unit=unit, fence=int(attempt['fence']),
            source_root=output, files=files, run_id=job_id,
            metadata={'job_id': job_id, 'status': result.state,
                      'plugin_generation': (payload.get('run', {}).get('plan', {})
                                            .get('execution', {}) or {}).get('plugin_generation')})
        with self.lock:
            current = self.jobs.get(job_id) or self.require(job_id)
            current['artifact_committed'] = bool(receipt)
            current['artifact_id'] = receipt.get('artifact_id') if receipt else None
            write_json(self.jobs_dir / job_id / 'job.json', current)
        return receipt

    def _shadow_decision(self, job):
        """Record what the pool policy would decide without taking authority.

        Shadow/coordinator-labelled installations compute diagnostics only.
        No lease is created and no scheduler decision is changed.
        """
        if self.engine_mode not in ('shadow', 'coordinator'):
            return
        engine = getattr(self, 'engine', None)
        if engine is None or getattr(engine, 'store', None) is None or self._engine_journal is None:
            return
        try:
            from operon.engine.contracts import ResourceRequest
            from operon.engine.policy import Demand, Usage, aggregate, select_ready
            allocation = job['allocation']
            demand = Demand(
                key=job['id'], principal=engine.principal, project='default',
                requirement=ResourceRequest(
                    managed_budget_bytes=int(allocation.get('budget_bytes', 0)),
                    process_reservation_bytes=int(allocation.get('reserved_bytes', 0)),
                    cpu_threads=int(allocation.get('cpu_threads', 1))),
                age_seconds=0.0, submitted_at=time.time(), run_id=job['id'])
            snapshot = engine.resources.snapshot()
            usage = aggregate([{'principal': lease.get('principal') or '',
                                'ram': lease['committed'].process_reservation_bytes,
                                'cpu': lease['committed'].cpu_threads}
                               for lease in engine.store.lease_details(engine.spec.pool_id)
                               if lease.get('principal')])
            selection = select_ready([demand], capacity=snapshot.capacity, free=snapshot.free,
                                     usage=usage, cpu_capacity=engine.spec.cpu_threads)
            self.shadow_decisions += 1
            self._engine_journal.record_event(
                'shadow_decision', job_id=job['id'], would_admit=bool(selection.chosen),
                reason=(selection.deferred[0]['reason'] if selection.deferred else
                        selection.infeasible[0]['reason'] if selection.infeasible else 'admit'),
                free_bytes=snapshot.free.ram, requested_bytes=demand.ram,
                reservation=selection.reservation, mode=self.engine_mode)
        except Exception as exc:  # noqa: BLE001 - diagnostics never change execution
            self._engine_journal.record_event('shadow_error', job_id=job['id'],
                                              error=f'{type(exc).__name__}: {exc}')

    def _start_base_library_bootstrap(self):
        """Install the bundled base library without blocking the first start.

        A fresh Windows install used to spend up to fifteen minutes inside
        this single call while the HTTP server was not listening yet, so the
        desktop shim timed out.  The import is idempotent and guarded by the
        plugin lock, so running it in the background is safe: the server
        answers ``/health`` immediately and the palette fills in as soon as
        the base library is imported.
        """
        if getattr(self, '_base_bootstrap_started', False):
            return
        self._base_bootstrap_started = True

        def _run():
            try:
                self._bootstrap_base_library()
            except Exception as error:  # never let the bootstrap kill startup
                print(f'warning: could not install the bundled base library: {error}',
                      file=sys.stderr)

        thread = threading.Thread(target=_run, name='operon-base-library', daemon=True)
        thread.start()
        self._base_bootstrap_thread = thread

    def _bootstrap_base_library(self):
        """Install the operator library shipped with a fresh installation.

        A packaged Studio includes one base library under ``library/base``.  It
        is imported once, on first start, so a new install can run workflows
        without a separate library ZIP.  Later imports remain independent
        branches; deleting every branch keeps the marker and does not silently
        resurrect the base library.
        """
        root = Path(self.settings.code_root or self.root)
        directory = root / 'library' / 'base'
        bundles = sorted(directory.glob('*.operon-library.zip')) if directory.is_dir() else []
        if not bundles:
            return
        marker = Path(self.plugins.directory) / 'base-library.json'
        state = self.plugins.state()
        # The marker records that a base library *was* installed; it must not
        # stop the recovery when that library is gone (an interrupted upgrade
        # or a delete leaves a valid marker behind and an empty palette).
        if state.get('libraries'):
            return
        from operon.library_install import install_library
        try:
            result = install_library(self.plugins, bundles[-1])
        except Exception as error:  # a base library must never block startup
            print(f'warning: could not install the bundled base library: {error}',
                  file=sys.stderr)
            return
        base = io_path(marker)
        base.parent.mkdir(parents=True, exist_ok=True)
        base.write_text(json.dumps({'bundle': bundles[-1].name,
                                    'library': result.get('library')}), encoding='utf-8')

    def _start_coordinated(self, job_id, attempt_id, committed):
        from operon.documents import capsule_required
        raise capsule_required()

    def resources(self):
        if self.pool_remote:
            try:
                self._ensure_pool_session()
                status = self.pool_client.status()
                coordinator = status.get('coordinator') or {}
                pool = coordinator.get('pool') or {}
                return {
                    'capacity_bytes': pool.get('capacity_bytes', 0),
                    'reserved_bytes': ((pool.get('used') or {}).get('ram') or 0),
                    'free_bytes': ((pool.get('free') or {}).get('ram') or 0),
                    'cpu_capacity': ((pool.get('pool') or {}).get('cpu_threads') or 0),
                    'cpu_reserved': ((pool.get('used') or {}).get('cpu') or 0),
                    'queued_jobs': sum(job['status'] == 'queued' for job in self.jobs.values()),
                    'scheduler_error': None,
                    'pool': status,
                    'engine': {'available': True, 'mode': 'pool', 'pool': status},
                    'environment_gate': self._environment_status(),
                }
            except Exception as exc:  # noqa: BLE001 - report the unavailable authority
                self.pool_error = f'{type(exc).__name__}: {exc}'
                return {'capacity_bytes': 0, 'reserved_bytes': 0, 'free_bytes': 0,
                        'cpu_capacity': 0, 'cpu_reserved': 0,
                        'queued_jobs': sum(job['status'] == 'queued' for job in self.jobs.values()),
                        'scheduler_error': None,
                        'engine': {'available': False, 'mode': 'pool', 'error': self.pool_error},
                        'environment_gate': self._environment_status()}
        with self.lock:
            result = self.admission.resources()
            result['queued_jobs'] = sum(job['status'] == 'queued' for job in self.jobs.values())
            result['scheduler_error'] = getattr(self, 'scheduler_error', None)
            result['engine'] = self._engine_status()
            result['environment_gate'] = self._environment_status()
            return result

    def _environment_status(self):
        guard = getattr(self, 'environment_guard', None)
        if guard is None:
            return {'available': False, 'error': self.environment_error}
        try:
            status = guard.status()
            status['error'] = self.environment_error
            return status
        except Exception as exc:  # noqa: BLE001 - diagnostics never break scheduling
            return {'available': False, 'error': f'{type(exc).__name__}: {exc}'}

    def _engine_status(self):
        if self.pool_remote:
            try:
                self._ensure_pool_session()
                status = self.pool_client.status()
                return {'available': True, 'mode': 'pool', 'pool': status,
                        'error': self.pool_error}
            except Exception as exc:  # noqa: BLE001 - diagnostics never break scheduling
                return {'available': False, 'mode': 'pool',
                        'error': f'{type(exc).__name__}: {exc}'}
        engine = getattr(self, 'engine', None)
        if engine is None:
            return {'available': False, 'error': self.engine_error, 'mode': self.settings.engine_mode}
        try:
            status = engine.status()
        except Exception as exc:  # noqa: BLE001 - diagnostics must never break scheduling
            return {'available': False, 'error': f'{type(exc).__name__}: {exc}',
                    'mode': self.settings.engine_mode}
        status['error'] = self.engine_error
        status['shadow_decisions'] = getattr(self, 'shadow_decisions', 0)
        return status

    def _launcher_event(self, job, event, **details):
        # Separate journal: the parent never competes with the worker's JSONL writer.
        try:
            append_event(self.jobs_dir / job["id"] / "launcher.events.jsonl", event, **details)
        except OSError as exc:
            job["log_error"] = str(exc)
        journal = getattr(self, '_engine_journal', None)
        if journal is not None:
            # The durable engine journal is an index, not a second execution
            # authority; a failure here must not lose the launcher event file.
            try:
                journal.record_event(event, job_id=job.get('id'), **details)
            except Exception as exc:  # noqa: BLE001
                self.engine_error = f'event journal failed: {type(exc).__name__}: {exc}'

    def _output_dir(self, key):
        """Resolve the run output directory, including task-folder results."""
        job = getattr(self, 'jobs', {}).get(key)
        if not job:
            job = read_json(self.jobs_dir / key / "job.json") or {}
        value = job.get("output_dir")
        return Path(value) if value else (self.jobs_dir / key / "output")

    def result_files(self, key):
        """List every file below this job's result directory."""
        self.require(key)
        root = Path(self._output_dir(key)).resolve()
        files = []
        if io_path(root).is_dir():
            for path in sorted(root.rglob('*')):
                try:
                    if path.is_symlink() or not io_path(path).is_file():
                        continue
                    stat = io_path(path).stat()
                except OSError:
                    continue
                files.append({'path': path.relative_to(root).as_posix(), 'bytes': stat.st_size,
                              'modified': stat.st_mtime})
        return {'job_id': key, 'root': str(root), 'files': files,
                'total_bytes': sum(item['bytes'] for item in files)}

    def result_path(self, key, relative):
        """Resolve one file below the result directory, rejecting traversal."""
        self.require(key)
        value = Path(str(relative).replace('\\', '/'))
        if value.is_absolute() or any(part in ('..', '') for part in value.parts):
            raise ValueError('Invalid result path')
        root = Path(self._output_dir(key)).resolve()
        path = (root / value).resolve()
        if path != root and root not in path.parents:
            raise ValueError('Invalid result path')
        if not io_path(path).is_file():
            raise KeyError('Result file does not exist')
        from operon.bytecode import filesystem_path
        return Path(filesystem_path(path))

    def result_file(self, key, relative):
        """Adapter alias for result_path with the same containment checks."""
        return self.result_path(key, relative)

    def require(self, key):
        # Jobs created by the other launcher become visible without restarting.
        with self.lock:
            if not isinstance(key, str) or not key.replace("-", "").replace("_", "").isalnum():
                raise KeyError("找不到这次运行。")
            value = self._job_snapshot(self.jobs_dir / key / "job.json")
            if value is None:
                self.jobs.pop(key, None)
                raise KeyError("找不到这次运行。")
            self.jobs[key] = value
            return value

    def events_path(self, key):
        self.require(key)
        paths = list(_glob_paths(self._output_dir(key) / "runs", "*/events.jsonl"))
        return paths[0] if paths else None

    def event_paths(self, key):
        self.require(key)
        directory = self.jobs_dir / key
        return [p for p in [directory / "launcher.events.jsonl",
                *sorted(_glob_paths(self._output_dir(key) / "runs", "*/events.jsonl"))] if io_path(p).is_file()]

    def console_snapshot(self, key, job, previous=None, limit=64 * 1024):
        """A bounded display tail; the downloadable file remains complete."""
        path = self.jobs_dir / key / "console.log"
        try:
            stat = io_path(path).stat()
            signature = (stat.st_size, stat.st_mtime_ns, job.get("status"), job.get("error"))
            if signature == previous:
                return signature, None
            if stat.st_size:
                with io_path(path).open("rb") as file:
                    file.seek(max(0, stat.st_size - limit))
                    content = file.read(limit).decode("utf-8", errors="replace")
                return signature, {"console": content, "console_truncated": stat.st_size > limit}
        except FileNotFoundError:
            signature = (None, job.get("status"), job.get("error"))
            if signature == previous:
                return signature, None
        # Old empty files are evidence too: display a fallback without rewriting them.
        content = f"No worker output was captured for this run.\nStatus: {job['status']}\n"
        if job.get("error"):
            content += f"Recorded error: {job['error']}\n"
        return signature, {"console": content, "console_truncated": False}

    def details(self, key):
        if self.remotes and self.remotes.owns(key):
            return self.remotes.job(key)
        if self.pool_remote:
            self._ensure_pool_session()
            return self.pool_client.details(self.root, key, principal=self.pool_principal)
        with self.lock:
            job = dict(self.require(key))
            queued = sorted((value for value in self.jobs.values() if value['status'] == 'queued'),
                            key=lambda value: value['created_at'])
            job['queue_position'] = next((index + 1 for index, value in enumerate(queued) if value['id'] == key), None)
            job['lifecycle'] = self._lifecycle(job)
        # File reads and progress parsing happen on a snapshot, outside the
        # state lock: a large report must not block another client's status.
        directory = Path(job.get("output_dir") or (self.jobs_dir / key / "output"))
        summary = read_json(directory / "run_summary.json")
        job["summary"] = summary
        job['progress'] = self._progress(job)
        report = None
        if summary and summary.get("memory_report"):
            try:
                report = read_json(self._record_path(key, summary["memory_report"], summary))
            except KeyError:
                report = None
        if report:
            # Reports retain original audit locations on disk. API paths follow a moved workspace.
            for artifact in report.get("artifacts", []):
                if artifact.get("disk_uri"):
                    try:
                        path = self._record_path(key, artifact["disk_uri"], summary)
                    except KeyError:
                        # Released spill files are audit entries, not durable results.
                        # Preserve their recorded location without exposing it as a link.
                        artifact["disk_available"] = False
                    else:
                        artifact["disk_uri"] = str(path)
                        artifact["disk_available"] = path.exists()
            job["spill_counts"] = self.spill_counts(key)
        job["report"] = report
        return safe_json(job)

    def _lifecycle(self, job):
        """Distinguish computation, publication, process exit and release."""
        lease_state = None
        attempt_id = job.get('coordinator_attempt')
        engine = getattr(self, 'engine', None)
        if attempt_id and engine is not None and getattr(engine, 'store', None) is not None:
            try:
                if self._journal_run(job) and any(
                        attempt['id'] == attempt_id for attempt in engine.store.attempts(job['id'])):
                    lease = engine.store.lease(attempt_id)
                    lease_state = (lease or {}).get('state')
            except Exception:  # noqa: BLE001 - diagnostics only
                lease_state = None
        resources_released = bool(job.get('resources_released'))
        if lease_state is not None:
            resources_released = lease_state == 'released'
        return {
            'compute_complete': bool(job.get('compute_complete')),
            'artifact_committed': bool(job.get('artifact_committed')),
            'tree_exited': bool(job.get('tree_exited')),
            'resources_released': resources_released,
            'lease_state': lease_state,
            'resource_authority': 'coordinator' if attempt_id else 'legacy-admission',
        }

    def _progress(self, job):
        total = len(job.get('order', []))
        progress = dict(job.get('progress') or {'completed': 0, 'total': total, 'percent': 0})
        progress['phase'] = job['status']
        progress['total'] = total
        # Read a bounded journal tail, using real step indices instead of a
        # timer-derived percentage. Long-running tools remain at their step.
        paths = sorted(_glob_paths(self._output_dir(job['id']) / 'runs', '*/events.jsonl'))
        current = None
        if paths:
            with io_path(paths[-1]).open('rb') as stream:
                size = stream.seek(0, os.SEEK_END)
                stream.seek(max(0, size - 65536))
                lines = stream.read().decode('utf-8', errors='replace').splitlines()
            for line in lines:
                try: event = json.loads(line)
                except json.JSONDecodeError: continue
                if event.get('event') == 'step_started' and isinstance(event.get('index'), int):
                    current = event['index']
                    progress['completed'] = max(progress['completed'], current - 1)
                    progress['current'] = event.get('name')
                elif event.get('event') == 'step_finished':
                    completed = event.get('index', current)
                    if isinstance(completed, int):
                        progress['completed'] = max(progress['completed'], completed)
        if job['status'] == 'complete':
            progress['completed'] = total
            progress.pop('current', None)
        progress['completed'] = min(total, progress['completed'])
        progress['percent'] = round(100 * progress['completed'] / total, 1) if total else 0
        return progress

    def _record_path(self, key, value, summary):
        """Resolve current or historical paths without depending on the original machine."""
        directory = self._output_dir(key)
        # Read Windows-authored records on POSIX as well as POSIX records on Windows.
        path_type = PureWindowsPath if PureWindowsPath(value).drive or "\\" in value else PurePosixPath
        stored = path_type(value)
        if not stored.is_absolute():
            candidate = directory.joinpath(*stored.parts).resolve()
        else:
            old_task = path_type(summary.get("task_dir", str(directory)))
            candidate = None
            # Records may come from the legacy jobs/<key>/output layout or from
            # the task-folder results/<key> layout. Find the recorded workspace
            # root by trying the task directory's ancestors, then rebasing onto
            # the current workspace.
            for ancestor in (old_task, *old_task.parents):
                try:
                    relative = stored.relative_to(ancestor)
                except ValueError:
                    continue
                rebased = self.root.joinpath(*relative.parts).resolve()
                if rebased.exists():
                    candidate = rebased
                    break
            if candidate is None:
                raise KeyError("记录中的文件不在原工作目录内，请迁移完整工作目录。")
        if not candidate.is_relative_to(self.root):
            raise KeyError("记录中的路径超出当前工作目录。")
        return candidate

    def spill_counts(self, key):
        counts = {"planned": 0, "emergency": 0, "final": 0, "correction": 0}
        path = self.events_path(key)
        if path:
            with open(io_path(path), encoding="utf-8") as lines:
                for line in lines:
                    try:
                        item = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    if item.get("event") == "spill":
                        reason = item.get("reason")
                        category = ("final" if reason == "final_output" else "emergency" if reason in ("rss_pressure", "managed_pressure")
                                    else "correction" if reason in ("actual_output_size", "actual_input_size", "step_boundary") else "planned")
                        counts[category] += 1
        return counts

    def events(self, after=0, *, run_id=None, limit=200):
        if self.pool_remote:
            self._ensure_pool_session()
            page = self.pool_client.request('events.page', {
                'workspace': str(self.root), 'after': int(after), 'limit': int(limit),
                'session_id': self.pool_session_id, 'principal': self.pool_principal})
            return {**page, 'available': True}
        journal = getattr(self, '_engine_journal', None)
        if journal is None:
            return {'events': [], 'cursor': after, 'has_more': False, 'available': False}
        page = journal.page(after, limit=limit, run_id=run_id)
        return {**page.to_json(), 'available': True}

    def history(self):
        with self.lock:
            self._refresh_jobs()
            snapshots = [dict(value) for value in
                         sorted(self.jobs.values(), key=lambda j: j["created_at"], reverse=True)[:60]]
        local = [{**{k: value.get(k) for k in ("id", "name", "status", "created_at", "finished_at", "error")},
                  'progress': self._progress(value), 'allocation': value.get('allocation'),
                  'execution_parent_id': value.get('graph', {}).get('runtime', {}).get('execution_parent_id'),
                  'queued_reason': value.get('queued_reason')}
                 for value in snapshots]
        return sorted(local + (self.remotes.history() if self.remotes else []),
                      key=lambda item: item['created_at'], reverse=True)[:60]

    def cancel(self, key):
        if self.remotes and self.remotes.owns(key):
            return self.remotes.cancel(key)
        if self.pool_remote:
            self._ensure_pool_session()
            return self.pool_client.cancel(self.root, key,
                                           principal=self.pool_principal)
        job = self.require(key)
        if self.pool is not None and job.get('scheduling') == 'coordinator':
            return self.pool.cancel(self.root, key, principal=self._pool_principal)
        return self._cancel_local(key)

    def _cancel_local(self, key, *, coordinated=False, timeout=10):
        """Request a stop without taking over a worker, lease or remote child."""
        with self.lock:
            job = self.require(key)
            state = job['status']
            if state in ('complete', 'failed', 'cancelled', 'interrupted') or (
                    job.get('cancel_requested') and not coordinated):
                return self.details(key)
            if job.get('children'):
                raise GraphError("请通过原任务的协调服务取消子任务。")
            if job.get('scheduling') == 'coordinator':
                if not coordinated:
                    self._request_journal_cancel(job)
                    return self.details(key)
                run = self._journal_run(job)
                if not run or not run.get('cancel_requested'):
                    raise GraphError("无法确认原调度服务的取消请求。")
            elif coordinated:
                raise GraphError("此任务不属于调度服务。")
            if state == 'queued' and not job.get('worker'):
                reserved = (job.get('allocation') or {}).get('state') == 'reserved'
                if reserved or (not coordinated and self._identified_process_alive(job.get('owner'))):
                    raise GraphError("任务仍由原启动器管理，请在原窗口停止。")
                job.update(status='cancelled', finished_at=datetime.now(timezone.utc).isoformat(),
                           logs_complete=True, queued_reason=None, cancel_requested=True, cancel_state='stopped')
                job['progress'] = {**(job.get('progress') or {}), 'phase': 'cancelled'}
                if (job.get('allocation') or {}).get('state') == 'queued':
                    job['allocation']['state'] = 'released'
            else:
                self._request_worker_cancel(job)
            write_json(self.jobs_dir / key / 'job.json', job)
            if job['cancel_state'] == 'stopped':
                self._launcher_event(job, 'job_cancelled', message='Cancelled before worker launch')
            return self.details(key)

    def _request_journal_cancel(self, job):
        run = self._journal_run(job)
        if not run or run.get('revision') is None:
            raise GraphError("无法确认原调度记录，请在原服务停止。")
        from operon.engine.contracts import StaleRevisionError
        try:
            self.engine.store.request_cancel(job['id'], expected_revision=run['revision'],
                                             reason='public cancel request')
        except StaleRevisionError as exc:
            raise GraphError("任务状态已变化，请刷新后重试。") from exc

    @staticmethod
    def _identified_process_alive(identity):
        import psutil
        try:
            pid, created = identity['pid'], identity['created']
            if (type(pid) is not int or pid <= 0 or type(created) not in (int, float)
                    or not math.isfinite(created) or created <= 0):
                raise ValueError
            process = psutil.Process(pid)
            return (process.create_time() == created
                    and process.status() not in (psutil.STATUS_DEAD, psutil.STATUS_ZOMBIE))
        except psutil.NoSuchProcess:
            return False
        except (KeyError, TypeError, ValueError, OverflowError, psutil.Error) as exc:
            raise GraphError("无法核实进程身份，请在原服务停止。") from exc

    def _request_worker_cancel(self, job):
        if not self._identified_process_alive(job.get('worker')):
            raise GraphError("无法确认工作进程，请在原服务停止。")
        marker = io_path(self.jobs_dir / job['id'] / 'cancel.requested')
        try:
            marker.touch(exist_ok=False)
        except FileExistsError:
            if marker.is_symlink() or not marker.is_file():
                raise GraphError("取消请求文件无效。") from None
        job.update(cancel_requested=True, cancel_state='requesting')

    def shutdown(self, *, cancel_jobs=True):
        # Closing a viewer releases only its own connections and subscriptions.
        self._closed.set()
        self.dependencies.cancel.set()
        if self.remotes:
            self.remotes.close()
        if self.pool_client is not None and self.pool_session_id:
            try:
                self.pool_client.close_session(workspace=self.root, principal=self.pool_principal)
            except Exception as exc:  # noqa: BLE001 - session cleanup is best effort
                self.pool_error = f'{type(exc).__name__}: {exc}'
            self.pool_session_id = None
        if self.admission is not None:
            self.admission.close()
        if self.engine is not None and self.pool is None:
            try:
                self.engine.close()
            except Exception as exc:  # noqa: BLE001 - shutdown diagnostics remain visible
                self.engine_error = f'{type(exc).__name__}: {exc}'

    def artifact(self, key, artifact_id):
        report = self.details(key).get("report")
        match = next((a for a in (report or {}).get("artifacts", []) if a["artifact_id"] == artifact_id), None)
        if not match or not match["disk_uri"]:
            raise KeyError("产物尚未保存，或这次运行没有保留它。")
        path = (Path(match["disk_uri"]) / ("files.json" if match.get("kind") == "file" else "data.npy")).resolve()
        if not path.is_relative_to(self.root):
            raise KeyError("产物文件不可用。")
        # Validate containment before using Windows' extended I/O path. A cache
        # directory can be renamed successfully past MAX_PATH while ordinary
        # stat/open subsequently report that the existing payload is absent.
        from operon.bytecode import filesystem_path
        path = Path(filesystem_path(path))
        if not path.is_file():
            raise KeyError("产物文件不可用。")
        return path, match

    def preview(self, key, artifact_id, offset=0, limit=20):
        path, descriptor = self.artifact(key, artifact_id)
        if descriptor.get("kind") == "file":
            payload = self._file_payload(key, path)
            table = self._csv_table(payload, offset=offset, limit=limit)
            return {"descriptor": descriptor, "rows": table["rows"], "points": [], "format": payload["format"],
                    "columns": table["columns"], "row_labels": table["row_labels"],
                    "total": table["total"], "offset": table["offset"], "limit": table["limit"],
                    "files": [{"role": role, "name": Path(value).name,
                                 "downloadable": Path(value).resolve().is_relative_to(self._output_dir(key).resolve()),
                                 "bytes": payload["fingerprints"][role]["size"]}
                              for role, value in payload["files"].items()], "info": payload["info"]}

        import numpy as np
        data = np.load(path, mmap_mode="r", allow_pickle=False)
        if data.ndim != 2 or data.dtype.kind not in "biuf":
            return {"descriptor": descriptor, "rows": [], "points": []}
        offset = max(0, int(offset))
        limit = max(1, min(int(limit), 1000))
        total = int(data.shape[0])
        # A table preview has to keep values and column labels in step: cap the
        # width once, then slice both the data and the labels with that width.
        # The previous hard-coded 12-column window silently dropped the tail of
        # a wide artifact while still advertising its full column list.
        width = min(int(data.shape[1]), TABLE_PREVIEW_COLUMNS)
        window = data[offset:offset + limit, :width].tolist()
        labels = self._artifact_labels(path)
        dims = labels.get("dims", []) if labels else []
        mapping = labels.get("labels", {}) if labels else {}
        columns = mapping.get(dims[1]) if len(dims) > 1 else None
        row_labels = mapping.get(dims[0]) if dims else None
        columns = columns[:width] if columns else [f"c{index}" for index in range(width)]
        row_labels = row_labels[offset:offset + len(window)] if row_labels else [str(offset + index) for index in range(len(window))]
        points = data[:200, :2].tolist() if data.shape[1] >= 2 else []
        del data
        return safe_json({"descriptor": descriptor, "rows": window, "points": points, "columns": columns,
                          "row_labels": row_labels, "total": total, "offset": offset, "limit": limit})

    def _csv_table(self, payload, offset=0, limit=20):
        """Bounded CSV preview for exported file artifacts."""
        import csv
        offset = max(0, int(offset))
        limit = max(1, min(int(limit), 1000))
        candidates = [value for value in (payload.get('files') or {}).values()
                      if str(value).lower().endswith(('.csv', '.tsv', '.txt'))]
        if not candidates:
            return {"columns": [], "rows": [], "row_labels": [], "total": 0, "offset": offset, "limit": limit}
        target = Path(sorted(candidates)[0])
        if not target.is_file():
            return {"columns": [], "rows": [], "row_labels": [], "total": 0, "offset": offset, "limit": limit}
        delimiter = '\t' if target.suffix.lower() in ('.tsv', '.txt') else ','
        try:
            with target.open('r', encoding='utf-8', errors='replace', newline='') as handle:
                reader = csv.reader(handle, delimiter=delimiter)
                header = next(reader, [])
                rows = list(reader)
        except OSError:
            return {"columns": [], "rows": [], "row_labels": [], "total": 0, "offset": offset, "limit": limit}
        window = rows[offset:offset + limit]
        return {"columns": header, "rows": window,
                "row_labels": [str(offset + index) for index in range(len(window))],
                "total": len(rows), "offset": offset, "limit": limit, "file": target.name}

    @staticmethod
    def _artifact_labels(path):
        import pickle
        metadata = Path(path).parent / "metadata.pkl"
        if not metadata.is_file():
            return None
        try:
            with metadata.open("rb") as handle:
                value = pickle.load(handle)
        except Exception:  # noqa: BLE001 - labels are optional metadata
            return None
        labels = value.get("labels") if isinstance(value, dict) else None
        if not isinstance(labels, dict):
            return None
        ordered = {}
        for dim, mapping in labels.items():
            if isinstance(mapping, dict):
                ordered[dim] = [name for name, _ in sorted(mapping.items(), key=lambda item: item[1])]
            elif isinstance(mapping, list):
                ordered[dim] = list(mapping)
        if not ordered:
            return None
        dims = value.get("dims") if isinstance(value.get("dims"), list) else list(ordered)
        return {"dims": dims, "labels": ordered}

    def _file_payload(self, key, path):
        payload = read_json(path)
        summary = self.details(key).get('summary') or {}
        for role, value in payload['files'].items():
            try:
                payload['files'][role] = str(self._record_path(key, value, summary))
            except KeyError:
                # External sources remain external and are never downloadable.
                pass
        return payload

    def artifact_file(self, key, artifact_id, role):
        path, descriptor = self.artifact(key, artifact_id)
        if descriptor.get("kind") != "file":
            raise KeyError("Not a file dataset")
        from src.core.files import FileArtifact
        artifact = FileArtifact(**self._file_payload(key, path))
        artifact.validate()
        if role not in artifact.files:
            raise KeyError("Unknown file role")
        # Download generated outputs only. Source references can point outside
        # the job, but the HTTP endpoint must not become an arbitrary file reader.
        target = Path(artifact.files[role]).resolve()
        if not target.is_relative_to(self._output_dir(key).resolve()):
            raise KeyError("This file is an external input, not a downloadable job output")
        return target

    def export_file(self, key, index):
        summary = self.details(key).get("summary") or {}
        exports = summary.get("steps", [])
        if not 0 <= index < len(exports):
            raise KeyError("找不到步骤报告。")
        directory = self._output_dir(key)
        path = (directory / exports[index]["export_path"]).resolve()
        if not path.is_relative_to(directory):
            raise KeyError("报告路径不可用。")
        return path

    def figure_file(self, key, index, format=None, figure_id=None):
        content = read_json(self.export_file(key, index), {})
        if not isinstance(content, dict):
            raise KeyError("此步骤没有图像产物。")
        if figure_id is not None:
            selected = [item for item in content.get("figures", []) if item.get("id", "default") == figure_id]
            if not selected:
                raise KeyError("Figure ID not found in this step")
            content = {"figures": selected, "path": selected[0]["path"]}
        value = content.get("path") or content.get("figure_path")
        if format is not None:
            if format not in {"png", "pdf", "svg", "jpg", "jpeg", "webp", "tif", "tiff"}:
                raise KeyError("不支持此图表格式。")
            recorded = next((item for item in content.get("figures", [])
                             if item.get("format") == format), None)
            if recorded:
                value = recorded.get("path")
            elif not value or Path(value).suffix.lower() != '.' + format:
                raise KeyError("此运行没有保存该格式的图表。")
        if not value or Path(value).suffix.lower() not in {".png", ".pdf", ".svg", ".jpg", ".jpeg", ".webp", ".tif", ".tiff"}:
            raise KeyError("此步骤没有图像产物。")
        summary = read_json(self._output_dir(key) / "run_summary.json", {})
        path = self._record_path(key, value, summary)
        directory = self._output_dir(key).resolve()
        if not path.is_relative_to(directory) or not io_path(path).is_file():
            raise KeyError("图像路径不可用。")
        return path
