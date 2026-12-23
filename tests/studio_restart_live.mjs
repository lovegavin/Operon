// Each checkpoint reattaches to the same disposable browser tab. The gateway
// process and its lifetime are controlled exclusively by the Python test.
import {readFileSync} from "node:fs";
import {join} from "node:path";
import {setTimeout as sleep} from "node:timers/promises";

const inputs = JSON.parse(readFileSync(0, "utf8"));
const end = Date.now() + 15000;
let target;
while (!target && Date.now() < end) {
  try {
    const port = parseInt(readFileSync(join(inputs.profile, "DevToolsActivePort"), "utf8"), 10);
    const tabs = await (await fetch("http://127.0.0.1:" + port + "/json/list")).json();
    target = tabs.find(tab => tab.type === "page" && tab.url.split("#")[0] === inputs.url);
  } catch { /* The temporary profile is still starting. */ }
  if (!target) await sleep(50);
}
if (!target) throw Error("Studio tab unavailable");
const socket = new WebSocket(target.webSocketDebuggerUrl);
await new Promise((resolve, reject) => { socket.onopen = resolve; socket.onerror = reject; });
let sequence = 0;
function send(method, params = {}) {
  const id = ++sequence;
  return new Promise((resolve, reject) => {
    socket.onmessage = ({data}) => {
      const message = JSON.parse(data);
      if (id !== message.id) return;
      if (message.error) reject(Error(message.error.message));
      else resolve(message.result);
    };
    socket.send(JSON.stringify({id, method, params}));
  });
}

async function exercise({phase, password, capsule, run, revision, portable}) {
  const el = id => document.getElementById(id);
  const field = name => el("analysis-" + name);
  const check = (ok, label) => { if (!ok) throw Error(label); };
  async function wait(label, until) {
    const end = Date.now() + 20000;
    while (!until() || field("controls")?.disabled) {
      if (el("fatal") && !el("fatal").hidden) throw Error(el("fatal").textContent);
      if (label === "sign in" && el("login-error").textContent) throw Error(el("login-error").textContent);
      check(Date.now() < end, label + " timed out");
      await new Promise(resolve => setTimeout(resolve, 50));
    }
  }
  function input(id, value) {
    field(id).value = value;
    field(id).dispatchEvent(new Event("input", {bubbles:true}));
  }
  async function click(name) {
    check(!field(name).matches(":disabled"), name + " disabled");
    field(name).click();
    await wait(name, () => true);
  }
  async function login() {
    await wait("login", () => document.readyState === "complete" && el("login-view") && !el("login-view").hidden);
    el("login-account").value = "alice";
    el("login-password").value = password;
    el("login-form").requestSubmit();
    await wait("sign in", () => !el("app-view").hidden && el("whoami").textContent === "alice");
    check(!el("login-password").value, "submitted password remains in form");
  }
  function historyReady() {
    return el("whoami")?.textContent === "alice" && !el("page-analysis").hidden &&
      Array.from(field("capsules").options).some(option => option.value === capsule);
  }
  if (phase === "create") {
    await login();
    await wait("overview", () => !el("page-overview").hidden);
    el("page-overview").querySelector('a[href="#/analysis"]').click();
    await wait("initial analysis", () => !el("page-analysis").hidden && !field("save").disabled);
    input("group", "门店");
    input("value", "实收");
    input("csv", "门店,实收\n北店,2\n南店,-3\n北店,\n北店,8\n");
    await click("quick");
  } else if (phase === "offline" || phase === "retry") {
    check(field("capsule").value === capsule && field("run-id").value === run, "original selection lost");
    await click("lookup");
    if (phase === "offline") {
      check(field("status").textContent && field("result").hidden && !field("report").textContent &&
        !field("download-chart").hasAttribute("href") && el("whoami").textContent === "alice", "outage not shown");
      return {offline:true};
    }
  } else if (phase === "reload") {
    await wait("session restored after reload", historyReady);
    check(field("result").hidden && !field("run-id").value && el("login-view").hidden, "expected clean restored editor");
    check(Array.from(field("saved").options).some(option => option.value === revision), "missing graph");
    if (portable) check(field("example").disabled, "uninstalled table library still active");
    input("group", "门店");
    input("value", "实收");
    await click("find");
    const matches = field("matches");
    matches.value = run;
    matches.dispatchEvent(new Event("change", {bubbles:true}));
    check(field("capsule").value === capsule && field("run-id").value === run, "wrong historical run");
    await click("lookup");
    for (const kind of ["groups", "chart", "report"]) field("download-" + kind).click();
  } else if (phase === "relogin") {
    el("profile-menu-toggle").click();
    el("logout").click();
    await wait("sign out", () => !el("login-view").hidden);
    check(!el("whoami").textContent && !field("capsule").value && !field("report").textContent &&
      !field("saved").options.length && !field("download-groups").hasAttribute("href"), "history retained after logout");
    await login();
    await wait("history after login", historyReady);
    input("capsule", capsule);
    check(Array.from(field("runs").options).some(option => option.value === run), "missing original run");
    await click("run");
  } else throw Error("unexpected phase");
  check(!field("result").hidden && el("whoami").textContent === "alice", "missing grouped result");
  await field("chart").decode();
  return {revision:field("revision").textContent, capsule:field("capsule").value, run:field("run-id").value,
    rows:Array.from(field("rows").rows, row => Array.from(row.cells, cell => cell.textContent))};
}

try {
  if (inputs.phase === "create") {
    while (true) {
      const ready = await send("Runtime.evaluate", {
        expression: 'document.readyState === "complete" && !!document.getElementById("login-form")'
      });
      if (ready.result.value) break;
      if (Date.now() > end) throw Error("Initial document unavailable");
      await sleep(50);
    }
  }
  if (inputs.phase === "reload") {
    await send("Page.enable");
    const loaded = new Promise(resolve => socket.addEventListener("message", ({data}) => {
      if (JSON.parse(data).method === "Page.loadEventFired") resolve();
    }));
    await send("Page.reload", {ignoreCache:true});
    await loaded;
  }
  const {profile, url, ...scenario} = inputs;
  const expression = "(" + exercise + ")(" + JSON.stringify(scenario) + ")";
  const response = await send("Runtime.evaluate", {expression, awaitPromise:true, returnByValue:true});
  if (response.exceptionDetails) throw Error(response.exceptionDetails.exception?.description || "Studio check failed");
  console.log(JSON.stringify(response.result.value));
} finally {
  socket.close();
}
