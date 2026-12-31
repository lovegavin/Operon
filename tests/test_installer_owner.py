"""Exercise first-account wording in the platform installers and packaged launchers."""

import io
import json
import os
import subprocess
import sys
import tarfile
import zipfile
from pathlib import Path

import pytest

from scripts import build_platform_packages, install_server
from test_installer import archives


def _env(tmp_path):
    env = {k: v for k, v in os.environ.items() if not k.startswith(("OPERONSI_", "PYTHONHOME", "PYTHONPATH"))}
    env.update(TMP=str(tmp_path), TEMP=str(tmp_path), TMPDIR=str(tmp_path), PYTHONUTF8="1")
    env["PATH"] = str(Path(sys.executable).parent) + os.pathsep + env.get("PATH", "")
    return env


def _check_owner(root, username):
    records = json.loads((root / "data/accounts/accounts.json").read_bytes())["accounts"]
    assert {name: row["role"] for name, row in records.items()} == {username: "owner"}
    assert not (root / "data/root/bootstrap-token").exists()


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="Linux terminal installer")
def test_terminal_install_creates_owner_without_a_second_administrator(archives, tmp_path):
    import select

    package = build_platform_packages.build_linux(archives[0], tmp_path, 1)
    with tarfile.open(package) as bundle:
        bundle.extractall(tmp_path, filter="data")
    command = tmp_path / "operonsi-1/install.sh"
    root = tmp_path / "新建 安装"
    master, slave = os.openpty()
    try:
        # Keep stdin a terminal for install.sh and getpass, with no inherited controlling terminal.
        with subprocess.Popen([command, root], cwd=tmp_path, env=_env(tmp_path), start_new_session=True,
                              stdin=slave, stdout=subprocess.PIPE, stderr=subprocess.STDOUT) as child:
            output = bytearray()
            password = os.urandom(16).hex().encode()
            try:
                for answer in (b"", password, password):
                    start = len(output)
                    while not output[start:].endswith(b": "):
                        assert select.select([child.stdout], [], [], 20)[0], "missing setup prompt"
                        part = os.read(child.stdout.fileno(), 4096)
                        assert part, "installer stopped before owner confirmation"
                        output.extend(part)
                    os.write(master, answer + b"\n")
                output.extend(child.communicate(timeout=40)[0])
            finally:
                if child.poll() is None:
                    child.kill()
            assert child.returncode == 0
    finally:
        os.close(master)
        os.close(slave)
    _check_owner(root, "admin")
    exposed = password in output
    assert not exposed
    text = output.decode()
    assert "Owner username [admin]" in text
    assert "Owner password" in text and "Confirm owner password" in text
    assert "owner account: admin" in text
    assert "delegate" in text and "administrator" in text


@pytest.mark.parametrize("platform", ["windows", "linux"])
def test_archive_explains_bootstrap_for_noninteractive_install(archives, tmp_path, platform):
    if platform == "windows":
        package = build_platform_packages.build_windows(archives[0], tmp_path, 1)
        with zipfile.ZipFile(package) as bundle:
            text = bundle.read("README-WINDOWS.txt").decode()
        assert r'"<INSTALL_ROOT>\bin\operonsi.cmd" account bootstrap' in text
        assert "Setup wizard" in text
    else:
        package = build_platform_packages.build_linux(archives[0], tmp_path, 1)
        with tarfile.open(package) as bundle:
            text = bundle.extractfile("operonsi-1/README-LINUX.txt").read().decode()
        assert "docs/user" not in text and "studio/index.html" not in text
        assert '"<INSTALL_ROOT>/bin/operonsi" account bootstrap' in text
        assert '"<INSTALL_ROOT>/bin/operonsi" host serve --open' in text
    assert "owner" in text and "default username is admin" in text
    assert "delegate" in text and "administrator" in text
    assert "account bootstrap" in text and "account bootstrap-token" not in text


def test_unattended_archive_uses_installed_bootstrap_once(archives, tmp_path):
    source, _ = archives
    root = tmp_path / "无人值守 安装"
    if os.name == "nt":
        with zipfile.ZipFile(build_platform_packages.build_windows(source, tmp_path, 1)) as bundle:
            bundle.extractall(tmp_path)
        installer, cli = tmp_path / "install.cmd", root / "bin/operonsi.cmd"
    else:
        with tarfile.open(build_platform_packages.build_linux(source, tmp_path, 1)) as bundle:
            bundle.extractall(tmp_path, filter="data")
        installer, cli = tmp_path / "operonsi-1/install.sh", root / "bin/operonsi"
    kwargs = dict(cwd=tmp_path, env=_env(tmp_path), stdin=subprocess.DEVNULL, capture_output=True, timeout=50)
    installed = subprocess.run([installer, root], **kwargs)
    assert installed.returncode == 0
    assert (root / "data/root/bootstrap-token").is_file()
    assert not (root / "data/accounts/accounts.json").exists()
    initial = subprocess.run([cli, "--json", "account", "bootstrap"], **kwargs)
    ok = initial.returncode == 0
    assert ok
    assert json.loads(initial.stdout)["account"]["role"] == "owner"
    _check_owner(root, "admin")
    assert b"owner account was created" not in installed.stdout


def test_install_owner_on_stdin_and_existing_account_notice(archives, tmp_path, monkeypatch, capsys):
    root = tmp_path / "自选 用户名"
    args = ["install", "--source", str(archives[0]), "--install-root", str(root)]
    monkeypatch.setattr(sys, "stdin", io.StringIO(os.urandom(16).hex() + "\n"))
    assert install_server.main([*args, "--admin-user", "casey", "--admin-password-stdin"]) == 0
    _check_owner(root, "casey")
    first = capsys.readouterr().out

    class Terminal(io.StringIO):
        def isatty(self):
            return True

    monkeypatch.setattr(sys, "stdin", Terminal())
    assert install_server.main([*args, "--interactive-admin"]) == 0
    _check_owner(root, "casey")
    second = capsys.readouterr().out
    assert "owner account: casey" in first
    assert "skipping owner setup" in second and "owner account was created" not in second


def test_cancel_owner_prompt_and_missing_stdin_are_clear(tmp_path, monkeypatch, capsys):
    def cancel(prompt):
        raise EOFError

    monkeypatch.setattr("builtins.input", cancel)
    with pytest.raises(install_server.InstallerError, match="owner account setup was cancelled") as error:
        install_server._prompt_admin_credentials()
    assert error.value.code == "interactive_admin_cancelled"
    monkeypatch.setattr(sys, "stdin", io.StringIO())
    root = tmp_path / "cancelled"
    rc = install_server.main(["install", "--source", "unused", "--install-root", str(root), "--admin-password-stdin"])
    assert rc == install_server.EXIT_USAGE and not root.exists()
    assert "owner password" in capsys.readouterr().err


def test_installer_help_distinguishes_default_name_from_role():
    script = Path(install_server.__file__)

    def help_for(command):
        args = [sys.executable, "-I", "-S", "-B", "-X", "utf8", script, command, "--help"]
        output = subprocess.run(args, check=True, capture_output=True, encoding="utf-8", timeout=20)
        return " ".join(output.stdout.split())

    install = help_for("install")
    assert "--admin-user" in install and "owner username (default: admin)" in install
    create = help_for("create-admin")
    assert "username (default: admin)" in create and "owner (default)" in create
    assert "admin for delegated maintenance" in create
