"""Every shipped module must compile; a bad edit must fail here first."""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_every_python_module_compiles() -> None:
    broken: list[str] = []
    for base in ("operonsi", "scripts", "src", "installer"):
        for path in (ROOT / base).rglob("*.py"):
            try:
                compile(path.read_text(encoding="utf-8"), str(path), "exec")
            except SyntaxError as error:
                broken.append(f"{path.relative_to(ROOT)}:{error.lineno}: {error.msg}")
    assert broken == [], broken
