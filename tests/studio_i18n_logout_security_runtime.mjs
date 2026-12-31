// Runs after studio_i18n_switch_runtime.mjs in the live_studio test frame.
function signedOut() {
  check(!q("#login-view").hidden && q("#app-view").hidden && !text("#whoami") &&
    !win.sessionStorage.getItem("operonsi.token"), "immediate local logout");
  check(emptyConfig() && !text("#token-detail") && !text("#token-rows") && !text("#profile-rows") &&
    !text("#profile-message") && !text("#personal-mcp-status"), "clear personal displays");
  check(!q("#token-account").value && !q("#token-name").value && !q("#token-scope").value &&
    q("#token-kind").value === "mcp" && q("#token-preset").value === "analysis" &&
    q("#token-expires").value === "7d" && !q("#token-show-revoked").checked &&
    q("#token-issue-form").hidden && q("#refresh-tokens").disabled, "clear credential form");
  check([...doc.querySelectorAll('input[type="password"]')].every(input => !input.value) &&
    !q("#credential-dialog").open && !text("#account-detail") && !text("#account-rows") &&
    !text("#storage-controls") && q("#menu-accounts").hidden, "clear password and management views");
}

function noManagement() {
  check(q("#menu-accounts").hidden && q("#menu-update").hidden && q("#create-account").hidden &&
    !q("[data-reset-password]") && !q("[data-account-action]") && !text("#account-detail") &&
    !text("#account-status") && !text("#storage-controls"), "no former management authority");
}

async function personalCredentials(kind) {
  const name = kind + "-original", pending = kind + "-pending", fresh = kind + "-fresh";
  await profile("alice");
  check(emptyConfig(), "no credentials before issue");
  issue(kind, name);
  await issued(kind, name);
  for (const field of doc.querySelectorAll('#profile-password-form input')) field.value = "unfinished";
  select("#token-preset", "custom");
  q("#token-scope").value = "unfinished";
  select("#token-expires", "90d");
  q("#token-show-revoked").click();
  const exit = hold("/api/auth/logout");
  q("#profile-logout").click();
  signedOut();
  await exit.release();
  signedOut();

  await login("Alice", true);
  const oldProfile = hold("auth.profile");
  await profile("alice");
  await oldProfile.received();
  check(emptyConfig() && text("#token-rows").includes(name), "relogin shows the row but never the key");
  const oldIssue = hold(kind + "-token.issue");
  issue(kind, pending);
  await oldIssue.received();
  const oldKeys = hold(kind + "-token.list");
  q("#refresh-tokens").click();
  await oldKeys.received();
  await logout();
  signedOut();

  await login("Bob", true);
  await profile("bob");
  await wait("new profile", () => q("#profile-rows td")?.textContent === "bob");
  check(emptyConfig() && !text("#token-rows"), "other account starts with no keys");
  const bobIssue = hold(kind + "-token.issue");
  issue(kind, fresh);
  await bobIssue.received();
  const countReads = () => reads.filter(key => key.endsWith("-token.list")).length;
  const before = countReads();
  await oldProfile.release();
  await oldKeys.release();
  await oldIssue.release();
  check(countReads() === before && emptyConfig() && !text("#token-rows") &&
    text("#whoami") === "bob" && text("#profile-rows td") === "bob" && q("#token-account").value === "bob" &&
    q("#token-name").value === fresh, "late issue, list and profile do not affect the new account");
  await bobIssue.release();
  await issued(kind, fresh);
  check(q("#token-rows").rows.length === 1 && text("#token-rows td:nth-child(2)") === "bob",
    "new issue still completes");

  await logout();
  await login("Alice", true);
  await profile("alice");
  check(emptyConfig() && text("#token-rows").includes(name) && text("#token-rows").includes(pending) &&
    !text("#token-rows").includes(fresh), "server committed both Alice keys");
  const revoke = hold(kind + "-token.revoke");
  win.confirm = message => message.includes(kind.toUpperCase());
  const row = [...q("#token-rows").rows].find(item => item.textContent.includes(name));
  row.querySelector("[data-revoke]").click();
  await revoke.received();
  await logout();
  await login("Bob", true);
  await profile("bob");
  const current = countReads();
  await revoke.release(kind === "api");
  check(current === countReads() && !text("#token-detail") && emptyConfig() &&
    q("#token-rows").rows.length === 1 && text("#token-rows").includes(fresh),
    "old revoke success or transport failure cannot overwrite the new session");
  await logout();
  await login("Alice", true);
  await profile("alice");
  check(q("#token-rows").rows.length === 1 && text("#token-rows").includes(pending),
    "original key revoked, pending issue retained");
  await observe({kind, account: text("#whoami"), active: text("#token-rows td:first-child").includes(pending)});
}

async function retireAdminReplies(demote) {
  await logout();
  await observe({probe: "promote"});
  await login("Alice", true);
  const profileRead = hold("auth.profile");
  await profile("alice");
  await profileRead.received();
  await workspacePage("accounts");
  await wait("ordinary administrator controls", () => q('[data-reset-password="bob"]') && q("#limits-user"));
  check(!q('[data-reset-password="owner"]') && !q('[data-account-action="set-role"]'),
    "only the owner can manage administrators or grant privileges");
  const previous = hold("account.list");
  q("#refresh-accounts").click();
  await previous.received();
  const reset = hold("account.reset", true);
  win.confirm = message => message.includes("bob");
  q('[data-reset-password="bob"]').click();
  await wait("administrator confirmation", () => q("#credential-dialog").open);
  check(text("#credential-detail").includes("bob") && text("#credential-detail").includes("alice"),
    "reset targets Bob and requires Alice's approval");
  approve("Alice");
  await reset.received();

  if (demote) {
    await observe({probe: "demote"});
    q("#refresh-accounts").click();
    await wait("administrator rights removed", () => q("#menu-accounts").hidden && !q("[data-reset-password]"));
  } else {
    await logout();
    signedOut();
    await login("Owner", true);
    await workspacePage("accounts");
    await wait("owner authority", () => q('[data-account-action="set-role"][data-account-name="alice"]'));
  }
  const count = () => reads.filter(key => key === "account.list").length;
  const before = count();
  await reset.release();
  await previous.release();
  await profileRead.release();
  check(count() === before && !text("#account-detail"), "retired password response cannot refresh controls");
  if (demote) {
    noManagement();
    check(text("#whoami") === "alice" && !text("#account-rows").includes("bob"), "downgraded profile");
    await profile("alice");
    await wait("ordinary user profile", () => q("#profile-rows tr:nth-child(2) td")?.textContent === "普通用户");
    noManagement();
  } else {
    check(text("#whoami") === "owner" && q('[data-account-action="set-role"][data-account-name="alice"]'),
      "late former administrator profile and account list cannot replace the owner");
  }
  await observe({account: text("#whoami"), demote, latePassword: !!text("#account-detail")});
}
