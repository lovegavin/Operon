"""No installed or bundled interpreter manager under docs/protocol/README.md."""

import importlib.util
import json
from pathlib import Path

import pytest

from operonsi import analysis
from operonsi.accounts import Accounts
from operonsi.libraries import installer
from operonsi.libraries.manifest import LibraryError


ROOT = Path(__file__).resolve().parents[1]


def test_no_alternate_interpreter_package_or_reference_build():
    spec = importlib.util.find_spec("operonsi.slots")
    # A previously used checkout may retain an empty bytecode cache directory.
    assert spec is None or spec.origin is None
    for name in ("installer", "manifest", "package"):
        assert not (ROOT / "operonsi" / "slots" / (name + ".py")).exists()
    assert not (ROOT / "scripts/build_reference_slot.py").exists()
    assert not (ROOT / "slots/python/payload/slot_main.py").exists()
    assert not (ROOT / "slots/python/slot-manifest.json").exists()


def test_old_install_directories_are_ignored_and_untouched(tmp_path, monkeypatch):
    data = tmp_path / "data"
    accounts = Accounts(data, tmp_path / "secrets")
    ws = analysis.Workspace(data, accounts.create("analyst")["account"])
    folder = data / "slots" / "python" / "9.0.0"
    folder.mkdir(parents=True)
    (folder / "slot-manifest.json").write_text("not a manifest", encoding="utf-8")
    (folder / "slot_main.py").write_text("raise RuntimeError()", encoding="utf-8")
    snapshot = {p: p.read_bytes() for p in folder.iterdir()}
    result = ws.group("group,value\nA,2\nA,4\n", "group", "value")
    plan = ws.capsules / result["capsule_id"] / "plan.json"
    before = plan.read_bytes()
    monkeypatch.setattr(analysis, "TABLES", tmp_path / "absent")
    again = ws.run(result["capsule_id"])
    assert result["run_id"] != again["run_id"] and result["result"] == again["result"]
    assert before == plan.read_bytes() and "slot" not in json.dumps(json.loads(before))
    assert snapshot == {p: p.read_bytes() for p in folder.iterdir()}


def test_library_version_order_and_ranges_do_not_depend_on_interpreter_selection():
    order = installer._parse_version
    assert order("1.0.0-alpha.9") < order("1.0.0-alpha.10") < order("1.0.0") < order("1.10.0")
    assert order("1.2.3") == order("1.2.3+artifact")
    for text in ("1", "1.*", "1.2", "1.2.*", ">=1.2,<2", ">1.2.2 <=1.2.3", "==1.2.3"):
        predicates = installer._parse_constraint(text)
        assert installer._satisfies(order("1.2.3"), predicates)
        assert not installer._satisfies(order("2.0.0"), predicates)
    for text in ("other", "01.2.3", "1.2.3.*", ">="):
        with pytest.raises(LibraryError) as caught:
            installer._parse_constraint(text)
        assert caught.value.code == "library_version_invalid" and caught.value.field == "constraint"
