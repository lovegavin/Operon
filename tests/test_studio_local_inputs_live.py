"""Verify the Canvas uses the actual graph location under docs/protocol/capsule.md."""

import json
import zipfile

import pytest

from operonsi import analysis, analysis_files
from test_studio_analysis_live import live_studio, studio_chrome
from test_studio_canvas_capsule_live import SETUP, CHART, runtime


LOCAL = SETUP.replace("await bindFixture('csv', csv);", """
  await observe({lease:'file'});
  await selectServer(inspector('[data-server-input]'), 'sales.csv');
  await wait('selected private input', () => fileField('csv')?.title.startsWith('SHA-256 '));
""") + CHART + r"""
  press('save');
  await wait('saved graph', () => !page.inert && /^[a-f0-9]{64}$/.test(c('revision').textContent.trim()));
  press('check');
  await wait('local switch', () => dialog.open && visible(c('local-inputs')));
  check(!c('local-inputs').checked && !c('confirm-build').disabled, 'embedded build reuses the selection');
  c('local-inputs').click();
  press('confirm-build');
  await wait('local capsule', () => dialog.dataset.view === 'preview' && visible(c('confirm-submit')));
  check(c('target-summary').textContent.includes('alice'), 'only the signed-in root and account');
  check(dialog.textContent.includes('仅限原根和原账户运行'), 'original binding required');
  check(c('compression').value === '6' && c('compression').length === 10, 'compression range');
  for (const level of ['0','9']) {
    edit(c('compression'), level);
    press('download-plan');
    const picker = () => q('.personal-picker[open]');
    await wait('private destination', () => picker() && picker().querySelector('code').textContent === '~/capsules/');
    const name = 'level-' + level + '.opcapsule';
    picker().querySelector('[data-name]').value = name;
    picker().querySelector('[data-accept]').click();
    await wait('stored', () => c('downloads').textContent.includes(name) && visible(c('download-plan')));
    check(!c('downloads').querySelector('a[download]'), 'no local download');
  }
  check(!calls('build').length && calls('build-files')[0].args.local_inputs, 'no raw text sent');
  for (const [mode,reason] of [['missing','找不到原始输入文件'],
      ['directory','无法读取原始输入文件'],['empty','原始输入文件已变化'],['changed','原始输入文件已变化']]) {
    await observe({lease:mode});
    press('confirm-submit');
    await wait('refused before admission', () => receipt.dataset.state === 'rejected');
    check(receipt.innerText.includes('未受理') && receipt.innerText.includes(reason) &&
      !receipt.dataset.run && !c('refresh') && !c('job-list').children.length, 'rejection is final ' + mode);
    press('submit');
    await wait('can review again', () => visible(c('confirm-submit')));
  }
  await observe({lease:'restore'});
  press('confirm-submit');
  await wait('success', () => receipt.dataset.state === 'succeeded');
  check(new Set(calls('submit').map(row => row.args.request_id)).size === 5, 'new request after each refusal');
  await observe({lease:'send', capsule:receipt.dataset.capsule, run:receipt.dataset.run});
  const workspace = q('#page-workspace');
  const mail = () => q('.personal-mail[open]');
  const action = name => mail()?.querySelector('[data-mail-action="' + name + '"]');
  const idle = () => mail() && !mail().hasAttribute('aria-busy');
  const enterMail = async () => {
    win.location.hash = '#/workspace';
    await wait('account workspace', () => !workspace.hidden && workspace.querySelector('[data-mail]') && !workspace.hasAttribute('aria-busy'));
    workspace.querySelector('[data-mail]').click();
    await wait('inbox', () => idle() && action('compose'));
  };
  await enterMail();
  action('compose').click();
  await wait('new message', () => idle() && action('send'));
  const recipient = mail().querySelector('[name=recipient]');
  edit(recipient, [...recipient.options].find(o => o.textContent.startsWith('bob')).value);
  edit(mail().querySelector('[name=subject]'), 'Review');
  edit(mail().querySelector('[name=body]'), 'Inspect');
  action('attach').click();
  const file = name => [...doc.querySelectorAll('.personal-picker[open] .asset-file-rows button')].find(b => b.textContent === name);
  await wait('my capsules', () => file('capsules/'));
  file('capsules/').click();
  await wait('select local archive', () => file('level-9.opcapsule'));
  file('level-9.opcapsule').click();
  await wait('attached', () => idle() && action('remove'));
  let warnings = 0;
  const confirm = win.confirm;
  win.confirm = text => { check(text.includes('无法在其他账户运行'), 'private capsule notice'); return ++warnings === 2; };
  action('send').click();
  await wait('declined', () => idle() && warnings === 1 && action('remove'));
  action('send').click();
  await wait('sent', () => idle() && warnings === 2 && action('open')?.textContent === 'Review');
  win.confirm = confirm;
  mail().querySelector('[data-close]').click();
  await logout();
  await login('Bob', 'canvas');
  await enterMail();
  await wait('message delivered', () => idle() && action('open'));
  action('open').click();
  await wait('received snapshot', () => idle() && action('save'));
  action('save').click();
  const destination = () => q('.personal-picker[open]');
  await wait('save private copy', () => destination()?.querySelector('code').textContent === '~/capsules/' && !destination().querySelector('[data-accept]').disabled);
  destination().querySelector('[data-accept]').click();
  await wait('copied', () => idle() && mail().querySelector('[role=status]').textContent.includes('level-9.opcapsule'));
  mail().querySelector('[data-close]').click();
  win.location.hash = '#/capsules';
  await wait('open a personal capsule', () => visible(q('#run-personal-capsule')));
  await selectImport(q('#run-personal-capsule'), '~/capsules/level-9.opcapsule');
  await wait('selected archive', () => visible(c('read-file')));
  press('read-file');
  await wait('inspect incoming capsule', () => visible(c('import-plan')));
  check(c('review-note').textContent.includes('仅可查看'), 'read-only notice before import');
  press('import-plan');
  await wait('local reference', () => c('confirm-submit') && c('review-note').textContent.includes('重新打包'));
  check(c('confirm-submit').disabled && c('target-summary').textContent.includes('bob'), 'cannot run for bob');
  await observe({readOnly:true});
"""


@pytest.mark.parametrize('live_studio', [LOCAL], indirect=True, ids=['canvas-graph-address'])
def test_graph_address(runtime, live_studio, tmp_path, record_property):
    observed, resume, accounts, origin = live_studio
    assert observed.get(timeout=35) == {'lease': 'file'}
    ws = analysis.Workspace(accounts.data_root, accounts._peer_account('alice'), root=tmp_path)
    analysis_files.import_csv(ws, 'sales.csv', '门店,金额\n东店,26\n东店,18\n')
    resume.set()
    original = analysis_files.directory(ws) / 'sales.csv'
    moved = original.with_suffix('.bak')
    receipts = accounts.workspace_directory(accounts.data_root, 'alice') / 'receipts'
    for mode in ('missing', 'directory', 'empty', 'changed', 'restore'):
        assert observed.get(timeout=45) == {'lease': mode}
        assert not list(ws.capsules.glob('*/runs/*'))
        assert not list(receipts.iterdir())
        if mode == 'missing':
            original.rename(moved)
        elif mode == 'directory':
            original.mkdir()
        elif mode == 'empty':
            original.rmdir()
            original.touch()
        elif mode == 'changed':
            original.write_bytes(moved.read_bytes().replace(b'26', b'27'))
        else:
            moved.replace(original)
        resume.set()
    row = observed.get(timeout=50)
    assert row.pop('lease', None) == 'send' and set(row) == {'capsule', 'run'}, row
    record = ws.result(row['capsule'], row['run'])
    assert record['steps'][0]['outputs']['groups'] == [{'group': '东店', 'count': 2, 'sum': 44, 'mean': 22}]
    plan = ws.capsules / row['capsule'] / 'plan.json'
    assert '东店' not in plan.read_text(encoding='utf-8')
    archives = accounts.workspace_directory(accounts.data_root, 'alice') / 'capsules'
    for level, method in ((0, zipfile.ZIP_STORED), (9, zipfile.ZIP_DEFLATED)):
        with zipfile.ZipFile(archives / f'level-{level}.opcapsule') as zf:
            info, = zf.infolist()
            assert info.compress_type == method
            assert zf.read(info) == plan.read_bytes()
    bob = accounts._peer_account('bob')
    resume.set()
    result = observed.get(timeout=40)
    assert result == {'readOnly': True}, result
    receiver = analysis.Workspace(accounts.data_root, bob, root=tmp_path)
    assert receiver.preview(row['capsule'])['run_supported'] is False
    delivered = accounts.workspace_directory(accounts.data_root, 'bob') / 'capsules' / 'level-9.opcapsule'
    assert delivered.read_bytes() == (archives / 'level-9.opcapsule').read_bytes()
    assert len(list((delivered.parents[1] / 'mailbox' / 'inbox').glob('*.eml'))) == 1
    assert not (receiver.capsules / row['capsule'] / 'runs').exists()
    record_property('graph_address', json.dumps(row))
