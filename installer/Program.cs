using System.Diagnostics;
using System.Text.Json;
using System.Runtime.InteropServices;
using System.Text;

namespace Operon.Setup;

internal static class Program
{
    [STAThread]
    private static int Main(string[] args)
    {
        args = SetupInvocation.Normalize(args, Environment.ProcessPath!, AppContext.BaseDirectory);
        bool unattended = args.Contains("--quiet") || args.Contains("--cli");
        if (unattended || args.Contains("--help") || args.Contains("-h")) SetupConsole.Attach();
        if (args.Contains("--help") || args.Contains("-h"))
        {
            Console.WriteLine("""
                Operon Setup
                Operon_Setup.exe [--install] [--install-dir DIRECTORY]
                Operon_Setup.exe --quiet --install-dir DIRECTORY [--result FILE.json] [--no-register]
                Operon_Uninstall.exe [--uninstall] [--install-dir ACTUAL_DIRECTORY] [--keep-data|--purge-data]
                Operon_Setup.exe --uninstall --quiet --install-dir ACTUAL_DIRECTORY [--result FILE.json]

                --cli             Alias for --quiet; no windows or application launch.
                --result FILE     Save the same JSON result printed to stdout.
                --no-register     Do not create shortcuts or Windows uninstall registration.
                --force           Reinstall by terminating the old version and preserving its workspace.
                --keep-data       Uninstall keeps the stable data root (default).
                --purge-data      Uninstall also deletes the stable data root (workspace is kept).
                --payload ZIP     Use a local payload matching this installer's embedded checksum.
                --help, -h        Show this help without installing.

                Progress goes to stderr; the final result is JSON on stdout.
                Exit codes: 0 success, 1 installation failure/cancellation, 2 invalid arguments.
                An occupied, unmanaged destination uses an Operon child directory. The result
                reports the actual directory. Existing user files and profiles are preserved.
                """);
            return 0;
        }
        string? resultFile = null;
        try
        {
            var values = new Dictionary<string, string>(); var flags = new HashSet<string>();
            for (int i = 0; i < args.Length; i++)
            {
                if (args[i] is "--quiet" or "--cli" or "--install" or "--uninstall" or "--no-register" or "--uninstall-worker" or "--force" or "--keep-data" or "--purge-data") flags.Add(args[i]);
                else if (args[i] is "--install-dir" or "--payload" or "--result")
                {
                    var key = args[i];
                    if (++i == args.Length || args[i].StartsWith("--")) throw new ArgumentException("缺少参数值：" + key);
                    values.Add(key, args[i]);
                }
                else throw new ArgumentException("未知安装参数：" + args[i]);
            }
            values.TryGetValue("--result", out resultFile);
            if (flags.Contains("--install") && flags.Contains("--uninstall")) throw new ArgumentException("Choose --install or --uninstall, not both.");
            var spec = InstallFiles.EmbeddedSpec();
            var programName = Path.GetFileNameWithoutExtension(Environment.ProcessPath) ?? string.Empty;
            bool uninstall = flags.Contains("--uninstall") ||
                (!flags.Contains("--install") && programName.Contains("uninstall", StringComparison.OrdinalIgnoreCase));
            var defaultInstallDir = uninstall && !string.IsNullOrWhiteSpace(Environment.ProcessPath)
                ? Path.GetDirectoryName(Environment.ProcessPath)!
                : Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "Programs", "Operon Studio");
            var options = new InstallOptions(values.GetValueOrDefault("--install-dir") ?? defaultInstallDir,
                values.GetValueOrDefault("--payload"), !flags.Contains("--no-register"), flags.Contains("--force"),
                flags.Contains("--purge-data"));
            // A running executable cannot remove itself. The helper lives in
            // %TEMP%, so the install root (including this uninstaller) can be
            // deleted even for an unattended invocation. Interactive mode hands
            // the UI to the helper; unattended mode waits so the result file and
            // exit code still describe the completed uninstall.
            if (uninstall && !flags.Contains("--uninstall-worker") &&
                SetupInvocation.RunsInsideInstallation(Environment.ProcessPath!, options.InstallDir))
            {
                var folder = Path.Combine(Path.GetTempPath(), "Operon-Uninstall-" + Guid.NewGuid().ToString("N"));
                Directory.CreateDirectory(folder); var helper = Path.Combine(folder, "Operon_Uninstall.exe");
                File.Copy(Environment.ProcessPath!, helper);
                var root = Path.GetFullPath(options.InstallDir);
                var start = new ProcessStartInfo(helper) { UseShellExecute = false, CreateNoWindow = unattended };
                foreach (var arg in args) start.ArgumentList.Add(arg);
                if (!values.ContainsKey("--install-dir"))
                {
                    start.ArgumentList.Add("--install-dir");
                    start.ArgumentList.Add(root);
                }
                start.ArgumentList.Add("--uninstall-worker");
                using var worker = Process.Start(start) ?? throw new IOException("Could not start the uninstall worker.");
                if (!unattended) return 0;
                worker.WaitForExit();
                var leftover = Path.Combine(root, "Operon_Uninstall.exe");
                if (File.Exists(leftover))
                {
                    var cleanup = new ProcessStartInfo("cmd.exe",
                        $"/c ping 127.0.0.1 -n 4 >nul & del /f /q \"{leftover}\" & rmdir \"{root}\"") { UseShellExecute = false, CreateNoWindow = true, WindowStyle = ProcessWindowStyle.Hidden };
                    try { Process.Start(cleanup); } catch { }
                }
                return worker.ExitCode;
            }
            if (unattended)
            {
                var engine = new InstallEngine(spec, new SetupConsole.Progress());
                using var cancellation = new CancellationTokenSource();
                ConsoleCancelEventHandler stop = (_, e) => { e.Cancel = true; cancellation.Cancel(); };
                Console.CancelKeyPress += stop;
                try
                {
                    if (!uninstall)
                    {
                        var requested = InstallEngine.NamedDestination(options.InstallDir);
                        var resolved = InstallEngine.ResolveDestination(options.InstallDir);
                        if (!string.Equals(resolved, requested, StringComparison.OrdinalIgnoreCase))
                            engine.Note($"提示：{requested} 已有其他内容，本次安装到 {resolved}。");
                        options = options with { InstallDir = resolved };
                    }
                    var result = uninstall ? engine.Uninstall(options.InstallDir, options.PurgeData) : engine.Install(options, cancellation.Token).GetAwaiter().GetResult();
                    return SetupConsole.Result(result, resultFile) ? 0 : 1;
                }
                catch (Exception error)
                {
                    try { File.AppendAllText(engine.LogPath, "EXCEPTION " + error + Environment.NewLine); } catch { }
                    var result = new InstallResult("failed", options.InstallDir, null, null, engine.LogPath, error.Message);
                    SetupConsole.Result(result, resultFile);
                    return 1;
                }
                finally { Console.CancelKeyPress -= stop; }
            }
            ApplicationConfiguration.Initialize();
            using var window = new SetupWindow(spec, options, uninstall, resultFile);
            Application.Run(window); return window.ExitCode;
        }
        catch (Exception error)
        {
            try { File.AppendAllText(Path.Combine(Path.GetTempPath(), "operon-setup-early.log"), "EXCEPTION " + error + Environment.NewLine + Environment.NewLine); } catch { }
            if (unattended) SetupConsole.Result(new { status = "failed", message = error.Message }, resultFile);
            else MessageBox.Show(error.Message, "Operon Setup", MessageBoxButtons.OK, MessageBoxIcon.Error);
            return error is ArgumentException ? 2 : 1;
        }
    }
}

internal static class SetupConsole
{
    internal static bool Result<T>(T result, string? resultFile)
    {
        try
        {
            if (resultFile is not null)
            {
                var path = Path.GetFullPath(resultFile);
                Directory.CreateDirectory(Path.GetDirectoryName(path)!);
                InstallFiles.AtomicJson(path, result);
            }
        }
        catch (Exception error)
        {
            Console.WriteLine(JsonSerializer.Serialize(new { status = "failed",
                message = "Could not save the result file: " + error.Message, installationResult = result }, InstallFiles.Json));
            return false;
        }
        Console.WriteLine(JsonSerializer.Serialize(result, InstallFiles.Json));
        return true;
    }
    [DllImport("kernel32.dll")] private static extern bool AttachConsole(uint processId);
    [DllImport("kernel32.dll")] private static extern IntPtr GetStdHandle(int which);
    internal static void Attach()
    {
        var output = GetStdHandle(-11);
        if (output == IntPtr.Zero || output == new IntPtr(-1)) AttachConsole(uint.MaxValue);
        Console.SetOut(new StreamWriter(Console.OpenStandardOutput(), new UTF8Encoding(false)) { AutoFlush = true });
        Console.SetError(new StreamWriter(Console.OpenStandardError(), new UTF8Encoding(false)) { AutoFlush = true });
    }
    internal sealed class Progress : IProgress<InstallProgress>
    {
        private string? lastMessage;
        private int lastPercent = -100;
        // Headless mode is machine-readable: a message change is always reported,
        // ordinary percentage ticks only every ten points.
        public void Report(InstallProgress value)
        {
            if (value.Message == lastMessage && value.Percent - lastPercent < 10) return;
            lastMessage = value.Message;
            lastPercent = value.Percent;
            Console.Error.WriteLine($"[{value.Percent}%] {value.Message}");
        }
    }
}

internal sealed class SetupWindow : Form
{
    private readonly InstallOptions options;
    private readonly bool uninstall;
    private readonly string? resultFile;
    private readonly InstallEngine engine;
    private readonly TextBox destination = new();
    private readonly Label state = new();
    private readonly CheckBox forceReinstall = new()
    {
        Text = "强制重装（停止共享池任务并彻底删除旧版本，保留工作区）",
        AutoSize = true,
        Visible = false,
        ForeColor = Color.FromArgb(190, 70, 40)
    };
    private readonly ProgressBar progress = new();
    private readonly Button action = new SetupActionButton(), cancel = new(), browse = new();
    private readonly LinkLabel logs = new();
    private CancellationTokenSource? cancellation;
    private InstallResult? completed;
    private bool running;
    internal int ExitCode { get; private set; } = 1;

    internal SetupWindow(PayloadSpec spec, InstallOptions options, bool uninstall, string? resultFile)
    {
        this.options = options; this.uninstall = uninstall; this.resultFile = resultFile;
        Text = uninstall ? "Uninstall Operon" : "Operon Setup";
        Icon = Icon.ExtractAssociatedIcon(Application.ExecutablePath);
        ClientSize = new Size(630, 400); MinimumSize = MaximumSize = Size;
        FormBorderStyle = FormBorderStyle.FixedDialog; MaximizeBox = false;
        StartPosition = FormStartPosition.CenterScreen; BackColor = Color.FromArgb(249, 249, 250);
        Font = new Font("Microsoft YaHei UI", 10); AutoScaleMode = AutoScaleMode.Dpi;
        var title = new Label { Text = uninstall ? "卸载 Operon Studio" : "安装 Operon Studio", AutoSize = true,
            Location = new Point(32, 28), Font = new Font("Microsoft YaHei UI", 22, FontStyle.Bold) };
        var subtitle = new Label { Text = uninstall ? "软件将被移除，用户档案和分析数据会保留。" :
            $"{spec.Version}  ·  内置运行环境，无需预先安装 Python", Location = new Point(34, 88), Size = new Size(560, 30), ForeColor = Color.DimGray };
        var label = new Label { Text = uninstall ? "安装位置（安装记录）" : "安装位置", AutoSize = true, Location = new Point(34, 145) };
        destination.SetBounds(34, 175, 462, 32); destination.Text = options.InstallDir; destination.ReadOnly = uninstall;
        browse.SetBounds(506, 173, 90, 34); browse.Text = "选择"; browse.Enabled = !uninstall;
        browse.Click += (_, _) => { using var dialog = new FolderBrowserDialog { InitialDirectory = destination.Text, Description = "选择 Operon 安装目录" };
            if (dialog.ShowDialog(this) == DialogResult.OK) destination.Text = dialog.SelectedPath; };
        state.SetBounds(34, 222, 562, 52); state.Text = uninstall
            ? "将清理这个根目录下除 workspace 外的全部内容。"
            : "该目录就是安装根目录；更新会先断开连接、清空共享池并删除旧版本。";
        progress.SetBounds(34, 284, 562, 6); progress.Style = ProgressBarStyle.Continuous;
        forceReinstall.SetBounds(34, 297, 500, 24);
        logs.SetBounds(34, 335, 150, 30); logs.Text = "查看安装日志"; logs.Visible = false;
        engine = new InstallEngine(spec, new Progress<InstallProgress>(value => { state.Text = value.Message; progress.Value = Math.Clamp(value.Percent, 0, 100); }));
        logs.LinkClicked += (_, _) => { Process.Start(new ProcessStartInfo(engine.LogPath) { UseShellExecute = true }); };
        var failedAttempt = false;
        void RefreshForceVisibility()
        {
            var candidate = InstallEngine.NamedDestination(destination.Text);
            forceReinstall.Visible = !uninstall && completed is null &&
                (engine.HasInstallation(candidate) || failedAttempt);
        }
        destination.TextChanged += (_, _) => RefreshForceVisibility();
        RefreshForceVisibility();
        cancel.SetBounds(370, 327, 104, 40); cancel.Text = "取消";
        cancel.Click += (_, _) => { if (running) { cancellation?.Cancel(); cancel.Enabled = false; state.Text = "正在安全停止，请稍候…"; } else Close(); };
        action.SetBounds(486, 327, 110, 40); action.Text = uninstall ? "卸载" : "安装";
        action.BackColor = Color.FromArgb(35, 35, 39); action.ForeColor = Color.White; action.FlatStyle = FlatStyle.Flat;
        action.Click += async (_, _) => {
            if (running) return;
            if (completed is not null)
            {
                if (completed.Executable is not null)
                {
                    var launch = new ProcessStartInfo(completed.Executable) { UseShellExecute = true, WorkingDirectory = Path.GetDirectoryName(completed.Executable) };
                    launch.ArgumentList.Add("--profile-dir"); launch.ArgumentList.Add(completed.Profile!); Process.Start(launch);
                }
                Close(); return;
            }
            var target = InstallEngine.NamedDestination(destination.Text);
            if (uninstall) { if (!ConfirmForceUninstall(target)) return; }
            else
            {
                if (!ConfirmInstall(target)) return;
                if (engine.HasInstallation(target) || engine.HasManagedArtifacts(target))
                {
                    var pool = InstallEngine.InspectPool();
                    if (pool is { Busy: true } && !forceReinstall.Checked)
                    {
                        var answer = MessageBox.Show(this,
                            $"共享池中仍有任务：\n\n{pool.Reason}\n\n是否强制更新？将立即停止这些任务、清空共享池中的全部状态，然后删除旧版本并安装新版本。\n\n安装目录：{target}",
                            "共享池仍有任务", MessageBoxButtons.YesNo, MessageBoxIcon.Warning,
                            MessageBoxDefaultButton.Button2);
                        if (answer != DialogResult.Yes) return;
                        forceReinstall.Checked = true;
                    }
                    if (!ConfirmReinstall(target)) return;
                }
            }
            destination.Text = target;
            running = true; action.Text = uninstall ? "卸载中…" : "安装中…";
            action.Enabled = browse.Enabled = false; destination.ReadOnly = true; logs.Visible = true;
            progress.Value = 0; cancel.Text = "取消"; cancel.Enabled = true;
            cancellation = new CancellationTokenSource();
            try
            {
                completed = await Task.Run(async () => uninstall ? engine.Uninstall(target) :
                    await engine.Install(options with { InstallDir = target, ForceReinstall = forceReinstall.Checked }, cancellation.Token));
                failedAttempt = false;
                destination.Text = completed.InstallDir;
                forceReinstall.Visible = false;
                ExitCode = 0; action.Text = uninstall ? "完成" : "打开 Operon"; action.Enabled = true; cancel.Text = "关闭"; cancel.Enabled = true;
                SaveResult(completed);
            }
            catch (Exception error)
            {
                state.Text = error is OperationCanceledException ? "安装已取消。可修改目录后重试，原有文件已保留。" : "安装未完成。可修改目录后重试，详情见日志。";
                SaveResult(new InstallResult("failed", destination.Text, null, null, engine.LogPath, error.Message));
                failedAttempt = true;
                RefreshForceVisibility();
                if (error is not OperationCanceledException) MessageBox.Show(this, error.Message, "Operon Setup", MessageBoxButtons.OK, MessageBoxIcon.Error);
            }
            finally
            {
                running = false; cancellation.Dispose(); cancellation = null;
                if (completed is null)
                {
                    action.Text = uninstall ? "重试卸载" : "重新安装"; action.Enabled = true;
                    browse.Enabled = true; destination.ReadOnly = false;
                    cancel.Text = "关闭"; cancel.Enabled = true;
                }
            }
        };
        Controls.AddRange([title, subtitle, label, destination, browse, state, progress, forceReinstall, logs, cancel, action]);
        FormClosing += (_, e) => { if (running) { e.Cancel = true; cancellation?.Cancel(); cancel.Enabled = false; } };
    }

    private bool ConfirmInstall(string target)
    {
        var answer = MessageBox.Show(this,
            $"将安装 Operon Studio 到：\n\n{target}\n\n该目录就是安装根目录，不会自动追加子目录。\n卸载时会删除该目录下除 workspace 外的全部内容（workspace 会保留）。是否继续？",
            "确认安装位置", MessageBoxButtons.YesNo, MessageBoxIcon.Information,
            MessageBoxDefaultButton.Button1);
        return answer == DialogResult.Yes;
    }

    private bool ConfirmReinstall(string target)
    {
        var forced = forceReinstall.Checked;
        var answer = MessageBox.Show(this,
            forced
                ? $"检测到旧版本。将强制断开所有连接、清空共享池并删除旧版本的全部文件，然后安装新版本。\n\n安装目录：{target}\n\n旧用户档案、工作区、路线、数据和任务记录会保留。是否继续？"
                : $"检测到已安装的 Operon Studio，将完整更新。\n\n安装目录：{target}\n\n安装程序会先断开所有连接、清空共享池并删除旧版本；如果共享池内仍有任务，会先询问是否强制更新。\n如需立即停止池内任务并彻底重装，请勾选“强制重装”。",
            forced ? "强制重装 Operon Studio" : "覆盖安装 Operon Studio",
            MessageBoxButtons.YesNo, forced ? MessageBoxIcon.Warning : MessageBoxIcon.Information,
            MessageBoxDefaultButton.Button2);
        return answer == DialogResult.Yes;
    }

    private bool ConfirmForceUninstall(string target)
    {
        var answer = MessageBox.Show(this,
            $"是否强制终止所有 Operon Studio 和 Python 进程，并完全卸载？\n\n安装目录：{target}\n\n选择“是”将结束占用安装目录的进程，然后删除该目录下除 workspace 外的全部内容。\nworkspace（工作区、路线、数据与任务记录）会保留。选择“否”将取消卸载。",
            "完全卸载 Operon Studio", MessageBoxButtons.YesNo, MessageBoxIcon.Warning,
            MessageBoxDefaultButton.Button2);
        return answer == DialogResult.Yes;
    }

    private void SaveResult(InstallResult result)
    {
        if (resultFile is null) return;
        try
        {
            var path = Path.GetFullPath(resultFile);
            Directory.CreateDirectory(Path.GetDirectoryName(path)!);
            InstallFiles.AtomicJson(path, result);
        }
        catch (Exception error)
        {
            MessageBox.Show(this, "结果文件未保存：" + error.Message + "\n安装状态可在窗口及日志中查看。",
                "Operon Setup", MessageBoxButtons.OK, MessageBoxIcon.Warning);
        }
    }
}

internal sealed class SetupActionButton : Button
{
    protected override void OnPaint(PaintEventArgs e)
    {
        if (Enabled) { base.OnPaint(e); return; }
        // WinForms' themed disabled text is almost invisible on a dark flat button.
        e.Graphics.Clear(Color.FromArgb(224, 225, 229));
        TextRenderer.DrawText(e.Graphics, Text, Font, ClientRectangle, Color.FromArgb(65, 66, 72),
            TextFormatFlags.HorizontalCenter | TextFormatFlags.VerticalCenter | TextFormatFlags.SingleLine);
    }
}
