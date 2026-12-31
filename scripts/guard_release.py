#!/usr/bin/env python3
"""Release guard: one command that proves the 6.0.0 gates that can run locally."""
from pathlib import Path
import shutil
import hashlib
import json
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]


def run(script, *args):
    return subprocess.run([sys.executable, str(ROOT / "scripts" / script), *args],
                          cwd=ROOT, capture_output=True, text=True)


CONTRACT_TESTS = [
    "tests/test_receipt_chain.py",
    "tests/test_pool_runtime.py",
    "tests/test_scheduling.py",
    "tests/test_tree_registry.py",
    "tests/test_installer_build_identity.py",
    "tests/test_plan_contract.py",
]


def pytest_contract():
    tests = [name for name in CONTRACT_TESTS if (ROOT / name).is_file()]
    if not tests:
        return "no 2.5 contract tests found"
    result = subprocess.run([sys.executable, "-m", "pytest", *tests, "-q"],
                            cwd=ROOT, capture_output=True, text=True)
    if result.returncode != 0:
        return "2.5 contract tests failed: " + result.stdout.strip()[-400:]
    return None


def native_evidence():
    path = ROOT / "tests" / "native_setup" / "last-run.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return "native evidence missing or unreadable: " + str(exc)
    if data.get("output") != "PASS: 106 native installer checks":
        return "native evidence is not a recorded PASS: " + repr(data.get("output"))
    digest = hashlib.sha256()
    for item in sorted((ROOT / "installer").glob("*.cs")) + sorted((ROOT / "installer").glob("*.csproj")):
        digest.update(item.name.encode())
        digest.update(item.read_text(encoding="utf-8-sig").replace("\r\n", "\n").encode())
    if data.get("installer_sha256") != digest.hexdigest():
        return "native evidence is stale: installer sources changed since the recorded run"
    return None


def native_setup():
    dotnet = shutil.which("dotnet")
    if not dotnet:
        recorded = native_evidence()
        if recorded is None:
            return None
        return recorded
    root = ROOT / "tests" / "native_setup"
    if not root.is_dir():
        return "native installer suite missing: tests/native_setup"
    result = subprocess.run([dotnet, "run", "--project", "tests/native_setup", "-c", "Release",
                             "--", "/tmp/operonsi-guard-native"], cwd=ROOT, capture_output=True, text=True)
    if result.returncode != 0:
        return "native installer suite failed: " + (result.stdout + result.stderr).strip()[-400:]
    return None


def main() -> int:
    problems = []
    version = run("check_version_consistency.py", "--strict")
    if version.returncode != 0:
        problems.append("check_version_consistency failed: " + version.stdout.strip())
    protocol = run("check_protocol_status.py")
    if protocol.returncode != 0:
        problems.append("check_protocol_status failed: " + protocol.stdout.strip())
    api = run("guard_api.py")
    if api.returncode != 0:
        problems.append("guard_api failed: " + api.stdout.strip())
    adversarial = run("guard_adversarial.py")
    if adversarial.returncode != 0:
        problems.append("guard_adversarial failed: " + adversarial.stdout.strip())
    contract = pytest_contract()
    if contract is not None:
        problems.append(contract)
    native = native_setup()
    if native is not None:
        problems.append(native)
    if problems:
        print("FAIL guard_release")
        for problem in problems:
            print("-", problem)
        return 1
    print("PASS guard_release")
    return 0


if __name__ == "__main__":
    sys.exit(main())
