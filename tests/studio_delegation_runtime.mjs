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
  firstElementChild = {textContent:""};
  previousSibling = {}; previousElementSibling = {}; files = [];
  insertAdjacentHTML() {}
  closest() { return this; }
  querySelector() { return new Element(); }
  querySelectorAll() { return []; }
  addEventListener() {} scrollIntoView() {} contains() { return false; }
}
const elements = new Map();
function el(name) {
  if (!elements.has(name)) elements.set(name, new Element());
  return elements.get(name);
}
const field = name => el("#analysis-" + name);
for (const name of ["group","value","retain-forms"]) field(name).nextElementSibling = new Element();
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
  inputs:[{id:"csv", bytes:7}], operators:[{library_id:"tables",library_version:"1.3.0",operator_id:"table.group"}], target:null, sent:false, cost:null};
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

for (const id of ["delegate","collect","cancel-remote","request-assets"]) {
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
state.capsules = [{capsule_id:capsule, revision:plan.revision, runs:[]}];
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
// Drive only the selected run's one-shot timer. No real time or network is involved.
const timers = new Map();
let handle = 0;
context.setTimeout = (callback, delay) => {
  if (delay >= 1500 && delay <= 30000) timers.set(++handle, {callback,delay});
  return handle;
};
context.clearTimeout = id => timers.delete(id);
async function tick(answer, delay = 1500) {
  assert.equal(timers.size,1);
  const [[id, scheduled]] = timers;
  assert.equal(scheduled.delay,delay);
  timers.delete(id);
  reply = answer;
  await scheduled.callback();
}
const failedRun = {status:"failed",capsule_id:capsule,run_id:run,revision:plan.revision};
const failed = (remote,completed = 2,change = {}) => () => ({ok:false,error:{code:"step_failed",message:"check inputs",
  detail:{...failedRun,failed_step:"sales_total",checkpoint:{completed,total:3,remote},...change}}});
const resumed = {...offer,resume_from:run,reused_steps:2,steps:1};
const progress = {completed:2,total:3,reused:2,current:3,operator:{library_id:"tables",library_version:"1.3.0",operator_id:"chart.bar"}};
const activeReceipt = {...receipt,run_id:secondRun,state:"started",progress,collected:false};
const done = {...activeReceipt,state:"succeeded",collected:true,progress:undefined};
const offline = () => ({ok:false,error:{code:"remote_unreachable"}});
const caption = () => field("progress-text").textContent;
assert.match(markup,/<progress id="analysis-progress" aria-labelledby="analysis-progress-text">/);
state.sessionEpoch++;
analysis.reset();
input("capsule",capsule);
input("run-id",run);
await action("lookup",failed(true));
assert.equal(field("resume").disabled,true);
select();
assert.equal(field("resume").disabled,false);
for (const change of [{resume_from:secondRun},{reused_steps:1},{steps:0},{cost:2},{confirmation:null}]) {
  await action("resume",{...resumed,...change});
  blocked();
}
await action("review",resumed);
blocked();
await action("resume",resumed);
assert.deepEqual(calls.at(-1),{command:"analysis.review",args:{...args,capsule,resume_from:run}});
assert.match(field("scope").textContent,/Reused steps 2\nRemaining steps 1/);
assert.equal(field("delegate").disabled,false);
input("run-id",secondRun);
blocked();
assert.equal(field("checkpoint").hidden,true);
input("run-id",run);
await action("lookup",() => ({ok:false,error:{code:"worker_interrupted",detail:{
  ...failedRun,failed_step:null,checkpoint:{completed:3,total:3,remote:true}}}}));
assert.ok(!field("resume").disabled && field("resume-note").textContent.includes("3/3"));
await action("resume",{...resumed,reused_steps:3,steps:0});
assert.equal(field("delegate").disabled,false);
assert.match(field("scope").textContent,/Remaining steps 0/);
select(different);
blocked();
assert.equal(field("checkpoint").hidden,true);
select();
await action("lookup",failed(true));
await action("resume",resumed);
const before = sendCount();
confirm = false;
await action("delegate");
assert.equal(sendCount(),before);
assert.ok(questions.at(-1).includes(run) && questions.at(-1).includes("Remaining steps 1"));
confirm = true;
await action("delegate",offline);
const original = calls.at(-1);
assert.equal(original.args.resume_from,run);
assert.ok(original.args.request_id && !original.args.run);
await action("delegate",{...receipt,run_id:secondRun});
assert.deepEqual(calls.at(-1),original);
assert.equal(field("checkpoint").hidden,true);
assert.equal(field("watch").hidden,false);
assert.equal(timers.size,1);
analysis.renderStatus();
await tick(activeReceipt);
assert.deepEqual(calls.at(-1),{command:"analysis.collect",args:{...args,run:secondRun}});
assert.equal(field("progress").value,2);
assert.equal(field("progress").max,3);
assert.match(caption(),/Completed 2\/3 · Reused 2\nOperator 3 · chart.bar/);
language = "zh";
analysis.renderStatus();
assert.match(caption(),/已完成 2\/3 · 复用 2\n第 3 个算子 · chart.bar/);
language = "en";
await tick(offline);
assert.match(caption(),/chart.bar.*\nConnection lost/);
assert.equal(field("collect").disabled,false);
const slow = tick(delayed,3000);
assert.equal(timers.size,0);
const reads = calls.length;
await action("collect",done);
assert.equal(calls.length,reads);
finish({...activeReceipt,progress:{...progress,completed:3,current:null,operator:null}});
await slow;
assert.match(caption(),/Completed 3\/3.*\nWaiting for final receipt/);
assert.doesNotMatch(caption(),/Succeeded/);
await tick(done);
assert.equal(timers.size,0);
assert.equal(field("watch").hidden,true);
assert.match(field("remote-status").textContent,/Succeeded.*\nCollected/);
assert.equal(sendCount(),before+2);

// Pending runs from a resumed submission require their original source and ID.
input("run-id",run);
await action("lookup",failed(true));
await action("resume",{...resumed,pending_runs:[secondRun]});
await action("delegate",{...receipt,run_id:secondRun});
assert.deepEqual(calls.at(-1).args,{...args,capsule,confirmation:offer.confirmation,resume_from:run,run:secondRun});
const wrongPeer = tick(delayed);
select(different);
finish(done);
await wrongPeer;
assert.equal(timers.size,0);
assert.equal(caption(),"");
assert.ok(!field("remote-status").textContent.includes(secondRun));

// Multiple resumptions can be awaiting confirmation for one checkpoint.
const thirdRun = "run_" + "8".repeat(32);
select();
input("run-id",run);
await action("lookup",failed(true));
await action("resume",{...resumed,pending_runs:[secondRun,thirdRun]});
assert.equal(field("run-id").value,"");
assert.deepEqual(field("runs").options.map(o => o.value),[secondRun,thirdRun]);
assert.ok(field("scope").textContent.includes(run));
const unresolved = calls.length;
for (const candidate of ["", "run_", run]) {
  input("run-id",candidate);
  blocked();
  assert.equal(field("collect").hidden,true);
  await action("delegate");
  assert.equal(calls.length,unresolved);
}
input("run-id",secondRun);
await action("collect",() => ({ok:false,error:{code:"not_found"}}));
assert.deepEqual(calls.at(-1),{command:"analysis.collect",args:{...args,run:secondRun}});
input("run-id",thirdRun);
confirm = false;
await action("delegate");
assert.equal(calls.length,unresolved+1);
assert.ok(questions.at(-1).includes(run) && questions.at(-1).includes(thirdRun));
confirm = true;
await action("delegate",{...receipt,run_id:thirdRun});
assert.deepEqual(calls.at(-1).args,{...args,capsule,confirmation:offer.confirmation,resume_from:run,run:thirdRun});
await tick({...done,run_id:thirdRun});
assert.deepEqual(calls.at(-1),{command:"analysis.collect",args:{...args,run:thirdRun}});

// A local checkpoint creates a fresh submission only after explicit selection.
analysis.reset();
input("capsule",capsule);
input("run-id",run);
await action("lookup",failed(false,4));
assert.equal(field("checkpoint").hidden,true);
await action("lookup",failed(false));
const queued = {capsule_id:capsule,run_id:secondRun,state:"queued"};
await action("resume",queued);
assert.equal(calls.at(-1).command,"analysis.submit");
assert.deepEqual(calls.at(-1).args,{capsule,resume_from:run,request_id:calls.at(-1).args.request_id});
assert.match(calls.at(-1).args.request_id,/^[a-f0-9]{32}$/);
const running = {...queued,state:"started",progress};
await tick(running);
assert.deepEqual(calls.at(-1),{command:"analysis.status",args:{run:secondRun}});
assert.match(caption(),/Operator 3 · chart.bar/);
await tick(offline);
assert.match(caption(),/chart.bar.*\nConnection lost/);
await tick(running,3000);
// Lose the cancellation response while an older status request is in flight.
const previousRead = tick(delayed);
const startCancel = calls.length;
await action("job-cancel",offline);
assert.equal(field("jobs").value,secondRun);
assert.match(field("job-status").textContent,/Cancellation unconfirmed/);
assert.equal(field("job-cancel").disabled,true);
assert.match(caption(),/chart.bar.*\nConnection lost/);
assert.equal(timers.size,0);
finish(running);
await previousRead;
assert.match(field("job-status").textContent,/Cancellation unconfirmed/);
await tick({...running,state:"cancel_requested"},3000);
assert.deepEqual(calls.slice(startCancel),[
  {command:"analysis.cancel",args:{run:secondRun}},
  {command:"analysis.status",args:{run:secondRun}},
]);
assert.match(caption(),/Cancellation requested/);
await tick({...queued,state:"cancelled"});
assert.equal(timers.size,0);
assert.equal(field("watch").hidden,true);
await action("queue",queued);
assert.equal(calls.at(-1).command,"analysis.submit");
assert.equal(calls.at(-1).args.resume_from,undefined);
const stale = tick(delayed);
input("capsule","");
input("capsule",capsule);
finish(running);
await stale;
assert.equal(timers.size,0);
assert.equal(caption(),"");
await action("queue",queued);
const previousUser = tick(delayed);
state.sessionEpoch++;
analysis.reset();
finish(running);
await previousUser;
assert.equal(timers.size,0);
assert.equal(caption(),"");
assert.equal(field("job-status").textContent,"");

// Replaying a synchronous request may report an interruption without a checkpoint hint.
input("capsule",capsule);
await action("run",() => ({ok:false,error:{code:"request_in_progress"}}));
const syncRequest = calls.at(-1);
const interruption = () => ({ok:false,error:{code:"worker_interrupted",detail:{status:"failed",run_id:run,capsule_id:capsule}}});
await action("retry",interruption);
assert.deepEqual(calls.at(-1),syncRequest);
assert.equal(field("run-id").value,run);
assert.match(field("status").textContent,/Run interrupted.*Look up result.*checkpoint/);
assert.equal(field("checkpoint").hidden,true);
await action("lookup",interruption);
assert.match(field("status").textContent,/Run interrupted.*No results are available/);
await action("lookup",() => ({ok:false,error:{...interruption().error,
  detail:{...interruption().error.detail,checkpoint:{completed:1,total:3,remote:false}}}}));
assert.match(field("status").textContent,/Run interrupted.*resume/);
assert.equal(field("resume").disabled,false);
language = "zh";
analysis.renderStatus();
assert.match(field("status").textContent,/运行中断.*已核验的断点/);
language = "en";
const ask = "request-assets", digest = "f".repeat(64);
const missing = {...receipt,state:"failed",collected:true,reason:"asset_not_found",asset_plan_sha256:digest};
const accepted = {target,run_id:run,capsule_id:capsule,asset_plan_sha256:digest,submitted:true};
const requestCount = () => calls.filter(c => c.command === "analysis.request-assets").length;
async function collectFailure(change = {}) {
  select();
  input("run-id","");
  await action("review",pending);
  assert.ok(field(ask).hidden && field(ask).disabled);
  await action("collect",{...missing,...change});
}
for (const change of [{reason:undefined,message:"asset_not_found"}, {reason:"asset_mismatch"}, {state:"cancelled"},
                      {state:"started",collected:false}, {asset_plan_sha256:"bad"}, {state:"succeeded"}]) {
  await collectFailure(change);
  assert.ok(field(ask).hidden && field(ask).disabled);
  await action(ask,accepted);
}
const historyDetail = {status:"failed",remote:true,capsule_id:capsule,run_id:run,root_id:target.root_id,
  account:target.account,reason:"asset_not_found",asset_plan_sha256:digest};
const historyError = change => () => ({ok:false,error:{code:"environment_failed",detail:{...historyDetail,...change}}});
for (const change of [{account:"other"},{root_id:"elsewhere"},{reason:"asset_mismatch"},{remote:false},
                      {capsule_id:"cap_" + "1".repeat(64)},{run_id:secondRun},{asset_plan_sha256:"b".repeat(64)}]) {
  await collectFailure();
  await action("lookup",historyError(change));
  assert.ok(field(ask).hidden && field(ask).disabled);
}
await collectFailure();
await action("lookup",historyError({}));
assert.equal(field(ask).hidden,false);
confirm = false;
await action(ask);
assert.equal(requestCount(),0);
assert.ok([target.account,target.root_id,run,capsule,digest].every(k => questions.at(-1).includes(k)));
confirm = true;
const badReceipts = [{submitted:false},{target:{...target,account:"other"}},{target:{...target,name:"elsewhere"}},
  {target:{...target,root_id:"other"}},{run_id:secondRun},{capsule_id:"cap_" + "1".repeat(64)},
  {asset_plan_sha256:"b".repeat(64)}];
for (const change of [...badReceipts,null]) {
  await action(ask,change ? {...accepted,...change} : offline);
  assert.deepEqual(calls.at(-1),{command:"analysis.request-assets",args:{...args,run}});
  assert.match(field("status").textContent,/unconfirmed/);
  assert.equal(field(ask).disabled,false);
  assert.doesNotMatch(field("remote-status").textContent,/Asset request submitted/);
}
await action(ask,accepted);
assert.match(field("remote-status").textContent,/Asset request submitted/);
assert.ok(field(ask).disabled && field(ask).hidden);
await action(ask,accepted);
assert.equal(requestCount(),badReceipts.length+2);
await collectFailure();
await action(ask,() => ({ok:false,error:{code:"asset_request_unavailable"}}));
assert.ok(field(ask).disabled && field(ask).hidden);
for (const invalidate of [() => select(different), () => input("run-id",secondRun),
                          () => analysis.leaveAssetRequest(), () => {state.sessionEpoch++; analysis.reset();}]) {
  await collectFailure();
  const late = action(ask,delayed);
  invalidate();
  finish(accepted);
  await late;
  assert.doesNotMatch(field("remote-status").textContent,/Asset request submitted/);
  assert.ok(field(ask).hidden && field(ask).disabled);
}
// A local history lookup may recover an explicit request, with no automatic call to the peer.
function lookupTarget(row) {
  analysis.reset();
  input("capsule",capsule);
  input("run-id",run);
  select(row);
}
const fromHistory = calls.length;
const rejectedHistory = [[different,{}],[{...profile,root_id:"elsewhere"},{}],[{...profile,channel:"ssh"},{}],
  [{...profile,identity_verified:false},{}],[{...profile,logged_in:false},{}],
  [profile,{remote:false}],[profile,{reason:"asset_mismatch"}],[profile,{asset_plan_sha256:"bad"}],
  [profile,{status:"succeeded"}],[profile,{capsule_id:"cap_" + "1".repeat(64)}],[profile,{run_id:secondRun}]];
for (const [row,change] of rejectedHistory) {
  lookupTarget(row);
  await action("lookup",historyError(change));
  assert.ok(field(ask).hidden && field(ask).disabled);
}
const leaveHistory = [() => { select(different); select(); }, () => { input("run-id",secondRun); input("run-id",run); },
  () => { input("capsule",""); input("capsule",capsule); input("run-id",run); },
  () => analysis.leaveAssetRequest(), () => {state.sessionEpoch++; analysis.reset();}];
for (const invalidate of leaveHistory) {
  lookupTarget();
  let resolve;
  const lookup = action("lookup",() => new Promise(done => {resolve = done;}));
  invalidate();
  resolve(historyError({})());
  await lookup;
  assert.ok(field(ask).hidden && field(ask).disabled);
}
lookupTarget();
await action("lookup",historyError({}));
assert.ok(!field(ask).hidden && !field(ask).disabled && field("transfer").open);
for (const name of ["collect","cancel-remote","delegate"]) assert.ok(field(name).hidden);
assert.ok(calls.slice(fromHistory).every(c => c.command === "analysis.export"));
await action(ask,accepted);
assert.deepEqual(calls.at(-1),{command:"analysis.request-assets",args:{...args,run}});
await action("lookup",historyError({}));
assert.ok(field(ask).hidden && field(ask).disabled);
assert.match(field("remote-status").textContent,/Asset request submitted/);
assert.equal(timers.size,0);

// Only the capsule page knows this revision.
analysis.reset();
state.capsules = [{capsule_id:capsule, revision:plan.revision, runs:[]}];
input("capsule",capsule);
input("run-id",run);
await action("lookup",failed(false,2,{revision:"0".repeat(64)}));
assert.ok(field("checkpoint").hidden && field("resume").disabled);
assert.doesNotMatch(field("status").textContent,/Failed node|Run revision|check inputs/);

// Unknown revision, then a lookup bound to a matching history row.
state.capsules = [];
input("capsule",capsule);
input("run-id",run);
await action("lookup",failed(false));
assert.match(field("status").textContent,/Failed node · sales_total/);
assert.equal(field("resume").disabled,false);
input("group","x");
input("value","y");
await action("find",{group:"x",value:"y",matches:[failedRun]});
field("matches").value = run;
field("matches").onchange();
assert.equal(field("matches").selectedOptions[0].dataset.revision,plan.revision);
const invalidFailures = [
  {status:"succeeded"},{capsule_id:"cap_" + "1".repeat(64)},{run_id:secondRun},
  {revision:undefined},{revision:"bad"},{revision:"0".repeat(64)},{revision:[plan.revision]},
  {failed_step:undefined},{failed_step:"input"},{failed_step:"bad.id"},{failed_step:["sales_total"]}
];
const noResume = (expected = run) => {
  assert.ok(field("checkpoint").hidden && field("resume").disabled && !field("resume-note").textContent);
  assert.ok(field("result").hidden && field("named").hidden && field("steps").hidden);
  assert.ok(field("capsule").value === capsule && field("run-id").value === expected && !field("lookup").disabled);
};
const exportRun = {command:"analysis.export",args:{capsule,run}};
for (const change of invalidFailures) {
  const start = calls.length;
  await action("lookup",failed(false,2,change));
  noResume();
  assert.doesNotMatch(field("status").textContent,/Failed node|Run revision|check inputs/);
  await action("resume");
  assert.deepEqual(calls.slice(start),[exportRun]);
}
await action("lookup",failed(false,3));
noResume();
assert.match(field("status").textContent,/Failed node · sales_total/);
assert.match(field("status").textContent,/check inputs/);
assert.doesNotMatch(field("status").textContent,/resume from the verified checkpoint/);

// A failed export after confirmed success cannot turn that run into a failed execution.
const confirmedStart = calls.length;
await action("run",() => calls.at(-1).command === "analysis.run" ? {ok:true,result:{
  status:"succeeded",capsule_id:capsule,run_id:secondRun,revision:plan.revision,result_sha256:"1".repeat(64)}} : failed(false,2,{run_id:secondRun})());
assert.deepEqual(calls.slice(confirmedStart).map(c => c.command),["analysis.run","analysis.export"]);
assert.deepEqual(calls.at(-1),{command:"analysis.export",args:{capsule,run:secondRun}});
noResume(secondRun);
assert.match(field("status").textContent,/Look up result/);
assert.doesNotMatch(field("status").textContent,/Failed node|Run revision|check inputs/);
console.log(JSON.stringify({status:"passed",network:false,acceptance:false,invalid_offers:invalid.length,
  asset_request:{manual:true,receipt_mismatches:badReceipts.length,history_mismatches:7,late_replies:4,unavailable:true,
    local_history_only:true,restored_after_lookup:true,refused_history:rejectedHistory.length,late_history:leaveHistory.length},
  progress:{local:true,remote:true,one_timer:true,lost_cancel:true,offline_backoff:true,stale_ignored:true},
  step_failed:{capsule_page_mismatch:true,rejected:invalidFailures.length,no_resume_at_total:true,confirmed_export_refused:true},
  checkpoint:{local:true,remote:true,interruption_lookup:true,multiple_pending:true,zero_remaining:true,pending_retry:true,wrong_source_blocked:true},
  confirmed_retry_same_id:true,pending_recovered:true,multiple_pending:true,mismatched_receipt_blocked:true,legacy_check:true,local_before_review:true,late_picker_reply_ignored:true,changed_root_removed:true,storage_checked:true,eligible_https_picker:true,pending_retry_confirmed:true,manual_cancel:true,
  collected:["succeeded","failed","cancelled"],revocation:true,expiry:true,account_change:true,pending_account_change:true,late_receipt_ignored:true}));
