#!/usr/bin/env python3
"""Adversarial guard: the protocol-violation suites must stay rejecting.

Runs the archive-extraction rejections and the CF fixture suite as real tests
(no xfail/skip) instead of grepping source strings (r10 code audit P1-6).
"""
from __future__ import annotations

import argparse
import io
import contextlib
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "tests" / "fixtures" / "protocols"
CF_REQUIRED = [f"CF-{n}" for n in (1, 2, 4, 5, 8, 9, 10, 11, 13, 18, 19, 21, 22)]
TESTS = ["tests/test_archive_extraction.py", "tests/test_assets_cf.py",
         "tests/test_capsule_build.py"]


def main() -> int:
    problems = []
    for name in CF_REQUIRED:
        path = FIXTURES / name / "fixture.json"
        if not path.is_file():
            problems.append(f"missing fixture: {name}")
            continue
        document = json.loads(path.read_text(encoding="utf-8"))
        if document.get("expected") is None and "protocol" not in document:
            problems.append(f"{name} fixture has no expected/protocol contract")
    if problems:
        print("FAIL guard_adversarial")
        for problem in problems:
            print("-", problem)
        return 1
    result = subprocess.run(
        [sys.executable, "-m", "pytest", *TESTS, "-q"],
        cwd=ROOT, text=True, capture_output=True,
    )
    tail = (result.stdout or result.stderr).strip().splitlines()[-1:]
    if result.returncode != 0:
        print("FAIL guard_adversarial — rejection suites are not green")
        for line in tail:
            print("-", line)
        return 1
    print("PASS guard_adversarial — " + (tail[0] if tail else "suites green"))
    return 0


def run(argv):
    parser = argparse.ArgumentParser()
    parser.add_argument("--report", default=None)
    options = parser.parse_args(argv)
    buffer = io.StringIO()
    with contextlib.redirect_stdout(buffer):
        code = main()
    text = buffer.getvalue()
    sys.stdout.write(text)
    if options.report:
        Path(options.report).write_text(text, encoding="utf-8")
        print(f"report written: {options.report}")
    return code


if __name__ == "__main__":
    sys.exit(run(sys.argv[1:]))

