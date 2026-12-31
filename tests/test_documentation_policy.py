"""The protocol directory is the sole specification; no prose docs may return."""
import hashlib
import subprocess
import sys
from pathlib import Path

import pytest

from scripts import check_docs
from scripts.check_docs import form_info_projection

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "check_docs.py"


def test_protocol_only_documentation_policy():
    result = subprocess.run([sys.executable, str(SCRIPT), "--strict"], cwd=ROOT, text=True, capture_output=True)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "sole product specification" in result.stdout


def test_signed_set_contains_eleven_protocols_and_their_index():
    names = {p.name for p in (ROOT / "docs/protocol").iterdir() if p.is_file()}
    assert names == {"README.md", "operator.md", "form-info.md", "operator-library.md", "graph.md",
                     "capsule.md", "asset-library.md", "asset-plan.md", "capsule-run.md",
                     "identity.md", "remote-connection.md", "security.md"}
    for name in names:
        assert (ROOT / "docs/protocol" / name).read_text(encoding="utf-8").startswith("# OperonSI ")
    assert hashlib.sha256((ROOT / "docs/protocol/README.md").read_bytes()).hexdigest() == "0693e9ddbb21b92244d2f0ecb9bd0fd737d80c338a6a78624660ef77fcda03cb"


def test_agent_policy_forbids_recreating_deleted_documents():
    text = (ROOT / "AGENTS.md").read_text(encoding="utf-8")
    assert "Do not add any other" in text
    assert "Do not edit, rewrite, reformat, translate or add" in text
    assert "Old commits" in text and "no authority" in text


def test_keyword_reference_and_conflicting_definitions():
    path = ROOT / "docs/protocol/form-info.md"
    source = path.read_text(encoding="utf-8")
    for name in ("README.md", "operator.md"):
        assert "(form-info.md)" in (path.parent / name).read_text(encoding="utf-8")
    assert form_info_projection(source) == (ROOT / "operonsi/_form_info.py").read_bytes()
    with pytest.raises(ValueError, match="duplicate.*spot"):
        form_info_projection(source + "| `spot` | - | Another meaning | 同名冲突 |\n")
    with pytest.raises(ValueError, match="Invalid Form info row"):
        form_info_projection(source + "| `new_key` | sample | | |\n")


TABLE = "| Key | Axis | Meaning and use | 含义与用法 |\n| --- | --- | --- | --- |\n"
CURRENT = "| `example` | sample | Example label | 示例标签 |\n"
RETIRED = CURRENT.replace("`example`", "~~`example`~~")
OTHER = "| `other` | - | Other property | 其他属性 |\n"


def test_retired_keys_are_available_only_as_history():
    namespace = {}
    exec(form_info_projection(TABLE + CURRENT), namespace)
    assert "retired" not in namespace
    original = namespace["catalog"]()
    assert original == {"example": {"axis": "sample", "en": "Example label", "zh": "示例标签"}}
    exec(form_info_projection(TABLE + RETIRED + OTHER, base_text=TABLE + CURRENT), namespace)
    assert namespace["catalog"]() == {"other": {"axis": None, "en": "Other property", "zh": "其他属性"}}
    assert namespace["retired"]() == original
    namespace["retired"]()["example"]["axis"] = None
    assert namespace["retired"]() == original


@pytest.mark.parametrize("rows", [
    CURRENT + RETIRED, RETIRED + CURRENT, RETIRED + RETIRED,
    RETIRED.replace("~~`", "`"), RETIRED.replace("`~~", "`"),
])
def test_retirement_marker_cannot_hide_duplicate_or_invalid_keys(rows):
    with pytest.raises(ValueError, match="Invalid or duplicate.*example"):
        form_info_projection(TABLE + rows)


def test_current_wording_can_change_while_retired_rows_stay_fixed():
    current = OTHER.replace("Other property", "Another property").replace("其他属性", "另一属性")
    revised = TABLE + current + RETIRED
    assert form_info_projection(revised, base_text=TABLE + RETIRED + OTHER) == form_info_projection(revised)


@pytest.mark.parametrize(("previous", "new", "error"), [
    (CURRENT, OTHER, "Deleted Form info key example"),
    (RETIRED, OTHER, "Deleted Form info key example"),
    (RETIRED, CURRENT, "Reactivated retired Form info key example"),
    (CURRENT, CURRENT.replace("sample", "-"), "Changed Form info axis for example"),
    (CURRENT, RETIRED.replace("sample", "feature"), "Changed Form info axis for example"),
    (RETIRED, RETIRED.replace("sample", "-"), "Changed Form info axis for example"),
    (CURRENT, RETIRED.replace("Example", "New"), "Changed retired Form info definition for example"),
    (RETIRED, RETIRED.replace("示例", "新"), "Changed retired Form info definition for example"),
])
def test_registered_keys_keep_their_identity(previous, new, error):
    with pytest.raises(ValueError, match=error):
        form_info_projection(TABLE + new, base_text=TABLE + previous)


def test_strict_compares_with_the_requested_base_and_allows_first_table(monkeypatch, capsys):
    commit = "a" * 40
    path = "docs/protocol/form-info.md"
    monkeypatch.setattr(sys, "argv", [str(SCRIPT), "--strict", "--base", commit])
    files = {}

    def git(cmd, *, cwd, stderr):
        assert cwd == ROOT
        if cmd == ["git", "rev-parse", "--verify", commit + "^{commit}"]:
            return (commit + "\n").encode()
        if cmd == ["git", "ls-tree", "--name-only", commit, "--", path]:
            return (path + "\n").encode() if path in files else b""
        assert cmd == ["git", "cat-file", "blob", f"{commit}:{path}"]
        return files[path]

    monkeypatch.setattr(subprocess, "check_output", git)
    assert check_docs.main() == 0
    files[path] = (TABLE + RETIRED).encode()
    assert check_docs.main() == 1
    assert "Deleted Form info key example" in capsys.readouterr().err


def test_unavailable_commit_cannot_be_treated_as_a_missing_table(monkeypatch):
    def unavailable(cmd, **kwargs):
        raise subprocess.CalledProcessError(128, cmd)

    monkeypatch.setattr(subprocess, "check_output", unavailable)
    with pytest.raises(ValueError, match="Cannot read Form info baseline"):
        check_docs._base_form_info("b" * 40)
    with pytest.raises(ValueError, match="full Git commit"):
        check_docs._base_form_info("HEAD")
    monkeypatch.setattr(sys, "argv", [str(SCRIPT), "--base", "b" * 40])
    with pytest.raises(SystemExit) as error:
        check_docs.main()
    assert error.value.code == 2
