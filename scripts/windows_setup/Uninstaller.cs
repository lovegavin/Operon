using System;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Security.Principal;
using System.Text;
using System.Text.RegularExpressions;
using System.Windows.Forms;


sealed class UninstallAuthDialog : Form
{
    public readonly TextBox UsernameBox = new TextBox();
    public readonly TextBox PasswordBox = new TextBox();

    public UninstallAuthDialog(string initialUsername)
    {
        Text = "Operon 卸载 — 验证根管理员";
        ClientSize = new Size(430, 196);
        StartPosition = FormStartPosition.CenterScreen;
        FormBorderStyle = FormBorderStyle.FixedDialog;
        MaximizeBox = false;
        MinimizeBox = false;
        ShowInTaskbar = false;
        TopMost = true;

        Label heading = new Label();
        heading.Text = "只有 Operon 根管理员（owner / admin）可以卸载此根。";
        heading.Location = new Point(16, 14);
        heading.Size = new Size(400, 22);
        Controls.Add(heading);

        Label userLabel = new Label();
        userLabel.Text = "用户名";
        userLabel.Location = new Point(16, 52);
        userLabel.AutoSize = true;
        Controls.Add(userLabel);
        UsernameBox.Location = new Point(100, 48);
        UsernameBox.Size = new Size(310, 24);
        UsernameBox.Text = string.IsNullOrEmpty(initialUsername) ? "admin" : initialUsername;
        Controls.Add(UsernameBox);

        Label passLabel = new Label();
        passLabel.Text = "密码";
        passLabel.Location = new Point(16, 88);
        passLabel.AutoSize = true;
        Controls.Add(passLabel);
        PasswordBox.Location = new Point(100, 84);
        PasswordBox.Size = new Size(310, 24);
        PasswordBox.UseSystemPasswordChar = true;
        Controls.Add(PasswordBox);

        Button ok = new Button();
        ok.Text = "验证并继续";
        ok.Location = new Point(216, 140);
        ok.Size = new Size(100, 30);
        ok.DialogResult = DialogResult.OK;
        Controls.Add(ok);

        Button cancel = new Button();
        cancel.Text = "取消";
        cancel.Location = new Point(324, 140);
        cancel.Size = new Size(82, 30);
        cancel.DialogResult = DialogResult.Cancel;
        Controls.Add(cancel);

        AcceptButton = ok;
        CancelButton = cancel;
    }
}

static class Program
{
    [STAThread]
    static void Main(string[] args)
    {
        Application.EnableVisualStyles();
        Application.SetCompatibleTextRenderingDefault(false);
        string exe = Application.ExecutablePath;
        string root = Path.GetDirectoryName(exe);
        bool silent = false;
        bool passwordFromStdin = false;
        string loginUser = null;
        for (int index = 0; index < args.Length; index++)
        {
            if (args[index] == "--silent") silent = true;
            else if (args[index] == "--username" && index + 1 < args.Length) loginUser = args[++index];
            else if (args[index] == "--password-stdin") passwordFromStdin = true;
        }
        if (string.IsNullOrEmpty(loginUser)) loginUser = Environment.GetEnvironmentVariable("OPERON_UNINSTALL_USER");
        string loginPassword = Environment.GetEnvironmentVariable("OPERON_UNINSTALL_PASSWORD");
        if (!IsAdministrator())
        {
            if (!silent)
            {
                try
                {
                    ProcessStartInfo elevated = new ProcessStartInfo(exe);
                    elevated.UseShellExecute = true;
                    elevated.Verb = "runas";
                    Process.Start(elevated);
                }
                catch (Exception)
                {
                    MessageBox.Show("需要管理员权限才能卸载 Operon。", "Operon 卸载", MessageBoxButtons.OK, MessageBoxIcon.Error);
                    Environment.ExitCode = 5;
                }
            }
            else
            {
                Environment.ExitCode = 5;
            }
            return;
        }
        if (silent)
        {
            if (string.IsNullOrEmpty(loginUser)) { Environment.ExitCode = 8; return; }
            if (loginPassword == null && passwordFromStdin)
            {
                try { loginPassword = Console.In.ReadLine(); } catch (Exception) { loginPassword = null; }
            }
            if (string.IsNullOrEmpty(loginPassword)) { Environment.ExitCode = 8; return; }
            string silentWhy;
            int silentCode = VerifyRootAdmin(root, loginUser, loginPassword, out silentWhy);
            if (silentCode != 0) { Environment.ExitCode = silentCode; return; }
        }
        else
        {
            while (true)
            {
                using (UninstallAuthDialog dialog = new UninstallAuthDialog(loginUser))
                {
                    if (dialog.ShowDialog() != DialogResult.OK) return;
                    loginUser = dialog.UsernameBox.Text.Trim();
                    loginPassword = dialog.PasswordBox.Text;
                }
                string why;
                int authCode = VerifyRootAdmin(root, loginUser, loginPassword, out why);
                if (authCode == 0) break;
                MessageBox.Show(why, "Operon 卸载 — 身份验证失败", MessageBoxButtons.OK, MessageBoxIcon.Warning);
                loginPassword = null;
            }
        }
        if (!silent)
        {
            DialogResult answer = MessageBox.Show(
                "确定要卸载 Operon 吗？\n\n安装目录：" + root + "\n仅保留 data 目录，其余程序文件与密钥都将删除。",
                "Operon 卸载", MessageBoxButtons.YesNo, MessageBoxIcon.Question, MessageBoxDefaultButton.Button2);
            if (answer != DialogResult.Yes) return;
        }
        StopRunning(root);
        string python = Path.Combine(root, "python", "python.exe");
        string script = FindInstaller(root);
        if (!File.Exists(python) || script == null)
        {
            if (!silent) MessageBox.Show("无法定位卸载程序（python 或 install_server.py 缺失）。", "Operon 卸载", MessageBoxButtons.OK, MessageBoxIcon.Error);
            Environment.ExitCode = 2;
            return;
        }
        string arguments = "-X utf8 \"" + script + "\" uninstall --install-root \"" + root + "\" --yes --username \"" + loginUser.Replace("\"", "\\\"") + "\" --password-stdin";
        int code = Run(python, arguments, loginPassword);
        if (code == 0) CleanupProgramFiles(root);
        RemoveShortcuts();
        if (!silent)
        {
            string text = code == 0
                ? "Operon 已卸载。数据目录保留在：\n" + Path.Combine(root, "data")
                : "卸载失败，退出码 " + code + "。";
            MessageBox.Show(text, "Operon 卸载", MessageBoxButtons.OK,
                code == 0 ? MessageBoxIcon.Information : MessageBoxIcon.Error);
        }
        ScheduleSelfDelete(exe);
        Environment.ExitCode = code;
    }


    static string FindUninstallAuth(string root)
    {
        string installer = FindInstaller(root);
        if (installer != null)
        {
            string candidate = Path.Combine(Path.GetDirectoryName(installer), "uninstall_auth.py");
            if (File.Exists(candidate)) return candidate;
        }
        try
        {
            foreach (string directory in Directory.GetDirectories(Path.Combine(root, "releases")))
            {
                string candidate = Path.Combine(directory, "scripts", "uninstall_auth.py");
                if (File.Exists(candidate)) return candidate;
            }
        }
        catch (Exception) { }
        return null;
    }

    static int VerifyRootAdmin(string root, string username, string password, out string message)
    {
        message = "";
        string python = Path.Combine(root, "python", "python.exe");
        string script = FindUninstallAuth(root);
        if (!File.Exists(python) || script == null)
        {
            message = "无法定位根管理员验证程序（python 或 uninstall_auth.py 缺失）。";
            return 2;
        }
        try
        {
            string cleanRoot = root.TrimEnd('\\');
            ProcessStartInfo info = new ProcessStartInfo(
                python,
                "-X utf8 \"" + script + "\" --root \"" + cleanRoot.Replace("\"", "\\\"") +
                "\" --username \"" + username.Replace("\"", "\\\"") + "\"");
            info.UseShellExecute = false;
            info.CreateNoWindow = true;
            info.WorkingDirectory = Path.GetDirectoryName(python);
            info.RedirectStandardInput = true;
            info.RedirectStandardOutput = true;
            info.RedirectStandardError = true;
            info.StandardOutputEncoding = Encoding.UTF8;
            info.StandardErrorEncoding = Encoding.UTF8;
            using (Process process = Process.Start(info))
            {
                process.StandardInput.WriteLine(password);
                process.StandardInput.Close();
                string output = process.StandardOutput.ReadToEnd();
                string error = process.StandardError.ReadToEnd();
                if (!process.WaitForExit(60000))
                {
                    try { process.Kill(); } catch (Exception) { }
                    message = "根管理员身份验证超时。";
                    return 2;
                }
                int code = process.ExitCode;
                if (code == 0) return 0;
                if (code == 10) { message = "用户名或密码错误。"; return 10; }
                if (code == 11) { message = "该账号已停用。"; return 11; }
                if (code == 12) { message = "账号已锁定，请稍后再试。"; return 12; }
                if (code == 13) { message = "该账号不是根管理员，只有 owner 或 admin 角色可以卸载。"; return 13; }
                message = "无法验证根管理员身份：" + (error + output).Trim();
                return 2;
            }
        }
        catch (Exception error)
        {
            message = "无法验证根管理员身份：" + error.Message;
            return 2;
        }
    }

    static bool IsAdministrator()
    {
        try
        {
            using (WindowsIdentity identity = WindowsIdentity.GetCurrent())
                return new WindowsPrincipal(identity).IsInRole(WindowsBuiltInRole.Administrator);
        }
        catch (Exception) { return false; }
    }

    static string FindInstaller(string root)
    {
        string current = Path.Combine(root, "current.json");
        if (File.Exists(current))
        {
            try
            {
                Match match = Regex.Match(File.ReadAllText(current), "\"build\"\\s*:\\s*(\\d+)");
                if (match.Success)
                {
                    string candidate = Path.Combine(root, "releases", match.Groups[1].Value, "scripts", "install_server.py");
                    if (File.Exists(candidate)) return candidate;
                }
            }
            catch (Exception) { }
        }
        try
        {
            foreach (string directory in Directory.GetDirectories(Path.Combine(root, "releases")))
            {
                string candidate = Path.Combine(directory, "scripts", "install_server.py");
                if (File.Exists(candidate)) return candidate;
            }
        }
        catch (Exception) { }
        return null;
    }

    static int Run(string file, string arguments, string standardInput = null)
    {
        try
        {
            ProcessStartInfo info = new ProcessStartInfo(file, arguments);
            info.UseShellExecute = false;
            info.CreateNoWindow = true;
            info.WorkingDirectory = Path.GetDirectoryName(file);
            if (standardInput != null) info.RedirectStandardInput = true;
            using (Process process = Process.Start(info))
            {
                if (standardInput != null)
                {
                    process.StandardInput.WriteLine(standardInput);
                    process.StandardInput.Close();
                }
                if (!process.WaitForExit(180000))
                {
                    try { process.Kill(); } catch (Exception) { }
                    return 3;
                }
                return process.ExitCode;
            }
        }
        catch (Exception)
        {
            return 4;
        }
    }

    static void StopRunning(string root)
    {
        string prefix = root.TrimEnd('\\') + "\\";
        foreach (Process process in Process.GetProcesses())
        {
            try
            {
                if (process.Id == Process.GetCurrentProcess().Id) continue;
                string file = null;
                try { file = process.MainModule.FileName; } catch (Exception) { }
                if (string.IsNullOrEmpty(file)) continue;
                if (file.IndexOf(prefix, StringComparison.OrdinalIgnoreCase) != 0) continue;
                process.Kill();
                process.WaitForExit(5000);
            }
            catch (Exception) { }
        }
    }

    static void RemoveShortcuts()
    {
        try
        {
            string[] folders = new string[]
            {
                Environment.GetFolderPath(Environment.SpecialFolder.DesktopDirectory),
                Environment.GetFolderPath(Environment.SpecialFolder.Programs),
            };
            foreach (string folder in folders)
            {
                if (string.IsNullOrEmpty(folder)) continue;
                foreach (string name in new string[] { "Operon Studio.lnk", "Operon 卸载.lnk", "Operon Uninstall.lnk" })
                {
                    try
                    {
                        string link = Path.Combine(folder, name);
                        if (File.Exists(link)) File.Delete(link);
                    }
                    catch (Exception) { }
                }
            }
        }
        catch (Exception) { }
    }

    static void CleanupProgramFiles(string root)
    {
        string data = Path.GetFullPath(Path.Combine(root, "data"));
        string self = Path.GetFullPath(Application.ExecutablePath);
        foreach (string entry in Directory.GetFileSystemEntries(root))
        {
            try
            {
                string full = Path.GetFullPath(entry);
                if (string.Equals(full, data, StringComparison.OrdinalIgnoreCase)) continue;
                if (string.Equals(full, self, StringComparison.OrdinalIgnoreCase)) continue;
                if (Directory.Exists(entry)) Directory.Delete(entry, true);
                else if (File.Exists(entry)) File.Delete(entry);
            }
            catch (Exception) { }
        }
    }

    static void ScheduleSelfDelete(string exe)
    {
        try
        {
            string batch = Path.Combine(Path.GetTempPath(), "operon-uninstall-" + Guid.NewGuid().ToString("N") + ".cmd");
            string body =
                "@echo off\r\n" +
                "ping 127.0.0.1 -n 3 >nul\r\n" +
                "del /f /q \"" + exe + "\"\r\n" +
                "del /f /q \"%~f0\"\r\n";
            File.WriteAllText(batch, body, Encoding.Default);
            ProcessStartInfo info = new ProcessStartInfo("cmd.exe", "/c \"" + batch + "\"");
            info.UseShellExecute = false;
            info.CreateNoWindow = true;
            info.WindowStyle = ProcessWindowStyle.Hidden;
            Process.Start(info);
        }
        catch (Exception) { }
    }
}
