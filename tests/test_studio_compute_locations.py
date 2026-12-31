"""Exercise Studio's shipped DOM and JS with a controlled HTTP boundary."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from operonsi import analysis, analysis_files

STUDIO = Path(__file__).resolve().parents[1] / "src/web/v0/studio"


def _capsules(tmp_path):
    # Keep real frozen manifests and operator documentation in the canvas review.
    workspace = analysis.Workspace(tmp_path / "data", {"username": "alice", "created_at": "test"})
    revision = workspace.save(json.dumps(analysis._region_graph("region", "count")))["revision"]
    source = analysis_files.import_csv(workspace, "data.csv", "region,count\n142,4\n")
    plans = {}
    for local in (False, True):
        capsule = analysis_files.build(workspace, revision, {"csv": source}, local_inputs=local)["capsule_id"]
        plans[capsule] = workspace.preview(capsule, expanded=True)
    return {"plans": plans, "listing": workspace.list()}


def test_compute_locations_in_browser(tmp_path):
    browser = next((exe for name in ("google-chrome", "chromium", "chromium-browser", "chrome", "msedge")
                    if (exe := shutil.which(name))), None)
    if not browser:
        pytest.skip("Chrome or Chromium is required for the Studio browser regression")
    for asset in ("app.js", "style.css"):
        shutil.copyfile(STUDIO / asset, tmp_path / asset)
    page = tmp_path / "index.html"
    markup = (STUDIO / page.name).read_text(encoding="utf-8")
    import re
    script = re.search(r'<script src="app\.js(?:\?[^"]*)?"></script>', markup).group()
    assert markup.count(script) == 1
    data = json.dumps(_capsules(tmp_path)).replace("<", r"\u003c")
    fixture = FIXTURE.replace("/*capsules*/", data)
    page.write_text(markup.replace(script, "<script>" + fixture + "</script>" + script), encoding="utf-8")
    run = subprocess.run([
        browser, "--headless", "--no-first-run", "--disable-background-networking",
        f"--user-data-dir={tmp_path / 'profile'}", "--virtual-time-budget=12000",
        "--dump-dom", page.as_uri() + "#/remotes",
    ], capture_output=True, encoding="utf-8", timeout=30)
    assert run.returncode == 0, run.stderr
    body = run.stdout.partition("<body")[2].partition(">")[2].partition("</body>")[0]
    assert body == "locations passed", body[-700:]


FIXTURE = r"""
sessionStorage.setItem("operonsi.token", "alice");
const {plans, listing} = /*capsules*/;
const capsule = listing.capsules.find(row => !row.local_only).capsule_id;
const localCapsule = listing.capsules.find(row => row.local_only).capsule_id;
const local = {local:true, target:"local", channel:"local", account:"alice", role:"user", admin:false,
  root_id:"workspace", selectable:true, state:"local"};
const peer = {local:false, target:"cluster", name:"cluster", channel:"https", display_target:"compute.test",
  service_address:"https://compute.test/", transport_supported:true, root_id:"executor", account:"Bob",
  selectable:false, identity_verified:true, logged_in:true, state:"saved", next_action:"remote.check",
  session_expires_at:"2099-01-01T00:00:00Z", accounts:{Bob:{expires_at:"2099-01-01T00:00:00Z"}}};
const service = {name:"lab", target:"lab", local:false, channel:"https", state:"unverified", next_action:null,
  service_address:"https://lab.example:8443/", selectable:false, identity_verified:false};
const targets = [local, peer, service, {...service, name:"invalid", target:"invalid", service_address:"javascript:alert(1)"},
  {...service, name:"broken", target:"broken", state:"unsupported", service_address:null},
  {...peer, name:"expired", target:"expired", state:"expired", logged_in:false, account:"past",
    accounts:{past:{expires_at:"2020-01-01T00:00:00Z"}}, session_expires_at:"2020-01-01T00:00:00Z"},
  {...service, name:"unverified", target:"unverified", transport_supported:true, next_action:"remote.connect"},
  {...peer, name:"signed-out", target:"signed-out", state:"sign_in_required", logged_in:false, account:"", accounts:{}}];
const tasks = [], queries = [], confirmations = [];
const preferences = new Map();
let allow = false;
let access = {name:"cluster", root_id:"executor", account:"Bob", signed_in:true,
  analysis_submission:true, plan_sent:false};
const reply = data => new Response(JSON.stringify(data), {headers:{"Content-Type":"application/json"}});
const noSubmission = () => !tasks.length && !queries.some(q =>
  ["analysis.run", "analysis.submit", "analysis.delegate", "remote.run"].includes(q.command));
window.confirm = text => { confirmations.push(text); return allow; };
window.fetch = async (url, options) => {
  const body = JSON.parse(options.body || "{}");
  if (url === "/api/auth/login") return reply({token:body.account, account:{username:body.account,role:body.account}});
  const actor = options.headers.authorization?.slice(7);
  if (url === "/api/status") return reply({
    compute_service:{url:"https://compute.example:8443",ca:"public_ca_fixture"},
    listeners:{
      studio:{host:"127.0.0.1",port:8765,scheme:"http",url:"https://lab.example:8765"},
      compute:{host:"::",port:8443,scheme:"https",url:"https://compute.example:8443"},
      mcp:{host:"127.0.0.1",port:8766,scheme:"http",url:"https://lab.example:9443/mcp"}
    }
  });
  if (url === "/api/preferences") {
    const saved = preferences.get(actor) || {theme:"auto", language:"zh", start_page:"remotes"};
    preferences.set(actor, Object.assign(saved, body));
    return reply({preferences:saved});
  }
  if (url === "/api/tasks" && options.method === "POST") tasks.push(body);
  if (url === "/api/execute") queries.push(body);
  if (body.command === "remote.check" && !access) return reply({ok:false, error:{code:"remote_session_revoked"}});
  if (body.command === "remote.use") {
    peer.account = body.args.account;
    peer.session_expires_at = peer.accounts[peer.account].expires_at;
  }
  if (body.command === "remote.login") {
    peer.account = body.args.username;
    peer.accounts[peer.account] = {expires_at:peer.session_expires_at};
  }
  if (body.command === "remote.remove") {
    const index = targets.findIndex(row => !row.local && row.name === body.args.name);
    if (index < 0 || actor !== "alice") return reply({ok:false,error:{code:"remote_unknown"}});
    targets.splice(index, 1);
  }
  const owned = actor === "alice" ? targets : [
    {local:true, target:"local", account:actor, role:actor, admin:true, root_id:"workspace", selectable:true, state:"local"},
    {...service, name:"cluster", target:"cluster", service_address:"https://" + actor + ".example/"}];
  const result = ({"remote.check":access, "auth.profile":{username:actor,role:owned[0].role},
    "root.targets":{targets:owned}, "analysis.list":actor === "alice" ? listing : {graphs:[],capsules:[]},
    "analysis.preview":actor === "alice" && plans[body.args?.capsule],
    "analysis.discover":{operators:[]}})[body.command] || {};
  return reply({ok:true, result});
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
  let attempts = 0, mode = "initial", releaseCheck, releaseLogout;
  const transport = window.fetch;
  const calls = [];
  window.fetch = async (url, options) => {
    const body = JSON.parse(options.body || "{}");
    if (body.command === "analysis.review" && body.args?.target === target.name) {
      calls.push(body);
      if (mode === "review") return reply({ok:false, error:{code:"remote_session_expired"}});
      const {capsule_id, revision, plan_bytes, input_bytes, inputs, operators, graph} = plans[capsule];
      return reply({ok:true, result:{capsule_id, revision, plan_bytes, input_bytes, inputs, operators,
        target:{name:target.name, root_id:target.root_id, account:target.account}, sent:false, signed_in:true,
        analysis_submission:true, steps:graph.nodes.length, confirmation:"c".repeat(64)}});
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
        account:target.account, expires_at:expires, analysis_submission:true}});
    }
    if (body.command === "remote.check" && mode === "logout") {
      await new Promise(resolve => { releaseCheck = resolve; });
      return reply({ok:true, result:{name:"site", root_id:target.root_id, account:"worker", signed_in:true,
        analysis_submission:true, plan_sent:false}});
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
  $("#remote-url").value = "LAB.EXAMPLE";
  $("#remote-add").click();
  $("#remote-add").click();
  await until(() => !$("#remote-add").disabled && retry(), "failed verification keeps address");
  check(!$("#remote-url").value && calls.length === 2 && calls[0].command === "remote.add" &&
    JSON.stringify(calls[0].args) === JSON.stringify({name:"site", channel:"https", target:"https://LAB.EXAMPLE:8443"}) &&
    calls[1].command === "remote.connect" && JSON.stringify(calls[1].args) === '{"name":"site"}' &&
    !calls.some(q => q.stdin) && !$("#credential-dialog").open && !signIn() && !probe(), "no credentials before verification");
  check($("#remote-status").innerText.includes("未发送密码") && $("#remote-add").innerText.includes("添加并连接"), "Chinese failure");
  choose("#lang", "en");
  check($("#remote-status").innerText.includes("No password was sent"), "localized connection failure");
  retry().click();
  retry().click();
  await credentials();
  await until(() => status().includes("Ready to submit") && probe(), "ordinary account can submit");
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
  await login("changed", "Connection not checked");
  await login("granted", "Ready to submit");
  const spare = () => $("[data-remote-use=site][data-remote-account=spare]");
  const cleared = () => !$("#run-target option[value=site]") && !$("#run-target").value &&
    $("#run-capsule-start").disabled && noSubmission();
  choose("#lang", "zh");
  check(spare() && status().includes("可提交委托"), "translated grant");
  await until(() => !spare(), "inactive account expired");
  check(status().includes("可提交委托") && cleared() &&
    $("[data-remote-login=site][data-remote-account=spare]"), "keep active grant and allow spare sign-in");
  probe().click();
  choose("#lang", "en");
  check(probe().disabled && status().includes("Checking connection"), "pending check survives redraw");
  await until(() => status().includes("Sign-in no longer valid"), "revoked");
  check(cleared() && !status().includes("Ready to submit"), "clear revoked account and grant");
  choose("#lang", "zh");
  check(cleared() && status().includes("登录失效"), "translate revoked sign-in");
  choose("#lang", "en");
  await login("review", "Ready to submit");
  const review = async id => {
    location.hash = "#/capsules";
    const open = () => $('[data-capsule-open="' + id + '"]');
    await until(() => !$("#page-capsules").hidden && open(), "load my capsules");
    open().click();
    await until(() => $("#canvas-review-dialog").open && $("#canvas-target"), "review on canvas");
    check($("#canvas-review-dialog").innerText.includes(id) && $("#canvas-target").value === "local",
      "review the frozen capsule on this root by default");
  };
  const reviews = () => calls.filter(q => q.command === "analysis.review");
  await review(localCapsule);
  check($("#canvas-target").disabled && $("#canvas-target").options.length === 1 && !reviews().length,
    "reference-only capsule cannot be delegated");
  $("#canvas-close-review").click();
  await review(capsule);
  check(Array.from($("#canvas-target").options, o => o.value).join() === "local,cluster,site" && !reviews().length,
    "only valid HTTPS sessions offered for explicit review");
  const submit = () => $("#canvas-confirm-submit");
  choose("#canvas-target", "site");
  check(submit().disabled, "review required before delegation");
  await until(() => $("#canvas-review-note").innerText.includes("remote_session_expired"), "expired while reviewing");
  check(submit().disabled && $("#canvas-review-dialog").innerText.includes(capsule) && noSubmission(),
    "keep local capsule without fallback after expiry");
  const request = reviews()[0];
  check(request.args.capsule === capsule && request.args.expected_root_id === target.root_id &&
    request.args.expected_account === "worker" && !request.stdin && Object.keys(request.args).length === 4,
    "review identifies the capsule, destination and current account without sending a plan");
  $("#canvas-close-review").click();
  location.hash = "#/remotes";
  await until(() => !$("#page-remotes").hidden && signIn(), "return to saved connection");
  await login("retry", "Ready to submit");
  await review(capsule);
  choose("#canvas-target", "site");
  await until(() => !submit().disabled, "review after fresh login");
  check(reviews().length === 2 && !$("#canvas-target-summary").innerText.includes("Quota") &&
    $("#canvas-target-summary").innerText.includes("worker") && $("#canvas-review-note").innerText.includes("all inputs") &&
    noSubmission(), "explicit confirmation still required after retry");
  $("#canvas-close-review").click();
  location.hash = "#/remotes";
  await until(() => !$("#page-remotes").hidden && signIn(), "return without sending");
  await login("logout", "Ready to submit");
  probe().click();
  allow = true;
  $("[data-remote-logout=site][data-remote-account=worker]").click();
  allow = false;
  check(confirmations.pop()?.includes("worker") && cleared() && releaseLogout, "clear selection during sign-out");
  releaseCheck();
  await new Promise(resolve => setTimeout(resolve, 20));
  check(cleared() && !status().includes("Ready to submit"), "late access after sign-out");
  releaseLogout();
  await until(() => !probe() && $("#remote-status").innerText.includes("Signed out"), "completed sign-out");
  await login("brief", "Ready to submit");
  check(probe() && cleared(), "no automatic delegation");
  await until(() => !probe() && status().includes("Sign-in expired"), "expired grant");
  check(cleared() && !status().includes("Ready to submit") && signIn(), "sign in again after expiry");
  await review(capsule);
  check(!$("#canvas-target option[value=site]") && reviews().length === 2 && noSubmission(), "expired session excluded");
  $("#canvas-close-review").click();
  location.hash = "#/remotes";
  await until(() => !$("#page-remotes").hidden && signIn(), "expired profile kept");
  window.fetch = transport;
}
async function verify() {
  await until(() => !$("#page-remotes").hidden && $("#remote-workspace").innerText.includes("workspace"), "workspace");
  await until(() => !$("#compute-service").hidden && $("#compute-url").innerText === "https://compute.example:8443",
    "display the execution address separately from the browser origin");
  const copied = [];
  Object.defineProperty(navigator, "clipboard", {value:{writeText:async text=>copied.push(text)}});
  $("#compute-copy").click(); $("#compute-ca-copy").click();
  check(copied.join("|") === "https://compute.example:8443|public_ca_fixture", "copy public fields only");
  $("#studio-copy").click(); $("#mcp-copy").click();
  check(copied.slice(-2).join("|") === "https://lab.example:8765|https://lab.example:9443/mcp", "copy mapped URLs");
  check($("#studio-bind").innerText.includes("HTTP 127.0.0.1:8765") &&
    $("#compute-bind").innerText.includes("HTTPS [::]:8443") && $("#mcp-bind").innerText.includes("HTTP 127.0.0.1:8766") &&
    !$("#compute-service input, #compute-service select"), "read-only listeners");
  check($("#whoami").textContent === "alice" && !$("#remote-management").hidden &&
    $("[data-remote-remove=cluster]") && $("[data-remote-remove=lab]"), "ordinary account manages its locations");
  check(!$("[data-remote-login=broken]") && !$("[data-remote-login=unverified]") &&
    $("[data-remote-login=signed-out]"), "login only available after verification");
  check(!queries.some(q => q.command.startsWith("remote.")), "unexpected peer probe");
  choose("#lang", "en");
  check($("#mcp-bind").innerText.includes("Listening"), "listener translation");
  check($("#remote-rows").innerText.includes("Connection not checked"), "saved state");
  check($("#remote-rows").innerText.includes("Sign-in expired"), "expired state");
  const address = [...document.querySelectorAll("#remote-rows .remote-target")].find(el => el.innerText === service.service_address);
  check(address && address.closest(".remote-root-row").querySelector("[data-remote-remove=lab]") &&
    !address.closest(".remote-root-row").querySelector("button:not([data-remote-remove])") &&
    !$("#remote-rows a, [data-remote-workspace], #workspace-panel") &&
    $("#remote-rows").innerText.includes("Access checks unavailable") &&
    $("#remote-rows").innerText.match(/Invalid service address/g)?.length === 2 &&
    !$("#remote-rows").innerText.includes("javascript:"), "registration only");
  const branch = address.closest(".remote-branch");
  branch.style.width = "180px";
  check(address.getBoundingClientRect().right <= branch.getBoundingClientRect().right &&
    address.scrollWidth <= address.clientWidth, "full address visible");
  branch.style.width = "";
  const probe = $("[data-remote-check=cluster]");
  check(probe && document.querySelectorAll("[data-remote-check]").length === 1, "check only saved account");
  const checked = async text => {
    probe.click(); probe.click();
    await until(() => !probe.disabled && $("#remote-rows").innerText.includes(text), text);
  };
  await checked("Ready to submit");
  check($("#remote-rows").innerText.includes("Signed in as Bob") && !$("#remote-rows").innerText.includes("Quota"),
    "no quota or further approval");
  access.account = "changed";
  await checked("account changed");
  access = null;
  await checked("Sign-in no longer valid");
  const probes = queries.filter(q => q.command === "remote.check");
  check(probes.length === 3 && probes.every(q => JSON.stringify(q.args) === '{"name":"cluster"}') && !tasks.length, "read-only check");
  $("[data-remote-login=cluster][data-remote-account]").click();
  check($("#credential-input").type === "password" && $("#credential-dialog").open, "login dialog");
  $("#credential-input").value = "fixture-password";
  $("#credential-confirm").click();
  await until(() => queries.some(q => q.command === "remote.login"), "login command");
  const login = queries.find(q => q.command === "remote.login");
  check(login?.args.username === "Bob" && login.stdin === "fixture-password\n" &&
    login.args.expected_root_id === peer.root_id && login.args.expected_service_address === peer.service_address &&
    !JSON.stringify(login.args).includes("fixture-password") && !$("#credential-input").value, "stdin login");
  $("[data-remote-login=cluster]:not([data-remote-account])").click();
  check($("#credential-input").type === "text", "new executor account");
  $("#credential-input").value = "Charlie";
  $("#credential-confirm").click();
  await until(() => $("#credential-dialog").open && $("#credential-input").type === "password", "second prompt");
  $("#credential-input").value = "new-password";
  $("#credential-confirm").click();
  await until(() => queries.some(q => q.command === "remote.login" && q.args.username === "Charlie"), "second login");
  const switchTo = user => $('[data-remote-use=cluster][data-remote-account="' + user + '"]');
  await until(() => switchTo("Bob"), "active login changed to Charlie");
  check(!$("#remote-channel, #remote-ssh, #remote-ssh-host") &&
    !$("#remote-service").hidden && $("#remote-management").innerText.includes("Service address") &&
    $("#remote-url").placeholder.includes("8443") && !$("#remote-management").innerText.includes("SSH"),
    "new locations use HTTPS only");
  // A background tab can wake after expiry before the timer redraws the account row.
  const now = Date.now;
  try {
    Date.now = () => Date.parse(peer.accounts.Bob.expires_at) + 1;
    switchTo("Bob").click();
    check(!switchTo("Bob") && !queries.some(q => q.command === "remote.use"), "late click on expired account");
  } finally { Date.now = now; }
  $("#refresh-remotes").click();
  await until(() => switchTo("Bob"), "refresh saved accounts");
  switchTo("Bob").click();
  await until(() => switchTo("Charlie"), "account switch");
  const change = queries.filter(q => q.command === "remote.use");
  check(change.length === 1 && change[0].args.name === "cluster" && change[0].args.account === "Bob" &&
    !change[0].stdin && !switchTo("Bob"), "switch only this account's saved session");
  const verifyButton = $("[data-remote-connect=unverified]");
  verifyButton.click();
  await until(() => !verifyButton.isConnected && queries.some(q => q.command === "remote.connect" && q.args.name === "unverified"),
    "verification refresh");
  check(!$("#credential-dialog").open, "no credential prompt on inconsistent identity");
  $("#remote-name").value = "site";
  for (const bad of ["127.1", "host:65536", "lab:0", "http://lab", "https://user:secret@lab", "https://lab?secret", "https://lab/mcp", "https://lab/#secret",
    "https://127.1", "https://0x7f000001", "https://lab:080", "https://0.0.0.0", "https://[::]", "https://lab..example"]) {
    $("#remote-url").value = bad;
    $("#remote-add").click();
    check(!queries.some(q => q.args?.name === "site") && !$("#remote-status").hidden, "reject before submission");
  }
  choose("#lang", "zh");
  check($("#remote-status").innerText.includes("默认 8443") && $("#remote-service").innerText.includes("服务地址"), "address hint in Chinese");
  await verifyHttps();
  check(!queries.some(q => q.command.startsWith("workspace.")), "no remote files");
  location.hash = "#/capsules";
  await until(() => !$("#page-capsules").hidden && $("#run-capsule option[value=" + capsule + "]"), "capsules page");
  const target = $("#run-target"), start = $("#run-capsule-start");
  check(!$("#page-capsules").hidden && !target.value && start.disabled, "explicit choice");
  check(Array.from(target.options, o => o.value).join() === ",local", "only local direct run before canvas review");
  choose("#run-capsule", capsule);
  choose("#run-target", "cluster");
  start.click();
  check(!target.value && start.disabled && noSubmission() && !confirmations.length, "no unreviewed delegation or fallback");
  const listed = () => queries.filter(q => q.command === "analysis.list").length;
  const before = listed(), original = {...local};
  $("#refresh-runs").click();
  await until(() => listed() > before, "refresh");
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
  check(start.disabled && noSubmission(), "no execution if identity or authorization changed");
  delete local.session_expires_at;
  Object.assign(local, original);
  location.hash = "#/remotes";
  await until(() => !$("#page-remotes").hidden && $("[data-remote-remove=site]"), "personal profile");
  allow = true;
  $("[data-remote-remove=site]").click();
  allow = false;
  await until(() => !$("[data-remote-remove=site]"), "personal removal");
  check(confirmations.pop()?.includes("site") && queries.some(q => q.command === "remote.remove" && q.args.name === "site"),
    "ordinary account can remove its own connection");
  for (const role of ["owner", "admin"]) {
    $("#logout").click();
    check(!$("#login-view").hidden && !$("#remote-rows").textContent && !$("#run-capsule").value,
      "local sign-out clears private destinations and capsule selection");
    $("#login-account").value = role;
    $("#login-password").value = "fixture-password";
    $("#login-form").requestSubmit();
    await until(() => $("#whoami").textContent === role && !$("#page-remotes").hidden &&
      $("#remote-workspace").innerText.includes(role) && $("[data-remote-remove=cluster]"), "separate " + role + " profile");
    check(!$("#remote-management").hidden && $("#lang").value === "zh" &&
      $("#remote-rows .remote-target").innerText === "https://" + role + ".example/" &&
      document.querySelectorAll("[data-remote-remove]").length === 1 && !$(".remote-account") &&
      !$("#remote-rows").innerText.includes("compute.test") && noSubmission(),
      "the same alias belongs to the signed-in user only");
  }
}
window.addEventListener("load", () => verify().then(() => {
  document.body.textContent = "locations passed";
}).catch(error => { document.body.textContent = error.stack + " " + $("#fatal").textContent; }));
"""
