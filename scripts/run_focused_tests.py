#!/usr/bin/env python
"""Run the authoritative 1.0.0 focused regression suites.

The 6.0-era tree still contains thousands of legacy tests that cannot be
collected; the release gate is this focused list plus ``scripts/e2e_0_0_0.py``.

Suites run in three batches: a single pytest process over all of them has been
observed to hang, while each batch finishes in minutes.

Usage:
    python scripts/run_focused_tests.py            # focused suites
    python scripts/run_focused_tests.py --e2e      # focused suites + E2E
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TESTS = ROOT / "tests"

# Authoritative suites for 1.0.0 (files must exist).
BATCHES = [
    [
        "test_root_cli.py",
        "test_run_service.py",
        "test_authorization.py",
        "test_module_cli.py",
        "test_receipts.py",
        "test_host.py",
        "test_root_remote.py",
        "test_paths.py",
        "test_catalog_drift.py",
    ],
    [
        "test_slots_v0.py",
        "test_libraries_v0.py",
        "test_mcp_v0.py",
        "test_web_v0.py",
    ],
    [
        "test_graphs_v0.py",
        "test_capsules_v0.py",
        "test_packaging.py",
        "test_installer.py",
        "test_installation_maintenance.py",
        "test_host_service.py",
        "test_ui_auth.py",
        "test_studio_package.py",
        "test_seed_library.py",
    ],
]


def run_batch(files: list[str]) -> tuple[int, str]:
    missing = [f for f in files if not (TESTS / f).is_file()]
    if missing:
        raise SystemExit(f"missing suites: {missing}")
    cmd = [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"]
    cmd += [str(TESTS / f) for f in files]
    proc = subprocess.run(cmd, cwd=ROOT, text=True, capture_output=True)
    tail = (proc.stdout or "").strip().splitlines()
    summary = tail[-1] if tail else proc.stderr.strip()[-400:]
    return proc.returncode, summary


def main() -> int:
    failed = 0
    for index, files in enumerate(BATCHES, 1):
        code, summary = run_batch(files)
        print(f"batch {index}: rc={code} {summary}", flush=True)
        if code != 0:
            failed += 1
    if "--e2e" in sys.argv:
        e2e = subprocess.run(
            [sys.executable, str(ROOT / "scripts" / "e2e_0_0_0.py")],
            cwd=ROOT,
            text=True,
            capture_output=True,
        )
        print(f"e2e: rc={e2e.returncode}")
        if e2e.returncode != 0:
            print((e2e.stdout or "")[-2000:])
            print((e2e.stderr or "")[-2000:])
            failed += 1
    print("FOCUSED: " + ("PASS" if failed == 0 else f"FAIL ({failed} batch(es))"))
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
