"""Tests for manifest-driven module commands (``operonsi <module> <command>``).

Every test uses its own temporary root directory, so the suite never touches
the real ``~/.operonsi`` state.
"""

import contextlib
import io
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from operonsi import module_cli, root_cli, root_modules
from operonsi.mailbox import PLAN_TYPES

REPO_ROOT = Path(__file__).resolve().parents[1]
SESSION = {"username": "admin", "role": "admin", "token": "test-token"}


def invoke(root, argv, session=SESSION):
    """Run one module command in-process and capture stdout/stderr."""
    out = io.StringIO()
    err = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = module_cli.dispatch(root, [*argv, "--submit-only"], session=session)
    return code, out.getvalue(), err.getvalue()


def write_manifest(root, module, version, summary="Demo module.", commands=None):
    directory = Path(root) / "modules" / module / version
    directory.mkdir(parents=True, exist_ok=True)
    manifest = {
        "schema": "operonsi.module/1",
        "id": module,
        "version": version,
        "protocol": 1,
        "summary": summary,
        "commands": commands if commands is not None else [],
    }
    (directory / "module.json").write_text(json.dumps(manifest), encoding="utf-8")
    return directory


def plan_file(tmp_path, payload):
    target = tmp_path / "plan.json"
    target.write_text(json.dumps(payload), encoding="utf-8")
    return target


def inbox_files(root, module, version):
    directory = Path(root) / "data" / "mailbox" / module / version / "inbox"
    return sorted(directory.glob("*.json"))


def bootstrap_and_login(root):
    root = Path(root)
    token_file = root / "bootstrap.token"
    out = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
        code = root_cli.main(
            ["--root", str(root), "account", "bootstrap-token", "--token-file", str(token_file)]
        )
    assert code == 0
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
        code = root_cli.main(
            [
                "--root",
                str(root),
                "account",
                "bootstrap",
                "--user",
                "admin",
                "--token-file",
                str(token_file),
            ]
        )
    assert code == 0
    password = None
    for line in out.getvalue().splitlines():
        if line.startswith("One-time password:"):
            password = line.split(":", 1)[1].strip()
    assert password
    previous = sys.stdin
    sys.stdin = io.StringIO(password + "\n")
    try:
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(
            io.StringIO()
        ):
            code = root_cli.main(
                [
                    "--root",
                    str(root),
                    "login",
                    "--user",
                    "admin",
                    "--password-stdin",
                ]
            )
    finally:
        sys.stdin = previous
    assert code == 0


def subprocess_env():
    env = dict(os.environ)
    existing = env.get("PYTHONPATH")
    env["PYTHONPATH"] = str(REPO_ROOT) + (
        (os.pathsep + existing) if existing else ""
    )
    return env


# -- discovery and version selection ---------------------------------------


def test_discover_finds_every_builtin_module(tmp_path):
    catalog = module_cli.discover(tmp_path)
    assert set(catalog) == {entry["name"] for entry in root_modules.MODULES}
    assert set(catalog) == {"library-installer", "library-build", "asset", "graph", "capsule", "run", "env"}
    manifest = catalog["library-installer"]["1"]
    assert manifest["schema"] == "operonsi.module/1"
    assert manifest["protocol"] == 1
    assert [command["name"] for command in manifest["commands"]] == [
        "install", "deploy-assets", "list", "uninstall", "fetch-assets", "verify-assets", "fetch-status", "search",
    ]


def test_runtime_manifest_overrides_and_adds_versions(tmp_path):
    write_manifest(tmp_path, "library-installer", "1", summary="Root override.")
    write_manifest(
        tmp_path,
        "library-installer",
        "2",
        summary="Version two.",
        commands=[
            {
                "name": "install",
                "summary": "Install.",
                "kind": "library-install",
                "file_flag": "--file",
                "file_required": True,
                "args": [],
            }
        ],
    )
    catalog = module_cli.discover(tmp_path)
    assert set(catalog["library-installer"]) == {"1", "2"}
    assert catalog["library-installer"]["1"]["summary"] == "Root override."
    assert module_cli.select_version(catalog["library-installer"]) == "2"
    assert module_cli.select_version(catalog["library-installer"], "1") == "1"
    with pytest.raises(module_cli.ModuleError) as error:
        module_cli.select_version(catalog["library-installer"], "9")
    assert error.value.code == "module_version_not_found"
    assert error.value.exit_code == 3


def test_manifest_validation_rejects_bad_schema(tmp_path):
    directory = write_manifest(tmp_path, "demo", "1")
    document = json.loads((directory / "module.json").read_text(encoding="utf-8"))
    document["schema"] = "operonsi.module/2"
    with pytest.raises(module_cli.ModuleError) as error:
        module_cli.validate_manifest(document, module="demo", version="1")
    assert error.value.code == "manifest_invalid"


def test_manifests_cover_handled_plan_kinds(tmp_path):
    catalog = module_cli.discover(tmp_path)
    advertised = []
    for module, versions in catalog.items():
        for manifest in versions.values():
            for command in manifest["commands"]:
                advertised.append((module, command["kind"]))
    assert advertised
    assert all(kind in PLAN_TYPES for _module, kind in advertised)
    covered = {
        (module, root_modules._KIND_BY_PLAN_TYPE.get(kind))
        for module, kind in advertised
    }
    missing = set(root_modules._HANDLERS) - covered
    assert missing == set()


# -- dispatch --------------------------------------------------------------


def test_dispatch_submits_library_install(tmp_path):
    root = tmp_path / "root"
    payload = {"file": "tables.whl"}
    plan = plan_file(tmp_path, payload)
    code, out, err = invoke(root, ["library-installer", "install", "--file", str(plan)])
    assert code == 0, err
    summary = json.loads(out)
    assert summary["module"] == "library-installer"
    assert summary["version"] == "1"
    assert summary["kind"] == "library-install"
    assert summary["command"] == "install"
    files = inbox_files(root, "library-installer", "1")
    assert len(files) == 1
    envelope = json.loads(files[0].read_text(encoding="utf-8"))
    assert envelope["plan_id"] == summary["plan_id"]
    assert envelope["plan_type"] == "library-install"
    assert envelope["payload"] == payload
    assert envelope["actor"] == {"account": "admin", "role": "admin"}
    assert envelope["origin"]["client"] == "module_cli"
    assert envelope["origin"]["token_sha256"]
    assert Path(summary["mailbox"]).is_file()


def test_dispatch_inline_args_merge_into_plan(tmp_path):
    write_manifest(
        tmp_path,
        "demo",
        "1",
        commands=[
            {
                "name": "mark",
                "summary": "Mark one demo item.",
                "kind": "instruction",
                "file_flag": "--file",
                "file_required": False,
                "args": [
                    {
                        "name": "label",
                        "flag": "--label",
                        "required": True,
                        "type": "string",
                        "help": "label",
                    },
                    {
                        "name": "count",
                        "flag": "--count",
                        "required": False,
                        "type": "integer",
                        "help": "count",
                    },
                ],
            }
        ],
    )
    plan = plan_file(tmp_path, {"label": "from-file", "keep": True})
    code, out, err = invoke(
        tmp_path,
        ["demo", "mark", "--file", str(plan), "--label", "inline", "--count", "3"],
    )
    assert code == 0, err
    files = inbox_files(tmp_path, "demo", "1")
    assert len(files) == 1
    envelope = json.loads(files[0].read_text(encoding="utf-8"))
    assert envelope["payload"] == {"label": "inline", "keep": True, "count": 3}
    code, _out, err = invoke(tmp_path, ["demo", "mark", "--count", "3"])
    assert code == 2
    assert json.loads(err)["error"]["code"] == "usage_error"


def test_dispatch_uses_highest_version_and_override_flag(tmp_path):
    write_manifest(
        tmp_path,
        "library-installer",
        "2",
        summary="Version two.",
        commands=[
            {
                "name": "install",
                "summary": "Install.",
                "kind": "library-install",
                "file_flag": "--file",
                "file_required": True,
                "args": [],
            }
        ],
    )
    plan = plan_file(tmp_path, {"file": "demo.whl"})
    code, out, err = invoke(
        tmp_path, ["library-installer", "install", "--file", str(plan)]
    )
    assert code == 0, err
    assert json.loads(out)["version"] == "2"
    code, out, err = invoke(
        tmp_path,
        ["--module-version", "1", "library-installer", "install", "--file", str(plan)],
    )
    assert code == 0, err
    assert json.loads(out)["version"] == "1"


def test_unknown_module_and_command_exit_three(tmp_path):
    code, out, err = invoke(tmp_path, ["nope", "install"], session=None)
    assert code == 3
    assert out == ""
    assert json.loads(err)["error"]["code"] == "module_not_found"
    code, _out, err = invoke(tmp_path, ["library-installer", "explode"], session=None)
    assert code == 3
    assert json.loads(err)["error"]["code"] == "tool_not_found"


def test_missing_plan_exits_four_and_missing_session_exits_five(tmp_path):
    code, _out, err = invoke(tmp_path, ["library-installer", "install"])
    assert code == 4
    assert json.loads(err)["error"]["code"] == "invalid_plan"
    plan = plan_file(tmp_path, {})
    code, _out, err = invoke(
        tmp_path, ["library-installer", "install", "--file", str(plan)], session=None
    )
    assert code == 5
    assert json.loads(err)["error"]["code"] == "not_logged_in"


def test_bad_or_missing_plan_file_exits_four(tmp_path):
    bad = tmp_path / "bad.json"
    bad.write_text("[1, 2]", encoding="utf-8")
    code, _out, err = invoke(
        tmp_path, ["library-installer", "install", "--file", str(bad)]
    )
    assert code == 4
    assert json.loads(err)["error"]["code"] == "invalid_plan"
    missing = tmp_path / "missing.json"
    code, _out, _err = invoke(
        tmp_path, ["library-installer", "install", "--file", str(missing)]
    )
    assert code == 4


# -- help ------------------------------------------------------------------


def test_help_manifest_lists_modules_and_runtime_commands(tmp_path):
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        assert module_cli.help_manifest(tmp_path) == 0
    text = out.getvalue()
    assert "OperonSI modules:" in text
    assert "library-installer" in text
    assert "library-build" in text
    assert "slot-installer" not in text and "slot-build" not in text
    write_manifest(
        tmp_path,
        "demo",
        "1",
        summary="Runtime module.",
        commands=[
            {
                "name": "warp",
                "summary": "Warp one item.",
                "kind": "instruction",
                "file_flag": "--plan",
                "file_required": True,
                "args": [
                    {
                        "name": "speed",
                        "flag": "--speed",
                        "required": False,
                        "type": "integer",
                        "help": "warp factor",
                    }
                ],
            }
        ],
    )
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        assert module_cli.help_manifest(tmp_path, "demo") == 0
    text = out.getvalue()
    assert "module demo 1" in text
    assert "warp" in text
    assert "--plan PLAN.json" in text
    assert "--speed" in text
    assert "kind: instruction" in text
    code, text, _err = invoke(tmp_path, ["demo", "help"])
    assert code == 0
    assert "warp" in text


def test_root_module_help_reads_manifests(tmp_path):
    out = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
        code = root_cli.main(["--root", str(tmp_path), "module", "help"])
    assert code == 0
    assert "library-installer" in out.getvalue()
    out = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
        code = root_cli.main(
            ["--root", str(tmp_path), "module", "help", "library-installer"]
        )
    assert code == 0
    text = out.getvalue()
    assert "install" in text
    assert "--file PLAN.json" in text
    assert "library-install" in text
    write_manifest(
        tmp_path,
        "demo",
        "1",
        summary="Runtime module.",
        commands=[
            {
                "name": "warp",
                "summary": "Warp one item.",
                "kind": "instruction",
                "file_flag": "--plan",
                "file_required": True,
                "args": [],
            }
        ],
    )
    out = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
        code = root_cli.main(["--root", str(tmp_path), "module", "help", "demo"])
    assert code == 0
    assert "warp" in out.getvalue()


def test_root_help_has_no_retired_commands(tmp_path):
    out = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
        code = root_cli.main(["--root", str(tmp_path), "help"])
    assert code == 0
    text = out.getvalue()
    for shell in (
        "mailbox put",
        "module list",
        "receipt ls",
        "library-installer install",
        "library-build build",
    ):
        assert shell in text
    assert "slot-installer" not in text and "slot-build" not in text


# -- entry routing ---------------------------------------------------------


@pytest.mark.parametrize("module,code,error", [
    ("library-installer", 3, "ticket_required"),
    ("slot-installer", root_cli.EXIT_TARGET, "unknown_command"),
])
def test_entry_rejects_retired_and_keeps_library_ticket(module, code, error, tmp_path):
    root = tmp_path / "root"
    bootstrap_and_login(root)
    plan = plan_file(
        tmp_path, {"install_uuid": "subprocess", "payload": "tree.tar.gz"}
    )
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "operonsi",
            "--root",
            str(root),
            module,
            "install",
            "--file",
            str(plan),
        ],
        cwd=str(REPO_ROOT),
        env=subprocess_env(),
        capture_output=True,
        encoding="utf-8",
        errors="replace",
    )
    assert result.returncode == code, result.stderr
    assert error in result.stderr
    assert not inbox_files(root, module, "1")


def test_entry_keeps_legacy_for_unknown_command(tmp_path):
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "operonsi",
            "--root",
            str(tmp_path),
            "definitely-not-a-module",
            "run",
        ],
        cwd=str(REPO_ROOT),
        env=subprocess_env(),
        capture_output=True,
        encoding="utf-8",
        errors="replace",
    )
    assert result.returncode != 0
    assert "module_not_found" not in result.stderr
