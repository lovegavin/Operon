#!/usr/bin/env python3
"""Release guard: one command that proves the 6.0.0 gates that can run locally."""
from pathlib import Path
import subprocess
import sys
import shutil

ROOT = Path(__file__).resolve().parents[1]


def run(script, *args):
    return subprocess.run([sys.executable, str(ROOT / "scripts" / script), *args],
                          cwd=ROOT, capture_output=True, text=True)


def main() -> int:
    problems = []
    version = run("check_version_consistency.py")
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
    if problems:
        print("FAIL guard_release")
        for problem in problems:
            print("-", problem)
        return 1
    print("PASS guard_release")
    return 0


if __name__ == "__main__":
    sys.exit(main())
