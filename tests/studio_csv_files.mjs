// Drive only the throwaway Chromium profile launched by test_studio_analysis_live.py.
import assert from "node:assert/strict";
import {readFileSync} from "node:fs";
import {basename, join} from "node:path";
import {setTimeout as sleep} from "node:timers/promises";

const [url, profile, selected, dropped, directory] = process.argv.slice(2);

async function wait(label, check) {
  const end = Date.now() + 15000;
  do {
    const value = await check();
    if (value) return value;
    await sleep(50);
  } while (Date.now() < end);
  throw Error(label);
}

const target = await wait("Studio test tab", async () => {
  try {
    const port = parseInt(readFileSync(join(profile, "DevToolsActivePort"), "utf8"), 10);
    const tabs = await (await fetch("http://127.0.0.1:" + port + "/json/list")).json();
    return tabs.find(tab => tab.type === "page" && tab.url === url);
  } catch { return false; }
});
const socket = new WebSocket(target.webSocketDebuggerUrl);
await new Promise((resolve, reject) => { socket.onopen = resolve; socket.onerror = reject; });
const pending = new Map(), sent = [];
let chooser;
let sequence = 0;
socket.onmessage = ({data}) => {
  const {id, method, params, result, error} = JSON.parse(data);
  if (method === "Page.fileChooserOpened") chooser = params;
  if (method === "Network.requestWillBeSent") {
    const {url, postData} = params.request;
    sent.push({url, postData});
  }
  if (pending.has(id)) {
    const {resolve, reject} = pending.get(id);
    pending.delete(id);
    if (error) reject(Error(error.message));
    else resolve(result);
  }
};
function send(method, params = {}) {
  const id = ++sequence;
  return new Promise((resolve, reject) => {
    pending.set(id, {resolve, reject});
    socket.send(JSON.stringify({id, method, params}));
  });
}
async function page(action) {
  const expression = "(" + action + ")(id => document.getElementById(id))";
  const response = await send("Runtime.evaluate", {expression, returnByValue:true,userGesture:true});
  if (response.exceptionDetails) throw Error(response.exceptionDetails.exception?.description || response.exceptionDetails.text);
  return response.result.value;
}

try {
  await wait("login ready", () => page(el => document.readyState === "complete" && !!el("login-lang")));
  await page(el => {
    el("login-lang").value = "en";
    el("login-lang").dispatchEvent(new Event("change"));
    el("login-account").value = "alice";
    el("login-password").value = "Alice-Test-12345";
    el("login-form").requestSubmit();
  });
  await wait("canvas", () => page(el => !el("page-canvas").hidden && !el("app-view").hidden));
  await page(el => { el('profile-menu-toggle').click(); el('menu-workspace').click(); });
  const entries = () => page(el => Array.from(el('page-workspace').querySelectorAll('[data-select-path]'),
                                               item => item.dataset.selectPath));
  const ready = () => page(el => !el('page-workspace').hasAttribute('aria-busy') &&
      el('page-workspace').querySelector('[data-cwd]')?.textContent === '~/');
  await wait("personal workspace", ready);
  await send('Network.enable');
  await send('Page.enable');
  await send('Page.setInterceptFileChooserDialog', {enabled:true});
  await page(el => el('page-workspace').querySelector('[data-upload]').click());
  await wait('native file picker', () => chooser);
  assert.equal(chooser.mode,'selectMultiple');
  await send('DOM.setFileInputFiles', {backendNodeId:chooser.backendNodeId, files:[selected]});
  await wait('selected file uploaded', async () => await ready() && (await entries()).includes('~/' + basename(selected)));
  const position = await page(el => {
    const panel = el('page-workspace').querySelector('[data-browser]');
    panel.scrollIntoView({block:'center'});
    const rect = panel.getBoundingClientRect();
    const x = rect.left + rect.width / 2, y = rect.top + 20;
    if (!panel.contains(document.elementFromPoint(x,y))) throw Error('workspace drop target hidden');
    return {x,y};
  });
  for (const type of ['dragEnter','dragOver','drop']) {
    await send('Input.dispatchDragEvent',{type,...position,data:{items:[],files:[dropped],dragOperationsMask:1}});
  }
  await wait('dropped file uploaded', async () => await ready() && (await entries()).includes('~/' + basename(dropped)))
      .catch(async error=>{throw Error(error + ' ' + await page(el => el('page-workspace').innerText));});
  const requests = sent.filter(item => item.url === url + 'api/execute').map(item=>JSON.parse(item.postData));
  const uploads = requests.filter(item=>item.command==='transfer.start');
  assert.deepEqual(uploads.map(item=>item.args.path), [selected,dropped].map(file=>'~/'+basename(file)));
  assert.equal(requests.filter(item=>item.command==='transfer.finish').length,2);
  assert.ok(!JSON.stringify(requests).includes(directory));
  assert.ok(!requests.some(item=>item.command==='analysis.group' || item.command==='analysis.build'));
} finally {
  socket.close();
}
