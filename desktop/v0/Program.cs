using System.Diagnostics;
using System.Net.Http;
using System.Net.Sockets;
using System.Text;
using System.Text.Json;
using Microsoft.Web.WebView2.Core;
using Microsoft.Web.WebView2.WinForms;

namespace Operon.StudioDesktop;

internal static class Program
{
    internal const string Product = "Operon Studio";
    internal const string Version = "1.0.0";

    [STAThread]
    private static int Main(string[] args)
    {
        string? installRoot = null;
        var smoke = false;
        var port = 0;
        for (var i = 0; i < args.Length; i++)
        {
            if (args[i] == "--install-root" && i + 1 < args.Length) installRoot = args[++i];
            else if (args[i] == "--port" && i + 1 < args.Length && int.TryParse(args[i + 1], out var parsed)) { port = parsed; i++; }
            else if (args[i] == "--smoke-test") smoke = true;
            else return 2;
        }
        if (port < 0 || port > 65535) return 2;
        StudioLog? log = null;
        string? logPath = null;
        try
        {
            var root = ResolveInstallRoot(installRoot);
            var layout = InstallLayout.Resolve(root);
            logPath = Path.Combine(layout.DataDir, "logs", "desktop.log");
            var studioLog = new StudioLog(logPath);
            log = studioLog;
            studioLog.Note("launch: root=" + root.FullName + " build=" + layout.Build);
            studioLog.Note("launch: args " + string.Join(' ', args));
            var chosen = port != 0 ? port : FreePort();
            studioLog.Note("launch: chosen port " + chosen);
            using var host = StudioHost.Start(layout, chosen, studioLog);
            var url = host.WaitReady(TimeSpan.FromSeconds(180));
            studioLog.Note("host ready: " + url);
            var health = host.CheckHealth(url, studioLog);
            if (smoke)
            {
                Directory.CreateDirectory(layout.DataDir);
                var marker = Path.Combine(layout.DataDir, ".studio-smoke.json");
                File.WriteAllText(marker, JsonSerializer.Serialize(new
                {
                    ok = true,
                    url,
                    health,
                    root = root.FullName,
                    pid = host.Pid,
                    build = layout.Build,
                }));
                return 0;
            }
            ApplicationConfiguration.Initialize();
            Application.Run(new StudioWindow(layout, url, host, studioLog));
            return 0;
        }
        catch (Exception error)
        {
            try
            {
                var fallback = Path.Combine(Path.GetTempPath(), "operon-studio-launch-error.txt");
                File.WriteAllText(fallback, DateTimeOffset.Now + Environment.NewLine + error);
            }
            catch { }
            log?.Fail("launch failed: " + error);
            if (!smoke)
            {
                var detail = "无法启动 Operon Studio。\n\n" + error.GetType().Name + ": " + error.Message;
                if (logPath != null) detail += "\n\n日志文件:\n" + logPath;
                detail += "\n\n请把日志文件发给管理员排查。";
                MessageBox.Show(detail, Product, MessageBoxButtons.OK, MessageBoxIcon.Error);
            }
            return 1;
        }
    }

    internal static DirectoryInfo ResolveInstallRoot(string? explicitRoot)
    {
        if (!string.IsNullOrWhiteSpace(explicitRoot))
        {
            var candidate = new DirectoryInfo(Path.GetFullPath(explicitRoot));
            if (!File.Exists(Path.Combine(candidate.FullName, "current.json")))
                throw new InvalidOperationException("Not an Operon installation: " + candidate.FullName);
            return candidate;
        }
        var directory = new DirectoryInfo(AppContext.BaseDirectory.TrimEnd(Path.DirectorySeparatorChar));
        for (var depth = 0; depth < 6 && directory is not null; depth++)
        {
            if (File.Exists(Path.Combine(directory.FullName, "current.json"))) return directory;
            directory = directory.Parent;
        }
        throw new InvalidOperationException(
            "Operon Studio must run from inside an installed Operon directory (current.json not found). " +
            "Use --install-root <path> to point at one.");
    }

    private static int FreePort()
    {
        using var listener = new TcpListener(System.Net.IPAddress.Loopback, 0);
        listener.Start();
        var port = ((System.Net.IPEndPoint)listener.LocalEndpoint).Port;
        listener.Stop();
        return port;
    }
}

internal sealed record InstallLayout(DirectoryInfo Root, string Build, string Python, string HostEntry, string DataDir)
{
    public static InstallLayout Resolve(DirectoryInfo root)
    {
        var current = Path.Combine(root.FullName, "current.json");
        if (!File.Exists(current))
            throw new InvalidOperationException("Missing " + current + "; is this an Operon installation?");
        using var document = JsonDocument.Parse(File.ReadAllText(current));
        if (!document.RootElement.TryGetProperty("build", out var build))
            throw new InvalidOperationException("current.json has no build number.");
        var python = Path.Combine(root.FullName, "python", "python.exe");
        if (!File.Exists(python))
            throw new InvalidOperationException("Bundled Python runtime is missing: " + python);
        var hostEntry = Path.Combine(root.FullName, "bin", "host_entry.py");
        if (!File.Exists(hostEntry))
            throw new InvalidOperationException("Launcher is missing: " + hostEntry);
        var studio = Path.Combine(root.FullName, "studio", "index.html");
        if (!File.Exists(studio))
            throw new InvalidOperationException("Studio assets are missing: " + studio);
        var buildLabel = build.ValueKind == JsonValueKind.Number ? build.GetInt64().ToString() : build.GetString() ?? "?";
        return new InstallLayout(root, buildLabel, python, hostEntry,
            Path.Combine(root.FullName, "data"));
    }
}

internal sealed class StudioHost : IDisposable
{
    private readonly Process process;
    private readonly StudioLog log;
    private readonly TaskCompletionSource<string> ready = new(TaskCreationOptions.RunContinuationsAsynchronously);
    private readonly StringBuilder errors = new();
    private readonly object gate = new();
    private bool disposed;

    private StudioHost(Process process, StudioLog log) { this.process = process; this.log = log; }

    public int Pid => process.Id;

    public event Action? Exited;

    public static StudioHost Start(InstallLayout layout, int port, StudioLog log)
    {
        var start = new ProcessStartInfo
        {
            FileName = layout.Python,
            WorkingDirectory = Path.Combine(layout.Root.FullName, "bin"),
            UseShellExecute = false,
            CreateNoWindow = true,
            RedirectStandardOutput = true,
            RedirectStandardError = true,
            StandardOutputEncoding = Encoding.UTF8,
            StandardErrorEncoding = Encoding.UTF8,
        };
        start.ArgumentList.Add(layout.HostEntry);
        // host_entry.py deliberately honors an explicit --root over install metadata.
        // The desktop host must bind to the selected install root.
        start.ArgumentList.Add("--root");
        start.ArgumentList.Add(layout.Root.FullName);
        start.ArgumentList.Add("host");
        start.ArgumentList.Add("serve");
        start.ArgumentList.Add("--host");
        start.ArgumentList.Add("127.0.0.1");
        start.ArgumentList.Add("--port");
        start.ArgumentList.Add(port.ToString());
        start.Environment["OPERON_ROOT"] = layout.Root.FullName;
        start.Environment["PYTHONUTF8"] = "1";
        start.Environment["PYTHONIOENCODING"] = "utf-8";
        log.Note("host: " + layout.Python + " " + layout.HostEntry + " host serve --host 127.0.0.1 --port " + port);
        var process = new Process { StartInfo = start, EnableRaisingEvents = true };
        var host = new StudioHost(process, log);
        process.OutputDataReceived += (_, e) => host.OnLine(e.Data);
        process.ErrorDataReceived += (_, e) => host.OnError(e.Data);
        process.Exited += (_, _) => host.OnExit();
        if (!process.Start())
            throw new InvalidOperationException("Could not start the Operon host process.");
        process.BeginOutputReadLine();
        process.BeginErrorReadLine();
        return host;
    }

    private void OnLine(string? line)
    {
        if (string.IsNullOrWhiteSpace(line)) return;
        const string prefix = "OPERON_READY ";
        log.Note("host: " + line);
        if (!line.StartsWith(prefix, StringComparison.Ordinal)) return;
        try
        {
            using var document = JsonDocument.Parse(line[prefix.Length..]);
            if (document.RootElement.TryGetProperty("url", out var url) && url.GetString() is { Length: > 0 } value)
                ready.TrySetResult(value);
        }
        catch (JsonException) { }
    }

    private void OnError(string? line)
    {
        if (string.IsNullOrEmpty(line)) return;
        log.Warn("host stderr: " + line);
        lock (gate) errors.AppendLine(line);
    }

    private void OnExit()
    {
        if (!disposed)
        {
            log.Fail("host exited with code " + ExitCodeSafe());
            Exited?.Invoke();
        }
        ready.TrySetException(new InvalidOperationException("Operon host exited during startup.\n" + ErrorTail()));
    }

    private int ExitCodeSafe()
    {
        try { return process.ExitCode; } catch { return -1; }
    }

    public string WaitReady(TimeSpan timeout)
    {
        var deadline = DateTime.UtcNow + timeout;
        while (DateTime.UtcNow < deadline)
        {
            try
            {
                if (ready.Task.Wait(250)) return ready.Task.Result;
            }
            catch (AggregateException error)
            {
                throw error.InnerException ?? error;
            }
            if (process.HasExited)
                throw new InvalidOperationException("Operon host exited during startup (code " + process.ExitCode + ").\n" + ErrorTail());
        }
        throw new TimeoutException("Operon host did not become ready within " + timeout.TotalSeconds + "s.\n" + ErrorTail());
    }

    public string CheckHealth(string baseUrl, StudioLog log)
    {
        var address = baseUrl.TrimEnd('/') + "/health";
        Exception? last = null;
        var deadline = DateTime.UtcNow + TimeSpan.FromSeconds(60);
        while (DateTime.UtcNow < deadline)
        {
            try
            {
                using var handler = new HttpClientHandler { UseProxy = false, AllowAutoRedirect = false };
                using var client = new HttpClient(handler) { Timeout = TimeSpan.FromSeconds(5) };
                var response = client.GetStringAsync(address).GetAwaiter().GetResult();
                using var document = JsonDocument.Parse(response);
                if (!document.RootElement.TryGetProperty("ok", out var ok) || !ok.GetBoolean())
                    throw new InvalidOperationException("health check reported failure: " + response);
                log.Note("health: " + response);
                return response;
            }
            catch (Exception error)
            {
                last = error;
                if (process.HasExited)
                    throw new InvalidOperationException(
                        "the local service exited before answering " + address + " (code " + ExitCodeSafe() + ")",
                        error);
                Thread.Sleep(250);
            }
        }
        throw new InvalidOperationException("the local service did not answer " + address + " within 60 s", last);
    }

    private string ErrorTail()
    {
        lock (gate)
        {
            var lines = errors.ToString().Split('\n', StringSplitOptions.RemoveEmptyEntries);
            return string.Join('\n', lines.TakeLast(12));
        }
    }

    public void Dispose()
    {
        if (disposed) return;
        disposed = true;
        try
        {
            if (!process.HasExited)
            {
                process.Kill(entireProcessTree: true);
                process.WaitForExit(5000);
            }
        }
        catch { }
        process.Dispose();
    }
}

internal sealed class StudioWindow : Form
{
    private readonly InstallLayout layout;
    private readonly string url;
    private readonly StudioHost host;
    private readonly StudioLog log;
    private readonly WebView2 view = new();
    private readonly NotifyIcon tray;
    private readonly ContextMenuStrip trayMenu;
    private readonly string windowStatePath;
    private bool exiting;
    private bool startMaximized = true;
    private bool trayHintShown;

    public StudioWindow(InstallLayout layout, string url, StudioHost host, StudioLog log)
    {
        this.layout = layout;
        this.url = url;
        this.host = host;
        this.log = log;
        windowStatePath = Path.Combine(layout.DataDir, "desktop-window.json");
        Text = Program.Product + " — " + Program.Version + " (build " + layout.Build + ")";
        Size = new Size(1440, 900);
        StartPosition = FormStartPosition.CenterScreen;
        MinimumSize = new Size(1024, 700);
        var saved = LoadWindowState(windowStatePath);
        if (saved is not null)
        {
            startMaximized = saved.Value.Maximized;
            var bounds = new Rectangle(saved.Value.X, saved.Value.Y, saved.Value.Width, saved.Value.Height);
            if (bounds.Width >= 640 && bounds.Height >= 480 &&
                Screen.AllScreens.Any(screen => screen.WorkingArea.IntersectsWith(bounds)))
            {
                StartPosition = FormStartPosition.Manual;
                Bounds = bounds;
            }
        }
        WindowState = startMaximized ? FormWindowState.Maximized : FormWindowState.Normal;
        view.Dock = DockStyle.Fill;
        Controls.Add(view);
        trayMenu = new ContextMenuStrip();
        var openItem = new ToolStripMenuItem("打开主窗口");
        openItem.Click += (_, _) => RestoreFromTray();
        var exitItem = new ToolStripMenuItem("完全退出");
        exitItem.Click += (_, _) => ExitApplication();
        trayMenu.Items.Add(openItem);
        trayMenu.Items.Add(new ToolStripSeparator());
        trayMenu.Items.Add(exitItem);
        var icon = Icon.ExtractAssociatedIcon(Application.ExecutablePath) ?? SystemIcons.Application;
        tray = new NotifyIcon
        {
            Icon = icon,
            Text = Program.Product,
            Visible = true,
            ContextMenuStrip = trayMenu,
        };
        tray.DoubleClick += (_, _) => RestoreFromTray();
        Load += async (_, _) => await InitializeAsync();
        Shown += (_, _) =>
        {
            if (startMaximized) WindowState = FormWindowState.Maximized;
            SaveWindowState();
        };
        ResizeEnd += (_, _) => SaveWindowState();
        host.Exited += OnHostExit;
        FormClosing += OnFormClosing;
        FormClosed += (_, _) =>
        {
            tray.Visible = false;
            tray.Dispose();
            trayMenu.Dispose();
            host.Dispose();
        };
    }

    private void OnFormClosing(object? sender, FormClosingEventArgs e)
    {
        if (!exiting && e.CloseReason == CloseReason.UserClosing)
        {
            e.Cancel = true;
            SaveWindowState();
            HideToTray();
            return;
        }
        SaveWindowState();
        tray.Visible = false;
    }

    private void HideToTray()
    {
        Hide();
        log.Note("window hidden to tray");
        if (trayHintShown) return;
        trayHintShown = true;
        try
        {
            tray.ShowBalloonTip(2500, Program.Product, "程序仍在后台运行，右键托盘图标可完全退出。", ToolTipIcon.Info);
        }
        catch { }
    }

    private void RestoreFromTray()
    {
        Show();
        if (WindowState == FormWindowState.Minimized) WindowState = FormWindowState.Normal;
        Activate();
        BringToFront();
    }

    private void ExitApplication()
    {
        if (exiting) return;
        exiting = true;
        SaveWindowState();
        tray.Visible = false;
        try
        {
            if (!IsDisposed) Close();
        }
        catch { }
        Application.Exit();
    }

    private void SaveWindowState()
    {
        try
        {
            if (WindowState == FormWindowState.Minimized) return;
            var maximized = WindowState == FormWindowState.Maximized;
            var bounds = maximized ? RestoreBounds : Bounds;
            if (bounds.Width <= 0 || bounds.Height <= 0) return;
            Directory.CreateDirectory(Path.GetDirectoryName(windowStatePath) ?? ".");
            File.WriteAllText(windowStatePath, JsonSerializer.Serialize(new
            {
                maximized,
                x = bounds.X,
                y = bounds.Y,
                width = bounds.Width,
                height = bounds.Height,
            }));
        }
        catch (Exception error)
        {
            log.Warn("window state save failed: " + error.Message);
        }
    }

    private static (bool Maximized, int X, int Y, int Width, int Height)? LoadWindowState(string path)
    {
        try
        {
            if (!File.Exists(path)) return null;
            using var document = JsonDocument.Parse(File.ReadAllText(path));
            var root = document.RootElement;
            if (root.ValueKind != JsonValueKind.Object) return null;
            var maximized = root.TryGetProperty("maximized", out var maximizedValue) && maximizedValue.ValueKind == JsonValueKind.True;
            var x = root.TryGetProperty("x", out var xValue) && xValue.TryGetInt32(out var xi) ? xi : 0;
            var y = root.TryGetProperty("y", out var yValue) && yValue.TryGetInt32(out var yi) ? yi : 0;
            var width = root.TryGetProperty("width", out var widthValue) && widthValue.TryGetInt32(out var wi) ? wi : 0;
            var height = root.TryGetProperty("height", out var heightValue) && heightValue.TryGetInt32(out var hi) ? hi : 0;
            return (maximized, x, y, width, height);
        }
        catch
        {
            return null;
        }
    }

    private void OnWebMessage(object? sender, CoreWebView2WebMessageReceivedEventArgs e)
    {
        try
        {
            using var document = JsonDocument.Parse(e.WebMessageAsJson);
            var root = document.RootElement;
            if (root.ValueKind != JsonValueKind.Object) return;
            if (!root.TryGetProperty("action", out var action) || action.GetString() != "pick-package") return;
            var kind = root.TryGetProperty("kind", out var kindValue) && kindValue.GetString() == "library" ? "library" : "slot";
            using var dialog = new OpenFileDialog
            {
                Title = kind == "library" ? "选择算子库包" : "选择槽位包",
                Filter = kind == "library"
                    ? "Operator library package (*.whl)|*.whl|All files (*.*)|*.*"
                    : "Slot package (*.opslot)|*.opslot|All files (*.*)|*.*",
                CheckFileExists = true,
                Multiselect = false,
            };
            if (dialog.ShowDialog(this) != DialogResult.OK) return;
            var payload = JsonSerializer.Serialize(new
            {
                action = "picked-package",
                kind,
                path = dialog.FileName,
            });
            view.CoreWebView2.PostWebMessageAsJson(payload);
        }
        catch (Exception error)
        {
            log.Warn("file picker failed: " + error);
        }
    }

    private void OnHostExit()
    {
        if (!IsHandleCreated) return;
        try
        {
            BeginInvoke(new Action(() =>
            {
                exiting = true;
                log.Fail("the local service exited unexpectedly");
                MessageBox.Show("本地服务已退出。\n\n日志: " + log.Path, Program.Product,
                    MessageBoxButtons.OK, MessageBoxIcon.Error);
                Close();
            }));
        }
        catch { }
    }

    private async Task InitializeAsync()
    {
        try
        {
            var dataFolder = Path.Combine(layout.DataDir, ".studio-webview");
            Directory.CreateDirectory(dataFolder);
            var browserArguments = "--proxy-bypass-list=127.0.0.1;localhost";
            var debugPort = Environment.GetEnvironmentVariable("OPERON_STUDIO_DEBUG_PORT");
            if (int.TryParse(debugPort, out var parsedDebugPort) && parsedDebugPort > 0 && parsedDebugPort < 65536)
            {
                browserArguments += " --remote-debugging-port=" + parsedDebugPort + " --remote-allow-origins=*";
            }
            var webViewOptions = new CoreWebView2EnvironmentOptions
            {
                AdditionalBrowserArguments = browserArguments,
            };
            var environment = await CoreWebView2Environment.CreateAsync(null, dataFolder, webViewOptions);
            await view.EnsureCoreWebView2Async(environment);
            view.CoreWebView2.Settings.AreDevToolsEnabled = false;
            view.CoreWebView2.Settings.IsStatusBarEnabled = false;
            view.CoreWebView2.WebMessageReceived += OnWebMessage;
            view.CoreWebView2.NavigationCompleted += (_, e) =>
            {
                if (e.IsSuccess) return;
                exiting = true;
                log.Fail("navigation failed: " + e.WebErrorStatus + " " + url);
                MessageBox.Show(
                    "无法打开 Operon Studio 页面（" + e.WebErrorStatus + "）。\n\n地址: " + url +
                    "\n日志: " + log.Path,
                    Program.Product, MessageBoxButtons.OK, MessageBoxIcon.Error);
                Close();
            };
            view.Source = new Uri(url);
        }
        catch (Exception error)
        {
            exiting = true;
            MessageBox.Show("WebView2 初始化失败：\n" + error.Message +
                "\n\n请安装 Microsoft Edge WebView2 Runtime 后重试。", Program.Product,
                MessageBoxButtons.OK, MessageBoxIcon.Error);
            Close();
        }
    }
}

internal sealed class StudioLog
{
    private readonly object gate = new();

    public StudioLog(string path) { Path = path; }

    public string Path { get; }

    public void Note(string message) => Write("info ", message);

    public void Warn(string message) => Write("warn ", message);

    public void Fail(string message) => Write("error", message);

    private void Write(string level, string message)
    {
        var line = DateTimeOffset.Now.ToString("yyyy-MM-dd HH:mm:ss.fff zzz") + " [" + level + "] " + message + Environment.NewLine;
        lock (gate)
        {
            try
            {
                Directory.CreateDirectory(System.IO.Path.GetDirectoryName(Path) ?? ".");
                File.AppendAllText(Path, line, Encoding.UTF8);
            }
            catch { }
        }
    }
}
