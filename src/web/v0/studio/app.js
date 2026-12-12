/* Operon 0.0.0 shell: one authenticated command surface (v0 HTTP API). */
"use strict";

const state = {
  token: sessionStorage.getItem("operon.token") || "",
  account: null,
  catalog: [],
  selected: null,
  libraries: [],
  operators: [],
  graphs: [],
  capsules: [],
  plans: [],
  slots: [],
  accounts: [],
  keys: [],
  graphSelected: null,
  modulePages: [],
};

const $ = (selector) => document.querySelector(selector);

function esc(value) {
  return String(value ?? "").replace(/[&<>"']/g, (ch) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
  })[ch]);
}

function pretty(value) {
  return JSON.stringify(value, null, 2);
}

async function api(path, options = {}) {
  const headers = { "content-type": "application/json", ...(options.headers || {}) };
  if (state.token) headers.authorization = `Bearer ${state.token}`;
  const response = await fetch(path, { ...options, headers });
  let document = null;
  try { document = await response.json(); } catch (_) { document = {}; }
  if (!response.ok) {
    const error = new Error(document.message || document.error || `HTTP ${response.status}`);
    error.code = document.error || "http_error";
    error.status = response.status;
    throw error;
  }
  return document;
}

function setConnection(ok, text) {
  const pill = $("#connection");
  pill.className = `pill ${ok ? "ok" : "bad"}`;
  pill.textContent = text;
}

function showLogin(hint = "") {
  $("#login-view").hidden = false;
  $("#app-view").hidden = true;
  $("#whoami").textContent = "";
  $("#logout").hidden = true;
  $("#bootstrap-hint").textContent = hint;
  $("#login-error").textContent = "";
}

function showApp() {
  $("#login-view").hidden = true;
  $("#app-view").hidden = false;
  $("#logout").hidden = false;
  $("#whoami").textContent = state.account ? `${state.account.username} (${state.account.role})` : "";
}

async function login(event) {
  event.preventDefault();
  $("#login-error").textContent = "";
  try {
    const session = await api("/api/auth/login", {
      method: "POST",
      body: JSON.stringify({
        account: $("#login-account").value.trim(),
        password: $("#login-password").value,
      }),
    });
    state.token = session.token;
    state.account = session.account;
    sessionStorage.setItem("operon.token", session.token);
    await enterApp();
  } catch (error) {
    $("#login-error").textContent = `${error.code}: ${error.message}`;
  }
}

async function bootstrapHint() {
  try {
    const document = await api("/api/bootstrap");
    if (document.bootstrap_required) {
      return "No account exists yet. In a terminal: operon --root <root> account bootstrap "
        + "--user admin --token-file <root>/data/root/bootstrap-token";
    }
    return "";
  } catch (_) {
    return "";
  }
}

async function enterApp() {
  showApp();
  setConnection(true, "connected");
  await Promise.all([refreshStatus(), refreshCatalog(), refreshReceipts()]);
  route();
}

async function refreshStatus() {
  try {
    const status = await api("/api/status");
    $("#status-json").textContent = pretty(status);
    setConnection(true, "connected");
  } catch (error) {
    if (error.status === 401) return signOutLocal();
    setConnection(false, error.code || "unreachable");
  }
}

async function refreshCatalog() {
  try {
    const document = await api("/api/catalog");
    state.catalog = document.commands || [];
    renderCatalog();
  } catch (_) { /* surface through status pill */ }
}

function renderCatalog() {
  const needle = $("#command-filter").value.trim().toLowerCase();
  const rows = state.catalog.filter((command) =>
    !needle || command.id.toLowerCase().includes(needle) || command.summary.toLowerCase().includes(needle));
  $("#command-list").innerHTML = rows.map((command) => `
    <li data-id="${esc(command.id)}">
      <span class="id">${esc(command.id)}</span>
      <span class="muted">${esc(command.summary)}</span>
      <span class="badge">${esc(command.kind)}</span>
    </li>`).join("");
}

function fieldValue(field) {
  if (field.type === "boolean") return $(`#arg-${field.name}`).checked;
  const raw = $(`#arg-${field.name}`).value.trim();
  if (raw === "") return undefined;
  return raw;
}

function openCommand(command) {
  state.selected = command;
  $("#command-form").hidden = false;
  $("#command-title").textContent = `${command.id} — ${command.kind}`;
  $("#command-result").textContent = "";
  $("#command-fields").innerHTML = command.args.map((field) => {
    const label = `<label>${esc(field.name)}${field.required ? " *" : ""} `
      + `<span class="muted">${esc(field.type)}${field.enum ? ` (${esc(field.enum.join(", "))})` : ""}</span>`;
    if (field.type === "boolean") {
      return `${label}<input id="arg-${esc(field.name)}" type="checkbox"></label>`;
    }
    if (field.enum) {
      const options = field.enum.map((value) => `<option value="${esc(value)}">${esc(value)}</option>`).join("");
      return `${label}<select id="arg-${esc(field.name)}"><option value=""></option>${options}</select></label>`;
    }
    return `${label}<input id="arg-${esc(field.name)}"></label>`;
  }).join("") || `<p class="muted">This command takes no arguments.</p>`;
}

async function runCommand(event) {
  event.preventDefault();
  const command = state.selected;
  if (!command) return;
  const args = {};
  for (const field of command.args) {
    const value = fieldValue(field);
    if (value === undefined || value === "") continue;
    args[field.name] = value;
  }
  const output = $("#command-result");
  output.textContent = "running…";
  try {
    const document = await api("/api/execute", {
      method: "POST",
      body: JSON.stringify({ command: command.id, args }),
    });
    output.textContent = pretty(document);
    await refreshReceipts();
  } catch (error) {
    output.textContent = `${error.code}: ${error.message}`;
  }
}

async function refreshReceipts() {
  try {
    const document = await api("/api/receipts?limit=50");
    $("#receipt-rows").innerHTML = (document.items || []).map((item) => `
      <tr data-id="${esc(item.id)}">
        <td>${esc(item.id)}</td><td>${esc(item.command)}</td>
        <td>${esc(item.status)}</td><td>${esc(item.seq)}</td><td>${esc(item.created_at)}</td>
      </tr>`).join("");
  } catch (_) { /* keep current rows */ }
}

async function showReceipt(id) {
  try {
    const document = await api(`/api/receipts/${encodeURIComponent(id)}`);
    $("#receipt-detail").textContent = pretty(document);
  } catch (error) {
    $("#receipt-detail").textContent = `${error.code}: ${error.message}`;
  }
}

async function runQuery(command, args = {}) {
  const document = await api("/api/execute", {
    method: "POST",
    body: JSON.stringify({ command, args }),
  });
  if (!document.ok) {
    const error = new Error((document.error && document.error.message) || "command failed");
    error.code = (document.error && document.error.code) || "command_failed";
    throw error;
  }
  return document.result || {};
}

async function uploadPlan(document, name) {
  return api("/api/plans", {
    method: "POST",
    body: JSON.stringify(name ? { document, name } : { document }),
  });
}

async function loadLibraries() {
  const select = $("#operator-library");
  const document = await runQuery("library-installer.list");
  state.libraries = document.libraries || [];
  select.innerHTML = state.libraries.length
    ? state.libraries.map((library) => {
      const value = `${library.name}@${library.version}`;
      return `<option value="${esc(value)}">${esc(value)} (${(library.operators || []).length} operators)</option>`;
    }).join("")
    : `<option value="">No library installed</option>`;
  if (state.libraries.length) await loadOperators();
}

function libraryFromSelect() {
  const raw = $("#operator-library").value;
  if (!raw) return null;
  const cut = raw.lastIndexOf("@");
  return cut > 0 ? { name: raw.slice(0, cut), version: raw.slice(cut + 1) } : null;
}

async function loadOperators() {
  const library = libraryFromSelect();
  const list = $("#operator-list");
  const status = $("#operator-status");
  $("#operator-detail").hidden = true;
  if (!library) {
    state.operators = [];
    list.innerHTML = `<li class="muted">Install a library with <code>operon library-build build</code> and <code>operon library-installer install</code> first.</li>`;
    status.hidden = true;
    return;
  }
  status.hidden = false;
  status.textContent = "loading operators…";
  try {
    const document = await runQuery("operator.list", { library: library.name });
    state.operators = document.operators || [];
    list.innerHTML = state.operators.length
      ? state.operators.map((row) => `
        <li data-library="${esc(row.library || library.name)}" data-operator="${esc(row.id)}">
          <span class="id">${esc(row.id)}</span>
          <span class="muted">${esc(row.title || "")}</span>
          <span class="badge">${esc(row.entry_point || "")}</span>
        </li>`).join("")
      : `<li class="muted">This library has no operators.</li>`;
    status.textContent = `${state.operators.length} operators in ${library.name}@${library.version}`;
  } catch (error) {
    status.textContent = `${error.code}: ${error.message}`;
    list.innerHTML = "";
  }
}

async function showOperator(library, operator) {
  const detail = $("#operator-detail");
  detail.hidden = false;
  detail.textContent = "loading…";
  try {
    const document = await runQuery("operator.show", { library, operator });
    detail.textContent = pretty(document);
  } catch (error) {
    detail.textContent = `${error.code}: ${error.message}`;
  }
}

async function loadGraphs() {
  const select = $("#graph-select");
  const document = await runQuery("graph.list");
  state.graphs = document.graphs || [];
  select.innerHTML = `<option value="">No graph</option>` + state.graphs.map((row) => {
    const tag = `${row.graph_id} (r${row.revision})`;
    return `<option value="${esc(row.graph_id)}">${esc(tag)}</option>`;
  }).join("");
  if (state.graphSelected) select.value = state.graphSelected;
}

async function openGraph(graphId) {
  const area = $("#graph-document");
  const output = $("#graph-result");
  if (!graphId) {
    area.value = "";
    output.hidden = true;
    return;
  }
  try {
    const document = await runQuery("graph.show", { graph_id: graphId });
    state.graphSelected = graphId;
    area.value = pretty(document.graph);
    output.hidden = true;
  } catch (error) {
    output.hidden = false;
    output.textContent = `${error.code}: ${error.message}`;
  }
}

async function saveGraph() {
  const output = $("#graph-result");
  output.hidden = false;
  let document;
  try {
    document = JSON.parse($("#graph-document").value || "{}");
  } catch (error) {
    output.textContent = `graph_invalid: ${error.message}`;
    return;
  }
  try {
    const upload = await uploadPlan(document, `${document.graph_id || "graph"}.json`);
    const result = await runQuery("graph.save", { file: upload.path, json: true });
    state.graphSelected = result.graph_id || document.graph_id || null;
    output.textContent = pretty(result);
    await loadGraphs();
  } catch (error) {
    output.textContent = `${error.code}: ${error.message}`;
  }
}

async function buildCapsule() {
  const output = $("#graph-result");
  output.hidden = false;
  const graph = $("#graph-select").value;
  if (!graph) {
    output.textContent = "graph_not_found: select or save a graph first";
    return;
  }
  output.textContent = "building…";
  try {
    const result = await runQuery("capsule.build", { graph });
    output.textContent = pretty(result);
    await refreshReceipts();
  } catch (error) {
    output.textContent = `${error.code}: ${error.message}`;
  }
}


async function loadCapsules() {
  const body = await runQuery("capsule.list");
  state.capsules = body.capsules || [];
  const rows = state.capsules.map((row) => {
    const id = row.capsule_id || row.id || "";
    return `<tr><td>${esc(id)}</td><td>${esc(row.graph_id || "")}</td>` +
      `<td>${esc(String(row.steps === undefined ? "" : row.steps))}</td>` +
      `<td>${esc(row.created_at || "")}</td>` +
      `<td><button class="ghost" data-capsule="${esc(id)}">Verify</button></td></tr>`;
  }).join("");
  $("#capsule-rows").innerHTML = rows;
}

async function verifyCapsule(capsuleId) {
  const output = $("#capsule-detail");
  output.hidden = false;
  try {
    output.textContent = pretty(await runQuery("capsule.verify", { id: capsuleId }));
  } catch (error) {
    output.textContent = `${error.code}: ${error.message}`;
  }
}


async function loadPlans() {
  const rows = $("#plan-rows");
  const status = $("#plan-status");
  const document = await api("/api/plans", { method: "GET" });
  state.plans = document.plans || [];
  status.hidden = state.plans.length !== 0;
  status.textContent = state.plans.length ? "" : "No plans yet. Upload one from Graphs (Save revision) or POST /api/plans.";
  rows.innerHTML = state.plans.length
    ? state.plans.map((row) => `
      <tr>
        <td>${esc(row.name)}</td>
        <td><code>${esc(row.sha256.slice(0, 16))}…</code></td>
        <td>${row.bytes}</td>
        <td>
          <button class="ghost" type="button" data-plan="${esc(row.name)}">View</button>
          <button class="ghost" type="button" data-delete="${esc(row.name)}">Delete</button>
        </td>
      </tr>`).join("")
    : "";
}

async function showPlan(name) {
  const detail = $("#plan-detail");
  detail.hidden = false;
  detail.textContent = "loading…";
  try {
    const document = await api(`/api/plans/${encodeURIComponent(name)}`, { method: "GET" });
    detail.textContent = pretty(document);
  } catch (error) {
    detail.textContent = `${error.code}: ${error.message}`;
  }
}

async function deletePlan(name) {
  const status = $("#plan-status");
  if (!window.confirm(`Delete plan ${name}?`)) return;
  try {
    await api(`/api/plans/${encodeURIComponent(name)}`, { method: "DELETE" });
    status.hidden = false;
    status.textContent = `deleted ${name}`;
    $("#plan-detail").hidden = true;
    await loadPlans();
  } catch (error) {
    status.hidden = false;
    status.textContent = `${error.code}: ${error.message}`;
  }
}


async function loadSlots() {
  const document = await runQuery("slot-installer.list");
  state.slots = document.slots || [];
  const status = $("#slot-status");
  status.hidden = state.slots.length !== 0;
  status.textContent = state.slots.length ? "" : "No slots installed. Build one from a source directory or .opslot.";
  $("#slot-rows").innerHTML = state.slots.map((row) => `
    <tr>
      <td>${esc(row.name || "")}</td>
      <td>${esc(row.version || "")}</td>
      <td>${esc(String(row.protocol ?? ""))}</td>
      <td>${esc(row.sdk || "")}</td>
      <td><code>${esc(row.path || "")}</code></td>
      <td><button class="ghost" type="button" data-uninstall="${esc(row.name || "")}" data-version="${esc(row.version || "")}">Uninstall</button></td>
    </tr>`).join("");
}

async function executeCommand(command, args, ticket) {
  const body = { command, args };
  if (ticket) body.ticket = ticket;
  return api("/api/execute", { method: "POST", body: JSON.stringify(body) });
}

async function requestTicket(purpose) {
  const password = window.prompt(`Password required for ${purpose}`);
  if (!password) return null;
  const issued = await api("/api/elevated", {
    method: "POST",
    body: JSON.stringify({ password, purpose }),
  });
  return issued.ticket;
}

async function buildSlot() {
  const detail = $("#slot-detail");
  const args = { source: $("#slot-source").value.trim() };
  const out = $("#slot-out").value.trim();
  if (out) args.out = out;
  if (!args.source) return;
  detail.hidden = false;
  detail.textContent = "building…";
  try {
    const document = await executeCommand("slot-build.build", args);
    detail.textContent = pretty(document);
    if (document.ok) await loadSlots();
  } catch (error) {
    detail.textContent = `${error.code}: ${error.message}`;
  }
}

async function uninstallSlot(name, version) {
  const detail = $("#slot-detail");
  const target = version ? `${name} ${version}` : name;
  if (!window.confirm(`Uninstall ${target}?`)) return;
  detail.hidden = false;
  detail.textContent = "uninstalling…";
  const args = { name };
  if (version) args.version = version;
  try {
    const document = await executeCommand(
      "slot-installer.uninstall", args, $("#slot-ticket").value.trim(),
    );
    detail.textContent = pretty(document);
    if (document.ok) await loadSlots();
  } catch (error) {
    detail.textContent = `${error.code}: ${error.message}`;
  }
}


async function loadAccounts() {
  const document = await runQuery("account.list");
  state.accounts = document.accounts || [];
  const status = $("#account-status");
  status.hidden = state.accounts.length !== 0;
  status.textContent = state.accounts.length ? "" : "No accounts.";
  $("#account-rows").innerHTML = state.accounts.map((row) => `
    <tr>
      <td>${esc(row.username || "")}</td>
      <td>${esc(row.role || "")}</td>
      <td>${esc(row.status || "")}</td>
      <td>${esc(row.created_at || "")}</td>
    </tr>`).join("");
}

async function createAccount() {
  const detail = $("#account-detail");
  const name = $("#account-name").value.trim();
  if (!name) return;
  detail.hidden = false;
  detail.textContent = "creating…";
  try {
    const document = await executeCommand(
      "account.create",
      { name, role: $("#account-role").value },
      $("#account-ticket").value.trim(),
    );
    detail.textContent = pretty(document);
    if (document.ok) {
      $("#account-detail").textContent = pretty(document) + "\n\nstore the one-time password / recovery secret now; they are not shown again.";
      await loadAccounts();
    }
  } catch (error) {
    detail.textContent = `${error.code}: ${error.message}`;
  }
}

async function loadTokens() {
  const document = await runQuery("mcp-token.list", { all: $("#token-show-revoked").checked });
  state.keys = document.keys || [];
  const status = $("#token-status");
  status.hidden = state.keys.length !== 0;
  status.textContent = state.keys.length ? "" : "No MCP tokens issued.";
  $("#token-rows").innerHTML = state.keys.map((row) => `
    <tr>
      <td><code>${esc(row.key_id || "")}</code></td>
      <td>${esc(row.sub || "")}</td>
      <td>${esc(row.created_at || "")}</td>
      <td>${esc(row.expires_at || "")}</td>
      <td>${row.revoked ? "revoked" : "active"}</td>
      <td>${row.revoked ? "" : `<button class="ghost" type="button" data-revoke="${esc(row.key_id || "")}">Revoke</button>`}</td>
    </tr>`).join("");
}

async function issueToken() {
  const detail = $("#token-detail");
  detail.hidden = false;
  detail.textContent = "issuing…";
  try {
    const document = await executeCommand("mcp-token.issue", {
      account: $("#token-account").value.trim(),
      scope: $("#token-scope").value.trim(),
      expires: $("#token-expires").value.trim(),
    });
    detail.textContent = pretty(document) + "\n\ncopy this token now; it is shown once.";
    if (document.ok) await loadTokens();
  } catch (error) {
    detail.textContent = `${error.code}: ${error.message}`;
  }
}

async function revokeToken(keyId) {
  if (!window.confirm(`Revoke MCP token ${keyId}?`)) return;
  const detail = $("#token-detail");
  detail.hidden = false;
  detail.textContent = "revoking…";
  try {
    detail.textContent = pretty(await executeCommand("mcp-token.revoke", { key_id: keyId }));
    await loadTokens();
  } catch (error) {
    detail.textContent = `${error.code}: ${error.message}`;
  }
}

async function refreshRoot() {
  $("#root-status").textContent = pretty(await runQuery("root.status"));
}

async function loadRootAudit() {
  const detail = $("#root-audit-detail");
  detail.hidden = false;
  detail.textContent = "reading audit chain…";
  const args = { limit: Number($("#root-audit-limit").value) || 20 };
  if ($("#root-audit-verify").checked) args.verify = true;
  try {
    const document = await runQuery("root.audit", args);
    detail.textContent = pretty(document);
    const entries = document.entries || [];
    $("#root-audit-rows").innerHTML = entries.slice(-Math.max(1, args.limit)).map((row) => `
      <tr>
        <td>${esc(String(row.seq ?? ""))}</td>
        <td>${esc(row.action || row.event || "")}</td>
        <td>${esc(row.actor || "")}</td>
        <td>${esc(row.created_at || row.at || "")}</td>
      </tr>`).join("");
  } catch (error) {
    detail.textContent = `${error.code}: ${error.message}`;
  }
}


function firstCollection(result) {
  for (const value of Object.values(result || {})) {
    if (Array.isArray(value) && value.length && typeof value[0] === "object" && value[0] !== null && !Array.isArray(value[0])) {
      return value;
    }
  }
  return [];
}

function fillTemplate(template, row) {
  return String(template ?? "").replace(/\{\{row\.([A-Za-z0-9_]+)\}\}/g, (_, field) => (
    row[field] === undefined || row[field] === null ? "" : String(row[field])
  ));
}

function renderPanel(body, panel, result) {
  body.innerHTML = "";
  if (panel.kind === "table") {
    const rows = firstCollection(result);
    if (!rows.length) {
      const empty = document.createElement("p");
      empty.className = "muted";
      empty.textContent = "no rows";
      body.appendChild(empty);
      return;
    }
    const columns = panel.columns && panel.columns.length
      ? panel.columns
      : Object.keys(rows[0]).slice(0, 6).map((field) => ({ field }));
    const table = document.createElement("table");
    const head = document.createElement("thead");
    const headRow = document.createElement("tr");
    for (const column of columns) {
      const th = document.createElement("th");
      th.textContent = column.label || column.field;
      headRow.appendChild(th);
    }
    const actions = panel.actions || [];
    if (actions.length) {
      const th = document.createElement("th");
      th.textContent = "actions";
      headRow.appendChild(th);
    }
    head.appendChild(headRow);
    table.appendChild(head);
    const tbody = document.createElement("tbody");
    for (const row of rows) {
      const tr = document.createElement("tr");
      for (const column of columns) {
        const td = document.createElement("td");
        const value = row[column.field];
        td.textContent = value === undefined || value === null ? "" : String(value);
        tr.appendChild(td);
      }
      if (actions.length) {
        const td = document.createElement("td");
        for (const action of actions) {
          const button = document.createElement("button");
          button.type = "button";
          button.className = "ghost";
          button.textContent = action.label || action.command;
          button.addEventListener("click", async () => {
            if (action.confirm && !window.confirm(action.confirm)) return;
            const args = {};
            for (const [key, value] of Object.entries(action.args || {})) {
              args[key] = fillTemplate(value, row);
            }
            try {
              let ticket = null;
              if (action.ticket && action.ticket !== "none") {
                ticket = await requestTicket(action.command);
                if (!ticket) return;
              }
              await executeCommand(action.command, args, ticket);
              await loadModules();
            } catch (error) {
              const status = $("#modules-status");
              status.hidden = false;
              status.textContent = `${error.code}: ${error.message}`;
            }
          });
          td.appendChild(button);
        }
        tr.appendChild(td);
      }
      tbody.appendChild(tr);
    }
    table.appendChild(tbody);
    body.appendChild(table);
    return;
  }
  if (panel.kind === "key-value" || panel.kind === "status") {
    const dl = document.createElement("dl");
    for (const [key, value] of Object.entries(result || {})) {
      if (value !== null && typeof value === "object") continue;
      const dt = document.createElement("dt");
      dt.textContent = key;
      const dd = document.createElement("dd");
      dd.textContent = String(value);
      dl.append(dt, dd);
    }
    if (!dl.children.length) {
      const empty = document.createElement("p");
      empty.className = "muted";
      empty.textContent = "no data";
      body.appendChild(empty);
    } else {
      body.appendChild(dl);
    }
    return;
  }
  const pre = document.createElement("pre");
  pre.textContent = pretty(result);
  body.appendChild(pre);
}

async function renderModule(item) {
  const section = document.createElement("section");
  section.className = "module-page";
  const heading = document.createElement("h3");
  if (!item.page) {
    heading.textContent = item.module;
    const error = document.createElement("p");
    error.className = "error";
    error.textContent = `${item.error.code}: ${item.error.message}`;
    section.append(heading, error);
    return section;
  }
  const page = item.page.page;
  heading.textContent = page.title || item.module;
  const badge = document.createElement("span");
  badge.className = "muted";
  badge.textContent = ` ${item.module}`;
  heading.appendChild(badge);
  const grid = document.createElement("div");
  grid.className = "module-grid";
  const layout = page.layout && page.layout.length
    ? page.layout
    : Object.keys(page.panels).map((panel) => ({ panel, span: 12 }));
  for (const slot of layout) {
    const panel = page.panels[slot.panel];
    const box = document.createElement("div");
    box.className = "module-panel";
    box.style.gridColumn = `span ${Number(slot.span) || 12}`;
    const title = document.createElement("h4");
    title.textContent = panel.title || slot.panel;
    box.appendChild(title);
    const body = document.createElement("div");
    box.appendChild(body);
    grid.appendChild(box);
    try {
      const result = await runQuery(panel.source.command);
      renderPanel(body, panel, result);
    } catch (error) {
      const failure = document.createElement("p");
      failure.className = "error";
      failure.textContent = `${error.code}: ${error.message}`;
      body.appendChild(failure);
    }
  }
  section.append(heading, grid);
  return section;
}

async function loadModules() {
  const status = $("#modules-status");
  status.hidden = true;
  const root = $("#modules-root");
  const document = await runQuery("module.pages");
  const pages = document.pages || [];
  state.modulePages = pages;
  root.innerHTML = "";
  if (!pages.length) {
    const empty = document.createElement("p");
    empty.className = "muted";
    empty.textContent = "No declarative module pages are installed.";
    root.appendChild(empty);
    return;
  }
  for (const item of pages) {
    root.appendChild(await renderModule(item));
  }
}

function route() {
  const page = (location.hash || "#/overview").slice(2);
  const names = ["overview", "commands", "modules", "plans", "operators", "slots", "accounts", "tokens", "root", "graphs", "capsules", "receipts"];
  const name = names.includes(page) ? page : "overview";
  for (const candidate of names) {
    $(`#page-${candidate}`).hidden = candidate !== name;
  }
  for (const link of document.querySelectorAll("#nav a")) {
    link.classList.toggle("active", link.getAttribute("href") === `#/${name}`);
  }
  if (name === "overview") refreshStatus();
  if (name === "receipts") refreshReceipts();
  if (name === "modules") loadModules().catch((error) => {
    $("#modules-status").hidden = false;
    $("#modules-status").textContent = `${error.code}: ${error.message}`;
  });
  if (name === "slots") loadSlots().catch((error) => {
    $("#slot-status").hidden = false;
    $("#slot-status").textContent = `${error.code}: ${error.message}`;
  });
  if (name === "plans") loadPlans().catch((error) => {
    $("#plan-status").hidden = false;
    $("#plan-status").textContent = `${error.code}: ${error.message}`;
  });
  if (name === "capsules") {
    loadCapsules().catch((error) => {
      $("#capsule-detail").hidden = false;
      $("#capsule-detail").textContent = `${error.code}: ${error.message}`;
    });
  }
  if (name === "operators") {
    loadLibraries().catch((error) => {
      $("#operator-status").hidden = false;
      $("#operator-status").textContent = `${error.code}: ${error.message}`;
    });
  }
  if (name === "accounts") {
    loadAccounts().catch((error) => {
      $("#account-status").hidden = false;
      $("#account-status").textContent = `${error.code}: ${error.message}`;
    });
  }
  if (name === "tokens") {
    loadTokens().catch((error) => {
      $("#token-status").hidden = false;
      $("#token-status").textContent = `${error.code}: ${error.message}`;
    });
  }
  if (name === "root") {
    refreshRoot().catch((error) => {
      $("#root-status").textContent = `${error.code}: ${error.message}`;
    });
  }
  if (name === "graphs") {
    loadGraphs().catch((error) => {
      $("#graph-result").hidden = false;
      $("#graph-result").textContent = `${error.code}: ${error.message}`;
    });
  }
}

function signOutLocal() {
  state.token = "";
  state.account = null;
  sessionStorage.removeItem("operon.token");
  showLogin();
}

async function logout() {
  try { await api("/api/auth/logout", { method: "POST" }); } catch (_) { /* ignore */ }
  signOutLocal();
}

function bind() {
  $("#login-form").addEventListener("submit", login);
  $("#logout").addEventListener("click", logout);
  window.addEventListener("hashchange", route);
  $("#command-filter").addEventListener("input", renderCatalog);
  $("#command-list").addEventListener("click", (event) => {
    const row = event.target.closest("li[data-id]");
    if (!row) return;
    const command = state.catalog.find((item) => item.id === row.dataset.id);
    if (command) openCommand(command);
  });
  $("#command-form").addEventListener("submit", runCommand);
  $("#receipts-refresh").addEventListener("click", refreshReceipts);
  $("#refresh-capsules").addEventListener("click", () => loadCapsules().catch(() => {}));
  $("#capsule-rows").addEventListener("click", (event) => {
    const id = event.target && event.target.getAttribute && event.target.getAttribute("data-capsule");
    if (id) verifyCapsule(id);
  });
  $("#refresh-accounts").addEventListener("click", () => {
    loadAccounts().catch((error) => {
      $("#account-status").hidden = false;
      $("#account-status").textContent = `${error.code}: ${error.message}`;
    });
  });
  $("#account-create").addEventListener("click", createAccount);
  $("#refresh-tokens").addEventListener("click", () => {
    loadTokens().catch((error) => {
      $("#token-status").hidden = false;
      $("#token-status").textContent = `${error.code}: ${error.message}`;
    });
  });
  $("#token-issue").addEventListener("click", issueToken);
  $("#token-show-revoked").addEventListener("change", loadTokens);
  $("#token-rows").addEventListener("click", (event) => {
    const button = event.target && event.target.closest && event.target.closest("button[data-revoke]");
    if (button) revokeToken(button.getAttribute("data-revoke"));
  });
  $("#refresh-root").addEventListener("click", refreshRoot);
  $("#root-audit").addEventListener("click", loadRootAudit);
  $("#refresh-slots").addEventListener("click", () => {
    loadSlots().catch((error) => {
      $("#slot-status").hidden = false;
      $("#slot-status").textContent = `${error.code}: ${error.message}`;
    });
  });
  $("#slot-build").addEventListener("click", buildSlot);
  $("#slot-rows").addEventListener("click", (event) => {
    const button = event.target && event.target.closest && event.target.closest("button[data-uninstall]");
    if (!button) return;
    uninstallSlot(button.getAttribute("data-uninstall"), button.getAttribute("data-version"));
  });
  $("#refresh-plans").addEventListener("click", () => {
    loadPlans().catch((error) => {
      $("#plan-status").hidden = false;
      $("#plan-status").textContent = `${error.code}: ${error.message}`;
    });
  });
  $("#plan-rows").addEventListener("click", (event) => {
    const view = event.target && event.target.getAttribute && event.target.getAttribute("data-plan");
    const remove = event.target && event.target.getAttribute && event.target.getAttribute("data-delete");
    if (view) showPlan(view);
    if (remove) deletePlan(remove);
  });
  $("#refresh-operators").addEventListener("click", () => {
    loadLibraries().catch((error) => {
      $("#operator-status").hidden = false;
      $("#operator-status").textContent = `${error.code}: ${error.message}`;
    });
  });
  $("#operator-library").addEventListener("change", () => {
    loadOperators().catch((error) => {
      $("#operator-status").hidden = false;
      $("#operator-status").textContent = `${error.code}: ${error.message}`;
    });
  });
  $("#operator-list").addEventListener("click", (event) => {
    const row = event.target.closest("li[data-operator]");
    if (row) showOperator(row.dataset.library, row.dataset.operator);
  });
  $("#refresh-graphs").addEventListener("click", () => {
    loadGraphs().catch((error) => {
      $("#graph-result").hidden = false;
      $("#graph-result").textContent = `${error.code}: ${error.message}`;
    });
  });
  $("#graph-select").addEventListener("change", () => openGraph($("#graph-select").value));
  $("#save-graph").addEventListener("click", saveGraph);
  $("#build-capsule").addEventListener("click", buildCapsule);
  $("#clear-graph").addEventListener("click", () => {
    $("#graph-document").value = "";
    $("#graph-result").hidden = true;
    state.graphSelected = null;
  });
  $("#receipt-rows").addEventListener("click", (event) => {
    const row = event.target.closest("tr[data-id]");
    if (row) showReceipt(row.dataset.id);
  });
}

async function main() {
  bind();
  if (state.token) {
    await enterApp();
    return;
  }
  showLogin(await bootstrapHint());
}

main().catch((error) => {
  $("#fatal").hidden = false;
  $("#fatal").textContent = `shell failed: ${error.message}`;
});
