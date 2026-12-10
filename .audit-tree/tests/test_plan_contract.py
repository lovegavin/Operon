"""Milestone table contract: six fields, M0..M5, resolvable gates.

`HANDOVER-2026-12-10.md` §4.1 is the milestone contract; this test parses it like a fresh
agent would and fails when a field, the M0 row, or a gate reference cannot be resolved to a
file/case in this tree.
"""

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HANDOVER = ROOT / "docs" / "coverage" / "HANDOVER-2026-12-10.md"
DESKTOP = ROOT / "docs" / "design" / "test-spec-desktop.md"
SANDBOX = ROOT / "docs" / "design" / "test-spec-sandbox.md"

TEST_NODE = re.compile(r"(tests/[\w/]+\.py)(?:::([\w\[\]\-]+))?")
CASE_ID = re.compile(r"TC-DSK-(\d+)|SBX-(\d+)")


def _section() -> str:
    text = HANDOVER.read_text(encoding="utf-8")
    start = text.index("### 4.1 Milestones")
    end = text.index("### 4.2")
    return text[start:end]


def _rows() -> list[list[str]]:
    rows = []
    for line in _section().splitlines():
        line = line.strip()
        if not line.startswith("|"):
            continue
        cells = [cell.strip() for cell in line.strip("|").split("|")]
        if len(cells) == 6 and cells[0].startswith("M") and cells[0] != "Milestone":
            rows.append(cells)
    return rows


def test_table_has_six_columns_and_m0_first():
    header = [line for line in _section().splitlines() if line.strip().startswith("| Milestone")][0]
    assert len([cell for cell in header.strip("|").split("|")]) == 6
    rows = _rows()
    assert rows and rows[0][0].startswith("M0")
    milestones = [row[0].split()[0] for row in rows]
    assert milestones == ["M0", "M1", "M2", "M2.5", "M3", "M4", "M5"], milestones


def test_every_gate_reference_resolves():
    desktop = DESKTOP.read_text(encoding="utf-8")
    sandbox = SANDBOX.read_text(encoding="utf-8")
    problems = []
    for row in _rows():
        gate = row[4]
        refs = TEST_NODE.findall(gate)
        if not refs and not CASE_ID.search(gate) and "PASS" not in gate and "red" not in gate:
            problems.append(f"{row[0]}: gate has no resolvable reference: {gate[:80]}")
        for path, name in refs:
            target = ROOT / path
            if not target.exists():
                problems.append(f"{row[0]}: missing {path}")
            elif name and re.search(rf"def {re.escape(name.split('[')[0])}\(", target.read_text(encoding='utf-8')) is None:
                problems.append(f"{row[0]}: {path}:: {name} has no test function")
        for desktop_id, sandbox_id in CASE_ID.findall(gate):
            source = desktop if desktop_id else sandbox
            case = f"TC-DSK-{desktop_id}" if desktop_id else f"SBX-{sandbox_id}"
            if case not in source:
                problems.append(f"{row[0]}: {case} is not in its spec")
    assert not problems, "\n".join(problems)


def test_design_mentions_every_milestone():
    design = (ROOT / "docs" / "design" / "sandbox-capsule.md").read_text(encoding="utf-8")
    for milestone in ("M0", "M1", "M2", "M2.5", "M3", "M4", "M5"):
        assert milestone in design, milestone

def test_cf_fixtures_cited_by_tests_exist():
    """Every CF-* fixture cited by a capsule/asset test must exist as a directory."""
    fixture_root = ROOT / "tests" / "fixtures" / "protocols"
    cited = set()
    for source in ("tests/test_assets_cf.py", "tests/test_capsule_build.py"):
        text = (ROOT / source).read_text(encoding="utf-8")
        cited.update(re.findall(r"CF-\d+", text))
    problems = [cf for cf in sorted(cited) if not (fixture_root / cf).is_dir()]
    assert not problems, f"tests cite fixtures without directories: {problems}"


def test_protocol_fixtures_have_contract_fields():
    """CF fixtures must carry the protocol:/os: contract and a scenario name.

    The full section 17 contract (outcome string, five subdirectories and the
    optional ``cases`` array) is enforced by ``tests/test_fixture_contract.py``;
    this test keeps the older guard that every fixture declares a scenario and
    a stable ``protocol:<code>`` / ``os:<errno>`` outcome.
    """
    fixtures = (ROOT / "tests" / "fixtures" / "protocols").glob("CF-*/fixture.json")
    for path in fixtures:
        document = json.loads(path.read_text(encoding="utf-8"))
        assert "scenario" in document, path
        assert "protocol" in document or "os" in document, path
        expected = document.get("expected")
        assert isinstance(expected, str), path
        kind, _, code = expected.partition(":")
        assert kind in {"protocol", "os"} and code, path


def test_gate_commands_execute():
    """The M0/M1 gate commands must really run, not just be mentioned."""
    import subprocess
    import sys
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    for args in (["scripts/check_protocol_status.py"], ["scripts/check_version_consistency.py", "--strict"]):
        result = subprocess.run([sys.executable, *args], cwd=root, capture_output=True, text=True)
        assert result.returncode == 0, (args, result.stdout[-600:], result.stderr[-400:])
