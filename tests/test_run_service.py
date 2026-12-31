"""Read-only access to root history after retirement of the old runner (docs/protocol/README.md)."""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from operonsi import history_files, run_service as history


RUN = "run1_" + "a" * 32
OTHER = "run1_" + "b" * 32
ALICE = {"account": "alice", "role": "agent", "root_id": "root-A"}
ADMIN = {"account": "ada", "role": "admin", "root_id": "root-A"}
EVENT = {"schema": "journal/1", "event": "start", "step": -1, "state": "running", "detail": {}}


def _record(data, run=RUN, **fields):
    path = history.run_dir(data, run) / "run.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    value = {"schema": "run/1", "run_id": run, "status": "succeeded", "actor": "alice", **fields}
    path.write_text(json.dumps(value), encoding="utf-8")
    return path


def _journal(data, *events):
    path = data / "journal" / (RUN + ".jsonl")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(row) + "\n" for row in events), encoding="utf-8")
    return path


def _missing(method, *args, **kwargs):
    with pytest.raises(history.RunError) as exc:
        method(*args, **kwargs)
    assert exc.value.to_dict() == {"code": "run_not_found", "message": "No such run history"}


def _snapshot(data):
    return {p.relative_to(data): (p.stat().st_mtime_ns, p.read_bytes() if p.is_file() else None)
            for p in data.rglob("*")}


@pytest.mark.parametrize("state,last", [("succeeded", "finish"), ("failed", "fail"), ("cancelled", "cancel"),
                                        ("running", "start")])
def test_preserved_history_never_runs_or_rewrites(tmp_path, state, last):
    for retired in ("start", "resume", "cancel", "_execute", "_invoke", "resolve_slot", "_preflight",
                    "_load_plan", "_write_json", "mint_delegated_receipt"):
        assert not hasattr(history, retired)
    error = {"code": "step_failed", "message": "分析失败"} if state == "failed" else None
    path = _record(tmp_path, status=state, steps=[{"id": "sum", "status": state}], error=error)
    # Windows path and descriptor stat calls can give different meanings to
    # ctime. Make the last write distinct from creation even on a fast disk.
    os.utime(path, (1700000000, 1700000000))
    expected = json.loads(path.read_bytes())
    events = [EVENT, dict(EVENT, event=last, state=state, step=0, detail=error or {"name": "李\u2028王"})]
    _journal(tmp_path, *events)
    (path.parent / "cancel").write_bytes(b"1")
    before = _snapshot(tmp_path)
    assert history.status(tmp_path, RUN) == expected
    assert history.read_history(tmp_path, RUN, **ALICE) == expected
    assert history.journal_events(tmp_path, RUN) == events
    assert history.list_runs(tmp_path, **ALICE) == [expected]
    assert _snapshot(tmp_path) == before


def test_private_runtime_fields_are_not_history(tmp_path):
    _record(tmp_path, capsule_document={"source": "private"}, _resolved=[{"path": "private"}],
            remote_session="private")
    _journal(tmp_path, dict(EVENT, extra="private"))
    assert history.journal_events(tmp_path, RUN) == [EVENT]
    for result in (history.read_history(tmp_path, RUN, **ALICE), history.list_runs(tmp_path, **ADMIN)):
        assert "private" not in json.dumps(result)


@pytest.mark.parametrize("identity", [
    {"account": "alice", "role": "unknown"}, {"account": "alice", "role": ""},
    {"account": None, "role": "owner"}, {"account": "unknown", "role": "admin"},
    {"account": " ", "role": "agent"}, {"account": "bob", "role": "agent"},
    {"account": ["alice"]}, {"role": ["owner"]},
])
def test_unknown_identity_and_unrelated_users_learn_nothing(tmp_path, identity):
    _record(tmp_path, error={"message": "private"})
    viewer = {**ALICE, **identity}
    _missing(history.read_history, tmp_path, RUN, **viewer)
    assert history.list_runs(tmp_path, **viewer) == []
    assert history.list_runs(tmp_path) == []


@pytest.mark.parametrize("owner", [
    {"actor": "unknown"}, {"actor": None}, {"owner": "bob"}, {"owner": {}},
    {"requester": {"account": "alice", "root_id": "root-B"}},
    {"owner": {"username": "alice", "root_id": "root-B"}},
    {"owner": {"account": "alice", "username": "bob", "root_id": "root-A"}},
    {"initiator": {"account": "bob", "root_id": "root-A"}},
    {"owner": {"account": "alice"}}, {"owner_root_id": "root-B"}, {"requester_root_id": "root-B"},
    {"actor": {"account": "alice", "root_id": "root-B"}},
    {"delegation_id": "incomplete"}, {"executor": {"account": "alice", "root_id": "root-A"}},
    {"delegation": {"source_owner": "alice", "source_root_id": "root-B"}},
    {"delegation": {"delegated_from": {"account": "alice", "root_id": "root-B"}}},
    {"requester": {"account": "alice", "root_id": ""}}, {"initiator_root_id": "root-B"},
])
def test_agent_cannot_fall_back_to_local_actor_on_incomplete_or_foreign_ownership(tmp_path, owner):
    path = _record(tmp_path, **owner)
    _missing(history.read_history, tmp_path, RUN, **ALICE)
    assert history.list_runs(tmp_path, **ALICE) == []
    for role in ("owner", "admin"):
        assert history.read_history(tmp_path, RUN, **{**ADMIN, "role": role}) == json.loads(path.read_bytes())


def test_qualified_requester_and_executor_are_distinct(tmp_path):
    source = {"account": "alice", "root_id": "root-A"}
    worker = {"account": "worker", "root_id": "root-B"}
    path = _record(tmp_path, delegation_id="deleg-1", owner="alice", requester=source,
                   initiator=source, executor=worker, delegation={
                       "source_owner": "alice", "source_root_id": "root-A", "initiator": source,
                       "delegated_from": source, "executor": worker})
    expected = json.loads(path.read_bytes())
    assert history.read_history(tmp_path, RUN, **ALICE) == expected
    for root in ("root-B", "", None):
        _missing(history.read_history, tmp_path, RUN, account="alice", role="agent", root_id=root)
    _missing(history.read_history, tmp_path, RUN, **worker, role="agent")


@pytest.mark.parametrize("bad", ["../private", RUN + "/../" + OTHER, RUN + "\n", RUN.upper(), "CON",
                                 "run_" + "a" * 32, None, True, [], {}])
def test_invalid_or_missing_ids_do_not_disclose_inputs_or_create_history(tmp_path, bad):
    for method in (history.status, history.journal_events, history.run_dir):
        _missing(method, tmp_path, bad)
    _missing(history.read_history, tmp_path, bad, **ADMIN)
    _missing(history.read_history, tmp_path, RUN, **ALICE)
    _missing(history.journal_events, tmp_path, RUN)
    assert history.list_runs(tmp_path, **ADMIN) == []
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("raw", [
    b"not JSON", b"\xff", b"[]", b"{}", b"null", pytest.param(b"[" * 1200 + b"]" * 1200, id="deep-nesting"),
    b'{"run_id":"RUN","status":"failed","actor":"bob","actor":"alice"}',
    b'{"run_id":"RUN","status":"failed","error":1e999}',
    b'{"run_id":"RUN","status":"running","schema":"other"}',
    b'{"run_id":"RUN","status":"failed","console":"../private"}',
    b'{"run_id":"RUN","status":"unknown"}', b'{"run_id":"RUN","status":"failed","steps":[0]}',
    b'{"run_id":"OTHER","status":"failed","actor":"alice"}',
])
def test_corrupt_records_are_skipped_without_hiding_valid_neighbors(tmp_path, raw):
    _record(tmp_path).write_bytes(raw.replace(b"RUN", RUN.encode()).replace(b"OTHER", OTHER.encode()))
    valid = _record(tmp_path, OTHER)
    _missing(history.read_history, tmp_path, RUN, **ADMIN)
    assert history.list_runs(tmp_path, **ALICE) == [json.loads(valid.read_bytes())]
    assert history.list_runs(tmp_path, **ADMIN) == [json.loads(valid.read_bytes())]


@pytest.mark.parametrize("invalid", [
    {}, [], None, dict(EVENT, run_id=OTHER), dict(EVENT, schema="wrong"), dict(EVENT, step=False),
    dict(EVENT, event=""), dict(EVENT, event=[]), dict(EVENT, state=[]), dict(EVENT, detail="private"),
    dict(EVENT, state="succeeded"),
])
def test_journal_never_returns_valid_prefix_of_damaged_file(tmp_path, invalid):
    _record(tmp_path)
    path = _journal(tmp_path, EVENT, invalid)
    _missing(history.journal_events, tmp_path, RUN)
    for raw in (b"", b"\xff", b"{", json.dumps(EVENT).encode() + b"\n{"):
        path.write_bytes(raw)
        _missing(history.journal_events, tmp_path, RUN)


@pytest.mark.parametrize("link", ["data", "runs", "directory", "record", "journal", "event"])
def test_links_are_never_followed(tmp_path, link):
    data = tmp_path / "data"
    record = _record(data)
    event = _journal(data, EVENT)
    path = {"data": data, "runs": data / "runs", "directory": record.parent, "record": record,
            "journal": event.parent, "event": event}[link]
    target = tmp_path / "outside"
    path.rename(target)
    if os.name == "nt":
        if target.is_dir():
            subprocess.run(["cmd.exe", "/d", "/c", "mklink", "/J", str(path), str(target)], check=True,
                           capture_output=True)
        else:
            path.hardlink_to(target)
    else:
        path.symlink_to(target, target_is_directory=target.is_dir())
    if link in ("journal", "event", "data"):
        _missing(history.journal_events, data, RUN)
    if link not in ("journal", "event"):
        _missing(history.read_history, data, RUN, **ADMIN)
        assert history.list_runs(data, **ALICE) == []


@pytest.mark.parametrize("where", ["record", "journal"])
def test_multiple_names_for_the_same_file_are_not_allowed(tmp_path, where):
    path = _record(tmp_path) if where == "record" else _journal(tmp_path, EVENT)
    (tmp_path / "outside").hardlink_to(path)
    _missing(history.status if where == "record" else history.journal_events, tmp_path, RUN)


def test_oversized_or_inconsistent_files_are_never_partly_reported(tmp_path):
    path = _record(tmp_path)
    journal = _journal(tmp_path, EVENT)
    for file in (path, journal):
        with file.open("ab") as stream:
            stream.truncate(history_files.MAX_BYTES + 1)
    _missing(history.read_history, tmp_path, RUN, **ADMIN)
    _missing(history.journal_events, tmp_path, RUN)


def test_record_replaced_before_open_does_not_cross_accounts(tmp_path, monkeypatch):
    path = _record(tmp_path)
    replacement = tmp_path / "incoming"
    replacement.write_text(path.read_text(encoding="utf-8").replace("alice", "other"), encoding="utf-8")
    original = history_files._open
    attempts = []

    def replace(file, parent, *, folder):
        if not folder:
            attempts.append(file)
            try:
                replacement.replace(path)
            except PermissionError:
                # A pinned Windows directory can prevent the replacement itself.
                assert os.name == "nt"
                raise
        return original(file, parent, folder=folder)

    monkeypatch.setattr(history_files, "_open", replace)
    _missing(history.read_history, tmp_path, RUN, **ADMIN)
    assert attempts == [path]
    if replacement.exists():
        assert os.name == "nt" and json.loads(path.read_bytes())["actor"] == "alice"
    else:
        assert json.loads(path.read_bytes())["actor"] == "other"


def test_cli_history_survives_account_switches_restart_and_repair(tmp_path):
    from operonsi.accounts import Accounts
    from operonsi.root_state import root_fingerprint

    data = tmp_path / "data"
    accounts = Accounts(data, tmp_path / "secrets")
    for name, role in (("alice", "agent"), ("bob", "agent"), ("owner", "owner")):
        accounts.create(name, role, password=name + "-test-password")
    (data / "root_id").write_text("history-reader", encoding="utf-8")
    requester = {"account": "alice", "root_id": root_fingerprint(tmp_path)}
    path = _record(data, initiator=requester, owner="alice", steps=[{"id": "secret-step", "status": "succeeded"}])
    events = [EVENT, dict(EVENT, event="finish", state="succeeded", detail={"name": "secret-log"})]
    journal = _journal(data, *events)
    original = path.read_bytes()
    encoded_events = journal.read_bytes()
    env = {k: v for k, v in os.environ.items() if not k.startswith("OPERONSI_")}
    base = [sys.executable, "-B", "-m", "operonsi.entry", "--root", str(tmp_path), "--json"]

    def cli(*args, stdin="", fail=False):
        reply = subprocess.run([*base, *args], input=stdin, capture_output=True, encoding="utf-8",
                               env=env, cwd=Path(__file__).resolve().parents[1], timeout=15)
        if fail:
            assert reply.returncode != 0
            assert "secret-" not in reply.stdout + reply.stderr
            error = json.loads(reply.stderr)["error"]
            assert error["code"] == "run_not_found"
            return error
        assert reply.returncode == 0, reply.stderr
        return json.loads(reply.stdout)

    def login(name):
        assert cli("login", "--user", name, "--password-stdin", stdin=name + "-test-password\n")["logged_in"]

    def check():
        assert cli("run", "status", "--run", RUN)["receipt"]["detail"]["run"] == json.loads(original)
        assert cli("run", "journal", "--run=" + RUN)["receipt"]["detail"]["events"] == events

    login("alice")
    check()
    cli("logout")
    login("bob")
    for kind in ("status", "journal"):
        assert cli("run", kind, "--run", RUN, fail=True) == cli("run", kind, "--run", OTHER, fail=True)
    cli("logout")
    login("owner")
    check()
    cli("logout")
    login("alice")
    (data / "root_id").write_text("different-root", encoding="utf-8")
    for kind in ("status", "journal"):
        cli("run", kind, "--run", RUN, fail=True)
    (data / "root_id").write_text("history-reader", encoding="utf-8")
    path.write_bytes(b"{")
    cli("run", "journal", "--run", RUN, fail=True)
    assert journal.read_bytes() == encoded_events
    path.write_bytes(original)
    journal.write_bytes(encoded_events + b"{")
    cli("run", "journal", "--run", RUN, fail=True)
    assert path.read_bytes() == original
    journal.write_bytes(encoded_events)
    check()
    assert path.read_bytes() == original and journal.read_bytes() == encoded_events
