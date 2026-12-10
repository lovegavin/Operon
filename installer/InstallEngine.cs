using System.Diagnostics;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using System.Text.Json.Nodes;
using Microsoft.Win32;
using System.ComponentModel;

namespace Operon.Setup;

internal sealed record InstallOptions(string InstallDir, string? Payload = null,
    bool Register = true, bool ForceReinstall = false, bool PurgeData = false);
internal sealed record InstallReceipt(string Owner, string Version, string Current, string Profile,
    List<string> Versions, Dictionary<string, string> Shortcuts, string? UninstallKey,
    string? InstallRoot = null);
internal sealed record InstallResult(string Status, string InstallDir, string? Executable, string? Profile,
    string Log, string? Message = null);

// Windows mutexes are thread-owned. Keep acquisition/release on one dedicated
// thread while the async installer awaits I/O on other threads.
internal sealed class InstallLease : IDisposable
{
    private readonly ManualResetEventSlim release = new();
    private readonly Thread thread;
    internal InstallLease(string name)
    {
        using var acquired = new ManualResetEventSlim();
        Exception? error = null;
        thread = new Thread(() => {
            using var mutex = new Mutex(false, name);
            var owned = false;
            try { try { owned = mutex.WaitOne(0); } catch (AbandonedMutexException) { owned = true; }
                if (!owned) throw new InvalidOperationException("Operon 或另一个安装程序正在使用此目录，请关闭后重试。"); }
            catch (Exception e) { error = e; }
            finally { acquired.Set(); }
            if (owned) { release.Wait(); mutex.ReleaseMutex(); }
        }) { IsBackground = true };
        thread.Start(); acquired.Wait();
        if (error is not null) { thread.Join(); release.Dispose(); throw error; }
    }
    public void Dispose() { release.Set(); thread.Join(); release.Dispose(); }
    internal static string Identity(string path) => Convert.ToHexString(SHA256.HashData(
        Encoding.UTF8.GetBytes(Path.GetFullPath(path).ToUpperInvariant())))[..24];
}

internal sealed class InstallEngine
{
    private readonly PayloadSpec spec;
    private readonly string work;
    internal string LogPath { get; }
    private readonly IProgress<InstallProgress> progress;
    private readonly object logGate = new();
    internal InstallEngine(PayloadSpec spec, IProgress<InstallProgress> progress, string? workRoot = null)
    {
        this.spec = spec; this.progress = progress;
        var local = Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData);
        var explicitWork = Environment.GetEnvironmentVariable("OPERON_SETUP_WORK");
        var fallbackRoot = string.IsNullOrWhiteSpace(local)
            ? Path.Combine(Path.GetTempPath(), "OperonSetup")
            : Path.Combine(local, "Operon", "Setup");
        var baseDir = Path.GetFullPath(workRoot ?? (string.IsNullOrWhiteSpace(explicitWork) ? fallbackRoot : explicitWork));
        string CreateWork(string directory)
        {
            InstallFiles.NoLinks(directory);
            Directory.CreateDirectory(directory);
            var attempt = Path.Combine(directory, DateTime.UtcNow.ToString("yyyyMMddTHHmmss") + "-" + Guid.NewGuid().ToString("N")[..8]);
            // An existing base directory may be readable but not writable.
            // Include creation of the actual attempt in the fallback boundary.
            Directory.CreateDirectory(attempt);
            File.WriteAllText(Path.Combine(attempt, "setup.log"), "", Encoding.UTF8);
            return attempt;
        }
        try { work = CreateWork(baseDir); }
        catch (Exception error) when (workRoot is null && error is UnauthorizedAccessException or IOException)
        {
            // Restricted or redirected accounts may deny LocalAppData. Keep
            // installation diagnostics available in the user's writable temp.
            baseDir = Path.Combine(Path.GetTempPath(), "OperonSetup");
            work = CreateWork(baseDir);
        }
        LogPath = Path.Combine(work, "setup.log");
        Log("Operon Setup " + spec.Version + " initialized.");
    }
    private void Log(string line)
    {
        lock (logGate) File.AppendAllText(LogPath, DateTimeOffset.Now.ToString("O") + " " + line + Environment.NewLine, Encoding.UTF8);
    }
    private void Report(string message, int percent) { Log(message); progress.Report(new(message, percent)); }

    private void ReportText(string message) => Report(message, 1);
    internal void Note(string message) => Report(message, 1);

    // 6.0 moved every piece of mutable state below ``data``: the imported
    // library, the interpreters and the workspace survive a version
    // replacement, so the receipt that describes them belongs there too. The
    // application root keeps only the locator and the replaceable versions.
    private static string DataRoot(string root) => Path.Combine(root, "data");

    /// <summary>Workspace is a sibling of the application root (design section 14).</summary>
    private static string WorkspaceRoot(string root)
    {
        var trimmed = root.TrimEnd(Path.DirectorySeparatorChar, Path.AltDirectorySeparatorChar);
        var parent = Path.GetDirectoryName(trimmed);
        return string.IsNullOrEmpty(parent) ? Path.Combine(DataRoot(root), "workspace")
                                            : Path.Combine(parent, "workspace");
    }
    private static string ReceiptPath(string root) => Path.Combine(DataRoot(root), "installation.json");
    private static string LegacyReceiptPath(string root) => Path.Combine(root, "installation.json");
    private static string LocatorPath(string root) => Path.Combine(root, "operon-install.json");

    // A replacement deletes the current receipt before the new version is
    // promoted. Keep the previous one below ``data`` (the only part of the
    // root that survives a replacement) so a failed upgrade can still reuse
    // the profile and report what was installed before.
    private static string ReceiptBackupPath(string root) =>
        Path.Combine(DataRoot(root), ".installation.previous.json");

    private static void BackupReceipt(string root)
    {
        var receipt = File.Exists(ReceiptPath(root)) ? ReceiptPath(root) : LegacyReceiptPath(root);
        if (!File.Exists(receipt)) return;
        var backup = ReceiptBackupPath(root);
        Directory.CreateDirectory(Path.GetDirectoryName(backup)!);
        File.Copy(receipt, backup, true);
    }

    private static void DropReceiptBackup(string root)
    {
        var backup = ReceiptBackupPath(root);
        try { if (File.Exists(backup)) File.Delete(backup); } catch (Exception) { }
    }

    private static void RestoreReceipt(string root)
    {
        var backup = ReceiptBackupPath(root);
        if (!File.Exists(backup) || File.Exists(ReceiptPath(root))) return;
        try { Directory.CreateDirectory(DataRoot(root)); File.Copy(backup, ReceiptPath(root)); } catch (Exception) { }
    }

    // Resolve without modifying anything. Both UI and unattended installation
    // use this policy; ownership validation is repeated under the install lease.
    internal static string ResolveDestination(string selected)
    {
        if (string.IsNullOrWhiteSpace(selected)) throw new ArgumentException("请选择安装目录。");
        var root = Path.TrimEndingDirectorySeparator(Path.GetFullPath(selected.Trim()));
        InstallFiles.NoLinks(root);
        if (File.Exists(root)) throw new IOException("安装位置是文件，请选择文件夹。");
        if (Available(root)) { if (Directory.Exists(root)) ValidateConflict(root); return root; }
        for (int suffix = 1; ; suffix++)
        {
            var child = Path.Combine(root, suffix == 1 ? "Operon" : $"Operon-{suffix}");
            InstallFiles.NoLinks(child);
            if (Available(child)) return child;
        }
    }

    internal static string NamedDestination(string selected)
    {
        if (string.IsNullOrWhiteSpace(selected)) throw new ArgumentException("请选择安装目录。");
        return Path.TrimEndingDirectorySeparator(Path.GetFullPath(selected.Trim()));
    }

    private static void ValidateConflict(string root)
    {
        foreach (var name in new[] { "versions", "workspace", "data" })
        {
            var path = Path.Combine(root, name);
            if (File.Exists(path)) throw new IOException($"安装目录中的 {name} 是文件，请移走后重试。");
        }
        foreach (var name in new[] { "Operon_Uninstall.exe", ".operon-setup.json", "installation.json" })
        {
            var path = Path.Combine(root, name);
            if (Directory.Exists(path)) throw new IOException($"安装目录中的 {name} 是目录，请移走后重试。");
        }
    }

    private static bool Available(string root)
    {
        if (File.Exists(root)) return false;
        if (!Directory.Exists(root) || !Directory.EnumerateFileSystemEntries(root).Any()) return true;
        // A tree that already looks like an Operon installation is upgraded in
        // place; only an unrelated, non-empty directory is pushed into a child
        // folder (which used to create <root>/Operon/Operon during recovery).
        foreach (var operonMarker in new[] { "versions", "runtime", "workspace", "environments", "data" })
            if (Directory.Exists(Path.Combine(root, operonMarker)) && OwnedReceipt(root)) return true;
        bool Owned(string path)
        {
            if (!File.Exists(path)) return false;
            using var value = JsonDocument.Parse(File.ReadAllText(path));
            return value.RootElement.ValueKind == JsonValueKind.Object &&
                value.RootElement.TryGetProperty("owner", out var owner) &&
                owner.ValueKind == JsonValueKind.String && owner.GetString() == InstallFiles.Owner;
        }
        bool marker;
        try { marker = Owned(Path.Combine(root, ".operon-setup.json")); }
        catch (JsonException) { marker = false; }
        bool receipt;
        try { receipt = Owned(ReceiptPath(root)) || Owned(LegacyReceiptPath(root)); }
        catch (JsonException) when (!marker) { return false; }
        if (!marker && !receipt) return false;
        ReadReceipt(root); // Corrupt owned receipts never become an overwrite request.
        return true;
    }

    private static InstallReceipt? ReadReceipt(string root)
    {
        InstallFiles.NoLinks(root);
        if (!Directory.Exists(root)) return null;
        var file = File.Exists(ReceiptPath(root)) ? ReceiptPath(root) : LegacyReceiptPath(root);
        if (!File.Exists(file))
        {
            // A foreign/non-empty directory is not ours. Installation may
            // coexist with unrelated files; cleanup only removes owned files.
            return null;
        }
        InstallReceipt? receipt;
        try
        {
            receipt = ReadReceiptFile(file);
        }
        catch (Exception error) when (file == ReceiptPath(root) && File.Exists(LegacyReceiptPath(root)))
        {
            // A corrupt stable receipt must not block the installer while the
            // previous layout still holds a complete, valid receipt.
            Console.Error.WriteLine("Stable receipt unreadable; using the previous receipt: " + error.Message);
            file = LegacyReceiptPath(root);
            receipt = ReadReceiptFile(file);
        }
        if (receipt?.Owner != InstallFiles.Owner || !receipt.Versions.Contains(receipt.Current))
            throw new InvalidDataException("安装记录无效，请保留此目录并选择新的安装位置。");
        if (receipt.InstallRoot is not null &&
            !string.Equals(Path.GetFullPath(receipt.InstallRoot).TrimEnd(Path.DirectorySeparatorChar),
                root.TrimEnd(Path.DirectorySeparatorChar), StringComparison.OrdinalIgnoreCase))
            throw new InvalidDataException("安装记录中的根目录与当前目录不一致，请从原安装目录卸载。");
        foreach (var item in receipt.Versions)
        {
            var path = InstallFiles.Inside(root, item);
            if (Path.GetDirectoryName(path) != Path.Combine(root, "versions")) throw new InvalidDataException("安装记录包含无效版本目录。");
        }
        return receipt;
    }

    private static InstallReceipt? ReadReceiptFile(string file) =>
        JsonSerializer.Deserialize<InstallReceipt>(File.ReadAllText(file), InstallFiles.Json);

    private static bool OwnedJson(string path)
    {
        try
        {
            if (!File.Exists(path)) return false;
            using var value = JsonDocument.Parse(File.ReadAllText(path));
            return value.RootElement.ValueKind == JsonValueKind.Object &&
                value.RootElement.TryGetProperty("owner", out var owner) &&
                owner.ValueKind == JsonValueKind.String && owner.GetString() == InstallFiles.Owner;
        }
        catch (Exception) { return false; }
    }

    private static bool OwnedReceipt(string root)
    {
        try
        {
            var file = File.Exists(ReceiptPath(root)) ? ReceiptPath(root) : LegacyReceiptPath(root);
            if (!File.Exists(file)) return false;
            var receipt = JsonSerializer.Deserialize<InstallReceipt>(File.ReadAllText(file), InstallFiles.Json);
            return receipt?.Owner == InstallFiles.Owner;
        }
        catch (Exception) { return false; }
    }

    internal bool HasManagedArtifacts(string root)
    {
        if (!Directory.Exists(root)) return false;
        if (OwnedJson(Path.Combine(root, ".operon-setup.json")) || OwnedReceipt(root)) return true;
        var versions = Path.Combine(root, "versions");
        if (!Directory.Exists(versions)) return false;
        foreach (var directory in Directory.EnumerateDirectories(versions))
            if (OwnedJson(Path.Combine(directory, ".operon-install.json"))) return true;
        return false;
    }

    private async Task<JsonElement> Inspect(string code, CancellationToken token)
    {
        var report = Path.Combine(work, "inspection.json");
        var start = new ProcessStartInfo(InstallFiles.Inside(code, "runtime/python/python.exe")) {
            WorkingDirectory = code, UseShellExecute = false, CreateNoWindow = true,
            RedirectStandardOutput = true, RedirectStandardError = true, RedirectStandardInput = true,
            StandardOutputEncoding = Encoding.UTF8, StandardErrorEncoding = Encoding.UTF8
        };
        foreach (var arg in new[] { "-I", "-X", "utf8", "-B", "-u", InstallFiles.Inside(code, "scripts/install_maintenance.py"), "--trace-stalls" }) start.ArgumentList.Add(arg);
        Operon.Desktop.IsolatedEnvironment.Configure(start, code);
        start.Environment["PYTHONUTF8"] = "1"; start.Environment["PYTHONIOENCODING"] = "utf-8";
        start.Environment["PYTHONDONTWRITEBYTECODE"] = "1";
        start.Environment["MPLCONFIGDIR"] = Path.Combine(work, "matplotlib");
        using var lifetime = new Operon.Desktop.ProcessLifetime();
        using var child = Process.Start(start) ?? throw new IOException("无法启动内置运行环境。");
        try { lifetime.Attach(child); } catch { child.Kill(true); throw; }
        child.StandardInput.Close();
        var output = child.StandardOutput.ReadToEndAsync();
        async Task DrainErrors()
        {
            while (await child.StandardError.ReadLineAsync() is { } line) Log("Runtime: " + line);
        }
        var errors = DrainErrors();
        try { await child.WaitForExitAsync(token).WaitAsync(TimeSpan.FromMinutes(10), token); }
        catch
        {
            if (!child.HasExited) child.Kill(true);
            await child.WaitForExitAsync();
            try { await Task.WhenAll(output, errors).WaitAsync(TimeSpan.FromSeconds(5)); }
            catch (TimeoutException) { Log("Runtime diagnostics pipe did not close after cancellation."); }
            throw;
        }
        await errors;
        var result = PersistInspection(await output, report);
        Log("inspect: " + result.GetProperty("status").GetString());
        if (child.ExitCode != 0 || result.GetProperty("status").GetString() == "blocked")
        {
            var details = result.GetProperty("issues").EnumerateArray().Select(e => e.GetProperty("message").GetString());
            var message = string.Join(Environment.NewLine, details);
            Log(message); throw new InvalidOperationException(message);
        }
        return result;
    }

    internal static JsonElement PersistInspection(string output, string report)
    {
        try
        {
            using var data = JsonDocument.Parse(output);
            var value = data.RootElement;
            if (value.ValueKind != JsonValueKind.Object ||
                !value.TryGetProperty("schema_version", out var schema) || schema.ValueKind != JsonValueKind.Number || !schema.TryGetInt32(out var version) || version != 1 ||
                !value.TryGetProperty("status", out var status) || status.ValueKind != JsonValueKind.String ||
                status.GetString() is not ("ready" or "blocked"))
                throw new InvalidDataException("运行环境检查返回了无效报告，详情见安装日志。");
            var result = value.Clone();
            InstallFiles.AtomicJson(report, result);
            return result;
        }
        catch (JsonException error)
        {
            throw new InvalidDataException("运行环境检查未返回有效报告，详情见安装日志。", error);
        }
    }

    internal sealed class PoolBusyException(string message) : Exception(message);

    internal static InstallUpgrade.PoolState? InspectPool() => InstallUpgrade.InspectPool();

    // Updating never keeps an old version around: every connection is closed,
    // the shared pool is emptied, and the previous install is deleted first.
    private void PrepareReplacement(string root, InstallReceipt? old, bool legacy, bool force, Action<string> report)
    {
        BackupReceipt(root);
        if (!legacy)
        {
            // 2.5: a running tree keeps its files, endpoints and pool tasks.
            return;
        }
        report("正在断开旧版本的全部连接…");
        if (old is not null) DisconnectAgents(old.Profile);
        else DisconnectAgents(null, everything: true);
        foreach (var target in UpgradeTargets(root))
            try { DisconnectAgents(target.Profile); }
            catch (Exception error) { Log("Disconnect " + target.Profile + ": " + error.Message); }
        report("正在停止旧版本的 MCP / 后台进程…");
        var agents = TerminateAgents(root);
        if (agents > 0) Log("Stopped " + agents + " MCP/backend process(es) before replacing files.");
        report("正在清理被替换版本遗留的进程…");
        var orphans = TerminateOrphanAgents();
        if (orphans > 0) Log("Stopped " + orphans + " orphaned agent process(es) with removed code roots.");
        var pool = InstallUpgrade.InspectPool();
        if (pool is { Busy: true } && !force)
            throw new PoolBusyException(pool.Reason + " 如需立即更新，请勾选“强制重装”，安装程序将停止共享池中的任务并清空池状态。");
        if (pool is not null)
        {
            report("正在清空共享池…");
            InstallUpgrade.ClearPool(report);
        }
        // An in-place upgrade keeps the previous version tree until the new one
        // has been staged, verified and committed; destroying it first would make
        // every later failure unrecoverable. A 5.x tree has no stable receipt, but
        // its version trees, locator and junction are still owned installation
        // state, so it is kept the same way and swept after the commit.
        TerminateManagedProcesses(root);
    }

    private static IReadOnlyList<UpgradeTarget> UpgradeTargets(string root)
    {
        var receipt = ReadReceipt(root);
        return receipt is null ? [] : InstallUpgrade.Targets(root, receipt);
    }

    internal async Task<InstallResult> Install(InstallOptions options, CancellationToken token)
    {
        string root = ResolveDestination(options.InstallDir);
        var requestedRoot = NamedDestination(options.InstallDir);
        if (!string.Equals(root, requestedRoot, StringComparison.OrdinalIgnoreCase))
            ReportText($"提示：{requestedRoot} 已有其他内容，本次安装到 {root}。");
        using var installLease = new InstallLease("Local\\OperonSetup-" + InstallLease.Identity(root));
        InstallFiles.NoLinks(root);
        var old = ReadReceipt(root);
        if (old is null)
        {
            var backup = ReceiptBackupPath(root);
            if (File.Exists(backup))
                try { old = JsonSerializer.Deserialize<InstallReceipt>(File.ReadAllText(backup)); }
                catch (Exception error) { Log("Receipt backup ignored: " + error.Message); }
        }
        var previousProfile = old?.Profile;
        var previousRelative = old?.Current;
        var previousCurrent = CurrentTarget(root);
        using var restartGuard = InstallUpgrade.FreezeStarts(old is null ? [] : InstallUpgrade.Targets(root, old));
        string? stage = null, installed = null, resolvedProfile = null;
        InstallLease? profileLease = null;
        var priorLinks = new Dictionary<string, byte[]?>();
        string? registrationKey = null;
        Dictionary<string, (object Value, RegistryValueKind Kind)>? priorRegistration = null;
        string? savedUninstaller = null;
        bool wroteUninstaller = false;
        // Capture the locator before any failure-prone step. A failed reinstall
        // must restore the identity of the installation that is still on disk.
        byte[]? previousLocator = File.Exists(LocatorPath(root)) ? File.ReadAllBytes(LocatorPath(root)) : null;
        var committed = false;
        var workspaceMoved = false;
        string? workspaceOrigin = null;
        try
        {
            var previousTreeRelative = old?.Current;
            var hadPrevious = old is not null || LooksLikeOperonRoot(root) || HasManagedArtifacts(root);
            // Design 2.5: installing or upgrading adds a tree; running trees are
            // never stopped. Only a pre-6.0 root without a receipt must be quiesced
            // while its legacy application files are migrated and swept.
            var legacyRoot = old is null && hadPrevious;
            if (hadPrevious)
            {
                Report(legacyRoot ? "正在迁移旧版本…" : "正在登记新版本…", 1);
                PrepareReplacement(root, old, legacyRoot, options.ForceReinstall, ReportText);

                Fault("after-prepare");
            }
            var cache = Path.Combine(Path.GetDirectoryName(work)!, "cache");
            var cached = InstallFiles.Inside(cache, spec.Sha256 + ".zip");
            bool reuseCache = options.Payload is not null || (File.Exists(cached) &&
                new FileInfo(cached).Length == spec.Bytes && InstallFiles.Hash(cached) == spec.Sha256);
            var drive = new DriveInfo(Path.GetPathRoot(root)!);
            var cacheDrive = new DriveInfo(Path.GetPathRoot(cache)!);
            bool sameDrive = string.Equals(drive.Name, cacheDrive.Name, StringComparison.OrdinalIgnoreCase);
            long required = InstallFiles.RequiredInstallBytes(spec, InstallFiles.ClusterBytes(root));
            if (!reuseCache && sameDrive) required += spec.Bytes;
            if (drive.AvailableFreeSpace < required)
                throw new IOException($"安装盘空间不足，需要约 {required / 1073741824.0:F1} GiB 可用空间。");
            if (!reuseCache && !sameDrive && cacheDrive.AvailableFreeSpace < spec.Bytes + 128L * 1024 * 1024)
                throw new IOException("安装缓存所在磁盘空间不足，请释放空间后重试。");
            Report("准备安装 Operon " + spec.Version, 0);
            var payload = await InstallFiles.MaterializePayload(spec, cache, options.Payload, progress, token);
            Directory.CreateDirectory(root);
            InstallFiles.AtomicJson(Path.Combine(root, ".operon-setup.json"), new { owner = InstallFiles.Owner });
            // Stable data lives outside the replaceable version trees. Create the
            // empty roots before any migration so the first version starts with a
            // complete layout even when there is nothing to migrate.
            foreach (var name in new[] { "data", "data/library", "data/environments" })
                Directory.CreateDirectory(Path.Combine(root, name.Replace('/', Path.DirectorySeparatorChar)));
            Directory.CreateDirectory(WorkspaceRoot(root));
            var versions = Path.Combine(root, "versions"); Directory.CreateDirectory(versions);
            stage = Path.Combine(versions, ".install-" + Guid.NewGuid().ToString("N")); Directory.CreateDirectory(stage);
            InstallFiles.AtomicJson(Path.Combine(stage, ".operon-install.json"), new { owner = InstallFiles.Owner, version = spec.Version });
            await InstallFiles.Extract(payload, stage, spec, progress, token);
            Report("正在核对已安装文件…", 76); InstallFiles.VerifyPackage(stage, spec, token);
            // An in-app update must keep the existing profile: jobs, settings and the
            // workspace live there. Only a fresh install mints a new identity.
            var reuseProfile = !string.IsNullOrWhiteSpace(previousProfile) && Directory.Exists(previousProfile);
            var profileId = reuseProfile ? Path.GetFileName(previousProfile!) : Guid.NewGuid().ToString("N");
            var home = Environment.GetEnvironmentVariable("USERPROFILE");
            if (string.IsNullOrWhiteSpace(home)) home = Environment.GetFolderPath(Environment.SpecialFolder.UserProfile);
            if (reuseProfile)
                home = new DirectoryInfo(previousProfile!).Parent?.Parent?.Parent?.FullName ?? home;
            FaultProfile(previousProfile);
            var installUuid = Guid.NewGuid().ToString("N");
            // The locator names the application root, not a version tree: it must
            // stay readable while a version is being replaced. The workspace is
            // derived from the stable root, so it is deliberately absent here.
            var locator = LocatorPath(root);
            InstallFiles.AtomicJson(locator,
                new { schema_version = 1, isolated = true, profile_id = profileId, product = "Operon",
                      workspace = WorkspaceRoot(root),
                      home = string.IsNullOrWhiteSpace(home) ? null : home });
            // The installed version marker must stay self-describing: maintenance
            // leases and uninstall resolve the profile identity from it whenever the
            // receipt is stale. Extraction only knew the owner and version.
            InstallFiles.AtomicJson(Path.Combine(stage, ".operon-install.json"),
                new { owner = InstallFiles.Owner, version = spec.Version, profile_id = profileId,
                      install_uuid = installUuid, workspace = WorkspaceRoot(root),
                      home = string.IsNullOrWhiteSpace(home) ? null : home });
            Report("正在验证独立运行环境…", 82);
            var inspection = await Inspect(stage, token);
            resolvedProfile = inspection.GetProperty("profile").GetProperty("profile_dir").GetString()
                ?? throw new InvalidDataException("用户档案路径无效。");
            if ((resolvedProfile.TrimEnd('\\') + "\\").StartsWith(root + "\\", StringComparison.OrdinalIgnoreCase))
                throw new InvalidOperationException("用户档案必须位于安装目录之外，以便升级和卸载时保留。");
            profileLease = null; // 2.5: no host-wide instance lease; sandbox lease is per sandbox
            token.ThrowIfCancellationRequested();
            // A fresh profile is never populated from an old registry or target; an
            // update legitimately reuses the profile the previous version owned.
            if (Directory.Exists(resolvedProfile) && !reuseProfile)
            {
                // A previous attempt may have created this exact profile before it
                // failed; adopting it keeps the workspace, jobs and settings that
                // already point at it instead of refusing every retry.
                // The directory is the app-owned profile for this machine. A failed
                // attempt may have left state, cache or logs in it; adopting keeps the
                // workspace, jobs and settings that already point at it.
                Log("Adopting the existing profile: " + resolvedProfile);
            }
            // Migrate interpreters only after the new tree is staged, extracted and
            // verified: a failure here must leave the previous installation fully
            // usable, and MergeTree journals every move so a partial migration is
            // rolled back before this method throws.
            if (hadPrevious)
            {
                if (!MigrateLibrary(root))
                    throw new InvalidDataException("稳定库迁移失败，旧版本保持完整可用。详情见安装日志。");
            if (!MigrateWorkspace(root, out workspaceMoved, ref workspaceOrigin))
                    throw new InvalidDataException("工作区迁移失败，旧版本保持完整可用。详情见安装日志。");
                if (!MigrateEnvironments(root))
                    throw new InvalidDataException("环境迁移失败，已回滚本次迁移，旧版本保持完整可用。详情见安装日志。");
            }
            Report("正在启用独立安装…", 90);
            // The directory suffix is the build identity: deriving it from the payload
            // checksum keeps the same binary reproducible on every machine instead of
            // inventing a new identity per install (local/remote build mismatches).
            var relative = "versions/" + spec.Version + "-" + TreeFingerprint(root, installUuid);
            installed = InstallFiles.Inside(root, relative);
            var sameBuild = old is not null && Directory.Exists(installed)
                && string.Equals(old.Current.Replace('\\', '/'), relative, StringComparison.OrdinalIgnoreCase);
            if (sameBuild)
            {
                // Re-running the same payload used to fail with "安装目标已存在":
                // a completed install has to stay usable, and the upgrade resume
                // path relies on the retry being a no-op instead of an error.
                Log("相同版本已安装，复用现有版本目录。");
                try { InstallFiles.DeleteOwnedStage(Path.Combine(root, "versions"), stage); stage = null; }
                catch (Exception error) { Log("Stage retained: " + error.Message); }
            }
            else
            {
                if (Directory.Exists(installed))
                {
                    // A previous attempt promoted this tree but died before the
                    // receipt was written; nothing records it as installed, so it
                    // is not a runnable version. Replace it with the verified stage.
                    Log("清理上次未完成的版本目录: " + relative);
                    try { TerminateAgents(installed); } catch (Exception error) { Log("Stop staged agents: " + error.Message); }
                    try { TerminateManagedProcesses(installed, strict: false); } catch (Exception error) { Log("Stop staged processes: " + error.Message); }
                    for (var attempt = 0; ; attempt++)
                    {
                        try { ClearReadOnly(installed); Directory.Delete(installed, true); break; }
                        catch (Exception error) when (attempt < 5) { Log("Unfinished version retained: " + error.Message); Thread.Sleep(1000); }
                    }
                }
                await InstallFiles.PromoteStage(stage, installed, token, Log); stage = null;
            }
            Fault("before-current");
            PointCurrent(root, relative);
            WriteLaunchers(root, relative);
            var shortcuts = new Dictionary<string, string>();
            if (options.Register)
            {
                Report("正在创建快捷方式…", 96);
                var desktopFolder = Environment.GetFolderPath(Environment.SpecialFolder.DesktopDirectory);
                var programsRoot = Environment.GetFolderPath(Environment.SpecialFolder.Programs);
                var shortcutFolders = new[]
                {
                    string.IsNullOrWhiteSpace(desktopFolder) ? "" : desktopFolder,
                    string.IsNullOrWhiteSpace(programsRoot) ? "" : Path.Combine(programsRoot, "Operon"),
                };
                foreach (var raw in shortcutFolders)
                {
                    // A service/headless account may expose no Desktop/Programs folder;
                    // skipping is safer than failing the whole install late.
                    if (string.IsNullOrWhiteSpace(raw)) continue;
                    var folder = raw;
                    InstallFiles.NoLinks(folder);
                    Directory.CreateDirectory(folder);
                    var link = Path.Combine(folder, "Operon Studio.lnk");
                    priorLinks[link] = File.Exists(link) ? File.ReadAllBytes(link) : null;
                    CreateShortcut(link, Path.Combine(installed, "Operon Studio.exe"), resolvedProfile);
                    shortcuts[link] = InstallFiles.Hash(link);
                }
                RepairPinnedShortcut(installed, resolvedProfile);
                var uninstall = Path.Combine(root, "Operon_Uninstall.exe");
                if (File.Exists(uninstall)) { savedUninstaller = Path.Combine(work, "previous-uninstaller.exe"); File.Copy(uninstall, savedUninstaller); }
                SaveUninstaller(uninstall);
                wroteUninstaller = true;
                registrationKey = @"Software\Microsoft\Windows\CurrentVersion\Uninstall\OperonStudio-" + InstallLease.Identity(root);
                using (var previous = Registry.CurrentUser.OpenSubKey(registrationKey))
                    if (previous is not null) priorRegistration = previous.GetValueNames().ToDictionary(k => k,
                        k => (previous.GetValue(k, null, RegistryValueOptions.DoNotExpandEnvironmentNames)!, previous.GetValueKind(k)));
                using var key = Registry.CurrentUser.CreateSubKey(registrationKey);
                key.SetValue("DisplayName", "Operon Studio"); key.SetValue("DisplayVersion", spec.Version);
                key.SetValue("Publisher", "Operon contributors"); key.SetValue("InstallLocation", root);
                key.SetValue("DisplayIcon", Path.Combine(installed, "Operon Studio.exe"));
                key.SetValue("UninstallString", $"\"{uninstall}\" --uninstall --install-dir \"{root}\"");
                key.SetValue("NoModify", 1, RegistryValueKind.DWord); key.SetValue("NoRepair", 1, RegistryValueKind.DWord);
            }
            var allVersions = old?.Versions.ToList() ?? [];
            if (old?.Current is { } lastTreeRelative && !allVersions.Contains(lastTreeRelative!))
                allVersions.Add(lastTreeRelative);
            allVersions.Add(relative);
            var receipt = new InstallReceipt(InstallFiles.Owner, spec.Version, relative, resolvedProfile, allVersions, shortcuts, registrationKey, root);
            InstallFiles.AtomicJson(ReceiptPath(root), receipt); committed = true; DropReceiptBackup(root);
            // The 6.0 receipt lives in the stable data root; a 5.x receipt next to the
            // application code is stale now and would make the update flow read the old
            // version. Keep the new receipt only.
            try { if (File.Exists(LegacyReceiptPath(root))) File.Delete(LegacyReceiptPath(root)); }
            catch (Exception error) { Log("Legacy receipt retained: " + error.Message); }
            // Design 2.5: every install/update adds a tree and switches `current`.
            // The replaced tree becomes `retired`, stays runnable and is never
            // deleted here; only an explicit `tree forget --delete` removes it.
            RegisterTree(root, relative, spec, installUuid, previousTreeRelative);
            if (old is null)
                try { RemoveLegacyApplicationFiles(root); }
                catch (Exception error) { Log("Legacy layout cleanup: " + error.Message); }
            Report("安装完成", 100);
            return new("installed", root, Path.Combine(installed, "Operon Studio.exe"), resolvedProfile, LogPath);
        }
        catch (Exception error)
        {
            Log(error.ToString());
            RestoreReceipt(root);
            try
            {
                if (previousLocator is null) { if (File.Exists(LocatorPath(root))) File.Delete(LocatorPath(root)); }
                else File.WriteAllBytes(LocatorPath(root), previousLocator);
            }
            catch (Exception e) { Log("Locator restore: " + e.Message); }
            // If current already points at the uncommitted tree, put it back on
            // the previous version before the cleanup below deletes that tree.
            if (!committed && installed is not null && (previousRelative is not null || previousCurrent is not null))
            {
                try
                {
                    var linkTarget = new DirectoryInfo(Path.Combine(root, "current")).ResolveLinkTarget(true)?.FullName;
                    if (string.Equals(linkTarget?.TrimEnd('\\'), installed.TrimEnd('\\'), StringComparison.OrdinalIgnoreCase))
                    {
                        if (previousRelative is not null) PointCurrent(root, previousRelative);
                        else if (previousCurrent is not null) PointCurrent(root, Path.GetRelativePath(root, previousCurrent));
                    }
                }
                catch (Exception e) { Log("Current restore: " + e.Message); }
            }
            if (!committed)
            {
                // A whole-directory workspace move happens before promotion. Put it
                // back so the still-current previous version keeps its workspace.
                if (workspaceMoved)
                {
                    try
                    {
                        var moved = WorkspaceRoot(root);
                        var original = workspaceOrigin ?? Path.Combine(root, "workspace");
                        if (Directory.Exists(moved) && !Directory.Exists(original)) Directory.Move(moved, original);
                    }
                    catch (Exception e) { Log("Workspace restore: " + e.Message); }
                }
                foreach (var (path, content) in priorLinks)
                    try { if (content is null) File.Delete(path); else File.WriteAllBytes(path, content); } catch (Exception e) { Log("Shortcut restore: " + e.Message); }
                if (registrationKey is not null)
                    try {
                        Registry.CurrentUser.DeleteSubKeyTree(registrationKey, false);
                        if (priorRegistration is not null) { using var key = Registry.CurrentUser.CreateSubKey(registrationKey);
                            foreach (var (name, value) in priorRegistration) key.SetValue(name, value.Value, value.Kind); }
                    } catch (Exception e) { Log("Registration restore: " + e.Message); }
                if (wroteUninstaller)
                    try { var target = Path.Combine(root, "Operon_Uninstall.exe");
                        if (savedUninstaller is not null) File.Copy(savedUninstaller, target, true); else File.Delete(target);
                    } catch (Exception e) { Log("Uninstaller restore: " + e.Message); }
                foreach (var candidate in new[] { stage, installed }.Where(p => p is not null))
                    try { InstallFiles.DeleteOwnedStage(Path.Combine(root, "versions"), candidate!); } catch (Exception e) { Log("Stage retained: " + e.Message); }
            }
            throw;
        }
        finally { profileLease?.Dispose(); }
    }

    private void RepairPinnedShortcut(string installed, string profile)
    {
        try
        {
            var pinned = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.ApplicationData),
                "Microsoft", "Internet Explorer", "Quick Launch", "User Pinned", "TaskBar");
            var link = Path.Combine(pinned, "Operon Studio.lnk");
            if (!File.Exists(link)) return;
            CreateShortcut(link, Path.Combine(installed, "Operon Studio.exe"), profile);
        }
        catch (Exception e) { Log("Taskbar shortcut repair: " + e.Message); }
    }

    private static void RemoveLink(string path)
    {
        try
        {
            if (!Directory.Exists(path) && !File.Exists(path)) return;
            var start = new ProcessStartInfo("cmd.exe", "/c rmdir \"" + path + "\"")
            {
                CreateNoWindow = true,
                UseShellExecute = false,
                RedirectStandardOutput = true,
                RedirectStandardError = true,
            };
            using var process = Process.Start(start);
            process?.WaitForExit(15000);
        }
        catch { }
    }

    private static string? CurrentTarget(string root)
    {
        try
        {
            var target = new DirectoryInfo(Path.Combine(root, "current")).ResolveLinkTarget(true);
            return target is { Exists: true } ? target.FullName : null;
        }
        catch (Exception) { return null; }
    }

    private static void PointCurrent(string root, string relative)
    {
        var link = Path.Combine(root, "current");
        var target = Path.Combine(root, relative.Replace('/', Path.DirectorySeparatorChar));
        if (!Directory.Exists(target))
            throw new DirectoryNotFoundException("新版本目录不存在，无法切换 current：" + target);
        RemoveLink(link);
        var start = new ProcessStartInfo("cmd.exe", "/c mklink /J \"" + link + "\" \"" + target + "\"")
        {
            CreateNoWindow = true,
            UseShellExecute = false,
            RedirectStandardOutput = true,
            RedirectStandardError = true,
        };
        using var process = Process.Start(start)
            ?? throw new InvalidOperationException("无法启动 mklink 来切换 current。");
        process.WaitForExit(15000);
        if (process.ExitCode != 0)
            throw new IOException("切换 current 失败：" + process.StandardError.ReadToEnd().Trim());
        var actual = new DirectoryInfo(link).ResolveLinkTarget(true)?.FullName;
        if (!string.Equals(actual?.TrimEnd('\\'), target.TrimEnd('\\'), StringComparison.OrdinalIgnoreCase))
            throw new IOException("current 没有指向新版本：" + (actual ?? "<missing>"));
    }


    /// <summary>
    /// Test-only fault injection used by scripts/desktop_fault_harness.py. A hard
    /// process exit simulates a killed installer; it must leave the previous tree
    /// and the current junction untouched so the old application still runs.
    /// </summary>
    private void Fault(string point)
    {
        var injected = Environment.GetEnvironmentVariable("OPERON_SETUP_FAULT");
        if (!string.Equals(injected, point, StringComparison.OrdinalIgnoreCase)) return;
        Log("Injected installer fault: " + point);
        Environment.Exit(string.Equals(point, "after-prepare", StringComparison.OrdinalIgnoreCase) ? 97 : 98);
    }

    /// <summary>
    /// Test-only fault injection for F3 (profile rebuild): the profile directory is
    /// renamed after identity reuse is decided. A robust installer must recreate a
    /// usable profile instead of failing the whole upgrade.
    /// </summary>
    private void FaultProfile(string? profile)
    {
        if (!string.Equals(Environment.GetEnvironmentVariable("OPERON_SETUP_FAULT_PROFILE"), "rename", StringComparison.OrdinalIgnoreCase)) return;
        if (string.IsNullOrWhiteSpace(profile) || !Directory.Exists(profile)) return;
        var moved = profile + ".fault-renamed-" + Guid.NewGuid().ToString("N");
        Directory.Move(profile, moved);
        Log("Injected profile rename: " + moved);
    }

    internal static void WriteLaunchers(string root, string relative)
    {
        var bin = Path.Combine(root, "bin");
        Directory.CreateDirectory(bin);
        // Keep the batch files ASCII-only and resolve the version tree relative to
        // the launcher.  An absolute path breaks when the user profile contains
        // non-ASCII characters and cmd.exe decodes the file with a legacy codepage.
        var version = relative.Replace('/', '\\');
        File.WriteAllText(Path.Combine(bin, "python.cmd"),
            "@echo off\r\n\"%~dp0..\\" + version + "\\runtime\\python\\python.exe\" %*\r\n");
        File.WriteAllText(Path.Combine(bin, "operon.cmd"),
            "@echo off\r\n\"%~dp0..\\" + version + "\\runtime\\python\\python.exe\" -I -m operon %*\r\n");
        File.WriteAllText(Path.Combine(bin, "operon-studio.cmd"),
            "@echo off\r\nstart \"\" \"%~dp0..\\" + version + "\\Operon Studio.exe\"\r\n");
    }

    private static void CreateShortcut(string path, string executable, string profile)
    {
        var type = Type.GetTypeFromProgID("WScript.Shell") ?? throw new NotSupportedException("无法创建 Windows 快捷方式。");
        dynamic shell = Activator.CreateInstance(type)!;
        try {
            dynamic shortcut = shell.CreateShortcut(path);
            try { shortcut.TargetPath = executable; shortcut.Arguments = $"--profile-dir \"{profile}\"";
                shortcut.IconLocation = executable + ",0";
                shortcut.WorkingDirectory = Path.GetDirectoryName(executable); shortcut.Description = "Operon Studio"; shortcut.Save(); }
            finally { System.Runtime.InteropServices.Marshal.FinalReleaseComObject(shortcut); }
        } finally { System.Runtime.InteropServices.Marshal.FinalReleaseComObject(shell); }
    }

    private static void SaveUninstaller(string destination)
    {
        // Copy just the self-contained program, not the large appended payload.
        using var source = File.OpenRead(Environment.ProcessPath!);
        source.Seek(-32, SeekOrigin.End); byte[] footer = new byte[32]; source.ReadExactly(footer);
        if (!footer.AsSpan(0, InstallFiles.FooterMagic.Length).SequenceEqual(InstallFiles.FooterMagic)) throw new InvalidDataException("安装包缺少卸载组件。");
        long length = BitConverter.ToInt64(footer, 16); source.Position = 0;
        var temporary = destination + ".tmp-" + Guid.NewGuid().ToString("N");
        try {
            using (var output = File.Create(temporary)) {
                byte[] buffer = new byte[1024 * 1024]; long copied = 0;
                while (copied < length) { int n = source.Read(buffer,0,(int)Math.Min(buffer.Length,length-copied));
                    if (n == 0) throw new EndOfStreamException(); output.Write(buffer,0,n); copied += n; }
            }
            File.Move(temporary, destination, true);
        } finally { if (File.Exists(temporary)) File.Delete(temporary); }
    }

    internal InstallResult Uninstall(string installDir, bool purgeData = false)
    {
        string root = Path.GetFullPath(installDir).TrimEnd(Path.DirectorySeparatorChar);
        // A running host or backend keeps files open and also holds the profile
        // lease. End only processes that live under this installation, before
        // the lease is requested, so a full uninstall can actually finish.
        var receipt = ReadReceipt(root);
        if (receipt is null) return UninstallManagedOnly(root);
        using var lease = new InstallLease("Local\\OperonSetup-" + InstallLease.Identity(root));
        var targets = InstallUpgrade.Targets(root, receipt);
        using var upgrade = InstallUpgrade.Prepare(targets, message => Report(message, 5),
            CancellationToken.None, stopAgents: () => {
                var invoking = TreeRelative(root, installDir);
                if (!string.IsNullOrEmpty(invoking)) {
                    var treePath = Path.Combine(root, "versions", invoking);
                    if (Directory.Exists(treePath)) TerminateManagedProcesses(treePath, strict: false);
                }
            }).GetAwaiter().GetResult();
        var orphans = TerminateOrphanAgents();
        if (orphans > 0) Log("Stopped " + orphans + " orphaned agent process(es) with removed code roots.");
        Report("正在卸载软件；用户档案和分析数据会保留…", 0);
        var expectedKey = @"Software\Microsoft\Windows\CurrentVersion\Uninstall\OperonStudio-" + InstallLease.Identity(root);
        if (receipt.UninstallKey is not null && receipt.UninstallKey != expectedKey) throw new InvalidDataException("卸载注册信息无效。");
        var allowedLinks = new[] { Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.DesktopDirectory), "Operon Studio.lnk"),
            Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.Programs), "Operon", "Operon Studio.lnk") };
        foreach (var path in receipt.Shortcuts.Keys) {
            if (!allowedLinks.Contains(path, StringComparer.OrdinalIgnoreCase)) throw new InvalidDataException("快捷方式记录无效。");
            InstallFiles.NoLinks(path);
        }
        // Agents of a version without the maintenance gate can be respawned by
        // their client while we hold the directory; 5.1.17 simply logged and let
        // RemoveVersionTrees retry. Keep the diagnostic, never abort the update.
        foreach (var relative in receipt.Versions)
            try { PreflightVersion(root, relative); }
            catch (Exception error) { Log("Preflight delayed: " + error.Message); }
        // Preserve user data before any version tree or launcher disappears:
        // library and environments migrate into the stable root first, and a
        // migration failure aborts the uninstall with the original tree intact.
        if (!MigrateLibrary(root))
            throw new InvalidDataException("库迁移失败：旧版本库尚未完整迁移到稳定目录，已中止卸载以保留原始数据。详情见安装日志。");
        if (!MigrateEnvironments(root))
            throw new InvalidDataException("环境迁移失败：旧版本环境尚未完整迁移到稳定目录，已中止卸载以保留原始数据。详情见安装日志。");
        foreach (var path in receipt.Shortcuts.Keys)
        {
            if (!allowedLinks.Contains(path, StringComparer.OrdinalIgnoreCase))
                throw new InvalidDataException("快捷方式记录无效。");
            InstallFiles.NoLinks(path);
        }
        foreach (var path in receipt.Shortcuts.Keys)
        {
            var hash = receipt.Shortcuts[path];
            try { if (File.Exists(path) && (InstallFiles.Hash(path) == hash || ShortcutIsStale(path, root))) File.Delete(path); }
            catch (Exception error) { Log("Shortcut retained: " + error.Message); }
        }
        RemovePinnedShortcut(root);
        if (receipt.UninstallKey is not null)
        {
            Registry.CurrentUser.DeleteSubKeyTree(expectedKey, false);
        }
        RemoveRegistrationsUnder(root);
        RemoveShortcutsUnder(root);
        // Design 2.5: uninstall removes only the tree that called the uninstaller
        // (the product the user uninstalled); every other tree and all data stay.
        RemoveInstalledTree(root, receipt, TreeRelative(root, installDir));
        var uninstaller = Path.Combine(root,"Operon_Uninstall.exe");
        if (File.Exists(uninstaller) && !string.Equals(uninstaller, Environment.ProcessPath, StringComparison.OrdinalIgnoreCase))
        {
            for (var attempt = 0; attempt < 20 && File.Exists(uninstaller); attempt++)
            {
                try { File.Delete(uninstaller); }
                catch (IOException) { Thread.Sleep(250); }
                catch (UnauthorizedAccessException) { Thread.Sleep(250); }
            }
        }
        // 2.5: keep every tree and its data; only `tree forget --delete` removes files.
        try { File.Delete(LocatorPath(root)); } catch (Exception error) { Log("Locator retained: " + error.Message); }
        // The stable root is kept by default; clearing it requires the explicit
        // --purge-data switch.
        if (purgeData)
        {
            var data = DataRoot(root);
            if (Directory.Exists(data))
            {
                try { Directory.Delete(data, true); }
                catch (Exception error) { throw new InvalidDataException("清除数据目录失败：" + error.Message); }
            }
        }
        Log(purgeData ? "Uninstall root and data removed." : "Uninstall root cleaned; data preserved.");
        Report("已卸载 Operon；用户档案、路线、数据和任务记录均已保留。",100);
        return new("uninstalled", root, null, receipt.Profile, LogPath);
    }

    private void RemoveInstalledTree(string root, InstallReceipt receipt, string? invokingTree = null)
    {
        // Design 2.5: only the tree that invoked the uninstaller is removed. When
        // the uninstaller runs from a version tree its own directory is that
        // tree; otherwise fall back to the tree recorded for the current link.
        var relative = invokingTree ?? receipt.Current;
        if (string.IsNullOrWhiteSpace(relative)) return;
        var path = InstallFiles.Inside(root, relative);
        if (Directory.Exists(path))
        {
            var deleted = false;
            for (var attempt = 0; attempt < 10 && !deleted; attempt++)
            {
                try { ClearReadOnly(path); Directory.Delete(path, true); deleted = true; }
                catch (Exception error)
                {
                    Log("Tree retained: " + error.Message);
                    TerminateManagedProcesses(path, strict: false);
                    Thread.Sleep(500);
                }
            }
        }
        UnregisterTree(root, path);
        // The live endpoint belongs to this tree; remove it with the tree so a
        // dead port is never advertised to other trees.
        try
        {
            var treeName = Path.GetFileName(path);
            var marker = treeName.IndexOf("-tf-", StringComparison.Ordinal);
            if (marker >= 0)
            {
                var endpoint = Path.Combine(root, "run", treeName[(marker + 1)..] + ".json");
                if (File.Exists(endpoint)) File.Delete(endpoint);
            }
        }
        catch (Exception error) { Log("endpoint retained: " + error.Message); }
        try
        {
            if (CurrentTarget(root) is { } target &&
                string.Equals(Path.GetFullPath(target).TrimEnd(Path.DirectorySeparatorChar, Path.AltDirectorySeparatorChar),
                    Path.GetFullPath(path).TrimEnd(Path.DirectorySeparatorChar, Path.AltDirectorySeparatorChar),
                    StringComparison.OrdinalIgnoreCase))
                RemoveLink(Path.Combine(root, "current"));
        }
        catch (Exception error) { Log("current retained: " + error.Message); }
    }

    private static string? TreeRelative(string root, string installDir)
    {
        try
        {
            var full = Path.GetFullPath(installDir).TrimEnd(Path.DirectorySeparatorChar, Path.AltDirectorySeparatorChar);
            var versions = Path.Combine(root, "versions");
            if (!string.Equals(Path.GetDirectoryName(full), versions, StringComparison.OrdinalIgnoreCase)) return null;
            return Directory.Exists(full) ? Path.GetFileName(full) : null;
        }
        catch { return null; }
    }

    private void UnregisterTree(string root, string path)
    {
        try
        {
            var registry = Path.Combine(root, "trees.json");
            if (!File.Exists(registry)) return;
            var document = JsonNode.Parse(File.ReadAllText(registry))?.AsObject();
            if (document is null) return;
            var wanted = Path.GetFullPath(path).TrimEnd(Path.DirectorySeparatorChar, Path.AltDirectorySeparatorChar);
            if (document["trees"] is JsonObject trees)
            {
                foreach (var item in trees.ToList())
                {
                    var appRoot = item.Value?["app_root"]?.GetValue<string>() ?? item.Value?["path"]?.GetValue<string>();
                    if (appRoot is null) continue;
                    if (string.Equals(Path.GetFullPath(appRoot).TrimEnd(Path.DirectorySeparatorChar, Path.AltDirectorySeparatorChar),
                            wanted, StringComparison.OrdinalIgnoreCase))
                        trees.Remove(item.Key);
                }
            }
            else if (document["trees"] is JsonArray array)
            {
                for (var index = array.Count - 1; index >= 0; index--)
                {
                    var appRoot = array[index]?["app_root"]?.GetValue<string>() ?? array[index]?["path"]?.GetValue<string>();
                    if (appRoot is null) continue;
                    if (string.Equals(Path.GetFullPath(appRoot).TrimEnd(Path.DirectorySeparatorChar, Path.AltDirectorySeparatorChar),
                            wanted, StringComparison.OrdinalIgnoreCase))
                        array.RemoveAt(index);
                }
            }
            InstallFiles.AtomicJson(registry, document);
        }
        catch (Exception error) { Log("Tree registration retained: " + error.Message); }
    }

    private InstallResult UninstallManagedOnly(string root)
    {
        Report("正在卸载 Operon…", 0);
        using var lease = new InstallLease("Local\\OperonSetup-" + InstallLease.Identity(root));
        if (LooksLikeOperonRoot(root))
        {
            DisconnectAgents(null, everything: true);
            TerminateAgents(root);
            TerminateManagedProcesses(root);
            TerminateOrphanAgents();
            RemoveRegistrationsUnder(root);
            RemoveShortcutsUnder(root);
            RemoveAutostart();
            if (!MigrateEnvironments(root))
                throw new InvalidDataException("环境迁移失败：旧版本环境尚未完整迁移到稳定目录，已中止卸载以保留原始数据。详情见安装日志。");
            // 2.5: keep every tree and its data; only `tree forget --delete` removes files.
            try { File.Delete(LocatorPath(root)); } catch (Exception error) { Log("Locator retained: " + error.Message); }
        }
        else
        {
            RemovePreviousInstallation(root, null);
        }
        Report("已卸载 Operon；工作区保留。", 100);
        return new("uninstalled", root, null, null, LogPath);
    }

    private void RemoveManagedVersions(string root)
    {
        var versions = Path.Combine(root, "versions");
        if (!Directory.Exists(versions)) return;
        foreach (var directory in Directory.EnumerateDirectories(versions))
        {
            if (!OwnedJson(Path.Combine(directory, ".operon-install.json"))) continue;
            try { Directory.Delete(directory, true); }
            catch (Exception error) { Log("Managed version retained: " + error.Message); }
        }
        try
        {
            if (Directory.Exists(versions) && !Directory.EnumerateFileSystemEntries(versions).Any()) Directory.Delete(versions);
        }
        catch (Exception error) { Log("Versions directory retained: " + error.Message); }
    }

    private void RemoveManagedRegistration(string root)
    {
        var key = @"Software\Microsoft\Windows\CurrentVersion\Uninstall\OperonStudio-" + InstallLease.Identity(root);
        try
        {
            using var existing = Registry.CurrentUser.OpenSubKey(key);
            if (existing is null) return;
            var location = existing.GetValue("InstallLocation") as string;
            if (!string.IsNullOrWhiteSpace(location) &&
                !string.Equals(Path.GetFullPath(location).TrimEnd(Path.DirectorySeparatorChar),
                    root.TrimEnd(Path.DirectorySeparatorChar), StringComparison.OrdinalIgnoreCase)) return;
            Registry.CurrentUser.DeleteSubKeyTree(key, false);
        }
        catch (Exception error) { Log("Registration retained: " + error.Message); }
    }

    internal bool LooksLikeOperonRoot(string root)
    {
        if (!Directory.Exists(root)) return false;
        if (File.Exists(Path.Combine(root, "Operon_Uninstall.exe"))) return true;
        if (OwnedJson(Path.Combine(root, ".operon-setup.json")) || OwnedReceipt(root)) return true;
        try
        {
            foreach (var directory in Directory.EnumerateDirectories(root))
            {
                if (string.Equals(Path.GetFileName(directory), "workspace", StringComparison.OrdinalIgnoreCase)) continue;
                if (File.Exists(Path.Combine(directory, "Operon_Uninstall.exe"))) return true;
                if (OwnedReceipt(directory)) return true;
            }
        }
        catch (Exception) { }
        return false;
    }

    private void RemoveRootExceptWorkspace(string root)
    {
        if (!Directory.Exists(root)) return;
        foreach (var entry in Directory.EnumerateFileSystemEntries(root))
        {
            if (string.Equals(Path.GetFileName(entry), "workspace", StringComparison.OrdinalIgnoreCase)) continue;
            if (string.Equals(Path.GetFileName(entry), "environments", StringComparison.OrdinalIgnoreCase)) continue;
            if (string.Equals(Path.GetFileName(entry), "data", StringComparison.OrdinalIgnoreCase)) continue;
            if (string.Equals(Path.GetFileName(entry), "current", StringComparison.OrdinalIgnoreCase))
            {
                RemoveLink(entry);
                continue;
            }
            try
            {
                if (Directory.Exists(entry)) Directory.Delete(entry, true);
                else File.Delete(entry);
            }
            catch (Exception error) { Log("Root entry retained: " + entry + " (" + error.Message + ")"); }
        }
    }

    private bool MigrateEnvironments(string root)
    {
        // Interpreters used to live inside each version tree
        // (``versions/<v>/library/environments``) and, before that, under
        // ``runtime/python/external``.  The version tree is deleted after an
        // upgrade, so every source must be merged into the stable root before
        // RemoveVersionTrees runs; returning early because the stable root
        // already exists (it holds mamba/packages metadata) would delete the
        // only copy of the 11 environments.
        var target = Path.Combine(DataRoot(root), "environments");
        var versions = Path.Combine(root, "versions");
        var journal = new List<(string From, string To)>();
        var complete = true;
        // 5.x kept interpreters next to the application root; 6.0 keeps them in
        // the stable data root. Move the old tree first, then the per-version
        // copies, so an upgrade never deletes the only copy of an environment.
        complete &= MergeTree(Path.Combine(root, "environments"), target, "application environments", journal);
        complete &= MergeTree(Path.Combine(root, "external"), target, "external environments", journal);
        if (Directory.Exists(versions))
        foreach (var version in Directory.EnumerateDirectories(versions).OrderByDescending(Path.GetFileName))
        {
            if (Path.GetFileName(version).StartsWith(".install-", StringComparison.Ordinal)) continue;
            complete &= MergeTree(Path.Combine(version, "library", "environments"), target, "isolated environments", journal);
            complete &= MergeTree(Path.Combine(version, "runtime", "python", "external"), target, "external environments", journal);
        }
        if (complete) return true;
        Log("Rolling back " + journal.Count + " environment move(s) after an incomplete migration.");
        for (var index = journal.Count - 1; index >= 0; index--)
        {
            var (from, to) = journal[index];
            try
            {
                if (!Directory.Exists(to) && !File.Exists(to)) continue;
                if (Directory.Exists(to)) Directory.Move(to, from);
                else File.Move(to, from);
                Log("Rolled back migration: " + to + " -> " + from);
            }
            catch (Exception error) { Log("Rollback failed for " + to + ": " + error.Message); }
        }
        return false;
    }

    // A 5.x installation kept the imported library inside its version trees.
    // The version that owns it is deleted after the upgrade, so copy the stable
    // parts into ``data/library`` before the new version becomes current. A
    // previous attempt may have copied only part of the tree: completion is
    // recorded separately and a retry copies whatever is still missing, so the
    // old version trees are never deleted on top of a half-migrated library.
    private bool MigrateLibrary(string root)
    {
        var target = Path.Combine(DataRoot(root), "library");
        var complete = Path.Combine(target, ".migration-complete");
        var versions = Path.Combine(root, "versions");
        Directory.CreateDirectory(target);
        if (File.Exists(complete))
            return RepairLibraryLayout(target, versions);
        if (!Directory.Exists(versions))
        {
            File.WriteAllText(complete, DateTimeOffset.UtcNow.ToString("O"));
            return true;
        }
        var copied = true;
        string? first = null;
        var legacyLibraries = 0;
        foreach (var version in Directory.EnumerateDirectories(versions).OrderByDescending(Path.GetFileName))
        {
            if (Path.GetFileName(version).StartsWith(".install-", StringComparison.Ordinal)) continue;
            var source = Path.Combine(version, "library");
            if (!Directory.Exists(source)) continue;
            legacyLibraries++;
            if (!File.Exists(Path.Combine(source, "registry.json")))
            {
                Log("Legacy library without registry.json: " + source);
                continue;
            }
            first ??= version;
            foreach (var entry in Directory.EnumerateFileSystemEntries(source))
            {
                var label = Path.GetFileName(entry);
                // ``environments`` holds the isolated interpreter that serves the
                // imported library; it is code, not a user import, and must move
                // with the library or resource helpers disappear after upgrade.
                if (label is "base") continue;
                var destination = Path.Combine(target, label);
                if (Directory.Exists(entry))
                {
                    copied &= MergeDirectoryNoOverwrite(entry, destination);
                    continue;
                }
                if (!File.Exists(entry) || File.Exists(destination)) continue;
                try { File.Copy(entry, destination, false); }
                catch (Exception error)
                {
                    copied = false;
                    Log("Stable migration failed: " + entry + " -> " + destination + " (" + error.Message + ")");
                }
            }
        }
        if (first is null && legacyLibraries > 0)
        {
            Log("No legacy library has a readable registry.json; refusing to continue without a stable library.");
            return false;
        }
        if (!copied)
        {
            Log("Stable library migration incomplete; the update must not delete the old version trees.");
            return false;
        }
        try
        {
            File.WriteAllText(Path.Combine(target, ".migrated-from"), first ?? "");
            File.WriteAllText(complete, DateTimeOffset.UtcNow.ToString("O"));
        }
        catch (Exception error) { Log("Migration marker: " + error.Message); return false; }
        return true;
    }

    // A library copied out of a version tree still names that tree as its runtime
    // root and may reference ``environments/<id>/code`` below the new location.
    // Repair both before the old tree is deleted, otherwise resource helpers and
    // imported code fail to import after the upgrade.
    private bool RepairLibraryLayout(string library, string versions)
    {
        var registry = Path.Combine(library, "registry.json");
        if (!File.Exists(registry)) return true;
        var needsEnvironments = false;
        try
        {
            using var document = JsonDocument.Parse(File.ReadAllText(registry));
            needsEnvironments = document.RootElement.TryGetProperty("code_paths", out var paths) &&
                paths.ValueKind == JsonValueKind.Array &&
                paths.EnumerateArray().Any(entry => entry.GetString()?.StartsWith("environments", StringComparison.OrdinalIgnoreCase) == true);
        }
        catch (Exception error) { Log("Library registry unreadable: " + error.Message); }
        var environments = Path.Combine(library, "environments");
        if (needsEnvironments && !Directory.Exists(environments))
        {
            try
            {
                var source = Directory.EnumerateDirectories(versions)
                    .Where(version => !Path.GetFileName(version).StartsWith(".install-", StringComparison.Ordinal))
                    .Select(version => Path.Combine(version, "library", "environments"))
                    .Where(Directory.Exists)
                    .OrderByDescending(path => path)
                    .FirstOrDefault();
                if (source is null)
                {
                    Log("Library environments referenced by the registry were not found in any version tree.");
                    return false;
                }
                if (!MergeDirectoryNoOverwrite(source, environments))
                {
                    Log("Library environments could not be recovered from " + source + ".");
                    return false;
                }
                Log("Library environments recovered from " + source);
            }
            catch (Exception error) { Log("Library environments recovery failed: " + error.Message); return false; }
        }
        return RewriteRuntimeRoot(library);
    }

    private bool RewriteRuntimeRoot(string library)
    {
        var registry = Path.Combine(library, "registry.json");
        try
        {
            var text = File.ReadAllText(registry);
            using var document = JsonDocument.Parse(text);
            var current = document.RootElement.TryGetProperty("_runtime_root", out var value) ? value.GetString() : null;
            if (string.Equals(current, library, StringComparison.OrdinalIgnoreCase)) return true;
            var node = System.Text.Json.Nodes.JsonNode.Parse(text)!;
            node["_runtime_root"] = library;
            var temporary = registry + ".temporary";
            File.WriteAllText(temporary, node.ToJsonString());
            File.Move(temporary, registry, true);
            Log("Library runtime root repaired: " + library);
            return true;
        }
        catch (Exception error) { Log("Library runtime root repair failed: " + error.Message); return false; }
    }

    // ``workspace`` moved from the application root into the stable data root.
    // Move it whole when the destination is empty; otherwise merge without
    // overwriting, so a half-migrated retry never loses either copy.
    private bool MigrateWorkspace(string root, out bool movedWhole, ref string? origin)
    {
        movedWhole = false;
        var target = WorkspaceRoot(root);
        var sources = new[] { Path.Combine(root, "workspace"), Path.Combine(DataRoot(root), "workspace") }
            .Where(Directory.Exists).ToArray();
        if (sources.Length == 0) { Directory.CreateDirectory(target); return true; }
        foreach (var source in sources)
        {
            if (Directory.Exists(target) && Directory.EnumerateFileSystemEntries(target).Any())
            {
                if (!MergeDirectoryNoOverwrite(source, target)) return false;
                Log("Workspace merged into the sibling root: " + target);
                continue;
            }
            try
            {
                if (Directory.Exists(target)) Directory.Delete(target);
                Directory.Move(source, target);
                if (!movedWhole) { origin = source; movedWhole = true; }
                Log("Workspace moved to the sibling root: " + target);
            }
            catch (Exception error)
            {
                Log("Workspace move failed, falling back to merge: " + error.Message);
                if (!MergeDirectoryNoOverwrite(source, target)) return false;
            }
        }
        return true;
    }

    private bool MergeDirectoryNoOverwrite(string source, string target)
    {
        if (File.Exists(source))
        {
            if (File.Exists(target)) return true;
            try { File.Copy(source, target, false); return true; }
            catch (Exception error)
            {
                Log("Stable migration failed: " + source + " -> " + target + " (" + error.Message + ")");
                return false;
            }
        }
        var complete = true;
        try { Directory.CreateDirectory(target); }
        catch (Exception error)
        {
            Log("Stable root unavailable: " + target + " (" + error.Message + ")");
            return false;
        }
        foreach (var entry in Directory.EnumerateFileSystemEntries(source))
        {
            var destination = Path.Combine(target, Path.GetFileName(entry));
            try
            {
                if (Directory.Exists(entry)) complete &= MergeDirectoryNoOverwrite(entry, destination);
                else if (File.Exists(entry) && !File.Exists(destination)) File.Copy(entry, destination, false);
            }
            catch (Exception error)
            {
                complete = false;
                Log("Stable migration failed: " + entry + " -> " + destination + " (" + error.Message + ")");
            }
        }
        return complete;
    }

    private bool MergeTree(string source, string target, string label, List<(string From, string To)> journal)
    {
        if (!Directory.Exists(source)) return true;
        var complete = true;
        try { Directory.CreateDirectory(target); }
        catch (Exception error)
        {
            Log("Environment root unavailable: " + error.Message);
            return false;
        }
        foreach (var entry in Directory.EnumerateFileSystemEntries(source))
        {
            var destination = Path.Combine(target, Path.GetFileName(entry));
            if (Directory.Exists(destination) || File.Exists(destination))
            {
                // Two copies of one environment is a decision the installer is not
                // allowed to make silently: keep the existing one aside, migrate the
                // source over it, and report the preserved copy.
                var aside = destination + ".conflict-" + DateTime.UtcNow.ToString("yyyyMMddHHmmss");
                try
                {
                    if (Directory.Exists(destination)) Directory.Move(destination, aside);
                    else File.Move(destination, aside);
                    journal.Add((destination, aside));
                    Log("Conflicting environment moved aside: " + aside);
                }
                catch (Exception error)
                {
                    complete = false;
                    Log("Environment conflict could not be moved aside: " + destination + " (" + error.Message + ")");
                    continue;
                }
            }
            try
            {
                if (Directory.Exists(entry)) Directory.Move(entry, destination);
                else File.Move(entry, destination);
                journal.Add((entry, destination));
                Log("Migrated " + label + ": " + Path.GetFileName(entry) + " -> " + destination);
            }
            catch (Exception error)
            {
                complete = false;
                Log("Environment migration failed: " + entry + " (" + error.Message + ")");
            }
        }
        if (!complete) Log("Environment migration incomplete under " + target + "; the update must not delete the version trees.");
        return complete;
    }

    private static bool IsUnderOrEqual(string path, string root)
    {
        var full = Path.GetFullPath(path).TrimEnd(Path.DirectorySeparatorChar);
        var prefix = Path.GetFullPath(root).TrimEnd(Path.DirectorySeparatorChar);
        return string.Equals(full, prefix, StringComparison.OrdinalIgnoreCase) ||
            full.StartsWith(prefix + Path.DirectorySeparatorChar, StringComparison.OrdinalIgnoreCase);
    }

    private void RemoveRegistrationsUnder(string root)
    {
        try
        {
            using var uninstall = Registry.CurrentUser.OpenSubKey(@"Software\Microsoft\Windows\CurrentVersion\Uninstall");
            if (uninstall is null) return;
            foreach (var name in uninstall.GetSubKeyNames())
            {
                if (!name.StartsWith("OperonStudio-", StringComparison.OrdinalIgnoreCase)) continue;
                using var key = uninstall.OpenSubKey(name);
                if (key?.GetValue("InstallLocation") is not string location) continue;
                if (!IsUnderOrEqual(location, root)) continue;
                Registry.CurrentUser.DeleteSubKeyTree(@"Software\Microsoft\Windows\CurrentVersion\Uninstall\" + name, false);
            }
        }
        catch (Exception error) { Log("Registration cleanup retained: " + error.Message); }
    }

    private static void RemoveShortcutsUnder(string root)
    {
        var links = new[] {
            Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.DesktopDirectory), "Operon Studio.lnk"),
            Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.Programs), "Operon", "Operon Studio.lnk")
        };
        foreach (var path in links)
        {
            try { if (File.Exists(path) && ShortcutIsStale(path, root)) File.Delete(path); }
            catch (Exception) { }
        }
    }

    internal bool HasInstallation(string root)
    {
        // This is only a UI probe for the optional force-reinstall checkbox.
        // A foreign/non-empty folder is not an Operon installation; Install will
        // report the actionable directory error if the user actually proceeds.
        try { return ReadReceipt(root) is not null || LooksLikeOperonRoot(root); }
        catch (Exception) { return false; }
    }

    private void RemovePreviousInstallation(string root, InstallReceipt? receipt)
    {
        if (receipt is null)
        {
            DisconnectAgents(null, everything: true);
            TerminateOrphanAgents();
            var foreignStopped = TerminateManagedProcesses(root);
            if (foreignStopped > 0) Log($"Stopped {foreignStopped} owned process(es).");
            if (!MigrateEnvironments(root))
                throw new InvalidDataException("环境迁移失败：旧版本环境尚未完整迁移到稳定目录，已中止更新以保留原始数据。详情见安装日志。");
            // Design 2.5: uninstall removes shell integration only; every tree is
            // kept for `tree activate`/`tree forget --delete`.
            // Design 2.5: never delete trees on install/uninstall.
            RemoveAutostart();
            RemovePinnedShortcut(root);
            RemoveManagedRegistration(root);
            if (OwnedReceipt(root))
                try { File.Delete(ReceiptPath(root)); File.Delete(LegacyReceiptPath(root)); } catch (Exception) { }
            try { File.Delete(LocatorPath(root)); } catch (Exception) { }
            var ownsMarker = OwnedJson(Path.Combine(root, ".operon-setup.json"));
            if (ownsMarker) try { File.Delete(Path.Combine(root, ".operon-setup.json")); } catch (Exception) { }
            var foreignUninstaller = Path.Combine(root, "Operon_Uninstall.exe");
            if (ownsMarker) try { if (File.Exists(foreignUninstaller)) File.Delete(foreignUninstaller); } catch (Exception) { }
            return;
        }
        // Installing into an existing directory adds a tree in 2.5: running
        // trees and their processes are left alone.
        DisconnectAgents(receipt.Profile);
        // Agents of a version without the maintenance gate can be respawned by
        // their client while we hold the directory; 5.1.17 simply logged and let
        // RemoveVersionTrees retry. Keep the diagnostic, never abort the update.
        foreach (var relative in receipt.Versions)
            try { PreflightVersion(root, relative); }
            catch (Exception error) { Log("Preflight delayed: " + error.Message); }
        var allowedLinks = new[] {
            Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.DesktopDirectory), "Operon Studio.lnk"),
            Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.Programs), "Operon", "Operon Studio.lnk")
        };
        foreach (var path in receipt.Shortcuts.Keys)
        {
            if (!allowedLinks.Contains(path, StringComparer.OrdinalIgnoreCase)) continue;
            try { if (File.Exists(path)) File.Delete(path); }
            catch (Exception error) { Log("Old shortcut retained: " + error.Message); }
        }
        RemoveAutostart();
        RemovePinnedShortcut(root);
        if (!MigrateEnvironments(root))
            throw new InvalidDataException("环境迁移失败：旧版本环境尚未完整迁移到稳定目录，已中止更新以保留原始数据。详情见安装日志。");
        // Design 2.5: files and trees survive uninstall; only shell integration
        // (shortcuts, registration, launchers) is removed. `tree forget --delete`
        // is the only path that deletes a tree.
        if (receipt.UninstallKey is not null)
            try { Registry.CurrentUser.DeleteSubKeyTree(receipt.UninstallKey, false); }
            catch (Exception error) { Log("Old registration retained: " + error.Message); }
        try { File.Delete(ReceiptPath(root)); File.Delete(LegacyReceiptPath(root)); } catch (Exception error) { Log("Old receipt retained: " + error.Message); }
        try { File.Delete(Path.Combine(root, ".operon-setup.json")); } catch (Exception error) { Log("Old setup marker retained: " + error.Message); }
        var uninstaller = Path.Combine(root, "Operon_Uninstall.exe");
        try { if (File.Exists(uninstaller)) File.Delete(uninstaller); }
        catch (Exception error) { Log("Old uninstaller retained: " + error.Message); }
        var versions = Path.Combine(root, "versions");
        try { if (Directory.Exists(versions) && !Directory.EnumerateFileSystemEntries(versions).Any()) Directory.Delete(versions); }
        catch (Exception error) { Log("Old versions directory retained: " + error.Message); }
    }

    // A permanent address is the installation, so a replacement disconnects
    // this installation only: revoking profiles of another tree would drop
    // agents that have nothing to do with the directory being replaced.
    private void DisconnectAgents(string? profile, bool everything = false)
    {
        var ports = new HashSet<int>();
        void AddProfile(string? directory)
        {
            if (string.IsNullOrWhiteSpace(directory)) return;
            try
            {
                var file = Path.Combine(directory, "port.txt");
                if (File.Exists(file) && int.TryParse(File.ReadAllText(file), out var port) && port is > 0 and < 65536)
                    ports.Add(port);
            }
            catch (Exception) { }
        }
        AddProfile(profile);
        if (everything)
        {
            // A legacy tree without a receipt has no recorded profile, so the
            // only way to find its desktop servers is the profile directory.
            var profiles = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.UserProfile), ".operon", "profiles");
            if (Directory.Exists(profiles))
                foreach (var directory in Directory.EnumerateDirectories(profiles)) AddProfile(directory);
        }
        foreach (var port in ports) if (PortOpen(port)) DisconnectPort(port);
    }

    private static bool PortOpen(int port)
    {
        try
        {
            using var client = new System.Net.Sockets.TcpClient();
            var task = client.ConnectAsync("127.0.0.1", port);
            return task.Wait(150) && client.Connected;
        }
        catch (Exception) { return false; }
    }

    private void DisconnectPort(int port)
    {
        try
        {
            using var http = new HttpClient(new HttpClientHandler { UseProxy = false }) { Timeout = TimeSpan.FromSeconds(3) };
            using var bootstrap = JsonDocument.Parse(http.GetStringAsync($"http://127.0.0.1:{port}/api/bootstrap").GetAwaiter().GetResult());
            var token = bootstrap.RootElement.GetProperty("token").GetString();
            if (string.IsNullOrEmpty(token)) return;
            using var request = new HttpRequestMessage(HttpMethod.Post, $"http://127.0.0.1:{port}/api/agent/connections/revoke-all");
            request.Headers.Add("X-Studio-Token", token);
            request.Content = new StringContent("{}", Encoding.UTF8, "application/json");
            using var response = http.Send(request);
            Log("Disconnected MCP clients: " + (int)response.StatusCode);
        }
        catch (Exception error) { Log("MCP disconnect skipped: " + error.Message); }
    }

    // True when the process image is an interpreter that belongs to a version
    // directory which no longer exists.
    internal static bool IsOrphanAgentImage(string image)
    {
        if (string.IsNullOrWhiteSpace(image)) return false;
        var name = Path.GetFileName(image);
        if (!string.Equals(name, "python.exe", StringComparison.OrdinalIgnoreCase) &&
            !string.Equals(name, "pythonw.exe", StringComparison.OrdinalIgnoreCase)) return false;
        var full = Path.GetFullPath(image);
        var marker = Path.DirectorySeparatorChar + "versions" + Path.DirectorySeparatorChar;
        var at = full.LastIndexOf(marker, StringComparison.OrdinalIgnoreCase);
        if (at < 0) return false;
        // The release lives in versions/<id>/runtime/python/python.exe; the id is
        // the directory that disappears when that release is removed.
        var after = full.Substring(at + marker.Length);
        var slash = after.IndexOf(Path.DirectorySeparatorChar);
        if (slash <= 0) return false;
        var id = after.Substring(0, slash);
        var version = full.Substring(0, at + marker.Length) + id;
        return !Directory.Exists(version);
    }

    // Deleting a version directory does not stop the processes started from it.
    // An MCP adapter or shared pool left behind by a replaced version keeps a
    // dead code root: it cannot serve the new installation, and on this machine
    // it also holds the shared pool registration that the new install needs, so
    // the next library operation waits forever. Kill those orphans explicitly.

    internal static int TerminateAgents(string installRoot)
    {
        var root = Path.GetFullPath(installRoot).TrimEnd(Path.DirectorySeparatorChar) + Path.DirectorySeparatorChar;
        var stopped = 0;
        for (var pass = 0; pass < 25; pass++)
        {
            var found = 0;
            foreach (var process in Process.GetProcesses())
            {
                using (process)
                try
                {
                    var image = process.MainModule?.FileName;
                    if (image is null || !image.StartsWith(root, StringComparison.OrdinalIgnoreCase)) continue;
                    var name = Path.GetFileName(image);
                    if (!name.Equals("python.exe", StringComparison.OrdinalIgnoreCase) &&
                        !name.Equals("pythonw.exe", StringComparison.OrdinalIgnoreCase)) continue;
                    found++;
                    process.Kill(entireProcessTree: true);
                    process.WaitForExit(3000);
                    stopped++;
                }
                catch (Exception error) when (error is Win32Exception or InvalidOperationException or NotSupportedException)
                { /* Exited or another account; the next pass retries. */ }
            }
            if (found == 0) break;
            Thread.Sleep(200);
        }
        return stopped;
    }

    internal static int TerminateOrphanAgents()
    {
        var self = Environment.ProcessId;
        var stopped = new HashSet<int>();
        foreach (var process in Process.GetProcesses())
        {
            if (process.Id == self) { process.Dispose(); continue; }
            try
            {
                var image = process.MainModule?.FileName;
                if (string.IsNullOrWhiteSpace(image)) continue;
                if (!IsOrphanAgentImage(image)) continue;
                process.Kill(entireProcessTree: true);
                process.WaitForExit(3000);
                stopped.Add(process.Id);
            }
            catch (Exception) { /* access denied or already exited */ }
            finally { process.Dispose(); }
        }
        return stopped.Count;
    }

    internal static int TerminateManagedProcesses(string installRoot, bool strict = true)
    {
        var root = Path.GetFullPath(installRoot).TrimEnd(Path.DirectorySeparatorChar) + Path.DirectorySeparatorChar;
        var self = Environment.ProcessId;
        var stopped = new HashSet<int>();
        for (var attempt = 0; attempt < 3; attempt++)
        {
            foreach (var process in Process.GetProcesses())
            {
                if (process.Id == self) { process.Dispose(); continue; }
                try
                {
                    var image = process.MainModule?.FileName;
                    if (string.IsNullOrWhiteSpace(image)) continue;
                    var full = Path.GetFullPath(image);
                    if (!full.StartsWith(root, StringComparison.OrdinalIgnoreCase)) continue;
                    if (string.Equals(Path.GetFileName(full), "Operon_Uninstall.exe", StringComparison.OrdinalIgnoreCase)) continue;
                    process.Kill(entireProcessTree: true);
                    process.WaitForExit(3000);
                    stopped.Add(process.Id);
                }
                catch (Exception) { /* access denied or already exited */ }
                finally { process.Dispose(); }
            }
            if (attempt < 2) Thread.Sleep(500);
        }
        // Verify that nothing under the installation survived; refusing here is
        // safer than deleting a partially locked tree.
        if (strict)
        foreach (var process in Process.GetProcesses())
        {
            if (process.Id == self) { process.Dispose(); continue; }
            try
            {
                var image = process.MainModule?.FileName;
                if (string.IsNullOrWhiteSpace(image)) continue;
                var full = Path.GetFullPath(image);
                if (!full.StartsWith(root, StringComparison.OrdinalIgnoreCase)) continue;
                if (string.Equals(Path.GetFileName(full), "Operon_Uninstall.exe", StringComparison.OrdinalIgnoreCase)) continue;
                throw new InvalidOperationException($"仍有进程占用安装目录，无法完全卸载（PID {process.Id}：{image}）。请从任务管理器结束该进程后重试。");
            }
            catch (InvalidOperationException) { throw; }
            catch (Exception) { }
            finally { process.Dispose(); }
        }
        return stopped.Count;
    }

    internal static bool IsStaleVersion(string directory, string? keep)
    {
        var name = Path.GetFileName(directory.TrimEnd(Path.DirectorySeparatorChar));
        if (name.StartsWith(".install-", StringComparison.Ordinal)) return false;
        if (!string.IsNullOrEmpty(keep))
        {
            var wanted = Path.GetFileName(keep!.TrimEnd(Path.DirectorySeparatorChar));
            if (string.Equals(name, wanted, StringComparison.Ordinal)) return false;
        }
        return true;
    }


    /// <summary>Design 2.5: tree_fp = "tf-" + sha256(machine_id + install_uuid)[:32].</summary>
    private static string TreeFingerprint(string root, string installUuid)
    {
        var raw = "tree-v1\n" + MachineId(root) + "\n" + installUuid;
        var digest = Convert.ToHexString(SHA256.HashData(Encoding.UTF8.GetBytes(raw))).ToLowerInvariant();
        return "tf-" + digest[..32];
    }

    private static string MachineId(string root)
    {
        var data = Path.Combine(root, "data");
        Directory.CreateDirectory(data);
        var path = Path.Combine(data, "machine_id");
        if (File.Exists(path))
        {
            var existing = File.ReadAllText(path).Trim();
            if (existing.Length > 0) return existing;
        }
        var value = Convert.ToHexString(RandomNumberGenerator.GetBytes(32)).ToLowerInvariant();
        File.WriteAllText(path, value + System.Environment.NewLine);
        return value;
    }

    private static void RegisterTree(string root, string relative, PayloadSpec spec,
        string installUuid, string? previousRelative = null)
    {
        var path = Path.Combine(root, "trees.json");
        JsonObject document;
        if (File.Exists(path))
        {
            try { document = JsonNode.Parse(File.ReadAllText(path))!.AsObject(); }
            catch (Exception) { document = new JsonObject(); }
        }
        else document = new JsonObject();
        if (!document.ContainsKey("schema")) document["schema"] = "operon-trees/1";
        if (!document.ContainsKey("fixed_root")) document["fixed_root"] = root;
        if (!document.ContainsKey("machine_id")) document["machine_id"] = MachineId(root);
        if (document["trees"] is not JsonObject trees)
        {
            trees = new JsonObject();
            document["trees"] = trees;
        }
        var name = Path.GetFileName(relative);
        var treeFp = name[(name.IndexOf('-') + 1)..];
        var stamp = DateTime.UtcNow.ToString("yyyy-MM-dd'T'HH:mm:ss'Z'");
        // Design 2.5: the tree that `current` pointed to before this install is
        // retired, not deleted. Other side-by-side trees are untouched.
        if (!string.IsNullOrWhiteSpace(previousRelative))
        {
            var previousRoot = Path.GetFullPath(Path.Combine(root, previousRelative)).TrimEnd('\\', '/');
            foreach (var item in trees)
            {
                if (item.Key == treeFp || item.Value is not JsonObject prior) continue;
                if (prior["app_root"]?.GetValue<string>() is not { } appRoot) continue;
                if (!string.Equals(Path.GetFullPath(appRoot).TrimEnd('\\', '/'), previousRoot,
                        StringComparison.OrdinalIgnoreCase)) continue;
                prior["state"] = "retired";
                prior["retired_at"] = stamp;
                prior["last_used_at"] = stamp;
            }
        }
        trees[treeFp] = new JsonObject
        {
            ["tree_fp"] = treeFp,
            ["version"] = spec.Version,
            ["payload_sha256"] = spec.Sha256,
            ["install_uuid"] = installUuid,
            ["app_root"] = Path.Combine(root, relative),
            ["path"] = Path.Combine(root, relative),
            ["public_key_b64"] = "",
            ["state"] = "active",
            ["installed_at"] = stamp,
            ["last_used_at"] = stamp,
            ["exposed_port"] = 0,
        };
        InstallFiles.AtomicJson(path, document);
    }

    private void RemoveVersionTrees(string root, string? keep = null)
    {
        var versions = Path.Combine(root, "versions");
        if (!Directory.Exists(versions)) return;
        // A backend serving the upgrade keeps its release tree open; give it
        // ten seconds, then let the next start finish the cleanup instead of
        // holding the installer window for ten minutes.
        var reported = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
        for (var attempt = 0; attempt < 10; attempt++)
        {
            var remaining = Directory.EnumerateDirectories(versions)
                .Where(item => IsStaleVersion(item, keep)).ToList();
            if (remaining.Count == 0) break;
            try { TerminateAgents(root); }
            catch (Exception error) { Log("Stop agents for version cleanup: " + error.Message); }
            try { TerminateManagedProcesses(root, strict: false); }
            catch (Exception error) { Log("Stop for version cleanup: " + error.Message); }
            foreach (var directory in remaining)
            {
                try { ClearReadOnly(directory); Directory.Delete(directory, true); }
                catch (Exception error)
                {
                    if (reported.Add(directory + "|" + error.Message))
                        Log("Old version retained: " + error.Message
                            + " (removed automatically the next time Operon starts)");
                }
            }
            if (!Directory.EnumerateDirectories(versions)
                .Any(item => IsStaleVersion(item, keep))) break;
            Thread.Sleep(1000);
        }
        try
        {
            if (Directory.Exists(versions) && !Directory.EnumerateFileSystemEntries(versions).Any())
                Directory.Delete(versions);
        }
        catch (Exception error) { Log("Old versions directory retained: " + error.Message); }
    }

    private void RemoveLegacyApplicationFiles(string root)
    {
        // 5.x kept the application files (runtime, frontend, library, sources)
        // directly in the application root. The 6.0 payload lives in
        // versions/<version> and the imported library was copied to the stable
        // data root, so those files are dead weight once the new version is
        // committed. Anything outside that known layout is left alone.
        if (!File.Exists(Path.Combine(DataRoot(root), "library", ".migration-complete")))
            return;
        string[] names = ["runtime", "frontend", "src", "operon", "operon_sdk", "scripts",
            "docs", "tasks", "examples", "tests", "library", "Operon Studio.exe",
            "operon-desktop.json", "operon.cmd"];
        foreach (var name in names)
        {
            var path = Path.Combine(root, name);
            try
            {
                if (Directory.Exists(path)) { ClearReadOnly(path); Directory.Delete(path, true); }
                else if (File.Exists(path)) File.Delete(path);
            }
            catch (Exception error) { Log("Legacy file retained: " + error.Message); }
        }
    }

    private static void ClearReadOnly(string path)
    {
        try { File.SetAttributes(path, File.GetAttributes(path) & ~(FileAttributes.ReadOnly | FileAttributes.System)); }
        catch (Exception) { }
        foreach (var item in Directory.EnumerateFileSystemEntries(path, "*", SearchOption.AllDirectories))
            try { File.SetAttributes(item, File.GetAttributes(item) & ~(FileAttributes.ReadOnly | FileAttributes.System)); }
            catch (Exception) { }
    }

    private static bool ShortcutIsStale(string path, string root)
    {
        try
        {
            var type = Type.GetTypeFromProgID("WScript.Shell");
            if (type is null) return false;
            dynamic shell = Activator.CreateInstance(type)!;
            try
            {
                dynamic shortcut = shell.CreateShortcut(path);
                try
                {
                    var target = (string?)shortcut.TargetPath ?? string.Empty;
                    if (string.IsNullOrWhiteSpace(target) || !File.Exists(target)) return true;
                    var prefix = root.TrimEnd(Path.DirectorySeparatorChar) + Path.DirectorySeparatorChar;
                    return Path.GetFullPath(target).StartsWith(prefix, StringComparison.OrdinalIgnoreCase);
                }
                finally { System.Runtime.InteropServices.Marshal.FinalReleaseComObject(shortcut); }
            }
            finally { System.Runtime.InteropServices.Marshal.FinalReleaseComObject(shell); }
        }
        catch (Exception) { return false; }
    }

    private static void RemovePinnedShortcut(string root)
    {
        try
        {
            var pinned = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.ApplicationData),
                "Microsoft", "Internet Explorer", "Quick Launch", "User Pinned", "TaskBar");
            var link = Path.Combine(pinned, "Operon Studio.lnk");
            if (File.Exists(link) && ShortcutIsStale(link, root)) File.Delete(link);
        }
        catch (Exception) { }
    }

    private static void RemoveAutostart()
    {
        try
        {
            using var run = Registry.CurrentUser.OpenSubKey(
                @"Software\Microsoft\Windows\CurrentVersion\Run", writable: true);
            if (run is not null)
                foreach (var value in new[] { "Operon Studio", "OperonStudio" })
                    run.DeleteValue(value, throwOnMissingValue: false);
        }
        catch (Exception) { }
        try
        {
            var startup = Environment.GetFolderPath(Environment.SpecialFolder.Startup);
            foreach (var name in new[] { "Operon Studio.lnk" })
            {
                var path = Path.Combine(startup, name);
                if (File.Exists(path)) File.Delete(path);
            }
        }
        catch (Exception) { }
    }

    internal static void CleanVersion(string root, string relative, string profiles, string? heldProfile = null,
        string? fallbackProfile = null)
        {
            var version = InstallFiles.Inside(root, relative);
            if (!Directory.Exists(version) || !File.Exists(Path.Combine(version, "package-manifest.json"))) return;
            // 6.0 versions keep the stage marker; 5.x versions carried the locator.
            var identityName = File.Exists(Path.Combine(version, "operon-install.json"))
                ? "operon-install.json" : ".operon-install.json";
            using var identity = JsonDocument.Parse(File.ReadAllText(InstallFiles.Inside(version, identityName)));
            var id = identity.RootElement.TryGetProperty("profile_id", out var owned) &&
                owned.ValueKind == JsonValueKind.String ? owned.GetString() : null;
            id ??= fallbackProfile is null ? null : Path.GetFileName(fallbackProfile.TrimEnd(Path.DirectorySeparatorChar));
            if (!Guid.TryParseExact(id, "N", out _)) throw new InvalidDataException("旧安装档案标识无效，原文件已保留。");
            var profile = Path.Combine(profiles, id!);
            using var versionLease = string.Equals(profile, heldProfile, StringComparison.OrdinalIgnoreCase)
                ? null : new InstallLease("Local\\OperonStudio-" + InstallLease.Identity(profile));
            // Only delete manifest-listed software files. Preserve unexpected
            // user files and any changed/linked paths for manual inspection.
            using var manifest = JsonDocument.Parse(File.ReadAllText(InstallFiles.Inside(version, "package-manifest.json")));
            foreach (var item in manifest.RootElement.GetProperty("files").EnumerateArray())
            {
                var path = InstallFiles.Inside(version, item.GetProperty("path").GetString()!);
                if (File.Exists(path) && InstallFiles.Hash(path) == item.GetProperty("sha256").GetString())
                {
                    var attributes = File.GetAttributes(path);
                    if ((attributes & FileAttributes.ReadOnly) != 0)
                        File.SetAttributes(path, attributes & ~FileAttributes.ReadOnly);
                    File.Delete(path);
                }
            }
            File.Delete(Path.Combine(version, "package-manifest.json")); File.Delete(Path.Combine(version, ".operon-install.json"));
            File.Delete(Path.Combine(version, "operon-install.json"));
            // Python creates __pycache__ after installation. It is generated
            // software state, not a user file, and would otherwise keep the
            // version directory and the uninstall root alive.
            foreach (var cache in Directory.EnumerateDirectories(version, "__pycache__", SearchOption.AllDirectories).ToList())
            {
                try { InstallFiles.NoLinks(cache); Directory.Delete(cache, true); }
                catch (Exception e) { Console.Error.WriteLine("Cache retained: " + e.Message); }
            }
            void EmptyDirectories(string directory) {
                foreach (var child in Directory.EnumerateDirectories(directory)) { InstallFiles.NoLinks(child); EmptyDirectories(child); }
                if (!Directory.EnumerateFileSystemEntries(directory).Any()) Directory.Delete(directory);
            }
            EmptyDirectories(version);
        }
    internal static void PreflightVersion(string root, string relative)
    {
        var version = InstallFiles.Inside(root, relative);
        var manifest = Path.Combine(version, "package-manifest.json");
        if (!File.Exists(manifest)) return;
        using var document = JsonDocument.Parse(File.ReadAllText(manifest));
        var files = new List<string>();
        foreach (var item in document.RootElement.GetProperty("files").EnumerateArray())
        {
            var path = InstallFiles.Inside(version, item.GetProperty("path").GetString()!);
            if (!File.Exists(path)) continue;
            files.Add(path);
            try { using var check = new FileStream(path, FileMode.Open, FileAccess.Read, FileShare.None); }
            catch (Exception error) when (error is IOException or UnauthorizedAccessException)
            { throw new IOException("软件文件仍被占用或无权限，尚未开始删除：\n" + path, error); }
        }
        InstallFileUse.AssertUnused(files);
    }
}
