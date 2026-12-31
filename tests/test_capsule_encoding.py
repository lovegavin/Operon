import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from operonsi.capsule import CapsuleError, check_plan_encoding


def test_crlf_text_is_rejected(tmp_path):
    (tmp_path / "graph.json").write_bytes(b'{\r\n"a": 1}')
    with pytest.raises(CapsuleError) as info:
        check_plan_encoding(str(tmp_path))
    assert info.value.code == "capsule_content_violation"


def test_bom_is_rejected(tmp_path):
    (tmp_path / "graph.json").write_bytes(b'\xef\xbb\xbf{}')
    with pytest.raises(CapsuleError):
        check_plan_encoding(str(tmp_path))


def test_binary_input_is_allowed(tmp_path):
    (tmp_path / "inputs" / "node-1").mkdir(parents=True)
    (tmp_path / "inputs" / "node-1" / "payload.bin").write_bytes(b"\x00\x01\x02")
    check_plan_encoding(str(tmp_path))


def test_binary_outside_inputs_is_rejected(tmp_path):
    (tmp_path / "operators" / "demo").mkdir(parents=True)
    (tmp_path / "operators" / "demo" / "blob.bin").write_bytes(b"\x00")
    with pytest.raises(CapsuleError):
        check_plan_encoding(str(tmp_path))
