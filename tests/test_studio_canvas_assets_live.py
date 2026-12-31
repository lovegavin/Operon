"""Missing assets after admission and same-plan recovery per docs/protocol/capsule-run.md."""

import hashlib
import json

import httpx
import pytest

from operonsi.assets.plan import list_plans
from operonsi.capsules import interpreter
from test_analysis_surfaces import Analyst
from test_asset_request_workflow import _approve_and_deploy
from test_stage_table_file import DIGEST
from test_studio_analysis_live import live_studio, studio_chrome
from test_studio_canvas_capsule_live import BUILD, CSV, SETUP, _digest, _terminal_receipts


SALES = '门店,金额,地区\n北店,7,142\n北店,5,002\n'

# Both readers need the same runtime. Only the second also needs the M49 resource.
RECOVER = SETUP.replace(json.dumps(CSV), json.dumps(SALES)) + r"""
  win.frameElement.width = 1280;
  win.frameElement.height = 900;
  operator('table.m49_region').click();
  edit(inspector('[data-connection="csv"]'), 'input.source1');
  edit(inspector('[data-param="column"]'), '地区');
  edit(inspector('[data-param="value"]'), '金额');
""" + BUILD + r"""
  const frozenAsset = () => {
    const sections = [...dialog.querySelectorAll('pre')].map(el => JSON.parse(el.textContent));
    const plan = sections.find(item => Array.isArray(item.entries) && item.entries.some(entry => entry.id === 'm49_regions'));
    check(plan?.entries.length === 2 && plan.entries[0].id === 'cpython_3_12_16_x86_64', 'one shared runtime');
    const files = sections.find(item => Array.isArray(item) && item.some(f => f.path === 'asset-plan.json'));
    check(plan && files && c('target').value === 'local', 'review frozen asset plan and local target');
    return {plan, sha256:files.find(file => file.path === 'asset-plan.json').sha256};
  };
  const asset = frozenAsset();
  await observe({lease:'preview', capsule, saved, asset});
  press('confirm-submit');
  await wait('environment failure', () => receipt.dataset.state === 'failed' && visible(c('rerun')));
  const failed = receipt.dataset.run, reason = receipt.querySelector('.error-text').innerText;
  check(failed && receipt.dataset.capsule === capsule && reason.includes('environment_failed') &&
    c('progress').value === 0 && c('progress').max === 2 && !c('steps').querySelector('[data-step]') &&
    !c('outputs') && !calls('export').length, 'no step or result before complete preparation');

  await workspacePage('assets');
  const a = name => q('#asset-' + name);
  await wait('failed capsule in assets', () => a('plan-capsule').value === capsule &&
    visible(a('resolve-capsule')) && a('saved-count').textContent.includes('0 '));
  a('resolve-capsule').click();
  await wait('verified copy of original', () => visible(a('original-download')) && visible(a('plan-verify')));
  const selection = q('.asset-plan-row').dataset.planId;
  const original = await (await win.fetch(a('original-download').href)).text();
  check(a('plan-run').disabled && a('editor-title').textContent.includes(selection), 'ordinary account');
  async function verify(state) {
    check(visible(a('plan-verify')), 'verification available');
    a('plan-verify').click();
    await wait('asset ' + state, () => !a('plan-verify').disabled &&
      a('verification').querySelector('[data-asset-check="' + state + '"]'));
  }
  await verify('missing');
  win.confirm = () => true;
  check(visible(a('plan-request')), 'request from a saved capsule plan');
  a('plan-request').click();
  await wait('explicit request', () => a('send-status').textContent.includes('申请已发送'));
  check(calls('request-plan').length === 1, 'one request');
  await observe({lease:'missing', failed, reason, selection, original});
  // Reopen the author's original. The administrator's links belong to a separate copy.
  a('editor-close').click();
  a('saved-refresh').click();
  await wait('refresh latest selection', () => a('saved-status').innerText.includes('已读取'));
  q('[data-plan-id="' + selection + '"] [data-asset-plan-action="edit"]').click();
  await wait('private selection', () => !a('plan-editor').hidden && visible(a('plan-verify')));
  check(!a('resources-list').querySelector('.asset-tag-link') &&
    doc.querySelectorAll('.asset-plan-row').length === 1, 'administrator links stay private');
  await verify('verified');
  check(asset.plan.entries.every(entry => a('verification').innerText.includes(entry.sha256)),
    'verified runtime and resource digests');

  await workspacePage('canvas');
  await wait('original failed receipt', () => visible(c('rerun')) && receipt.dataset.run === failed);
  check(revision() === saved && receipt.dataset.capsule === capsule && calls('submit').length === 1,
    'supplying the asset does not resubmit');
  press('rerun');
  await wait('review original capsule', preview);
  check(dialog.textContent.includes(capsule) && dialog.textContent.includes(saved) &&
    JSON.stringify(frozenAsset()) === JSON.stringify(asset) && calls('submit').length === 1, 'explicit rerun');
  press('confirm-submit');
  await wait('successful rerun', () => receipt.dataset.state === 'succeeded' && visible(c('rerun')));
  const raw = c('log-json');
  check(receipt.dataset.capsule === capsule && receipt.dataset.run !== failed &&
    c('progress').value === 2 && c('progress').max === 2 && !receipt.querySelector('.error-text') &&
    !receipt.querySelector('.canvas-result-chart') && !c('outputs') && !c('output-cards') && visible(raw) && raw.innerText.includes('Africa'),
    'visible JSON without chart or stale error');
  const steps = [...c('steps').querySelectorAll('[data-step]')].map(el => {
    el.querySelector('summary').click();
    check(visible(el.querySelector('pre')), 'read completed step');
    return {id:el.dataset.step, outputs:JSON.parse(el.querySelector('pre').innerText)};
  });
  check(routes.every(route => ['#/assets','#/canvas'].includes(route)), 'workspace only');
  await observe({run:receipt.dataset.run, steps, content:raw.innerText, trace});
"""


@pytest.mark.parametrize('live_studio', [RECOVER], indirect=True, ids=['m49'])
def test_canvas_zero_steps_then_admin_supplies_and_user_reruns(live_studio, tmp_path, monkeypatch, record_property):
    observed, resume, accounts, url = live_studio
    preview = observed.get(timeout=45)
    assert preview.get('lease') == 'preview', preview
    capsule, revision = preview['capsule'], preview['saved']
    folder, = (accounts.data_root / 'analysis').glob(f'*/capsules/{capsule}')
    plan_path, runs = folder / 'plan.json', folder / 'runs'
    before = plan_path.read_bytes()
    plan = json.loads(before)
    manifest = plan['manifest']
    assert manifest == {name: hashlib.sha256(text.encode()).hexdigest() for name, text in plan['files'].items()}
    assert capsule == plan['capsule_id'] == 'cap_' + _digest(manifest)
    assert revision == manifest['graph.json']
    raw = plan['files']['asset-plan.json']
    asset = json.loads(raw)
    assert preview['asset'] == {'plan': asset, 'sha256': manifest['asset-plan.json']}
    assert not list(runs.glob('*.json'))
    execute, attempted = interpreter._run, []

    def track(env, operator, inputs, params):
        attempted.append(operator[0]['operator_id'])
        return execute(env, operator, inputs, params)

    monkeypatch.setattr(interpreter, '_run', track)
    resume.set()
    missing = observed.get(timeout=45)
    assert missing.get('lease') == 'missing', missing
    first, = runs.glob('*.json')
    original = first.read_bytes()
    failed = json.loads(original)['record']
    assert failed['run_id'] == first.stem == missing['failed']
    assert failed['capsule_id'] == capsule and failed['revision'] == revision
    assert failed['status'] == 'failed' and failed['steps'] == attempted == [] and 'result' not in failed
    error = failed['error']
    assert error['code'] == 'environment_failed' and error['reason'] == 'asset_not_found'
    assert error['message'] in missing['reason'] and missing['original'] == raw
    assert not list((folder.parents[1] / 'cache').iterdir())

    # An independent administrator approves a verified hardlink through the live HTTP server.
    selection, = list_plans(accounts.data_root)
    assert selection['plan_id'] == missing['selection'] and selection['created_by']['username'] == 'alice'
    assert selection['capsule_id'] == capsule
    assert {key: selection[key] for key in asset} == asset
    with httpx.Client(base_url=url, trust_env=False, timeout=15) as client:
        admin = Analyst(tmp_path, accounts, client, 'curator', role='admin')
        assert admin.http('list') == {'graphs': [], 'capsules': []}
        response = client.get('/api/asset-plans', headers={'Authorization': 'Bearer ' + admin.token})
        assert response.raise_for_status().json()['plans'] == []
        row, = admin.http('asset-requests')['requests']
        assert row['account'] == 'alice' and row['capsule_id'] == capsule and '北店' not in str(row)
        approved = admin.http('save-asset-request', asset_request=row['request_id'],
                              asset_plan_sha256=row['asset_plan_sha256'])['plan']
        assert approved['created_by']['username'] == 'curator' and approved['plan_id'] != selection['plan_id']
        assert approved['entries'] == selection['entries'] and approved['asset_request_id'] == row['request_id']
        deployment = _approve_and_deploy(admin, accounts, approved)
    assert selection in list_plans(accounts.data_root)
    assert len(deployment['installed']) == 2
    assert deployment['installed'][1]['sha256'] == DIGEST
    assert not attempted and list(runs.glob('*.json')) == [first]
    resume.set()
    done = observed.get(timeout=45)
    assert 'run' in done, done
    assert attempted == ['table.group', 'table.m49_region']
    assert first.read_bytes() == original and plan_path.read_bytes() == before
    assert not list((folder.parents[1] / 'cache').iterdir())
    assert done['run'] != first.stem and {p.stem for p in runs.glob('*.json')} == {first.stem, done['run']}
    success = json.loads((runs / (done['run'] + '.json')).read_bytes())['record']
    assert (success['capsule_id'], success['revision'], success['run_id']) == (capsule, revision, done['run'])
    assert success['status'] == 'succeeded' and 'resume_from' not in success
    assert json.loads(done['content']) == success and success['result'] == {}
    assert _digest({}) == success['result_sha256']
    assert success['steps'][0]['outputs'] == {'groups': [{'group': '北店', 'count': 2, 'sum': 12, 'mean': 6}]}
    assert sorted(success['steps'][1]['outputs']['groups'], key=lambda row: row['group']) == [
        {'group': 'Africa', 'count': 1, 'sum': 5, 'mean': 5},
        {'group': 'Asia', 'count': 1, 'sum': 7, 'mean': 7},
    ]
    assert done['steps'] == [{'id': step['id'], 'outputs': step['outputs']} for step in success['steps']]
    for step in success['steps']:
        assert step['status'] == 'succeeded' and step['outputs'].keys() == {'groups'}
        assert step['port_sha256'].keys() == {'groups', 'form'}
        assert _digest(step['outputs']['groups']) == step['port_sha256']['groups']

    def calls(verb):
        return [row['args'] for row in done['trace'] if row['command'] == 'analysis.' + verb]

    assert len(calls('build')) == len(calls('save')) == 1
    assert calls('preview') == [{'capsule': capsule, 'expanded': True}] * 2
    submissions = calls('submit')
    assert len(submissions) == len({args['request_id'] for args in submissions}) == 2
    assert all(args['capsule'] == capsule and 'resume_from' not in args for args in submissions)
    _terminal_receipts(done['trace'], capsule, {first.stem: 'failed', done['run']: 'succeeded'})
    assert calls('result') == [dict(capsule=capsule, run=first.stem, include_failed=True),
                               dict(capsule=capsule, run=done['run'])]
    assert calls('export') == [dict(capsule=capsule, run=done['run'], format='json')]
    record_property('canvas_asset_recovery', json.dumps(dict(
        capsule=capsule, revision=revision, plan_sha256=hashlib.sha256(before).hexdigest(),
        asset_plan_sha256=manifest['asset-plan.json'], plan_unchanged=True,
        first=first.stem, error=error, executed_before_supply=0, first_record_unchanged=True,
        first_sha256=hashlib.sha256(original).hexdigest(), admin_transport='http-loopback', deployment=deployment,
        second=done['run'], steps=done['steps'], outputs=success['result'], result_sha256=success['result_sha256'],
        commands=[row['command'] for row in done['trace']]), ensure_ascii=False))
