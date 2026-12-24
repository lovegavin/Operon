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

async function exercise({phase, password, account = "alice", capsule, run, revision, portable, launcher, wheel,
                         host, remote, remotePassword, inputHash, interrupted = []}) {
  const el = id => document.getElementById(id);
  const field = name => el("analysis-" + name);
  const check = (ok, label) => { if (!ok) throw Error(label); };
  async function wait(label, until) {
    const end = Date.now() + (["connect", "workspace", "retrieve", "revoke"].includes(phase) ? 60000 : 20000);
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
    el("login-account").value = account;
    el("login-password").value = password;
    el("login-form").requestSubmit();
    await wait("sign in", () => !el("app-view").hidden && el("whoami").textContent === account);
    check(!el("login-password").value, "submitted password remains in form");
  }
  function historyReady() {
    return el("whoami")?.textContent === account && !el("page-analysis").hidden &&
      Array.from(field("capsules").options).some(option => option.value === capsule);
  }
  const draft = "门店,实收\n北店,2\n南店,-3\n北店,\n北店,8\n";
  function enterDraft() {
    input("group", "门店");
    input("value", "实收");
    input("csv", draft);
  }
  function checkDraft() {
    check(field("csv").value === draft && field("group").value === "门店" &&
      field("value").value === "实收" && !field("capsule").value, "unsaved CSV and columns must survive maintenance");
  }
  if (["empty", "pickup", "history"].includes(phase) || (phase === "create" && !portable)) {
    await login();
    await wait("overview", () => !el("page-overview").hidden);
    if (phase === "history") {
      for (const [locale, expected] of [["en", "Reopen saved analyses"], ["zh", "查回已保存的分析"]]) {
        el("lang").value = locale;
        el("lang").dispatchEvent(new Event("change", {bubbles:true}));
        await wait("overview hint " + locale, () => el("overview-analysis-hint").innerText.includes(expected));
      }
    }
    el("page-overview").querySelector('a[href="#/analysis"]').click();
    await wait("initial analysis", () => !el("page-analysis").hidden && !field("file").disabled);
  }
  if (phase === "connect" || phase === "workspace" || phase === "retrieve") {
    await login();
    await wait("overview", () => !el("page-overview").hidden);
    document.querySelector('a[href="#/remotes"]').click();
    await wait("locations", () => !el("page-remotes").hidden);
    const location = () => document.querySelector('[data-remote-login="lab"]:not([data-remote-account])');
    if (phase === "connect") {
      await wait("manage locations", () => !el("remote-management").hidden);
      el("remote-name").value = "lab";
      el("remote-channel").value = "ssh";
      el("remote-channel").dispatchEvent(new Event("change", {bubbles:true}));
      el("remote-ssh-host").value = host;
      el("remote-root").value = remote;
      el("remote-add").click();
      await wait("verified location", location);
      return {verified:true};
    }
    const open = () => document.querySelector('[data-remote-workspace="lab"][data-remote-account="worker"]');
    const ws = name => el("workspace-" + name);
    const ready = () => !ws("panel").hidden && !ws("controls").disabled;
    const step = async name => {
      check(!ws(name).matches(":disabled"), name + " disabled");
      ws(name).click();
      await wait(name, ready);
      check(!ws("status").classList.contains("error"), name + " rejected");
    };
    const set = (name, value) => {
      const control = ws(name);
      check(!control.matches(":disabled"), name + " disabled");
      control.value = value;
      check(control.value === value, "missing choice " + name);
      control.dispatchEvent(new Event(control.tagName === "SELECT" ? "change" : "input", {bubbles:true}));
    };
    if (phase === "workspace") {
      await wait("remote sign in", location);
      check(!open(), "signed in before choosing remote account");
      location().click();
      for (const [kind, value] of [["text","worker"],["password",remotePassword]]) {
        await wait(kind, () => el("credential-dialog").open && el("credential-input").type === kind);
        el("credential-input").value = value;
        el("credential-form").requestSubmit();
      }
    }
    await wait("workspace link", open);
    check(!el("credential-input").value && ws("panel").hidden, "unexpected workspace state");
    open().click();
    await wait("workspace ready", ready);
    check(ws("destination").textContent.includes("worker") &&
          ws("destination").textContent.includes("lab"), "unexpected destination");
    if (phase === "workspace") {
      set("file", "11 月");
      await step("inspect");
      set("file", "11 月/明细.CSV");
      await step("inspect");
      check(ws("metadata").textContent.includes(inputHash), "wrong selected digest");
      set("group", "地区");
      set("value", "净额");
      await step("save");
      const saved = ws("revision").textContent;
      await step("build");
      const built = ws("capsule").value;
      await step("submit");
      const cancelled = ws("run-id").value;
      await step("cancel");
      check(ws("export").disabled, "cancelled export enabled");
      await step("submit");
      const queued = ws("run-id").value;
      check(queued && cancelled && queued !== cancelled, "expected distinct runs");
      return {capsule:built, revision:saved, cancelled, run:queued};
    }
    set("run-id", run);
    await step("check");
    check(ws("capsule").value === capsule && !ws("export").disabled &&
          ws("result").hidden, "no automatic result download");
    await step("export");
    check(!ws("result").hidden, "output missing");
    await ws("chart").decode();
    const rows = Array.from(ws("rows").rows, row => Array.from(row.cells, cell => cell.textContent));
    for (const kind of ["groups", "chart", "report"]) ws("download-" + kind).click();
    return {rows, capsule:ws("capsule").value, run:ws("run-id").value};
  }
  if (phase === "pickup" || phase === "history") {
    await wait("saved analyses", historyReady);
    if (phase === "history") {
      input("group", "地区");
      input("value", "净额");
      await click("find");
      const matches = field("matches");
      check(!field("history").hidden && !matches.value && !field("run-id").value && field("result").hidden &&
          field("matches-warning").innerText.includes("1 项无法核验"), "incomplete search opened a run");
      check(matches.options.length === 2 && matches.options[1].value === run, "wrong verified candidate");
      matches.value = run;
      matches.dispatchEvent(new Event("change", {bubbles:true}));
      check(field("capsule").value === capsule && field("run-id").value === run, "incorrect selected run");
    } else input("capsule", capsule);
    for (const failed of interrupted) {
      check(Array.from(field("runs").options).some(option => option.value === failed), "missing interrupted run");
      input("run-id", failed);
      await click("lookup");
      check(field("result").hidden && field("named").hidden && field("run-id").value === failed,
            "interruption shown as success");
      for (const [lang, text] of [["zh","运行中断"],["en","Run interrupted"]]) {
        el("lang").value = lang;
        el("lang").dispatchEvent(new Event("change", {bubbles:true}));
        await wait("interruption notice " + lang, () => field("status").textContent.includes(text));
      }
    }
    check(Array.from(field("runs").options).some(option => option.value === run), "missing remote run");
    if (phase === "pickup") input("run-id", run);
    await click("lookup");
    check(!field("result").hidden && field("run-id").value === run, "missing historical result");
    await field("chart").decode();
    const rows = Array.from(field("rows").rows, row => Array.from(row.cells, cell => cell.textContent));
    for (const kind of ["groups", "chart", "report"]) field("download-" + kind).click();
    return {rows, capsule:field("capsule").value, run:field("run-id").value};
  }
  if (phase === "revoke") {
    const action = () => document.querySelector('[data-remote-logout="lab"][data-remote-account="worker"]');
    check(!!action() && !el("workspace-result").hidden, "missing active SSH result");
    const confirmations = [];
    const original = window.confirm;
    try {
      window.confirm = message => {
        confirmations.push(message);
        return message.includes("worker") && message.includes("lab");
      };
      action().click();
    } finally {
      window.confirm = original;
    }
    await wait("sign out of SSH", () => !action() &&
      document.querySelector('[data-remote-login="lab"]:not([data-remote-account])') &&
      /已退出|Signed out/.test(el("remote-status").textContent));
    check(confirmations.length === 1 && el("whoami").textContent === account &&
      !document.querySelector('[data-remote-workspace="lab"]') && el("workspace-panel").hidden &&
      el("workspace-result").hidden && !el("workspace-rows").rows.length && !el("workspace-report").textContent &&
      !el("workspace-download-groups").hasAttribute("href"), "remote sign-out did not clear workspace");
    return {remoteSignedOut:true};
  }
  if (phase === "signout") {
    el("profile-menu-toggle").click();
    el("logout").click();
    await wait("sign out", () => !el("login-view").hidden);
    check(!field("capsule").value && !field("report").textContent && !el("whoami").textContent &&
      !field("download-groups").hasAttribute("href"), "remote download retained after logout");
    return {signedOut:true};
  }
  if (phase === "empty") {
    const info = field("install");
    await wait("first use", () => !info.hidden);
    const language = code => {
      el("lang").value = code;
      el("lang").dispatchEvent(new Event("change", {bubbles:true}));
    };
    language("en");
    check(info.textContent.includes("writable") && info.textContent.includes("not installed") &&
      info.textContent.includes(launcher + " install") &&
      info.textContent.includes(wheel) && field("quick").disabled && field("example").disabled, "first install command");
    language("zh");
    check(info.textContent.includes("可写") && info.textContent.includes("尚未安装") &&
      info.textContent.includes(wheel), "Chinese first install");
    enterDraft();
    check(field("save").disabled, "no saving before installation");
    document.querySelector('#nav a[href="#/libraries"]').click();
    await wait("independent library", () => !el("page-libraries").hidden &&
      el("library-tables").textContent.includes(launcher + " install"));
    const files = new DataTransfer();
    files.items.add(new File(["unneeded"], wheel));
    el("library-picker").files = files.files;
    el("library-picker").dispatchEvent(new Event("change"));
    check(!el("library-file").value && el("library-status").textContent.includes("Studio"), "picker rejected before upload");
    el("library-file").value = "folder/" + wheel;
    el("library-install").click();
    check(!el("library-file").value && el("library-status").textContent.includes("Studio"), "path rejected before approval");
    document.querySelector('#nav a[href="#/analysis"]').click();
    await wait("return", () => !el("page-analysis").hidden);
    checkDraft();
    return {absent:true};
  } else if (phase === "installed" || phase === "incomplete") {
    await click("refresh");
    checkDraft();
    if (phase === "incomplete") {
      check(field("install").textContent.includes(launcher + " repair") &&
        field("install").textContent.includes("table.group") && field("quick").disabled &&
        field("save").disabled && field("build").disabled, "missing implementation");
      return {incomplete:true};
    }
    check(field("install").hidden && !field("quick").disabled, "ready without reloading page");
    document.querySelector('#nav a[href="#/libraries"]').click();
    await wait("verified table operators", () => !el("page-libraries").hidden &&
      el("library-tables").textContent.includes("table.m49_region"));
    check(!el("library-tables").textContent.includes(" install ") &&
      !el("library-rows").querySelector("button"), "standalone library is read only");
    document.querySelector('#nav a[href="#/analysis"]').click();
    await wait("return", () => !el("page-analysis").hidden);
    checkDraft();
    return {operators:field("operator").options.length};
  } else if (phase === "create") {
    if (portable) {
      await click("refresh");
      checkDraft();
    } else enterDraft();
    await wait("initial analysis", () => !el("page-analysis").hidden && !field("save").disabled);
    await click("quick");
  } else if (phase === "offline" || phase === "retry") {
    check(field("capsule").value === capsule && field("run-id").value === run, "original selection lost");
    await click("lookup");
    if (phase === "offline") {
      check(field("status").textContent && field("result").hidden && !field("report").textContent &&
        !field("download-chart").hasAttribute("href") && el("whoami").textContent === "alice", "outage not shown");
      return {offline:true};
    }
    await click("refresh");
    check(field("example").disabled === portable && field("capsule").value === capsule &&
      field("run-id").value === run && !field("result").hidden, "library refresh changed selected run");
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
  if (["create", "empty", "pickup", "history", "connect", "workspace", "retrieve"].includes(inputs.phase)) {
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
