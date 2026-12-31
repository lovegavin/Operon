"""Recorded evidence: a real multi-step run on the installed build 57 root.

Builds a two-operator demo library and a stdio slot, installs both through the
CLI (tickets included), saves a graph, builds a capsule, starts the run and
records status/journal/receipts under docs/audit/1.0.0/e2e-evidence/run-real/.
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))
from operonsi.libraries.package import build_library_wheel  # noqa: E402

ROOT = Path(r"C:\OperonSITrial\plat57src\install")
EVIDENCE = REPO / "docs/audit/1.0.0/e2e-evidence/run-real"
SRC = Path(r"C:\OperonSITrial\run-src")
OPERONSI = ROOT / "bin" / "operonsi.cmd"

LIB = "demo-run"
OP_ALIGN = "align"
OP_REPORT = "report"

SLOT_PAYLOAD = '''\
import json
import sys

request = json.loads(sys.stdin.readline())
operator = request.get("operator") or {}
if isinstance(operator, dict):
    operator = str(operator.get("operator") or operator.get("name") or operator.get("id") or "").rsplit(".", 1)[-1]
params = request.get("params") or {}
if operator == "align":
    rows = params.get("limit", 3)
    open("rows.txt", "w", encoding="utf-8").write("\\n".join("row-%d" % i for i in range(rows)))
    outputs = {"rows": "rows.txt"}
else:
    data = open("rows.txt", encoding="utf-8").read() if True else ""
    open("report.txt", "w", encoding="utf-8").write("report\\n" + data)
    outputs = {"report": "report.txt"}
print(json.dumps({"schema": "slot-interpreter/1", "status": "ok", "outputs": outputs}))
'''


def run(args, stdin_text: str | None = None) -> dict:
    cmd = ["cmd", "/c", str(OPERONSI), "--root", str(ROOT), "--json", *args]
    SRC.mkdir(parents=True, exist_ok=True)
    proc = subprocess.run(cmd, input=stdin_text, text=True, capture_output=True, timeout=300, cwd=str(SRC))
    payload: dict = {}
    try:
        payload = json.loads(proc.stdout.strip() or "{}")
    except json.JSONDecodeError:
        payload = {"_raw_stdout": proc.stdout[-2000:]}
    payload["_exit"] = proc.returncode
    payload["_stderr_tail"] = proc.stderr[-1500:]
    return payload


def write(name: str, payload: dict) -> None:
    (EVIDENCE / "out").mkdir(parents=True, exist_ok=True)
    (EVIDENCE / "out" / name).write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def lib_source() -> Path:
    source = SRC / "libsrc"
    operators = source / "operators"
    operators.mkdir(parents=True)
    (operators / "__init__.py").write_text("", encoding="utf-8")
    (operators / "align.py").write_text("def run(context, params):\n    return {}\n", encoding="utf-8")
    manifest = {
        "schema": "operator-sdk/1",
        "library": {"name": LIB, "version": "1.0.0"},
        "operators": [
            {
                "id": "demo-run.align",
                "title": "Align rows",
                "entry": "operators.align:run",
                "params_schema": {"type": "object", "properties": {"limit": {"type": "integer"}}},
                "outputs": [{"name": "rows", "media_type": "text/plain"}],
                "artifacts": [],
                "runtime": {},
            },
            {
                "id": "demo-run.report",
                "title": "Report",
                "entry": "operators.align:run",
                "params_schema": {"type": "object", "properties": {}},
                "outputs": [{"name": "report", "media_type": "text/plain"}],
                "artifacts": [],
                "runtime": {},
            },
        ],
        "vendor": [],
        "requires": {"python": ">=3.10", "sdk": "operator-sdk/1"},
    }
    (source / "library.json").write_text(json.dumps(manifest), encoding="utf-8")
    return source


def slot_source() -> Path:
    source = SRC / "slotsrc"
    payload = source / "payload"
    payload.mkdir(parents=True, exist_ok=True)
    (payload / "slot_main.py").write_text(SLOT_PAYLOAD, encoding="utf-8")
    manifest = {
        "schema": "slot-manifest/1",
        "name": "demo-aligner",
        "version": "1.0.0",
        "protocol": 1,
        "sdk": {"required": "operator-sdk/1"},
        "entry": {"command": ["python", "slot_main.py"], "mode": "stdio"},
        "capabilities": ["align", "report", "demo-run.align", "demo-run.report"],
        "stateful": False,
        "limits": {"max_seconds": 120},
        "created_at": "2026-12-14T00:00:00Z",
        "built_by": "run-evidence",
    }
    (source / "slot-manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    return source


def graph_doc() -> dict:
    return {
        "schema": "graph/1",
        "graph_id": "run-evidence",
        "name": "Run evidence",
        "nodes": [
            {"id": "n1", "operator": {"library": {"name": LIB, "version": "1.0.0"}, "operator": "demo-run.align"}, "params": {"limit": 3}},
            {"id": "n2", "operator": {"library": {"name": LIB, "version": "1.0.0"}, "operator": "demo-run.report"}, "params": {}},
        ],
        "edges": [{"from": "n1", "to": "n2", "to_input": "rows"}],
        "layout": {"nodes": {"n1": {"x": 80, "y": 80}, "n2": {"x": 380, "y": 80}}},
    }


def main() -> int:
    EVIDENCE.mkdir(parents=True, exist_ok=True)
    SRC.mkdir(parents=True, exist_ok=True)
    shutil.rmtree(SRC / "libsrc", ignore_errors=True)
    shutil.rmtree(SRC / "slotsrc", ignore_errors=True)
    for old in SRC.glob("*.opslot"):
        old.unlink()
    wheel = build_library_wheel(lib_source(), out=SRC)
    slot = slot_source()
    graph_path = SRC / "graph.json"
    graph_path.write_text(json.dumps(graph_doc(), indent=2), encoding="utf-8")

    steps: list[tuple[str, dict]] = []
    bootstrap_token = ROOT / "data" / "root" / "bootstrap-token"
    if not (ROOT / "data" / "accounts" / "accounts.json").exists():
        out = run(["account", "bootstrap", "--user", "admin", "--token-file", str(bootstrap_token)])
        steps.append(("01-bootstrap", out))
        match = re.search(r"(?i)password[^\n:]*:\s*(\S+)", out.get("_stderr_tail", ""))
        password = match.group(1) if match else ""
        (EVIDENCE / "admin-password.txt").write_text(password + "\n", encoding="utf-8")
        print("bootstrap exit", out.get("_exit"), "pwlen", len(password), "stderr-head", out.get("_stderr_tail","")[:200].replace("\n"," | "))
    else:
        password = (EVIDENCE / "admin-password.txt").read_text(encoding="utf-8").strip()

    out = run(["login", "--user", "admin", "--password-stdin"], stdin_text=password + "\n")
    steps.append(("02-login", out))
    if not out.get("logged_in"):
        print("login failed", out.get("_stderr_tail"))
        return 1

    out = run(["slot-build", "build", "--source", str(slot), "--out", str(SRC / "demo-aligner.opslot")])
    steps.append(("04-slot-build", out))
    built = sorted(SRC.glob("*.opslot"))
    slot_package = str(built[0]) if built else str(SRC / "demo-aligner.opslot")

    ticket_purposes = {
        "03-library-install": "library-installer.install",
        "05-slot-install": "slot-installer.install",
    }
    for name, purpose in ticket_purposes.items():
        issued = run(["elevated", "issue", "--purpose", purpose, "--password-stdin"], stdin_text=password + "\n")
        steps.append(("ticket-" + purpose, issued))
        ticket = issued.get("token", "")
        if name == "03-library-install":
            out = run(["--ticket", ticket, "library-installer", "install", "--file", str(wheel), "--replace"])
        else:
            out = run(["--ticket", ticket, "slot-installer", "install", "--file", slot_package, "--replace"])
        steps.append((name, out))
        if out.get("_exit") != 0:
            print(name, "failed:", out.get("_stderr_tail"))
            return 1

    out = run(["graph", "save", "--file", str(graph_path)])
    steps.append(("06-graph-save", out))
    if out.get("_exit") != 0:
        print("graph save failed", out.get("_stderr_tail"))
        return 1
    out = run(["capsule", "build", "--graph", "run-evidence", "--slot", "demo-aligner=1"])
    steps.append(("07-capsule-build", out))
    capsule_id = out.get("capsule_id") or (out.get("receipt") or {}).get("detail", {}).get("capsule_id", "")
    if not capsule_id:
        print("capsule build failed", json.dumps(out, ensure_ascii=False)[:500])
        return 1
    reqs = SRC / "requirements.json"
    reqs.write_text(json.dumps({"schema": "asset-requirements/1", "requirements": []}), encoding="utf-8")
    resolved = run(["asset", "resolve", "--requirements", str(reqs), "--save"])
    steps.append(("07b-asset-resolve", resolved))
    detail = (resolved.get("receipt") or {}).get("detail") or {}
    plans = sorted((ROOT / "data" / "plans").glob("asp1_*.json"), key=lambda q: q.stat().st_mtime)
    plan_id = plans[-1].stem if plans else ""
    out = run(["run", "run", "--capsule", capsule_id, "--asset-plan", plan_id])
    steps.append(("08-run-start", out))
    detail = (out.get("receipt") or {}).get("detail") or {}
    run_id = out.get("run_id") or (detail.get("run") or {}).get("run_id") or (out.get("run") or {}).get("run_id", "")
    if run_id:
        steps.append(("09-run-status", run(["run", "status", "--run", run_id])))
        steps.append(("10-run-journal", run(["run", "journal", "--run", run_id])))
        receipts = run(["receipt", "ls"])
        steps.append(("11-receipt-ls", receipts))
        rows = receipts.get("receipts") or []
        first_id = (rows[0].get("receipt_id") or rows[0].get("id")) if rows else ""
        if first_id:
            steps.append(("12-receipt-show", run(["receipt", "show", first_id])))
    for name, payload in steps:
        write(name + ".json", payload)

    lines = ["# Run evidence (build 57)", "", "Installed root: `%s`" % ROOT, ""]
    for name, payload in steps:
        lines.append("- **%s**: exit=%s" % (name, payload.get("_exit")))
        for key in ("action", "run_id", "capsule_id", "status", "phase", "digest", "ok"):
            if key in payload:
                lines.append("  - %s: `%s`" % (key, payload[key]))
    (EVIDENCE / "RUN.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("evidence written:", EVIDENCE)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
