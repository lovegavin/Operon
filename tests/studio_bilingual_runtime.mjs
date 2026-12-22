#!/usr/bin/env node
/*
 * Runtime regression for the Studio language switch (build80 round 9).
 *
 * It uses the DevTools protocol of an already running browser where the chosen
 * isolated Studio tab is signed in.  It drives the real #lang <select>, checks
 * zh -> en -> zh without reload, then en/zh reload persistence and a freshly
 * rendered title in the selected language.  It never touches another origin.
 *
 * Usage (Node >= 22, built-in WebSocket; e.g. Windows Node from WSL):
 *   STUDIO_URL=http://127.0.0.1:18480/ \
 *   STUDIO_CDP_URL=http://127.0.0.1:9580 \
 *   node tests/studio_bilingual_runtime.mjs
 *
 * Defaults match the isolated Studio UI test instance; override the env vars
 * for another logged-in test tab.  The tab's chosen language is left at zh.
 */
const CDP = process.env.STUDIO_CDP_URL || "http://127.0.0.1:9580";
const STUDIO = process.env.STUDIO_URL || "http://127.0.0.1:18480/";

const NAV_ZH = ["总览", "CSV 分组分析", "根", "命令", "模块", "算子", "槽位", "算子库", "资产", "画布", "胶囊", "回执", "计算位置"];
const NAV_EN = ["Overview", "CSV analysis", "Root", "Commands", "Modules", "Operators", "Slots", "Operator libraries", "Assets", "Canvas", "Capsules", "Receipts", "Compute locations"];
const PROFILE_ZH = ["个人资料", "偏好设置", "修改密码", "MCP 令牌", "MCP 服务"];
const PROFILE_EN = ["Personal data", "Preferences", "Change password", "MCP tokens", "MCP service"];
const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

const tabs = await (await fetch(`${CDP}/json/list`)).json();
const tab = tabs.find((entry) => entry.type === "page" && String(entry.url).startsWith(STUDIO));
if (!tab) throw new Error(`no Studio page starting with ${STUDIO} on ${CDP}`);
const ws = new WebSocket(tab.webSocketDebuggerUrl);
await new Promise((resolve, reject) => {
  ws.addEventListener("open", resolve, { once: true });
  ws.addEventListener("error", () => reject(new Error("websocket error")), { once: true });
});

let nextId = 1;
let loadResolve = null;
const pending = new Map();
ws.addEventListener("message", (event) => {
  const message = JSON.parse(event.data);
  if (message.id) {
    const entry = pending.get(message.id);
    if (!entry) return;
    pending.delete(message.id);
    if (message.error) entry.reject(new Error(message.error.message));
    else entry.resolve(message.result);
  } else if (message.method === "Page.loadEventFired" && loadResolve) {
    const resolve = loadResolve;
    loadResolve = null;
    resolve();
  }
});
function send(method, params = {}) {
  return new Promise((resolve, reject) => {
    const id = nextId++;
    pending.set(id, { resolve, reject });
    ws.send(JSON.stringify({ id, method, params }));
  });
}
async function evaluate(expression) {
  const result = await send("Runtime.evaluate", { expression, returnByValue: true, awaitPromise: true });
  if (result.exceptionDetails) {
    throw new Error(result.exceptionDetails.exception?.description || result.exceptionDetails.text || "evaluation failed");
  }
  return result.result?.value;
}
async function until(what, expression, timeout = 150000) {
  const started = Date.now();
  let lastError = "";
  while (Date.now() - started < timeout) {
    try {
      if (await evaluate(expression)) return;
    } catch (error) {
      lastError = String(error.message || error);
    }
    await sleep(250);
  }
  throw new Error(`timed out waiting for ${what}: ${lastError}`);
}
async function reloadAndWait() {
  const loaded = new Promise((resolve) => { loadResolve = resolve; });
  await send("Page.reload", { ignoreCache: true });
  await Promise.race([loaded, sleep(30000)]);
  await until("signed-in profile page after reload", `(() => {
    const app = document.querySelector("#app-view");
    const page = document.querySelector("#page-profile");
    return !!(app && !app.hidden && page && !page.hidden && document.querySelector("#lang"));
  })()`);
}
async function chooseLanguage(value) {
  await evaluate(`(() => {
    const picker = document.querySelector("#lang");
    picker.value = ${JSON.stringify(value)};
    picker.dispatchEvent(new Event("change", { bubbles: true }));
    return picker.value;
  })()`);
  await until(`${value} language applied`, `document.querySelector("#lang").value === ${JSON.stringify(value)} && document.documentElement.lang === ${JSON.stringify(value === "zh" ? "zh-CN" : "en")}`);
  await sleep(350);
}
const SNAP = `JSON.stringify({
  lang: document.documentElement.lang,
  stored: localStorage.getItem("operon.language"),
  picker: document.querySelector("#lang").value,
  title: document.title,
  nav: Array.from(document.querySelectorAll("#nav > a > span")).map((node) => node.textContent.trim()),
  h2: Array.from(document.querySelectorAll("#page-profile h2")).map((node) => node.textContent.trim()),
  h3: Array.from(document.querySelectorAll("#page-profile h3")).map((node) => node.textContent.trim())
})`;
async function snapshot() { return JSON.parse(await evaluate(SNAP)); }
function same(name, actual, expected) {
  if (JSON.stringify(actual) !== JSON.stringify(expected)) {
    throw new Error(`${name}: expected ${JSON.stringify(expected)}, got ${JSON.stringify(actual)}`);
  }
  console.log(`PASS ${name}`);
}
function check(name, condition, detail = "") {
  if (!condition) throw new Error(`${name}${detail ? ": " + detail : ""}`);
  console.log(`PASS ${name}`);
}
function checkLocale(snapshotValue, language) {
  const zh = language === "zh";
  same(`${language}: nav`, snapshotValue.nav, zh ? NAV_ZH : NAV_EN);
  same(`${language}: profile headings`, snapshotValue.h3, zh ? PROFILE_ZH : PROFILE_EN);
  same(`${language}: profile title`, snapshotValue.h2, [zh ? "我的" : "Profile"]);
  same(`${language}: document title`, snapshotValue.title, `${zh ? "我的" : "Profile"} · Operon 0.0.0`);
  same(`${language}: document lang`, snapshotValue.lang, zh ? "zh-CN" : "en");
  same(`${language}: stored choice`, snapshotValue.stored, language);
  same(`${language}: picker`, snapshotValue.picker, language);
}

try {
  await send("Page.enable");
  await send("Runtime.enable");
  await evaluate(`localStorage.setItem("operon.language", "zh"); if (location.hash !== "#/profile") location.hash = "#/profile"; true`);
  await reloadAndWait();
  const zh = await snapshot();
  checkLocale(zh, "zh");

  await chooseLanguage("en");
  const en = await snapshot();
  checkLocale(en, "en");
  const freshTitle = await evaluate(`(() => { applyPageTitle("overview"); return document.title; })()`);
  same("fresh dynamic title after zh→en", freshTitle, "Overview · Operon 0.0.0");
  same("fresh L() result after zh→en", await evaluate(`L("中文", "English")`), "English");
  await evaluate(`applyPageTitle("profile"); true`);

  await chooseLanguage("zh");
  const zhAgain = await snapshot();
  checkLocale(zhAgain, "zh");
  same("zh→en→zh round-trip (no reload) restores profile heading", zhAgain.h3, zh.h3);
  same("zh→en→zh round-trip (no reload) restores navigation", zhAgain.nav, zh.nav);

  await chooseLanguage("en");
  await reloadAndWait();
  const enReloaded = await snapshot();
  checkLocale(enReloaded, "en");
  same("reload persists English (no language mutation after reload)", enReloaded.stored, "en");
  same("fresh L() after English reload", await evaluate(`L("中文", "English")`), "English");

  await chooseLanguage("zh");
  await reloadAndWait();
  const zhReloaded = await snapshot();
  checkLocale(zhReloaded, "zh");
  same("reload persists Chinese after switching back", zhReloaded.stored, "zh");
  console.log("PASS Studio bilingual runtime round-trip and reload persistence");
} catch (error) {
  console.error(`FAIL ${error.message || error}`);
  process.exitCode = 1;
} finally {
  ws.close();
}
