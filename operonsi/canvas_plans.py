"""Read receipts from historical canvases. See docs/protocol/capsule-run.md."""
import json

from .contracts.base import ContractError, sha256_hex
from .documents import capsule_required
from .bytecode import io_path


class CanvasPlans:
    active = False

    def __init__(self, app):
        self.app = app
        self.directory = app.service.directory / 'canvas-plans'

    def _path(self, key):
        return self.directory / (sha256_hex(key) + '.json')

    def start(self, graph, request_id):
        raise capsule_required()

    def prepare(self, graph, *, progress=None):
        raise capsule_required()

    def execute(self, preparation_id, *, action, request_id, output=None):
        raise capsule_required()

    def status(self, request_id):
        try:
            record = json.loads(io_path(self._path(request_id)).read_text(encoding='utf-8'))
        except FileNotFoundError as exc:
            raise ContractError('Preparation was not found', code='preparation_not_found') from exc
        if record['status'] == 'preparing':
            from .engine.supervisor import identity_alive
            if not identity_alive(record.get('owner')):
                record.update(status='failed', phase='interrupted', code='preparation_interrupted',
                              error='Preparation owner stopped.')
        return record

    def remote_reference(self, identifier):
        import re
        if not re.fullmatch(r'remote-plan-[a-f0-9]{64}', identifier):
            raise ContractError('Invalid remote plan identifier', code='invalid_request')
        try:
            return json.loads((self.directory / (identifier + '.json')).read_text(encoding='utf-8'))
        except FileNotFoundError as exc:
            raise ContractError('Remote plan is not owned by this workspace', code='plan_not_found') from exc

    def history(self):
        paths = sorted(self.directory.glob('action-*.json'), key=lambda p: p.stat().st_mtime, reverse=True)[:100]
        return [json.loads(p.read_text(encoding='utf-8')) for p in paths]

    def outcome(self, request_id):
        path = self.directory / ('action-' + sha256_hex(request_id) + '.json')
        record = json.loads(path.read_text(encoding='utf-8'))
        if 'result' not in record:
            return record
        result = record['result']
        if record['body']['action'] == 'run':
            return self.app.plans.details(result['run_id'])
        preparation = self.status(record['body']['preparation_id'])['prepared']
        if preparation.get('profile_id'):
            return self.app.service.remotes.call(preparation['profile_id'], 'canvas.outcome', {'request_id': request_id})
        return self.app.plan_exports.details(result['id'])
