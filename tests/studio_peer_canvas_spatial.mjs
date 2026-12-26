// The browser chooses the peer and submits both jobs. CDP records traffic, never changes it.
import {createHash} from "node:crypto";
import {existsSync, readFileSync, writeFileSync} from "node:fs";
import {join} from "node:path";
import {setTimeout as delay} from "node:timers/promises";

export async function runPeerSpatial(send, socket, inputs) {
  const {capsule, revision, peer, directory, steps, files} = inputs;
  const frames = [], trace = [];
  await send("Emulation.setDeviceMetricsOverride", {width:1536, height:960, deviceScaleFactor:1.25, mobile:false});
  async function page(fn, ...args) {
    const expression = "(" + fn + ")(..." + JSON.stringify(args) + ")";
    const reply = await send("Runtime.evaluate", {expression, awaitPromise:true, returnByValue:true});
    if (reply.exceptionDetails) throw Error(reply.exceptionDetails.exception?.description || "Studio page error");
    return reply.result.value;
  }
  async function wait(label, fn, ...args) {
    const deadline = Date.now() + 45000;
    do {
      const result = await page(fn, ...args);
      if (result) return result;
      await delay(65);
    } while (Date.now() < deadline);
    const reason = await page(() => ["#login-error","#canvas-review-note","#canvas-receipt .error-text"]
      .map(s => document.querySelector(s)).find(e => e?.checkVisibility() && e.innerText)?.innerText);
    throw Error(label + " timed out: " + (reason || ""));
  }
  const point = selector => page(s => {
    const el = document.querySelector(s);
    if (!el?.checkVisibility() || el.matches(":disabled") || el.closest("[inert]")) throw Error("Unavailable " + s);
    el.scrollIntoView({block:el.closest(".canvas-review-content") ? "center" : "nearest"});
    const box = el.getBoundingClientRect(), x = box.x + box.width/2, y = box.y + box.height/2;
    if (!el.contains(document.elementFromPoint(x,y))) throw Error("Obscured " + s);
    return {x,y};
  }, selector);
  async function click(selector) {
    const xy = await point(selector);
    for (const type of ["mousePressed","mouseReleased"])
      await send("Input.dispatchMouseEvent", {type, ...xy, button:"left", clickCount:1});
  }
  async function edit(selector, value) {
    await point(selector);
    await page((s, value) => {
      const el = document.querySelector(s);
      el.value = value;
      if (el.value !== value) throw Error("Missing choice " + s);
      el.dispatchEvent(new Event(el.matches("select") ? "change" : "input", {bubbles:true}));
    }, selector, value);
  }
  async function pick(file) {
    const selector = "#canvas-transfer-file";
    await point(selector);
    const {root} = await send("DOM.getDocument");
    const {nodeId} = await send("DOM.querySelector", {nodeId:root.nodeId, selector});
    await send("DOM.setFileInputFiles", {nodeId, files:[file]});
    await wait("selected file", () => document.querySelector("#canvas-read-file")?.matches(":enabled"));
    await click("#canvas-read-file");
  }

  async function shot(label, live=false) {
    const state = await page(async live => {
      await document.fonts.ready;
      if (!live) await new Promise(done => requestAnimationFrame(() => requestAnimationFrame(done)));
      const q = s => document.querySelector(s);
      if (!window.isSecureContext || !q("#page-canvas").checkVisibility() || q("#whoami").innerText !== "alice" ||
          document.documentElement.lang !== "zh-CN") throw Error("Unexpected Studio canvas");
      const dlg = q("#canvas-review-dialog"), card = q("#canvas-receipt");
      return {view:dlg.open ? dlg.dataset.view : "canvas", run:card.dataset.run, capsule:card.dataset.capsule,
        receipt:live ? JSON.parse(card.querySelector("details pre").textContent) : undefined,
        state:card.dataset.state, progress:q("#canvas-progress")?.value, total:q("#canvas-progress")?.max,
        operator:q(".canvas-run-head > span:last-of-type")?.innerText,
        target:q("#canvas-target")?.value, summary:q("#canvas-target-summary")?.innerText,
        step:q("#canvas-steps [open]")?.dataset.step,
        jobs:Array.from(document.querySelectorAll("#canvas-job-list [data-run]"), row => ({
          run:row.dataset.run, capsule:row.dataset.capsule, state:row.dataset.state, label:row.innerText,
          submitted:Date.parse(row.querySelector("time.job-time")?.dateTime),
          display:row.querySelector("time.job-time")?.textContent,
          visible:row.querySelector("time.job-time")?.checkVisibility(),
          selected:row.getAttribute("aria-pressed") === "true"
        }))};
    }, live);
    const {data} = await send("Page.captureScreenshot", {format:"png", fromSurface:true, optimizeForSpeed:live});
    const bytes = Buffer.from(data, "base64"), file = label + ".png";
    writeFileSync(join(directory, file), bytes, {flag:"wx"});
    frames.push({file, ...state, captured:new Date().toISOString(), bytes:bytes.length,
      sha256:createHash("sha256").update(bytes).digest("hex")});
    return state;
  }

  if (inputs.plan) {
    await wait("login", () => document.readyState === "complete" && document.querySelector("#login-account")?.checkVisibility());
    await edit("#login-lang","zh");
    await edit("#login-account","alice");
    await edit("#login-password", inputs.password);
    await click("#login-form button");
  }
  await wait("independent workspace", () => document.querySelector("#canvas-open-capsule")?.checkVisibility() &&
    !document.querySelector("#canvas-job-list [data-run]") && !document.querySelector(".workflow-node"));

  socket.addEventListener("message", ({data}) => {
    const {method, params} = JSON.parse(data);
    if (method !== "Network.requestWillBeSent" || params.request.method !== "POST") return;
    const url = new URL(params.request.url);
    if (url.origin + "/" !== inputs.url || !["/api/execute","/api/tasks"].includes(url.pathname)) return;
    const row = {path:url.pathname, command:null, timestamp:params.timestamp};
    trace.push(row);
    // A missing or truncated POST fails the test. Persist only the verb and public routing fields.
    try {
      const {command, args} = JSON.parse(params.request.postData);
      if (!/^[a-z][a-z0-9_.-]+$/.test(command)) return;
      if (["analysis.review","analysis.delegate","analysis.collect"].includes(command)) {
        const {target, expected_root_id, expected_account, capsule, run, retain_forms} = args;
        Object.assign(row, {target, expected_root_id, expected_account, capsule, run, retain_forms});
      }
      row.command = command;
    } catch { /* Leave the unidentified row for the verifier. */ }
  });
  await send("Network.enable", {maxPostDataSize:40 * 1024 * 1024});

  async function review(attempt) {
    if (attempt === 0) {
      await wait("execution choices", () => {
        const select = document.querySelector("#canvas-target");
        return select?.value === "local" && Array.from(select.options, o => o.value).join() === "local,lab" &&
          document.querySelector("#canvas-confirm-submit")?.matches(":enabled");
      });
      if (inputs.plan) await shot("02-imported");
    } else {
      await wait("default peer preview", () => document.querySelector("#canvas-target")?.value === "lab" &&
        document.querySelector("#canvas-confirm-submit")?.matches(":enabled"));
    }
    const audit = "#canvas-retain-forms";
    if (!await page(s => document.querySelector(s)?.matches(":enabled:not(:checked)"), audit))
      throw Error("A new remote run must start with audit disabled");
    await click(audit);
    if (!attempt) await edit("#canvas-target", "lab");
    await wait("verified peer", (cap, revision, root, previous, steps) => {
      const q = s => document.querySelector(s);
      const dialog = q("#canvas-review-dialog"), button = q("#canvas-confirm-submit");
      if (!dialog.open || dialog.dataset.view !== "preview" || !button?.matches(":enabled")) return;
      if (q("#canvas-target").value !== "lab" || !dialog.innerText.includes(cap) || !dialog.innerText.includes(revision))
        throw Error("Wrong capsule or execution root");
      if (!q("#canvas-retain-forms").checked) throw Error("Audit not enabled");
      const text = q("#canvas-target-summary").innerText;
      if (![root, "alice", "https://127.0.0.1:", "已获计算授权", "未发送计划", "运行 " + previous + "/2",
            (steps*previous) + "/" + (2*steps)].every(value => text.includes(value))) throw Error("Wrong remote quota: " + text);
      if (document.querySelectorAll("#canvas-job-list [data-run]").length !== previous)
        throw Error("Review created a queue item");
      q("#canvas-target-summary").scrollIntoView({block:"nearest"});
      return true;
    }, capsule, revision, peer, attempt, steps);
  }

  await click("#canvas-open-capsule");
  if (inputs.plan) {
    await pick(inputs.plan);
    await wait("incoming capsule", id => document.querySelector("#canvas-import-plan")?.matches(":enabled") &&
      document.querySelector("#canvas-review-dialog").innerText.includes(id), capsule);
    await shot("01-import-review");
    await click("#canvas-import-plan");
    await review(0);
    await shot("03-peer-review");
    await click("#canvas-close-review");
    return {frames, trace};
  }

  const saved = '#canvas-available-plans [data-frozen="' + capsule + '"]';
  await wait("saved capsule", s => document.querySelector(s)?.checkVisibility(), saved);
  await shot("04-saved-capsule");
  await click(saved);
  await review(0);

  async function completed(previous, files) {
    const card = document.querySelector("#canvas-receipt");
    if (!card.dataset.run || card.dataset.run === previous || card.dataset.state !== "succeeded") return;
    const cards = Array.from(card.querySelectorAll("#canvas-output-cards [data-output]"),
      el => [el.dataset.output, el.dataset.source]);
    const log = card.querySelector("#canvas-log-json");
    if (!log || cards.length !== files) return;
    const record = JSON.parse(log.textContent);
    if (!record.retain_forms || record.run_id !== card.dataset.run ||
        !card.querySelector('#canvas-log-cards [data-source="evaluate.comparison"]'))
      throw Error("Missing audit output");
    if (Boolean(card.querySelector("#canvas-outputs")) !== Boolean(files))
      throw Error("Unexpected file panel");
    const raw = card.querySelector("#canvas-outputs")?.textContent ?? JSON.stringify(record.result);
    const sha = new Uint8Array(await crypto.subtle.digest("SHA-256", new TextEncoder().encode(raw)));
    return {run:card.dataset.run, capsule:card.dataset.capsule, cards:Object.fromEntries(cards),
      receipt:JSON.parse(card.querySelector("details pre").textContent),
      steps:Array.from(card.querySelectorAll("#canvas-steps [data-step]"), item => item.dataset.step),
      result_sha256:Array.from(sha, b => b.toString(16).padStart(2,"0")).join("")};
  }

  async function submit(previous = "") {
    // Watch the real receipt before submitting. Timestamp restoration and PNG
    // encoding can both run while the canvas is already showing a new step.
    await page((old, cap, root, steps) => {
      const card = document.querySelector("#canvas-receipt");
      const sample = window.peerReceiptProbe = {events:[]};
      const start = performance.now();
      const observer = new MutationObserver(() => {
        const id = card.dataset.run;
        if (!id || id === old || sample.error) return;
        const state = card.dataset.state, bar = card.querySelector("progress");
        const fail = reason => { sample.error = reason; observer.disconnect(); };
        if ((sample.id && id !== sample.id) || card.dataset.capsule !== cap || bar?.max !== steps)
          return fail("Receipt or graph changed");
        sample.id = id;
        const error = card.querySelector(".error-text");
        if (error) return fail(error.innerText);
        if (!["queued","started","verifying","succeeded"].includes(state)) return fail("Unexpected " + state);
        if (state !== "succeeded" && card.querySelector("#canvas-outputs")) return fail("Results before success");
        const receipt = JSON.parse(card.querySelector("details pre").textContent);
        if (!receipt.retain_forms || receipt.target.root_id !== root || receipt.target.name !== "lab" || receipt.target.account !== "alice")
          return fail("Unexpected target");
        const p = receipt.progress;
        if (p?.current && (bar.value !== p.completed ||
            !card.querySelector(".canvas-run-head").innerText.includes(p.operator.operator_id)))
          return fail("Wrong current operator");
        const last = sample.events.at(-1);
        if (last?.state !== state || last.completed !== bar.value || last.current !== p?.current)
          sample.events.push({ms:Math.round(performance.now()-start), state, completed:bar.value, current:p?.current});
        if (state === "succeeded") observer.disconnect();
      });
      observer.observe(card, {childList:true});
      sample.stop = () => observer.disconnect();
    }, previous, capsule, peer, steps);
    await click("#canvas-confirm-submit");
    const run = await wait("new remote receipt", old => {
      const current = document.querySelector("#canvas-receipt").dataset.run;
      return current && current !== old && current;
    }, previous);
    await wait("time without manual refresh", id => {
      const el = document.querySelector('#canvas-job-list [data-run="' + id + '"] time.job-time');
      return el && Date.parse(el.dateTime) > 0 && el.textContent === new Date(el.dateTime).toLocaleString("zh-CN");
    }, run);
    if (!previous) await shot("05-receipt", true);
    await wait("remote progress", replay => {
      const probe = window.peerReceiptProbe;
      if (probe.error) throw Error(probe.error);
      const current = probe.events.at(-1);
      if (current?.state === "succeeded") {
        const stages = probe.events.map(e => e.ms + ":" + e.completed).join(",");
        throw Error("No observed intermediate progress " + (replay ? "replay " : "first ") + stages);
      }
      return current?.state === "started" && current.current && current.completed > 0;
    }, Boolean(previous));
    const snapshot = await shot(previous ? "11-replay-progress" : "06-progress", true);
    const poll = snapshot.receipt;
    const events = await page(() => {
      const probe = window.peerReceiptProbe;
      probe.stop();
      delete window.peerReceiptProbe;
      if (probe.error) throw Error(probe.error);
      return probe.events;
    });
    const done = await wait("completed output cards", completed, previous, files);
    if (done.run !== run) throw Error("Wrong completed task");
    await shot(previous ? "12-recomputed" : "07-results");
    return {...done, poll, events};
  }

  const first = await submit();
  for (const key of first.steps) {
    const step = '#canvas-steps details[data-step="' + key + '"]';
    await click(step + " summary");
    const digest = await page(async selector => {
      const pre = document.querySelector(selector + " pre");
      pre.scrollIntoView({block:"nearest"});
      if (!pre.checkVisibility()) throw Error("Step output not visible");
      const data = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(pre.textContent));
      return Array.from(new Uint8Array(data), b => b.toString(16).padStart(2,"0")).join("");
    }, step);
    (first.displayed ||= {})[key] = digest;
    if (key === "matrix") await shot("08-step");
    await click(step + " summary");
  }
  await click('#canvas-log-cards [data-source="evaluate.comparison"]');
  await wait("spatial result", () => {
    const plots = [...document.querySelectorAll("#canvas-output-view .spatial-view canvas")];
    return plots.length === 3 && plots.every(p => p.checkVisibility() && p.dataset.spots === "3639");
  });
  await shot("09-comparison");
  await click("#canvas-close-review");

  const downloads = join(inputs.profile, "..", "Downloads");
  await send("Browser.setDownloadBehavior",{behavior:"allow",downloadPath:downloads});
  await click("#canvas-export");
  const filename = first.run + ".json", original = join(downloads,filename);
  const link = '#canvas-downloads [download="' + filename + '"]';
  await wait("download remote record", s => document.querySelector(s)?.checkVisibility(), link);
  await click(link);
  const end = Date.now() + 15000;
  while (!existsSync(original)) {
    if (Date.now() > end) throw Error("Missing first run record");
    await delay(70);
  }
  for (const step of JSON.parse(readFileSync(original,"utf8")).record.steps) {
    const hash = createHash("sha256").update(JSON.stringify(step.outputs,null,2)).digest("hex");
    if (hash !== first.displayed[step.id]) throw Error("Step record differs from rendered detail");
  }
  await click("#canvas-close-review");
  await click("#canvas-rerun");
  await review(1);
  await shot("10-recompute-review");
  const replay = await submit(first.run);
  await click("#canvas-compare-record");
  await pick(original);
  const comparison = await wait("remote comparison", (a,b,root,count) => {
    const pane = document.querySelector('#canvas-comparison[data-match="true"]');
    if (!pane || ![a,b,root].every(id => pane.parentElement.innerText.includes(id))) return;
    const rows = [...pane.querySelectorAll('details[data-match="true"]')];
    if (rows.length !== count) throw Error("Incomplete record comparison");
    return rows.map(row => ({label:row.querySelector("summary").innerText,
      hashes:row.querySelector("pre").textContent.match(/[0-9a-f]{64}/g)}));
  }, first.run, replay.run, peer, steps + files);
  await shot("13-records");
  await click("#canvas-close-review");
  await click("#canvas-close-job");
  await shot("14-queue");
  const refresh = {offset:trace.length, before:await page(() => performance.timeOrigin)};
  await send("Page.enable");
  const loaded = new Promise(resolve => socket.addEventListener("message", ({data}) => {
    if (JSON.parse(data).method === "Page.loadEventFired") resolve();
  }));
  await send("Page.reload", {ignoreCache:true});
  await loaded;
  refresh.after = await page(() => performance.timeOrigin);
  if (refresh.after <= refresh.before) throw Error("Page was not reloaded");
  refresh.restored = await wait("restored submitted times", (previous, latest) => {
    const list = Array.from(document.querySelectorAll("#canvas-job-list [data-run]"), row => {
      const time = row.querySelector("time.job-time");
      return {run:row.dataset.run,state:row.dataset.state,submitted:Date.parse(time?.dateTime),
              display:time?.textContent,visible:time?.checkVisibility()};
    });
    if (list.length !== 2) return;
    if (list[0].run !== latest || list[1].run !== previous || !list.every(j => j.state === "succeeded" &&
        j.visible && j.submitted > 0 && j.display === new Date(j.submitted).toLocaleString("zh-CN")))
      throw Error("Missing or reordered restored queue");
    return list;
  }, first.run, replay.run);
  await click('#canvas-job-list [data-run="' + replay.run + '"]');
  const recalled = await wait("restored replay", completed, first.run, files);
  if (recalled.run !== replay.run || recalled.result_sha256 !== replay.result_sha256) throw Error("Wrong restored replay");
  refresh.replay = {run:recalled.run, result_sha256:recalled.result_sha256};
  await click('#canvas-job-list [data-run="' + first.run + '"]');
  const reopened = await wait("original run details", completed, replay.run, files);
  if (reopened.run !== first.run || reopened.result_sha256 !== first.result_sha256) throw Error("Wrong queue selection");
  await shot("15-original");
  await click("#profile-menu-toggle");
  await click("#logout");
  await wait("signed out", () => document.querySelector("#login-account")?.checkVisibility());
  return {first, replay, comparison, frames, trace, refresh, signed_out:true};
}
