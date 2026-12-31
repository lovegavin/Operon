"""Captured child text must never crash the parent on a non-UTF-8 locale."""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CALL = re.compile(r"capture_output=True,\s*text=True(?!,\s*errors=)")


def test_every_captured_text_call_declares_an_error_handler() -> None:
    offenders: list[str] = []
    for base in ("operonsi", "scripts", "src"):
        for path in (ROOT / base).rglob("*.py"):
            for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                if CALL.search(line):
                    offenders.append(f"{path.relative_to(ROOT)}:{number}")
    assert offenders == [], offenders
