// Runtime security regression test for Studio session teardown, token/profile
// races, and language-switch rendering of transient messages.
//
// The real src/web/v0/studio/app.js renderer, handlers, language listener, and
// vocabulary are evaluated in a Node VM with a tiny fake DOM. Only the network
// transport is replaced, by manually-resolved deferred promises: there is no
// timer, no network, and no second implementation of the production logic.
import fs from "node:fs";
import path from "node:path";
import vm from "node:vm";
import assert from "node:assert/strict";
import { fileURLToPath } from "node:url";

const here = path.dirname(fileURLToPath(import.meta.url));
const repo = path.resolve(here, "..");
const source = fs.readFileSync(path.join(repo, "src/web/v0/studio/app.js"), "utf8");
const mainCall = source.indexOf("\nmain().catch(");
const mainCallEnd = source.indexOf("\n});", mainCall);
assert.ok(mainCall > 0 && mainCallEnd > mainCall, "app.js main entrypoint marker was found");
const prefix = source.slice(0, mainCall) + source.slice(mainCallEnd + "\n});".length);
const CJK = /[\u3400-\u9fff]/u;

class FakeElement {
  constructor(selector) {
    this.selector = selector;
    this._innerHTML = "";
    this.textContent = "";
    this.hidden = false;
    this.disabled = false;
    this.value = "";
    this.checked = false;
    this.placeholder = "";
    this.dataset = {};
    this.attributes = new Map();
    this.listeners = new Map();
    this.children = [];
    if (selector === "#analysis-group" || selector === "#analysis-value") this.nextElementSibling = new FakeElement("code");
    if (selector === "#analysis-retain-forms") this.nextElementSibling = new FakeElement("span");
    if (selector === "#analysis-log-json") this.previousElementSibling = new FakeElement("summary");
    this.files = [];
    this.firstElementChild = {textContent: ""};
    this.previousSibling = {};
    this.className = "";
    this.style = { setProperty() {}, removeProperty() {}, getPropertyValue() { return ""; } };
    this.classList = { add() {}, remove() {}, toggle() {}, contains() { return false; } };
  }
  get innerHTML() { return this._innerHTML; }
  set innerHTML(value) { this._innerHTML = String(value); }
  addEventListener(type, fn) {
    if (!this.listeners.has(type)) this.listeners.set(type, []);
    this.listeners.get(type).push(fn);
  }
  removeEventListener(type, fn) {
    const list = this.listeners.get(type) || [];
    this.listeners.set(type, list.filter((item) => item !== fn));
  }
  hasAttribute(name) { return this.attributes.has(name); }
  getAttribute(name) { return this.attributes.has(name) ? this.attributes.get(name) : null; }
  setAttribute(name, value) { this.attributes.set(name, String(value)); }
  removeAttribute(name) { this.attributes.delete(name); }
  querySelector(selector) {
    return ["input",".canvas-file-status"].includes(selector) ? new FakeElement(selector) : null;
  }
  querySelectorAll() { return []; }
  closest(selector) { return ["label",".canvas-file-control",".section-heading","details"].includes(selector) ? this : null; }
  contains(node) { return this === node || this.children.some(child => child === node || child.contains?.(node)); }
  appendChild(child) { this.children.push(child); return child; }
  replaceChildren(...children) { this.children = children; }
  get options() { return this.children; }
  get selectedOptions() { return this.children.filter(child => child.selected); }
  add(option) { this.appendChild(option); }
  insertAdjacentHTML() {}
  focus() {}
  blur() {}
  select() {}
  click() {}
}

function makeStorage() {
  const map = new Map();
  return {
    getItem(key) { return map.has(String(key)) ? map.get(String(key)) : null; },
    setItem(key, value) { map.set(String(key), String(value)); },
    removeItem(key) { map.delete(String(key)); },
    clear() { map.clear(); },
    key(index) { return [...map.keys()][index] ?? null; },
    get length() { return map.size; },
  };
}

function mcpSnapshot(effective, enabled = true) {
  return {
    service: { enabled, mode: "selected" },
    capability: {
      available: true,
      mode: "selected",
      selectable: true,
      effective_key_id: effective,
      endpoint: "/mcp",
    },
  };
}

function createStudio() {
  const elements = new Map();
  const el = (selector) => {
    if (!elements.has(selector)) elements.set(selector, new FakeElement(selector));
    return elements.get(selector);
  };
  const doc = {
    title: "",
    documentElement: new FakeElement("html"),
    body: new FakeElement("body"),
    querySelector(selector) { return el(selector); },
    querySelectorAll() { return []; },
    getElementById(id) { return el("#" + id); },
    addEventListener() {},
    removeEventListener() {},
    createTreeWalker() { return { nextNode() { return false; }, currentNode: null }; },
    createElement(tag) { return new FakeElement(tag); },
  };
  const localStorage = makeStorage();
  const sessionStorage = makeStorage();
  const location = {
    origin: "http://127.0.0.1:18480",
    href: "http://127.0.0.1:18480/#/profile",
    pathname: "/",
    search: "",
    hash: "#/profile",
    protocol: "http:",
    host: "127.0.0.1:18480",
    reload() {},
  };
  const sandbox = {
    Option: class extends FakeElement { constructor(text, value) { super("option"); this.textContent = text; this.value = value; } },
    console,
    setTimeout,
    clearTimeout,
    setInterval() { return 0; },
    clearInterval() {},
    requestAnimationFrame() { return 0; },
    cancelAnimationFrame() {},
    addEventListener() {},
    removeEventListener() {},
    dispatchEvent() { return true; },
    document: doc,
    localStorage,
    sessionStorage,
    location,
    history: { replaceState() {}, pushState() {} },
    navigator: { language: "zh-CN", userAgent: "studio-i18n-logout-security-runtime-test" },
    NodeFilter: { SHOW_TEXT: 4, FILTER_REJECT: 2, FILTER_ACCEPT: 1 },
    MutationObserver: class { observe() {} disconnect() {} takeRecords() { return []; } },
    confirm() { return true; },
    prompt() { return ""; },
    alert() {},
    URL,
    URLSearchParams,
    TextEncoder,
    TextDecoder,
    atob,
    btoa,
    crypto: globalThis.crypto,
  };
  const context = vm.createContext(sandbox);
  vm.runInContext("globalThis.window = globalThis; globalThis.self = globalThis;", context);
  vm.runInContext(prefix, context, { filename: "app.js" });

  const pending = { profile: [], accounts: [], tokens: [] };
  const rpcCalls = [];
  const apiCalls = [];
  let apiInterceptor = null;
  let defaultMcp = mcpSnapshot("tok-owner-b");
  function deferred(label) {
    let resolvePromise;
    let rejectPromise;
    const promise = new Promise((resolve, reject) => {
      resolvePromise = resolve;
      rejectPromise = reject;
    });
    const entry = { label, promise, settled: false };
    entry.resolve = (value) => {
      assert.equal(entry.settled, false, `${label} deferred settled twice`);
      entry.settled = true;
      resolvePromise(value);
    };
    entry.reject = (error) => {
      assert.equal(entry.settled, false, `${label} deferred settled twice`);
      entry.settled = true;
      rejectPromise(error);
    };
    return entry;
  }
  const rpcKinds = { "auth.profile": "profile", "account.list": "accounts", "mcp-token.list": "tokens" };
  sandbox.runQuery = (name, args) => {
    const kind = rpcKinds[name];
    if (!kind) return Promise.reject(new Error("unexpected runQuery: " + name));
    const entry = deferred(`${name}`);
    entry.kind = kind;
    entry.name = name;
    entry.args = args;
    pending[kind].push(entry);
    rpcCalls.push({ kind, name, args });
    return entry.promise;
  };
  function defaultApi(pathname, options = {}) {
    const method = String(options.method || "GET").toUpperCase();
    if (pathname === "/api/auth/logout" && method === "POST") return Promise.resolve({ ok: true });
    if (pathname === "/api/auth/login" && method === "POST") {
      return Promise.resolve({
        token: "session-owner-b",
        account: { username: "owner-b", role: "owner" },
      });
    }
    if (pathname === "/api/mcp-service" && method === "GET") return Promise.resolve(defaultMcp);
    return Promise.reject(new Error(`unexpected API call: ${method} ${pathname}`));
  }
  sandbox.api = (pathname, options = {}) => {
    apiCalls.push({ pathname, options });
    if (apiInterceptor) {
      const intercepted = apiInterceptor(pathname, options);
      if (intercepted !== undefined) return Promise.resolve(intercepted);
    }
    return defaultApi(pathname, options);
  };

  // Page-specific work that the language handler also invokes; none of it owns
  // the security state below. Everything else remains the real implementation.
  sandbox.refreshCanvasStatus = () => {};
  sandbox.renderCanvasSavedGraphs = () => {};
  sandbox.renderCanvasPalette = () => {};
  sandbox.renderCatalog = () => {};
  sandbox.refreshRootSelectors = () => {};
  sandbox.refreshStatus = async () => {};
  sandbox.refreshCatalog = async () => {};
  sandbox.refreshReceipts = async () => {};
  sandbox.route = () => {};
  sandbox.b80RenderTaskLists = () => {};
  sandbox.b80ReceiptsRender = () => {};
  sandbox.openCommand = () => {};
  sandbox.loadModules = async () => {};
  sandbox.syncAccountNav = () => {};

  vm.runInContext("bind()", context, { filename: "app.js bind" });
  const state = vm.runInContext("state", context);
  const LANGUAGE_KEY = vm.runInContext("LANGUAGE_KEY", context);
  const langListeners = el("#lang").listeners.get("change") || [];
  assert.equal(langListeners.length, 1, "the real #lang change handler is registered once");
  const langChanged = langListeners[0];

  const studio = {
    context,
    state,
    LANGUAGE_KEY,
    elements,
    el,
    pending,
    rpcCalls,
    apiCalls,
    sandbox,
    deferred,
    run(code) { return vm.runInContext(code, context); },
    switchLanguage(next) {
      el("#lang").value = next;
      langChanged();
    },
    get apiInterceptor() { return apiInterceptor; },
    set apiInterceptor(fn) { apiInterceptor = fn; },
    get defaultMcp() { return defaultMcp; },
    set defaultMcp(value) { defaultMcp = value; },
  };
  return studio;
}

function flush() {
  return new Promise((resolve) => setImmediate(resolve));
}
async function settle() {
  await flush();
  await flush();
}
async function until(predicate, label) {
  for (let i = 0; i < 100; i += 1) {
    if (predicate()) return;
    await settle();
  }
  throw new Error("timed out waiting for " + label);
}
function wrap(studio, code) {
  return studio.run(code);
}
function plain(value) {
  return JSON.parse(JSON.stringify(value));
}
function takeRpc(studio, kind) {
  assert.ok(studio.pending[kind].length > 0, `expected a pending ${kind} request`);
  return studio.pending[kind].shift();
}
function noPending(studio, kind) {
  return studio.pending[kind].length === 0;
}
function seedOwner(studio, options = {}) {
  studio.state.token = "session-owner-a";
  studio.state.account = { username: "owner-a", role: "owner" };
  studio.el("#page-profile").hidden = options.profileVisible === false;
  studio.el("#page-accounts").hidden = true;
  studio.el("#page-modules").hidden = true;
  studio.run("applyLanguage();");
}
function profileDoc(username, role) {
  return {
    username,
    role,
    status: "active",
    locked: false,
    created_at: "2026-01-02T03:04:05Z",
    expires_at: "2099-01-02T03:04:05Z",
  };
}
function tokenRow(keyId, sub = "owner-a") {
  return {
    key_id: keyId,
    sub,
    created_at: "2026-05-01T00:00:00Z",
    expires_at: null,
    revoked: false,
  };
}
function commandOf(call) {
  try { return JSON.parse(call.options.body).command; } catch (_) { return ""; }
}
function bodyOf(call) {
  try { return JSON.parse(call.options.body); } catch (_) { return {}; }
}
function assertNoSecret(studio, secret, where) {
  assert.ok(!JSON.stringify(studio.state).includes(secret), `${where}: state must not cache secret`);
  assert.ok(!JSON.stringify([...studio.elements.values()].map((node) => ({
    html: node.innerHTML, text: node.textContent,
  }))).includes(secret), `${where}: DOM must not retain secret`);
  assert.ok(!JSON.stringify([...studio.elements.values()].map((node) => node.value)).includes(secret), `${where}: inputs must not cache secret`);
  assert.equal(studio.context.localStorage.getItem(studio.LANGUAGE_KEY)?.includes(secret) || false, false, `${where}: localStorage clean`);
  assert.ok(![...studio.elements.values()].some((node) => node.value === secret), `${where}: no input holds secret`);
  assert.ok(!JSON.stringify(studio.rpcCalls).includes(secret), `${where}: no RPC argument cached secret`);
  assert.ok(!JSON.stringify(studio.apiCalls.map((call) => call.options)).includes(secret), `${where}: no API request cached secret`);
}
async function loginAs(studio, username, role, sessionToken = "session-" + username) {
  studio.el("#login-account").value = username;
  studio.el("#login-password").value = "pw";
  const previous = studio.apiInterceptor;
  studio.apiInterceptor = (pathname, options = {}) => {
    if (pathname === "/api/auth/login" && String(options.method || "").toUpperCase() === "POST") {
      return Promise.resolve({ token: sessionToken, account: { username, role } });
    }
    return previous ? previous(pathname, options) : undefined;
  };
  await studio.run("login({ preventDefault() {} })");
  await settle();
  studio.apiInterceptor = previous;
  assert.equal(studio.state.account.username, username);
  assert.equal(studio.state.account.role, role);
}

// 1. A plaintext one-time token must not survive logout, and another owner
//    must never see the old config or row. This drives the real issueToken()
//    handler and real renderers, then checks every DOM storage slot.
async function testIssuedSecretIsWipedOnLogout() {
  const s = createStudio();
  const SECRET = "opk_live_SECRET_ONE_TIME_7f9c2e";
  const issued = s.deferred("issue success");
  s.apiInterceptor = (pathname, options = {}) => {
    if (pathname === "/api/execute" && commandOf({ options }) === "mcp-token.issue") return issued.promise;
    return undefined;
  };
  seedOwner(s);
  s.defaultMcp = mcpSnapshot("tok-owner-a");
  s.el("#token-account").value = "owner-a";
  s.el("#token-scope").value = "mcp:use";
  s.el("#token-expires").value = "30d";
  const issueOp = s.run("issueToken()");
  await settle();
  assert.equal(s.state.tokenDetail.key, "token.issuing");
  assert.ok(s.el("#token-detail").textContent.includes("正在签发"));
  issued.resolve({ ok: true, result: { key: SECRET } });
  await settle();
  const tokensEntry = takeRpc(s, "tokens");
  tokensEntry.resolve({ keys: [tokenRow("tok-owner-a")] });
  await issueOp;
  await settle();
  assert.equal(s.el("#token-client-config").hidden, false, "issued token shows client config once");
  assert.ok(s.el("#token-client-config-text").textContent.includes(SECRET));
  assert.ok(!s.el("#token-detail").textContent.includes(SECRET), "no duplicate secret outside client config");
  assert.ok(s.el("#token-detail").textContent.includes("请立即复制此令牌"));
  assert.ok(!JSON.stringify(s.state).includes(SECRET), "the one-time secret is not cached in state");
  assert.equal(s.state.tokenDetail.ephemeral, true);

  // Seed every class of previous-session DOM that resetSessionView owns.
  s.state.accountDetail = { key: "account.actionLoading", params: { action: "disable", name: "ops-agent" } };
  s.run("renderAccountDetail()");
  s.run("renderProfileNotice()");
  s.el("#account-status").textContent = "previous account status";
  s.el("#profile-message").textContent = "previous profile message";
  s.el("#task-detail").textContent = "previous task detail";
  s.el("#task-detail").hidden = false;
  s.el("#mcp-service-state").textContent = "previous mcp service state";
  s.el("#mcp-service-url").textContent = "http://old.invalid/mcp";
  s.el("#token-status").textContent = "previous token status";
  s.el("#whoami").textContent = "owner-a";
  s.el("#page-profile").hidden = false;
  s.el("#page-accounts").hidden = false;
  s.el("#page-modules").hidden = false;

  const before = s.state.sessionEpoch;
  const logoutOp = s.run("logout()");
  // The local authorization boundary and DOM scrub are synchronous, before
  // the logout request's response can matter.
  assert.ok(s.state.sessionEpoch > before, "logout advanced session generation synchronously");
  assert.equal(s.el("#login-view").hidden, false);
  assert.equal(s.el("#app-view").hidden, true);
  assert.equal(s.el("#token-client-config").hidden, true);
  assert.equal(s.el("#token-client-config-text").textContent, "", "plaintext token config text was cleared");
  for (const selector of [
    "#token-detail", "#account-detail", "#task-detail", "#receipt-detail", "#capsule-detail",
    "#operator-detail", "#library-detail", "#plan-detail", "#workspace-identity", "#remote-workspace",
    "#root-audit-detail",
  ]) {
    assert.equal(s.el(selector).hidden, true, `${selector} hidden after logout`);
    assert.equal(s.el(selector).textContent, "", `${selector} textContent cleared after logout`);
    assert.equal(s.el(selector).innerHTML, "", `${selector} innerHTML cleared after logout`);
  }
  for (const selector of [
    "#token-status", "#mcp-service-state", "#mcp-service-url", "#account-status",
    "#profile-message",
  ]) {
    assert.equal(s.el(selector).textContent, "", `${selector} text cleared after logout`);
  }
  assert.equal(s.el("#token-status").hidden, true);
  assert.equal(s.el("#token-status").dataset.ownerGate, undefined);
  assert.equal(s.el("#token-rows").innerHTML, "");
  assert.equal(s.el("#account-rows").innerHTML, "");
  assert.equal(s.el("#profile-rows").innerHTML, "");
  assert.equal(s.el("#mcp-service-card").hidden, true);
  assert.equal(s.el("#mcp-service-disable").hidden, true);
  assert.equal(s.el("#token-issue-form").hidden, true);
  assert.equal(s.el("#token-issue").hidden, true);
  assert.equal(s.el("#refresh-tokens").disabled, true);
  assert.equal(s.el("#token-show-revoked").disabled, true);
  assert.equal(s.state.account, null);
  assert.equal(s.state.token, "");
  assert.deepEqual(plain(s.state.keys), []);
  assert.equal(s.state.tokensLoaded, false);
  assert.equal(s.state.profile, null);
  assert.equal(s.state.mcpService, null);
  assert.equal(s.state.mcpServiceError, null);
  assert.equal(s.state.tokenDetail, null);
  assert.equal(s.state.accountDetail, null);
  assert.equal(s.state.profileNotice, null);
  assert.equal(s.sandbox.sessionStorage.getItem("operon.token"), null);
  assertNoSecret(s, SECRET, "after logout");
  await logoutOp;
  await settle();

  // A real login as another owner starts a clean session; nothing resurrects.
  await loginAs(s, "owner-b", "owner", "session-owner-b");
  assert.equal(s.el("#token-client-config").hidden, true);
  assert.equal(s.el("#token-client-config-text").textContent, "");
  assert.equal(s.el("#token-detail").hidden, true);
  assert.equal(s.el("#token-detail").textContent, "");
  assert.deepEqual(plain(s.state.keys), []);
  assert.equal(s.state.tokensLoaded, false);
  assertNoSecret(s, SECRET, "new owner before loads");

  s.defaultMcp = mcpSnapshot("tok-owner-b");
  const lp = s.run("loadProfile()");
  await settle();
  takeRpc(s, "profile").resolve(profileDoc("owner-b", "owner"));
  await lp;
  await settle();
  const lt = s.run("loadTokens()");
  await settle();
  takeRpc(s, "tokens").resolve({ keys: [tokenRow("tok-owner-b", "owner-b")] });
  await lt;
  await settle();
  assert.ok(s.el("#token-rows").innerHTML.includes("tok-owner-b"));
  assert.ok(!s.el("#token-rows").innerHTML.includes("tok-owner-a"));
  assert.equal(s.el("#token-client-config").hidden, true, "the old one-time config is not re-rendered");
  assert.equal(s.el("#token-client-config-text").textContent, "");
  assert.equal(s.el("#token-detail").hidden, true);
  assert.equal(s.el("#token-detail").textContent, "");
  assertNoSecret(s, SECRET, "new owner after loads");
}

// 2. Every token mutation: a late success or rejection from the prior session
//    must do nothing: no new loadTokens(), no tokenOpSeq bump, no tokensLoadSeq
//    bump, no error/detail text, no service snapshot, and no dropped new-owner
//    token request.
async function testPendingTokenMutationsCannotCrossSessions() {
  const OLD_SECRET = "opk_live_OLD_SESSION_LATE_2a44";
  const mutations = [
    {
      name: "issue", start: () => "issueToken()", loadingKey: "token.issuing",
      match: (pathname, options) => pathname === "/api/execute" && bodyOf({ options }).command === "mcp-token.issue",
      payload: () => ({ ok: true, result: { key: OLD_SECRET } }),
      setup: (s) => {
        s.el("#token-account").value = "owner-a";
        s.el("#token-scope").value = "mcp:use";
        s.el("#token-expires").value = "30d";
      },
    },
    {
      name: "revoke", start: () => 'revokeToken("tok-a")', loadingKey: "token.revoking",
      match: (pathname, options) => pathname === "/api/execute" && bodyOf({ options }).command === "mcp-token.revoke",
      payload: () => ({ ok: true, result: {} }),
    },
    {
      name: "configure", start: () => 'configureMcpService("tok-a")', loadingKey: "token.configuring",
      match: (pathname, options) => pathname === "/api/mcp-service" && String(options.method || "").toUpperCase() === "POST" && bodyOf({ options }).key_id === "tok-a",
      payload: () => mcpSnapshot("tok-old-outcome"),
    },
    {
      name: "disable", start: () => "disableMcpService()", loadingKey: "token.disabling",
      match: (pathname, options) => pathname === "/api/mcp-service" && String(options.method || "").toUpperCase() === "POST" && bodyOf({ options }).key_id === null,
      payload: () => mcpSnapshot("", false),
    },
  ];
  for (const mode of ["late success", "late error"]) {
    for (const mutation of mutations) {
      const label = `${mutation.name} ${mode}`;
      const s = createStudio();
      const op = s.deferred(label);
      s.apiInterceptor = (pathname, options = {}) => mutation.match(pathname, options) ? op.promise : undefined;
      seedOwner(s);
      if (mutation.setup) mutation.setup(s);
      const opPromise = s.run(mutation.start());
      await settle();
      assert.equal(s.state.tokenDetail?.key, mutation.loadingKey, `${label}: loading copy set`);
      assert.ok(s.el("#token-detail").textContent.includes("正在"), `${label}: Chinese loading is visible`);
      const oldEpoch = s.state.sessionEpoch;

      const logoutOp = s.run("logout()");
      await logoutOp;
      await settle();
      assert.notEqual(s.state.sessionEpoch, oldEpoch, `${label}: logout changed generation`);
      assert.equal(s.state.account, null);

      await loginAs(s, "owner-b", "owner", "session-owner-b");
      const newEpoch = s.state.sessionEpoch;
      const newOpSeq = s.state.tokenOpSeq;
      s.defaultMcp = mcpSnapshot("tok-owner-b");
      const newLoad = s.run("loadTokens()");
      await settle();
      const newTokenRequest = takeRpc(s, "tokens");
      const seqWithNewRequest = s.state.tokensLoadSeq;
      assert.equal(newTokenRequest.settled, false, `${label}: new owner token request is pending`);

      if (mode === "late success") op.resolve(mutation.payload());
      else op.reject(Object.assign(new Error("late old error"), { code: "late_old_error" }));
      await opPromise;
      await settle();

      assert.equal(s.state.sessionEpoch, newEpoch, `${label}: old response cannot alter session epoch`);
      assert.equal(s.state.tokenOpSeq, newOpSeq, `${label}: old response cannot alter current operation epoch`);
      assert.equal(s.state.tokensLoadSeq, seqWithNewRequest, `${label}: old response cannot supersede the new owner's token load`);
      assert.equal(newTokenRequest.settled, false, `${label}: new owner request is still pending, not lost`);
      assert.equal(s.state.tokenDetail, null, `${label}: old loading/success/error detail is cleared`);
      assert.equal(s.el("#token-detail").hidden, true);
      assert.equal(s.el("#token-detail").textContent, "");
      assert.equal(s.el("#token-client-config").hidden, true);
      assert.equal(s.el("#token-client-config-text").textContent, "");
      assert.equal(s.state.tokensLoaded, false, `${label}: new owner's rows are not declared loaded`);
      assert.equal(s.state.keys.length, 0, `${label}: old response wrote no token rows`);
      assert.equal(s.state.mcpService, null, `${label}: old response wrote no MCP snapshot`);
      assert.equal(s.state.mcpServiceError, null);
      if (mode === "late success") assertNoSecret(s, OLD_SECRET, label);
      assert.ok(!s.el("#token-detail").textContent.includes("late_old_error"), `${label}: no stale error text`);

      newTokenRequest.resolve({ keys: [tokenRow("tok-owner-b", "owner-b")] });
      await newLoad;
      await settle();
      assert.deepEqual(plain(s.state.keys.map((row) => row.key_id)), ["tok-owner-b"], `${label}: current owner's list arrives normally`);
      assert.ok(s.el("#token-rows").innerHTML.includes("tok-owner-b"));
      assert.ok(!s.el("#token-rows").innerHTML.includes("tok-owner-a"));
      assert.equal(s.el("#token-detail").hidden, true, `${label}: no stale detail after the real list resolves`);
      if (mode === "late success") assertNoSecret(s, OLD_SECRET, label + " after recovery");
    }
  }
}

// 3. A profile response that demotes the current owner must close the gate
//    synchronously (rows, cache, config, one-time detail), invalidate older
//    profile/token responses, and never let a late owner response re-promote.
async function testProfileDemotionFailsClosedAndStaleProfilesCannotPromote() {
  const s = createStudio();
  seedOwner(s, { profileVisible: false });
  s.defaultMcp = mcpSnapshot("tok-owner-a");
  s.run("syncTokenOwnerGate()"); // proves an owner gate lets rows/config be rendered
  s.state.keys = [tokenRow("tok-owner-a")];
  s.state.tokensLoaded = true;
  s.state.mcpService = mcpSnapshot("tok-owner-a");
  s.run("renderTokenRows(); renderMcpServiceState();");
  s.run('renderMcpClientConfig("one-time-old-secret", null)');
  s.state.tokenDetail = { key: "token.revoked", params: { keyId: "tok-owner-a" } };
  s.run("renderTokenDetail()");
  assert.equal(s.el("#token-client-config").hidden, false);
  assert.ok(s.el("#token-client-config-text").textContent.includes("one-time-old-secret"));
  assert.ok(s.el("#token-rows").innerHTML.includes("tok-owner-a"));
  assert.equal(s.el("#token-issue-form").hidden, false);

  // P1 (old owner), T1 (old token read), P2 (current demotion) are all live.
  const oldProfile = s.run("loadProfile()");
  await settle();
  const p1 = takeRpc(s, "profile");
  const oldTokens = s.run("loadTokens()");
  await settle();
  const t1 = takeRpc(s, "tokens");
  const demotingProfile = s.run("loadProfile()");
  await settle();
  const p2 = takeRpc(s, "profile");
  p2.resolve(profileDoc("owner-a", "agent"));
  await demotingProfile;
  await settle();

  assert.equal(s.state.account.role, "agent", "demotion immediately updates the current role");
  assert.equal(s.state.profile.role, "agent");
  assert.deepEqual(plain(s.state.keys), []);
  assert.equal(s.state.tokensLoaded, false);
  assert.equal(s.state.tokenListError, null);
  assert.equal(s.state.mcpService, null);
  assert.equal(s.state.mcpServiceError, null);
  assert.equal(s.state.tokenDetail, null);
  assert.equal(s.el("#token-client-config").hidden, true, "demotion hides config immediately");
  assert.equal(s.el("#token-client-config-text").textContent, "");
  assert.equal(s.el("#token-detail").hidden, true);
  assert.equal(s.el("#token-detail").textContent, "");
  assert.equal(s.el("#token-rows").innerHTML, "");
  assert.equal(s.el("#mcp-service-card").hidden, true);
  assert.equal(s.el("#mcp-service-disable").hidden, true);
  assert.equal(s.el("#token-issue-form").hidden, true);
  assert.equal(s.el("#token-issue").hidden, true);
  assert.equal(s.el("#refresh-tokens").disabled, true);
  assert.equal(s.el("#token-show-revoked").disabled, true);
  assert.equal(s.el("#token-status").dataset.ownerGate, "1");
  assert.ok(s.el("#token-status").textContent.includes("仅根所有者"));
  assert.ok(!s.el("#token-status").textContent.includes("Loading"));

  // P1 (older owner profile) must not restore any owner authority or rows.
  p1.resolve(profileDoc("owner-a", "owner"));
  await oldProfile;
  await settle();
  assert.equal(s.state.account.role, "agent", "stale owner profile cannot re-promote the account");
  assert.equal(s.state.profile.role, "agent", "stale owner profile cannot replace the demoted profile");
  assert.deepEqual(plain(s.state.keys), []);
  assert.equal(s.state.tokensLoaded, false);
  assert.equal(s.el("#token-rows").innerHTML, "");
  assert.equal(s.el("#token-client-config").hidden, true);
  assert.equal(s.el("#token-client-config-text").textContent, "");
  assert.equal(s.el("#token-status").dataset.ownerGate, "1");
  assert.ok(s.el("#token-status").textContent.includes("仅根所有者"));

  // T1 (issued while still owner) must not restore token rows, config, state.
  t1.resolve({ keys: [tokenRow("tok-owner-a")] });
  await oldTokens;
  await settle();
  assert.deepEqual(plain(s.state.keys), [], "stale token list is dropped after demotion");
  assert.equal(s.state.tokensLoaded, false);
  assert.equal(s.state.mcpService, null);
  assert.equal(s.el("#token-rows").innerHTML, "");
  assert.equal(s.el("#token-status").dataset.ownerGate, "1");
  assert.equal(s.el("#token-status").hidden, false);
  assert.equal(s.el("#token-client-config").hidden, true);

  // Cross-session: old owner's still-live profile/token responses arrive after
  // login as a different (non-owner) principal. Fresh studio, same real code.
  const c = createStudio();
  seedOwner(c, { profileVisible: false });
  const oldSessionProfile = c.run("loadProfile()");
  await settle();
  const cp = takeRpc(c, "profile");
  const oldSessionTokens = c.run("loadTokens()");
  await settle();
  const ct = takeRpc(c, "tokens");
  await c.run("logout()");
  await settle();
  await loginAs(c, "agent-b", "agent", "session-agent-b");
  const epochAfterLogin = c.state.sessionEpoch;
  // The new session's own profile response is also non-owner.
  const currentProfile = c.run("loadProfile()");
  await settle();
  const cnp = takeRpc(c, "profile");
  cnp.resolve(profileDoc("agent-b", "agent"));
  await currentProfile;
  await settle();
  assert.equal(c.el("#token-status").dataset.ownerGate, "1");
  // Now the old-session owner profile and token response arrive.
  cp.resolve(profileDoc("owner-a", "owner"));
  ct.resolve({ keys: [tokenRow("tok-owner-a")] });
  await oldSessionProfile;
  await oldSessionTokens;
  await settle();
  assert.equal(c.state.sessionEpoch, epochAfterLogin);
  assert.equal(c.state.account.username, "agent-b");
  assert.equal(c.state.account.role, "agent", "cross-session old owner profile cannot elevate the new account");
  assert.equal(c.state.profile.role, "agent");
  assert.deepEqual(plain(c.state.keys), []);
  assert.equal(c.state.tokensLoaded, false);
  assert.equal(c.el("#token-rows").innerHTML, "");
  assert.equal(c.el("#token-client-config").hidden, true);
  assert.equal(c.el("#token-status").dataset.ownerGate, "1");
  assert.ok(c.el("#token-status").textContent.includes("仅根所有者"));
  assert.equal(c.el("#token-status").hidden, false);
}

// Normal owner language refresh: the token list response that is currently
// loading must still complete; the profile refresh must not invalidate it.
async function testOwnerLanguageRefreshKeepsNewRequests() {
  const s = createStudio();
  seedOwner(s); // profile page visible: the real language handler will reload
  s.defaultMcp = mcpSnapshot("tok-owner-b");
  s.switchLanguage("en");
  await settle();
  assert.equal(s.state.account.role, "owner");
  const p = takeRpc(s, "profile");
  const t = takeRpc(s, "tokens");
  const seqAfterSwitch = s.state.tokensLoadSeq;
  t.resolve({ keys: [tokenRow("tok-owner-b", "owner-b")] });
  await settle();
  p.resolve(profileDoc("owner-a", "owner"));
  await settle();
  assert.equal(s.state.profileLoadSeq > 0, true);
  assert.equal(s.state.tokensLoadSeq, seqAfterSwitch, "the current owner token load was not superseded by the profile refresh");
  assert.equal(s.state.account.role, "owner");
  assert.equal(s.state.profile.role, "owner");
  assert.equal(s.state.tokensLoaded, true);
  assert.ok(s.el("#token-rows").innerHTML.includes("tok-owner-b"));
  assert.equal(s.el("#token-issue-form").hidden, false);
  assert.ok(s.el("#mcp-service-state").textContent.includes("MCP service is enabled and using token tok-owner-b."));
  assert.ok(s.el("#profile-rows").innerHTML.includes("Username"));
}

function mcpDeferredInterceptor(s) {
  const queue = [];
  s.apiInterceptor = (pathname, options = {}) => {
    if (pathname === "/api/mcp-service" && String(options.method || "GET").toUpperCase() === "GET") {
      const d = s.deferred("mcp GET");
      queue.push(d);
      return d.promise;
    }
    return undefined;
  };
  return queue;
}

// 4a. MCP failure is cached in structured form. Language switch must show the
// error (or loading) in the new language immediately, not stick on loading,
// and a retry must clear both the error and the loading text.
async function testMcpFailureFollowsLanguageAndRetryCompletes() {
  const s = createStudio();
  seedOwner(s, { profileVisible: false });
  const mcpQueue = mcpDeferredInterceptor(s);
  const first = s.run("loadTokens()");
  await settle();
  takeRpc(s, "tokens").resolve({ keys: [tokenRow("tok-a")] });
  await settle();
  assert.equal(mcpQueue.length, 1, "successful token list requests MCP status");
  assert.ok(s.el("#mcp-service-state").textContent.includes("正在读取 MCP 服务状态"));
  s.switchLanguage("en");
  assert.equal(s.el("#mcp-service-state").textContent, "Loading MCP service status…", "cached loading switches language without a network round trip");
  assert.doesNotMatch(s.el("#mcp-service-state").textContent, CJK);

  mcpQueue[0].reject(Object.assign(new Error("service down"), { code: "mcp_unavailable" }));
  await first;
  await settle();
  assert.equal(s.state.mcpServiceError.code, "mcp_unavailable");
  assert.ok(s.state.mcpServiceError.message.includes("service down"));
  assert.ok(s.el("#mcp-service-state").textContent.includes("Could not load MCP service status:"));
  assert.ok(s.el("#mcp-service-state").textContent.includes("mcp_unavailable: service down"));
  assert.doesNotMatch(s.el("#mcp-service-state").textContent, CJK);
  assert.equal(s.el("#mcp-service-state").textContent.includes("Loading MCP service status"), false);
  assert.equal(s.el("#mcp-service-url").textContent, "");
  assert.equal(s.el("#mcp-service-disable").hidden, true);

  s.switchLanguage("zh");
  assert.ok(s.el("#mcp-service-state").textContent.includes("无法读取 MCP 服务状态"));
  assert.ok(!s.el("#mcp-service-state").textContent.includes("正在读取"));
  assert.equal(s.el("#mcp-service-state").textContent.includes("Could not load"), false);
  s.switchLanguage("en");
  assert.ok(s.el("#mcp-service-state").textContent.includes("Could not load MCP service status:"));
  assert.equal(s.state.mcpServiceError.code, "mcp_unavailable", "structured error cache survives language switches");

  // Retry in the current (English) language: loading is visible, then success.
  s.defaultMcp = mcpSnapshot("tok-a");
  const retry = s.run("loadTokens()");
  await settle();
  takeRpc(s, "tokens").resolve({ keys: [tokenRow("tok-a")] });
  await settle();
  assert.equal(mcpQueue.length, 2, "retry requested fresh MCP status");
  assert.equal(s.state.mcpServiceError, null, "retry clears the cached failure");
  assert.equal(s.el("#mcp-service-state").textContent, "Loading MCP service status…");
  assert.doesNotMatch(s.el("#mcp-service-state").textContent, CJK);
  mcpQueue[1].resolve(mcpSnapshot("tok-a"));
  await retry;
  await settle();
  assert.equal(s.state.mcpServiceError, null);
  assert.ok(s.el("#mcp-service-state").textContent.includes("MCP service is enabled and using token tok-a."));
  assert.doesNotMatch(s.el("#mcp-service-state").textContent, CJK);
  assert.equal(s.el("#mcp-service-disable").hidden, false);
}

// 4b. Language switch with the profile page visible starts refresh requests.
// It must synchronously keep the current-language failure while refreshing, and
// after those responses arrive it must reach loading and then the retry result,
// never permanently sticking at loading or showing the previous language.
async function testVisibleProfileLanguageRefreshRetriesMcpState() {
  const s = createStudio();
  seedOwner(s); // page-profile visible
  const mcpQueue = mcpDeferredInterceptor(s);
  const first = s.run("loadTokens()");
  await settle();
  takeRpc(s, "tokens").resolve({ keys: [tokenRow("tok-a")] });
  await settle();
  assert.equal(mcpQueue.length, 1);
  mcpQueue[0].reject(Object.assign(new Error("service down"), { code: "mcp_unavailable" }));
  await first;
  await settle();
  assert.ok(s.el("#mcp-service-state").textContent.includes("无法读取 MCP 服务状态"));
  assert.equal(s.state.mcpServiceError.code, "mcp_unavailable");

  s.switchLanguage("en");
  // Sync render from structured cache, before awaiting anything:
  assert.ok(s.el("#mcp-service-state").textContent.includes("Could not load MCP service status:"), "cached failure rendered in English synchronously");
  assert.doesNotMatch(s.el("#mcp-service-state").textContent, CJK);
  assert.equal(s.el("#mcp-service-state").textContent.includes("Loading MCP service status"), false);
  await settle();
  const p = takeRpc(s, "profile");
  const t = takeRpc(s, "tokens");
  p.resolve(profileDoc("owner-a", "owner"));
  await settle();
  t.resolve({ keys: [tokenRow("tok-a")] });
  await settle();
  assert.equal(mcpQueue.length, 2, "the language-triggered token refresh fetched fresh MCP status");
  assert.equal(s.el("#mcp-service-state").textContent, "Loading MCP service status…");
  assert.doesNotMatch(s.el("#mcp-service-state").textContent, CJK);
  mcpQueue[1].reject(Object.assign(new Error("still down"), { code: "mcp_unavailable" }));
  await settle();
  await until(() => s.el("#mcp-service-state").textContent.includes("Could not load MCP service status:"), "English MCP error after refresh");
  assert.equal(s.state.mcpServiceError.code, "mcp_unavailable");
  assert.equal(s.el("#mcp-service-state").textContent.includes("Loading MCP service status"), false);
  assert.doesNotMatch(s.el("#mcp-service-state").textContent, CJK);

  s.el("#page-profile").hidden = true;
  s.switchLanguage("zh");
  assert.ok(s.el("#mcp-service-state").textContent.includes("无法读取 MCP 服务状态"));
  assert.doesNotMatch(s.el("#mcp-service-state").textContent, /Could not load/);
  // Retry after switching back to Chinese must complete in Chinese.
  s.apiInterceptor = null;
  s.defaultMcp = mcpSnapshot("tok-a");
  const retry = s.run("loadTokens()");
  await settle();
  takeRpc(s, "tokens").resolve({ keys: [tokenRow("tok-a")] });
  await retry;
  await settle();
  assert.equal(mcpQueue.length, 2, "default MCP response resolves synchronously on this retry");
  assert.ok(s.el("#mcp-service-state").textContent.includes("MCP 服务已启用，正在使用令牌 tok-a。"));
  assert.equal(s.el("#mcp-service-state").textContent.includes("Loading"), false);
}

// 5. Structured transient messages: token configure notice succeeds/fails and
// switches language after the fact without storing translated text or secrets.
async function testTokenOperationNoticesFollowLanguage() {
  const s = createStudio();
  seedOwner(s, { profileVisible: false });
  const op = s.deferred("configure notice");
  s.apiInterceptor = (pathname, options = {}) => {
    if (pathname === "/api/mcp-service" && String(options.method || "").toUpperCase() === "POST") return op.promise;
    return undefined;
  };
  const configure = s.run('configureMcpService("tok-a")');
  await settle();
  assert.equal(s.state.tokenDetail.key, "token.configuring");
  assert.ok(s.el("#token-detail").textContent.includes("正在配置 MCP 服务"));
  s.switchLanguage("en");
  assert.ok(s.el("#token-detail").textContent.includes("configuring MCP service"));
  assert.doesNotMatch(s.el("#token-detail").textContent, CJK);
  op.resolve(mcpSnapshot("tok-a"));
  await configure;
  await settle();
  assert.equal(s.state.tokenDetail.key, "token.configured");
  assert.equal(s.el("#token-detail").textContent, "Token tok-a is now the MCP service token.");
  s.switchLanguage("zh");
  assert.equal(s.el("#token-detail").textContent, "已将令牌 tok-a 设为 MCP 服务令牌。");
  s.switchLanguage("en");
  assert.equal(s.el("#token-detail").textContent, "Token tok-a is now the MCP service token.");
  // The cache holds only the key and parameter, never a frozen translation.
  assert.deepEqual(JSON.parse(JSON.stringify(s.state.tokenDetail)), { key: "token.configured", params: { keyId: "tok-a" } });
  assert.ok(!JSON.stringify(s.state).includes("is now the MCP service token"));
  assert.ok(!JSON.stringify(s.state).includes("设为 MCP 服务令牌"));

  // Failure: known code uses the localized friendly sentence; switch shows it.
  const failed = s.deferred("configure failure");
  s.apiInterceptor = (pathname, options = {}) => {
    if (pathname === "/api/mcp-service" && String(options.method || "").toUpperCase() === "POST") return failed.promise;
    return undefined;
  };
  const failOp = s.run('configureMcpService("tok-b")');
  await settle();
  assert.ok(s.el("#token-detail").textContent.includes("configuring MCP service"));
  failed.reject(Object.assign(new Error("no permission"), { code: "forbidden" }));
  await failOp;
  await settle();
  assert.equal(s.state.tokenDetail.key, "error");
  assert.equal(s.el("#token-detail").textContent, "forbidden: no permission");
  s.switchLanguage("zh");
  assert.equal(s.el("#token-detail").textContent, "当前账户没有执行此操作的权限。");
  s.switchLanguage("en");
  assert.equal(s.el("#token-detail").textContent, "forbidden: no permission");
}

async function testAccountNoticesAndProfileValidationFollowLanguage() {
  const s = createStudio();
  seedOwner(s, { profileVisible: false });
  const commandQueue = [];
  s.apiInterceptor = (pathname, options = {}) => {
    if (pathname === "/api/execute" && bodyOf({ options }).command === "account.disable") {
      const d = s.deferred("account disable");
      commandQueue.push(d);
      return d.promise;
    }
    return undefined;
  };
  const action = s.run('accountAction("disable", "ops-agent")');
  await settle();
  assert.equal(commandQueue.length, 1);
  assert.equal(s.state.accountDetail.key, "account.actionLoading");
  assert.equal(s.el("#account-detail").textContent, "正在禁用账户 ops-agent…");
  s.switchLanguage("en");
  assert.equal(s.el("#account-detail").textContent, "Disable ops-agent ...");
  commandQueue[0].resolve({ ok: true, result: {} });
  await settle();
  const accountsRpc = takeRpc(s, "accounts");
  accountsRpc.resolve({ accounts: [{ username: "ops-agent", role: "agent", status: "disabled", locked: false, created_at: "2026-02-03T04:05:06Z" }] });
  await action;
  await settle();
  assert.equal(s.state.accountDetail.key, "account.actionDone");
  assert.equal(s.el("#account-detail").textContent, "Disable account: ops-agent");
  s.switchLanguage("zh");
  assert.equal(s.el("#account-detail").textContent, "已禁用账户：ops-agent");
  // Account rows also follow the language, not just the detail line.
  assert.ok(s.el("#account-rows").innerHTML.includes("已禁用"));
  s.switchLanguage("en");
  assert.equal(s.el("#account-detail").textContent, "Disable account: ops-agent");
  assert.ok(s.el("#account-rows").innerHTML.includes("Disabled"));
  assert.ok(!JSON.stringify(s.state).includes("Disable account: ops-agent"));

  // Failure result is also localized from the structured error, both ways.
  const failedCommand = s.deferred("account failure");
  s.apiInterceptor = (pathname, options = {}) => {
    if (pathname === "/api/execute" && bodyOf({ options }).command === "account.disable") return failedCommand.promise;
    return undefined;
  };
  const failAction = s.run('accountAction("disable", "ops-agent")');
  await settle();
  failedCommand.resolve({ ok: false, error: { code: "forbidden", message: "denied" } });
  await failAction;
  await settle();
  assert.equal(s.state.accountDetail.key, "error");
  assert.equal(s.el("#account-detail").textContent, "forbidden: denied");
  s.switchLanguage("zh");
  assert.equal(s.el("#account-detail").textContent, "当前账户没有执行此操作的权限。");
  s.switchLanguage("en");
  assert.equal(s.el("#account-detail").textContent, "forbidden: denied");

  // Profile validation notice: the real changePassword handler sets the
  // structured key, and the real language handler translates the cached key.
  s.switchLanguage("zh");
  s.el("#profile-current-password").value = "";
  s.el("#profile-new-password").value = "";
  s.el("#profile-new-password-repeat").value = "";
  await s.run("changePassword({ preventDefault() {} })");
  assert.equal(s.state.profileNotice.key, "profile.currentRequired");
  assert.equal(s.el("#profile-message").textContent, "请输入当前密码（初始密码）。");
  s.switchLanguage("zh");
  assert.equal(s.el("#profile-message").textContent, "请输入当前密码（初始密码）。");
  s.el("#page-profile").hidden = true;
  s.switchLanguage("en");
  assert.equal(s.el("#profile-message").textContent, "Enter the current password.");
  s.switchLanguage("zh");
  assert.equal(s.el("#profile-message").textContent, "请输入当前密码（初始密码）。");
}

// 6. A one-time secret is deliberately not a cacheable notice. A language
// switch clears it rather than re-rendering/translating it, and it must not be
// copied into state, storage, RPC arguments, or API requests.
async function testOneTimeSecretsAreClearedOnLanguageSwitch() {
  const s = createStudio();
  const SECRET = "opk_live_LANGUAGE_SWITCH_SECRET_bb31";
  seedOwner(s, { profileVisible: false });
  const op = s.deferred("issue for language switch");
  s.apiInterceptor = (pathname, options = {}) => {
    if (pathname === "/api/execute" && commandOf({ options }) === "mcp-token.issue") return op.promise;
    return undefined;
  };
  s.el("#token-account").value = "owner-a";
  s.el("#token-scope").value = "mcp:use";
  s.el("#token-expires").value = "30d";
  const issue = s.run("issueToken()");
  await settle();
  op.resolve({ ok: true, result: { key: SECRET } });
  await settle();
  takeRpc(s, "tokens").resolve({ keys: [tokenRow("tok-a")] });
  await issue;
  await settle();
  assert.ok(!s.el("#token-detail").textContent.includes(SECRET), "no duplicate secret outside client config");
  assert.ok(s.el("#token-client-config-text").textContent.includes(SECRET));
  assert.equal(s.state.tokenDetail.ephemeral, true);

  s.switchLanguage("en");
  assert.equal(s.state.tokenDetail, null, "the one-time secret notice is cleared, not localized");
  assert.equal(s.el("#token-detail").hidden, true);
  assert.equal(s.el("#token-detail").textContent, "");
  assert.equal(s.el("#token-client-config").hidden, true);
  assert.equal(s.el("#token-client-config-text").textContent, "");
  assertNoSecret(s, SECRET, "after language switch");
  s.switchLanguage("zh");
  assert.equal(s.el("#token-detail").hidden, true);
  assert.equal(s.el("#token-detail").textContent, "");
  assert.equal(s.el("#token-client-config").hidden, true);
  assertNoSecret(s, SECRET, "after switching back");
}

// Boot's auth.profile lookup is also session scoped. A login that lands while
// the saved-token profile request is pending must not let its old role take over.
async function testBootProfileLookupIsSessionScoped() {
  const s = createStudio();
  s.state.token = "session-owner-a";
  const boot = s.run("main()");
  await settle();
  const oldProfile = takeRpc(s, "profile");
  await loginAs(s, "agent-b", "user", "session-agent-b");
  oldProfile.resolve(profileDoc("owner-a", "owner"));
  await boot;
  await settle();
  assert.equal(s.state.account.username, "agent-b");
  assert.equal(s.state.account.role, "user");
  assert.equal(s.state.token, "session-agent-b");
  assert.equal(s.run("canManageAccounts()"), false);
  assert.equal(s.el("#token-status").dataset.ownerGate, undefined,
    "the stale boot profile must not run the gate against the new account");

  // A non-owner boot profile passes through the owner gate immediately, even
  // when the first route is not the profile page.
  const t = createStudio();
  t.state.token = "session-agent-c";
  const bootNonOwner = t.run("main()");
  await settle();
  takeRpc(t, "profile").resolve(profileDoc("agent-c", "user"));
  await bootNonOwner;
  await settle();
  assert.equal(t.state.account.role, "user");
  assert.equal(t.run("canManageAccounts()"), false);
  assert.equal(t.el("#token-status").dataset.ownerGate, "1");
  assert.equal(t.el("#mcp-service-card").hidden, true);
  assert.equal(t.el("#token-issue-form").hidden, true);
  assert.equal(t.el("#refresh-tokens").disabled, true);

  // An owner boot profile may use owner controls without first visiting profile.
  const o = createStudio();
  o.state.token = "session-owner-d";
  const bootOwner = o.run("main()");
  await settle();
  takeRpc(o, "profile").resolve(profileDoc("owner-d", "owner"));
  await bootOwner;
  await settle();
  assert.equal(o.state.account.role, "owner");
  assert.equal(o.el("#token-status").dataset.ownerGate, undefined);
  assert.equal(o.el("#mcp-service-card").hidden, false);
}


function testAccountRow(username, role = "agent", status = "active") {
  return {
    username,
    role,
    status,
    locked: false,
    created_at: "2026-02-03T04:05:06Z",
  };
}

function accountPasswordDocument(name, secret) {
  return {
    ok: true,
    result: {},
    console: { stderr: `new one-time password for '${name}': ${secret}\n` },
  };
}

// 11. Demotion retires both account reads and writes and immediately removes
// every owner-only control plus any displayed one-time password from the DOM.
async function testAccountDemotionClearsAuthorityAndRenderedPassword() {
  const s = createStudio();
  seedOwner(s, { profileVisible: false });
  const SHOWN_SECRET = "Temp-OWNER-VISIBLE-PASSWORD-3f1c";
  const LATE_SECRET = "Temp-DEMOTED-LATE-PASSWORD-83ad";
  const initialList = s.run("loadAccounts()");
  await settle();
  takeRpc(s, "accounts").resolve({
    accounts: [testAccountRow("owner-a", "owner"), testAccountRow("ops-agent")],
  });
  await initialList;
  await settle();
  assert.equal(s.state.accountsLoaded, true);
  assert.ok(s.el("#account-rows").innerHTML.includes('data-reset-password="ops-agent"'));
  assert.ok(s.el("#account-rows").innerHTML.includes('data-account-action="disable"'));
  assert.equal(s.el("#account-create-form").hidden, false);
  assert.equal(s.el("#page-accounts thead th:last-child").hidden, false);

  let pending = s.deferred("owner self reset visible receipt");
  s.apiInterceptor = (pathname, options = {}) => {
    if (pathname === "/api/execute" && commandOf({ options }) === "account.reset") return pending.promise;
    return undefined;
  };
  const selfReset = s.run('resetAccount("owner-a")');
  await settle();
  pending.resolve(accountPasswordDocument("owner-a", SHOWN_SECRET));
  await selfReset;
  await settle();
  assert.equal(s.state.accountDetail.ephemeral, true);
  assert.equal(s.el("#account-detail").hidden, false);
  assert.ok(s.el("#account-detail").textContent.includes(SHOWN_SECRET));

  pending = s.deferred("pending reset before demotion");
  const resetting = s.run('resetAccount("ops-agent")');
  await settle();
  assert.equal(s.state.accountDetail.key, "account.resetting");
  const staleList = s.run("loadAccounts()");
  await settle();
  const staleListReq = takeRpc(s, "accounts");
  const demote = s.run("loadProfile()");
  await settle();
  takeRpc(s, "profile").resolve(profileDoc("owner-a", "agent"));
  await demote;
  await settle();

  assert.equal(s.state.account.role, "agent");
  assert.equal(s.state.profile.role, "agent");
  assert.deepEqual(plain(s.state.accounts), []);
  assert.equal(s.state.accountsLoaded, false);
  assert.equal(s.state.accountListError, null);
  assert.equal(s.state.accountDetail, null);
  assert.equal(s.el("#account-detail").hidden, true);
  assert.equal(s.el("#account-detail").textContent, "");
  assert.equal(s.el("#account-rows").innerHTML, "");
  assert.equal(s.el("#account-create-form").hidden, true);
  assert.equal(s.el("#page-accounts thead th:last-child").hidden, true);
  assert.equal(s.el("#account-status").hidden, true);
  assert.equal(s.el("#account-status").textContent, "");
  assertNoSecret(s, SHOWN_SECRET, "existing account password after demotion");

  const retiredOp = s.state.accountOpSeq;
  const retiredRead = s.state.accountsLoadSeq;
  staleListReq.resolve({
    accounts: [testAccountRow("owner-a", "owner"), testAccountRow("stale-agent")],
  });
  await staleList;
  await settle();
  assert.deepEqual(plain(s.state.accounts), [], "stale owner account.list is dropped after demotion");
  assert.equal(s.state.accountsLoaded, false);
  assert.equal(s.el("#account-rows").innerHTML, "");
  assert.equal(s.state.accountOpSeq, retiredOp);
  assert.equal(s.state.accountsLoadSeq, retiredRead);

  pending.resolve(accountPasswordDocument("ops-agent", LATE_SECRET));
  await resetting;
  await settle();
  assert.equal(s.state.accountDetail, null);
  assert.equal(s.el("#account-detail").hidden, true);
  assert.equal(s.el("#account-detail").textContent, "");
  assert.equal(s.el("#account-rows").innerHTML, "");
  assert.equal(s.pending.accounts.length, 0, "late reset success must not start an account refresh");
  assert.equal(s.state.accountOpSeq, retiredOp);
  assert.equal(s.state.accountsLoadSeq, retiredRead);
  assertNoSecret(s, LATE_SECRET, "late reset receipt after demotion");
}

// 12. Non-owner handlers fail closed before confirmation, error text, or API.
async function testNonOwnerAccountMutationsAreRejectedAtEntry() {
  for (const role of ["admin", "agent"]) {
    const s = createStudio();
    s.state.token = "session-nonowner";
    s.state.account = { username: `${role}-a`, role };
    s.state.accounts = [testAccountRow("owner-a", "owner")];
    s.state.accountsLoaded = true;
    s.state.accountDetail = { key: "account.actionDone", params: { action: "disable", name: "owner-a" } };
    s.run("renderAccounts(); renderAccountDetail();");
    let confirms = 0;
    const originalConfirm = s.sandbox.confirm;
    s.sandbox.confirm = () => { confirms += 1; return true; };
    try {
      const apiBefore = s.apiCalls.length;
      const rpcBefore = s.rpcCalls.length;
      await s.run('accountAction("delete", "owner-a")');
      s.el("#account-name").value = "should-not-create";
      s.el("#account-role").value = "agent";
      await s.run("createAccount()");
      await s.run('resetAccount("owner-a")');
      await settle();
      assert.equal(s.apiCalls.length, apiBefore, `${role}: no owner account command sent`);
      assert.equal(s.rpcCalls.length, rpcBefore, `${role}: no account operation RPC sent`);
      assert.equal(confirms, 0, `${role}: confirmation prompts are never reached`);
      assert.equal(s.state.accountDetail, null);
      assert.equal(s.el("#account-detail").hidden, true);
      assert.equal(s.el("#account-detail").textContent, "");
      assert.deepEqual(plain(s.state.accounts), []);
      assert.equal(s.state.accountsLoaded, false);
      assert.equal(s.el("#account-rows").innerHTML, "");
      assert.equal(s.el("#account-create-form").hidden, true);
      assert.equal(s.el("#page-accounts thead th:last-child").hidden, true);
      assert.equal(s.state.account.role, role);
    } finally {
      s.sandbox.confirm = originalConfirm;
    }
  }
}

// 13. Every account write (success or rejection) is retired by the downgrade:
// no receipt/status/error, sequence bump, list refresh, or follow-up request.
async function testPendingAccountMutationsCannotCrossDemotion() {
  const cases = [
    {
      label: "account action",
      command: "account.disable",
      start: 'accountAction("disable", "ops-agent")',
      loading: "account.actionLoading",
    },
    {
      label: "create account",
      command: "account.create",
      setup(s) {
        s.el("#account-name").value = "late-account";
        s.el("#account-role").value = "agent";
      },
      start: "createAccount()",
      loading: "account.creating",
    },
    {
      label: "reset account",
      command: "account.reset",
      start: 'resetAccount("ops-agent")',
      loading: "account.resetting",
    },
  ];
  for (const mode of ["late success", "late error"]) {
    for (const item of cases) {
      const label = `${item.label} ${mode}`;
      const SECRET = `Temp-LATE-${mode === "late success" ? "SUCCESS" : "ERROR"}-${item.command.replace(".", "-")}-92ac`;
      const s = createStudio();
      seedOwner(s, { profileVisible: false });
      const pending = s.deferred(label);
      s.apiInterceptor = (pathname, options = {}) => {
        if (pathname === "/api/execute" && commandOf({ options }) === item.command) return pending.promise;
        return undefined;
      };
      if (item.setup) item.setup(s);
      const running = s.run(item.start);
      await settle();
      assert.equal(s.state.accountDetail?.key, item.loading, `${label}: pending state visible`);
      assert.equal(s.el("#account-detail").hidden, false);
      const demote = s.run("loadProfile()");
      await settle();
      takeRpc(s, "profile").resolve(profileDoc("owner-a", "agent"));
      await demote;
      await settle();
      assert.equal(s.state.account.role, "agent");
      const retiredOp = s.state.accountOpSeq;
      const retiredRead = s.state.accountsLoadSeq;
      const apiAfterDemotion = s.apiCalls.length;
      assert.equal(s.state.accountDetail, null, `${label}: demotion cleared pending detail`);
      assert.equal(s.el("#account-detail").hidden, true);
      assert.equal(s.el("#account-detail").textContent, "");
      assert.equal(s.el("#account-rows").innerHTML, "");
      assert.equal(s.state.accountsLoaded, false);

      if (mode === "late success") {
        let payload = { ok: true, result: {} };
        if (item.command === "account.create") payload = accountPasswordDocument("late-account", SECRET);
        else if (item.command === "account.reset") payload = accountPasswordDocument("ops-agent", SECRET);
        pending.resolve(payload);
      } else {
        pending.reject(Object.assign(new Error("late account error"), { code: "late_account_error" }));
      }
      await running;
      await settle();

      assert.equal(s.state.accountOpSeq, retiredOp, `${label}: retired operation sequence unchanged`);
      assert.equal(s.state.accountsLoadSeq, retiredRead, `${label}: retired read sequence unchanged`);
      assert.equal(s.apiCalls.length, apiAfterDemotion, `${label}: no follow-up owner request`);
      assert.equal(s.pending.accounts.length, 0, `${label}: no account list requested by stale response`);
      assert.equal(s.state.accountDetail, null, `${label}: no stale status or error written`);
      assert.equal(s.el("#account-detail").hidden, true);
      assert.equal(s.el("#account-detail").textContent, "");
      assert.equal(s.el("#account-status").hidden, true);
      assert.equal(s.el("#account-status").textContent, "");
      assert.deepEqual(plain(s.state.accounts), []);
      assert.equal(s.state.accountsLoaded, false);
      if (mode === "late success") assertNoSecret(s, SECRET, label);
      assert.ok(!s.el("#account-detail").textContent.includes("late account error"), `${label}: no stale error text`);
    }
  }
}

// 14. Logout/login retires the old owner's account read and reset. A new owner
// can load rows and start a fresh reset while the old response is still live.
async function testAccountResponsesCannotCrossNewOwnerSession() {
  const s = createStudio();
  seedOwner(s, { profileVisible: false });
  const OLD_SECRET = "Temp-OLD-SESSION-PASSWORD-5d9e";
  const NEW_SECRET = "Temp-NEW-OWNER-PASSWORD-1a77";
  let currentReset = s.deferred("old owner reset");
  s.apiInterceptor = (pathname, options = {}) => {
    if (pathname === "/api/execute" && commandOf({ options }) === "account.reset") return currentReset.promise;
    return undefined;
  };
  const oldReset = s.run('resetAccount("ops-agent")');
  await settle();
  assert.equal(s.state.accountDetail.key, "account.resetting");
  const oldList = s.run("loadAccounts()");
  await settle();
  const oldListReq = takeRpc(s, "accounts");
  await s.run("logout()");
  await settle();
  await loginAs(s, "owner-b", "owner", "session-owner-b");
  assert.equal(s.state.account.username, "owner-b");
  assert.equal(s.state.account.role, "owner");
  assert.deepEqual(plain(s.state.accounts), []);
  assert.equal(s.state.accountDetail, null);
  assert.equal(s.el("#account-detail").hidden, true);
  assert.equal(s.el("#account-detail").textContent, "");
  assert.equal(s.el("#account-rows").innerHTML, "");
  assert.equal(s.el("#account-create-form").hidden, true);

  const newList = s.run("loadAccounts()");
  await settle();
  const newListReq = takeRpc(s, "accounts");
  const newReadSeq = s.state.accountsLoadSeq;
  oldListReq.resolve({
    accounts: [testAccountRow("owner-a", "owner"), testAccountRow("stale-agent")],
  });
  await oldList;
  await settle();
  assert.deepEqual(plain(s.state.accounts), [], "old owner's account.list cannot populate the new session");
  assert.equal(s.state.accountsLoaded, false);
  assert.equal(s.state.accountsLoadSeq, newReadSeq, "old account.list cannot supersede the new owner read");
  assert.equal(newListReq.settled, false, "new owner's account.list remains pending");
  assert.equal(s.el("#account-rows").innerHTML, "");
  newListReq.resolve({
    accounts: [testAccountRow("owner-b", "owner"), testAccountRow("ops-agent")],
  });
  await newList;
  await settle();
  assert.ok(s.state.accounts.some((row) => row.username === "owner-b"));
  assert.ok(s.el("#account-rows").innerHTML.includes('data-account-action="disable"'));
  assert.equal(s.el("#account-create-form").hidden, false);

  const oldResetReq = currentReset;
  currentReset = s.deferred("new owner reset");
  const newReset = s.run('resetAccount("ops-agent")');
  await settle();
  assert.equal(s.state.accountDetail.key, "account.resetting");
  const epochAfterNewOwner = s.state.sessionEpoch;
  const opSeqWithNewReset = s.state.accountOpSeq;
  const readSeqAfterNewList = s.state.accountsLoadSeq;
  oldResetReq.resolve(accountPasswordDocument("ops-agent", OLD_SECRET));
  await oldReset;
  await settle();
  assert.equal(s.state.sessionEpoch, epochAfterNewOwner);
  assert.equal(s.state.accountOpSeq, opSeqWithNewReset, "old reset cannot supersede the new owner operation");
  assert.equal(s.state.accountsLoadSeq, readSeqAfterNewList);
  assert.equal(s.state.accountDetail.key, "account.resetting", "new owner's pending status is untouched");
  assert.equal(s.el("#account-detail").hidden, false);
  assert.ok(s.state.accounts.some((row) => row.username === "owner-b"));
  assert.ok(s.el("#account-rows").innerHTML.includes("owner-b"));
  assert.equal(s.el("#account-create-form").hidden, false);
  assertNoSecret(s, OLD_SECRET, "old owner's late reset receipt with a new owner present");
  assert.equal(s.pending.accounts.length, 0, "old reset success must not start an extra account read");

  currentReset.resolve(accountPasswordDocument("ops-agent", NEW_SECRET));
  await settle();
  const afterNewResetList = takeRpc(s, "accounts");
  afterNewResetList.resolve({
    accounts: [testAccountRow("owner-b", "owner"), testAccountRow("ops-agent")],
  });
  await newReset;
  await settle();
  assert.equal(s.state.accountDetail.ephemeral, true);
  assert.ok(s.el("#account-detail").textContent.includes(NEW_SECRET), "the new owner's own reset receipt still arrives");
  assert.ok(!JSON.stringify(plain(s.state)).includes(OLD_SECRET));
}

// 15. Login is itself an authorization boundary even without a logout round
// trip: previous owner rows/buttons/secret disappear before new data arrives.
async function testLoginBoundaryClearsOwnerAccountViewAndPendingWrites() {
  const s = createStudio();
  seedOwner(s, { profileVisible: false });
  const LATE_SECRET = "Temp-LOGIN-BOUNDARY-PASSWORD-62be";
  const initialList = s.run("loadAccounts()");
  await settle();
  takeRpc(s, "accounts").resolve({
    accounts: [testAccountRow("owner-a", "owner"), testAccountRow("ops-agent")],
  });
  await initialList;
  await settle();
  assert.ok(s.el("#account-rows").innerHTML.includes('data-reset-password="ops-agent"'));
  assert.equal(s.el("#account-create-form").hidden, false);
  const pending = s.deferred("old owner reset before direct login");
  s.apiInterceptor = (pathname, options = {}) => {
    if (pathname === "/api/execute" && commandOf({ options }) === "account.reset") return pending.promise;
    return undefined;
  };
  const oldReset = s.run('resetAccount("ops-agent")');
  await settle();
  assert.equal(s.state.accountDetail.key, "account.resetting");
  await loginAs(s, "owner-b", "owner", "session-owner-b");
  assert.equal(s.state.account.username, "owner-b");
  assert.deepEqual(plain(s.state.accounts), []);
  assert.equal(s.state.accountsLoaded, false);
  assert.equal(s.state.accountDetail, null);
  assert.equal(s.el("#account-detail").hidden, true);
  assert.equal(s.el("#account-detail").textContent, "");
  assert.equal(s.el("#account-rows").innerHTML, "");
  assert.equal(s.el("#account-create-form").hidden, true);
  assert.equal(s.el("#page-accounts thead th:last-child").hidden, true);
  assert.equal(s.el("#account-status").hidden, true);
  const retiredOp = s.state.accountOpSeq;
  const retiredRead = s.state.accountsLoadSeq;
  pending.resolve(accountPasswordDocument("ops-agent", LATE_SECRET));
  await oldReset;
  await settle();
  assert.equal(s.state.accountOpSeq, retiredOp);
  assert.equal(s.state.accountsLoadSeq, retiredRead);
  assert.equal(s.state.accountDetail, null);
  assert.equal(s.el("#account-detail").hidden, true);
  assert.equal(s.el("#account-detail").textContent, "");
  assert.equal(s.el("#account-rows").innerHTML, "");
  assert.equal(s.pending.accounts.length, 0);
  assertNoSecret(s, LATE_SECRET, "login boundary");
}

async function main() {
  await testIssuedSecretIsWipedOnLogout();
  await testPendingTokenMutationsCannotCrossSessions();
  await testProfileDemotionFailsClosedAndStaleProfilesCannotPromote();
  await testOwnerLanguageRefreshKeepsNewRequests();
  await testMcpFailureFollowsLanguageAndRetryCompletes();
  await testVisibleProfileLanguageRefreshRetriesMcpState();
  await testTokenOperationNoticesFollowLanguage();
  await testAccountNoticesAndProfileValidationFollowLanguage();
  await testOneTimeSecretsAreClearedOnLanguageSwitch();
  await testBootProfileLookupIsSessionScoped();
  await testAccountDemotionClearsAuthorityAndRenderedPassword();
  await testNonOwnerAccountMutationsAreRejectedAtEntry();
  await testPendingAccountMutationsCannotCrossDemotion();
  await testAccountResponsesCannotCrossNewOwnerSession();
  await testLoginBoundaryClearsOwnerAccountViewAndPendingWrites();
  console.log("Studio i18n logout security runtime: secret reset, late token mutations, profile demotion/stale owner responses, MCP failure/retry localization, structured notices, one-time secret clearing, session-scoped boot profiles, and account generation/DOM hardening passed.");
}

main().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
