using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.IO.Compression;
using System.Reflection;
using System.Security.Principal;
using System.Text;
using System.Web.Script.Serialization;
using System.Windows.Forms;

[assembly: System.Reflection.AssemblyVersion("1.1.1.0")]
[assembly: System.Reflection.AssemblyInformationalVersion("1.1.1")]

namespace OperonSISetup
{
    static class Program
    {
        [STAThread]
        static int Main(string[] args)
        {
            string root = @"C:\OperonSI";
            bool silent = false;
            bool shortcuts = true;
            string adminUser = "admin";
            string adminPasswordFile = null;
            for (int i = 0; i < args.Length; i++)
            {
                if (args[i] == "--silent") silent = true;
                else if (args[i] == "--no-shortcuts") shortcuts = false;
                else if (args[i] == "--install-root" && i + 1 < args.Length) root = args[++i];
                else if (args[i] == "--admin-user" && i + 1 < args.Length) adminUser = args[++i];
                else if (args[i] == "--admin-password-file" && i + 1 < args.Length) adminPasswordFile = args[++i];
                else if (args[i] != "--elevated") return 2;
            }
            if (!silent && !shortcuts) return 2;
            if (silent)
            {
                string log = Path.Combine(Path.GetTempPath(), "operonsi-setup.log");
                Action<string> sink = delegate (string line) { File.AppendAllText(log, line + Environment.NewLine); };
                int code = Installer.Install(root, sink, log, shortcuts);
                if (code != 0) return code;
                if (AccountSetup.HasOwner(root))
                {
                    sink("an owner account already exists; skipping owner setup");
                    return 0;
                }
                if (string.IsNullOrEmpty(adminPasswordFile) || !File.Exists(adminPasswordFile)) return 20;
                string password = File.ReadAllText(adminPasswordFile).Trim();
                return AccountSetup.Create(root, adminUser, password, sink);
            }
            if (!Elevation.IsAdministrator())
            {
                Elevation.RelaunchElevated();
                return 0;
            }
            Application.EnableVisualStyles();
            Application.SetCompatibleTextRenderingDefault(false);
            Application.Run(new SetupForm(root));
            return 0;
        }
    }

    static class Elevation
    {
        public static bool IsAdministrator()
        {
            try
            {
                using (WindowsIdentity identity = WindowsIdentity.GetCurrent())
                    return new WindowsPrincipal(identity).IsInRole(WindowsBuiltInRole.Administrator);
            }
            catch { return false; }
        }

        public static void RelaunchElevated()
        {
            try
            {
                ProcessStartInfo info = new ProcessStartInfo(Application.ExecutablePath, "--elevated");
                info.UseShellExecute = true;
                info.Verb = "runas";
                Process.Start(info);
            }
            catch { MessageBox.Show("安装 OperonSI 需要 Windows 管理员权限。"); }
        }
    }

    static class Installer
    {
        static void StopRunning(string root, Action<string> log)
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
                    log("closing running process: " + file);
                    process.Kill();
                    process.WaitForExit(5000);
                }
                catch (Exception) { }
            }
        }

        public static int Install(string root, Action<string> log, string logPath, bool shortcuts = true)
        {
            string temp = Path.Combine(Path.GetTempPath(), "operonsi-setup-" + Guid.NewGuid().ToString("N"));
            Directory.CreateDirectory(temp);
            try
            {
                System.Diagnostics.Stopwatch watch = System.Diagnostics.Stopwatch.StartNew();
                log("OperonSI 1.1.1 setup");
                log("target : " + root);
                if (File.Exists(Path.Combine(root, "current.json"))) StopRunning(root, log);
                log("system : " + Environment.OSVersion + ", .NET " + Environment.Version);
                string payload = Path.Combine(temp, "payload");
                Directory.CreateDirectory(payload);
                using (Stream embedded = typeof(Installer).Assembly.GetManifestResourceStream("payload.zip"))
                {
                    if (embedded == null) { log("internal error: payload missing"); return 10; }
                    string bundle = Path.Combine(temp, "payload.zip");
                    using (FileStream target = File.Create(bundle)) { embedded.CopyTo(target); }
                    log("payload : " + new FileInfo(bundle).Length + " bytes");
                    // The bundled runtime lives *inside* payload.zip, so the
                    // payload must be unpacked by the .NET framework, not by a
                    // system Python (which modern installs do not need at all).
                    try
                    {
                        System.IO.Compression.ZipFile.ExtractToDirectory(bundle, payload);
                    }
                    catch (Exception error)
                    {
                        log("payload extraction failed: " + error.Message);
                        return 12;
                    }
                }
                string[] archives = Directory.GetFiles(payload, "operonsi-*.zip");
                if (archives.Length == 0) { log("payload lacks the release archive"); return 13; }
                string bundled = Path.Combine(payload, "python-runtime");
                if (!File.Exists(Path.Combine(bundled, "python.exe")))
                {
                    log("安装包损坏：缺少内置 Python 运行时");
                    return 11;
                }
                log("python : extracting bundled runtime (" + CountFiles(bundled) + " files)");
                CopyTree(bundled, Path.Combine(root, "python"));
                log("python : installed at " + Path.Combine(root, "python"));
                string archive = archives[0];
                string[] studios = Directory.GetFiles(payload, "studio-*.zip");
                string release = Path.Combine(temp, "release");
                log("release : " + Path.GetFileName(archive) + " (" + new FileInfo(archive).Length + " bytes)");
                log("release : extracting ...");
                string python = Path.Combine(bundled, "python.exe");
                string extract = string.Format("-c \"import zipfile,sys; zipfile.ZipFile(sys.argv[1]).extractall(sys.argv[2])\" \"{0}\" \"{1}\"", archive, release);
                if (Run(python, extract, log, null) != 0) { log("release extraction failed"); return 14; }
                log("release : extracted " + CountFiles(release) + " files");
                string installer = Path.Combine(release, "scripts", "install_server.py");
                if (!File.Exists(installer)) { log("release payload lacks scripts/install_server.py"); return 15; }
                string args = string.Format("-X utf8 \"{0}\" install --install-root \"{1}\" --source \"{2}\"", installer, root, archive);
                if (studios.Length > 0) args += string.Format(" --studio \"{0}\"", studios[0]);
                int code = Run(python, args, log, null);
                if (code != 0) return code;
                string docs = Path.Combine(payload, "docs");
                if (Directory.Exists(docs)) CopyTree(docs, Path.Combine(root, "docs"));
                string desktopExe = Path.Combine(payload, "desktop", "OperonSI Studio.exe");
                if (File.Exists(desktopExe))
                {
                    log("desktop: installing " + new FileInfo(desktopExe).Length + " bytes");
                    File.Copy(desktopExe, Path.Combine(root, "OperonSI Studio.exe"), true);
                    log("desktop: OperonSI Studio.exe ready");
                }
                else
                {
                    log("desktop: launcher missing in this package; .cmd fallback only");
                }
                string uninstallExe = Path.Combine(payload, "OperonSI-uninstall.exe");
                if (File.Exists(uninstallExe))
                {
                    File.Copy(uninstallExe, Path.Combine(root, "OperonSI-uninstall.exe"), true);
                    log("desktop: uninstaller ready");
                }
                RemoveLegacyLaunchers(root, log);
                if (shortcuts)
                {
                    log("launchers: writing shortcuts");
                    CreateShortcuts(root, log);
                }
                else log("launchers: shortcuts disabled");
                log("done : " + watch.Elapsed.TotalSeconds.ToString("0.0") + " s");
                return 0;
            }
            finally
            {
                try { Directory.Delete(temp, true); } catch { }
            }
        }

        static void RemoveLegacyLaunchers(string root, Action<string> log)
        {
            string[] legacy =
            {
                Path.Combine(root, "启动 OperonSI Studio.cmd"),
                Path.Combine(root, "Uninstall-OperonSI.cmd"),
                Path.Combine(root, "bin", "Uninstall-OperonSI.cmd"),
                Path.Combine(root, "OperonSI 卸载.exe"),
            };
            foreach (string path in legacy)
            {
                try
                {
                    if (File.Exists(path)) File.Delete(path);
                }
                catch (Exception error) { log("legacy launcher removal failed: " + error.Message); }
            }
        }

        static void CreateShortcuts(string root, Action<string> log)
        {
            string exe = Path.Combine(root, "OperonSI Studio.exe");
            if (!File.Exists(exe)) return;
            string[] folders = new string[]
            {
                Environment.GetFolderPath(Environment.SpecialFolder.DesktopDirectory),
                Environment.GetFolderPath(Environment.SpecialFolder.Programs),
            };
            foreach (string folder in folders)
            {
                if (string.IsNullOrEmpty(folder)) continue;
                try
                {
                    Directory.CreateDirectory(folder);
                    string link = Path.Combine(folder, "OperonSI Studio.lnk");
                    CreateShortcut(link, exe, root);
                    log("shortcut: " + link);
                }
                catch (Exception error) { log("shortcut failed in " + folder + ": " + error.Message); }
            }
        }

        static void CreateShortcut(string link, string target, string workdir)
        {
            Type shellType = Type.GetTypeFromProgID("WScript.Shell");
            if (shellType == null) return;
            object shell = Activator.CreateInstance(shellType);
            object shortcut = shellType.InvokeMember("CreateShortcut", BindingFlags.InvokeMethod, null, shell, new object[] { link });
            Type shortcutType = shortcut.GetType();
            shortcutType.InvokeMember("TargetPath", BindingFlags.SetProperty, null, shortcut, new object[] { target });
            shortcutType.InvokeMember("WorkingDirectory", BindingFlags.SetProperty, null, shortcut, new object[] { workdir });
            shortcutType.InvokeMember("Description", BindingFlags.SetProperty, null, shortcut, new object[] { "OperonSI Studio" });
            shortcutType.InvokeMember("IconLocation", BindingFlags.SetProperty, null, shortcut, new object[] { target + ",0" });
            shortcutType.InvokeMember("Save", BindingFlags.InvokeMethod, null, shortcut, null);
        }

        static int CountFiles(string directory)
        {
            try { return Directory.GetFiles(directory, "*", SearchOption.AllDirectories).Length; }
            catch { return 0; }
        }

        static void CopyTree(string source, string target)
        {
            Directory.CreateDirectory(target);
            foreach (string file in Directory.GetFiles(source))
                File.Copy(file, Path.Combine(target, Path.GetFileName(file)), true);
            foreach (string folder in Directory.GetDirectories(source))
                CopyTree(folder, Path.Combine(target, Path.GetFileName(folder)));
        }

        public static int Run(string file, string arguments, Action<string> log, string stdin)
        {
            ProcessStartInfo info = new ProcessStartInfo(file, arguments);
            info.UseShellExecute = false;
            info.RedirectStandardOutput = true;
            info.RedirectStandardError = true;
            info.StandardOutputEncoding = Encoding.UTF8;
            info.StandardErrorEncoding = Encoding.UTF8;
            info.CreateNoWindow = true;
            if (stdin != null) info.RedirectStandardInput = true;
            using (Process process = new Process())
            {
                process.StartInfo = info;
                process.OutputDataReceived += delegate (object sender, DataReceivedEventArgs e) { if (e.Data != null) log(e.Data); };
                process.ErrorDataReceived += delegate (object sender, DataReceivedEventArgs e) { if (e.Data != null) log(e.Data); };
                process.Start();
                process.BeginOutputReadLine();
                process.BeginErrorReadLine();
                if (stdin != null)
                {
                    byte[] raw = Encoding.UTF8.GetBytes(stdin);
                    process.StandardInput.BaseStream.Write(raw, 0, raw.Length);
                    process.StandardInput.BaseStream.Flush();
                    process.StandardInput.Close();
                }
                process.WaitForExit();
                return process.ExitCode;
            }
        }
    }

    static class AccountSetup
    {
        static Dictionary<string, object> ReadRecord(string path)
        {
            var reader = new JavaScriptSerializer();
            return reader.Deserialize<Dictionary<string, object>>(File.ReadAllText(path, Encoding.UTF8));
        }

        public static bool HasOwner(string root)
        {
            string file = Path.Combine(root, "data", "accounts", "accounts.json");
            if (!File.Exists(file)) return false;
            try
            {
                var rows = ReadRecord(file)["accounts"] as Dictionary<string, object>;
                if (rows == null) return false;
                foreach (object entry in rows.Values)
                {
                    var account = entry as Dictionary<string, object>;
                    object role;
                    if (account != null && account.TryGetValue("role", out role) &&
                        Object.Equals(role, "owner")) return true;
                }
                return false;
            }
            catch { return false; }
        }

        public static int Create(string root, string username, string password, Action<string> log)
        {
            username = (username ?? "").Trim();
            if (!System.Text.RegularExpressions.Regex.IsMatch(username, @"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}\z"))
            { log("invalid owner username"); return 21; }
            if (password == null || password.Length < 8) { log("owner password must be at least 8 characters"); return 22; }
            string python = Path.Combine(root, "python", "python.exe");
            if (!File.Exists(python)) { log("bundled Python runtime is missing under " + root); return 23; }
            string release = FindCurrentRelease(root);
            if (release == null) { log("no installed release found under " + Path.Combine(root, "releases")); return 24; }
            string script = Path.Combine(release, "scripts", "install_server.py");
            string args = string.Format("-X utf8 \"{0}\" create-admin --install-root \"{1}\" --user \"{2}\" --password-stdin", script, root, username);
            int code = Installer.Run(python, args, log, password + "\n");
            if (code != 0) { log("owner account creation failed with code " + code); return code; }
            log("owner account '" + username + "' created.");
            return 0;
        }

        internal static string FindCurrentRelease(string root)
        {
            // An upgrade or rollback may leave higher, inactive builds on disk.
            try
            {
                var current = ReadRecord(Path.Combine(root, "current.json"));
                if (!Object.Equals(current["schema"], "installation/1") ||
                    !Object.Equals(current["product"], "operonsi") ||
                    !Object.Equals(current["version"], "1.1.1") ||
                    !(current["build"] is int || current["build"] is long)) return null;
                long build = Convert.ToInt64(current["build"]);
                if (build < 0) return null;
                string dir = Path.Combine(root, "releases", build.ToString(System.Globalization.CultureInfo.InvariantCulture));
                return File.Exists(Path.Combine(dir, "scripts", "install_server.py")) ? dir : null;
            }
            catch { return null; }
        }
    }

    sealed class SetupForm : Form
    {
        private readonly TextBox _path;
        private readonly RichTextBox _log;
        private readonly Button _install;
        private readonly ProgressBar _progress;
        private readonly Panel _setupPanel;
        private readonly Panel _accountPanel;
        private readonly TextBox _user;
        private readonly TextBox _pass;
        private readonly TextBox _confirm;
        private readonly Button _create;
        private string _installedRoot;

        public SetupForm(string root)
        {
            Text = "OperonSI 1.1.1 安装程序";
            Width = 720;
            Height = 670;
            StartPosition = FormStartPosition.CenterScreen;
            FormBorderStyle = FormBorderStyle.FixedSingle;
            MaximizeBox = false;
            try { Icon = System.Drawing.Icon.ExtractAssociatedIcon(Application.ExecutablePath); } catch { }

            _setupPanel = new Panel();
            _setupPanel.Location = new Point(0, 0);
            _setupPanel.Width = 700;
            _setupPanel.Height = 96;
            Controls.Add(_setupPanel);

            Label hint = new Label();
            hint.Text = "安装位置";
            hint.Location = new Point(24, 16);
            hint.AutoSize = true;
            _setupPanel.Controls.Add(hint);

            _path = new TextBox();
            _path.Text = root;
            _path.Location = new Point(24, 40);
            _path.Width = 540;
            _setupPanel.Controls.Add(_path);

            Button browse = new Button();
            browse.Text = "浏览...";
            browse.Location = new Point(576, 38);
            browse.Width = 110;
            browse.Click += delegate (object sender, EventArgs e)
            {
                using (FolderBrowserDialog dialog = new FolderBrowserDialog())
                {
                    if (dialog.ShowDialog() == DialogResult.OK) _path.Text = dialog.SelectedPath;
                }
            };
            _setupPanel.Controls.Add(browse);

            _progress = new ProgressBar();
            _progress.Location = new Point(24, 74);
            _progress.Width = 654;
            _progress.Height = 16;
            _progress.Style = ProgressBarStyle.Continuous;
            Controls.Add(_progress);

            _log = new RichTextBox();
            _log.Location = new Point(24, 100);
            _log.Width = 662;
            _log.Height = 296;
            _log.ReadOnly = true;
            _log.WordWrap = false;
            _log.BorderStyle = BorderStyle.FixedSingle;
            _log.Font = new Font("Consolas", 9F);
            _log.BackColor = Color.White;
            _log.ForeColor = Color.Black;
            Controls.Add(_log);

            _install = new Button();
            _install.Text = "安装";
            _install.Location = new Point(576, 404);
            _install.Width = 110;
            _install.Height = 32;
            _install.Click += delegate (object sender, EventArgs e) { Install(); };
            Controls.Add(_install);

            _accountPanel = new Panel();
            _accountPanel.Location = new Point(0, 442);
            _accountPanel.Width = 700;
            _accountPanel.Height = 170;
            _accountPanel.Visible = false;
            Controls.Add(_accountPanel);

            Label accountTitle = new Label();
            accountTitle.Text = "设置 OperonSI 所有者账户（默认用户名为 admin）";
            accountTitle.Font = new Font("Segoe UI", 10F, FontStyle.Bold);
            accountTitle.Location = new Point(20, 0);
            accountTitle.AutoSize = true;
            _accountPanel.Controls.Add(accountTitle);

            Label userLabel = new Label();
            userLabel.Text = "所有者用户名";
            userLabel.Location = new Point(20, 30);
            userLabel.AutoSize = true;
            _accountPanel.Controls.Add(userLabel);

            _user = new TextBox();
            _user.Text = "admin";
            _user.Location = new Point(120, 27);
            _user.Width = 200;
            _accountPanel.Controls.Add(_user);

            Label passLabel = new Label();
            passLabel.Text = "密码";
            passLabel.Location = new Point(340, 30);
            passLabel.AutoSize = true;
            _accountPanel.Controls.Add(passLabel);

            _pass = new TextBox();
            _pass.Location = new Point(390, 27);
            _pass.Width = 200;
            _pass.UseSystemPasswordChar = true;
            _accountPanel.Controls.Add(_pass);

            Label confirmLabel = new Label();
            confirmLabel.Text = "确认密码";
            confirmLabel.Location = new Point(20, 64);
            confirmLabel.AutoSize = true;
            _accountPanel.Controls.Add(confirmLabel);

            _confirm = new TextBox();
            _confirm.Location = new Point(120, 61);
            _confirm.Width = 200;
            _confirm.UseSystemPasswordChar = true;
            _accountPanel.Controls.Add(_confirm);

            Label passHint = new Label();
            passHint.Text = "密码至少 8 个字符。";
            passHint.Location = new Point(340, 64);
            passHint.AutoSize = true;
            _accountPanel.Controls.Add(passHint);

            Label adminHint = new Label();
            adminHint.Text = "所有者可以自行维护。需要委托他人时，再添加管理员。";
            adminHint.Location = new Point(20, 118);
            adminHint.AutoSize = true;
            _accountPanel.Controls.Add(adminHint);

            _create = new Button();
            _create.Text = "创建所有者账户并完成";
            _create.Location = new Point(472, 110);
            _create.Width = 210;
            _create.Height = 34;
            _create.Click += delegate (object sender, EventArgs e) { CreateAdmin(); };
            _accountPanel.Controls.Add(_create);
        }

        private static bool IsPathError(Exception error)
        {
            return error is IOException || error is UnauthorizedAccessException ||
                   error is System.Security.SecurityException || error is ArgumentException ||
                   error is NotSupportedException;
        }

        private void Install()
        {
            if (!_install.Enabled) return;
            string root = _path.Text.Trim();
            if (root.Length == 0) { Append("请选择安装位置。"); return; }
            try { root = Path.GetFullPath(root); }
            catch (Exception error)
            {
                if (!IsPathError(error)) throw;
                Append("请检查安装位置。" + error.Message);
                return;
            }
            _path.Text = root;
            _setupPanel.Enabled = _install.Enabled = false;
            _log.Clear();
            _progress.Style = ProgressBarStyle.Marquee;
            System.Threading.Thread thread = new System.Threading.Thread(delegate ()
            {
                int code;
                try { code = Installer.Install(root, Append, null); }
                catch (Exception error)
                {
                    if (!IsPathError(error) && !(error is System.ComponentModel.Win32Exception)) throw;
                    Append("安装到 " + root + " 时出错。" + error.Message);
                    code = 1;
                }
                BeginInvoke(new Action(delegate { Done(code, root); }));
            });
            thread.IsBackground = true;
            thread.Start();
        }

        private void CreateAdmin()
        {
            string root = _installedRoot;
            if (root == null || !_create.Enabled) return;
            string user = _user.Text.Trim();
            string pass = _pass.Text;
            if (user.Length == 0) { MessageBox.Show("请输入所有者用户名。"); _user.Focus(); return; }
            if (pass.Length < 8) { MessageBox.Show("密码至少 8 个字符。"); _pass.Focus(); return; }
            if (pass != _confirm.Text) { MessageBox.Show("两次输入的密码不一致。"); _confirm.Focus(); return; }
            _create.Enabled = false;
            _progress.Style = ProgressBarStyle.Marquee;
            System.Threading.Thread thread = new System.Threading.Thread(delegate ()
            {
                int code = AccountSetup.Create(root, user, pass, delegate (string line) { Append(line); });
                BeginInvoke(new Action(delegate { FinishAccount(root, code); }));
            });
            thread.IsBackground = true;
            thread.Start();
        }

        private void Append(string line)
        {
            // Queue output and completion on the same handle so the last line precedes Done.
            if (InvokeRequired)
            {
                BeginInvoke(new Action<string>(Append), line);
                return;
            }
            _log.AppendText("[" + DateTime.Now.ToString("HH:mm:ss") + "] " + line + "\n");
            _log.ScrollToCaret();
        }

        private void SaveFailureLog()
        {
            try
            {
                string name = "operonsi-setup-" + Guid.NewGuid().ToString("N") + ".log";
                string path = Path.Combine(Path.GetTempPath(), name);
                using (var stream = new FileStream(path, FileMode.CreateNew, FileAccess.Write, FileShare.None))
                using (var writer = new StreamWriter(stream, Encoding.UTF8))
                    writer.Write(_log.Text);
                Append("安装日志已保存到 " + path);
            }
            catch (Exception error)
            {
                if (!IsPathError(error)) throw;
                Append("未能保存安装日志，请复制上方内容后重试。");
            }
        }

        private void Done(int code, string root)
        {
            _progress.Style = ProgressBarStyle.Continuous;
            _installedRoot = code == 0 ? root : null;
            _setupPanel.Enabled = _install.Enabled = code != 0;
            if (code == 0) _path.Text = root;
            if (code == 0 && AccountSetup.HasOwner(root))
            {
                Append("account: existing owner detected, skipping setup");
                Close();
                return;
            }
            _accountPanel.Visible = code == 0;
            if (code == 0)
            {
                Append("installation complete, set up the owner account to finish");
            }
            else
            {
                Append("安装失败，退出码 " + code);
                SaveFailureLog();
            }
        }

        private void FinishAccount(string root, int code)
        {
            _progress.Style = ProgressBarStyle.Continuous;
            _create.Enabled = true;
            if (code != 0)
            {
                Append("account: owner creation failed with code " + code);
                return;
            }
            _progress.Value = 100;
            Append("account: owner '" + _user.Text.Trim() + "' is ready");
            Close();
        }
    }
}
