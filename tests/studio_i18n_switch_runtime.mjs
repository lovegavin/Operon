// Runtime regression test for Studio language switching.
//
// This loads the real src/web/v0/studio/app.js in a Node VM with a tiny fake
// DOM. Only the network transport (runQuery/api) is replaced by deferred
// promises, so every row assertion below exercises the actual renderers,
// language handler, and stale-response guards. The promises are resolved
// manually: there is no timer and no network access.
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
// Keep every hoisted helper (some are declared after main in the source), but
// remove only the top-level main().catch(...) invocation. bind() is called below.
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

const elements = new Map();
function el(selector) {
  if (!elements.has(selector)) elements.set(selector, new FakeElement(selector));
  return elements.get(selector);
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
const document = {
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
  document,
  localStorage,
  sessionStorage,
  location,
  history: { replaceState() {}, pushState() {} },
  navigator: { language: "zh-CN", userAgent: "studio-i18n-runtime-test" },
  NodeFilter: { SHOW_TEXT: 4, FILTER_REJECT: 2, FILTER_ACCEPT: 1 },
  MutationObserver: class { observe() {} disconnect() {} takeRecords() { return []; } },
  confirm() { return false; },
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

const pending = { profile: [], accounts: [], tokens: [], mcp: [] };
const calls = [];
function makePending(kind, name, args) {
  let resolvePromise;
  let rejectPromise;
  const promise = new Promise((resolve, reject) => { resolvePromise = resolve; rejectPromise = reject; });
  const entry = { kind, name, args, settled: false };
  entry.resolve = (value) => {
    assert.equal(entry.settled, false, `${name} deferred settled twice`);
    entry.settled = true;
    resolvePromise(value);
  };
  entry.reject = (error) => {
    assert.equal(entry.settled, false, `${name} deferred settled twice`);
    entry.settled = true;
    rejectPromise(error);
  };
  entry.promise = promise;
  pending[kind].push(entry);
  calls.push({ kind, name, args });
  return promise;
}
function takePending(kind) {
  assert.ok(pending[kind].length > 0, `expected a pending ${kind} request`);
  return pending[kind].shift();
}
const rpcKinds = { "auth.profile": "profile", "account.list": "accounts", "mcp-token.list": "tokens" };
sandbox.runQuery = (name, args) => {
  const kind = rpcKinds[name];
  if (!kind) return Promise.reject(new Error("unexpected runQuery in i18n test: " + name));
  return makePending(kind, name, args);
};
sandbox.api = (pathname) => {
  if (pathname !== "/api/mcp-service") return Promise.resolve({});
  return makePending("mcp", "api /api/mcp-service", undefined);
};

// Neutralize page-specific refreshes that the language handler also invokes.
// None of them own the rows under test.
sandbox.refreshCanvasStatus = () => {};
sandbox.renderCanvasSavedGraphs = () => {};
sandbox.renderCanvasPalette = () => {};
sandbox.renderCatalog = () => {};
sandbox.refreshRootSelectors = () => {};
// Sections A-G isolate account/token data from status reads. Keep the real
// renderers so section H can exercise them with a deferred /api/status.
const realRefreshStatus = vm.runInContext("refreshStatus", context);
const realB80ReceiptsRender = vm.runInContext("b80ReceiptsRender", context);
const realResetSessionView = vm.runInContext("resetSessionView", context);
sandbox.refreshStatus = async () => {};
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

function flush() {
  return new Promise((resolve) => setImmediate(resolve));
}
async function settle() {
  await flush();
  await flush();
}
function switchLanguage(next) {
  el("#lang").value = next;
  langChanged();
}
function assertNoCjk(value, label) {
  assert.doesNotMatch(value, CJK, `${label} still contains Chinese text: ${value}`);
}
function assertNoEnglishLabels(value, label) {
  const words = [
    "Username", "Role", "Locked", "Created", "Session expires", "Owner", "Admin", "Agent",
    "Active", "Disabled", "Locked", "Change password", "Unlock", "Enable", "Disable", "Delete",
    "never", "service token", "active", "expired", "revoked", "Revoke", "Use for MCP",
    "Loading MCP tokens", "Loading MCP service status", "No MCP tokens issued", "No accounts.",
  ];
  for (const word of words) {
    assert.ok(!value.includes(word), `${label} still contains English label "${word}"`);
  }
}
function assertAccountActions(accounts, where) {
  const rows = accounts.split("</tr>");
  const owner = rows.find(row => row.includes(">owner-root<"));
  const peer = rows.find(row => row.includes(">peer-dana<"));
  assert.ok(owner && peer, `${where}: account rows`);
  assert.ok(owner.includes('data-reset-password="owner-root"'), `${where}: owner password action`);
  for (const action of ["delete", "disable"]) {
    assert.ok(!owner.includes(`data-account-action="${action}"`), `${where}: owner cannot ${action}`);
    assert.ok(peer.includes(`data-account-action="${action}"`), `${where}: peer can be managed`);
  }
}
function assertOwnerChinese(where) {
  const profile = el("#profile-rows").innerHTML;
  const accounts = el("#account-rows").innerHTML;
  assertAccountActions(accounts, where);
  const tokens = el("#token-rows").innerHTML;
  const mcpState = el("#mcp-service-state").textContent;
  const tokenStatus = el("#token-status").textContent;
  assert.ok(profile.includes("用户名") && profile.includes("所有者") && profile.includes("正常"), `${where}: Chinese profile rows`);
  assert.ok(profile.includes("锁定") && profile.includes("否") && profile.includes("创建时间") && profile.includes("登录到期"), `${where}: Chinese profile labels`);
  assert.ok(profile.includes("<td data-no-i18n>owner-root</td>"), `${where}: profile raw username keeps data-no-i18n`);
  assert.ok(profile.includes("<td data-no-i18n>2026-01-02T03:04:05Z</td>"), `${where}: profile raw created_at keeps data-no-i18n`);
  assertNoEnglishLabels(profile, `${where}: profile`);
  assert.ok(accounts.includes("管理员") && accounts.includes("普通用户") && accounts.includes("已禁用") && accounts.includes("已锁定"), `${where}: Chinese account role/status labels`);
  assert.ok(accounts.includes("改密") && accounts.includes("解锁") && accounts.includes("启用") && accounts.includes("禁用") && accounts.includes("删除"), `${where}: Chinese account actions`);
  assert.ok(accounts.includes("<td data-no-i18n>ops-agent</td>") && accounts.includes("<td data-no-i18n>2026-02-03T04:05:06Z</td>"), `${where}: account raw values keep data-no-i18n`);
  assertNoEnglishLabels(accounts, `${where}: accounts`);
  assert.ok(tokens.includes("永久") && tokens.includes("当前服务令牌") && tokens.includes("已过期") && tokens.includes("已撤销"), `${where}: Chinese token state/expiry labels`);
  assert.ok(tokens.includes(">有效<") && tokens.includes(">撤销<") && tokens.includes(">设为 MCP 服务令牌<"), `${where}: Chinese token action labels`);
  assert.ok(tokens.includes("<td data-no-i18n><code>tok-future</code></td>"), `${where}: token raw key_id`);
  assert.ok(tokens.includes("<td data-no-i18n>2099-06-01T00:00:00Z</td>"), `${where}: token expiry raw value`);
  assertNoEnglishLabels(tokens, `${where}: tokens`);
  assert.equal(tokenStatus, "", `${where}: non-empty token rows have no status message`);
  assert.ok(mcpState.includes("MCP 服务已启用，正在使用令牌 tok-future。"), `${where}: Chinese MCP status: ${mcpState}`);
  assert.equal(el("#mcp-service-url").textContent, "http://127.0.0.1:18480/mcp", `${where}: MCP URL`);
}
function assertOwnerEnglish(where) {
  const profile = el("#profile-rows").innerHTML;
  const accounts = el("#account-rows").innerHTML;
  assertAccountActions(accounts, where);
  const tokens = el("#token-rows").innerHTML;
  const mcpState = el("#mcp-service-state").textContent;
  assert.ok(profile.includes(">Username<") && profile.includes(">Owner<") && profile.includes(">Active<") && profile.includes(">Locked<") && profile.includes(">no<"), `${where}: English profile labels`);
  assert.ok(profile.includes(">Created<") && profile.includes(">Session expires<"), `${where}: English profile timestamps`);
  assert.ok(profile.includes("<td data-no-i18n>owner-root</td>"), `${where}: English profile raw username keeps data-no-i18n`);
  assertNoCjk(profile, `${where}: profile`);
  assert.ok(accounts.includes(">Owner<") && accounts.includes(">Admin<") && accounts.includes(">Agent<") && accounts.includes(">Disabled<") && accounts.includes(">Locked<"), `${where}: English account labels`);
  assert.ok(accounts.includes(">Change password<") && accounts.includes(">Unlock<") && accounts.includes(">Enable<") && accounts.includes(">Disable<") && accounts.includes(">Delete<"), `${where}: English account actions`);
  assert.ok(accounts.includes("<td data-no-i18n>ops-agent</td>"), `${where}: English account raw username keeps data-no-i18n`);
  assertNoCjk(accounts, `${where}: accounts`);
  assert.ok(tokens.includes(">never<") && tokens.includes(">active<") && tokens.includes(">expired<") && tokens.includes(">revoked<") && tokens.includes(">service token<"), `${where}: English token state/expiry labels`);
  assert.ok(tokens.includes(">Revoke<") && tokens.includes(">Use for MCP<"), `${where}: English token actions`);
  assert.ok(tokens.includes("<td data-no-i18n><code>tok-future</code></td>"), `${where}: token raw key_id`);
  assert.ok(tokens.includes("<td data-no-i18n>2099-06-01T00:00:00Z</td>"), `${where}: token expiry raw value`);
  assertNoCjk(tokens, `${where}: tokens`);
  assert.equal(el("#token-status").textContent, "", `${where}: non-empty token rows have no status message`);
  assert.ok(mcpState.includes("MCP service is enabled and using token tok-future."), `${where}: English MCP status: ${mcpState}`);
}
function assertNoPending() {
  for (const kind of Object.keys(pending)) assert.equal(pending[kind].length, 0, `pending ${kind} requests left over`);
}

const PROFILE_OWNER = { username: "owner-root", role: "owner", status: "active", locked: false, created_at: "2026-01-02T03:04:05Z", expires_at: "2099-01-02T03:04:05Z" };
const ACCOUNTS = [
  { username: "owner-root", role: "owner", status: "active", locked: false, created_at: "2026-01-02T03:04:05Z" },
  { username: "peer-dana", role: "agent", status: "active", locked: false, created_at: "2026-01-03T03:04:05Z" },
  { username: "ops-agent", role: "agent", status: "active", locked: true, created_at: "2026-02-03T04:05:06Z" },
  { username: "admin-mira", role: "admin", status: "disabled", locked: false, created_at: "2026-03-04T05:06:07Z" },
];
const KEYS = [
  { key_id: "tok-forever", sub: "owner-root", created_at: "2026-05-01T00:00:00Z", expires_at: null, revoked: false },
  { key_id: "tok-future", sub: "owner-root", created_at: "2026-05-02T00:00:00Z", expires_at: "2099-06-01T00:00:00Z", revoked: false },
  { key_id: "tok-old", sub: "owner-root", created_at: "2026-05-03T00:00:00Z", expires_at: "2000-01-01T00:00:00Z", revoked: false },
  { key_id: "tok-retracted", sub: "owner-root", created_at: "2026-05-04T00:00:00Z", expires_at: "2099-06-02T00:00:00Z", revoked: true },
];
const MCP = {
  service: { enabled: true, mode: "selected" },
  capability: { available: true, mode: "selected", selectable: true, effective_key_id: "tok-future", endpoint: "/mcp" },
};
function loadOwnerSnapshot() {
  state.account = { username: "owner-root", role: "owner" };
  state.profile = JSON.parse(JSON.stringify(PROFILE_OWNER));
  state.accounts = JSON.parse(JSON.stringify(ACCOUNTS));
  state.accountsLoaded = true;
  state.keys = JSON.parse(JSON.stringify(KEYS));
  state.tokensLoaded = true;
  state.mcpService = JSON.parse(JSON.stringify(MCP));
  state.selected = null;
  el("#page-modules").hidden = true;
  el("#page-profile").hidden = false;
  el("#page-accounts").hidden = false;
  el("#page-accounts thead th:last-child").hidden = false;
  delete el("#token-status").dataset.ownerGate;
  localStorage.setItem(LANGUAGE_KEY, "zh");
  vm.runInContext("applyLanguage(); renderLocalizedSnapshots();", context);
}

// A: rendered owner snapshots flip immediately in both directions, pending
// loaders do not clear valid rows, and an old response cannot regress data.
loadOwnerSnapshot();
assertOwnerChinese("owner baseline");
assertNoPending();

switchLanguage("en");
assert.equal(localStorage.getItem(LANGUAGE_KEY), "en");
assert.equal(el("#lang").value, "en");
assert.equal(document.documentElement.lang, "en");
assertOwnerEnglish("owner immediately after zh->en");
assert.equal(pending.profile.length, 1, "zh->en started one profile refresh");
assert.equal(pending.accounts.length, 1, "zh->en started one accounts refresh");
assert.equal(pending.tokens.length, 1, "zh->en started one tokens refresh");
assert.equal(pending.mcp.length, 0, "MCP status waits for the token list response");
await settle();
assertOwnerEnglish("owner while delayed en responses are unresolved");

switchLanguage("zh");
assert.equal(localStorage.getItem(LANGUAGE_KEY), "zh");
assert.equal(el("#lang").value, "zh");
assert.equal(document.documentElement.lang, "zh-CN");
assertOwnerChinese("owner immediately after en->zh");
assert.equal(pending.profile.length, 2, "en->zh superseded the en profile refresh");
assert.equal(pending.accounts.length, 2, "en->zh superseded the en accounts refresh");
assert.equal(pending.tokens.length, 2, "en->zh superseded the en tokens refresh");

const staleProfile = takePending("profile");
const staleAccounts = takePending("accounts");
const staleTokens = takePending("tokens");
staleProfile.resolve({ username: "stale-owner", role: "owner", status: "disabled", locked: true, created_at: "1999-01-01T00:00:00Z", expires_at: "1999-01-02T00:00:00Z" });
staleAccounts.resolve({ accounts: [{ username: "stale-account", role: "agent", status: "disabled", locked: true, created_at: "1999-02-02T00:00:00Z" }] });
staleTokens.resolve({ keys: [{ key_id: "stale-token", sub: "stale-owner", created_at: "1999-03-03T00:00:00Z", expires_at: null, revoked: false }] });
await settle();
assert.equal(state.profile.username, "owner-root", "stale profile response was ignored");
assert.equal(state.accounts[0].username, "owner-root", "stale accounts response was ignored");
assert.equal(state.keys[0].key_id, "tok-forever", "stale token response was ignored");
assertOwnerChinese("owner after stale zh-switch responses resolved");
assert.equal(el("#profile-message").hidden, true);
assert.equal(el("#profile-message").textContent, "");
assert.equal(pending.profile.length, 1, "new zh profile request still pending");
assert.equal(pending.accounts.length, 1, "new zh accounts request still pending");
assert.equal(pending.tokens.length, 1, "new zh tokens request still pending");
assert.equal(pending.mcp.length, 0, "stale token response did not start MCP status");

takePending("profile").resolve(PROFILE_OWNER);
takePending("accounts").resolve({ accounts: ACCOUNTS });
takePending("tokens").resolve({ keys: KEYS });
await settle();
assert.equal(pending.mcp.length, 1, "current zh token response requested MCP status");
assertOwnerChinese("owner after current zh responses");
takePending("mcp").resolve(MCP);
await settle();
assertOwnerChinese("owner after current zh MCP status");
assertNoPending();

// B: an old request that rejects must not paint an error over newer language state.
switchLanguage("en");
assertOwnerEnglish("owner B immediate en");
switchLanguage("zh");
assertOwnerChinese("owner B immediate zh");
const staleProfileB = takePending("profile");
const staleAccountsB = takePending("accounts");
const staleTokensB = takePending("tokens");
staleProfileB.reject({ code: "E_STALE", message: "stale profile failure" });
staleAccountsB.reject({ code: "E_STALE", message: "stale accounts failure" });
staleTokensB.reject({ code: "E_STALE", message: "stale tokens failure" });
await settle();
assert.equal(el("#profile-message").hidden, true, "stale profile rejection must not show an error");
assert.equal(el("#profile-message").textContent, "");
assert.equal(el("#account-status").hidden, true, "stale accounts rejection must not show an error");
assert.equal(el("#account-status").textContent, "");
assert.equal(el("#token-status").hidden, true, "stale tokens rejection must not show an error");
assert.equal(el("#token-status").textContent, "");
assertOwnerChinese("owner after stale rejections");
assert.equal(pending.profile.length, 1);
assert.equal(pending.accounts.length, 1);
assert.equal(pending.tokens.length, 1);
takePending("profile").resolve(PROFILE_OWNER);
takePending("accounts").resolve({ accounts: ACCOUNTS });
takePending("tokens").resolve({ keys: KEYS });
await settle();
assert.equal(pending.mcp.length, 1);
takePending("mcp").resolve(MCP);
await settle();
assertOwnerChinese("owner after B current responses");
assertNoPending();

// C: an ordinary account gets the synchronous Profile refresh and the owner-only
// token gate in the selected language; stale profiles cannot promote its role.
const ORDINARY = { username: "ops-agent", role: "agent", status: "active", locked: true, created_at: "2026-07-01T00:00:00Z", expires_at: "2099-07-01T00:00:00Z" };
state.account = { username: "ops-agent", role: "agent" };
state.profile = JSON.parse(JSON.stringify(ORDINARY));
state.accounts = [];
state.accountsLoaded = false;
state.keys = [];
state.tokensLoaded = false;
state.mcpService = null;
el("#page-accounts").hidden = true;
el("#page-profile").hidden = false;
vm.runInContext("renderLocalizedSnapshots();", context);
assert.ok(el("#profile-rows").innerHTML.includes("普通用户") && el("#profile-rows").innerHTML.includes("正常") && el("#profile-rows").innerHTML.includes("是"), "ordinary Chinese profile baseline");
assert.match(el("#token-status").textContent, /在 Studio 的个人资料页，仅根所有者可以管理 MCP 令牌。/, "ordinary Chinese token gate");
assert.equal(el("#token-status").dataset.ownerGate, "1");
assert.equal(el("#token-rows").innerHTML, "", "ordinary account has no token rows");
switchLanguage("en");
assert.equal(localStorage.getItem(LANGUAGE_KEY), "en");
assert.ok(el("#profile-rows").innerHTML.includes(">Agent<") && el("#profile-rows").innerHTML.includes(">Active<") && el("#profile-rows").innerHTML.includes(">yes<") && el("#profile-rows").innerHTML.includes(">Role<") && el("#profile-rows").innerHTML.includes(">Locked<"), "ordinary English profile immediately after switch");
assertNoCjk(el("#profile-rows").innerHTML, "ordinary profile");
assertNoCjk(el("#token-status").textContent, "ordinary token gate");
assert.ok(el("#token-status").textContent.includes("Only the root owner can manage MCP tokens on the Studio profile page."), "ordinary English token gate");
assert.equal(pending.profile.length, 1, "ordinary switch started profile refresh");
assert.equal(pending.accounts.length, 0, "hidden accounts page was not refreshed");
assert.equal(pending.tokens.length, 0, "ordinary account does not request tokens");
assert.equal(pending.mcp.length, 0);
switchLanguage("zh");
assert.ok(el("#profile-rows").innerHTML.includes("普通用户") && el("#profile-rows").innerHTML.includes("已锁定") === false && el("#profile-rows").innerHTML.includes("正常") && el("#profile-rows").innerHTML.includes("是"), "ordinary Chinese profile after switch back");
assert.match(el("#token-status").textContent, /仅根所有者/);
assertNoEnglishLabels(el("#profile-rows").innerHTML, "ordinary profile after switch back");
assert.equal(pending.profile.length, 2);
const staleOrdinary = takePending("profile");
staleOrdinary.resolve({ username: "stale-ordinary", role: "owner", status: "disabled", locked: false, created_at: "1999-05-05T00:00:00Z", expires_at: "1999-05-06T00:00:00Z" });
await settle();
assert.equal(state.account.role, "agent", "stale ordinary profile did not change role");
assert.equal(state.profile.username, "ops-agent");
assert.match(el("#token-status").textContent, /仅根所有者/);
assert.equal(pending.tokens.length, 0, "stale ordinary profile did not trigger tokens");
takePending("profile").resolve(ORDINARY);
await settle();
assert.ok(el("#profile-rows").innerHTML.includes("ops-agent") && el("#profile-rows").innerHTML.includes("普通用户") && el("#profile-rows").innerHTML.includes("是"), "ordinary current zh profile after resolve");
assertNoEnglishLabels(el("#profile-rows").innerHTML, "ordinary zh profile after resolve");
assertNoPending();

// D: without a raw cache, no old-language rows may survive a switch; a neutral
// current-language loading state is shown until the responses arrive.
state.account = { username: "owner-root", role: "owner" };
state.profile = null;
state.accounts = [];
state.accountsLoaded = false;
state.keys = [];
state.tokensLoaded = false;
state.mcpService = null;
el("#page-accounts").hidden = false;
el("#page-profile").hidden = false;
delete el("#token-status").dataset.ownerGate;
localStorage.setItem(LANGUAGE_KEY, "zh");
vm.runInContext("applyLanguage(); renderLocalizedSnapshots();", context);
assert.equal(el("#profile-rows").innerHTML, "", "no-cache zh profile cleared");
assert.equal(el("#account-rows").innerHTML, "", "no-cache zh accounts cleared");
assert.match(el("#token-status").textContent, /正在读取 MCP 令牌/, "no-cache zh token loading state");
assert.match(el("#mcp-service-state").textContent, /正在读取 MCP 服务状态/, "no-cache zh MCP loading state");
switchLanguage("en");
assert.equal(el("#profile-rows").innerHTML, "", "no-cache en profile cleared instead of old-language rows");
assert.equal(el("#account-rows").innerHTML, "", "no-cache en accounts cleared instead of old-language rows");
assert.equal(el("#token-rows").innerHTML, "", "no-cache en token rows empty");
assert.equal(el("#token-status").textContent, "Loading MCP tokens…", "no-cache en token loading state");
assert.equal(el("#mcp-service-state").textContent, "Loading MCP service status…", "no-cache en MCP loading state");
assertNoCjk(el("#profile-rows").innerHTML + el("#account-rows").innerHTML + el("#token-status").textContent + el("#mcp-service-state").textContent, "no-cache en loading state");
assert.equal(pending.profile.length, 1);
assert.equal(pending.accounts.length, 1);
assert.equal(pending.tokens.length, 1);
takePending("profile").resolve(PROFILE_OWNER);
takePending("accounts").resolve({ accounts: ACCOUNTS });
takePending("tokens").resolve({ keys: KEYS });
await settle();
assert.equal(pending.mcp.length, 1);
takePending("mcp").resolve(MCP);
await settle();
assertOwnerEnglish("no-cache en after MCP response");
assertNoPending();

const setCopyLanguage = (lang) => {
  localStorage.setItem(LANGUAGE_KEY, lang);
  vm.runInContext("applyLanguage();", context);
};

// Successful account creation and its confirmation prompt localize the target
// role in both languages. Keep the real createAccount -> commandWithTicket ->
// withTicket path; only the browser-facing api and credential-dialog boundaries are faked.
{
  const originalApi = sandbox.api;
  const originalAskCredential = sandbox.askCredential;
  const originalConfirm = sandbox.confirm;
  const confirmations = [];
  const labels = {
    zh: { owner: "所有者", admin: "管理员", agent: "普通用户" },
    en: { owner: "Owner", admin: "Admin", agent: "Agent" },
  };
  const actors = { owner: "owner-root", admin: "admin-mira", agent: "ops-agent" };
  const prompts = [];
  const executeRequests = [];
  const elevatedRequests = [];
  sandbox.api = async (pathname, options = {}) => {
    const body = JSON.parse(options.body);
    if (pathname === "/api/execute") {
      executeRequests.push(body);
      if (!body.ticket) {
        return { ok: false, error: { code: "ticket_required", message: "ticket required" } };
      }
      return {
        ok: true,
        result: { account: { username: body.args.name, role: body.args.role } },
        console: { stderr: `new one-time password for '${body.args.name}': Temp-${body.args.role}-Pass-99\n` },
      };
    }
    if (pathname === "/api/elevated") {
      elevatedRequests.push(body);
      return { ticket: `ticket-for-${body.purpose}` };
    }
    throw new Error(`unexpected api path in account receipt copy test: ${pathname}`);
  };
  sandbox.askCredential = async (text) => {
    prompts.push(text);
    return "test-root-password";
  };
  sandbox.confirm = (text) => {
    confirmations.push(text);
    return true;
  };
  try {
    for (const lang of ["zh", "en"]) {
      setCopyLanguage(lang);
      for (const role of ["admin", "agent"]) {
        const where = `createAccount ${lang}/${role}`;
        const actor = actors.owner;
        const label = labels[lang][role];
        const username = `receipt-${role}`;
        state.account = { username: actor, role: "owner" };
        el("#account-name").value = username;
        el("#account-role").value = role;
        const executeBefore = executeRequests.length;
        const promptBefore = prompts.length;
        const elevatedBefore = elevatedRequests.length;
        const creating = vm.runInContext("createAccount()", context);
        await settle();
        assert.equal(pending.accounts.length, 1, `${where}: account list refresh requested`);
        takePending("accounts").resolve({ accounts: [] });
        await creating;
        await settle();
        const expectedPrompt = lang === "zh"
          ? `确认创建账户 ${username}（${label}）？请输入 ${actor} (${labels[lang].owner}) 的密码。`
          : `Create the account ${username} (${label})? Enter the password for ${actor} (${labels[lang].owner}).`;
        const expectedReceipt = lang === "zh"
          ? `已创建账户：${username}（${label}）\n随机密码：Temp-${role}-Pass-99\n请立即保存，该密码只显示这一次。`
          : `Created account: ${username} (${label})\nPassword: Temp-${role}-Pass-99\nStore it now; it is not shown again.`;
        assert.equal(el("#account-role").value, "agent", `${where}: reset the role for the next account`);
        assert.equal(prompts.length, promptBefore + 1, `${where}: one confirmation prompt`);
        assert.equal(prompts[promptBefore], expectedPrompt, `${where}: localized confirmation prompt`);
        assert.equal(prompts[promptBefore].includes(`(${role})`), false, `${where}: prompt must not show raw role`);
        assert.equal(el("#account-detail").hidden, false, `${where}: receipt visible`);
        assert.equal(el("#account-detail").textContent, expectedReceipt, `${where}: localized receipt with one-time password`);
        for (const raw of ["owner", "admin", "agent"]) {
          assert.equal(el("#account-detail").textContent.includes(`(${raw})`), false, `${where}: receipt leaked raw (${raw})`);
        }
        assert.equal(executeRequests.length, executeBefore + 2, `${where}: ticket retry executed`);
        assert.equal(executeRequests[executeBefore].command, "account.create", `${where}: first command`);
        assert.equal(executeRequests[executeBefore].ticket, undefined, `${where}: first command carries no ticket`);
        assert.deepEqual(executeRequests[executeBefore].args, { name: username, role }, `${where}: create arguments`);
        assert.equal(executeRequests[executeBefore + 1].ticket, "ticket-for-account.create", `${where}: retried command carries ticket`);
        assert.equal(elevatedRequests.length, elevatedBefore + 1, `${where}: one ticket issued`);
        assert.deepEqual(
          elevatedRequests[elevatedBefore],
          { password: "test-root-password", purpose: "account.create" },
          `${where}: ticket binds the typed password and command`,
        );
      }
      for (const role of ["admin", "agent"]) {
        const where = `account mutation ${lang}/${role}`;
        state.account = { username: actors[role], role };
        vm.runInContext("syncAccountOwnerGate();", context);
        el("#account-name").value = `blocked-${role}`;
        el("#account-role").value = "agent";
        const before = {
          rows: el("#account-rows").innerHTML,
          detail: el("#account-detail").textContent,
          detailHidden: el("#account-detail").hidden,
          status: el("#account-status").textContent,
          statusHidden: el("#account-status").hidden,
          formHidden: el("#account-create-form").hidden,
          actionHeadHidden: el("#page-accounts thead th:last-child").hidden,
        };
        const executeBefore = executeRequests.length;
        const elevatedBefore = elevatedRequests.length;
        const promptBefore = prompts.length;
        const confirmBefore = confirmations.length;
        const callsBefore = calls.length;
        await vm.runInContext("createAccount()", context);
        await vm.runInContext('accountAction("delete", "owner-root")', context);
        await vm.runInContext('resetAccount("owner-root")', context);
        await settle();
        assert.equal(state.account.username, actors[role], `${where}: actor unchanged`);
        assert.equal(state.account.role, role, `${where}: role unchanged`);
        assert.equal(state.accountsLoaded, false, `${where}: non-owner account cache stays cleared`);
        assert.deepEqual(Array.from(state.accounts), [], `${where}: non-owner account rows stay cleared`);
        assert.equal(state.accountDetail, null, `${where}: no account operation notice or error`);
        assert.equal(executeRequests.length, executeBefore, `${where}: no account command sent`);
        assert.equal(elevatedRequests.length, elevatedBefore, `${where}: no ticket requested`);
        assert.equal(prompts.length, promptBefore, `${where}: no password prompt reached`);
        assert.equal(confirmations.length, confirmBefore, `${where}: no confirmation prompt reached`);
        assert.equal(calls.length, callsBefore, `${where}: no account list refresh requested`);
        assert.equal(pending.accounts.length, 0, `${where}: no pending account list request`);
        assert.deepEqual({
          rows: el("#account-rows").innerHTML,
          detail: el("#account-detail").textContent,
          detailHidden: el("#account-detail").hidden,
          status: el("#account-status").textContent,
          statusHidden: el("#account-status").hidden,
          formHidden: el("#account-create-form").hidden,
          actionHeadHidden: el("#page-accounts thead th:last-child").hidden,
        }, before, `${where}: denied mutations do not change account DOM`);
      }
      state.account = { username: "owner-root", role: "owner" };
    }
  } finally {
    sandbox.api = originalApi;
    sandbox.askCredential = originalAskCredential;
    sandbox.confirm = originalConfirm;
  }
  state.account = { username: "owner-root", role: "owner" };
}

// MCP service status: localized unbound/selected copy, no raw mode enum in the
// unavailable branch, and unchanged bound-key and disable-button visibility.
{
  const renderMcpService = vm.runInContext("renderMcpService", context);
  const copy = {
    zh: {
      unbound: "尚未选择令牌。",
      bound: "MCP 服务已启用，正在使用令牌 tok-bound。",
      static: "MCP 服务由启动参数固定使用令牌 tok-startup；此页面的令牌选择不会生效。",
      unavailable: "当前服务进程未启用 MCP 接口。请通过支持 /mcp 的网关或 operon host serve 启动 Studio 后再选择令牌。",
      unavailableUrl: "不可用（服务未启用 MCP）",
    },
    en: {
      unbound: "No token selected yet.",
      bound: "MCP service is enabled and using token tok-bound.",
      static: "MCP service uses the startup token tok-startup; the selection here is not active.",
      unavailable: "The running process does not serve MCP. Start Studio through an /mcp-capable gateway or operon host serve before selecting a token.",
      unavailableUrl: "unavailable (MCP is not served)",
    },
  };
  const mcpUrl = `${location.origin}/mcp`;
  const expectMcp = (where, snapshot, expected) => {
    renderMcpService(snapshot);
    const status = el("#mcp-service-state").textContent;
    const url = el("#mcp-service-url").textContent;
    assert.equal(status, expected.status, `${where}: service status copy`);
    assert.equal(url, expected.url, `${where}: service status URL copy`);
    assert.equal(el("#mcp-service-disable").hidden, expected.hidden, `${where}: disable button visibility`);
    for (const raw of expected.forbidden || []) {
      assert.equal(status.includes(raw), false, `${where}: status must not expose raw ${JSON.stringify(raw)}`);
      assert.equal(url.includes(raw), false, `${where}: URL must not expose raw ${JSON.stringify(raw)}`);
    }
  };
  for (const lang of ["zh", "en"]) {
    setCopyLanguage(lang);
    const c = copy[lang];
    expectMcp(`MCP selected unbound ${lang}`, {
      service: { enabled: true, mode: "selected" },
      capability: { available: true, mode: "selected", selectable: true, effective_key_id: "", endpoint: "/mcp" },
    }, {
      status: c.unbound,
      url: mcpUrl,
      hidden: false,
      forbidden: lang === "zh" ? ["已启用", "selected", "none", "模式"] : ["enabled", "selected mode", "none", "模式"],
    });
    expectMcp(`MCP selected unbound with service disabled ${lang}`, {
      service: { enabled: false, mode: "selected" },
      capability: { available: true, mode: "selected", selectable: true, effective_key_id: "", endpoint: "/mcp" },
    }, { status: c.unbound, url: mcpUrl, hidden: true });
    expectMcp(`MCP selected bound ${lang}`, {
      service: { enabled: true, mode: "selected" },
      capability: { available: true, mode: "selected", selectable: true, effective_key_id: "tok-bound", endpoint: "/mcp" },
    }, { status: c.bound, url: mcpUrl, hidden: false });
    expectMcp(`MCP static bound ${lang}`, {
      service: { enabled: true, mode: "static" },
      capability: { available: true, mode: "static", selectable: false, effective_key_id: "tok-startup", endpoint: "/mcp" },
    }, { status: c.static, url: mcpUrl, hidden: true });
    for (const mode of ["none", "selected"]) {
      expectMcp(`MCP unavailable ${mode} ${lang}`, {
        service: { enabled: true, mode: "selected" },
        capability: { available: false, mode, selectable: false, effective_key_id: null, endpoint: null },
      }, {
        status: c.unavailable,
        url: c.unavailableUrl,
        hidden: true,
        forbidden: ["selected", "none", "static"],
      });
    }
  }
}

assertNoPending();

// H: The status outcome and receipts timestamp are cached as language-neutral
// state and repainted synchronously when the language changes. Use the real
// refreshStatus/receipt renderers with a deferred /api/status so the
// assertions run while the request is still pending.
{
  const originalStatusApi = sandbox.api;
  const statusRequests = [];
  const STATUS_PRIMARY = {
    schema: "status/1",
    product: { version: "0.0.0", build: 113 },
    host: { state: "running", pid: 4242, since: "2026-12-20T04:34:56Z" },
    counts: { accounts: 3, libraries: 5, receipts: 6, runs: 7 },
    warnings: ["build_unknown"],
  };
  const STATUS_FOLLOWUP = {
    ...STATUS_PRIMARY,
    counts: { ...STATUS_PRIMARY.counts, accounts: 9 },
  };
  const STATUS_STALE = {
    ...STATUS_PRIMARY,
    product: { version: "0.0.0", build: 112 },
    counts: { ...STATUS_PRIMARY.counts, accounts: 999 },
    warnings: ["host_not_running"],
  };
  const takeStatus = () => {
    assert.ok(statusRequests.length > 0, "expected a pending /api/status request");
    return statusRequests.shift();
  };
  const assertBrand = (lang, where) => {
    const en = lang === "en";
    assert.equal(el(".brand strong .muted").textContent,
      "0.0.0", `${where}: brand build`);
    assert.equal(el("#connection-state").title,
      en ? "Product 0.0.0" : "产品 0.0.0", `${where}: badge title`);
  };
  const assertPrimaryStatus = (lang, accounts, where) => {
    const en = lang === "en";
    assert.equal(el("#connection").textContent, en ? "Connected" : "连接正常", `${where}: connection`);
    assert.equal(el("#connection").className, "pill ok", `${where}: connection class`);
    assertBrand(lang, where);
    const live = el("#overview-live").textContent;
    assert.ok(live.includes(en ? "Root running · PID 4242" : "本根正在运行 · 进程 4242"), `${where}: overview live: ${live}`);
    assert.equal(el("#overview-warnings").hidden, false, `${where}: warnings visible`);
    assert.ok(el("#overview-warnings").innerHTML.includes(en ? "Build information is not readable yet" : "产品构建信息尚不可读"), `${where}: warning text`);
    const cards = el("#overview-cards").innerHTML;
    assert.ok(cards.includes(en ? "<span>Accounts</span>" : "<span>账户</span>"), `${where}: status card label`);
    assert.ok(cards.includes(`<strong>${accounts}</strong>`), `${where}: status card count`);
    assert.ok(cards.includes(en ? "Accounts that can sign in to this root" : "可在本根登录的账户"), `${where}: status card hint`);
    if (en) {
      assertNoCjk(live, `${where}: overview live`);
      assertNoCjk(el("#overview-warnings").innerHTML, `${where}: overview warnings`);
      assertNoCjk(cards, `${where}: overview cards`);
    }
  };
  const assertErrorStatus = (lang, where) => {
    const en = lang === "en";
    assert.equal(el("#connection").textContent, en ? "Connection lost" : "连接中断", `${where}: connection`);
    assert.equal(el("#connection").className, "pill bad", `${where}: connection class`);
    assertBrand(lang, where);
    const live = el("#overview-live").textContent;
    assert.equal(live, en ? "Could not read the root status right now." : "暂时无法读取本根状态。", `${where}: overview live`);
    assert.equal(el("#overview-warnings").hidden, false, `${where}: warnings visible`);
    assert.ok(el("#overview-warnings").innerHTML.includes(en
      ? "The local service did not respond; make sure the UI service is still running."
      : "本地服务没有回应，请确认界面服务仍在运行。"), `${where}: warning text`);
    assert.equal(el("#overview-cards").innerHTML, "", `${where}: cards cleared on error`);
    if (en) {
      assertNoCjk(live, `${where}: overview live`);
      assertNoCjk(el("#overview-warnings").innerHTML, `${where}: overview warnings`);
    }
  };
  const assertReceiptsUpdated = (lang, where) => {
    const text = el("#receipts-updated").textContent;
    assert.ok(text.startsWith(lang === "en" ? "Updated " : "更新于 "), `${where}: receipts timestamp was ${JSON.stringify(text)}`);
    if (lang === "en") assertNoCjk(text, `${where}: receipts timestamp`);
  };
  try {
    el("#page-modules").hidden = true;
    el("#page-profile").hidden = true;
    el("#page-accounts").hidden = true;
    state.selected = null;
    sandbox.refreshStatus = realRefreshStatus;
    sandbox.b80ReceiptsRender = realB80ReceiptsRender;
    sandbox.api = (pathname) => {
      assert.equal(pathname, "/api/status", "the status scenario only requests /api/status");
      let resolveStatus;
      let rejectStatus;
      const promise = new Promise((resolve, reject) => { resolveStatus = resolve; rejectStatus = reject; });
      statusRequests.push({ resolve: resolveStatus, reject: rejectStatus });
      return promise;
    };

    setCopyLanguage("zh");
    const resetSeq = state.statusSeq;
    realResetSessionView();
    assert.equal(state.status, null, "reset drops the previous successful status");
    assert.equal(state.statusOutcome.kind, "idle", "reset paints the neutral idle outcome");
    assert.equal(state.statusSeq, resetSeq + 1, "reset invalidates older status requests");
    assert.equal(el("#connection").textContent, "正在连接…", "reset idle connection is localized");
    assert.equal(el("#overview-live").textContent, "正在读取本根状态…", "reset idle overview is localized");
    assert.equal(el("#overview-warnings").hidden, true, "reset hides stale warnings");
    assert.equal(el("#overview-cards").innerHTML, "", "reset clears stale status cards");
    assert.equal(el(".brand strong .muted").textContent, "1.0.2", "reset clears the stale build identity");
    assert.equal(el("#connection-state").title, "", "reset clears the stale badge title");

    vm.runInContext("b80LastReceiptsAt = new Date(2026, 11, 20, 12, 34, 56); b80ReceiptsRender();", context);
    assertReceiptsUpdated("zh", "initial cached receipts timestamp");

    const firstStatus = realRefreshStatus();
    assert.equal(statusRequests.length, 1, "the first status refresh is pending");
    takeStatus().resolve(STATUS_PRIMARY);
    await firstStatus;
    await settle();
    assertPrimaryStatus("zh", 3, "initial Chinese status success");
    assertReceiptsUpdated("zh", "after initial status success");

    switchLanguage("en");
    assert.equal(statusRequests.length, 1, "zh->en started a status refresh");
    assertPrimaryStatus("en", 3, "zh->en while /api/status is still pending");
    assertReceiptsUpdated("en", "zh->en while /api/status is still pending");
    switchLanguage("zh");
    assert.equal(statusRequests.length, 2, "en->zh started another status refresh");
    assertPrimaryStatus("zh", 3, "en->zh while both /api/status requests are pending");
    assertReceiptsUpdated("zh", "en->zh while both /api/status requests are pending");

    const staleEnglish = takeStatus();
    const currentChinese = takeStatus();
    currentChinese.resolve(STATUS_FOLLOWUP);
    await settle();
    assert.equal(state.status, STATUS_FOLLOWUP, "the current zh response becomes the snapshot");
    assertPrimaryStatus("zh", 9, "current zh status response");
    staleEnglish.resolve(STATUS_STALE);
    await settle();
    assert.equal(state.status, STATUS_FOLLOWUP, "an older success cannot overwrite the newer status");
    assert.equal(state.statusOutcome.status, STATUS_FOLLOWUP, "an older outcome is ignored");
    assertPrimaryStatus("zh", 9, "older English response arriving after newer Chinese success");

    switchLanguage("en");
    assert.equal(statusRequests.length, 1, "zh->en after success started a status refresh");
    assertPrimaryStatus("en", 9, "recovery refresh still pending");
    const failingEnglish = takeStatus();
    failingEnglish.reject(Object.assign(new Error("service offline"), { code: "unreachable" }));
    await settle();
    assert.equal(state.status, STATUS_FOLLOWUP, "a transient failure keeps the last successful snapshot");
    assert.equal(state.statusOutcome.kind, "error", "the failed read is cached as an error outcome");
    assertErrorStatus("en", "delayed English rejection");
    assertReceiptsUpdated("en", "after delayed English rejection");

    switchLanguage("zh");
    assert.equal(statusRequests.length, 1, "en->zh from the error state started a status refresh");
    assertErrorStatus("zh", "zh toggle while the recovery /api/status is still pending");
    assertReceiptsUpdated("zh", "zh toggle while the recovery /api/status is still pending");
    switchLanguage("en");
    assert.equal(statusRequests.length, 2, "a second toggle while pending keeps both requests guarded");
    assertErrorStatus("en", "en toggle while the earlier recovery request is still pending");
    assertReceiptsUpdated("en", "en toggle while the earlier recovery request is still pending");
    const staleChineseError = takeStatus();
    const currentEnglish = takeStatus();
    currentEnglish.resolve(STATUS_FOLLOWUP);
    await settle();
    assertPrimaryStatus("en", 9, "newer English success after the error state");
    staleChineseError.reject(Object.assign(new Error("stale offline"), { code: "unreachable" }));
    await settle();
    assert.equal(state.statusOutcome.kind, "success", "an older rejection cannot hide the newer success");
    assertPrimaryStatus("en", 9, "older Chinese error arriving after newer English success");
    assert.equal(statusRequests.length, 0, "all status requests were resolved");

    realResetSessionView();
    assert.equal(state.status, null, "the final reset drops the successful snapshot");
    assert.equal(state.statusOutcome.kind, "idle", "the final reset restores the idle outcome");
    assert.equal(el("#connection").textContent, "Connecting…", "English reset idle connection");
    assert.equal(el("#overview-live").textContent, "Reading root status…", "English reset idle overview");
    assert.equal(el(".brand strong .muted").textContent, "1.0.2", "English reset clears the build identity");
  } finally {
    sandbox.api = originalStatusApi;
    for (const pendingStatus of statusRequests.splice(0)) pendingStatus.reject(new Error("status test cleanup"));
  }
}

console.log("Studio i18n language switch runtime: owner, ordinary, stale-response, stale-error, no-cache, account receipt/confirmation, MCP service status, and cached status/receipts language-switch scenarios passed.");
