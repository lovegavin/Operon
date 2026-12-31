// One disposable Studio tab; never substitute a drawing or a synthetic response for the UI.
import {createHash} from "node:crypto";
import {existsSync, readFileSync, writeFileSync} from "node:fs";
import {join} from "node:path";
import {setTimeout as delay} from "node:timers/promises";

export async function runSpatial(send, inputs) {
  const start = performance.now();
  const viewport = {width:1536, height:960, deviceScaleFactor:1.25, mobile:false};
  const frames = [];
  await send("Emulation.setDeviceMetricsOverride", viewport);

  async function page(fn, ...args) {
    const expression = "(" + fn + ")(..." + JSON.stringify(args) + ")";
    const response = await send("Runtime.evaluate", {expression, awaitPromise:true, returnByValue:true});
    if (response.exceptionDetails) throw Error(response.exceptionDetails.exception?.description || "Studio script");
    return response.result.value;
  }

  async function wait(label, fn, ...args) {
    const end = Date.now() + 40000;
    do {
      const result = await page(fn, ...args);
      if (result) return result;
      await delay(60);
    } while (Date.now() < end);
    const reason = await page(() => ["#login-error", "#canvas-review-note", "#canvas-result",
      "#canvas-status", "#canvas-receipt .error-text"].map(id => document.querySelector(id))
      .find(el => el?.checkVisibility() && el.innerText)?.innerText);
    throw Error(label + " timeout: " + (reason || ""));
  }

  const point = selector => page(s => {
    const el = document.querySelector(s);
    if (!el?.checkVisibility() || el.matches(":disabled") || el.closest("[inert]"))
      throw Error("Unavailable " + s);
    el.scrollIntoView({block:"nearest", inline:"nearest"});
    const rect = el.getBoundingClientRect(), x = rect.x + rect.width/2, y = rect.y + rect.height/2;
    if (!el.contains(document.elementFromPoint(x,y))) throw Error("Obscured " + s);
    return {x,y};
  }, selector);

  async function click(selector) {
    const xy = await point(selector);
    for (const type of ["mousePressed", "mouseReleased"])
      await send("Input.dispatchMouseEvent", {type, ...xy, button:"left", clickCount:1});
  }

  async function edit(selector, value) {
    const target = "#canvas-inspector " + selector;
    const s = selector.startsWith("#") ? selector : target;
    const text = String(value);
    await point(s);
    const select = await page(s => document.querySelector(s).matches("select"), s);
    if (select && selector.startsWith("[data-param=")) {
      const moves = await page((s, value) => {
        const field = document.querySelector(s);
        const choices = [...field.options].filter(o => !o.disabled || o.selected);
        const index = choices.findIndex(o => !o.disabled && o.value === value);
        if (index < 0) throw Error("Missing " + value);
        field.focus();
        return index - choices.findIndex(o => o.selected);
      }, s, text);
      // Let Chromium deliver the native input and change events for the layout picker.
      const key = moves > 0 ? "ArrowDown" : "ArrowUp";
      for (let i = 0; i < Math.abs(moves); i++) {
        for (const type of ["keyDown", "keyUp"])
          await send("Input.dispatchKeyEvent", {type, key, code:key, windowsVirtualKeyCode:moves > 0 ? 40 : 38});
      }
      if (!await page((s, value) => {
        const field = document.querySelector(s);
        const params = JSON.parse(document.querySelector("#canvas-inspector [data-params-json]").value);
        return params[field.dataset.param] === value;
      }, s, text)) throw Error("Parameter was not committed " + s);
    } else if (select) {
      await page((s, value) => {
        const field = document.querySelector(s);
        if (![...field.options].some(o => !o.disabled && o.value === value)) throw Error("Missing " + value);
        field.value = value;
        field.dispatchEvent(new Event("change", {bubbles:true}));
      }, s, text);
    } else {
      await click(s);
      await send("Input.dispatchKeyEvent", {type:"keyDown", key:"a", code:"KeyA", modifiers:2, commands:["selectAll"]});
      await send("Input.dispatchKeyEvent", {type:"keyUp", key:"a", code:"KeyA"});
      if (text) await send("Input.insertText", {text});
      else {
        await send("Input.dispatchKeyEvent", {type:"keyDown", key:"Backspace", windowsVirtualKeyCode:8});
        await send("Input.dispatchKeyEvent", {type:"keyUp", key:"Backspace", windowsVirtualKeyCode:8});
      }
    }
    if (!await page((s, v) => document.querySelector(s)?.value === v, s, text))
      throw Error("Field did not retain " + s);
  }

  async function file(selector, path) {
    await point(selector);
    const {root} = await send("DOM.getDocument");
    const {nodeId} = await send("DOM.querySelector", {nodeId:root.nodeId, selector});
    await send("DOM.setFileInputFiles", {nodeId, files:[path]});
  }

  async function capture(name, extra={}) {
    const state = await page(async () => {
      await document.fonts.ready;
      await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)));
      const q = s => document.querySelector(s);
      if (!q("#page-canvas")?.checkVisibility() || !q("#login-view").hidden ||
          q("#whoami").textContent !== "alice") throw Error("Left the private canvas");
      const card = q("#canvas-receipt"), modal = q("#canvas-review-dialog");
      return {view:modal.open ? modal.dataset.view : "canvas", revision:q("#canvas-revision").textContent,
        nodes:[...document.querySelectorAll(".workflow-node")].map(el => el.dataset.node),
        edges:document.querySelectorAll("#canvas-edges .canvas-edge").length,
        route:location.hash, capsule:card.dataset.capsule, run:card.dataset.run, state:card.dataset.state,
        progress:q("#canvas-progress")?.value, total:q("#canvas-progress")?.max,
        operator:q(".canvas-run-head > span:last-of-type")?.innerText,
        step:q("#canvas-steps [open]")?.dataset.step,
        queue:Array.from(document.querySelectorAll("#canvas-job-list [data-run]"), row => ({
          run:row.dataset.run, capsule:row.dataset.capsule, state:row.dataset.state,
          selected:row.getAttribute("aria-pressed") === "true", label:row.innerText,
          submitted:row.querySelector("time")?.dateTime
        }))};
    });
    const {data} = await send("Page.captureScreenshot", {format:"png", fromSurface:true});
    const png = Buffer.from(data, "base64");
    const file = String(frames.length + 1).padStart(2, "0") + "-" + name + ".png";
    writeFileSync(join(inputs.directory, file), png, {flag:"wx"});
    frames.push({file, ...state, ...extra, captured:new Date().toISOString(), elapsed_ms:Math.round(performance.now()-start),
      bytes:png.length, sha256:createHash("sha256").update(png).digest("hex")});
  }

  async function compare(reference, original, replay, count) {
    await click("#canvas-compare-record");
    await file("#canvas-transfer-file", original);
    await wait("ready to compare", () => document.querySelector("#canvas-read-file")?.matches(":enabled"));
    await capture("select-record");
    await click("#canvas-read-file");
    const comparison = await wait("verified outputs", (run, reference, count) => {
      const pane = document.querySelector('#canvas-comparison[data-match="true"]');
      if (!pane || ![run, reference].every(id => pane.parentElement.innerText.includes(id))) return;
      const rows = [...pane.querySelectorAll('details[data-match="true"]')];
      if (rows.length !== count) throw Error("Incomplete comparison");
      return rows.map(row => ({label:row.querySelector("summary").innerText,
        hashes:row.querySelector("pre").textContent.match(/[0-9a-f]{64}/g)}));
    }, replay.run, reference, replay.steps.length + count);
    await capture("comparison-records");
    await click("#canvas-close-review");
    return comparison;
  }

  async function audit() {
    const selector = "#canvas-retain-forms";
    if (!await page(s => document.querySelector(s)?.matches(":enabled:not(:checked)"), selector))
      throw Error("A new run must start with audit disabled");
    await click(selector);
    await wait("audit selected", () => document.querySelector("#canvas-retain-forms").checked &&
      document.querySelector("#canvas-confirm-submit")?.matches(":enabled"));
  }

  const downloads = join(inputs.profile, "..", inputs.exchange === "run" ? "exports" : "Downloads");
  await send("Browser.setDownloadBehavior", {behavior:"allow", downloadPath:downloads});
  if (inputs.exchange === "import") {
    await click("#canvas-import-plan");
    await wait("local preview", id => document.querySelector("#canvas-target")?.value === "local" &&
      document.querySelector("#canvas-confirm-submit")?.matches(":enabled") &&
      document.querySelector("#canvas-review-dialog").innerText.includes(id), inputs.capsule);
    await click("#canvas-download-plan");
    await wait("plan only", () => document.querySelectorAll("#canvas-downloads [download]").length === 1);
    await capture("before-run");
    await saveFile(inputs.capsule + ".opcapsule");
    return {frames};
  }
  if (inputs.exchange === "run") {
    await audit();
    await click("#canvas-confirm-submit");
    const received = await wait("independent run", complete, "", 1);
    await capture("results");
    await click('#canvas-output-cards [data-output="domains_csv"]');
    await wait("CSV preview", () => document.querySelector('#canvas-downloads [download="result.csv"]')?.href &&
      document.querySelectorAll("#canvas-downloads [download]").length === 1);
    await saveFile("result.csv");
    await capture("csv");
    await click("#canvas-close-review");
    await download(received, true);
    const comparison = await compare(inputs.original, inputs.reference, received, 1);
    return {received, comparison, frames};
  }

  await wait("Studio", () => document.readyState === "complete" && document.querySelector("#login-account")?.checkVisibility());
  await page(password => {
    for (const [key,value] of [["lang","zh"],["account","alice"],["password",password]]) {
      const field = document.querySelector("#login-" + key);
      field.value = value;
      field.dispatchEvent(new Event(key === "lang" ? "change" : "input", {bubbles:true}));
    }
  }, inputs.password);
  await click("#login-form button");
  if (inputs.exchange === "inspect") {
    await wait("empty workspace", () => document.querySelector("#canvas-open-capsule")?.checkVisibility() &&
      !document.querySelector("#canvas-job-list [data-run]") && !document.querySelector(".workflow-node"));
    await click("#canvas-open-capsule");
    await file("#canvas-transfer-file", inputs.plan);
    await wait("capsule selected", () => document.querySelector("#canvas-read-file")?.matches(":enabled"));
    await capture("selection");
    await click("#canvas-read-file");
    await wait("inspected", (id, revision) => document.querySelector("#canvas-import-plan")?.matches(":enabled") &&
      [id, revision].every(text => document.querySelector("#canvas-review-dialog").innerText.includes(text)),
      inputs.capsule, inputs.revision);
    await capture("inspection");
    return {frames};
  }
  await wait("blank workspace", () => document.querySelector("#canvas-open")?.checkVisibility() &&
    document.querySelector("#canvas-palette [data-operator]") && !document.querySelector(".workflow-node"));
  const roles = await page(() => Object.fromEntries(
    [...document.querySelectorAll("#canvas-sources .catalog-choices [data-source]")]
      .map(el => [el.dataset.source, Number(el.querySelector("strong").innerText)])));
  if (inputs.writer) {
    await click('#canvas-sources [data-source="writer"]');
    await point('#canvas-palette [data-operator="operonsi-seed.to_csv"]');
  }
  const node = key => '.workflow-node[data-node="' + key + '"]';
  const draft = inputs.author;
  if (draft) {
    await capture("workspace");
    await click("#canvas-details");
    await edit("#canvas-graph-id", draft.graph_id);
    await click("#canvas-details");
    await edit("#canvas-name", draft.name);
    for (const [key, entry] of Object.entries(draft.inputs)) {
      await click("[data-add-input]");
      await edit("[data-node-id]", key);
      await edit("[data-input-name]", entry.file);
      await chooseInput(key);
    }
    for (const {id, operator, params, inputs:ports} of draft.nodes) {
      const {library_id:lib, library_version:version, operator_id:op} = operator;
      await edit("#canvas-search", op);
      await click(`#canvas-palette [data-library="${lib}"][data-version="${version}"][data-operator="${op}"]`);
      await edit("[data-node-id]", id);
      for (const [port, source] of Object.entries(ports)) await edit(`[data-connection="${port}"]`, source);
      for (const [key, value] of Object.entries(params)) await edit(`[data-param="${key}"]`, value);
      for (const [name, source] of Object.entries(draft.outputs)) {
        const [owner, port] = source.split(".");
        if (id === owner) await edit(`[data-final="${port}"]`, name);
      }
      await click(".canvas-edit-menu > summary");
      await click("#canvas-autolayout");
      if (await page(() => document.querySelector(".canvas-edit-menu").open))
        await click(".canvas-edit-menu > summary");
      await capture("author-" + id, {operator});
    }
    await edit("#canvas-search", "");
  } else {
    await click("#canvas-open");
    const load = '[data-canvas-graph-load="' + inputs.revision + '"]';
    await wait("revision", s => document.querySelector(s)?.checkVisibility(), load);
    await capture("open-revision");
    await click(load);
    await wait("saved graph", (revision, name, count) => document.querySelector("#canvas-revision").textContent === revision &&
      document.querySelector("#canvas-name").value === name && !document.querySelector("#page-canvas").inert &&
      document.querySelectorAll(".workflow-node").length === count, inputs.revision, inputs.name, inputs.writer ? 11 : 10);
  }
  await click("#canvas-zoom-fit");
  // Arrange through the same drag handles and Fit button available to a researcher.
  const origin = await point(node("input.counts"));
  const box = await page(s => {
    const rect = document.querySelector(s).getBoundingClientRect();
    return {width:rect.width, height:rect.height};
  }, node("input.counts"));
  const layout = [
    ["input.reference", 0, 2], ["labels", 1, 2], ["lattice", 1, 1], ["evaluate", 3, 2],
    ["domains", 3, 1], ["smooth", 2, 1], ["scale", 3, 0], ["depth", 2, 0], ["matrix", 1, 0]
  ];
  if (inputs.writer) layout.unshift(["write", 4, 1]);
  for (const [key,col,row] of layout) {
    const from = await point(node(key));
    const x = origin.x + col * box.width * 1.26, y = origin.y + row * box.height * 2.1;
    await send("Input.dispatchMouseEvent", {type:"mousePressed", ...from, button:"left", clickCount:1});
    await send("Input.dispatchMouseEvent", {type:"mouseMoved", x,y, button:"left", buttons:1});
    await send("Input.dispatchMouseEvent", {type:"mouseReleased", x,y, button:"left", clickCount:1});
  }
  await click("#canvas-zoom-fit");
  await click('.workflow-node[data-node="domains"]');
  await page(() => {
    for (const line of document.querySelectorAll(".workflow-node .node-copy p")) {
      if (line.scrollWidth > line.clientWidth || line.scrollHeight > line.clientHeight + 1 ||
          line.innerText !== line.title)
        throw Error("Clipped graph ID or library: " + line.title);
    }
  });
  const zoom = await page(() => document.querySelector("#canvas-zoom-label").innerText);
  await capture("graph", {zoom});

  async function chooseInput(key) {
    await wait("empty " + key, key => document.querySelector("[data-input-name]")?.value === key + ".csv" &&
      document.querySelector("[data-input-text]").value === "", key);
    await file("#canvas-inspector [data-input-file]", inputs.files[key]);
    const selection = await wait(key, async key => {
      const status = document.querySelector("#canvas-inspector .canvas-file-status");
      const value = document.querySelector("[data-input-text]").value;
      if (!status?.checkVisibility() || !status.innerText.includes(key + ".csv") || !value) return;
      const data = new TextEncoder().encode(value);
      const hash = new Uint8Array(await crypto.subtle.digest("SHA-256", data));
      return {key, bytes:data.byteLength, sha256:Array.from(hash, x => x.toString(16).padStart(2, "0")).join("")};
    }, key);
    await capture(key, {selection});
  }
  if (!draft) {
    for (const key of ["counts", "reference"]) {
      await click(node("input." + key));
      await chooseInput(key);
    }
  }
  await click('.workflow-node[data-node="evaluate"]');
  await click("#canvas-save");
  const saved = await wait("save revision", () => {
    if (!document.querySelector("#page-canvas").inert &&
        document.querySelector("#canvas-status").innerText.includes("已保存图"))
      return document.querySelector("#canvas-revision").textContent;
  });
  if (saved !== inputs.revision) throw Error("Unexpected graph revision: " + saved);
  await capture("saved", {saved});
  await click("#canvas-check");
  await wait("graph check", () => document.querySelector("#canvas-confirm-build")?.matches(":enabled"));
  await capture("checked");
  await click("#canvas-confirm-build");
  const preview = revision => {
    const dialog = document.querySelector("#canvas-review-dialog");
    if (!dialog.open || !dialog.innerText.includes(revision) ||
        document.querySelector("#canvas-target")?.value !== "local" ||
        !document.querySelector("#canvas-confirm-submit")?.matches(":enabled")) return;
    return dialog.innerText.match(/cap_[0-9a-f]{64}/)?.[0];
  };
  const capsule = await wait("local preview", preview, inputs.revision);
  await audit();
  await capture("preview", {capsule, target:"local"});
  const operators = ".canvas-review-content > details:nth-of-type(3) > summary";
  await click(operators);
  await capture("operators", {capsule});
  await click(operators);
  await click("#canvas-confirm-submit");
  await wait("submitted", () => document.querySelector("#canvas-receipt")?.dataset.run);
  await click("#canvas-zoom-fit");
  await capture("receipt");
  await wait("in-progress step", () => {
    const card = document.querySelector("#canvas-receipt");
    const state = card.dataset.state, bar = card.querySelector("#canvas-progress");
    if (!["queued","started"].includes(state)) throw Error("Missed intermediate progress: " + state);
    return state === "started" && bar.value > 0 && bar.value < bar.max &&
      card.querySelector(".canvas-run-head > span:last-of-type")?.innerText;
  });
  await capture("progress");

  async function complete(previous, count) {
    const card = document.querySelector("#canvas-receipt");
    const {run, capsule, state} = card.dataset;
    const error = card.querySelector(".error-text");
    if (error) throw Error(error.innerText);
    if (!run || run === previous || state !== "succeeded") return;
    const cards = Array.from(card.querySelectorAll("#canvas-output-cards [data-output]"),
      el => [el.dataset.output, el.dataset.source]);
    if (cards.length !== count) return;
    const log = card.querySelector("#canvas-log-json");
    if (!log) return;
    const logCharacters = log.textContent.length;
    const collapsed = !log.closest("details").open;
    if (logCharacters <= 65536 || !collapsed || !log.closest("details").querySelector("summary").getClientRects().length)
      throw Error("Full audit log must be collapsed but available on demand");
    const record = JSON.parse(log.textContent);
    if (record.run_id !== run || !record.retain_forms || card.querySelector("#canvas-run-retention").dataset.audit !== "true")
      throw Error("Expected a complete audit log for this run");
    if (Boolean(card.querySelector("#canvas-outputs")) !== Boolean(count))
      throw Error("Unexpected file result panel");
    if (!card.querySelector('#canvas-log-cards [data-source="evaluate.summary"]'))
      throw Error("Missing agreement summary in the computation log");
    const steps = [], rendered = {};
    const hash = async value => {
      const digest = new Uint8Array(await crypto.subtle.digest("SHA-256", new TextEncoder().encode(value)));
      return Array.from(digest, b => b.toString(16).padStart(2, "0")).join("");
    };
    for (const el of card.querySelectorAll("#canvas-steps details[data-step]")) {
      steps.push(el.dataset.step);
      rendered[el.dataset.step] = await hash(el.querySelector("pre").textContent);
    }
    return {run, capsule, cards:Object.fromEntries(cards), steps, rendered, logCharacters, collapsed,
      result_sha256:await hash(card.querySelector("#canvas-outputs")?.textContent ?? JSON.stringify(record.result)),
      receipt:JSON.parse(card.querySelector("details pre").textContent)};
  }

  const outputCount = inputs.writer ? 1 : 0;
  const first = await wait("initial run", complete, "", outputCount);
  await click("#canvas-zoom-fit");
  await capture("results");

  const logs = {comparison:"evaluate.comparison", domains:"domains.assignments", metrics:"evaluate.summary"};
  for (const [key, source] of Object.entries(logs)) {
    await click('#canvas-log-cards [data-source="' + source + '"]');
    await wait("open output", () => document.querySelector("#canvas-output-view")?.checkVisibility());
    const output = await page((name, source) => {
      const host = document.querySelector("#canvas-output-view");
      const view = host.querySelector(".spatial-view");
      if (!view?.checkVisibility()) throw Error("Missing spatial view: " + name);
      const nodes = [...view.querySelectorAll("canvas")];
      if (nodes.length !== ({comparison:3, domains:1, metrics:0})[name])
        throw Error("Incorrect map count: " + name);
      const plots = nodes.map(canvas => {
        const {left,top,width,height} = canvas.getBoundingClientRect();
        if (!canvas.checkVisibility() || width < 80 || height < 80 || canvas.dataset.spots !== "3639" ||
            document.elementFromPoint(left+width/2,top+height/2) !== canvas)
          throw Error("Invisible panel " + name);
        const pixels = canvas.getContext("2d").getImageData(0,0,canvas.width,canvas.height).data;
        if (new Set(new Uint32Array(pixels.buffer)).size < 2) throw Error("Blank panel " + name);
        return {width,height, spots:Number(canvas.dataset.spots), label:canvas.getAttribute("aria-label")};
      });
      const [owner, port] = source.split(".");
      const log = JSON.parse(document.querySelector("#canvas-log-json").textContent);
      const raw = log.steps.find(step => step.id === owner).outputs[port];
      if (name === "metrics") {
        const cells = [...view.querySelectorAll("tbody tr")].map(row =>
          [...row.querySelectorAll("td")].map(cell => Number(cell.innerText.replaceAll(",", ""))));
        if (JSON.stringify(cells) !== JSON.stringify(raw.contingency))
          throw Error("Incorrect rendered contingency table");
      }
      if (JSON.stringify(JSON.parse(host.querySelector("pre").textContent)) !== JSON.stringify(raw))
        throw Error("Rendered output mismatch: " + name);
      return {name, source, plots};
    }, key, source);
    await capture(key, {output});
    await click("#canvas-close-review");
  }

  const step = '#canvas-steps [data-step="matrix"]';
  await click(step + " summary");
  await page(s => document.querySelector(s + " pre").scrollIntoView({block:"nearest"}), step);
  await capture("step");
  await click(step + " summary");
  async function saveFile(filename) {
    const path = join(downloads, filename);
    if (existsSync(path)) throw Error("Existing download");
    await click('#canvas-downloads [download="' + filename + '"]');
    const deadline = Date.now() + 15000;
    while (!existsSync(path)) {
      if (Date.now() > deadline) throw Error("Missing download " + filename);
      await delay(50);
    }
    if (inputs.exchange) {
      const expected = await page(name => {
        const link = document.querySelector('#canvas-downloads [download="' + name + '"]');
        if (!link.href.startsWith("blob:")) throw Error("Expected a local download");
        return link.nextElementSibling.textContent.match(/[a-f0-9]{64}$/)?.[0];
      }, filename);
      while (createHash("sha256").update(readFileSync(path)).digest("hex") !== expected) {
        if (Date.now() > deadline) throw Error("Unexpected download digest for " + filename);
        await delay(50);
      }
    }
    return path;
  }
  if (inputs.writer) {
    await click('#canvas-output-cards [data-output="domains_csv"]');
    const url = await wait("verified CSV", () =>
      document.querySelector('#canvas-downloads [download="result.csv"]')?.href);
    if (!url.startsWith("blob:")) throw Error("Expected a local CSV download");
    const preview = await page(() => {
      const table = document.querySelector(".csv-preview table");
      if (!table?.checkVisibility() || table.tBodies[0].rows.length !== 50 ||
          !table.caption.textContent.includes("前 50 行")) throw Error("Expected bounded CSV preview");
      const data = JSON.parse(document.querySelector("#canvas-outputs").textContent).domains_csv;
      if (document.querySelector("#canvas-output-view pre").textContent !== data)
        throw Error("CSV source changed");
      const shown = Array.from(table.rows, row => Array.from(row.cells, cell => cell.innerText).join(","));
      if (shown.join("\r\n") !== data.split("\r\n").slice(0, 51).join("\r\n"))
        throw Error("Displayed spot rows differ from the writer file");
      return {caption:table.caption.innerText, header:shown[0], first:shown[1], last:shown.at(-1)};
    });
    await capture("download-csv", {preview});
    const path = await saveFile("result.csv");
    const digest = createHash("sha256").update(readFileSync(path)).digest("hex");
    if (!await page(d => document.querySelector("#canvas-downloads").innerText.includes(d), digest))
      throw Error("Downloaded CSV digest differs from the displayed digest");
    await click("#canvas-close-review");
    if (!await page(url => fetch(url).then(() => false, () => true), url)) throw Error("Stale CSV link");
  }
  async function download(item, includePlan) {
    await click("#canvas-export");
    await wait("download links", () => document.querySelectorAll("#canvas-downloads [download]").length === 2);
    if (includePlan) await capture("download-record");
    for (const id of includePlan ? [item.capsule, item.run] : [item.run]) {
      const path = await saveFile(id + (id === item.capsule ? ".opcapsule" : ".json"));
      if (id === item.run) {
        const {record} = JSON.parse(readFileSync(path, "utf8"));
        for (const {id, outputs} of record.steps) {
          const displayed = createHash("sha256").update(JSON.stringify(outputs, null, 2)).digest("hex");
          if (item.rendered[id] !== displayed) throw Error("Step UI/record mismatch: " + id);
        }
      }
    }
    await click("#canvas-close-review");
  }
  await download(first, true);
  const original = join(downloads, first.run + ".json");
  await click("#canvas-rerun");
  if (await wait("recompute preview", preview, inputs.revision) !== capsule) throw Error("Capsule changed");
  await audit();
  await capture("recompute-preview", {target:"local"});
  await click("#canvas-confirm-submit");
  const replay = await wait("replay", complete, first.run, outputCount);
  await capture("recomputed");
  await download(replay, false);
  const comparison = await compare(first.run, original, replay, outputCount);
  await click("#canvas-close-job");
  await wait("two completed entries", () => document.querySelectorAll(
    '#canvas-job-list [data-state="succeeded"][aria-pressed="false"]').length === 2);
  await capture("queue");
  await click('#canvas-job-list [data-run="' + first.run + '"]');
  const reopened = await wait("reopened original", complete, replay.run, outputCount);
  if (reopened.run !== first.run || reopened.result_sha256 !== first.result_sha256)
    throw Error("Wrong record reopened");
  await capture("original");
  return {first, replay, comparison, frames, viewport, roles};
}
