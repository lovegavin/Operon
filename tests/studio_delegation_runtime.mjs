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
const checks = evaluate("capsuleChecks");
const capsule = "cap_" + "a".repeat(64), run = "run_" + "b".repeat(32);
const row = {name:"lab", channel:"https", root_id:"verified", account:"worker",
  service_address:"https://compute.example:8443", session_expires_at:"2099-01-01T00:00:00Z"};
const target = {name:row.name, root_id:row.root_id, account:row.account};
const op = {library_id:"sample", library_version:"1.0.0", operator_id:"read"};
const review = {capsule_id:capsule, revision:"c".repeat(64), input_bytes:7, plan_bytes:125,
  inputs:[{id:"input",bytes:7}], operators:[op], target, signed_in:true, sent:false,
  analysis_submission:true, confirmation:"d".repeat(64), steps:1};
assert.ok(checks.validReview(review, row, capsule));
assert.ok(checks.validReview({...review,pending_runs:[run]},row,capsule));
const invalid = [
  {sent:true}, {signed_in:false}, {analysis_submission:false}, {steps:0}, {steps:-1}, {steps:1.2},
  {capsule_id:"other"}, {revision:"bad"}, {confirmation:undefined}, {confirmation:"z".repeat(64)},
  {target:{...target,name:"other"}}, {target:{...target,root_id:"other"}}, {target:{...target,account:"other"}},
  {plan_bytes:0}, {input_bytes:9}, {inputs:[]}, {operators:[]}, {operators:[op,op]}, {operators:[{}]},
  {pending_runs:[run, run]}, {pending_runs:["bad"]}, {unsupported_operators:[op]},
  {retain_forms:true}, {resume_from:run}, {reused_steps:1}
];
for (const change of invalid) assert.ok(!checks.validReview({...review,...change},row,capsule), JSON.stringify(change));
assert.ok(!checks.validReview(review,{...row,channel:"ssh"},capsule));
assert.ok(checks.validReview({...review,retain_forms:true},row,capsule,null,true));
const previousRun = {run,total:3,completed:2};
const resume = {...review,resume_from:run,reused_steps:2};
assert.ok(checks.validReview(resume,row,capsule,previousRun));
assert.ok(!checks.validReview({...resume,pending_runs:[run]},row,capsule,previousRun));
assert.ok(!checks.validReview({...resume,steps:2},row,capsule,previousRun));
const original = checks.locationIdentity(row);
for (const key of ["name","root_id","account","channel","service_address","session_expires_at"]) {
  assert.notEqual(checks.locationIdentity({...row,[key]:"changed"}),original);
}
assert.equal(markup.includes('id="compute-limits"'),false);
assert.equal(markup.includes('id="page-analysis"'),false);
console.log(JSON.stringify({status:"passed",invalid:invalid.length}));
