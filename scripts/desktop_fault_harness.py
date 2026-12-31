#!/usr/bin/env python3
"""Fault-injection acceptance harness for the 6.0.0 desktop installer.

The harness drives the *published* installer CLI on a Windows host and is the
executable reference for F1 (installer killed mid-upgrade), F2 (upgrade failure
leaves a recoverable installation), F2b (stock 5.12.67 upgrade deletes the
replaced tree only after success and migrates the workspace) and F3 (profile
directory disappears during upgrade; the installer must rebuild a usable
profile).

Faults are injected through two test-only environment variables implemented in
`installer/InstallEngine.cs`:

* ``OPERONSI_SETUP_FAULT=after-prepare``  -> exit 97 after the old installation is
  prepared, before any new version tree is staged.
* ``OPERONSI_SETUP_FAULT=before-current`` -> exit 98 after the new version tree is
  promoted but before ``current`` is switched.
* ``OPERONSI_SETUP_FAULT_PROFILE=rename`` -> rename the reused profile directory
  once identity reuse has been decided.

Exit codes: 0 all selected scenarios passed, 1 failure, 2 skipped (not Windows
or no installer/payload available). On Linux the harness always skips: gates
that cite it must record ``not_run`` until the Windows E2E stage runs it.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

INSTALLER_NAMES = ("OperonSI Studio Setup.exe", "OperonSI_Setup.exe", "OperonSISetup.exe")


def find_installer(explicit: str | None) -> Path | None:
    if explicit:
        path = Path(explicit)
        return path if path.exists() else None
    for base in (Path("dist"), Path("installer/bin/Release/net8.0-windows"), Path(".")):
        if not base.exists():
            continue
        for name in INSTALLER_NAMES:
            candidate = base / name
            if candidate.exists():
                return candidate
        for candidate in base.glob("*.exe"):
            if "Setup" in candidate.name and "Uninstall" not in candidate.name:
                return candidate
    return None


def find_payload(explicit: str | None) -> Path | None:
    if explicit:
        path = Path(explicit)
        return path if path.exists() else None
    for pattern in ("dist/payload*.zip", "dist/*payload*.zip", "installer/bin/Release/net8.0-windows/payload*.zip"):
        found = sorted(Path(".").glob(pattern))
        if found:
            return found[0]
    return None


def run_installer(installer: Path, root: Path, payload: Path | None, *, fault: str | None = None,
                  fault_profile: bool = False, force: bool = True, timeout: int = 600) -> subprocess.CompletedProcess[str]:
    command = [str(installer), "--cli", "--install-dir", str(root), "--no-register"]
    if payload is not None:
        command += ["--payload", str(payload)]
    if force:
        command.append("--force")
    env = dict(os.environ)
    if fault:
        env["OPERONSI_SETUP_FAULT"] = fault
    if fault_profile:
        env["OPERONSI_SETUP_FAULT_PROFILE"] = "rename"
    return subprocess.run(command, capture_output=True, text=True, env=env, timeout=timeout)


def read_json(path: Path) -> dict:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def receipt(root: Path) -> dict:
    for path in (root / "data" / "installation.json", root / "installation.json"):
        if path.exists():
            return read_json(path)
    return {}


def current_tree(root: Path) -> str | None:
    target = root / "current"
    try:
        return os.path.realpath(target) if target.exists() or target.is_symlink() else None
    except OSError:
        return None


def version_dirs(root: Path) -> list[str]:
    base = root / "versions"
    if not base.exists():
        return []
    return sorted(p.name for p in base.iterdir() if p.is_dir() and not p.name.startswith(".install-"))


def seed_install(installer: Path, root: Path, payload: Path | None) -> dict:
    result = run_installer(installer, root, payload)
    ok = result.returncode == 0
    if not ok:
        raise RuntimeError(f"seed install failed ({result.returncode}): {result.stderr[-2000:]}")
    data = receipt(root)
    if not data:
        raise RuntimeError("seed install produced no receipt")
    return data


def scenario_f1(installer: Path, payload: Path | None, work: Path) -> list[str]:
    root = work / "OperonSI"
    seed_install(installer, root, payload)
    before_current = current_tree(root)
    before_versions = version_dirs(root)
    result = run_installer(installer, root, payload, fault="after-prepare")
    problems = []
    if result.returncode != 97:
        problems.append(f"F1: expected exit 97, got {result.returncode}: {result.stderr[-800:]}")
    if current_tree(root) != before_current:
        problems.append("F1: current junction changed although the installer was killed")
    if version_dirs(root) != before_versions:
        problems.append("F1: version trees changed although the installer was killed")
    if not (root / "data" / "installation.json").exists():
        problems.append("F1: receipt missing after killed installer")
    return problems


def scenario_f2(installer: Path, payload: Path | None, work: Path) -> list[str]:
    root = work / "OperonSI"
    seed_install(installer, root, payload)
    result = run_installer(installer, root, payload, fault="before-current")
    problems = []
    if result.returncode != 98:
        problems.append(f"F2: expected exit 98, got {result.returncode}: {result.stderr[-800:]}")
    if not (root / "data" / "installation.json").exists():
        problems.append("F2: receipt missing after killed installer")
    retry = run_installer(installer, root, payload)
    if retry.returncode != 0:
        problems.append(f"F2: retry after killed installer failed: {retry.stderr[-800:]}")
    data = receipt(root)
    if data and not (root / data.get("current", "")).exists():
        problems.append("F2: retry did not leave a runnable current version")
    return problems


def scenario_f2b(installer: Path, payload: Path | None, work: Path) -> list[str]:
    app = work / "OperonSI"
    legacy_version = "versions/5.12.67-stock"
    tree = app / legacy_version
    tree.mkdir(parents=True)
    (tree / "OperonSI Studio.exe").write_bytes(b"MZ stock host placeholder")
    (tree / "mods").mkdir()
    (app / "current").symlink_to(tree, target_is_directory=True) if hasattr(os, "symlink") else None
    (app / "installation.json").write_text(json.dumps({
        "schema": "operonsi-install/2", "version": "5.12.67", "current": legacy_version,
    }), encoding="utf-8")
    workspace = app / "workspace"
    workspace.mkdir()
    (workspace / "marker.txt").write_text("stock workspace survives upgrade", encoding="utf-8")
    result = run_installer(installer, app, payload)
    problems = []
    if result.returncode != 0:
        return [f"F2b: upgrade over stock 5.12.67 failed: {result.stderr[-1200:]}"]
    versions = version_dirs(app)
    if not any(name.startswith("5.12.67") for name in versions):
        problems.append("F2b: retired 5.12.67 tree was deleted; design 2.5 keeps every tree")
    if not versions:
        problems.append("F2b: no version tree after upgrade")
    try:
        registry = json.loads((app / "trees.json").read_text(encoding="utf-8"))
        states = {item.get("state") for item in (registry.get("trees") or {}).values()}
        if "retired" not in states:
            problems.append("F2b: the replaced tree is not marked retired in trees.json")
    except (OSError, ValueError):
        problems.append("F2b: trees.json missing or invalid after upgrade")
    if not (app / "data" / "installation.json").exists():
        problems.append("F2b: receipt missing after upgrade")
    if not (work / "workspace" / "marker.txt").exists():
        problems.append("F2b: workspace was not migrated to the sibling workspace")
    return problems


def scenario_f3(installer: Path, payload: Path | None, work: Path) -> list[str]:
    root = work / "OperonSI"
    seed_install(installer, root, payload)
    profile_before = receipt(root).get("profile_dir") or receipt(root).get("profile")
    result = run_installer(installer, root, payload, fault_profile=True)
    problems = []
    if result.returncode != 0:
        problems.append(f"F3: upgrade failed when the profile disappeared: {result.stderr[-1200:]}")
    data = receipt(root)
    profile_after = data.get("profile_dir") or data.get("profile")
    if profile_after and not Path(profile_after).is_dir():
        problems.append("F3: installer did not rebuild the profile directory")
    if not profile_before:
        problems.append("F3: receipt does not record the profile directory")
    return problems


def scenario_f5(installer: Path, payload: Path | None, work: Path) -> list[str]:
    """F5 is the restore-state acceptance covered by the Python API test."""
    result = subprocess.run([sys.executable, "-m", "pytest", "tests/test_libraries_restore.py", "-q"],
                            capture_output=True, text=True, timeout=600)
    if result.returncode != 0:
        return [f"F5: restore tests failed: {result.stdout[-1500:]}{result.stderr[-800:]}"]
    return []


SCENARIOS = {
    "f1": scenario_f1,
    "f2": scenario_f2,
    "f2b": scenario_f2b,
    "f3": scenario_f3,
    "f5": scenario_f5,
}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--installer", help="published installer executable")
    parser.add_argument("--payload", help="payload zip passed to --payload")
    parser.add_argument("--scenario", default="f1,f2,f2b,f3", help="comma separated: f1,f2,f2b,f3,f5")
    parser.add_argument("--workroot", help="scratch directory (default: a fresh temp dir)")
    parser.add_argument("--keep", action="store_true", help="keep the scratch directory")
    args = parser.parse_args(argv)
    selected = [name.strip().lower() for name in args.scenario.split(",") if name.strip()]
    unknown = [name for name in selected if name not in SCENARIOS]
    if unknown:
        print(f"unknown scenario(s): {', '.join(unknown)}", file=sys.stderr)
        return 1
    if not sys.platform.startswith("win"):
        print("SKIP desktop fault harness: requires Windows (run it in the Windows E2E stage)")
        return 2
    installer = find_installer(args.installer)
    payload = find_payload(args.payload)
    if installer is None:
        print("SKIP desktop fault harness: published installer not found (build dist/ first)")
        return 2
    work = Path(args.workroot) if args.workroot else Path(tempfile.mkdtemp(prefix="operonsi-fault-"))
    if work.exists():
        shutil.rmtree(work)
    work.mkdir(parents=True)
    failed: list[str] = []
    try:
        for index, name in enumerate(selected, 1):
            scenario_work = work / name
            scenario_work.mkdir()
            print(f"[{index}/{len(selected)}] {name}: running", flush=True)
            problems = SCENARIOS[name](installer, payload, scenario_work)
            if problems:
                failed.extend(problems)
                print(f"[{index}/{len(selected)}] {name}: FAIL")
                for problem in problems:
                    print("  - " + problem)
            else:
                print(f"[{index}/{len(selected)}] {name}: ok")
    finally:
        if not args.keep and work.exists():
            shutil.rmtree(work, ignore_errors=True)
            time.sleep(0)  # keep flake8 quiet
    if failed:
        print(f"FAIL {len(failed)} problem(s)")
        return 1
    print(f"PASS {len(selected)} fault scenario(s)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
