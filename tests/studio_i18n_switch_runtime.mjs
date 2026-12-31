// Injected into live_studio's test frame. Hold completed HTTPS replies without
// replacing Studio's DOM, renderers, commands, or the server response data.
const win = doc.defaultView;
const q = selector => doc.querySelector(selector);
const text = selector => q(selector).textContent.trim();
const send = win.fetch.bind(win);
const gates = new Map();
const reads = [];

win.fetch = async (url, options) => {
  const body = url === "/api/execute" ? JSON.parse(options.body) : null;
  const key = body?.command || url;
  reads.push(key);
  const gate = gates.get(key);
  if (!gate || (gate.confirmed && !body?.ticket)) return send(url, options);
  gates.delete(key);
  const response = await send(url, options);
  const reply = await response.clone().json();
  gate.ok = response.ok && (!body || reply.ok);
  const drop = await new Promise(done => { gate.resume = done; });
  if (drop) {
    gate.finished = true;
    throw new TypeError("Test transport disconnected");
  }
  const read = response.json.bind(response);
  response.json = async () => {
    try { return await read(); }
    finally { gate.finished = true; }
  };
  return response;
};

function hold(key, confirmed = false) {
  check(!gates.has(key), "one held request per command");
  const gate = {confirmed};
  gates.set(key, gate);
  async function received() {
    await wait("receive " + key, () => gate.resume);
    check(gate.ok, "successful live response for " + key);
  }
  return {
    received,
    async release(drop = false) {
      await received();
      gate.resume(drop);
      await wait("consume " + key, () => gate.finished);
    },
  };
}

function select(selector, value) {
  const field = q(selector);
  field.value = value;
  check(field.value === value, selector + " available");
  field.dispatchEvent(new win.Event("change", {bubbles: true}));
}

function language(lang) {
  check(q("#lang").value !== lang, "direction of language switch");
  select("#lang", lang);
  check(doc.documentElement.lang === (lang === "zh" ? "zh-CN" : "en"), "synchronous page language");
}

function saved(lang) {
  return wait("stored language", () => text("#preferences-status") ===
    (lang === "zh" ? "已保存到账户。" : "Saved to your account."));
}

async function profile(account) {
  await workspacePage("profile");
  await wait("personal keys for " + account, () => !q("#token-issue-form").hidden &&
    q("#token-account").value === account && text("#personal-mcp-status"));
  check(q("#token-account").readOnly, "issue only for signed-in account");
}

function issue(kind, name) {
  select("#token-kind", kind);
  q("#token-name").value = name;
  q("#token-issue").click();
}

function emptyConfig() {
  return !text("#token-client-config-text") && q("#token-client-config").hidden && q("#token-copy-config").disabled;
}

async function issued(kind, name) {
  await wait("one-time " + kind + " config", () => !q("#token-client-config").hidden &&
    !q("#token-copy-config").disabled && text("#token-rows").includes(name));
  const config = JSON.parse(text("#token-client-config-text"));
  const client = kind === "api" ? config : config.mcpServers.operonsi;
  check(client.url === win.location.origin + (kind === "api" ? "/api/execute" : "/mcp") &&
    /^Bearer \S+$/.test(client.headers.Authorization), "one-time client configuration");
}

function approve(actor) {
  const input = q("#credential-input");
  check(q("#credential-dialog").open && input.type === "password" && !input.value, "fresh password prompt");
  input.value = actor + "-Test-12345";
  q("#credential-form").requestSubmit();
  check(!input.value && !q("#credential-dialog").open && !text("#credential-detail"), "clear confirmation");
}

async function switchProfile() {
  const service = hold("/api/mcp-service");
  await workspacePage("profile");
  await service.received();
  check(text("#token-status") === "正在读取个人密钥…" && !text("#token-rows"), "initial key loading");
  await service.release(true);
  await wait("unavailable status", () => text("#personal-mcp-status") === "暂时无法读取 MCP 服务状态。");
  const retry = hold("/api/mcp-service");
  language("en");
  check(text("#personal-mcp-status") === "MCP status is unavailable." && q("#personal-mcp-endpoint").hidden &&
    text("#token-status") === "No personal keys issued.", "translate unavailable state before retry");
  await retry.release();
  await wait("real MCP service", () => text("#personal-mcp-status") === "Each MCP key connects independently.");
  check(text("#personal-mcp-endpoint") === win.location.origin + "/mcp", "same HTTPS origin");
  await saved("en");
  issue("mcp", "sample-client");
  await issued("mcp", "sample-client");
  const current = q("#profile-current-password"), next = q("#profile-new-password");
  const validate = () => q("#profile-password-form").requestSubmit();
  validate();
  check(text("#profile-message") === "Enter the current password.", "missing current password");
  current.value = "draft";
  validate();
  check(text("#profile-message") === "Enter a new password.", "missing new password");
  next.value = "pending";
  validate();

  function snapshot(zh) {
    check(text("#profile-rows tr:first-child th") === (zh ? "用户名" : "Username") &&
      text("#profile-rows tr:first-child td") === "alice" &&
      text("#profile-rows tr:nth-child(2) td") === (zh ? "普通用户" : "User"), "profile snapshot");
    check(text("#profile-message") === (zh ? "两次输入的新密码不一致。" : "The new passwords do not match.") &&
      current.value === "draft" && next.value === "pending", "translated validation preserves edits");
    check(text("#profile-mcp h3") === (zh ? "个人密钥" : "Personal credentials") &&
      text("#token-rows td:first-child").includes("sample-client") &&
      text("#token-rows td:nth-child(6)") === (zh ? "有效" : "active") &&
      text("#token-rows [data-revoke]") === (zh ? "撤销" : "Revoke") &&
      text("#personal-mcp-status") === (zh ? "每个 MCP 密钥可独立连接。" : "Each MCP key connects independently."),
      "personal key snapshot");
  }
  snapshot(false);
  const oldProfile = hold("auth.profile"), oldKeys = hold("mcp-token.list");
  language("zh");
  snapshot(true);
  check(emptyConfig() && !text("#token-detail"), "language change clears one-time configuration");
  await Promise.all([oldProfile.received(), oldKeys.received(), saved("zh")]);
  language("en");
  snapshot(false);
  await saved("en");

  win.confirm = message => message.startsWith("Revoke MCP key ");
  q("#token-rows [data-revoke]").click();
  await wait("revoked key removed", () => !text("#token-rows") && text("#token-detail").startsWith("Revoked MCP token"));
  await oldKeys.release();
  await oldProfile.release(true);
  check(!text("#token-rows") && text("#profile-message") === "The new passwords do not match.",
    "older success and older failure ignored");
  language("zh");
  check(text("#token-detail").startsWith("已撤销 MCP 令牌") &&
    text("#token-status") === "尚未签发个人密钥。", "localized revoke receipt");
  await saved("zh");
  q("#token-show-revoked").click();
  await wait("revocation persisted", () => text("#token-rows").includes("已撤销"));
  check(!q("#token-rows [data-revoke]") && emptyConfig(), "revoked key cannot be used again");

  // The server has issued an API credential, but Studio still awaits its key list.
  const postIssue = hold("api-token.list");
  issue("api", "recent-client");
  await postIssue.received();
  check(emptyConfig() && text("#token-detail").includes("只显示这一次"), "waiting for the post-issue refresh");
  language("en");
  check(emptyConfig() && !text("#token-detail"), "clear the pending one-time receipt");
  await wait("latest list includes committed key", () => text("#token-rows").includes("recent-client"));
  await saved("en");
  await postIssue.release();
  check(emptyConfig() && !text("#token-detail"), "a delayed list cannot restore the configuration");
  await observe({profile: text("#whoami"), recovered: !q("#personal-mcp-endpoint").hidden,
    revoked: text("#token-rows").includes("revoked"), configsCleared: emptyConfig()});
}

async function switchStatus() {
  await workspacePage("preferences");
  await wait("initial root status and history", () => text("#connection") === "连接正常" &&
    text("#receipts-updated").startsWith("更新于 "));
  const version = text(".brand strong .muted");
  const receipts = () => reads.filter(key => key.startsWith("/api/receipts?")).length;
  const before = receipts();
  function snapshot(zh, online) {
    check(text("#connection") === (online ? (zh ? "连接正常" : "Connected") : (zh ? "连接中断" : "Connection lost")),
      "connection label");
    check(text(".brand strong .muted") === version &&
      q("#connection-state").title === (zh ? "产品 " : "Product ") + version, "version in status badge");
    check(text("#receipts-updated").startsWith(zh ? "更新于 " : "Updated ") &&
      text("#receipt-page-info") === (zh ? "第 1 / 1 页 · 已载入 0 条" : "Page 1 / 1 · 0 loaded"), "receipts");
    if (online) {
      check(text("#overview-cards .b80-card span") === (zh ? "账户" : "Accounts"), "cached status counts");
    } else {
      check(!text("#overview-cards") && !q("#overview-warnings").hidden &&
        text("#overview-live") === (zh ? "暂时无法读取本根状态。" : "Could not read the root status right now."),
        "localize connection error");
    }
  }
  const slow = hold("/api/status"), write = hold("/api/preferences");
  language("en");
  snapshot(false, true);
  await Promise.all([slow.received(), write.received()]);
  language("zh");
  snapshot(true, true);
  await write.release();
  await saved("zh");
  await slow.release(true);
  snapshot(true, true);

  const unavailable = hold("/api/status");
  language("en");
  await unavailable.release(true);
  await saved("en");
  snapshot(false, false);
  const recovery = hold("/api/status");
  language("zh");
  snapshot(true, false);
  await recovery.release();
  await saved("zh");
  snapshot(true, true);
  check(receipts() === before, "language switch does not reload receipt history");
  await observe({version, recovered: q("#connection").classList.contains("ok"), language: q("#lang").value});
}

async function switchAccounts() {
  await logout();
  await login("Owner", true);
  await workspacePage("accounts");
  const reset = user => q('[data-reset-password="' + user + '"]');
  await wait("owner controls", () => reset("alice"));
  const created = [];
  for (const lang of ["en", "zh"]) {
    const zh = lang === "zh", name = "new-" + lang;
    const oldList = hold("account.list");
    language(lang);
    check(text("#account-rows").includes(zh ? "管理员（所有者）" : "Admin (owner)") &&
      !reset("owner") && !q('[data-account-name="owner"]') &&
      reset("bob").textContent === (zh ? "重置密码" : "Reset password") &&
      text('[data-account-name="alice"][data-account-action="set-role"]') === (zh ? "提升为管理员" : "Promote"),
      "localized owner authority");
    check(!text("#account-detail"), "discard previous one-time password on translation");
    await Promise.all([oldList.received(), saved(lang)]);
    q("#create-account").click();
    check(q("#credential-input").type === "text" &&
      text("#credential-detail") === (zh ? "新账户为普通用户。" : "The new account starts as an ordinary user."),
      "new account role prompt");
    q("#credential-input").value = name;
    q("#credential-form").requestSubmit();
    await wait("creation confirmation", () => q("#credential-dialog").open && q("#credential-input").type === "password");
    check(text("#credential-detail").includes(name) &&
      text("#credential-detail").includes(zh ? "owner (管理员)" : "owner (Admin)"), "acting administrator");
    approve("Owner");
    await wait("new ordinary user", () => reset(name));
    check(text("#account-detail").startsWith((zh ? "已创建普通用户 " : "Created user ") + name),
      "one-time creation confirmation");
    await oldList.release();
    check(reset(name) && reset(name).closest("tr").cells[1].textContent === (zh ? "普通用户" : "User"),
      "late account list cannot erase creation");
    created.push(reset(name).closest("tr").cells[0].textContent);
  }
  await logout();
  check(!text("#account-detail") && !text("#account-rows"), "clear last creation confirmation");
  await observe({created});
}
