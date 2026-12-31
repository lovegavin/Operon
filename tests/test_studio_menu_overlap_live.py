"""Live menu hit testing and result previews under docs/protocol/{graph,capsule-run}.md."""

import base64
import hashlib
import json
from pathlib import Path
import shutil
import socket
import subprocess

import pytest

from operonsi import account_settings
from operonsi.accounts import Accounts
from operonsi.analysis import Workspace
from operonsi.lan_identity import ensure_identity
from operonsi.serve import create_gateway
from test_analysis_queue import build
from test_studio_analysis_live import _serve_studio, live_studio, operator_runtime, studio_chrome
from test_studio_canvas_validation_live import DRIVER
from test_studio_operator_catalog_live import official_library, tables


# A DOM click alone also succeeds on a button under another menu. Send pointer events
# to the center of each control in a disposable Chromium tab.
MENU = r"""
import {readFileSync} from 'node:fs';
import {join} from 'node:path';
import {setTimeout as sleep} from 'node:timers/promises';

const {url, profile, password, capsule, locale} = JSON.parse(readFileSync(0, 'utf8'));
async function wait(label, test) {
  const until = Date.now() + 15000;
  do {
    const value = await test();
    if (value) return value;
    await sleep(40);
  } while (Date.now() < until);
  throw Error(label);
}
const tab = await wait('Studio tab', async () => {
  try {
    const port = parseInt(readFileSync(join(profile, 'DevToolsActivePort'), 'utf8'), 10);
    const tabs = await (await fetch('http://127.0.0.1:' + port + '/json/list')).json();
    return tabs.find(t => t.type === 'page' && t.url === url);
  } catch { return false; }
});
const ws = new WebSocket(tab.webSocketDebuggerUrl);
await new Promise((resolve, reject) => { ws.onopen = resolve; ws.onerror = reject; });
let sequence = 0;
function send(method, params) {
  const id = ++sequence;
  return new Promise((resolve, reject) => {
    ws.onmessage = ({data}) => {
      const msg = JSON.parse(data);
      if (msg.id !== id) return;
      if (msg.error) reject(Error(msg.error.message));
      else resolve(msg.result);
    };
    ws.send(JSON.stringify({id, method, params}));
  });
}
async function page(fn, ...args) {
  const expression = '(' + fn + ')(s => document.querySelector(s), ...' + JSON.stringify(args) + ')';
  const reply = await send('Runtime.evaluate', {expression, returnByValue:true});
  if (reply.exceptionDetails) throw Error(reply.exceptionDetails.text);
  return reply.result.value;
}
async function click(selector) {
  const {x, y, obstacle} = await wait(selector, () => page((q, s) => {
    const el = q(s);
    if (!el?.checkVisibility() || el.matches(':disabled')) return;
    el.scrollIntoView({block:'nearest'});
    const box = el.getBoundingClientRect(), x = box.x + box.width/2, y = box.y + box.height/2;
    const hit = document.elementFromPoint(x, y);
    return {x, y, obstacle:el.contains(hit) ? '' : hit?.closest('[id]')?.id || 'unknown'};
  }, selector));
  if (obstacle) throw Error(selector + ' blocked by ' + obstacle);
  for (const type of ['mousePressed','mouseReleased'])
    await send('Input.dispatchMouseEvent', {type, x, y, button:'left', clickCount:1});
}
try {
  await send('Emulation.setDeviceMetricsOverride', {width:1536, height:960, deviceScaleFactor:1.25, mobile:false});
  await wait('login', () => page(q => document.readyState === 'complete' && q('#login-account')?.checkVisibility()));
  await page((q, lang, secret) => {
    q('#login-lang').value = lang;
    q('#login-lang').dispatchEvent(new Event('change'));
    q('#login-account').value = 'account_' + 'x'.repeat(56);
    q('#login-password').value = secret;
  }, locale, password);
  await click('#login-form button');
  const menu = '#workspace-navigation > summary';
  await click(menu);
  await click('#nav a[href="#/capsules"]');
  await wait('capsule list', () => page(q => q('#capsule-rows [data-capsule-open]')?.checkVisibility()));
  const afterLink = await page(q => q('#workspace-navigation').open);
  await click('#capsule-rows [data-capsule-open="' + capsule + '"]');
  await wait('canvas review', () => page((q, id) => {
    const review = q('#canvas-review-dialog[open]');
    return review?.textContent.includes(id) && q('#canvas-close-review')?.checkVisibility();
  }, capsule));
  await click('#canvas-close-review');
  const widths = [];
  for (const width of [320, 375, 768, 1536]) {
    await send('Emulation.setDeviceMetricsOverride', {width, height:960, deviceScaleFactor:1.25, mobile:false});
    const layout = await wait('responsive navigation', () => page((q, width) => {
      if (window.innerWidth !== width || q('#canvas-review-dialog').open) return;
      const buttons = [q('#workspace-navigation > summary'), q('#profile-menu-toggle')];
      const boxes = buttons.map(el => el.getBoundingClientRect());
      return {width, gap:boxes[1].left - boxes[0].right,
        hits:boxes.map((r,i) => r.width > 0 && r.left >= 0 && r.right <= width + 0.5 &&
          buttons[i].contains(document.elementFromPoint(r.left+r.width/2,r.top+r.height/2)))};
    }, width));
    widths.push(layout);
    await click(menu);
    await click('#profile-menu-toggle');
    await wait('only profile open', () => page(q =>
      !q('#workspace-navigation').open && q('#profile-menu-toggle').ariaExpanded === 'true'));
    await click('#profile-menu-toggle');
  }
  // Also exercise a direct switch, without following a navigation link.
  if (!await page(q => q('#workspace-navigation').open)) await click(menu);
  await click('#profile-menu-toggle');
  const state = await wait('account menu', () => page(q => {
    const el = q('#logout');
    if (!el.checkVisibility()) return;
    const rect = el.getBoundingClientRect();
    const hit = document.elementFromPoint(rect.x + rect.width/2, rect.y + rect.height/2);
    return {workspaceOpen:q('#workspace-navigation').open, profileExpanded:q('#profile-menu-toggle').ariaExpanded,
      logoutHit:el.contains(hit), hit:hit.closest('[id]')?.id, locale:document.documentElement.lang};
  }));
  if (state.logoutHit) {
    await click('#logout');
    await wait('sign out', () => page(q => q('#login-account').checkVisibility() && !q('#whoami').textContent));
  }
  const signedOut = await page(q => q('#app-view').hidden && !q('#login-view').hidden);
  console.log(JSON.stringify({afterLink, ...state, signedOut, widths}));
} finally {
  ws.close();
}
"""


@pytest.mark.parametrize('locale', ['zh', 'en'])
def test_workspace_navigation_does_not_cover_sign_out(studio_chrome, tables, tmp_path, locale, record_property):
    node = shutil.which('node') or Path.home() / '.local/node/bin/node'
    if not Path(node).is_file() or subprocess.run([node, '-e', 'process.exit(typeof WebSocket === "function" ? 0 : 1)']).returncode:
        pytest.skip('Node with built-in WebSocket required for Chromium mouse events')
    user = Accounts(tmp_path / 'data', tmp_path / 'secrets').create('account_' + 'x' * 56)
    account_settings.update_preferences(tmp_path / 'data', user['account'], {'language': locale})
    capsule = build(Workspace(tmp_path / 'data', user['account']))
    from cryptography import x509
    from cryptography.hazmat.primitives import serialization

    profile = tmp_path / 'chrome'
    cert, key, _ = ensure_identity(tmp_path, ['127.0.0.1'])
    public = x509.load_pem_x509_certificate(cert.read_bytes()).public_key()
    spki = public.public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
    pin = base64.b64encode(hashlib.sha256(spki).digest()).decode('ascii')
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        url = f'https://127.0.0.1:{sock.getsockname()[1]}/'
        inputs = dict(url=url, profile=str(profile), password=user['password'], capsule=capsule, locale=locale)
        app = create_gateway(tmp_path, advertised_endpoint=url + 'mcp')
        with _serve_studio(app, sock, ssl_certfile=cert, ssl_keyfile=key):
            with subprocess.Popen([studio_chrome, '--headless', '--no-first-run', '--disable-background-networking',
                                   '--disable-component-update', '--no-proxy-server', '--remote-debugging-port=0',
                                   '--ignore-certificate-errors-spki-list=' + pin,
                                   f'--user-data-dir={profile}', url]) as browser:
                try:
                    result = subprocess.run([node, '--input-type=module', '-e', MENU], input=json.dumps(inputs),
                                            capture_output=True, encoding='utf-8', timeout=75)
                finally:
                    browser.terminate()
    assert result.returncode == 0, result.stderr
    seen = json.loads(result.stdout)
    record_property('workspace_profile_click', json.dumps(seen))
    assert seen['locale'].startswith(locale)
    assert [row['width'] for row in seen['widths']] == [320, 375, 768, 1536]
    assert all(row['gap'] >= 0 and all(row['hits']) for row in seen['widths']), seen
    assert not seen['afterLink'] and not seen['workspaceOpen'], seen
    assert seen['profileExpanded'] == 'true' and seen['logoutHit'] and seen['signedOut'], seen


SUMMARY = DRIVER + r"""
  win.frameElement.width = 1366;
  win.frameElement.height = 920;
  const id = '0'.repeat(700) + '甲,"乙';
  q('#canvas-sources [data-source="reader"]').click();
  op('operonsi-seed.read_table').click();
  await bindFixture('text', '001,9007199254740993\n"' + id.replaceAll('"', '""') + '",8\n');
  for (const [key, value] of Object.entries({format:'csv_no_header', column_names:'id,x',
      columns:'x', info_columns:'id', representation:'counts'})) edit(param(key), value);
  check(!output('form'), 'intermediate values belong to the computation log');
  await saveGraph();
  await perform('build');
  await wait('preview', () => enabled(c('confirm-submit')));
  c('retain-forms').click();
  c('confirm-submit').click();
  const card = () => q('#canvas-log-cards [data-source="n1.form"]');
  await wait('Form card', () => enabled(card()));
  const samples = [];
  for (const locale of ['zh', 'en']) {
    q('#lang').value = locale;
    q('#lang').dispatchEvent(new win.Event('change', {bubbles:true}));
    await wait('translated card', () => doc.documentElement.lang.startsWith(locale) && enabled(card()));
    await doc.fonts.ready;
    const preview = card().querySelector('.canvas-output-text').textContent;
    const label = [...card().querySelectorAll('span')].find(el => /查看完整输出|View full output/.test(el.innerText));
    const visible = label && label.checkVisibility() && label.clientWidth >= label.scrollWidth - 1 &&
      label.clientHeight >= label.scrollHeight - 1;
    card().click();
    const full = c('output-view').querySelector('pre').textContent;
    c('close-review').click();
    samples.push({locale, preview, full, label:label?.innerText || '', visible:!!visible});
  }
  await observe({samples, run:c('receipt').dataset.run});
"""


@pytest.mark.parametrize('live_studio', [SUMMARY], indirect=True, ids=['form'])
def test_form_summary_opens_complete_output(operator_runtime, official_library, live_studio, tmp_path, record_property):
    seen = live_studio[0].get(timeout=45)
    assert 'samples' in seen, seen
    path, = (tmp_path / 'data/analysis').glob('*/capsules/*/runs/*.json')
    record = json.loads(path.read_bytes())['record']
    assert seen['run'] == record['run_id'] and record['status'] == 'succeeded'
    labels = {'zh': '摘要 · 查看完整输出', 'en': 'Summary · View full output'}
    assert [s['locale'] for s in seen['samples']] == list(labels)
    for sample in seen['samples']:
        full, preview = sample.pop('full'), sample.pop('preview')
        assert record['retain_forms'] is True and record['result'] == {}
        assert json.loads(full) == record['steps'][0]['outputs']['form']
        assert json.loads(full)['info']['id'] == ['001', '0' * 700 + '甲,"乙']
        assert len(preview) < len(full) and '9007199254740993' in preview
        sample.update(full_sha256=hashlib.sha256(full.encode()).hexdigest(), preview_chars=len(preview))
    record_property('form_previews', json.dumps(seen, ensure_ascii=False))
    for sample in seen['samples']:
        assert sample['label'] == labels[sample['locale']] and sample['visible'], sample
