using System.ComponentModel;
using System.Diagnostics;
using System.Text.Json;

namespace OperonSI.Setup;

internal sealed record UpgradeTarget(string Directory, string Profile, string Workspace);

// Never terminate processes by name. A managed version path is the boundary;
// normal window closure preserves the desktop's draft-flush and cancel prompts.
internal sealed class InstallUpgrade : IDisposable
{
    private readonly List<InstallLease> leases = [];
    private readonly List<EventWaitHandle> maintenanceEvents = [];

    internal static InstallUpgrade FreezeStarts(IReadOnlyList<UpgradeTarget> targets)
    {
        var session = new InstallUpgrade();
        try
        {
            var identities = new HashSet<string>();
            foreach (var target in targets)
            {
                var marker = VersionMarker(target.Directory);
                if (marker is null) continue;
                InstallFiles.NoLinks(marker);
                using var identity = JsonDocument.Parse(File.ReadAllText(marker));
                // Early 6.0 version markers only carried owner/version; without an
                // identity there is no maintenance gate to hold for that tree.
                var id = identity.RootElement.TryGetProperty("profile_id", out var owned) &&
                    owned.ValueKind == JsonValueKind.String ? owned.GetString() : null;
                if (id is null) continue;
                if (!Guid.TryParseExact(id, "N", out _)) throw new InvalidDataException("安装标识无效，原文件已保留。");
                if (!identities.Add(id!)) continue;
                session.leases.Add(new InstallLease("Local\\OperonSIMaintenance-" + id));
                var signal = new EventWaitHandle(false, EventResetMode.ManualReset, "Local\\OperonSIMaintenance-" + id + "-active");
                session.maintenanceEvents.Add(signal);
                signal.Set();
            }
            return session;
        }
        catch { session.Dispose(); throw; }
    }
    internal static IReadOnlyList<UpgradeTarget> Targets(string root, InstallReceipt receipt)
    {
        var targets = new List<UpgradeTarget>();
        foreach (var relative in receipt.Versions)
        {
            var directory = InstallFiles.Inside(root, relative);
            if (!Directory.Exists(directory)) continue;
            var marker = VersionMarker(directory);
            if (marker is null) continue; // Already cleaned; unknown files are retained.
            using var document = JsonDocument.Parse(File.ReadAllText(marker));
            // 5.x markers carry the locator identity. Early 6.0 markers only had
            // owner/version, so fall back to the receipt's profile directory.
            var id = document.RootElement.TryGetProperty("profile_id", out var identityOwner) &&
                identityOwner.ValueKind == JsonValueKind.String ? identityOwner.GetString() : null;
            id ??= Path.GetFileName(receipt.Profile.TrimEnd(Path.DirectorySeparatorChar));
            if (!Guid.TryParseExact(id, "N", out _)) throw new InvalidDataException("旧版本的档案标识无效，原文件已保留。");
            var profile = Path.Combine(Path.GetDirectoryName(receipt.Profile)!, id!);
            var workspace = profile + Path.DirectorySeparatorChar + "workspace";
            if (document.RootElement.TryGetProperty("workspace", out var owned) &&
                owned.ValueKind == JsonValueKind.String && owned.GetString() is { Length: > 0 } ownedPath)
                workspace = InstallFiles.Inside(root, ownedPath.Replace(Path.DirectorySeparatorChar, '/'));
            targets.Add(new(directory, profile, workspace));
        }
        return targets;
    }

    // 6.0 trees carry the stage marker; 5.x trees carry the locator.
    private static string? VersionMarker(string directory)
    {
        foreach (var name in new[] { "operonsi-install.json", ".operonsi-install.json" })
        {
            var path = Path.Combine(directory, name);
            if (File.Exists(path)) return path;
        }
        return null;
    }

    private sealed record OwnedProcess(int Id, DateTime Started, string Executable);

    internal sealed record PoolState(string Directory, int OwnerPid, bool Busy, string Reason);

    internal static string PoolDirectory() => Path.Combine(
        Environment.GetFolderPath(Environment.SpecialFolder.UserProfile),
        ".operonsi", "admission", Environment.MachineName, "managed-pool");

    // A shared pool is the only component that outlives the desktop host. Its
    // state must be empty before any old version is removed.
    internal static PoolState? InspectPool()
    {
        var pool = PoolDirectory();
        var instance = Path.Combine(pool, "instance.json");
        if (!File.Exists(instance)) return null;
        InstallFiles.NoLinks(pool);
        using var record = JsonDocument.Parse(File.ReadAllText(instance));
        var owner = record.RootElement.GetProperty("owner");
        var pid = owner.GetProperty("pid").GetInt32();
        var created = owner.TryGetProperty("created", out var stamp) ? stamp.GetDouble() : 0;
        var alive = false;
        try
        {
            using var process = Process.GetProcessById(pid);
            alive = Math.Abs(new DateTimeOffset(process.StartTime).ToUnixTimeSeconds() - created) < 2
                || process.ProcessName.Contains("python", StringComparison.OrdinalIgnoreCase)
                || process.ProcessName.Contains("operonsi", StringComparison.OrdinalIgnoreCase);
        }
        catch (Exception error) when (error is ArgumentException or InvalidOperationException or Win32Exception) { }
        if (!alive) return new(pool, pid, false, "");
        var registry = Path.Combine(pool, "workspaces.json");
        if (File.Exists(registry))
        {
            InstallFiles.NoLinks(registry);
            using var registrations = JsonDocument.Parse(File.ReadAllText(registry));
            foreach (var entry in registrations.RootElement.EnumerateObject())
            {
                if (!entry.Value.TryGetProperty("data_dir", out var data) || data.GetString() is not { Length: > 0 } directory)
                    continue;
                if (!Path.IsPathFullyQualified(directory)) continue;
                try { CheckDataTasks(directory); }
                catch (Exception error) when (error is InvalidOperationException or IOException or JsonException)
                { return new(pool, pid, true, error.Message); }
            }
        }
        return new(pool, pid, false, "");
    }

    internal static void KillTree(int pid)
    {
        try
        {
            using var process = Process.GetProcessById(pid);
            process.Kill(true);
            process.WaitForExit(5000);
        }
        catch (Exception error) when (error is ArgumentException or InvalidOperationException or Win32Exception) { }
    }

    // Forced replacement removes the whole pool directory, including the
    // registration of every workspace, after stopping the pool owner.
    internal static void ClearPool(Action<string> report)
    {
        var pool = PoolDirectory();
        var instance = Path.Combine(pool, "instance.json");
        if (File.Exists(instance))
        {
            try
            {
                using var record = JsonDocument.Parse(File.ReadAllText(instance));
                if (record.RootElement.TryGetProperty("owner", out var owner) &&
                    owner.TryGetProperty("pid", out var pid) && pid.TryGetInt32(out var value))
                    KillTree(value);
            }
            catch (Exception error) when (error is JsonException or InvalidOperationException or IOException) { }
        }
        report("正在删除共享池状态与工作区注册…");
        for (var attempt = 0; ; attempt++)
        {
            try
            {
                if (Directory.Exists(pool)) Directory.Delete(pool, true);
                return;
            }
            catch (Exception error) when ((error is IOException or UnauthorizedAccessException) && attempt < 40)
            { Thread.Sleep(250); }
        }
    }
    private static List<OwnedProcess> Processes(IReadOnlyList<UpgradeTarget> targets)
    {
        var result = new List<OwnedProcess>();
        foreach (var process in Process.GetProcesses())
        {
            using (process)
            try
            {
                var executable = process.MainModule?.FileName;
                if (executable is not null && targets.Any(target => executable.StartsWith(
                        Path.TrimEndingDirectorySeparator(target.Directory) + Path.DirectorySeparatorChar,
                        StringComparison.OrdinalIgnoreCase)))
                    result.Add(new(process.Id, process.StartTime, executable));
            }
            catch (Exception error) when (error is Win32Exception or InvalidOperationException or NotSupportedException)
            { /* Exited/other-account processes cannot be selected or signalled. */ }
        }
        return result;
    }

    private static bool IsHost(OwnedProcess process) => new[] { "OperonSI Studio.exe", "OperonSI Studio.exe" }
        .Contains(Path.GetFileName(process.Executable), StringComparer.OrdinalIgnoreCase);

    internal static void CheckRecordedTasks(string workspace)
    {
        var data = Path.Combine(workspace, ".studio");
        CheckDataTasks(data);
    }

    internal static void CheckDataTasks(string data)
    {
        // Do not use the UI's last-60 history: an older active job may be below it.
        foreach (var kind in new[] { "jobs", "executions" })
        {
            var directory = Path.Combine(data, kind);
            if (!Directory.Exists(directory)) continue;
            InstallFiles.NoLinks(directory);
            foreach (var child in Directory.EnumerateDirectories(directory))
            {
                InstallFiles.NoLinks(child);
                var path = Path.Combine(child, "job.json");
                if (!File.Exists(path)) continue;
                using var document = JsonDocument.Parse(File.ReadAllText(path));
                var job = document.RootElement;
                if (!job.TryGetProperty("status", out var status) || status.GetString() is not
                    ("complete" or "failed" or "cancelled"))
                    throw new InvalidOperationException($"旧版本仍有未结束的任务（{Path.GetFileName(child)}）。请在 OperonSI 中等待完成或停止任务，再点击重新安装。原安装尚未切换。");
            }
        }
        var remote = Path.Combine(data, "remote", "profiles.json");
        if (File.Exists(remote))
        {
            InstallFiles.NoLinks(remote);
            using var document = JsonDocument.Parse(File.ReadAllText(remote));
            var state = document.RootElement;
            var pending = state.TryGetProperty("pending", out var requests) && requests.EnumerateObject().Any();
            // A server that went away leaves its jobs marked interrupted or
            // recovery_required. Nothing is running for them any more, so they
            // must not block replacement forever. A job whose last sync failed is
            // unreachable too: the desktop could not confirm it, and it is already
            // surfaced as a failed sync in the UI.
            static bool Unfinished(JsonElement job)
            {
                if (!job.TryGetProperty("summary", out var summary) ||
                    !summary.TryGetProperty("status", out var status)) return true;
                if (status.GetString() is "complete" or "failed" or "cancelled" or "interrupted" or "recovery_required")
                    return false;
                if (job.TryGetProperty("sync", out var sync) &&
                    sync.TryGetProperty("status", out var syncStatus) &&
                    syncStatus.GetString() == "failed") return false;
                return true;
            }
            var active = state.TryGetProperty("jobs", out var jobs) && jobs.EnumerateObject().Any(job => Unfinished(job.Value));
            if (pending || active) throw new InvalidOperationException("旧版本仍有未结束或待确认的服务器任务。请先在旧窗口核对任务状态，再点击重新安装。");
        }
    }

    private static void CheckPoolWorkspaces(IReadOnlyList<UpgradeTarget> targets, List<OwnedProcess> processes)
    {
        // Older desktop hosts may own a Windows Job Object containing their
        // pool. Protect work accepted from OTHER workspaces before WM_CLOSE too.
        foreach (var home in targets.Select(t => Directory.GetParent(t.Profile)?.Parent?.Parent?.FullName).Distinct())
        {
            if (home is null) continue;
            var pool = Path.Combine(home, ".operonsi", "admission", Environment.MachineName, "managed-pool");
            var instance = Path.Combine(pool, "instance.json");
            if (!File.Exists(instance)) continue;
            InstallFiles.NoLinks(instance);
            using var record = JsonDocument.Parse(File.ReadAllText(instance));
            var owner = record.RootElement.GetProperty("owner");
            var pid = owner.GetProperty("pid").GetInt32();
            var created = owner.GetProperty("created").GetDouble();
            if (!processes.Any(p => p.Id == pid && Math.Abs(new DateTimeOffset(p.Started).ToUnixTimeMilliseconds() / 1000.0 - created) < .1)) continue;
            var registry = Path.Combine(pool, "workspaces.json");
            InstallFiles.NoLinks(registry);
            using var registrations = JsonDocument.Parse(File.ReadAllText(registry));
            foreach (var entry in registrations.RootElement.EnumerateObject())
            {
                var data = entry.Value.GetProperty("data_dir").GetString()!;
                if (!Path.IsPathFullyQualified(data)) throw new InvalidDataException("共享池工作区记录无效，请保留旧安装并检查日志。");
                InstallFiles.NoLinks(data);
                CheckDataTasks(data);
            }
        }
    }

    private static async Task CheckWindow(UpgradeTarget target, CancellationToken token)
    {
        // Old releases have no installer shutdown endpoint. Verify their profile
        // through the existing read-only bootstrap before requesting WM_CLOSE.
        var portFile = Path.Combine(target.Profile, "port.txt");
        if (!File.Exists(portFile) || !int.TryParse(File.ReadAllText(portFile), out var port) || port is < 1 or > 65535)
            throw new InvalidOperationException("旧版 OperonSI 尚未就绪，无法确认任务状态。请关闭旧窗口后点击重新安装。");
        using var http = new HttpClient(new HttpClientHandler { UseProxy = false }) { Timeout = TimeSpan.FromSeconds(8) };
        using var document = JsonDocument.Parse(await http.GetStringAsync($"http://127.0.0.1:{port}/api/bootstrap", token));
        var value = document.RootElement;
        if (!value.GetProperty("desktop").GetBoolean() || !string.Equals(
                Path.GetFullPath(value.GetProperty("storage").GetProperty("profile_dir").GetString()!),
                Path.GetFullPath(target.Profile), StringComparison.OrdinalIgnoreCase))
            throw new InvalidOperationException("旧窗口与安装档案不匹配。请手动关闭旧版 OperonSI 后重试。");
        foreach (var job in value.GetProperty("history").EnumerateArray())
            if (job.GetProperty("status").GetString() is not ("complete" or "failed" or "cancelled"))
                throw new InvalidOperationException("旧版本仍有运行、上传或排队中的任务。请等待完成或在任务管理中停止，再点击重新安装。");
    }

    internal static async Task<InstallUpgrade> Prepare(IReadOnlyList<UpgradeTarget> targets,
        Action<string> report, CancellationToken token, TimeSpan? timeout = null,
        Action? stopAgents = null)
    {
        var session = FreezeStarts(targets);
        try
        {
            var processes = Processes(targets);
            CheckPoolWorkspaces(targets, processes);
            var hosts = processes.Where(IsHost).ToList();
            // Check every affected workspace before closing any window.
            foreach (var target in targets)
            {
                CheckRecordedTasks(target.Workspace);
                if (hosts.Any(p => string.Equals(Path.GetDirectoryName(p.Executable), target.Directory, StringComparison.OrdinalIgnoreCase)))
                    await CheckWindow(target, token);
            }
            foreach (var host in hosts)
            {
                token.ThrowIfCancellationRequested();
                try
                {
                    using var process = Process.GetProcessById(host.Id);
                    if (process.StartTime != host.Started) continue;
                    report($"正在保存草稿并关闭旧版 OperonSI（PID {host.Id}）…");
                    if (!process.CloseMainWindow())
                        throw new IOException($"旧版窗口暂时无法关闭（PID {host.Id}）。请关闭旧窗口后点击重新安装。");
                }
                catch (ArgumentException) { /* Already exited. */ }
            }
            var deadline = Stopwatch.StartNew();
            var limit = timeout ?? TimeSpan.FromSeconds(30);
            var leased = false;
            if (processes.Count > 0) report("正在等待旧版后台和共享池安全退出…");
            while (true)
            {
                token.ThrowIfCancellationRequested();
                processes = Processes(targets);
                if (!leased && !processes.Any(IsHost))
                {
                    foreach (var profile in targets.Select(t => t.Profile).Distinct(StringComparer.OrdinalIgnoreCase))
                        session.leases.Add(new InstallLease("Local\\OperonSIStudio-" + InstallLease.Identity(profile)));
                    leased = true; // Prevent the old shortcuts from reopening during the switch.
                }
                if (leased && stopAgents is not null && processes.Any(p => !IsHost(p)))
                {
                    report("正在停止旧版 MCP / 后台进程…");
                    stopAgents();
                    await Task.Delay(200, token);
                    processes = Processes(targets);
                    if (processes.Count == 0) return session;
                }
                if (leased && processes.Count == 0) return session;
                if (deadline.Elapsed >= limit)
                    throw new IOException("旧版本尚未安全退出，安装未切换。请处理旧窗口中的提示，关闭使用旧版本的 CLI / Agent，或等待后台任务完成后点击重新安装。仍在运行：" +
                        string.Join(", ", processes.Select(p => $"{Path.GetFileName(p.Executable)} (PID {p.Id})")));
                await Task.Delay(300, token);
            }
        }
        catch { session.Dispose(); throw; }
    }

    public void Dispose()
    {
        foreach (var signal in maintenanceEvents) { signal.Reset(); signal.Dispose(); }
        maintenanceEvents.Clear();
        foreach (var lease in leases) lease.Dispose(); leases.Clear();
    }
}
