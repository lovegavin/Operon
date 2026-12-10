"""Contract for the CF conformance fixture tree (design sandbox-capsule.md §17).

P1-8: every fixture declares its expected outcome as a plain
``protocol:<code>`` or ``os:<errno>`` string, and each CF directory carries the
five §17 subdirectories (``capsules/``, ``keys/``, ``archives/``,
``environments/``, ``hosts/``).  This test is the enforcement point; the
per-guard drivers in ``test_assets_cf.py`` parse the same strings.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

PROTOCOLS = Path(__file__).resolve().parent / "fixtures" / "protocols"
SUBDIRECTORIES = ("capsules", "keys", "archives", "environments", "hosts")
OUTCOME = re.compile(r"^(?:protocol:[a-z][a-z0-9_]+|os:[A-Z][A-Z0-9_]+)$")
KNOWN_GUARDS = {
    "CF-1",
    "CF-2",
    "CF-4",
    "CF-5",
    "CF-8",
    "CF-9",
    "CF-10",
    "CF-11",
    "CF-12",
    "CF-13",
    "CF-18",
    "CF-19",
    "CF-21",
    "CF-22",
}
FIXTURES = sorted(PROTOCOLS.glob("CF-*/fixture.json"))


def _guard(path):
    return path.parent.name


def _load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def _assert_outcome(value, where):
    assert isinstance(value, str), f"{where}: expected must be a plain string, got {type(value)}"
    assert OUTCOME.match(value), f"{where}: {value!r} is not protocol:<code> or os:<errno>"
    return value


def test_the_known_guard_directories_all_have_fixtures():
    assert {_guard(path) for path in FIXTURES} == KNOWN_GUARDS
    for path in FIXTURES:
        assert path.is_file()


@pytest.mark.parametrize("path", FIXTURES, ids=_guard)
def test_fixture_declares_a_protocol_or_os_outcome(path):
    fixture = _load(path)
    assert fixture["id"] == _guard(path) == fixture["guard"]
    assert isinstance(fixture["scenario"], str) and fixture["scenario"].strip()
    assert fixture["assert_no_partial"] is True
    outcome = _assert_outcome(fixture["expected"], _guard(path))
    if outcome.startswith("protocol:"):
        # ``protocol`` names the protocol document (for example
        # ASSET-MANIFEST-v1); the error code lives in ``expected`` alone.
        assert isinstance(fixture.get("protocol"), str) and fixture["protocol"]
    else:
        assert fixture.get("os") == outcome.split(":", 1)[1]


@pytest.mark.parametrize("path", FIXTURES, ids=_guard)
def test_fixture_has_the_section_17_subdirectories(path):
    directory = path.parent
    for name in SUBDIRECTORIES:
        subdir = directory / name
        assert subdir.is_dir(), f"{_guard(path)}: missing {name}/"
        assert any(subdir.iterdir()), f"{_guard(path)}: {name}/ is empty"


@pytest.mark.parametrize("path", FIXTURES, ids=_guard)
def test_optional_cases_follow_the_same_contract(path):
    fixture = _load(path)
    cases = fixture.get("cases")
    if cases is None:
        return
    assert isinstance(cases, list) and cases
    ids = [case.get("id") for case in cases]
    assert all(isinstance(case_id, str) and case_id for case_id in ids)
    assert len(set(ids)) == len(ids)
    outcomes = set()
    for case in cases:
        where = f"{_guard(path)}/{case.get('id')}"
        assert isinstance(case.get("scenario"), str) and case["scenario"].strip()
        outcome = _assert_outcome(case.get("expected"), where)
        outcomes.add(outcome)
        if outcome.startswith("protocol:"):
            assert isinstance(case.get("protocol"), str) and case["protocol"]
    assert fixture["expected"] in outcomes