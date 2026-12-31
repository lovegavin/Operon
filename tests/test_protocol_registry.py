"""docs/protocol/README.md is fixed. Application packages have no registry to select."""

import importlib.util
from pathlib import Path
import subprocess
import sys

from operonsi import command_catalog, version
from scripts import check_protocol_status


ROOT = Path(__file__).resolve().parents[1]


def test_no_runtime_registry_or_separate_freeze_command():
    assert importlib.util.find_spec("operonsi.protocols") is None
    assert not (ROOT / "scripts/protocol_registry.py").exists()
    assert set(version.identity()) == {"product", "version", "build", "data_schema"}


def test_no_version_negotiation_controls_in_command_catalog():
    forbidden = {"protocol", "protocols", "protocol_version", "slot", "slot_version",
                 "slot_abi", "interpreter", "interpreter_version"}
    for command in command_catalog.load_catalog().commands:
        assert not forbidden.intersection(arg.name for arg in command.args), command.id
        assert command.id.split(".")[0] not in {"protocol", "interpreter", "slot"}


def test_read_only_checker_is_independent_of_the_invoking_directory(tmp_path):
    assert len(check_protocol_status.PROTOCOL_FILES) == 11
    result = subprocess.run([sys.executable, "-B", str(ROOT / "scripts/check_protocol_status.py")],
                            cwd=tmp_path, capture_output=True, text=True, timeout=15)
    assert result.returncode == 0 and "11 fixed protocols" in result.stdout
    assert list(tmp_path.iterdir()) == []
