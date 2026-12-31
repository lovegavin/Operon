"""A historical plan cannot invoke the catalog or a worker. See docs/protocol/capsule-run.md."""

from types import SimpleNamespace

import pytest

from operonsi.application import Application
from operonsi.capsule.errors import CapsuleError
from operonsi.capsule.service import CapsuleService
from operonsi.contracts import ContractError
from operonsi.documents import CommandError
from operonsi.execution import InvocationRunner


def _forbidden(*args, **kwargs):
    pytest.fail("A historical request reached the catalog or worker")


@pytest.mark.parametrize("action", ["run", "resume"])
@pytest.mark.parametrize("execute", [False, True])
@pytest.mark.parametrize("callback", [None, _forbidden])
def test_application_cannot_execute_an_archived_graph(action, execute, callback, tmp_path, monkeypatch):
    app = SimpleNamespace(compile_plan=_forbidden, run_plan=_forbidden)
    archive = CapsuleService(tmp_path / "archive", application=app)
    for method in ("_require_id", "_report", "_identity", "_run_record", "_append_run_event"):
        monkeypatch.setattr(archive, method, _forbidden)
    with pytest.raises(CapsuleError) as caught:
        if action == "run":
            archive.run("sbx1_" + "a" * 64, execute=execute, runner=callback)
        else:
            archive.resume("sbx1_" + "a" * 64, "old", execute=execute, runner=callback)
    assert caught.value.code == "history_read_only"
    assert not list(archive.root.iterdir())


@pytest.mark.parametrize("arg", ["tree_fp", "tree_root", "target", "need_slot_abi", "need_slot_minor"])
def test_archive_cannot_select_an_executor(tmp_path, arg):
    archive = CapsuleService(tmp_path)
    with pytest.raises(TypeError, match=arg):
        archive.run("old", execute=True, runner=_forbidden, **{arg: "old"})
    assert not list(tmp_path.iterdir())


def test_invocation_cannot_assert_capsule_identity(tmp_path, monkeypatch):
    app = SimpleNamespace(jobs=SimpleNamespace(submit=_forbidden), compile_plan=_forbidden)
    plan = {"plan_id": "plan:" + "a" * 64, "graph": {}, "capsule": {"token": "obsolete"}}
    with pytest.raises(CommandError) as error:
        Application.run_plan(app, plan, root=tmp_path)
    assert error.value.code == "capsule_required" and error.value.status == 410
    for application in (None, app):
        runner = InvocationRunner(tmp_path, application=application)
        monkeypatch.setattr(runner, "_unit", _forbidden)
        with pytest.raises(ContractError) as error:
            runner.execute(plan, run_id="old")
        assert error.value.code == "capsule_required"
    assert not list(tmp_path.iterdir())
