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
                         remotePassword, executor, local, interrupted = [], csv, sampleBars}) {
  const el = id => document.getElementById(id);
  const field = name => el("analysis-" + name);
  const check = (ok, label) => { if (!ok) throw Error(label); };
  async function wait(label, until) {
    const end = Date.now() + ((phase.startsWith("delegate-") || ["connect", "access", "recheck"].includes(phase)) ? 60000 : 20000);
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
  function downloadResults() {
    check(!field("download-groups").hasAttribute("href") && !field("groups-log").hidden, "groups in the log");
    for (const kind of ["chart", "report"]) field("download-" + kind).click();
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
  if (phase === "first-owner") {
    const hint = el("bootstrap-hint");
    await wait("portable account setup", () => !hint.hidden && hint.querySelector("pre").getClientRects().length);
    check(el("login-account").value === "admin" && hint.innerText.includes(launcher), "portable setup command");
    return hint.querySelector("pre").innerText.trim().split("\n");
  }
  if (["empty", "pickup", "reopen", "history", "delegate-review", "precision-open"].includes(phase) || (phase === "create" && !portable)) {
    await login();
    await wait("canvas", () => !el("page-canvas").hidden);
    if (phase === "history") {
      el("nav").querySelector('a[href="#/overview"]').click();
      await wait("overview", () => !el("page-overview").hidden);
      for (const [locale, expected] of [["en", "Reopen saved analyses"], ["zh", "查回已保存的分析"]]) {
        el("lang").value = locale;
        el("lang").dispatchEvent(new Event("change", {bubbles:true}));
        await wait("overview hint " + locale, () => el("overview-analysis-hint").innerText.includes(expected));
      }
    }
    location.hash = "#/analysis";
    await wait("initial analysis", () => !el("page-analysis").hidden && !field("file").disabled);
  }
  async function sample(image, points) {
    await image.decode();
    check(image.checkVisibility() && image.clientWidth > 0 && image.clientHeight > 0, "chart not visible");
    const canvas = document.createElement("canvas");
    canvas.width = image.naturalWidth;
    canvas.height = image.naturalHeight;
    const ctx = canvas.getContext("2d");
    ctx.drawImage(image, 0, 0);
    const pixels = points.map(([x, y]) => Array.from(ctx.getImageData(x, y, 1, 1).data));
    return {size:[canvas.width, canvas.height], layout:[image.clientWidth, image.clientHeight], pixels};
  }
  if (phase === "portable-chart") {
    const image = field("chart");
    const chart = await sample(image, [[300,64], [500,64], [300,104], [500,104]]);
    return {...chart, svg:await (await fetch(image.src)).text()};
  }
  if (phase === "precision-open") return {ready:true};
  if (phase === "named-csv") {
    const loaded = () => field("csv").value === csv.replaceAll("\r\n", "\n") &&
      field("file").files[0]?.size === new TextEncoder().encode(csv).length;
    const rows = () => Array.from(field("rows").rows, row => Array.from(row.cells, cell => cell.textContent));
    await wait("replacement CSV", loaded);
    input("group", "门店");
    input("value", "净额");
    await click("find");
    const matches = field("matches");
    check(!matches.value && matches.options.length === 2 && matches.options[1].value === run, "prior run");
    matches.value = run;
    matches.dispatchEvent(new Event("change", {bubbles:true}));
    await click("open-match");
    check(field("revision").textContent === revision && loaded(), "opened revision or selected file changed");
    await click("lookup");
    check(!field("result").hidden && field("result-run").textContent === run &&
          field("result-capsule").textContent === capsule, "previous result");
    const old = rows();
    await click("build");
    const next = field("capsule").value;
    check(next && next !== capsule && !field("run-id").value && loaded(), "build without running");
    await click("run");
    check(!field("result").hidden && field("result-capsule").textContent === next &&
          field("result-revision").textContent === revision, "new result");
    downloadResults();
    return {old, rows:rows(), capsule:next, run:field("result-run").textContent};
  }
  if (phase === "precision") {
    await wait("local CSV", () => field("csv").value === csv &&
      field("file").files[0]?.size === new TextEncoder().encode(csv).length);
    check(field("result").hidden && !field("chart-notes")?.textContent, "stale precision notes");
    input("group", "group");
    input("value", "value");
    await wait("analysis ready", () => !field("quick").disabled);
    await click("quick");
    const ids = {capsule:field("capsule").value, run:field("run-id").value, revision:field("result-revision").textContent};
    const visibleText = name => field(name)?.checkVisibility() ? field(name).innerText : "";
    const notes = () => visibleText("chart-notes");
    const messages = {};
    for (const locale of ["en", "zh"]) {
      el("lang").value = locale;
      el("lang").dispatchEvent(new Event("change", {bubbles:true}));
      messages[locale] = {chart:notes(), report:visibleText("report-note")};
    }
    const rows = Array.from(field("rows").rows, row => Array.from(row.cells, cell => cell.textContent));
    const report = field("report").textContent;
    check(!field("result").hidden && field("step-detail").hidden && !field("chart-notes")?.querySelector("em"),
          "missing result or interpreted group label");
    if (!sampleBars) {
      const visible = Array.from(field("rows").rows, row => Array.from(row.cells, cell => cell.innerText));
      const svg = await (await fetch(field("chart").src)).text();
      return {...ids, rows, messages, report, visible, svg};
    }

    const points = rows.map((_, i) => [300, 64 + 40*i]);
    const first = await sample(field("chart"), points);
    await click("lookup");
    check(field("result-run").textContent === ids.run && field("result-capsule").textContent === ids.capsule &&
          field("result-revision").textContent === ids.revision && field("step-detail").hidden &&
          notes() === messages.zh.chart, "lookup changed result");
    await click("load-steps");
    await wait("recorded steps", () => !field("step-detail").hidden && !field("load-steps").disabled &&
      field("step").querySelector('option[value="chart"]'));
    field("step").value = "chart";
    field("step").dispatchEvent(new Event("change", {bubbles:true}));
    const step = await sample(field("step-chart"), points);
    const svg = field("step-value").textContent;
    check(field("step-operator").textContent === "chart.bar" && field("step-output").value === "svg" &&
          svg === await (await fetch(field("chart").src)).text() &&
          svg === await (await fetch(field("step-chart").src)).text(), "different chart sources");
    downloadResults();
    return {...ids, rows, messages, report, first, step, svg};
  }
  if (["connect", "access", "recheck"].includes(phase)) {
    await login();
    await wait("canvas", () => !el("page-canvas").hidden);
    el("nav").querySelector('a[href="#/overview"]').click();
    await wait("overview", () => !el("page-overview").hidden && el("workspace-identity").textContent.includes(account));
    el("lang").value = "en";
    el("lang").dispatchEvent(new Event("change", {bubbles:true}));
    const original = el("workspace-identity").textContent;
    if (phase !== "connect") {
      document.querySelector('a[href="#/analysis"]').click();
      await wait("local analysis", () => !el("page-analysis").hidden && !field("file").disabled);
      enterDraft();
    }
    document.querySelector('a[href="#/remotes"]').click();
    await wait("locations", () => !el("page-remotes").hidden);
    const location = () => document.querySelector('[data-remote-login="lab"]:not([data-remote-account])');
    const probe = () => document.querySelector('[data-remote-check="lab"]');
    const action = () => document.querySelector('[data-remote-logout="lab"][data-remote-account="worker"]');
    const boundary = () => {
      check(el("workspace-identity").textContent === original && el("remote-workspace").textContent === original &&
            el("whoami").textContent === account, "local workspace changed");
      check(!document.querySelector('[data-remote-workspace], #workspace-panel, #remote-rows a'), "workspace link");
      const targets = Array.from(el("run-target").options, o => o.value).filter(Boolean);
      check(targets.join() === "local" && !field("target").value && field("review").disabled, "remote run target");
      if (phase !== "connect") checkDraft();
    };
    if (phase === "connect") {
      await wait("manage locations", () => !el("remote-management").hidden);
      await wait("verified location", location);
      check(el("remote-rows").textContent.includes(executor), "unexpected saved peer");
      check(!probe() && !action() && !el("credential-dialog").open, "unexpected sign-in");
      boundary();
      return {verified:true};
    }
    await wait("shared location", location);
    check(el("remote-management").hidden, "unexpected administrator controls");
    if (phase === "access") {
      check(!probe() && !action(), "unexpected saved session");
      location().click();
      for (const [kind, value] of [["text","worker"],["password",remotePassword]]) {
        await wait(kind, () => el("credential-dialog").open && el("credential-input").type === kind);
        el("credential-input").value = value;
        el("credential-form").requestSubmit();
      }
    }
    await wait("saved sign-in", () => probe() && action());
    check(!el("credential-input").value && !el("credential-dialog").open, "credential dialog not cleared");
    probe().click();
    await wait("check sign-in", () => probe() && !probe().disabled);
    const status = document.querySelector('[data-remote-status="lab"]').innerText;
    check(["Signed in as worker", "Compute access granted", "No plan sent", "submission unavailable"]
          .every(text => status.includes(text)), "unexpected access result");
    boundary();
    const result = {local:original, peer:action().dataset.remoteRoot, status};
    if (phase === "access") return result;
    const confirmations = [];
    const previousConfirm = window.confirm;
    try {
      window.confirm = message => {
        confirmations.push(message);
        return message.includes("worker") && message.includes("lab");
      };
      action().click();
    } finally {
      window.confirm = previousConfirm;
    }
    await wait("sign out of SSH", () => !action() && !probe() && location() &&
      el("remote-status").textContent.includes("Signed out"));
    check(confirmations.length === 1 && !field("target").querySelector('option[value="lab"]'), "stale sign-in");
    boundary();
    document.querySelector('a[href="#/analysis"]').click();
    await wait("return to local analysis", () => !el("page-analysis").hidden);
    checkDraft();
    return {...result, remoteSignedOut:true};
  }
  if (phase === "delegate-review") {
    el("lang").value = "en";
    el("lang").dispatchEvent(new Event("change", {bubbles:true}));
    input("csv", 'group,value\n"南,区",9\n北,-2\n北,6\n');
    await click("save");
    await click("build");
    capsule = field("capsule").value;
    check(capsule && !field("target").value && field("delegate").hidden, "unexpected default destination");
    document.querySelector('a[href="#/capsules"]').click();
    const picker = el("run-capsule"), locations = el("run-target");
    await wait("frozen capsule", () => !el("page-capsules").hidden &&
      Array.from(picker.options).some(o => o.value === capsule));
    check(!locations.value && !locations.querySelector("option[value=lab]"), "implicit destination");
    picker.value = capsule;
    picker.dispatchEvent(new Event("change", {bubbles:true}));
    await wait("eligible worker", () => locations.querySelector("option[value=lab]")?.text.includes("worker"));
    locations.value = "lab";
    locations.dispatchEvent(new Event("change", {bubbles:true}));
    el("run-capsule-start").click();
    await wait("review on this root", () => !el("page-analysis").hidden &&
      field("transfer").open && field("target").value === "lab" && !field("delegate").hidden);
    check([capsule, executor, "worker", "Free", "0/1", "0/3", "All raw inputs"].every(
      text => field("scope").textContent.includes(text)), "review identity or quota");
  }
  if (phase === "delegate-review" || phase === "delegate-send") {
    const send = phase === "delegate-send";
    check(field("delegate").getClientRects().length && field("capsule").value === capsule, "no reviewed plan");
    const original = window.confirm;
    let prompts = 0, identified = false;
    try {
      window.confirm = text => {
        prompts++;
        identified = [capsule, executor, "https://", "worker"].every(part => text.includes(part));
        return send && identified;
      };
      await click("delegate");
    } finally {
      window.confirm = original;
    }
    check(prompts === 1 && identified, "confirmation did not identify destination and capsule");
    check(!field("runs").options.length && Boolean(field("run-id").value) === send, "unexpected receipt");
    return {capsule, run:field("run-id").value, local:el("workspace-identity").textContent};
  }
  if (phase === "delegate-collect") {
    check(field("run-id").value === run && !field("collect").hidden && field("delegate").hidden, "missing receipt");
    const deadline = Date.now() + 90000;
    do {
      check(Date.now() < deadline, "collection timeout");
      await click("collect");
      if (!field("collect").hidden) await new Promise(resolve => setTimeout(resolve, 300));
    } while (!field("collect").hidden);
    check(field("remote-status").textContent.includes("Collected") &&
          el("workspace-identity").textContent === local, "collection or local identity");
  }
  if (["pickup", "history", "delegate-collect"].includes(phase)) {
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
    } else if (phase === "pickup") input("capsule", capsule);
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
    downloadResults();
    return {rows, capsule:field("capsule").value, run:field("run-id").value};
  }
  if (phase === "signout") {
    el("profile-menu-toggle").click();
    el("logout").click();
    await wait("sign out", () => !el("login-view").hidden);
    check(!field("capsule").value && !field("report").textContent && !el("whoami").textContent &&
      !["groups","chart","report"].some(kind => field("download-" + kind).hasAttribute("href")), "remote download retained after logout");
    check(!field("chart-notes")?.textContent, "retained chart notes");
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
  } else if (phase === "reload" || phase === "reopen") {
    await wait("session restored after reload", historyReady);
    check(field("result").hidden && !field("run-id").value && el("login-view").hidden, "expected clean restored editor");
    check(Array.from(field("saved").options).some(option => option.value === revision), "missing graph");
    if (portable) check(field("example").disabled, "uninstalled table library still active");
    input("group", "门店");
    input("value", "实收");
    await click("find");
    const matches = field("matches");
    if (phase === "reopen") {
      const found = matches.options[1];
      check(matches.options.length === 2 && found.value === run && found.dataset.capsule === capsule &&
            found.dataset.revision === revision && found.dataset.status === "succeeded", "wrong saved run");
      matches.selectedIndex = 1;
    } else matches.value = run;
    matches.dispatchEvent(new Event("change", {bubbles:true}));
    check(field("capsule").value === capsule && field("run-id").value === run, "wrong historical run");
    await click("lookup");
    downloadResults();
  } else if (phase === "relogin") {
    el("profile-menu-toggle").click();
    el("logout").click();
    await wait("sign out", () => !el("login-view").hidden);
    check(!el("whoami").textContent && !field("capsule").value && !field("report").textContent &&
      !field("saved").options.length && !["groups","chart","report"].some(kind => field("download-" + kind).hasAttribute("href")), "history retained after logout");
    await login();
    await wait("history after login", historyReady);
    input("capsule", capsule);
    check(Array.from(field("runs").options).some(option => option.value === run), "missing original run");
    await click("run");
  } else throw Error("unexpected phase");
  check(!field("result").hidden && el("whoami").textContent === account, "missing grouped result");
  await field("chart").decode();
  if (phase === "reopen") {
    check(field("result-revision").textContent === revision && field("result-capsule").textContent === capsule &&
          field("result-run").textContent === run, "wrong result after reopening");
  }
  return {revision:field(phase === "reopen" ? "result-revision" : "revision").textContent,
    capsule:field("capsule").value, run:field("run-id").value,
    rows:Array.from(field("rows").rows, row => Array.from(row.cells, cell => cell.textContent))};
}

try {
  if (["first-owner", "create", "empty", "pickup", "reopen", "history", "connect", "access", "recheck", "delegate-review", "precision-open"].includes(inputs.phase)) {
    while (true) {
      const ready = await send("Runtime.evaluate", {
        expression: 'document.readyState === "complete" && !!document.getElementById("login-form")'
      });
      if (ready.result.value) break;
      if (Date.now() > end) throw Error("Initial document unavailable");
      await sleep(50);
    }
  }
  if (inputs.phase === "precision" || inputs.phase === "named-csv") {
    const {root} = await send("DOM.getDocument");
    const {nodeId} = await send("DOM.querySelector", {nodeId:root.nodeId, selector:"#analysis-file"});
    await send("DOM.setFileInputFiles", {nodeId, files:[inputs.file]});
  }
  if (inputs.phase === "reload") {
    await send("Page.enable");
    const loaded = new Promise(resolve => socket.addEventListener("message", ({data}) => {
      if (JSON.parse(data).method === "Page.loadEventFired") resolve();
    }));
    await send("Page.reload", {ignoreCache:true});
    await loaded;
  }
  if (inputs.phase === "canvas-spatial") {
    const {runSpatial} = await import("./studio_spatial_live.mjs");
    console.log(JSON.stringify(await runSpatial(send, inputs)));
  } else if (inputs.phase === "canvas-peer-spatial") {
    const {runPeerSpatial} = await import("./studio_peer_canvas_spatial.mjs");
    console.log(JSON.stringify(await runPeerSpatial(send, socket, inputs)));
  } else if (["canvas-iris", "canvas-reopen", "canvas-receive", "canvas-matrix", "canvas-statistics"].includes(inputs.phase)) {
    const {runCanvas} = await import("./studio_iris_canvas.mjs");
    console.log(JSON.stringify(await runCanvas(send, inputs)));
  } else {
    const {profile, url, ...scenario} = inputs;
    const expression = "(" + exercise + ")(" + JSON.stringify(scenario) + ")";
    const response = await send("Runtime.evaluate", {expression, awaitPromise:true, returnByValue:true});
    if (response.exceptionDetails) throw Error(response.exceptionDetails.exception?.description || "Studio check failed");
    console.log(JSON.stringify(response.result.value));
  }
} finally {
  socket.close();
}
