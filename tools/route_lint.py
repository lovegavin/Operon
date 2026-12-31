#!/usr/bin/env python3
"""Static lint of workspace task routes against the installed operator registry.

The generated scaffold routes (`<task>/route.json`) were authored by an
automation pass that did not read the live schemas, so many of them name
parameters that do not exist or omit required ones. This tool re-checks every
route with no engine call, prints a per-task issue list, and writes
`docs/coverage/route_lint.json` for the coverage ledger.

Usage:
    python tools/route_lint.py [--workspace DIR] [--registry FILE] [--json OUT]

Exit status: 0 when clean, 1 when at least one issue is found.
"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

DEFAULT_WORKSPACE = Path("D:/OperonSI Studio/OperonSI/workspace")
DEFAULT_REGISTRY = Path("D:/OperonSI Studio/OperonSI/current/library/registry.json")
TASK_RE = re.compile(r"^T\d{2}")


def load_registry(path: Path) -> dict:
    data = json.loads(path.read_text(encoding="utf-8"))
    out: dict[str, dict] = {}
    for item in data.get("descriptors", []):
        schema = item.get("parameters_schema") or {}
        props = (schema.get("properties") or {})
        out[item["id"]] = {
            "kind": item.get("kind"),
            "arity": item.get("inputs_arity"),
            "output_parameter": item.get("output_parameter"),
            "params": set(props),
            "required": set(schema.get("required") or []),
            "contracts": item.get("contracts") or {},
        }
    return out


def read_route(path: Path) -> dict:
    raw = path.read_bytes()
    for enc in ("utf-8", "gb18030", "cp936"):
        try:
            return json.loads(raw.decode(enc))
        except (UnicodeDecodeError, json.JSONDecodeError):
            continue
    raise ValueError(f"cannot decode {path}")


def lint_route(route: dict, reg: dict) -> list[dict]:
    issues: list[dict] = []
    for step in route.get("steps") or []:
        sid = step.get("id") or "?"
        kind = step.get("kind")
        if kind == "read":
            rid = step.get("reader")
            if rid not in reg:
                issues.append({"step": sid, "code": "unknown_reader", "detail": rid})
        elif kind == "op":
            op = step.get("op")
            if op not in reg:
                issues.append({"step": sid, "code": "unknown_op", "detail": op})
                continue
            spec = reg[op]
            params = step.get("params") or {}
            for name in sorted(params):
                if name in {"output", "name"}:
                    continue
                if spec["params"] and name not in spec["params"]:
                    issues.append({"step": sid, "code": "unknown_param", "op": op, "detail": name})
            for name in sorted(spec["required"]):
                if name not in params and name not in {"output"}:
                    issues.append({"step": sid, "code": "missing_required", "op": op, "detail": name})
            ins = step.get("in_")
            if isinstance(ins, list) and isinstance(spec["arity"], int) and spec["arity"] >= 1:
                if len(ins) != spec["arity"]:
                    issues.append({
                        "step": sid, "code": "arity_mismatch", "op": op,
                        "detail": f"route wires {len(ins)} input(s), descriptor arity is {spec['arity']}",
                    })
    return issues


def check_runtime(route):
    """Flag runtime.execution.node: it forces the manual planning branch, which makes
    every node report `selected environment is unavailable.` (AGENTS/runtime trap)."""
    out = []
    runtime = route.get("runtime") or {}
    execution = runtime.get("execution") or {}
    if isinstance(execution, dict) and execution.get("node"):
        out.append({
            "step": "runtime",
            "code": "runtime_execution_node",
            "detail": (
                "runtime.execution.node forces the manual branch; drop it so the pool "
                "scheduler picks the node (symptom: 'selected environment is unavailable.')"
            ),
        })
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--workspace", type=Path, default=DEFAULT_WORKSPACE)
    ap.add_argument("--registry", type=Path, default=DEFAULT_REGISTRY)
    ap.add_argument("--json", type=Path, default=Path("docs/coverage/route_lint.json"))
    args = ap.parse_args()

    reg = load_registry(args.registry)
    report = {"registry": str(args.registry), "descriptors": len(reg), "tasks": [], "totals": {}}
    total = 0
    for child in sorted(args.workspace.iterdir()):
        if not child.is_dir() or not TASK_RE.match(child.name):
            continue
        route_path = child / "route.json"
        if not route_path.is_file():
            continue
        try:
            route = read_route(route_path)
        except ValueError as exc:
            report["tasks"].append({"task": child.name, "issues": [{"code": "unreadable", "detail": str(exc)}]})
            total += 1
            continue
        issues = lint_route(route, reg)
        issues.extend(check_runtime(route))
        total += len(issues)
        report["tasks"].append({
            "task": child.name,
            "steps": len(route.get("steps") or []),
            "issues": issues,
        })

    report["totals"] = {
        "tasks": len(report["tasks"]),
        "clean_tasks": sum(1 for t in report["tasks"] if not t["issues"]),
        "issues": total,
    }
    args.json.parent.mkdir(parents=True, exist_ok=True)
    args.json.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    for task in report["tasks"]:
        if task["issues"]:
            print(f"{task['task']}: {len(task['issues'])} issue(s)")
            for issue in task["issues"]:
                bits = " ".join(f"{k}={v}" for k, v in issue.items() if k != "code")
                print(f"  [{issue['code']}] {bits}")
    t = report["totals"]
    print(f"\n{t['clean_tasks']}/{t['tasks']} routes clean, {t['issues']} issue(s) total -> {args.json}")
    return 0 if total == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
