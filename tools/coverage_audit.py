"""Audit which readers/operators the T03+ task suite actually exercises.

Reads the installed registry (ground truth for ids) and every workspace task
directory's route.json / coverage.json, then writes:

  docs/coverage/coverage_matrix.md   per-task coverage + global gaps
  docs/coverage/gaps.json            machine-readable gaps

Usage: python tools/coverage_audit.py [--workspace DIR] [--registry FILE]
"""
from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

DEFAULT_WORKSPACE = Path(r"D:/OperonSI Studio/OperonSI/workspace")
DEFAULT_REGISTRY = Path(r"D:/OperonSI Studio/OperonSI/current/library/registry.json")
TASK_RE = re.compile(r"^T(\d+[a-z0-9]*)[-_]")  # T111c / T57b2-style recheck dirs count too


def load_ids(registry: Path) -> tuple[set[str], set[str], dict[str, str]]:
    data = json.loads(registry.read_text(encoding="utf-8"))
    readers, operators, categories = set(), set(), {}
    for d in data["descriptors"]:
        if d.get("kind") == "reader":
            readers.add(d["id"])
        elif d.get("kind") == "operator":
            operators.add(d["id"])
            categories[d["id"]] = d.get("category") or "-"
    return readers, operators, categories


def referenced(task_dir: Path) -> tuple[set[str], set[str], set[str]]:
    """Return (readers, operators, unknown) mentioned by one task."""
    readers, operators, unknown = set(), set(), set()
    for name in ("route.json", "coverage.json"):
        path = task_dir / name
        if not path.is_file():
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        # structured fields
        for m in re.finditer(r'"reader"\s*:\s*"([A-Za-z0-9_]+)"', text):
            readers.add(m.group(1))
        for m in re.finditer(r'"op"\s*:\s*"([A-Za-z0-9_]+)"', text):
            operators.add(m.group(1))
        # compact route strings: "read FastaReader:..." / "op foo"
        for m in re.finditer(r'\bread\s+([A-Za-z0-9_]+)\s*:', text):
            readers.add(m.group(1))
        for m in re.finditer(r'"([A-Za-z0-9_]+):', text):
            token = m.group(1)
            if token.endswith("Reader"):
                readers.add(token)
    return readers, operators, unknown


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--workspace", type=Path, default=DEFAULT_WORKSPACE)
    ap.add_argument("--registry", type=Path, default=DEFAULT_REGISTRY)
    ap.add_argument("--out", type=Path, default=Path("docs/coverage"))
    args = ap.parse_args()

    all_readers, all_operators, categories = load_ids(args.registry)
    covered_r: dict[str, list[str]] = {}
    covered_o: dict[str, list[str]] = {}
    unknown_r: dict[str, list[str]] = {}
    unknown_o: dict[str, list[str]] = {}
    tasks: list[tuple[str, Path]] = []

    for child in sorted(args.workspace.iterdir()):
        if not child.is_dir() or not TASK_RE.match(child.name):
            continue
        tasks.append((child.name, child))
        rs, os_, _ = referenced(child)
        for r in sorted(rs):
            if r in all_readers:
                covered_r.setdefault(r, []).append(child.name)
            else:
                unknown_r.setdefault(r, []).append(child.name)
        for o in sorted(os_):
            if o in all_operators:
                covered_o.setdefault(o, []).append(child.name)
            else:
                unknown_o.setdefault(o, []).append(child.name)

    missing_r = sorted(all_readers - set(covered_r))
    missing_o = sorted(all_operators - set(covered_o))
    args.out.mkdir(parents=True, exist_ok=True)
    gaps = {
        "tasks": len(tasks),
        "readers_total": len(all_readers),
        "readers_covered": len(covered_r),
        "operators_total": len(all_operators),
        "operators_covered": len(covered_o),
        "missing_readers": missing_r,
        "missing_operators": missing_o,
        "unknown_reader_refs": unknown_r,
        "unknown_operator_refs": unknown_o,
        "coverage_readers": {k: v for k, v in sorted(covered_r.items())},
        "coverage_operators": {k: v for k, v in sorted(covered_o.items())},
    }
    (args.out / "gaps.json").write_text(json.dumps(gaps, indent=1, ensure_ascii=False), encoding="utf-8")

    lines = ["# Coverage audit", "",
             f"- tasks: {len(tasks)}",
             f"- readers: {len(covered_r)}/{len(all_readers)}",
             f"- operators: {len(covered_o)}/{len(all_operators)}", ""]
    lines.append("## Missing readers (%d)" % len(missing_r))
    for r in missing_r:
        lines.append(f"- `{r}`")
    lines.append("")
    lines.append("## Missing operators (%d)" % len(missing_o))
    by_cat: dict[str, list[str]] = {}
    for o in missing_o:
        by_cat.setdefault(categories.get(o, "-"), []).append(o)
    for cat in sorted(by_cat):
        lines.append(f"### {cat} ({len(by_cat[cat])})")
        for o in by_cat[cat]:
            lines.append(f"- `{o}`")
        lines.append("")
    lines.append("## Per-task references")
    for name, child in tasks:
        rs, os_, _ = referenced(child)
        lines.append(f"- {name}: readers {len(rs)}, operators {len(os_)}")
    (args.out / "coverage_matrix.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(json.dumps({k: gaps[k] for k in ("tasks", "readers_covered", "readers_total", "operators_covered", "operators_total")}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
