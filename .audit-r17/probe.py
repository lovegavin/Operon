import hashlib
import inspect
import json
import tempfile
from pathlib import Path

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from operon.tree_registry import TreeRegistry, compute_tree_fp, machine_id
from operon.capsule import receipt as R
from operon.run_history import RunHistory


def show(label, fn):
    try:
        print(label, "->", fn())
    except Exception as exc:
        print(label, "RAISED", type(exc).__name__, getattr(exc, "code", ""), str(exc)[:160])


machine, install = "machine-1", "uuid-1"
py_fp = compute_tree_fp(machine, install)
spec_fp = "tf-" + hashlib.sha256((machine + install).encode()).hexdigest()[:32]
print("python_fp", py_fp)
print("csharp_head_fp", spec_fp)
print("parity", py_fp == spec_fp)

root = Path(tempfile.mkdtemp(prefix="r17-"))
entry = {"tree_fp": "tf-" + "a" * 32, "app_root": str(root / "versions" / "x"),
         "version": "6.0.0", "state": "active"}
(root / "trees.json").write_text(json.dumps({
    "schema": "operon-trees/1", "fixed_root": str(root), "machine_id": "m",
    "trees": {entry["tree_fp"]: entry}}), encoding="utf-8")
show("python_load_csharp_object_map", lambda: sorted(TreeRegistry(root)._load()))

(root / "trees.json").write_text(json.dumps({
    "schema": "operon-trees/1", "host_id": "h", "trees": [entry]}), encoding="utf-8")
show("python_load_spec_array", lambda: sorted(TreeRegistry(root)._load()))

root2 = Path(tempfile.mkdtemp(prefix="r17b-"))
reg = TreeRegistry(root2)
fp2 = compute_tree_fp(machine_id(root2), "u1")
(root2 / "versions" / ("6.0.0-" + fp2)).mkdir(parents=True)
reg.add("6.0.0", "a" * 64, "u1")
doc = json.loads((root2 / "trees.json").read_text(encoding="utf-8"))
print("python_written_top_level_keys", sorted(doc))
print("python_written_has_trees_key", "trees" in doc, "has_host_id", "host_id" in doc)
print("python_written_entry_keys", sorted(doc[fp2]))

key = Ed25519PrivateKey.generate()
pub = key.public_key()
base = {"v": 1, "ts": "2026-12-10T00:00:00Z", "epoch": 1, "origin": "tf-o",
        "executor": "tf-e", "node_id": "", "executed_by": "tf-e", "holder": "h",
        "sandbox_id": "sb-a", "attempt": 0, "state": "started",
        "input_sha256": "", "output_sha256": "", "tree_sha256": "", "effect": ""}
e1 = R.sign_event(dict(base, seq=1, step_id="s1", prev_sha256="0" * 64), key)
e2 = R.sign_event(dict(base, seq=2, step_id="s2", prev_sha256=e1["sha256"]), key)
e2_blank = dict(e2)
e2_blank["sha256"] = ""
show("verify_chain_with_blank_sha256", lambda: len(R.verify_chain([e1, e2_blank])))
show("verify_event_with_blank_sha256", lambda: R.verify_event(e2_blank, pub))

rh = RunHistory(root2 / "tree-e")
rid = "run-1"
for index in range(1, 4):
    rh.append(rid, dict(base, step_id="s%d" % index), key)
print("run_history_has_anchor", hasattr(rh, "anchor"))
print("events_before_truncation", len(rh.events(rid)))
log = root2 / "tree-e" / "data" / "history" / "runs" / rid / "events.log"
lines = log.read_text(encoding="utf-8").splitlines()
log.write_text("\n".join(lines[:2]) + "\n", encoding="utf-8")
show("events_after_tail_truncation", lambda: len(rh.events(rid)))

receipt_dir = root2 / "tree-e" / "data" / "history" / "runs" / "run-2"
receipt_dir.mkdir(parents=True)
stream = []
previous = "0" * 64
for seq in range(1, 4):
    signed = R.sign_event(dict(base, seq=seq, step_id="s%d" % seq,
                               prev_sha256=previous), key)
    previous = signed["sha256"]
    stream.append(signed)
(receipt_dir / "events.log").write_text(
    "\n".join(json.dumps(item, sort_keys=True) for item in stream) + "\n",
    encoding="utf-8")
anchor = {"head_seq": 3, "head_sha256": stream[-1]["sha256"], "epoch": 1}
show("read_with_anchor_exact", lambda: len(R.read_executor_receipts(
    receipt_dir, "tf-e", public_key=pub, anchor=anchor)))
missing = root2 / "empty-dir"
show("read_missing_file_with_anchor_head3", lambda: R.read_executor_receipts(
    missing, "tf-e", public_key=pub, anchor={"head_seq": 3, "epoch": 1}))
show("read_extra_line_beyond_anchor_head2", lambda: R.read_executor_receipts(
    receipt_dir, "tf-e", public_key=pub,
    anchor={"head_seq": 2, "head_sha256": stream[1]["sha256"], "epoch": 1}))

interleaved = []
previous = "0" * 64
for seq in range(1, 7):
    sandbox = "sb-a" if seq % 2 else "sb-b"
    signed = R.sign_event(dict(base, seq=seq, sandbox_id=sandbox,
                               step_id="s%d" % seq, prev_sha256=previous), key)
    previous = signed["sha256"]
    interleaved.append(signed)
print("owner_merge_signature", str(inspect.signature(R.owner_merge)))
print("has_verify_delta", hasattr(R, "verify_delta"))
show("owner_merge_interleaved_sandbox_a", lambda: [
    item["seq"] for item in R.owner_merge(
        interleaved, "tf-o", {"tf-e": pub}, sandbox_id="sb-a")])
