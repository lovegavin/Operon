"""Exercise the actual .NET setup entry in isolated, payload-free processes."""

import json
import os
import subprocess
import sys

import pytest

from scripts import build_windows_setup as setup


pytestmark = pytest.mark.skipif(sys.platform != "win32" or not setup.CSC.is_file(),
                               reason="Windows .NET Framework compiler")
REFERENCES = ("/r:System.Drawing.dll", "/r:System.IO.Compression.FileSystem.dll")


def run(program, *args):
    home = program.parent
    return subprocess.run([program, *args], cwd=home, timeout=25, capture_output=True,
                          env={**os.environ, "TMP": str(home), "TEMP": str(home)})


def test_no_shortcuts_requires_silent_and_only_uses_embedded_payload(tmp_path):
    program = tmp_path / "quiet.exe"
    setup._compile(tmp_path, "Setup.cs", program, *REFERENCES)
    root = tmp_path / "安装 目录"
    for flags in [("--no-shortcuts",), ("--silent", "--no-shortcut"), ("--silent", "--admin-user")]:
        assert run(program, "--install-root", root, *flags).returncode == 2
    log = tmp_path / "operon-setup.log"
    assert not log.exists()
    assert run(program, "--install-root", root, "--silent", "--no-shortcuts").returncode == 10
    lines = log.read_text(encoding="utf-8-sig")
    assert str(root) in lines and "payload missing" in lines and "launchers:" not in lines
    assert not root.exists() and not list(tmp_path.glob("operon-setup-*"))


def test_account_setup_reads_current_build_and_real_owner_after_rollback(tmp_path):
    # Compile the production class with a read-only caller. No release code is run.
    (tmp_path / "Probe.cs").write_text(r"""
using System;
using System.IO;
using OperonSetup;

static class Probe {
    static int Main(string[] args) {
        string release = AccountSetup.FindCurrentRelease(args[0]);
        File.WriteAllLines("result.txt", new string[] {release ?? "none", AccountSetup.HasOwner(args[0]).ToString()});
        return 0;
    }
}
""", encoding="utf-8")
    program = tmp_path / "probe.exe"
    setup._compile(tmp_path, "Setup.cs", program, *REFERENCES, "/main:Probe", "Probe.cs")
    root = tmp_path / "应用 根"
    for build in (7, 8):
        script = root / f"releases/{build}/scripts/install_server.py"
        script.parent.mkdir(parents=True)
        script.write_bytes(b'raise AssertionError')
    accounts = root / "data/accounts/accounts.json"
    accounts.parent.mkdir(parents=True)
    current = root / "current.json"

    def read():
        assert run(program, root).returncode == 0
        return (tmp_path / "result.txt").read_text(encoding="utf-8-sig").splitlines()

    assert read() == ["none", "False"]
    record = dict(schema="installation/1", product="operon", version="1.0.0", build=7)
    accounts.write_text('{"accounts":{"owner":{"role":"admin"}}}')
    current.write_text(json.dumps(record))
    assert read() == [str(root / "releases/7"), "False"]
    accounts.write_text('{"accounts":{"alice":{"role":"owner"}}}')
    assert read() == [str(root / "releases/7"), "True"]
    for change in (dict(build=10), dict(build="8"), dict(build=True), dict(product="other"), dict(schema=None)):
        current.write_text(json.dumps({**record, **change}))
        assert read() == ["none", "True"]
    current.write_text("{")
    accounts.write_text('{"role":"owner"')
    assert read() == ["none", "False"]
