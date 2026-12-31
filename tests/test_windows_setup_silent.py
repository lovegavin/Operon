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
    log = tmp_path / "operonsi-setup.log"
    assert not log.exists()
    assert run(program, "--install-root", root, "--silent", "--no-shortcuts").returncode == 10
    lines = log.read_text(encoding="utf-8-sig")
    assert str(root) in lines and "payload missing" in lines and "launchers:" not in lines
    assert not root.exists() and not list(tmp_path.glob("operonsi-setup-*"))


def test_account_setup_reads_current_build_and_real_owner_after_rollback(tmp_path):
    # Compile the production class with a read-only caller. No release code is run.
    (tmp_path / "Probe.cs").write_text(r"""
using System;
using System.IO;
using OperonSISetup;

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
    record = dict(schema="installation/1", product="operonsi", version=setup.PRODUCT, build=7)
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


def test_setup_form_explains_the_owner_and_delegated_administrator(tmp_path):
    # Inspect the compiled form without showing it, elevating or installing anything.
    (tmp_path / "Probe.cs").write_text(r"""
using System;
using System.Collections.Generic;
using System.IO;
using System.Windows.Forms;
using OperonSISetup;

static class Probe {
    [STAThread]
    static int Main(string[] args) {
        var rows = new List<string>();
        using (var form = new SetupForm(args[0])) {
            foreach (Control panel in form.Controls) {
                if (!(panel is Panel)) continue;
                foreach (Control c in panel.Controls) {
                    if (c is Label || c is Button) rows.Add(c.Text);
                    if (c is TextBox && c.Text == "admin") rows.Add("default=" + c.Text);
                }
            }
        }
        AccountSetup.Create(args[0], "", "", rows.Add);
        AccountSetup.Create(args[0], "alice", "", rows.Add);
        File.WriteAllLines("controls.txt", rows);
        return 0;
    }
}
""", encoding="utf-8")
    program = tmp_path / "probe.exe"
    setup._compile(tmp_path, "Setup.cs", program, *REFERENCES, "/main:Probe", "Probe.cs")
    root = tmp_path / "未安装"
    assert run(program, root).returncode == 0
    assert not root.exists()
    labels = (tmp_path / "controls.txt").read_text(encoding="utf-8-sig").splitlines()
    assert "default=admin" in labels
    assert any("所有者" in label and "默认用户名" in label and "admin" in label for label in labels)
    assert any("委托" in label and "管理员" in label for label in labels)
    assert any(label.startswith("创建所有者") for label in labels)
    assert "所有者用户名" in labels
    assert "invalid owner username" in labels
    assert any(label.startswith("owner password") for label in labels)


def test_interactive_setup_keeps_one_target_and_saves_each_failure(tmp_path, record_property):
    # Drive the compiled form without showing it, invoking Program.Main, or installing a payload.
    (tmp_path / "Probe.cs").write_text(r"""
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Reflection;
using System.Threading;
using System.Web.Script.Serialization;
using System.Windows.Forms;
using OperonSISetup;

static class Probe {
    const BindingFlags Private = BindingFlags.Instance | BindingFlags.NonPublic;

    static T Field<T>(SetupForm form, string name) where T : Control {
        return (T)typeof(SetupForm).GetField(name, Private).GetValue(form);
    }

    static void Call(SetupForm form, string method, params object[] args) {
        typeof(SetupForm).GetMethod(method, Private).Invoke(form, args);
    }

    static void Wait(Button button) {
        Stopwatch watch = Stopwatch.StartNew();
        while (!button.Enabled) {
            if (watch.ElapsedMilliseconds > 5000) throw new TimeoutException(button.Text);
            Application.DoEvents();
            Thread.Sleep(5);
        }
        Application.DoEvents();
    }

    [STAThread]
    static int Main(string[] args) {
        var attempts = new List<object>();
        using (var form = new SetupForm(args[0])) {
            TextBox path = Field<TextBox>(form, "_path");
            Button install = Field<Button>(form, "_install");
            RichTextBox log = Field<RichTextBox>(form, "_log");
            Button browse = null;
            foreach (Control c in path.Parent.Controls) if (c is Button) browse = (Button)c;
            IntPtr handle = form.Handle;
            handle = log.Handle;
            foreach (string root in args) {
                path.Text = root;
                Call(form, "Install");
                bool locked = !path.Enabled && !browse.Enabled && !install.Enabled;
                Wait(install);
                attempts.Add(new { locked, retry = path.Enabled && browse.Enabled, text = log.Text });
            }
        }
        using (var form = new SetupForm(args[0])) {
            RichTextBox log = Field<RichTextBox>(form, "_log");
            IntPtr handle = form.Handle;
            handle = log.Handle;
            Call(form, "Done", 0, args[0]);
            TextBox path = Field<TextBox>(form, "_path");
            bool locked = !path.Enabled && !Field<Button>(form, "_install").Enabled;
            path.Text = args[1];
            Field<TextBox>(form, "_pass").Text = Field<TextBox>(form, "_confirm").Text = "test-only";
            Call(form, "CreateAdmin");
            Wait(Field<Button>(form, "_create"));
            attempts.Add(new { locked, bound = log.Text.Contains("runtime is missing under " + args[0]) &&
                                       !log.Text.Contains("runtime is missing under " + args[1]),
                               stopped = log.Text.Contains("failed with code 23") });
        }
        using (var form = new SetupForm(args[0])) {
            string tmp = Environment.GetEnvironmentVariable("TMP");
            string temp = Environment.GetEnvironmentVariable("TEMP");
            try {
                string blocked = Path.GetFullPath("Probe.cs");
                Environment.SetEnvironmentVariable("TMP", blocked);
                Environment.SetEnvironmentVariable("TEMP", blocked);
                Field<Panel>(form, "_setupPanel").Enabled = Field<Button>(form, "_install").Enabled = false;
                Call(form, "Done", 10, args[0]);
                attempts.Add(new { text = Field<RichTextBox>(form, "_log").Text,
                                   retry = Field<Button>(form, "_install").Enabled && Field<TextBox>(form, "_path").Enabled });
                IntPtr handle = form.Handle;
                handle = Field<RichTextBox>(form, "_log").Handle;
                Button install = Field<Button>(form, "_install");
                Call(form, "Install");
                bool locked = !install.Enabled && !Field<TextBox>(form, "_path").Enabled;
                Wait(install);
                attempts.Add(new { locked, text = Field<RichTextBox>(form, "_log").Text,
                                   retry = install.Enabled && Field<TextBox>(form, "_path").Enabled });
            } finally {
                Environment.SetEnvironmentVariable("TMP", tmp);
                Environment.SetEnvironmentVariable("TEMP", temp);
            }
        }
        File.WriteAllText("attempts.json", new JavaScriptSerializer().Serialize(attempts));
        return 0;
    }
}
""", encoding="utf-8")
    program = tmp_path / "probe.exe"
    setup._compile(tmp_path, "Setup.cs", program, *REFERENCES, "/main:Probe", "Probe.cs")
    old = tmp_path / "operonsi-setup.log"
    old.write_bytes(b"previous setup")
    roots = [tmp_path / "安装 甲", tmp_path / "安装 乙"]
    assert run(program, *roots).returncode == 0
    assert not any(root.exists() for root in roots)
    first, second, account, blocked, worker = json.loads((tmp_path / "attempts.json").read_bytes())
    logs = {p: p.read_text(encoding="utf-8-sig") for p in tmp_path.glob("operonsi-setup-*.log")}
    evidence = {"attempts": [], "account": account, "sentinel": old.exists() and old.read_bytes() == b"previous setup",
                "log_count": len(logs), "retry_unwritable": blocked["retry"],
                "unwritable": blocked["text"].replace(str(tmp_path), "<temp>")}
    for attempt in (first, second):
        matching = [text for path, text in logs.items() if str(path) in attempt["text"]]
        evidence["attempts"].append({
            "locked": attempt["locked"], "retry": attempt["retry"],
            "screen": attempt["text"].replace(str(tmp_path), "<temp>"),
            "logs": [text.replace(str(tmp_path), "<temp>") for text in matching],
        })
    worker["text"] = worker["text"].replace(str(tmp_path), "<temp>")
    evidence["worker"] = worker
    record_property("interactive_setup", json.dumps(evidence))
    assert evidence["sentinel"] and len(logs) == 2
    for i, attempt in enumerate(evidence["attempts"]):
        assert attempt["locked"] and attempt["retry"]
        stored, = attempt["logs"]
        for text in (stored, attempt["screen"]):
            assert "退出码 10" in text and "payload missing" in text
            assert roots[i].name in text and roots[1 - i].name not in text
        assert "test-only" not in stored and "account:" not in stored
    assert account == {"locked": True, "bound": True, "stopped": True}
    assert blocked["retry"] and "未能保存安装日志" in blocked["text"] and ".log" not in blocked["text"]
    assert worker["locked"] and worker["retry"] and "payload missing" not in worker["text"]
    assert any(line.endswith("安装失败，退出码 1") for line in worker["text"].splitlines())
    assert roots[0].name in worker["text"] and "未能保存安装日志" in worker["text"] and ".log" not in worker["text"]
