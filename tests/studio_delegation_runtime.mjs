// Run Studio's analysis and location handlers in memory, with explicit command replies and no network.
import assert from "node:assert/strict";
import {readFileSync} from "node:fs";
import vm from "node:vm";
import {webcrypto} from "node:crypto";

const read = name => readFileSync(new URL("../src/web/v0/studio/" + name, import.meta.url), "utf8");
const markup = read("index.html"), source = read("app.js");
const start = source.indexOf("\nmain().catch("), end = source.indexOf("\n});", start);
assert.ok(start > 0 && end > start);
class Element {
  value = ""; dataset = {}; options = []; classList = {remove() {}, toggle() {}};
  constructor(text = "", value = "") { this.text = text; this.value = value; }
  get selectedOptions() { return this.options.filter(item => item.value === this.value); }
  replaceChildren(...children) { this.options = children; this.value = children[0]?.value || ""; }
  add(item) {
    this.options.push(item);
    Object.defineProperty(item, "selected", {set: yes => { if (yes) this.value = item.value; }});
  }
  setAttribute() {} removeAttribute() {} hasAttribute() { return false; }
  querySelectorAll() { return []; }
  addEventListener() {} contains() { return false; }
}
const elements = new Map();
function el(name) {
  if (!elements.has(name)) elements.set(name, new Element());
  return elements.get(name);
}
const field = name => el("#analysis-" + name);
const questions = [], calls = [];
let language = "en", confirm = false, reply;
const context = vm.createContext({
  document:{querySelector:el, querySelectorAll:() => [], addEventListener() {}, documentElement:new Element(), body:new Element(),
    createTreeWalker:() => ({nextNode:() => false})},
  NodeFilter:{SHOW_TEXT:4},
  history:{}, location:{hash:"#/analysis"}, Option:Element, URL, crypto:webcrypto, structuredClone,
  sessionStorage:{getItem:() => ""}, localStorage:{getItem:() => language},
  confirm(text) { questions.push(text); return confirm; },
  setTimeout() {}, clearTimeout() {}, addEventListener() {}, MutationObserver:class {observe() {}},
});
const evaluate = text => vm.runInContext(text, context, {filename:"app.js"});
evaluate("globalThis.window = globalThis;");
evaluate(source.slice(0, start) + source.slice(end + "\n});".length));
const state = evaluate("state"), analysis = evaluate("analysisPage");
context.executeCommand = async (command, args) => {
  assert.ok(command.startsWith("analysis."));
  calls.push({command, args:structuredClone(args)});
  return typeof reply === "function" ? reply() : {ok:true, result:structuredClone(reply)};
};
const capsule = "cap_" + "a".repeat(64), run = "run_" + "b".repeat(32);
const local = {local:true, state:"local", target:"local", root_id:"here", account:"author", selectable:true};
const target = {name:"lab", account:"worker", root_id:"there"};
const expires = new Date(Date.now() + 3600000).toISOString();
const profile = {...target, target:"lab", channel:"https", logged_in:true, identity_verified:true, state:"saved",
  session_expires_at:expires, accounts:{worker:{expires_at:expires}},
  service_address:"https://lab.example/", transport_supported:true};
const plan = {capsule_id:capsule, revision:"d".repeat(64), plan_bytes:5200, input_bytes:7,
  inputs:[{id:"csv", bytes:7}], operators:[{name:"table.group", version:"1.0.0"}], target:null, sent:false, cost:null};
const diagnostics = {...plan, target, quota:null, signed_in:true, compute_granted:true, analysis_submission:false};
const quota = {limits:{max_plan_bytes:5400,max_runs:7,max_running:2,step_budget:12},
  usage:{stored_plan_bytes:0,accepted_runs:4,running:1,queued:0,reserved_steps:3,recorded_steps:4,interrupted_steps:1}};
const offer = {...diagnostics, analysis_submission:true, cost:0, quota, steps:3, confirmation:"e".repeat(64)};
const receipt = {capsule_id:capsule, run_id:run, state:"queued", target};
const args = {target:"lab",expected_root_id:"there",expected_account:"worker"};
const action = async (id, answer) => { reply = answer; await field(id).onclick(); };
const blocked = () => assert.ok(field("delegate").hidden && field("delegate").disabled);
const sendCount = () => calls.filter(c => c.command === "analysis.delegate").length;
const input = (id, value) => { field(id).value = value; field(id).oninput(); };
function select(row = structuredClone(profile)) {
  state.rootTargets = [local,row];
  analysis.refreshTargets();
  field("target").value = "lab";
  field("target").onchange();
  return row;
}
function assertOffer() {
  assert.ok(!field("delegate").hidden && !field("delegate").disabled, field("status").textContent);
  const scope = field("scope").textContent;
  for (const item of [capsule, "7 B", "lab", "worker", "there", "Free", "4/7", "8/12", "table.group"]) {
    assert.ok(scope.includes(item), item);
  }
  assert.ok(!scope.includes(offer.confirmation) && !scope.includes("private-cell"));
}

for (const id of ["delegate","collect","cancel-remote"]) {
  assert.match(markup, new RegExp('id="analysis-' + id + '"[^>]+disabled hidden'));
}
state.token = "synthetic";
state.account = {username:"author"};
analysis.bind();
input("csv","private-cell");
input("capsule",capsule);
const initial = select();
evaluate("refreshRunTargets()");
assert.deepEqual(el("#run-target").options.map(o => o.value), ["", "local"]);
const access = {...target,analysis_submission:true,compute_granted:true,cost:0,quota};
context.initial = initial;
context.access = access;
evaluate("showLoginAccess(initial,initial,{name:'lab',username:'worker'},{...access,expires_at:initial.session_expires_at})");
assert.match(evaluate("locationStateText(initial)"), /Free.*Quota used/);
blocked();
assert.equal(calls.length, 0);
await action("preview",plan);
assert.match(field("scope").textContent,/Verified here only/);
blocked();
await action("review",diagnostics);
assert.match(field("scope").textContent,/submission unavailable.*Quota and cost unknown.*No plan sent/);
assert.deepEqual(calls.at(-1).args,{...args,capsule});
blocked();
const invalid = [
  {analysis_submission:false}, {compute_granted:false}, {confirmation:undefined}, {confirmation:"x".repeat(64)},
  {operators:[]}, {pending_runs:["bad"]}, {pending_runs:[run, run]}, {quota:null}, {cost:1}, {steps:0}, {steps:5}, {capsule_id:"cap_" + "5".repeat(64)},
  {target:{...target, account:"elsewhere"}}, {sent:true}, {unsupported_operators:[{}]},
  {quota:{...quota,usage:{...quota.usage,running:2}}}, {quota:{...quota,usage:{...quota.usage,queued:1}}}, {quota:{...quota,usage:{...quota.usage,accepted_runs:7}}},
];
for (const change of invalid) {
  await action("review",{...offer,...change});
  blocked();
}
select({...profile,channel:"ssh"});
await action("review",offer);
blocked();
select();
await action("review",offer);
assertOffer();
await action("delegate");
assert.equal(sendCount(),0);
assert.ok(questions.at(-1).includes(capsule) && questions.at(-1).includes("worker"));
confirm = true;
await action("delegate",() => ({ok:false, error:{code:"remote_timeout"}}));
assert.match(field("delegate").textContent,/Retry/);
assertOffer();
await action("delegate",receipt);
const sent = calls.filter(c => c.command === "analysis.delegate");
assert.equal(sent.length,2);
assert.match(sent[0].args.request_id,/^[a-f0-9]{32}$/);
assert.deepEqual(sent[0].args,{...args,capsule,confirmation:offer.confirmation,request_id:sent[0].args.request_id});
assert.deepEqual(sent[1].args,sent[0].args);
blocked();
assert.equal(field("run-id").value,run);
assert.match(field("remote-status").textContent,/Queued/);
assert.equal(field("scope").textContent, "");
assert.ok(!evaluate("locationStateText(state.rootTargets[1])").includes("No plan sent"));
assert.equal(field("collect").hidden,false);
await action("collect",{...receipt,collected:false});
assert.deepEqual(calls.at(-1),{command:"analysis.collect",args:{...args,run}});
confirm = false;
await action("cancel-remote");
assert.equal(calls.at(-1).command,"analysis.collect");
confirm = true;
await action("cancel-remote",{...receipt,state:"cancel_requested"});
assert.deepEqual(calls.at(-1),{command:"analysis.cancel-remote",args:{...args,run}});
assert.equal(field("cancel-remote").disabled,true);
await action("collect",{...receipt,state:"cancelled",collected:true});
assert.match(field("remote-status").textContent,/Cancelled.*\nRun record collected/);
assert.equal(field("collect").disabled,true);
assert.ok(!field("lookup").disabled);
const pending = {...offer,analysis_submission:false,confirmation:undefined,pending_runs:[run],
  quota:{...quota,usage:{...quota.usage,accepted_runs:7}}};
const secondRun = "run_" + "4".repeat(32);
select();
input("run-id","");
await action("review",{...pending,pending_runs:[run,secondRun]});
blocked();
assert.equal(field("run-id").value,"");
assert.equal(field("collect").hidden,true);
assert.deepEqual(field("runs").options.map(o => o.value),[run, secondRun]);
input("run-id",secondRun);
assert.equal(field("collect").hidden,false);
await action("collect",{...receipt,state:"succeeded",collected:true});
assert.equal(field("collect").hidden,true);
assert.equal(field("remote-status").textContent,"");
assert.equal(field("runs").options.length,0);
for (const state of ["succeeded","failed"]) {
  select();
  input("run-id","");
  await action("review",pending);
  assert.equal(field("run-id").value,run);
  blocked();
  assert.equal(field("collect").hidden,false);
  assert.match(field("remote-status").textContent,/check delivery/);
  await action("collect",{...receipt,state,collected:true});
  assert.match(field("remote-status").textContent,state === "succeeded" ? /Collected.*Look up result/ : /Failed.*\nRun record collected/);
}

const different = {...profile, account:"reviewer", accounts:{reviewer:{expires_at:expires}}};
select(different);
assert.equal(field("run-id").value,run); // The collected result belongs to this local capsule.
assert.equal(field("lookup").disabled,false);
select();
input("run-id","");
await action("review",pending);
await action("collect",() => ({ok:false,error:{code:"remote_unreachable"}}));
assert.equal(field("run-id").value,run);
const renewed = new Date(Date.parse(expires)+60000).toISOString();
select({...profile,session_expires_at:renewed,accounts:{worker:{expires_at:renewed}}});
assert.equal(field("run-id").value,run);
await action("review",pending);
assert.equal(field("collect").hidden,false);
select(different);
assert.equal(field("run-id").value,"");
assert.equal(field("lookup").disabled,true);
assert.equal(field("collect").hidden,true);
await action("review",{...offer,target:{...target,account:"reviewer"}});
assert.equal(field("run-id").value,"");
input("run-id",secondRun);
select();
assert.equal(field("run-id").value,secondRun);
await action("review",pending);
assert.equal(field("run-id").value,run);
assert.equal(field("collect").hidden,false);

const checked = select();
await action("review",offer);
assertOffer();
context.runQuery = async () => ({...target,compute_granted:false, signed_in:true, analysis_submission:false,plan_sent:false});
await evaluate("checkLocation")(checked);
blocked();
assert.equal(field("scope").textContent,"");
context.runQuery = async () => ({...access, signed_in:true, plan_sent:false});
await evaluate("checkLocation")(checked);
blocked();
await action("review",offer);
input("capsule","cap_" + "2".repeat(64));
blocked();
input("capsule",capsule);
blocked();
await action("review",offer);
language = "zh";
analysis.renderStatus();
assert.match(field("scope").textContent,/已获计算授权.*免费/);
assert.match(field("delegate").textContent,/确认/);
language = "en";
const saved = Date.parse(expires);
evaluate("Date.now = () => " + saved);
await action("delegate",receipt);
blocked();
assert.equal(sendCount(),2);
evaluate("Date.now = () => " + (saved-20000));
select();
input("run-id","");
await action("review",{...offer,pending_runs:[run]});
await action("collect",() => ({ok:false,error:{code:"not_found"}}));
assert.match(field("status").textContent,/No record on the remote root/);
assert.match(field("delegate").textContent,/Retry this pending run/);
confirm = false;
await action("delegate");
assert.equal(sendCount(),2);
assert.ok(questions.at(-1).includes(run));
confirm = true;
await action("delegate",receipt);
assert.deepEqual(calls.at(-1),{command:"analysis.delegate",args:{...args,capsule,confirmation:offer.confirmation,run}});
assert.equal(field("run-id").value,run);
select();
let finish;
const delayed = () => new Promise(resolve => {finish = result => resolve({ok:true,result});});
// Changing the selected plan must discard delayed checks, including a change back to the same plan.
const picker = el("#run-capsule"), destinations = el("#run-target");
state.capsules = [{capsule_id:capsule, runs:[]}];
picker.value = capsule;
reply = delayed;
analysis.checkRunTargets();
const firstCheck = finish;
picker.value = "";
analysis.checkRunTargets();
picker.value = capsule;
analysis.checkRunTargets();
firstCheck(offer);
await new Promise(resolve => setImmediate(resolve));
assert.deepEqual(destinations.options.map(o => o.value),["","local"]);
finish(offer);
await new Promise(resolve => setImmediate(resolve));
assert.deepEqual(destinations.options.map(o => o.value),["","local","lab"]);
destinations.value = "lab";
assert.equal(evaluate("selectedRunTarget().account"),"worker");
evaluate("Date.now = () => " + saved);
evaluate("refreshRunTargets()");
assert.deepEqual(destinations.options.map(o => o.value),["","local"]);
assert.equal(destinations.value,"");
evaluate("Date.now = () => " + (saved-20000));
// A fresh review can revoke a location already selected in the run menu.
select();
reply = offer;
analysis.checkRunTargets();
await new Promise(resolve => setImmediate(resolve));
destinations.value = "lab";
evaluate("refreshRunComputeNodes()");
assert.equal(el("#run-capsule-start").disabled,false);
await action("review",{...diagnostics,compute_granted:false});
blocked();
assert.match(field("scope").textContent,/No compute grant/);
assert.deepEqual(destinations.options.map(o => o.value),["","local"]);
assert.equal(destinations.value,"");
assert.equal(el("#run-capsule-start").disabled,true);
for (const invalid of [{...offer,compute_granted:false},{...offer,steps:6},diagnostics,
                      {...offer,target:{...target,root_id:"wrong"}},{...offer,cost:null}]) {
  select();
  reply = invalid;
  analysis.checkRunTargets();
  await new Promise(resolve => setImmediate(resolve));
  assert.deepEqual(destinations.options.map(o => o.value),["","local"]);
}
const full = {...offer,quota:{...quota,usage:{...quota.usage,stored_plan_bytes:offer.plan_bytes}}};
for (const [answer,available] of [[full,false],[{...full,previously_collected:true},true],
    [{...full,previously_collected:"true"},false]]) {
  select();
  reply = answer;
  analysis.checkRunTargets();
  await new Promise(resolve => setImmediate(resolve));
  assert.equal(destinations.options.some(o => o.value === "lab"),available);
  await action("review",answer);
  assert.equal(!field("delegate").hidden,available);
}
select();
await action("review",() => ({ok:false,error:{code:"root_identity_mismatch"}}));
blocked();
assert.deepEqual(field("target").options.map(o => o.value),[""]);
assert.match(field("status").textContent,/Root identity changed/);
assert.match(evaluate("locationStateText(state.rootTargets[1])"),/Root identity changed/);
select();
const late = action("review",delayed);
select({...profile,account:"different",accounts:{different:{expires_at:expires}}});
finish(offer);
await late;
blocked();
assert.equal(field("scope").textContent,"");
select();
await action("review",offer);
input("run-id","");
const active = action("delegate",delayed);
state.sessionEpoch++;
analysis.reset();
finish(receipt);
await active;
blocked();
for (const name of ["scope","remote-status"]) assert.equal(field(name).textContent,"");
assert.equal(field("run-id").value,"");
assert.equal(calls.some(c => ["analysis.submit","analysis.run","analysis.group"].includes(c.command)),false);
console.log(JSON.stringify({status:"passed",network:false,acceptance:false,invalid_offers:invalid.length,
  confirmed_retry_same_id:true,pending_recovered:true,multiple_pending:true,mismatched_receipt_blocked:true,legacy_check:true,local_before_review:true,late_picker_reply_ignored:true,changed_root_removed:true,storage_checked:true,eligible_https_picker:true,pending_retry_confirmed:true,manual_cancel:true,
  collected:["succeeded","failed","cancelled"],revocation:true,expiry:true,account_change:true,pending_account_change:true,late_receipt_ignored:true}));
