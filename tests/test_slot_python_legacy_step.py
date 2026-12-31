"""Only frozen, approved operator functions may enter docs/protocol/capsule-run.md."""

import pytest

from operonsi import analysis
from operonsi.capsules import interpreter


@pytest.mark.parametrize("mutation", ["step", "legacy", "runtime", "alternate"])
def test_legacy_entry_points_never_run_in_the_embedded_interpreter(mutation, tmp_path, monkeypatch):
    key = ("tables", "1.1.0", "table.group")
    meta, source = analysis._catalog()[key]
    if mutation == "step":
        source = "class Step: pass"
    elif mutation == "legacy":
        source = "def run(context, params): return {}"
    elif mutation == "runtime":
        meta = {**meta, "runtime": {"slot": {"name": "python", "protocol": 1}}}
    else:
        meta = {**meta, "entry": "old_step"}
    monkeypatch.setattr(interpreter, "_run", lambda *a, **kw: pytest.fail("unexpected execution"))
    with pytest.raises(ValueError):
        interpreter.check_trusted({key: (meta, source)})
    assert not list(tmp_path.iterdir())
