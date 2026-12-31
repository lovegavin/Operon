"""Private workspace, mail, and personal graph exchange in a real browser."""
import json
import pytest

from test_studio_analysis_live import live_studio, studio_chrome
from test_studio_canvas_capsule_live import SETUP, CHART

SCENARIO = r"""
  const win = doc.defaultView, q = selector=>doc.querySelector(selector);
  const page = q('#page-workspace');
  const mail = () => q('.personal-mail[open]');
  const idle = () => mail() && !mail().hasAttribute('aria-busy');
  const action = name=>mail().querySelector('[data-mail-action="'+name+'"]');
  const inFolder = name=>idle() && mail().querySelector('section').dataset.folder === name;
  const contents = ()=>page.querySelector('tbody');
  const dir = name=>[...contents().querySelectorAll('.ws-dir')].find(b=>b.textContent===name+'/');
  const files = () => [...contents().querySelectorAll('input[data-select-path]')];
  const ready = () => !page.hasAttribute("aria-busy");
  await observe({lease:'personal'});
  win.location.hash='#/workspace';
  await wait('personal files',()=>!page.hidden && ready() && dir('data'));
  dir('data').click();
  await wait('two files',()=>ready() && files().length===2);
  page.querySelector('[data-search]').value='attach';
  page.querySelector('[data-search-form]').requestSubmit();
  await wait('search',()=>ready() && files().length===1);
  page.querySelector('[data-search]').value='';
  page.querySelector('[data-sort]').value='bytes';
  page.querySelector('[data-sort]').dispatchEvent(new win.Event('change'));
  await wait('sort',()=>ready() && files().length===2);
  files().forEach(c=>c.click());
  page.querySelector('[data-copy]').click();
  page.querySelector('[data-up]').click();
  await wait('up',()=>ready() && dir('graphs'));
  dir('graphs').click();
  await wait('empty',()=>ready() && !files().length);
  page.querySelector('[data-paste]').click();
  await wait('paste',()=>ready() && files().length===2);
  page.querySelector('[data-mail]').click();
  await wait('inbox',()=>inFolder('inbox'));
  action('settings').click();
  await wait('mail settings',()=>inFolder('settings') && action('bind'));
  const domains = mail().querySelector('.mail-domains');
  check(!domains.open && mail().querySelectorAll('.mail-health dd').length===3,'mail status summary');
  domains.querySelector('summary').click();
  const names = [...domains.querySelectorAll('li')].map(item=>item.firstChild.textContent);
  check(domains.open && names.includes('qq.com') && names.includes('gmail.com') && !names.includes('example.net'),
        'built-in recipient domains');
  check(!mail().querySelector('[name=address]').value,'no address carried over');
  domains.querySelector('summary').click();
  check(!action('bind').disabled,'configured relay');
  mail().querySelector('[name=address]').value='name@outside.invalid';
  action('bind').click();
  await wait('domain guidance',()=>idle() && domains.open && mail().querySelector('[role=status]').textContent.length);
  action('compose').click();
  await wait('compose',()=>inFolder('compose'));
  const to=mail().querySelector('select');
  to.value=[...to.options].find(o=>o.textContent.startsWith("bob")).value;
  mail().querySelector('[name=subject]').value='来自 Alice';
  mail().querySelector('[name=body]').value='<strong>plain</strong>';
  action('attach').click();
  const picker=()=>q('.personal-picker[open]');
  const item=name=>[...picker().querySelectorAll('.asset-file-rows button')].find(b=>b.textContent===name);
  await wait('personal directory',()=>picker() && item('data/'));
  check(!item('mailbox/') && !item('receipts/'),'protected folders not selectable');
  item('data/').click();
  await wait('attach selection',()=>item('attach.txt'));
  item('attach.txt').click();
  await wait('snapshot',()=>idle() && action('remove'));
  action('draft').click();
  await wait('draft saved',()=>inFolder('drafts') && action('open'));
  action('open').click();
  await wait('draft review',()=>idle() && action('submit'));
  action('submit').click();
  await wait('sent snapshot',()=>inFolder('sent') && action('open'));
  mail().querySelector('[data-close]').click();
  await logout();
  await login("Bob","canvas");
  win.location.hash='#/workspace';
  await wait('bob workspace',()=>!page.hidden && ready() && dir('data'));
  check(page.querySelector('[data-paste]').disabled,'clipboard cleared');
  page.querySelector('[data-mail]').click();
  await wait('bob mail',()=>inFolder('inbox') && action('open'));
  action('open').click();
  await wait('bob attachment',()=>idle() && action('save'));
  check(mail().querySelector("pre").textContent.trim()==='<strong>plain</strong>' && !action("accept"),'inert text');
  action('save').click();
  await wait('save destination',()=>picker() && !picker().querySelector('[data-accept]').disabled &&
      picker().querySelector('code').textContent==='~/data/');
  picker().querySelector('[data-accept]').click();
  await wait('saved',()=>idle() && mail().querySelector('[role=status]').textContent.includes('attach.txt'));
  await observe({ok:true});
"""


@pytest.mark.parametrize("live_studio", [SCENARIO], indirect=True, ids=["mail"])
def test_workspace_and_mail(live_studio, monkeypatch):
    observed, resume, accounts, _ = live_studio
    monkeypatch.setenv("OPERONSI_SMTP_HOST", "127.0.0.1")
    monkeypatch.setenv("OPERONSI_SMTP_PORT", "0")
    assert observed.get(timeout=30) == {"lease": "personal"}
    folder = accounts.workspace_directory(accounts.data_root, "alice")
    (folder / "data/attach.txt").write_text("account only")
    (folder / "data/b.txt").write_text("b")
    resume.set()
    result = observed.get(timeout=45)
    assert result == {"ok": True}, result
    assert len(list((folder / "graphs").iterdir())) == 2
    bob = accounts.workspace_directory(accounts.data_root, "bob")
    assert (bob / "data/attach.txt").read_text() == "account only"


SAVE = SETUP + CHART + r"""
  press('export-graph');
  const picker=()=>q('.personal-picker[open]');
  await wait('save graph to private workspace',()=>picker() && picker().querySelector('code').textContent==='~/graphs/');
  picker().querySelector('[data-accept]').click();
  await wait('private graph',()=>!page.inert && c('result').textContent.includes('store_sales.opgraph'));
  press('save');
  await wait('saved',()=>!page.inert && /^[0-9a-f]{64}$/.test(c('revision').textContent));
  press('check');
  await wait('review',()=>dialog.open && visible(c('confirm-build')));
  press('confirm-build');
  await wait('preview',()=>visible(c('download-plan')) || (!page.inert && !dialog.open));
  check(visible(c('download-plan')), 'preview reply ' + c('result').textContent.slice(0,200));
  press('download-plan');
  await wait('save archive',()=>picker() && picker().querySelector('code').textContent==='~/capsules/');
  picker().querySelector('[data-accept]').click();
  await wait('saved archive',()=>c('downloads').textContent.includes('.opcapsule'));
  await observe({ok:true});
"""


@pytest.mark.parametrize("live_studio", [SAVE], indirect=True, ids=["exchange"])
def test_exchange_in_personal_workspace(live_studio):
    observed, _, accounts, _ = live_studio
    result = observed.get(timeout=45)
    assert result == {"ok": True}, result
    folder = accounts.workspace_directory(accounts.data_root, "alice")
    graph = json.loads((folder / "graphs/store_sales.opgraph").read_text())
    assert graph["layout"] and graph["inputs"] == {"source1": {"type": "text"}}
    archive, = (folder / "capsules").glob("*.opcapsule")
    assert archive.read_bytes().startswith(b"PK")
