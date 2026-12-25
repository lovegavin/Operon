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
let sequence = 0;
socket.onmessage = ({data}) => {
  const {id, method, params, result, error} = JSON.parse(data);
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
  const response = await send("Runtime.evaluate", {expression, returnByValue:true});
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
  await page(() => { location.hash = "#/analysis"; });
  const settled = () => page(el => !el("analysis-controls").disabled);
  await wait("analysis", () => page(el => !el("page-analysis").hidden && !el("analysis-file").matches(":disabled")));
  assert.match(await page(el => el("analysis-drop").innerText), /drop one/);
  const fileName = () => page(el => el("analysis-drop").querySelector(".canvas-file-status").innerText);
  assert.equal(await fileName(), "No file selected");
  assert.equal(await page(el => el("analysis-drop").querySelector(".canvas-file-action").innerText.trim()), "Choose file");
  const {root} = await send("DOM.getDocument");
  const {nodeId} = await send("DOM.querySelector", {nodeId:root.nodeId, selector:"#analysis-file"});
  await send("Network.enable");
  const preview = () => page(el => el("analysis-csv").value);
  async function drag(files, onInput = false) {
    const {zone, input} = await page(el => {
      el("analysis-drop").scrollIntoView({block:"center"});
      const zone = el("analysis-drop").getBoundingClientRect();
      const input = el("analysis-file").getBoundingClientRect();
      return {zone:{x:zone.left + 10, y:zone.top + 10}, input:{x:input.left + 10, y:input.top + 10}};
    });
    for (const type of ["dragEnter", "dragOver", "drop"]) {
      await send("Input.dispatchDragEvent", {type, ...(onInput ? input : zone), data:{items:[], files, dragOperationsMask:1}});
    }
    await wait("drop settled", settled);
  }
  for (const files of [[selected, dropped], [directory]]) {
    await send("DOM.setFileInputFiles", {nodeId, files:[selected]});
    await wait("disk selection", settled);
    assert.equal(await preview(), readFileSync(selected, "utf8"));
    assert.equal(await fileName(), basename(selected));
    await drag(files, files.length > 1);
    assert.equal(await preview(), "");
    assert.equal(await fileName(), "No file selected");
    assert.match(await page(el => el("analysis-status").textContent), /one CSV file/);
  }
  await drag([dropped], true);
  const csv = readFileSync(dropped, "utf8");
  assert.equal(await preview(), csv.replaceAll("\r\n", "\n"));
  assert.equal(await page(el => el("analysis-file").files[0].name), basename(dropped));
  assert.equal(await fileName(), basename(dropped));
  assert.deepEqual(sent.map(request => request.url), []);
  await page(el => {
    for (const [id, value] of [["analysis-group","店名"], ["analysis-value","销售额"]]) {
      el(id).value = value;
      el(id).dispatchEvent(new Event("input"));
    }
    el("analysis-quick").click();
  });
  await wait("analysis complete", settled);
  assert.deepEqual(await page(el => Array.from(el("analysis-rows").rows, r => Array.from(r.cells, c => c.textContent))),
    [["东店", "2", "16", "8"]]);
  const bodies = sent.filter(request => request.url === url + "api/execute").map(request => JSON.parse(request.postData));
  const submissions = bodies.filter(body => body.command === "analysis.group");
  assert.equal(submissions.length, 1);
  const {request_id} = submissions[0].args;
  assert.match(request_id, /^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$/);
  assert.deepEqual(submissions[0].args, {csv, group:"店名", value:"销售额", request_id});
  assert.ok(!JSON.stringify(bodies).includes(basename(dropped)));
} finally {
  socket.close();
}
