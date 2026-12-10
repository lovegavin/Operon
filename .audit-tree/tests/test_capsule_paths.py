import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from operon.capsule import CapsuleError, plan_digest, validate_relative


FIXTURES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "protocols")


def _cases():
    with open(os.path.join(FIXTURES, "capsule-path-v1.json"), encoding="utf-8") as handle:
        return json.load(handle)["cases"]


@pytest.mark.parametrize("case", _cases(), ids=lambda case: case["id"])
def test_path_grammar_vectors(case):
    if case["valid"]:
        assert validate_relative(case["path"]) == case["path"]
    else:
        with pytest.raises(CapsuleError) as info:
            validate_relative(case["path"])
        assert info.value.code == "capsule_path_rejected"


def _tree(root):
    (root / "params" / "stage-1").mkdir(parents=True)
    (root / "params" / "stage-1" / "params.json").write_text('{"a":1}', encoding="utf-8")
    (root / "graph.json").write_text('{"nodes":[]}', encoding="utf-8")


def test_symlink_is_rejected(tmp_path):
    _tree(tmp_path)
    target = tmp_path / "outside.bin"
    target.write_bytes(b"x")
    os.symlink(target, tmp_path / "params" / "link.bin")
    with pytest.raises(CapsuleError) as info:
        plan_digest(str(tmp_path))
    assert info.value.code == "capsule_path_rejected"


def test_case_insensitive_collision_is_rejected(tmp_path):
    _tree(tmp_path)
    (tmp_path / "params" / "Stage-1").mkdir()
    (tmp_path / "params" / "Stage-1" / "params.json").write_text('{"b":2}', encoding="utf-8")
    with pytest.raises(CapsuleError) as info:
        plan_digest(str(tmp_path))
    assert info.value.code == "capsule_path_rejected"
