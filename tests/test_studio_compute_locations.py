"""Exercise Studio's shipped DOM and JS with a controlled HTTP boundary."""
import shutil
import subprocess
from pathlib import Path

import pytest

STUDIO = Path(__file__).resolve().parents[1] / "src/web/v0/studio"


def test_compute_locations_in_browser(tmp_path):
    browser = next((exe for name in ("google-chrome", "chromium", "chromium-browser", "chrome", "msedge")
                    if (exe := shutil.which(name))), None)
    if not browser:
        pytest.skip("Chrome or Chromium is required for the Studio browser regression")
    for asset in ("app.js", "style.css"):
        shutil.copyfile(STUDIO / asset, tmp_path / asset)
    page = tmp_path / "index.html"
    markup = (STUDIO / page.name).read_text(encoding="utf-8")
    script = '<script src="app.js"></script>'
    assert markup.count(script) == 1
    page.write_text(markup.replace(script, "<script>" + FIXTURE + "</script>" + script), encoding="utf-8")
    run = subprocess.run([
        browser, "--headless", "--no-first-run", "--disable-background-networking",
        f"--user-data-dir={tmp_path / 'profile'}", "--virtual-time-budget=5000",
        "--dump-dom", page.as_uri() + "#/remotes",
    ], capture_output=True, encoding="utf-8", timeout=30)
    assert run.returncode == 0, run.stderr
    assert "<body>locations passed</body>" in run.stdout, run.stdout.split("<body")[-1][-700:]


FIXTURE = r"""
sessionStorage.setItem("operon.token", "test");
const local = {local:true, target:"local", account:"Alice", admin:false,
  root_id:"workspace", selectable:true, state:"local"};
const peer = {local:false, target:"cluster", name:"cluster", channel:"ssh", display_target:"compute.test",
  root_id:"executor", account:"Bob", selectable:true, identity_verified:true, logged_in:true, state:"saved",
  session_expires_at:"2099-01-01T00:00:00Z", accounts:{Bob:{expires_at:"2099-01-01T00:00:00Z"}}};
const service = {name:"lab", target:"lab", channel:"https", state:"unverified", next_action:null,
  service_address:"https://lab.example:8443/", selectable:false, identity_verified:false};
const targets = [local, peer, service, {...service, name:"invalid", service_address:"javascript:alert(1)"},
  {...service, name:"broken", state:"unsupported", service_address:null}, ...["expired", "unverified", "unsupported", "sign_in_required"].map(state =>
  ({target:state, name:state, state, local:false, selectable:false, identity_verified:["expired", "sign_in_required"].includes(state)}))];
const tasks = [], queries = [], confirmations = [], capsule = "cap_" + "a".repeat(64);
let allow = false;
let access = {name:"cluster", root_id:"executor", account:"Bob", signed_in:true,
  analysis_submission:false, compute_granted:false, plan_sent:false, quota:null, cost:null};
window.confirm = text => { confirmations.push(text); return allow; };
window.fetch = async (url, options) => {
  const body = JSON.parse(options.body || "{}");
  if (url === "/api/tasks" && options.method === "POST") tasks.push(body);
  if (url === "/api/execute") queries.push(body);
  if (body.command === "remote.check" && !access) {
    return {ok:true, json:async () => ({ok:false, error:{code:"remote_session_revoked"}})};
  }
  const result = ({"remote.check":access, "auth.profile":{username:"Alice",role:"user"}, "root.targets":{targets},
    "analysis.list":{graphs:[],capsules:[{capsule_id:capsule, revision:"b".repeat(64), runs:[]}]}})[body.command] || {};
  const snapshot = structuredClone({ok:true, result});
  return {ok:true, json:async () => snapshot};
};
function check(ok, message) { if (!ok) throw new Error(message); }
async function until(ready, message) {
  for (let i = 0; i < 100; ++i) {
    await new Promise(resolve => setTimeout(resolve, 10));
    if (ready()) return;
  }
  throw new Error(message);
}
function choose(selector, value) {
  const field = document.querySelector(selector);
  field.value = value;
  field.dispatchEvent(new Event("change", {bubbles:true}));
}
async function verifyHttps() {
  const target = {...service, name:"site", target:"site", display_target:"lab.example:8443",
    transport_supported:true, next_action:"remote.connect", accounts:{}};
  let attempts = 0, mode = "denied", releaseCheck, releaseLogout;
  const transport = window.fetch;
  const calls = [];
  const reply = data => ({ok:true, json:async () => structuredClone(data)});
  window.fetch = async (url, options) => {
    const body = JSON.parse(options.body || "{}");
    if (body.command === "analysis.review" && body.args?.target === target.name) {
      return reply({ok:false, error:{code:"remote_session_expired"}});
    }
    if (url !== "/api/execute" || body.args?.name !== target.name) return transport(url, options);
    calls.push(body);
    if (body.command === "remote.add") targets.push(target);
    if (body.command === "remote.connect") {
      if (++attempts === 1) return reply({ok:false, error:{code:"remote_unreachable"}});
      Object.assign(target, {root_id:"peer-id", identity_verified:true, state:"sign_in_required", next_action:"remote.login"});
    }
    if (body.command === "remote.login") {
      const expires = new Date(Date.now() + (mode === "brief" ? 300 : 60000)).toISOString();
      Object.assign(target, {state:"saved", account:"worker", session_expires_at:expires,
        logged_in:true, accounts:{worker:{expires_at:expires}}, next_action:"remote.check"});
      if (mode === "granted") target.accounts.spare = {expires_at:new Date(Date.now() + 250).toISOString()};
      return reply({ok:true, result:{name:"site", root_id:mode === "changed" ? "other" : target.root_id,
        account:target.account, expires_at:expires, compute_granted:mode !== "denied", analysis_submission:false}});
    }
    if (body.command === "remote.check" && mode === "logout") {
      await new Promise(resolve => { releaseCheck = resolve; });
      return reply({ok:true, result:{name:"site", root_id:target.root_id, account:"worker", signed_in:true,
        compute_granted:true, analysis_submission:false, plan_sent:false}});
    }
    if (body.command === "remote.logout") {
      await new Promise(resolve => { releaseLogout = resolve; });
      Object.assign(target, {state:"sign_in_required", logged_in:false, account:"", accounts:{}, session_expires_at:""});
      return reply({ok:true, result:{name:"site", account:"worker", root_id:target.root_id, local_removed:true, remote_revoked:true}});
    }
    if (body.command === "remote.check") return reply({ok:false, error:{code:"remote_session_revoked"}});
    return reply({ok:true, result:target});
  };
  const status = () => $("[data-remote-status=site]")?.innerText || "";
  const retry = () => $("[data-remote-connect=site]");
  const signIn = () => $("[data-remote-login=site]:not([data-remote-account])");
  const probe = () => $("[data-remote-check=site]");
  const credentials = async () => {
    for (const [type, value] of [["text", "worker"], ["password", "test-only"]]) {
      await until(() => $("#credential-dialog").open && $("#credential-input").type === type, "HTTPS " + type);
      check($("#credential-title").innerText.includes("peer-id") && $("#credential-title").innerText.includes("lab.example:8443"),
        "verified destination visible");
      $("#credential-input").value = value;
      $("#credential-confirm").click();
    }
  };
  $("#remote-url").value = "HTTPS://LAB.EXAMPLE:8443";
  $("#remote-add").click();
  $("#remote-add").click();
  await until(() => !$("#remote-add").disabled && retry(), "failed verification keeps address");
  check(!$("#remote-url").value && calls.length === 2 && calls[0].command === "remote.add" &&
    JSON.stringify(calls[0].args) === JSON.stringify({name:"site", channel:"https", target:"HTTPS://LAB.EXAMPLE:8443"}) &&
    calls[1].command === "remote.connect" && JSON.stringify(calls[1].args) === '{"name":"site"}' &&
    !calls.some(q => q.stdin) && !$("#credential-dialog").open && !signIn() && !probe(), "no credentials before verification");
  check($("#remote-status").innerText.includes("未发送密码") && $("#remote-add").innerText.includes("添加并连接"), "Chinese failure");
  choose("#lang", "en");
  check($("#remote-status").innerText.includes("No password was sent"), "localized connection failure");
  retry().click();
  retry().click();
  await credentials();
  await until(() => status().includes("No compute grant") && probe(), "login without compute rights");
  check(calls.length === 4 && attempts === 2 && calls[3].command === "remote.login" &&
    calls[3].args.expected_root_id === target.root_id && calls[3].args.expected_service_address === target.service_address &&
    calls[3].args.username === "worker" && calls[3].args.password_stdin === true && calls[3].stdin === "test-only\n" &&
    !JSON.stringify(calls[3].args).includes("test-only") && !$("#credential-input").value, "bound sign-in");
  const login = async (result, message) => {
    mode = result;
    const previous = signIn();
    previous.click();
    await credentials();
    await until(() => !previous.isConnected && status().includes(message), result);
    check(!$("#run-target option[value=site]") && !$("#remote-rows a"), "cannot submit a capsule or open a workspace");
  };
  await login("changed", "Connectivity not checked");
  await login("granted", "Compute access granted");
  const spare = () => $("[data-remote-use=site][data-remote-account=spare]");
  const cleared = () => !$("#analysis-target option[value=site]") && !$("#analysis-target").value &&
    $("#analysis-review").disabled;
  choose("#analysis-target", "site");
  choose("#lang", "zh");
  check(spare() && status().includes("已获计算授权"), "translated grant");
  await until(() => !spare(), "inactive account expired");
  check(status().includes("已获计算授权") && $("#analysis-target").value === "site" &&
    $("[data-remote-login=site][data-remote-account=spare]"), "keep active grant and allow spare sign-in");
  probe().click();
  choose("#lang", "en");
  check(probe().disabled && status().includes("Checking sign-in"), "pending check survives redraw");
  await until(() => status().includes("Sign-in no longer valid"), "revoked");
  check(cleared() && !status().includes("Compute access granted"), "clear revoked account and grant");
  choose("#lang", "zh");
  check(cleared() && status().includes("登录失效"), "translate revoked sign-in");
  choose("#lang", "en");
  await login("review", "Compute access granted");
  $("#analysis-capsule").value = capsule;
  choose("#analysis-target", "site");
  $("#analysis-review").click();
  await until(() => cleared() && status().includes("Sign-in no longer valid"), "expired while reviewing");
  check($("#analysis-capsule").value === capsule && !tasks.length, "retain local capsule");
  await login("logout", "Compute access granted");
  choose("#analysis-target", "site");
  probe().click();
  allow = true;
  $("[data-remote-logout=site][data-remote-account=worker]").click();
  allow = false;
  check(confirmations.pop()?.includes("worker") && cleared() && releaseLogout, "clear selection during sign-out");
  releaseCheck();
  await new Promise(resolve => setTimeout(resolve, 20));
  check(cleared() && !status().includes("Compute access granted"), "late access after sign-out");
  releaseLogout();
  await until(() => !probe() && $("#remote-status").innerText.includes("Signed out"), "completed sign-out");
  await login("brief", "Compute access granted");
  choose("#analysis-target", "site");
  check($("#analysis-target").value === "site" && !$("#run-target option[value=site]"), "review only");
  await until(() => !probe() && status().includes("Sign-in expired"), "expired grant");
  check(!$("#analysis-target option[value=site]") && !$("#analysis-target").value &&
    $("#analysis-review").disabled, "clear expired review");
  check(!status().includes("Compute access granted") && signIn() && !tasks.length, "sign in again after expiry");
  window.fetch = transport;
}
async function verify() {
  await until(() => !$("#page-remotes").hidden && $("#remote-workspace").innerText.includes("workspace"), "workspace");
  check($("#remote-management").hidden && !$("[data-remote-remove]"), "non-admin controls");
  check(!$("[data-remote-login=unsupported]") && !$("[data-remote-login=unverified]"), "invalid login");
  check(!queries.some(q => q.command.startsWith("remote.")), "unexpected peer probe");
  choose("#lang", "en");
  check($("#remote-rows").innerText.includes("Connectivity not checked"), "saved state");
  check($("#remote-rows").innerText.includes("Sign-in expired"), "expired state");
  const address = [...document.querySelectorAll("#remote-rows .remote-target")].find(el => el.innerText === service.service_address);
  check(address && !address.closest(".remote-root-row").querySelector("button") &&
    !$("#remote-rows a, [data-remote-workspace], #workspace-panel") &&
    $("#remote-rows").innerText.includes("Access checks unavailable") &&
    $("#remote-rows").innerText.match(/Invalid service address/g)?.length === 2 &&
    !$("#remote-rows").innerText.includes("javascript:"), "registration only");
  const branch = address.closest(".remote-branch");
  branch.style.width = "180px";
  check(address.getBoundingClientRect().right <= branch.getBoundingClientRect().right &&
    address.scrollWidth <= address.clientWidth, "full address visible");
  branch.style.width = "";
  check(Array.from($("#analysis-target").options, o => o.value).join() === ",cluster", "review targets");
  const probe = $("[data-remote-check=cluster]");
  check(probe && document.querySelectorAll("[data-remote-check]").length === 1, "check only saved account");
  const checked = async text => {
    probe.click(); probe.click();
    await until(() => !probe.disabled && $("#remote-rows").innerText.includes(text), text);
  };
  await checked("No compute grant");
  access.compute_granted = true;
  await checked("Compute access granted");
  check(["Signed in as Bob", "submission unavailable", "Quota and cost unknown", "No plan sent"].every(
    s => $("#remote-rows").innerText.includes(s)), "capability boundaries");
  access.account = "changed";
  await checked("account changed");
  access = null;
  await checked("Sign-in no longer valid");
  const probes = queries.filter(q => q.command === "remote.check");
  check(probes.length === 4 && probes.every(q => JSON.stringify(q.args) === '{"name":"cluster"}') && !tasks.length, "read-only check");
  $("[data-remote-login=cluster][data-remote-account]").click();
  check($("#credential-input").type === "password" && $("#credential-dialog").open, "login dialog");
  $("#credential-input").value = "fixture-password";
  $("#credential-confirm").click();
  await until(() => queries.some(q => q.command === "remote.login"), "login command");
  const login = queries.find(q => q.command === "remote.login");
  check(login?.args.username === "Bob" && login.stdin === "fixture-password\n" &&
    !("expected_root_id" in login.args) && !("expected_service_address" in login.args) &&
    !JSON.stringify(login.args).includes("fixture-password") && !$("#credential-input").value, "stdin login");
  $("[data-remote-login=cluster]:not([data-remote-account])").click();
  check($("#credential-input").type === "text", "new executor account");
  $("#credential-input").value = "Charlie";
  $("#credential-confirm").click();
  await until(() => $("#credential-dialog").open && $("#credential-input").type === "password", "second prompt");
  $("#credential-input").value = "new-password";
  $("#credential-confirm").click();
  await until(() => queries.some(q => q.command === "remote.login" && q.args.username === "Charlie"), "second login");
  peer.accounts.Charlie = {expires_at:"2099-01-01T00:00:00Z"};
  local.admin = true;
  targets.find(row => row.name === "unverified").next_action = "remote.connect";
  $("#refresh-remotes").click();
  await until(() => !$("#remote-management").hidden, "admin controls");
  const advanced = $("#remote-channel");
  check($("[data-remote-remove=cluster]") && !advanced.checked && $("#remote-ssh").hidden &&
    !$("#remote-service").hidden && $("#remote-management").innerText.includes("Service address") &&
    $("#remote-management").innerText.includes("Advanced") && $("#page-remotes").innerText.includes("local capsules") &&
    $("#remote-management").innerText.includes("HTTPS host") &&
    $("#page-remotes").innerText.includes("cannot submit capsules remotely"), "default to the service address");
  check($("[data-remote-remove=lab]") && !$("#remote-rows a, [data-remote-workspace], #workspace-panel"),
    "only connection management for admins");
  // A background tab can wake after expiry before the timer has redrawn the account row.
  const now = Date.now;
  try {
    Date.now = () => Date.parse(peer.accounts.Charlie.expires_at) + 1;
    $("[data-remote-use=cluster]").click();
    check(!$("[data-remote-use=cluster]") && !queries.some(q => q.command === "remote.use"), "late click on expired account");
  } finally { Date.now = now; }
  $("#refresh-remotes").click();
  await until(() => $("[data-remote-use=cluster]"), "refresh saved accounts");
  $("[data-remote-use=cluster]").click();
  await until(() => queries.some(q => q.command === "remote.use" && q.args.account === "Charlie"), "account switch");
  $("[data-remote-connect=unverified]").click();
  await until(() => queries.some(q => q.command === "remote.connect" && q.args.name === "unverified"), "verify");
  $("#remote-name").value = "new-cluster";
  $("#remote-url").value = "https://service.example";
  advanced.click();
  check(!$("#remote-ssh").hidden && $("#remote-service").hidden, "SSH fields");
  $("#remote-ssh-host").value = "new.test";
  $("#remote-add").click();
  await until(() => queries.some(q => q.command === "remote.add" && q.args.name === "new-cluster" &&
    q.args.channel === "ssh" && q.args.ssh_host === "new.test" && !("target" in q.args)), "save SSH profile");
  await until(() => !$("#remote-name").value, "SSH saved");
  check(!advanced.checked && !$("#remote-url").value && !$("#remote-service").hidden, "reset address form");
  $("#remote-name").value = "site";
  advanced.click();
  $("#remote-identity").value = "ssh-only";
  advanced.click();
  check($("#remote-ssh").hidden && !$("#remote-service").hidden, "HTTPS fields");
  for (const bad of ["http://lab", "https://user:secret@lab", "https://lab?secret", "https://lab/mcp", "https://lab/#secret",
    "https://127.1", "https://0x7f000001", "https://lab:080", "https://0.0.0.0", "https://[::]", "https://lab..example"]) {
    $("#remote-url").value = bad;
    $("#remote-add").click();
    check(!queries.some(q => q.args?.name === "site") && !$("#remote-status").hidden, "reject before submission");
  }
  choose("#lang", "zh");
  check($("#remote-status").innerText.includes("HTTPS 服务地址") && $("#remote-service").innerText.includes("服务地址"), "address hint in Chinese");
  await verifyHttps();
  advanced.click();
  check(!$("#remote-ssh").hidden && $("#remote-service").hidden && $("#remote-status").hidden, "return to SSH");
  check(!queries.some(q => q.command.startsWith("workspace.")), "no remote files");
  location.hash = "#/capsules";
  await until(() => !$("#page-capsules").hidden && $("#run-capsule option[value=" + capsule + "]"), "capsules page");
  const target = $("#run-target"), start = $("#run-capsule-start");
  check(!$("#page-capsules").hidden && !target.value && start.disabled, "explicit choice");
  check(Array.from(target.options, o => o.value).join() === ",local", "SSH sign-in cannot receive a run");
  choose("#run-capsule", capsule);
  choose("#run-target", "cluster");
  start.click();
  check(!target.value && start.disabled && !tasks.length && !confirmations.length, "no SSH submission or fallback");
  peer.channel = "loopback";
  const listed = () => queries.filter(q => q.command === "analysis.list").length;
  const before = listed();
  $("#refresh-runs").click();
  await until(() => listed() > before, "refresh");
  check(Array.from(target.options, o => o.value).join() === ",local", "no delegation through a loopback profile");
  choose("#run-target", "cluster");
  start.click();
  check(!target.value && start.disabled && !tasks.length && !confirmations.length, "no remote fallback");
  for (const key of ["root_id", "account", "session_expires_at"]) {
    choose("#run-target", "local");
    await until(() => !start.disabled, "ready on local root");
    local[key] = key === "session_expires_at" ? "2099-01-02T00:00:00Z" : local[key] + "2";
    start.click();
    await until(() => !target.value, "reset " + key);
    check(!tasks.length && start.disabled && !confirmations.length, "stale " + key);
  }
  choose("#run-target", "local");
  local.selectable = false;
  start.click();
  await until(() => !target.value && target.options.length === 1, "lost access");
  check(start.disabled && !tasks.length && !queries.some(q => ["analysis.run", "analysis.submit", "remote.run"].includes(q.command)),
    "no execution if identity or authorization changed");
}
window.addEventListener("load", () => verify().then(() => {
  document.body.textContent = "locations passed";
}).catch(error => { document.body.textContent = error.stack + " " + $("#fatal").textContent; }));
"""
