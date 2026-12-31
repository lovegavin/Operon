"""FIX-079: a conflicting pip check must not abort the Linux server install."""

from __future__ import annotations

import re
from pathlib import Path

SOURCE = Path(__file__).resolve().parent.parent / 'operonsi' / 'remote' / 'install_linux.py'


def _source() -> str:
    return SOURCE.read_text(encoding='utf-8')


def test_pip_check_is_captured_not_fatal() -> None:
    text = _source()
    assert "subprocess.run([sys.executable, '-I', '-m', 'pip', 'check'], capture_output=True" in text
    assert "check=True)" not in re.search(r"pip', 'check'\](.*)", text).group(1)
    assert 'OPERONSI_STRICT_PIP_CHECK' in text


def test_warning_is_emitted_with_conflict_detail() -> None:
    text = _source()
    assert "WARNING: env dependency check reported conflicts" in text
    assert "raise SystemExit('pip check failed:" in text


def test_skip_flag_restores_strict_behaviour() -> None:
    text = _source()
    assert "if os.environ.get('OPERONSI_STRICT_PIP_CHECK') == '1':" in text
