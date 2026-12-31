"""Inspect historical Studio jobs. New runs follow docs/protocol/capsule-run.md."""

from copy import deepcopy
from datetime import datetime, timezone
import json
from pathlib import Path
import platform
import threading

from operonsi.documents import capsule_required
from operonsi.remote.client import RemoteError
from operonsi.pool_service import PoolClientError
from .admission import process_alive
from .contracts import analyze_graph
from .execution_plan import ACTIVE, LOCAL, make_plan, target, target_key, settings
from .graph import GraphError, compile_graph, input_path
from .parameters import freeze_graph
from .routes import prepare_interface
from .service import read_json, safe_json
from .storage import atomic_json, FileLock


_FINISHED = frozenset({'cancelled', 'failed', 'complete', 'interrupted'})


def now():
    return datetime.now(timezone.utc).isoformat()


def execution_progress(job):
    """Count scientific steps, including nested routes, rather than SSH stages."""
    def count(node):
        if node.get('kind') == 'operator':
            return 1
        return sum(count(child) for child in (node.get('route') or {}).get('graph', {}).get('nodes', []))
    weights = {node['id']: count(node) for node in job['graph']['nodes']}
    children = {child['unit_id']: child for child in job['children']}
    completed, total, current = 0, 0, []
    for unit in job['execution_plan']['units']:
        size = sum(weights.get(node, 0) for node in unit['node_ids'])
        total += size
        child = children.get(unit['id'], {})
        progress = child.get('progress') or {}
        done = size if unit['id'] in job['completed_units'] else progress.get('completed', 0)
        completed += max(0, min(size, done))
        if child.get('status') == 'running' and progress.get('current'):
            current.append(str(progress['current']))
    result = {**job.get('progress', {}), 'completed': completed, 'total': total}
    if job['status'] == 'complete':
        result.update(completed=total, percent=100)
    elif 'bytes_total' not in result:
        result['percent'] = round(100 * completed / total, 1) if total else 0
        if current:
            result['current'] = ', '.join(current)
    return result


class ExecutionService:
    def __init__(self, service):
        self.service = service
        self.directory = service.directory / 'executions'
        self.directory.mkdir(exist_ok=True)
        self.lock = threading.RLock()

    @staticmethod
    def applies(graph):
        value = graph.runtime.get('execution') or {}
        if not isinstance(value, dict):
            return False
        if graph.runtime.get('execution_parent_id'):
            return False
        explicit = value.get('target') or value
        targeted = isinstance(explicit, dict) and explicit.get('kind') == 'ssh' and bool(explicit.get('profile_id'))
        if targeted or any(k in value for k in ('mode', 'node_targets', 'file_locations')):
            return True
        return any(n.source and n.source.location for n in graph.nodes)

    @staticmethod
    def owns(key):
        return isinstance(key, str) and key.startswith('exec-') and len(key) == 37 and key[5:].isalnum()

    def path(self, key):
        if not self.owns(key):
            raise KeyError('Unknown coordinated task')
        return self.directory / key

    def _read(self, key):
        with FileLock(self.path(key) / 'job.lock'):
            value = read_json(self.path(key) / 'job.json')
        if not value:
            raise KeyError('Unknown coordinated task')
        return value

    def _update(self, key, **values):
        with self.lock, FileLock(self.path(key) / 'job.lock'):
            value = self._read(key)
            value.update(deepcopy(values))
            atomic_json(self.path(key) / 'job.json', safe_json(value))
            return value

    def _event(self, key, event, **fields):
        with self.lock:
            row = {'time': now(), 'event': event, **fields}
            with self.events_path(key).open('a', encoding='utf-8') as stream:
                stream.write(json.dumps(row, ensure_ascii=False, allow_nan=False) + '\n')
            if fields.get('message'):
                with self.console_path(key).open('a', encoding='utf-8') as stream:
                    stream.write(f"[{row['time']}] {fields['message']}\n")

    def events_path(self, key):
        return self.path(key) / 'events.jsonl'

    def console_path(self, key):
        return self.path(key) / 'console.log'

    def _ensure_target(self, graph):
        """Reconnect an explicitly targeted key profile that lost its session."""
        remotes = getattr(self.service, 'remotes', None)
        if graph is None or remotes is None:
            return
        execution = graph.runtime.get('execution') or {}
        if not isinstance(execution, dict):
            return
        try:
            preferred = target(execution.get('target') or execution)
        except Exception:  # noqa: BLE001 - malformed settings report later
            return
        if preferred.get('kind') != 'ssh':
            return
        key = preferred.get('profile_id')
        current = {item['profile']['id']: item for item in remotes.status()}
        if (current.get(key) or {}).get('connected'):
            return
        try:
            remotes.ensure(key)
        except Exception:  # noqa: BLE001 - password profiles stay manual
            return

    def infos(self, *, connected=True, graph=None, include_resources=True):
        catalog = self.service.catalog
        names = {tool for spec in catalog['operators'] + catalog['readers'] for tool in spec.get('resources', {}).get('external_tools', [])}
        from operonsi.dependencies import find_tool
        system = platform.system().lower().replace('darwin', 'macos')

        result = [{'target': LOCAL, 'name': '本机', 'system': system, 'catalog': catalog,
                   'tools': {name: bool(find_tool(name)) for name in names},
                   'resources': self.service.resources() if include_resources else {},
                   'dependencies': self.service.dependencies.snapshot()}]
        self._ensure_target(graph)
        for item in self.service.remotes.status() if self.service.remotes else []:
            if not item.get('info') or (connected and not item['connected']):
                continue
            info = deepcopy(item['info'])
            info.update(target={'kind': 'ssh', 'profile_id': item['profile']['id']}, name=item['profile']['name'])
            result.append(info)
        if graph is not None:
            from operonsi.pins import graphs
            from .execution_pins import validated_pins
            requested = {}
            for part in graphs(graph):
                for key, pin in part.plugin_lock.items():
                    if pin not in requested.setdefault(key, []):
                        requested[key].append(pin)
            execution = graph.runtime.get('execution') or {}
            explicitly_targeted = (isinstance(execution, dict) and
                                   ('target' in execution or 'profile_id' in execution or
                                    execution.get('kind') in ('local', 'ssh')))
            preferred = target_key(execution.get('target') or execution)
            for info in result:
                key = target_key(info['target'])
                if explicitly_targeted and key != preferred:
                    # A broken unrelated server must not block an explicit
                    # local or different-host workflow.
                    continue
                try:
                    info['validated_pins'] = (
                        validated_pins(self.service, requested) if info['target']['kind'] == 'local'
                        else self.service.remotes.call(key, 'pin_compatibility', {'pins': requested}))
                except Exception as exc:  # noqa: BLE001 - candidate isolation
                    # Automatic placement may exclude a candidate; an explicit
                    # target remains blocked by the detector below, never
                    # silently relocated to another host.
                    info['validated_pins'] = {'__errors__': [
                        {'operator': '*', 'reason': 'pin_validation_unavailable',
                         'error': f'{type(exc).__name__}: {exc}'}]}
                    info['pin_validation_error'] = f'{type(exc).__name__}: {exc}'
        if graph is not None and len(result) > 1:
            try:
                from operonsi import nodes as host_inventory
                if settings(graph).get('mode') == 'auto':
                    # Automatic placement prefers the node with the most free
                    # capacity; its own pool still allocates inside that domain.
                    capacity = {item['target']: item for item in host_inventory.inventory(self.service)}
                    result.sort(key=lambda info: (
                        not capacity.get(target_key(info['target']), {}).get('available', True),
                        -float(capacity.get(target_key(info['target']), {}).get('score') or 0.0)))
            except Exception:  # noqa: BLE001 - placement survives an unreachable probe
                pass
        return result

    def catalog(self, graph):
        preferred = target_key(settings(graph))
        infos = self.infos(connected=False, include_resources=False)
        infos.sort(key=lambda info: target_key(info['target']) == preferred)
        catalog = deepcopy(infos[0]['catalog'])
        for field in ('operators', 'readers'):
            merged = {}
            for info in infos:
                merged.update({spec['id']: deepcopy(spec) for spec in info['catalog'][field]})
            catalog[field] = list(merged.values())
        return catalog

    def prepare(self, graph):
        settings(graph)
        catalog = self.catalog(graph)
        graph = freeze_graph(graph, catalog, self.service.root, input_roots=self.service.settings.input_roots)
        # Preserve the implementation pins for saved workflow inspection.
        available = {s['id']: s.get('implementation') for s in catalog['operators'] + catalog['readers']}
        from operonsi.pins import graphs
        for part in graphs(graph):
            for node in part.nodes:
                if node.kind == 'operator' and available.get(node.operator):
                    part.plugin_lock.setdefault(node.operator, deepcopy(available[node.operator]))
        return prepare_interface(graph, catalog, self.service.root, input_roots=self.service.settings.input_roots)

    def _stat(self, location, paths, base='.'):
        if target_key(location) == 'local':
            result = []
            for name in paths:
                path = input_path(self.service.root, name, base, self.service.settings.input_roots)
                if path.is_symlink():
                    raise GraphError('Input symlinks cannot be uploaded')
                result.append({'path': str(path), 'exists': path.is_file(), 'bytes': path.stat().st_size if path.is_file() else None})
            return result
        return self.service.remotes.call(target_key(location), 'file_stat', {'paths': paths, 'base': base})

    def _size(self, location, value, base):
        info = self._stat(location, [value], base)[0]
        if not info['exists']:
            raise ValueError('File does not exist')
        return info['bytes']

    def plan(self, graph, *, validation_only=False, require_files=False):
        graph = self.prepare(graph)
        plan = make_plan(graph, self.infos(graph=graph), stat_file=self._size,
                         validation_only=validation_only, require_files=require_files)
        self._validate_structure(graph)
        return plan

    def dependency_plan(self, graph):
        # Drafts need not have files, valid parameter values or connected ports.
        # Reuse target placement and pin/OS checks without preparing a runnable graph.
        return make_plan(graph, self.infos(graph=graph, include_resources=False), dependencies_only=True)

    def _validate_structure(self, graph):
        # Compile using virtual paths solely for topology/parameter/contracts.
        checked = graph.model_copy(deep=True)
        catalog = self.catalog(graph)
        specs = {s['id']: s for s in catalog['operators']}
        from operonsi.pins import graphs
        from operonsi.file_formats import primary_ext
        checked.base_dir = '.'
        for part in graphs(checked):
            part.base_dir = '.'
            for node in part.nodes:
                if node.source:
                    if not node.source.path:
                        raise GraphError('Choose an input file', node.id)
                    node.source.path = node.id + primary_ext(node.source.path)
                    node.source.location = None
                    for key in list(node.source.args):
                        from operonsi.reader_selection import candidates
                        field = next((r.get('parameters_schema', {}).get('properties', {}).get(key, {})
                                      for r in candidates(catalog['readers'], node.source.path, node.source.reader)), {})
                        if field.get('x-operonsi-path'):
                            node.source.args[key] = 'reference.dat'
                elif node.kind == 'operator':
                    for key, field in specs[node.operator]['parameters_schema'].get('properties', {}).items():
                        if field.get('x-operonsi-path') and node.params.get(key):
                            node.params[key] = 'reference.dat'
        checked.runtime.pop('execution', None)
        return compile_graph(checked, catalog, self.service.root)

    def validate(self, graph, *, require_files=True):
        graph = self.prepare(graph)
        plan = self.plan(graph, validation_only=True, require_files=require_files)
        _, order = self._validate_structure(graph)
        return {'valid': True, 'order': order, 'contracts': analyze_graph(graph, self.catalog(graph), self.service.root,
                                                                      input_roots=self.service.settings.input_roots),
                'execution_plan': plan}

    def resources(self):
        result = []
        for info in self.infos():
            value = info.get('resources', {})
            if info['target']['kind'] == 'ssh':
                try:
                    value = self.service.remotes.call(target_key(info['target']), 'resources')
                except RemoteError:
                    continue
            result.append({'target': info['target'], 'name': info['name'], **value})
        return {'targets': result}

    def launch(self, graph):
        raise capsule_required()

    def _cancel_children(self, key):
        for child in self._read(key)['children']:
            if child.get('status') not in ACTIVE:
                continue
            try:
                if child['target']['kind'] == 'local':
                    result = self.service.cancel(child['id'])
                else:
                    result = self.service.remotes.call(target_key(child['target']), 'cancel', {'job_id': child['id']})
                status = result['status']
            except (RemoteError, PoolClientError, KeyError) as exc:
                self._event(key, 'cancel_pending', message=str(exc), unit_id=child['unit_id'])
                continue
            if status not in _FINISHED:
                continue
            with self.lock, FileLock(self.path(key) / 'job.lock'):
                record = self._read(key)
                if record['status'] not in ACTIVE:
                    return
                # Job IDs are local to each target.
                for entry in record['children']:
                    if (entry['unit_id'] == child['unit_id'] and entry['target'] == child['target']
                            and entry['id'] == child['id'] and entry.get('status') in ACTIVE):
                        entry['status'] = status
                        atomic_json(self.path(key) / 'job.json', record)
                        break

    def details(self, key):
        job = self._read(key)
        job['progress'] = execution_progress(job)
        # Details are a durable snapshot, so an offline server never erases a
        # finished task or blocks the task list.
        path = self.console_path(key)
        job['console'] = ''
        if path.is_file():
            with path.open('rb') as stream:
                stream.seek(max(0, path.stat().st_size - 65536))
                job['console'] = stream.read(65536).decode('utf-8', errors='replace')
        steps, artifacts, host_reports = [], [], []
        cache_decisions = dict(job.get('cache_decisions') or {})
        spills = {'planned': 0, 'emergency': 0, 'final': 0, 'correction': 0}
        for child in job['children']:
            with FileLock(self.path(key) / 'job.lock'):
                result = read_json(self.path(key) / child['unit_id'] / 'result.json', {})
                try:
                    decision = read_json(self.path(key) / child['unit_id'] / 'cache-decision.json')
                except OSError:
                    decision = None
            if decision:
                cache_decisions[child['unit_id']] = decision
            for index, step in enumerate((result.get('summary') or {}).get('steps', [])):
                steps.append({**step, 'stage_id': child['unit_id'], 'child_index': index})
            report = result.get('report') or {}
            if report:
                host_reports.append({'target': child['target'], 'stage_id': child['unit_id'], **{k: v for k, v in report.items() if k != 'artifacts'}})
            for artifact in report.get('artifacts', []):
                artifacts.append({**artifact, 'stage_id': child['unit_id'], 'child_artifact_id': artifact['artifact_id'],
                                  'artifact_id': child['unit_id'] + '-' + artifact['artifact_id']})
            for name, count in (result.get('spill_counts') or {}).items():
                spills[name] = spills.get(name, 0) + count
        job['summary'] = {'status': job['status'], 'steps': steps, 'n_steps': len(steps),
                          'total_elapsed': sum(step.get('elapsed', 0) for step in steps), 'error': job.get('error')}
        job['cache_decisions'] = cache_decisions
        job['report'] = {'artifacts': artifacts, 'hosts': host_reports, 'status': job['status'],
                         'budget_bytes': max((r.get('budget_bytes', 0) for r in host_reports), default=0),
                         'managed_peak_bytes': max((r.get('managed_peak_bytes', 0) for r in host_reports), default=0),
                         'sampled_rss_peak_bytes': max((r.get('sampled_rss_peak_bytes', 0) for r in host_reports), default=0)}
        job['spill_counts'] = spills
        return safe_json(job)

    def _artifact_ref(self, key, artifact_id):
        job = self.details(key)
        match = next((a for a in job['report']['artifacts'] if a['artifact_id'] == artifact_id), None)
        if not match:
            raise KeyError('Unknown stage artifact')
        child = next(c for c in job['children'] if c['unit_id'] == match['stage_id'])
        return child, match

    def _fetch_output(self, key, child, kind, **fields):
        profile = target_key(child['target'])
        return self.service.remotes.fetch_output(profile, child['id'], kind, **fields)

    def preview(self, key, artifact_id, offset=0, limit=20):
        child, match = self._artifact_ref(key, artifact_id)
        if child['target']['kind'] == 'local':
            result = self.service.preview(child['id'], match['child_artifact_id'], offset=offset, limit=limit)
        else:
            result = self.service.remotes.call(target_key(child['target']), 'preview',
                                               {'job_id': child['id'], 'artifact_id': match['child_artifact_id'],
                                                'offset': offset, 'limit': limit})
        result['descriptor'] = match
        return result

    def artifact(self, key, artifact_id):
        child, match = self._artifact_ref(key, artifact_id)
        path = self.service.artifact(child['id'], match['child_artifact_id'])[0] if child['target']['kind'] == 'local' else self._fetch_output(key, child, 'artifact', artifact_id=match['child_artifact_id'])
        return path, match

    def artifact_file(self, key, artifact_id, role):
        child, match = self._artifact_ref(key, artifact_id)
        return self.service.artifact_file(child['id'], match['child_artifact_id'], role) if child['target']['kind'] == 'local' else self._fetch_output(key, child, 'artifact_file', artifact_id=match['child_artifact_id'], role=role)

    def _export_ref(self, key, index):
        job = self.details(key)
        if not 0 <= index < len(job['summary']['steps']):
            raise KeyError('Unknown stage report')
        step = job['summary']['steps'][index]
        child = next(c for c in job['children'] if c['unit_id'] == step['stage_id'])
        return child, step['child_index']

    def export_file(self, key, index):
        child, index = self._export_ref(key, index)
        return self.service.export_file(child['id'], index) if child['target']['kind'] == 'local' else self._fetch_output(key, child, 'export', index=index)

    def figure_file(self, key, index, format=None, figure_id=None):
        child, index = self._export_ref(key, index)
        fields = {'index': index, **({'format': format} if format else {}), **({'figure_id': figure_id} if figure_id is not None else {})}
        return self.service.figure_file(child['id'], index, format=format, **({'figure_id': figure_id} if figure_id is not None else {})) if child['target']['kind'] == 'local' else self._fetch_output(key, child, 'figure', **fields)

    def result_files(self, key):
        job = self.details(key)
        files = []
        for index, child in enumerate(job['children']):
            if child['target']['kind'] == 'local':
                listing = self.service.result_files(child['id'])
            else:
                listing = self.service.remotes.result_files_for(target_key(child['target']), child['id'])
            for item in listing.get('files') or []:
                files.append({**item, 'path': f"stages/{index}/{item['path']}",
                              'stage': index, 'unit_id': child.get('unit_id')})
        files.sort(key=lambda item: item['path'])
        return {'job_id': key, 'files': files, 'total_bytes': sum(item['bytes'] for item in files)}

    def result_file(self, key, path):
        parts = Path(str(path)).parts
        if len(parts) < 3 or parts[0] != 'stages':
            raise ValueError('Invalid composite result path')
        try:
            index = int(parts[1])
        except ValueError as exc:
            raise ValueError('Invalid composite result path') from exc
        job = self.details(key)
        if not 0 <= index < len(job['children']):
            raise KeyError('Unknown stage result')
        rest = Path(*parts[2:]).as_posix()
        child = job['children'][index]
        return self.service.result_path(child['id'], rest) if child['target']['kind'] == 'local' else self._fetch_output(key, child, 'result', path=rest)

    def summary(self, key):
        """Cheap record for the job list: no console, no child results, no artifacts."""
        job = self._read(key)
        job['progress'] = execution_progress(job)
        return job

    def history(self):
        return sorted([self.summary(path.parent.name) for path in self.directory.glob('exec-*/job.json')],
                      key=lambda job: job['created_at'], reverse=True)

    def history_count(self):
        return sum(1 for _ in self.directory.glob('exec-*/job.json'))

    def cancel(self, key):
        with self.lock, FileLock(self.path(key) / 'job.lock'):
            if self._read(key)['status'] not in ACTIVE:
                return self.details(key)
            self._update(key, cancel_requested=True, cancel_pending=True)
        self._cancel_children(key)
        with self.lock, FileLock(self.path(key) / 'job.lock'):
            job = self._read(key)
            if (job['status'] in ACTIVE and not process_alive(job.get('owner') or {})
                    and all(child.get('status') in _FINISHED
                            for child in job['children'])):
                self._update(key, status='cancelled', cancel_pending=False, logs_complete=True, finished_at=now(),
                             progress={**job.get('progress', {}), 'phase': 'cancelled'})
                self._event(key, 'execution_cancelled')
        return self.details(key)

    def shutdown(self):
        # Kept for Application.close. Historical records have no worker threads.
        pass
