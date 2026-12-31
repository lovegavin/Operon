#!/usr/bin/env python3
"""Recorded MCP trial round: clean installs on both sides, then the MCP stdio walkthrough."""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EVIDENCE = ROOT / "docs" / "audit" / "0.0.0" / "e2e-evidence"


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--evidence", default=str(EVIDENCE / "mcp-round1"))
    parser.add_argument("--fps", type=float, default=2.0)
    args = parser.parse_args(argv)

    evidence = Path(args.evidence)
    evidence.mkdir(parents=True, exist_ok=True)
    if (evidence / "screen").exists():
        shutil.rmtree(evidence / "screen")
    (evidence / "screen-stop").unlink(missing_ok=True)
    # m08210: keep the exact E2E driver code with the evidence
    code_dir = evidence / "code"
    code_dir.mkdir(exist_ok=True)
    for src in sorted((ROOT / "scripts").glob("demo_*.ps1")) + [
        ROOT / "scripts" / "record_screen.py", ROOT / "scripts" / "build_platform_packages.py",
        ROOT / "scripts" / "install_server.py", Path(__file__)]:
        if src.is_file():
            shutil.copy2(src, code_dir / src.name)
    (code_dir / "SHA256SUMS").write_text(
        "".join("%s  %s\n" % (hashlib.sha256(p.read_bytes()).hexdigest(), p.name)
                for p in sorted(code_dir.iterdir()) if p.is_file() and p.name != "SHA256SUMS"),
        encoding="utf-8")
    frames = evidence / "screen" / "frames"
    if frames.exists():
        shutil.rmtree(frames)
    frames.mkdir(parents=True)
    recorder = subprocess.Popen(
        [sys.executable, str(ROOT / "scripts" / "record_screen.py"),
         "--out", str(evidence / "screen"), "--seconds", "600", "--fps", "2",
         "--stop-file", str(evidence / "screen-stop")],
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
    )
    notes = []
    steps = []
    def note(step, **fields):
        entry = {"at": now(), "step": step, **fields}
        steps.append(entry)
        notes.append(json.dumps(entry, ensure_ascii=False))
        print(json.dumps(entry, ensure_ascii=False))

    for leftover in (r"C:\OperonSITrial\mcp-done.txt",):
        Path(leftover).unlink(missing_ok=True)
    console = subprocess.Popen(
        ["cmd.exe", "/c", "start", "OperonSI MCP trial", "powershell.exe", "-NoExit", "-ExecutionPolicy", "Bypass",
         "-File", str(ROOT / "scripts" / "demo_mcp.ps1")],
        cwd=str(ROOT), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    note("demo-console-started")

    done = Path(r"C:\OperonSITrial\mcp-done.txt")
    deadline = time.time() + 600
    while time.time() < deadline and not done.is_file():
        time.sleep(2)
    demo_ok = done.is_file()
    note("demo-finished", ok=demo_ok)
    time.sleep(3)

    generated = Path(r"C:\OperonSITrial\mcp-evidence")
    if generated.is_dir():
        target = evidence / "transcript"
        if target.exists():
            shutil.rmtree(target)
        shutil.copytree(generated, target)
        for path in sorted(target.rglob("*")):
            if path.is_file():
                note("evidence-file", name=str(path.relative_to(evidence)), sha256=sha256(path))

    (evidence / "screen-stop").write_text("stop", encoding="utf-8")
    try:
        recorder.wait(timeout=120)
    except subprocess.TimeoutExpired:
        recorder.kill()
        recorder.wait(timeout=10)
    summary = json.loads((evidence / "screen" / "recording.json").read_text(encoding="utf-8")) if (evidence / "screen" / "recording.json").is_file() else {}
    note("recording", **{k: summary.get(k) for k in ("frames", "duration_seconds", "gif_sha256")})

    readme = [
        "# Recorded MCP trial walkthrough (round 1)",
        "",
        f"- started_at: {steps[0]['at'] if steps else now()}",
        f"- finished_at: {now()}",
        f"- demo console: scripts/demo_mcp.ps1 (clean installs + MCP stdio walkthrough)",
        "- driver code archived under code/ (demo + client + recorder + installer)",
        f"- Windows root: C:\\OperonSITrial\\root-40-mcp",
        f"- Linux root: ~/operonsi-40-mcp (ssh -p 2222 gavin@localhost)",
        f"- recording: {summary.get('frames')} frames, {summary.get('duration_seconds')}s, gif sha256 {summary.get('gif_sha256')}",
        "",
        "## Steps",
        "",
    ]
    readme += [f"- `{entry['step']}`: " + ", ".join(f"{k}={v}" for k, v in entry.items() if k not in {"at", "step"}) for entry in steps]
    if not demo_ok:
        readme += ["", "**Result: FAILED** (demo console did not finish)"]
    (evidence / "README.md").write_text("\n".join(readme) + "\n", encoding="utf-8")
    (evidence / "demo.log").write_text("\n".join(notes) + "\n", encoding="utf-8")
    print(json.dumps({"evidence": str(evidence), "steps": len(steps), "frames": summary.get("frames")}))
    return 0 if demo_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
