using System;
using System.Diagnostics;
using System.Drawing;
using System.Globalization;
using System.IO;
using System.Runtime.InteropServices;
using System.Text;
using System.Windows.Forms;
using Microsoft.Win32.SafeHandles;
using System.Text.RegularExpressions;

[assembly: System.Reflection.AssemblyVersion("1.1.1.0")]
[assembly: System.Reflection.AssemblyInformationalVersion("1.1.1")]

namespace OperonSI
{
    internal static class StudioLauncher
    {
        const string Title = "OperonSI Studio";
        static readonly string Install = AppDomain.CurrentDomain.BaseDirectory;
        static readonly string Python = Path.Combine(Install, "python", "python.exe");
        static readonly string Workspace = Path.Combine(Install, "workspace");

        static string Local(string zh, string en)
        {
            return CultureInfo.CurrentUICulture.TwoLetterISOLanguageName == "zh" ? zh : en;
        }

        [STAThread]
        static int Main(string[] args)
        {
            bool interactive = args.Length == 0;
            bool check = args.Length == 1 && args[0] == "--check";
            ushort port = 0;
            if (!interactive && !check)
            {
                if (args[0] != "--serve") return 2;
                if (args.Length != 1 && (args.Length != 3 || args[1] != "--port" ||
                    !UInt16.TryParse(args[2], NumberStyles.None, CultureInfo.InvariantCulture, out port) ||
                    port == 0)) return 2;
            }

            string failure = Local("无法启动内置 Python。请检查 OperonSI 安装是否完整。", "Could not start the application runtime. Check your installation.");
            try
            {
                if (!File.Exists(Python)) throw new FileNotFoundException();
                failure = Local("无法安全管理 OperonSI 子进程。请在 Windows 桌面直接启动应用。", "Start OperonSI directly from the Windows desktop to manage its processes safely.");
                BindLifetime();
                if (check)
                    return Run("--version").StartsWith("OperonSI ", StringComparison.Ordinal) ? 0 : 1;
                failure = Local("工作区或数据目录是链接。请使用安装目录下的本地工作区。", "Use a local workspace in the installation folder. Linked directories are unsupported.");
                CheckDirectory(Workspace);
                CheckDirectory(Path.Combine(Workspace, "data"));
                if (!interactive) return Serve(false, port);

                Application.EnableVisualStyles();
                Application.SetCompatibleTextRenderingDefault(false);
                failure = Local("无法确认工作区的账户状态。请检查工作区权限和原有数据。\r\n\r\n", "Could not check the workspace account. Check folder permissions and existing data.\r\n\r\n") + Workspace;
                if (!Claimed())
                {
                    var answer = MessageBox.Show(
                        Local("是否在本机创建所有者账户 owner？\r\n\r\n工作区位置\r\n", "Create a local owner account named owner?\r\n\r\nWorkspace\r\n") + Workspace +
                        Local("\r\n\r\n初始密码和恢复密钥只显示一次，请准备好安全的保存位置。", "\r\n\r\nThe initial password and recovery secret appear only once. Save them securely."),
                        Title + Local(" · 首次启动", " · First launch"), MessageBoxButtons.YesNo, MessageBoxIcon.Question,
                        MessageBoxDefaultButton.Button2);
                    if (answer != DialogResult.Yes) return 0;
                    // Another launch may have claimed the workspace while the prompt was open.
                    if (!Claimed())
                    {
                        failure = Local("无法创建初始所有者。请检查工作区权限或是否已有其他窗口完成初始化。", "Could not create the owner. Check permissions or an earlier setup.");
                        Run("account bootstrap-token");
                        string created = Run("account bootstrap --user owner");
                        failure = Local("所有者已创建，但无法显示登录凭据。请检查工作区，切勿重复初始化。", "Account created. Credentials could not be shown. Check the workspace before retrying.");
                        ShowCredentials(Field(created, "One-time password: "), Field(created, "Recovery secret: "));
                    }
                }

                failure = Local("无法启动 OperonSI 服务。请检查安装和工作区权限。", "Could not start OperonSI. Check installation and workspace permissions.");
                return Serve(true, 0);
            }
            catch (Exception)
            {
                // CLI output and exception details can contain private account data.
                if (interactive) MessageBox.Show(failure, Title, MessageBoxButtons.OK, MessageBoxIcon.Error);
                return 1;
            }
        }

        static void CheckDirectory(string path)
        {
            if (File.Exists(path) || (Directory.Exists(path) &&
                (File.GetAttributes(path) & FileAttributes.ReparsePoint) != 0))
                throw new InvalidDataException();
        }

        [StructLayout(LayoutKind.Sequential)]
        struct FileIdentity
        {
            public uint Attributes, CreatedLow, CreatedHigh, AccessLow, AccessHigh, WriteLow, WriteHigh;
            public uint Volume, SizeHigh, SizeLow, Links, IndexHigh, IndexLow;
        }

        [DllImport("kernel32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
        static extern SafeFileHandle CreateFile(string name, uint access, uint share, IntPtr sa,
                                                uint creation, uint flags, IntPtr template);

        [DllImport("kernel32.dll", SetLastError = true)]
        static extern bool GetFileInformationByHandle(SafeFileHandle file, out FileIdentity identity);

        static void CheckIdentityFile(FileSystemInfo item)
        {
            // Open the local file itself. Never follow a replacement link.
            using (var handle = CreateFile(item.FullName, 0x80000000, 1, IntPtr.Zero, 3, 0x00200000, IntPtr.Zero))
            {
                FileIdentity info;
                if (handle.IsInvalid || !GetFileInformationByHandle(handle, out info) || info.Links != 1 ||
                    (info.Attributes & 0x410) != 0 || info.SizeHigh != 0 || info.SizeLow > 66)
                    throw new InvalidDataException();
                using (var stream = new FileStream(handle, FileAccess.Read))
                {
                    if (item.Name == "root_id.lock")
                    {
                        if (stream.Length != 1 || stream.ReadByte() != 0) throw new InvalidDataException();
                        return;
                    }
                    byte[] bytes = new byte[info.SizeLow];
                    if (stream.Read(bytes, 0, bytes.Length) != bytes.Length ||
                        !Regex.IsMatch(Encoding.ASCII.GetString(bytes), @"\A[a-f0-9]{64}\r?\n\z"))
                        throw new InvalidDataException();
                }
            }
        }

        static bool Claimed()
        {
            // Match the CLI's claimed-root check without reading any password hashes.
            string data = Path.Combine(Workspace, "data");
            CheckDirectory(Path.Combine(data, "accounts"));
            if (File.Exists(Path.Combine(data, "accounts", "accounts.json"))) return true;
            if (!Directory.Exists(Workspace)) return false;

            // A removal request may create the root identity before an account exists.
            bool hasIdentity = false, hasIdentityLock = false;
            foreach (var entry in new DirectoryInfo(Workspace).EnumerateFileSystemInfos())
            {
                if (!(entry is DirectoryInfo) || (entry.Attributes & FileAttributes.ReparsePoint) != 0)
                    throw new InvalidDataException();
                if (entry.Name == "secrets")
                {
                    if (((DirectoryInfo)entry).GetFileSystemInfos().Length != 0)
                        throw new InvalidDataException();
                    continue;
                }
                if (entry.Name != "data") throw new InvalidDataException();
                foreach (var item in ((DirectoryInfo)entry).EnumerateFileSystemInfos())
                {
                    if ((item.Attributes & FileAttributes.ReparsePoint) != 0)
                        throw new InvalidDataException();
                    if (item.Name == "root_id" || item.Name == "root_id.lock")
                    {
                        CheckIdentityFile(item);
                        if (item.Name == "root_id") hasIdentity = true;
                        else hasIdentityLock = true;
                        continue;
                    }
                    if ((item.Name == "mcp-endpoint.json" || item.Name == "public-host.json" ||
                         item.Name == "service.lock" || item.Name == "service.log") && item is FileInfo) continue;
                    if (item.Name != "tls" || !(item is DirectoryInfo)) throw new InvalidDataException();
                    foreach (var file in ((DirectoryInfo)item).EnumerateFileSystemInfos())
                        if (!(file is FileInfo) || (file.Attributes & FileAttributes.ReparsePoint) != 0 ||
                            (file.Name != "compute-ca.pem" && file.Name != "compute-ca.lock"))
                            throw new InvalidDataException();
                }
            }
            if (hasIdentity != hasIdentityLock) throw new InvalidDataException();
            return false;
        }

        static ProcessStartInfo Command(string arguments, bool console)
        {
            var info = new ProcessStartInfo(Python, "-I -B -X utf8 -m operonsi.entry " + arguments) {
                WorkingDirectory = Install, UseShellExecute = false, CreateNoWindow = !console,
                RedirectStandardOutput = !console, RedirectStandardError = !console
            };
            if (!console) info.StandardOutputEncoding = Encoding.UTF8;
            info.EnvironmentVariables["OPERONSI_ROOT"] = Workspace;
            info.EnvironmentVariables.Remove("OPERONSI_DATA");
            info.EnvironmentVariables.Remove("OPERONSI_SECRETS");
            return info;
        }

        static string Run(string arguments)
        {
            using (var process = Process.Start(Command(arguments, false)))
            {
                process.BeginErrorReadLine();
                string output = process.StandardOutput.ReadToEnd();
                process.WaitForExit();
                if (process.ExitCode != 0) throw new InvalidOperationException();
                return output;
            }
        }

        static string Field(string output, string prefix)
        {
            using (var reader = new StringReader(output))
            {
                string line;
                while ((line = reader.ReadLine()) != null)
                    if (line.StartsWith(prefix, StringComparison.Ordinal) && line.Length > prefix.Length)
                        return line.Substring(prefix.Length);
            }
            throw new InvalidDataException();
        }

        static void ShowCredentials(string password, string recovery)
        {
            using (var form = new Form())
            using (var font = new Font("Microsoft YaHei UI", 10))
            using (var mono = new Font("Consolas", 11))
            {
                form.Text = Title + Local(" · 所有者账户", " · Owner account");
                form.Font = font;
                form.AutoScaleDimensions = new SizeF(96, 96);
                form.AutoScaleMode = AutoScaleMode.Dpi;
                form.FormBorderStyle = FormBorderStyle.FixedDialog;
                form.StartPosition = FormStartPosition.CenterScreen;
                form.ControlBox = false;
                form.ClientSize = new Size(552, 290);
                form.Controls.Add(new Label {
                    Text = Local("所有者 owner 已创建。请妥善保存以下两项凭据，关闭后不再显示。", "Account owner created. Save both credentials before closing."),
                    AutoSize = true, Left = 20, Top = 20 });
                AddSecret(form, mono, 58, Local("初始密码", "Initial password"), password);
                AddSecret(form, mono, 126, Local("恢复密钥", "Recovery secret"), recovery);
                form.Controls.Add(new Label {
                    Text = Local("请分开保存。若使用复制功能，粘贴后请清空剪贴板。", "Store them separately. Clear the clipboard after pasting."),
                    AutoSize = true, Left = 20, Top = 192 });

                var saved = new CheckBox {
                    Text = Local("我已安全保存初始密码和恢复密钥", "I have saved both credentials"), AutoSize = true, Left = 20, Top = 232 };
                var proceed = new Button {
                    Text = Local("打开工作区", "Open workspace"), Left = 406, Top = 224, Width = 124, Height = 38,
                    DialogResult = DialogResult.OK, Enabled = false };
                saved.CheckedChanged += delegate { proceed.Enabled = saved.Checked; };
                form.FormClosing += delegate(object sender, FormClosingEventArgs e) {
                    if (e.CloseReason == CloseReason.UserClosing && !saved.Checked) e.Cancel = true;
                };
                form.Controls.Add(saved);
                form.Controls.Add(proceed);
                form.ShowDialog();
            }
        }

        static void AddSecret(Form form, Font mono, int y, string label, string value)
        {
            form.Controls.Add(new Label { Text = label, AutoSize = true, Left = 20, Top = y });
            form.Controls.Add(new TextBox {
                ReadOnly = true, ShortcutsEnabled = false, Text = value, Font = mono,
                Left = 20, Top = y + 24, Width = 420, AccessibleName = label });
            var copy = new Button { Text = Local("复制", "Copy"), Left = 450, Top = y + 21, Width = 80, Height = 32 };
            copy.Click += delegate {
                try
                {
                    var data = new DataObject();
                    data.SetText(value, TextDataFormat.UnicodeText);
                    // Opt out of Windows clipboard history and device sync.
                    data.SetData("ExcludeClipboardContentFromMonitorProcessing", false, new MemoryStream(new byte[4]));
                    Clipboard.SetDataObject(data, true);
                    copy.Text = Local("已复制", "Copied");
                }
                catch (ExternalException)
                {
                    MessageBox.Show(form, Local("剪贴板当前不可用，请重试或手动记录。", "Clipboard unavailable. Retry or write down the value."), Title);
                }
            };
            form.Controls.Add(copy);
        }

        static int Serve(bool interactive, ushort port)
        {
            if (interactive)
            {
                if (!AllocConsole()) throw new InvalidDataException(Local("无法打开 OperonSI 服务窗口。", "Could not open a console window."));
                Console.Title = Title + Local(" · 按 Ctrl+C 停止服务", " · Press Ctrl+C to stop");
                Console.CancelKeyPress += delegate(object sender, ConsoleCancelEventArgs e) {
                    // Python receives the same console event and shuts the gateway down.
                    e.Cancel = true;
                };
                Console.WriteLine(Local("请使用所有者或管理员账户启动服务。请保留此窗口。", "Start with the owner or administrator account. Keep this window open."));
            }
            // The root selects the advertised HTTPS origin and certificate for all entry points.
            string arguments = interactive ? "host serve --open" : "host serve --password-stdin";
            if (port != 0) arguments += " --port " + port.ToString(CultureInfo.InvariantCulture);
            using (var host = Process.Start(Command(arguments, interactive)))
            {
                if (!interactive)
                {
                    host.BeginOutputReadLine();
                    host.BeginErrorReadLine();
                }
                host.WaitForExit();
                if (interactive && host.ExitCode != 0 && host.ExitCode != 130)
                    MessageBox.Show(Local("启动失败。请核对所有者或管理员身份、端口和工作区权限。", "Check owner or admin credentials, ports and workspace permissions."),
                        Title, MessageBoxButtons.OK, MessageBoxIcon.Warning);
                return host.ExitCode;
            }
        }

        [StructLayout(LayoutKind.Sequential)]
        struct JobLimits
        {
            public long PerProcessTime, PerJobTime;
            public uint LimitFlags;
            public UIntPtr MinimumWorkingSet, MaximumWorkingSet;
            public uint ActiveProcesses;
            public UIntPtr Affinity;
            public uint Priority, Scheduling;
            public ulong ReadCount, WriteCount, OtherCount, ReadBytes, WriteBytes, OtherBytes;
            public UIntPtr ProcessMemory, JobMemory, PeakProcessMemory, PeakJobMemory;
        }

        [DllImport("kernel32.dll")]
        static extern bool AllocConsole();
        [DllImport("kernel32.dll", CharSet = CharSet.Unicode)]
        static extern IntPtr CreateJobObject(IntPtr attributes, string name);
        [DllImport("kernel32.dll")]
        static extern bool SetInformationJobObject(IntPtr job, int kind, ref JobLimits limits, uint size);
        [DllImport("kernel32.dll")]
        static extern bool AssignProcessToJobObject(IntPtr job, IntPtr process);

        static void BindLifetime()
        {
            // Assign the launcher before spawning Python: even abrupt parent termination
            // cannot strand a new server between Process.Start and assignment. The OS
            // closes the sole, non-inheritable job handle when this launcher exits.
            const int ExtendedLimits = 9;
            const uint KillOnClose = 0x2000;
            IntPtr job = CreateJobObject(IntPtr.Zero, null);
            var limits = new JobLimits { LimitFlags = KillOnClose };
            using (Process self = Process.GetCurrentProcess())
                if (job == IntPtr.Zero ||
                    !SetInformationJobObject(job, ExtendedLimits, ref limits, (uint)Marshal.SizeOf(limits)) ||
                    !AssignProcessToJobObject(job, self.Handle))
                    throw new InvalidDataException(Local("无法安全管理 OperonSI 子进程。请在 Windows 桌面直接启动应用。", "Start OperonSI directly from the Windows desktop to manage its processes safely."));
        }
    }
}
