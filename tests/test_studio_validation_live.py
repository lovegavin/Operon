"""Inspect and run two Form-based table releases under docs/protocol/capsule.md."""

from base64 import b64encode
from hashlib import sha256
import json

import pytest

from operonsi import analysis
from operonsi.accounts import Accounts
from operonsi.capsules import exchange, frozen, interpreter
from operonsi.graphs.bindings import reference_key
from historical_capsule import historical_plan
from test_studio_analysis_live import live_studio, studio_chrome
from test_studio_canvas_exchange_live import FILES
from test_studio_canvas_validation_live import DRIVER
from test_studio_catalog_geometry_live import _studio_source
from test_studio_group_versions_live import VIEWS


def _both_releases(request):
    root = request.getfixturevalue('tmp_path')
    actor, = Accounts(root / 'data', root / 'secrets').list(only='alice')
    workspace = analysis.Workspace(root / 'data', actor)
    catalog = analysis._catalog()
    cases = []
    for version in ('1.2.0', '1.3.0'):
        graph = analysis._group_graph('id', 'amount')
        graph['nodes'][0]['id'] = 'n1'
        for writer in graph['nodes'][1:]:
            writer['inputs']['groups'] = 'n1.form'
        # Reconstruct the earlier identity only if all three implementations still match.
        operators = frozen.Operators()
        for node in graph['nodes']:
            op = node['operator']
            declaration, source = catalog[reference_key(op)]
            op['library_version'] = version
            key = reference_key(op)
            operators[key] = dict(declaration, library_version=version), source
            if version == '1.3.0':
                operators.companions[key] = catalog.companions[key]
        interpreter.check_trusted(operators)
        freeze = historical_plan if version == '1.2.0' else frozen.freeze
        plan = freeze(graph, {'csv': 'id,amount\n001,2\n1,4\n００１,8\n001,6\n'}, operators)
        revision = plan['manifest']['graph.json']
        analysis._create(workspace.graphs / (revision + '.json'), json.loads(plan['files']['graph.json']))
        package = exchange.pack(analysis._encode(plan))
        cases.append(dict(version=version, capsule=plan['capsule_id'], revision=revision,
                          file=b64encode(package).decode('ascii')))
    return DRIVER + VIEWS + 'const visible = enabled, dialog = c("review-dialog");\n' + FILES + (
        'const cases = ' + json.dumps(cases) + ';\n') + r"""
  const results = [];
  for (const {capsule,version,file,revision} of cases) {
    c('open-capsule').click();
    selectFile(fromBase64(file), capsule + '.opcapsule');
    c('read-file').click();
    await wait('inspect', () => view('inspect') && enabled(c('import-plan')));
    const review = () => {
      const rows = [...dialog.querySelectorAll('.frozen-operator')];
      rows[0].closest('details').querySelector('summary').click();
      check(rows.length === 3 && rows.every(row => row.innerText.includes('tables@' + version) &&
        enabled(row.querySelector('.frozen-note summary'))), 'each exact binding and description');
      const current = version === '1.3.0';
      check(dialog.querySelectorAll('.frozen-validation').length === (current ? 3 : 0) &&
        dialog.querySelectorAll('.frozen-validation-missing').length === (current ? 0 : 3) &&
        dialog.querySelectorAll('.frozen-comparison').length === (current ? 4 : 0),
        'only comparisons included in the inspected file');
    };
    review();
    c('import-plan').click();
    await wait('import', () => view('preview') && enabled(c('confirm-submit')));
    review();
    c('retain-forms').click();
    c('confirm-submit').click();
    const seen = await readCards(capsule, version);
    results.push({version, revision, ...seen});
  }
  for (const seen of results) {
    seen.history = await readHistory(seen);
    edit(field('saved'), seen.revision, 'change');
    await click('open');
    const graph = JSON.parse(field('graph').textContent);
    check(field('revision').textContent === seen.revision && graph.nodes.every(n =>
      n.operator.library_version === seen.version) && graph.nodes.slice(1).every(n => n.inputs.groups === 'n1.form'),
      'opening a revision keeps the exact bindings and Form edges');
  }
  await observe({results});
"""


@pytest.mark.parametrize('live_studio', [_both_releases], indirect=True, ids=['form-table-releases'])
def test_studio_preserves_form_graphs_and_their_original_evidence(live_studio, tmp_path, record_property):
    observed = live_studio[0].get(timeout=70)
    assert 'results' in observed, observed
    assert [row['version'] for row in observed['results']] == ['1.2.0', '1.3.0']
    proof = []
    for row in observed['results']:
        folder, = (tmp_path / 'data/analysis').glob('*/capsules/' + row['capsule'])
        raw = (folder / 'plan.json').read_bytes()
        plan = json.loads(raw)
        record = json.loads((folder / 'runs' / (row['run'] + '.json')).read_bytes())['record']
        assert record['revision'] == row['revision'] == plan['manifest']['graph.json']
        assert {s['operator']['library_version'] for s in record['steps']} == {row['version']}
        assert record['retain_forms'] and record['steps'][0]['outputs']['form']['labels']['sample'] == {
            '001': 0, '1': 1, '００１': 2}
        assert row['rows'] == row['history']['visible'] == [
            ['001', '2', '8', '4'], ['1', '1', '4', '4'], ['００１', '1', '8', '8']]
        assert json.loads(row['full']) == record['result'] == {k: row['history'][k] for k in ('chart', 'report')}
        count = sum(path.endswith('/validation.json') for path in plan['files'])
        assert count == (3 if row['version'] == '1.3.0' else 0)
        proof.append(dict(version=row['version'], capsule=row['capsule'], run=row['run'], revision=row['revision'],
                          plan=sha256(raw).hexdigest(), validations=count, result=record['result_sha256'],
                          ports=[s['port_sha256'] for s in record['steps']]))
    assert proof[0]['result'] == proof[1]['result'] and proof[0]['ports'] == proof[1]['ports']
    assert proof[0]['capsule'] != proof[1]['capsule'] and proof[0]['revision'] != proof[1]['revision']
    record_property('studio_form_releases', json.dumps(dict(**_studio_source(live_studio[3], tmp_path), plans=proof)))
