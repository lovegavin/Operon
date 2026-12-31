// One private Studio tab. All checkpoints come from the real rendered document.
import {existsSync, mkdirSync, readFileSync, writeFileSync} from "node:fs";
import {basename, join} from "node:path";
import {createHash} from "node:crypto";
import {setTimeout as delay} from "node:timers/promises";

export async function runCanvas(send, inputs) {
  const frames = [];
  const viewport = {width:1536, height:960, deviceScaleFactor:1.25, mobile:false};
  await send("Emulation.setDeviceMetricsOverride", viewport);

  async function page(fn, ...args) {
    const expression = "(" + fn + ")(..." + JSON.stringify(args) + ")";
    const result = await send("Runtime.evaluate", {expression, awaitPromise:true, returnByValue:true});
    if (result.exceptionDetails) throw Error(result.exceptionDetails.exception?.description || "Canvas failed");
    return result.result.value;
  }

  async function wait(label, fn, ...args) {
    const end = Date.now() + 30000;
    do {
      const value = await page(fn, ...args);
      if (value) return value;
      await delay(40);
    } while (Date.now() < end);
    throw Error(label + " timed out");
  }

  async function shot(name, filePath) {
    const state = await page(async filename => {
      await document.fonts.ready;
      await new Promise(done => requestAnimationFrame(() => requestAnimationFrame(done)));
      const q = s => document.querySelector(s);
      const card = q("#canvas-receipt"), dialog = q("#canvas-review-dialog");
      if (q("#page-canvas").hidden || !q("#login-view").hidden) throw Error("Left canvas");
      function visible(el) {
        if (!el?.checkVisibility()) throw Error("Invisible frame content");
        const {left, top, width, height} = el.getBoundingClientRect();
        if (!el.contains(document.elementFromPoint(left + width/2, top + height/2)))
          throw Error("Clipped frame content: " + el.tagName + "." + el.className);
      }
      let selection, output;
      if (filename) {
        const picker = dialog.open ? q("#canvas-transfer-file") : q("#canvas-inspector [data-input-file]");
        const status = picker.closest(".canvas-file-control").querySelector(".canvas-file-status");
        visible(status);
        visible(picker);
        if (!status.innerText.includes(filename) || picker.disabled ||
            (dialog.open && (picker.files[0]?.name !== filename || q("#canvas-read-file").disabled)))
          throw Error("File selection not ready");
        const bytes = dialog.open ? await picker.files[0].arrayBuffer() :
          new TextEncoder().encode(q("#canvas-inspector [data-input-text]").value);
        const digest = new Uint8Array(await crypto.subtle.digest("SHA-256", bytes));
        selection = {filename, status:status.innerText, bytes:bytes.byteLength,
          sha256:Array.from(digest, byte => byte.toString(16).padStart(2, "0")).join("")};
      }
      const host = q("#canvas-output-view");
      if (host) {
        const name = q("#canvas-review-title").innerText;
        const source = (name === "groups" ? q('#canvas-log-cards [data-source="n1.groups"]') :
          q('#canvas-output-cards [data-output="' + name + '"]')).dataset.source;
        if (!dialog.innerText.includes(source) || !dialog.innerText.includes(card.dataset.run))
          throw Error("Missing output source or run");
        visible(host.firstElementChild);
        output = {name, source};
        const image = host.querySelector("img"), table = host.querySelector("tbody");
        if (image) {
          output.alt = image.alt;
          output.legend = Array.from(host.querySelectorAll(".canvas-chart-legend li"), row => {
            visible(row);
            return row.innerText;
          });
        }
        else if (table) output.rows = Array.from(table.rows, row => Array.from(row.cells, c => c.innerText));
        else output.text = host.querySelector("pre").textContent;
      }
      const step = q("#canvas-steps details[open][data-step]");
      if (!dialog.open && step) {
        visible(step.querySelector("pre"));
        if (!step.querySelector('[data-port="groups"][data-retained="true"]') ||
            !step.querySelector('[data-port="form"][data-retained="false"]'))
          throw Error("Missing grouped log or Form retention state");
      } else if (!dialog.open) {
        for (const label of document.querySelectorAll("#canvas-output-cards .canvas-output-label")) visible(label);
      }
      for (const row of document.querySelectorAll("#canvas-comparison [data-match] summary")) visible(row);
      return {route:location.hash, revision:q("#canvas-revision").textContent,
        view:dialog.open ? dialog.dataset.view : "canvas", selection, output, expandedStep:step?.dataset.step,
        document:q("#canvas-document-state").textContent,
        run:card.dataset.run, capsule:card.dataset.capsule, state:card.dataset.state,
        progress:q("#canvas-progress")?.value, total:q("#canvas-progress")?.max,
        queue:[...document.querySelectorAll("#canvas-job-list [data-run]")].map(el => ({
          run:el.dataset.run, capsule:el.dataset.capsule, label:el.innerText,
          submitted:Date.parse(el.querySelector(".job-time")?.dateTime),
          state:el.dataset.state, selected:el.getAttribute("aria-pressed") === "true"}))};
    }, filePath && basename(filePath));
    const {data} = await send("Page.captureScreenshot", {format:"png", fromSurface:true});
    const png = Buffer.from(data, "base64");
    const file = name + ".png";
    writeFileSync(join(inputs.directory, file), png, {flag:"wx"});
    frames.push({file, ...state, bytes:png.length, sha256:createHash("sha256").update(png).digest("hex")});
  }

  async function click(selector) {
    const point = await page(s => {
      const node = document.querySelector(s);
      if (!node?.checkVisibility() || node.matches(":disabled") || node.closest("[inert]"))
        throw Error("Unavailable: " + s);
      node.scrollIntoView({block:"nearest"});
      const rect = node.getBoundingClientRect(), x = rect.x+rect.width/2, y = rect.y+rect.height/2;
      if (!node.contains(document.elementFromPoint(x, y))) throw Error("Obscured: " + s);
      return {x,y};
    }, selector);
    for (const type of ["mousePressed", "mouseReleased"])
      await send("Input.dispatchMouseEvent", {type, ...point, button:"left", clickCount:1});
  }

  const edit = (selector, value) => page((s, text) => {
    const el = document.querySelector(s);
    if (!el?.checkVisibility() || el.matches(":disabled") || el.closest("[inert]")) throw Error("Missing " + s);
    el.value = text;
    if (el.value !== text) throw Error("Invalid " + s);
    el.dispatchEvent(new Event(el.matches("select") ? "change" : "input", {bubbles:true}));
  }, selector, value);

  async function pick(selector, file) {
    await page(s => {
      const field = document.querySelector(s);
      if (field?.type !== "file" || field.matches(":disabled") || field.closest("[inert]"))
        throw Error("Unavailable file picker: " + s);
      field.scrollIntoView({block:"nearest"});
      const {x,y,width,height} = field.getBoundingClientRect();
      if (document.elementFromPoint(x+width/2, y+height/2) !== field)
        throw Error("Obscured file picker: " + s);
    }, selector);
    const {root} = await send("DOM.getDocument");
    const {nodeId} = await send("DOM.querySelector", {nodeId:root.nodeId, selector});
    await send("DOM.setFileInputFiles", {nodeId, files:[file]});
  }

  async function chooseFile(file = inputs.file, count = 150) {
    await pick("#canvas-inspector [data-input-file]", file);
    await wait("Iris input", n => document.querySelector("[data-input-text]")?.value.split("\n").length === n+2, count);
  }

  const downloads = join(inputs.profile, "..", "Downloads");
  async function download(item, snapshot, withPlan = true) {
    await click("#canvas-export");
    await wait("both files", () => document.querySelectorAll("#canvas-downloads a[download]").length === 2);
    if (snapshot) await shot(snapshot);
    for (const id of withPlan ? [item.capsule, item.run] : [item.run]) {
      const name = id + (id === item.capsule ? ".opcapsule" : ".json");
      const path = join(downloads, name);
      if (existsSync(path)) throw Error("Download already exists");
      await click('#canvas-downloads a[download="' + name + '"]');
      const end = Date.now() + 15000;
      while (!existsSync(path)) {
        if (Date.now() > end) throw Error("No browser download for " + id.slice(0, 12));
        await delay(50);
      }
    }
    await click("#canvas-close-review");
  }

  async function compare(item, reference, selection, snapshot) {
    await click("#canvas-compare-record");
    await pick("#canvas-transfer-file", reference);
    await shot(selection, reference);
    await click("#canvas-read-file");
    const labels = await wait("matched all steps and graph outputs", (id, original) => {
      const pane = document.querySelector('#canvas-comparison[data-match="true"]');
      if (!pane || ![id, original].every(run => pane.parentElement.innerText.includes(run))) return;
      const rows = [...pane.querySelectorAll("details[data-match]")];
      return rows.length === 5 && rows.every(row => row.dataset.match === "true") &&
        rows.map(row => row.querySelector("summary").innerText);
    }, item.run, basename(reference, ".json"));
    await shot(snapshot);
    for (let i=1; i<=labels.length; i++) {
      const selector = "#canvas-comparison details:nth-of-type(" + i + ") summary";
      await click(selector);
      await wait("comparison digests", s => document.querySelector(s).parentElement.querySelector("pre").checkVisibility(), selector);
      await click(selector);
    }
    const digests = await page(() => Array.from(document.querySelectorAll("#canvas-comparison details pre"),
      el => el.textContent.match(/[0-9a-f]{64}/g)));
    await click("#canvas-close-review");
    return {match:labels, digests};
  }

  await wait("Studio", () => document.readyState === "complete" &&
    document.querySelector("#login-account")?.checkVisibility());
  await edit("#login-lang", "zh");
  await edit("#login-account", "alice");
  await edit("#login-password", inputs.password);
  await click("#login-form button");
  if (["canvas-matrix", "canvas-statistics"].includes(inputs.phase)) {
    const statistics = inputs.phase === "canvas-statistics";
    const nodes = statistics ? (inputs.nodes ?? 10) : 8;
    const references = statistics ? (inputs.references ?? ["statsmodels.stats.multitest.multipletests"]) : ["scipy.io.mmread"];
    await wait("empty canvas", () => document.querySelector("#canvas-open")?.checkVisibility() &&
      document.querySelector("#canvas-palette [data-operator]") && !document.querySelector(".workflow-node"));
    await click("#canvas-open");
    const load = '[data-canvas-graph-load="' + inputs.revision + '"]';
    await wait("saved revision", s => document.querySelector(s)?.checkVisibility(), load);
    await click(load);
    await wait("unbound inputs", (rev, count) => document.querySelector("#canvas-revision").textContent === rev &&
      !document.querySelector("#page-canvas").inert && document.querySelector("#canvas-build").disabled &&
      document.querySelectorAll(".workflow-node").length === count, inputs.revision, nodes);
    await click("#canvas-zoom-fit");
    for (const [key, file] of Object.entries(inputs.files)) {
      await click('.workflow-node[data-node="input.' + key + '"]');
      await wait("unbound " + key, name => document.querySelector("[data-input-name]")?.value === name &&
        !document.querySelector("[data-input-file]").files.length &&
        document.querySelector("[data-input-text]").value === "", basename(file));
      await pick("#canvas-inspector [data-input-file]", file);
      await wait("selected " + key, name => document.querySelector("[data-input-text]")?.value &&
        document.querySelector("#canvas-inspector .canvas-file-status")?.textContent.includes(name), basename(file));
      await shot(key, file);
    }
    await wait("ready to build", () => document.querySelector("#canvas-build").matches(":enabled"));
    await click("#canvas-build");
    const observed = await wait("scientific evidence in preview", refs => document.querySelector("#canvas-review-dialog")?.open &&
      refs.every(ref => document.querySelector("#canvas-review-dialog").textContent.includes(ref)) &&
      document.querySelector("#canvas-target")?.value === "local" &&
      document.querySelector("#canvas-confirm-submit")?.matches(":enabled") &&
      {nodes: document.querySelectorAll(".workflow-node").length, references: refs}, references);
    if (await page(() => document.querySelector("#canvas-retain-forms").checked))
      throw Error("Audit must be off by default");
    await click("#canvas-retain-forms");
    await shot("preview");
    await click("#canvas-confirm-submit");
    const item = await wait("four-file receipt", () => {
      const card = document.querySelector("#canvas-receipt");
      if (card.dataset.state === "failed") throw Error("Four-file analysis failed");
      if (card.dataset.state !== "succeeded") return;
      const cards = [...card.querySelectorAll("#canvas-output-cards button")];
      if (cards.length !== 4) return;
      return {run:card.dataset.run, capsule:card.dataset.capsule,
        outputs:Object.fromEntries(cards.map(o => [o.dataset.output, o.dataset.source]))};
    });
    await send("Browser.setDownloadBehavior", {behavior:"allow", downloadPath:downloads});
    item.downloads = {};
    for (const [key, filename] of Object.entries(inputs.results)) {
      const selector = '#canvas-output-cards [data-output="' + key + '"]';
      await click(selector);
      const link = '#canvas-downloads a[download="' + filename + '"]';
      const digest = await wait("download " + key, sel => document.querySelector(sel)?.href &&
        document.querySelector("#canvas-file-digest")?.innerText.match(/[a-f0-9]{64}/)?.[0], link);
      await shot("output-" + key);
      // All four CSV writers offer result.csv. Select a separate destination for each.
      const target = statistics ? join(downloads, key) : downloads;
      if (statistics) {
        mkdirSync(target);
        await send("Browser.setDownloadBehavior", {behavior:"allow", downloadPath:target});
      }
      const path = join(target, filename);
      if (existsSync(path)) throw Error("Download already exists");
      await click(link);
      const deadline = Date.now() + 15000;
      while (!existsSync(path)) {
        if (Date.now() > deadline) throw Error("Missing result " + key);
        await delay(40);
      }
      if (createHash("sha256").update(readFileSync(path)).digest("hex") !== digest)
        throw Error("Writer bytes differ from the displayed digest");
      item.downloads[key] = digest;
      await click("#canvas-close-review");
    }
    if (statistics) await send("Browser.setDownloadBehavior", {behavior:"allow", downloadPath:downloads});
    await download(item);
    return {...item, ...(statistics ? observed : {}), frames, viewport};
  }
  if (inputs.phase === "canvas-receive") {
    await wait("independent workspace", () => !document.querySelector("#page-canvas").hidden &&
      document.querySelector("#canvas-open-capsule")?.checkVisibility() &&
      !document.querySelector("#canvas-job-list [data-run]") && !document.querySelector(".workflow-node"));
    await click("#canvas-open-capsule");
    await pick("#canvas-transfer-file", inputs.plan);
    await wait("empty capsule list", () => document.querySelector("#canvas-available-plans")?.innerText.includes("暂无"));
    await shot("25-select-plan", inputs.plan);
    await click("#canvas-read-file");
    await wait("incoming frozen plan", id => document.querySelector("#canvas-import-plan")?.matches(":enabled") &&
      document.querySelector("#canvas-review-dialog").innerText.includes(id), inputs.capsule);
    await shot("26-receive");
    await click("#canvas-import-plan");
    await wait("explicit confirmation", () => document.querySelector("#canvas-target")?.value === "local" &&
      document.querySelector("#canvas-confirm-submit")?.matches(":enabled"));
    await shot("27-imported");
    await click("#canvas-confirm-submit");
    const received = await wait("independent run", completed, "");
    await shot("28-independent");
    const comparison = await compare(received, inputs.reference, "29-select-reference", "30-verified");
    return {frames, viewport, received, ...comparison};
  }
  const table = name => '[data-library="tables"][data-version="' + inputs.tableVersion + '"][data-operator="' + name + '"]';
  await wait("default workspace", s => document.querySelector(s)?.checkVisibility(), "#canvas-palette " + table("table.group"));
  if (inputs.phase === "canvas-reopen") {
    await click("#canvas-open");
    const load = '[data-canvas-graph-load="' + inputs.revision + '"]';
    await wait("saved graph", s => document.querySelector(s)?.checkVisibility(), load);
    await click(load);
    await wait("loaded graph", rev => document.querySelector("#canvas-revision").textContent === rev &&
      !document.querySelector("#page-canvas").inert, inputs.revision);
    await click('.workflow-node[data-node="input.source1"]');
    const empty = await page(() => document.querySelector("[data-input-text]").value === "" &&
      document.querySelector("[data-input-name]").value === "iris.csv" &&
      document.querySelector("#canvas-build").disabled && document.querySelector("#canvas-submit").disabled);
    if (!empty) throw Error("Unexpected raw data or action after reopening");
    await click("#canvas-check");
    await wait("missing file", () => document.querySelector("#canvas-confirm-build")?.disabled &&
      document.querySelector("#canvas-review-dialog").innerText.includes("source1"));
    await shot("15-reopen");
    await click("#canvas-close-review");
    await chooseFile();
    await wait("packaging enabled", () => !document.querySelector("#canvas-build").disabled);
    await shot("16-reselected", inputs.file);
    await chooseFile(inputs.replacement, 75);
    await shot("17-replacement", inputs.replacement);
    await click("#canvas-build");
    await wait("new input, same revision", rev => document.querySelector("#canvas-confirm-submit")?.matches(":enabled") &&
      document.querySelector("#canvas-review-dialog").innerText.includes(rev), inputs.revision);
    await shot("18-new-input");
    await click("#canvas-confirm-submit");
    const changed = await wait("results for new data", completed, "");
    await click("#canvas-zoom-fit");
    await shot("19-new-results");
    await click("#canvas-close-job");
    await wait("three visible admission times", () => {
      const times = Array.from(document.querySelectorAll("#canvas-job-list .job-time"));
      return times.length === 3 && times.every(el => el.checkVisibility() &&
        Number.isFinite(Date.parse(el.dateTime)) && el.innerText.trim() && el.innerText.trim() !== "—");
    });
    await shot("20-queue");
    await click('#canvas-job-list [data-run="' + inputs.original + '"]');
    const old = await wait("original task details", completed, changed.run);
    await shot("21-original");
    await send("Browser.setDownloadBehavior", {behavior:"allow", downloadPath:downloads});
    await download(old, "22-export");
    await click('#canvas-job-list [data-run="' + inputs.replay + '"]');
    const repeated = await wait("replay details", completed, old.run);
    const comparison = await compare(repeated, join(downloads, old.run + ".json"), "23-reference", "24-compare");
    await download(repeated, null, false);
    await click('#canvas-job-list [data-run="' + changed.run + '"]');
    const subset = await wait("subset details", completed, repeated.run);
    await download(subset);
    return {frames, empty, viewport, changed, old, ...comparison};
  }

  await shot("01-workspace");
  await click("#canvas-details");
  await edit("#canvas-graph-id", "iris_petal");
  await click("#canvas-details");
  await edit("#canvas-name", "鸢尾花 · 花瓣长度");
  await click("[data-add-input]");
  await edit("[data-input-name]", "iris.csv");
  await chooseFile();
  await shot("02-input", inputs.file);
  await click(table("table.group"));
  await edit('[data-connection="csv"]', "input.source1");
  await edit('[data-param="group"]', "species");
  await edit('[data-param="value"]', "petal_length");
  if (await page(() => !!document.querySelector('[data-final="groups"]')))
    throw Error("A log port cannot be named as a result file");
  for (const [operator, port, name] of [["chart.bar", "svg", "plot"], ["report.summary", "report", "report"]]) {
    await click(table(operator));
    await edit('[data-connection="groups"]', "n1.form");
    await edit('[data-final="' + port + '"]', name);
  }
  await click(".canvas-edit-menu > summary");
  await click("#canvas-autolayout");
  if (await page(() => document.querySelector(".canvas-edit-menu").open))
    await click(".canvas-edit-menu > summary");
  await click('.workflow-node[data-node="n1"]');
  await page(version => {
    const subtitle = document.querySelector('.workflow-node[data-node="n1"] .node-copy p');
    if (!subtitle?.checkVisibility() || subtitle.title !== subtitle.innerText ||
        subtitle.scrollWidth > subtitle.clientWidth || !subtitle.title.includes("tables@" + version))
      throw Error("Missing or clipped operator subtitle");
  }, inputs.tableVersion);
  await shot("03-graph");
  await click("#canvas-save");
  const revision = await wait("saved revision", () => !document.querySelector("#page-canvas").inert &&
    document.querySelector("#canvas-revision").textContent);
  await shot("04-saved");
  await click("#canvas-check");
  await wait("checked", () => document.querySelector("#canvas-confirm-build")?.matches(":enabled"));
  await shot("05-checked");
  await click("#canvas-confirm-build");
  const preview = () => document.querySelector("#canvas-review-dialog").open &&
    document.querySelector("#canvas-target")?.value === "local" &&
    document.querySelector("#canvas-confirm-submit")?.matches(":enabled");
  await wait("verified preview", preview);
  await shot("06-preview");
  await click(".canvas-review-content > details:nth-of-type(3) > summary");
  await shot("07-operators");
  await click(".canvas-review-content > details:nth-of-type(3) > summary");
  await click("#canvas-confirm-submit");
  const receipt = () => document.querySelector("#canvas-receipt")?.dataset.run;
  await wait("first receipt", receipt);
  await shot("08-receipt");
  function completed(previous) {
    const card = document.querySelector("#canvas-receipt");
    if (card.querySelector(".error-text")) throw Error(card.querySelector(".error-text").textContent);
    if (card.dataset.state !== "succeeded" || card.dataset.run === previous) return;
    const image = card.querySelector(".canvas-result-chart");
    if (!image?.complete || image.naturalWidth !== 850 || !image.checkVisibility()) return;
    if (card.querySelector(".canvas-run-head").innerText.includes("report.summary"))
      throw Error("Completed receipt retained a running operator");
    return {run:card.dataset.run, capsule:card.dataset.capsule,
      receipt:JSON.parse(card.querySelector("details pre").textContent),
      outputs:document.querySelector("#canvas-outputs").textContent,
      cards:Array.from(card.querySelectorAll("#canvas-output-cards button"), el => ({
        name:el.dataset.output, source:el.dataset.source, label:el.querySelector(".canvas-output-label").innerText
      })),
      steps:Array.from(card.querySelectorAll("[data-step]"), el => ({
        id:el.dataset.step, outputs:JSON.parse(el.querySelector("pre").textContent)
      }))};
  }
  const first = await wait("results", completed, "");
  await click("#canvas-zoom-fit");
  await shot("09-results");
  for (const [name, frame] of [["groups", "10-groups"], ["plot", "11-plot"], ["report", "12-report"]]) {
    await click(name === "groups" ? '#canvas-log-cards [data-source="n1.groups"]' :
      '#canvas-output-cards [data-output="' + name + '"]');
    await wait("expanded " + name, key => {
      const host = document.querySelector("#canvas-output-view");
      if (!host || document.querySelector("#canvas-review-title").innerText !== key) return;
      const image = host.querySelector(".canvas-result-chart");
      if (key === "plot" && !(image?.complete && image.naturalWidth === 850)) return;
      const original = JSON.parse(document.querySelector(key === "groups" ?
        '#canvas-steps [data-step="n1"] pre' : "#canvas-outputs").textContent)[key];
      const content = host.querySelector("pre").textContent;
      return key === "groups" ? JSON.stringify(JSON.parse(content)) === JSON.stringify(original) : content === original;
    }, name);
    await shot(frame);
    await click("#canvas-close-review");
  }
  await click("#canvas-steps details[data-step=n1] summary");
  await page(() => document.querySelector("#canvas-steps details[data-step=n1] pre").scrollIntoView({block:"nearest"}));
  await shot("13-steps");
  await click("#canvas-rerun");
  await wait("recompute preview", preview);
  await click("#canvas-confirm-submit");
  const replay = await wait("recomputed", completed, first.run);
  await shot("14-recomputed");
  return {revision, first, replay, frames, viewport};
}
