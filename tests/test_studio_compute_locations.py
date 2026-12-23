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
const workspace = {name:"studio", target:"studio", channel:"https", state:"workspace_link", next_action:"open_in_browser",
  workspace_url:"https://lab.example:8443/", selectable:false, identity_verified:false};
const targets = [local, peer, workspace, {...workspace, name:"invalid", workspace_url:"javascript:alert(1)"}, ...["expired", "unverified", "unsupported", "sign_in_required"].map(state =>
  ({target:state, name:state, state, local:false, selectable:false, identity_verified:["expired", "sign_in_required"].includes(state)}))];
const tasks = [], queries = [], confirmations = [];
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
    "capsule.list":{capsules:[{capsule_id:"frozen",step_count:1}]}})[body.command] || {};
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
async function verify() {
  await until(() => !$("#page-remotes").hidden && $("#remote-workspace").innerText.includes("workspace"), "workspace");
  check($("#remote-management").hidden && !$("[data-remote-remove]"), "non-admin controls");
  check(!$("[data-remote-login=unsupported]") && !$("[data-remote-login=unverified]"), "invalid login");
  check(!queries.some(q => q.command.startsWith("remote.")), "unexpected peer probe");
  choose("#lang", "en");
  check($("#remote-rows").innerText.includes("Connectivity not checked"), "saved state");
  check($("#remote-rows").innerText.includes("Sign-in expired"), "expired state");
  const links = document.querySelectorAll("#remote-rows a");
  check(links.length === 1 && links[0].href === workspace.workspace_url && links[0].target === "_blank" &&
    links[0].relList.contains("noopener") && links[0].relList.contains("noreferrer") &&
    links[0].innerText.includes(workspace.workspace_url) && !links[0].closest(".remote-root-row").querySelector("button"), "browser only");
  const branch = links[0].closest(".remote-branch");
  branch.style.width = "180px";
  check(links[0].getBoundingClientRect().right <= branch.getBoundingClientRect().right &&
    links[0].scrollWidth <= links[0].clientWidth, "full address visible");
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
  check(!$("#remote-channel option[value=https]").disabled && $("[data-remote-remove=cluster]"), "admin profile");
  $("[data-remote-use=cluster]").click();
  await until(() => queries.some(q => q.command === "remote.use" && q.args.account === "Charlie"), "account switch");
  $("[data-remote-connect=unverified]").click();
  await until(() => queries.some(q => q.command === "remote.connect" && q.args.name === "unverified"), "verify");
  $("#remote-name").value = "new-cluster";
  $("#remote-ssh-host").value = "new.test";
  $("#remote-add").click();
  await until(() => queries.some(q => q.command === "remote.add" && q.args.name === "new-cluster" &&
    q.args.channel === "ssh" && q.args.ssh_host === "new.test"), "save SSH profile");
  await until(() => !$("#remote-name").value, "SSH saved");
  $("#remote-name").value = "site";
  $("#remote-identity").value = "ssh-only";
  choose("#remote-channel", "https");
  check($("#remote-ssh").hidden && !$("#remote-service").hidden, "HTTPS fields");
  for (const bad of ["http://lab", "https://user:secret@lab", "https://lab?secret", "https://lab/mcp", "https://lab/#secret",
    "https://127.1", "https://0x7f000001", "https://lab:080", "https://0.0.0.0", "https://[::]", "https://lab..example"]) {
    $("#remote-url").value = bad;
    $("#remote-add").click();
    check(!queries.some(q => q.args?.name === "site") && !$("#remote-status").hidden, "reject before submission");
  }
  choose("#lang", "zh");
  check($("#remote-status").innerText.includes("HTTPS 服务地址") && $("#remote-service").innerText.includes("服务地址"), "address hint in Chinese");
  $("#remote-url").value = workspace.workspace_url;
  $("#remote-add").click();
  await until(() => !$("#remote-url").value, "HTTPS saved");
  const site = queries.filter(q => q.args?.name === "site");
  check(site.length === 1 && site[0].command === "remote.add" && !site[0].stdin &&
    JSON.stringify(site[0].args) === JSON.stringify({name:"site", channel:"https", target:workspace.workspace_url}), "no SSH fields");
  choose("#lang", "en");
  check($("#remote-status").innerText.includes("Updated location site"), "localized save");
  choose("#remote-channel", "ssh");
  check(!$("#remote-ssh").hidden && $("#remote-service").hidden && $("#remote-status").hidden, "return to SSH");
  location.hash = "#/capsules";
  await until(() => !$("#page-capsules").hidden && $("#run-capsule option[value=frozen]"), "capsules page");
  const target = $("#run-target"), start = $("#run-capsule-start");
  check(!$("#page-capsules").hidden && !target.value && start.disabled, "explicit choice");
  check(Array.from(target.options, o => o.value).join() === ",local", "SSH sign-in cannot receive a run");
  choose("#run-capsule", "frozen");
  choose("#run-target", "cluster");
  start.click();
  check(!target.value && start.disabled && !tasks.length && !confirmations.length, "no SSH submission or fallback");
  peer.channel = "loopback";
  $("#refresh-runs").click();
  await until(() => target.options.length === 3, "local loopback authorized for the fixture");
  check(Array.from(target.options, o => o.value).join() === ",local,cluster", "unavailable target");
  choose("#run-capsule", "frozen");
  choose("#run-target", "cluster");
  check(!start.disabled && $("#run-hint").innerText.includes("manifest"), "delegation notice");
  start.click();
  await until(() => !start.disabled, "cancellation");
  check(!tasks.length && confirmations.length === 1 && ["executor", "Bob", "parameters", "raw inputs", "operator source", "quotas", "frozen"]
    .every(text => confirmations[0].includes(text)), "cancel delegation");
  allow = true;
  for (const key of ["root_id", "account", "session_expires_at"]) {
    peer[key] = key === "session_expires_at" ? "2099-01-02T00:00:00Z" : peer[key] + "2";
    start.click();
    await until(() => !target.value, "reset " + key);
    check(!tasks.length && !target.value && start.disabled && confirmations.length === 1, "stale " + key);
    choose("#run-target", "cluster");
  }
  peer.selectable = false;
  start.click();
  await until(() => !target.value && target.options.length === 2, "lost access");
  check(start.disabled && !tasks.length && confirmations.length === 1, "no fallback to local");
  peer.selectable = true;
  $("#refresh-runs").click();
  await until(() => target.options.length === 3, "regained access");
  choose("#run-target", "cluster");
  start.click();
  start.click();
  await until(() => !$("#page-receipts").hidden, "remote receipt");
  check(tasks.length === 1 && tasks[0].command === "remote.run" && tasks[0].args.name === "cluster" &&
    tasks[0].args.expected_root_id === peer.root_id && tasks[0].args.expected_account === peer.account &&
    tasks[0].args.capsule === "frozen" && location.hash === "#/receipts", "bound remote run");
  location.hash = "#/capsules";
  await until(() => !$("#page-capsules").hidden, "back to capsules");
  choose("#run-target", "local");
  start.click();
  await until(() => !$("#page-receipts").hidden, "local receipt");
  check(tasks.length === 2 && tasks[1].command === "run.run" && confirmations.length === 2 &&
    Object.keys(tasks[1].args).join() === "capsule", "local-only arguments");
}
window.addEventListener("load", () => verify().then(() => {
  document.body.textContent = "locations passed";
}).catch(error => { document.body.textContent = error.stack + " " + $("#fatal").textContent; }));
"""
