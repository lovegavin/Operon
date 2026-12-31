using System.Diagnostics;
using System.IO.Compression;
using System.Text;
using OperonSI.Setup;

if (UpgradeTests.RunHost(args)) return;
var root = Path.GetFullPath(args.Single());
if (Directory.Exists(root)) throw new Exception("Use a fresh test directory");
Directory.CreateDirectory(root);
var checks = 0;
void Check(bool value, string name) { if (!value) throw new Exception(name); checks++; }
void Reject(Action action, string name) { try { action(); } catch (InvalidDataException) { checks++; return; } throw new Exception(name); }

foreach (var bad in new[] { "../outside", "/absolute", "C:/absolute", "folder\\file", "x:stream", "folder/../file", "CON.txt", "file.", "trailing " })
    Reject(() => InstallFiles.Inside(root, bad), "accepted unsafe path " + bad);
var outside = Path.Combine(Path.GetDirectoryName(root)!, "never-delete");
Reject(() => InstallFiles.DeleteOwnedStage(root, outside), "accepted outside cleanup");
var input = new ProcessStartInfo("unused.exe");
foreach (var variable in new[] { "OPERONSI_PYTHON", "OPERONSI_STUDIO_HOME", "OPERONSI_BASE_PATHS", "OPERONSI_ENVIRONMENTS_ROOT", "OPERONSI_HOME", "OPERONSI_RUNTIME_CONFIG", "PYTHONPATH", "PYTHONHOME", "CONDA_PREFIX", "VIRTUAL_ENV", "PIP_TARGET" }) input.Environment[variable] = "old";
input.Environment["HTTPS_PROXY"] = "http://proxy.example:8080";
OperonSI.Desktop.IsolatedEnvironment.Configure(input, root);
Check(!input.Environment.Keys.Any(k => k.StartsWith("OPERONSI_")), "old OperonSI overrides survive");
Check(!input.Environment.Keys.Any(k => k.StartsWith("OPERONSI_")), "outside OperonSI overrides survive isolated setup");
Check(!input.Environment.ContainsKey("PYTHONPATH") && !input.Environment.ContainsKey("CONDA_PREFIX"), "old Python overrides survive");
Check(input.Environment["PATH"]!.StartsWith(Path.Combine(root, "runtime", "python")), "runtime path not isolated");
Check(input.Environment["HTTPS_PROXY"] == "http://proxy.example:8080", "proxy was lost");
Check(input.Environment["PIP_CONFIG_FILE"] == "NUL", "pip user config was retained");

var logProfile = Path.Combine(root, "log-profile");
var desktopLog = new OperonSI.Desktop.DesktopLog(logProfile);
desktopLog.Write("Host starting");
var desktopFile = Directory.GetFiles(Path.Combine(logProfile, "logs")).Single();
using (var lockedLog = new FileStream(desktopFile, FileMode.Open, FileAccess.Read, FileShare.Read))
{
    var timer = Stopwatch.StartNew();
    desktopLog.Write("Host stopped while log viewer has the file open");
    Check(timer.Elapsed < TimeSpan.FromSeconds(1), "logging blocked shutdown");
    var fallback = Directory.GetFiles(Path.Combine(logProfile, "logs"), "*.fallback.log").Single();
    Check(File.ReadAllText(fallback).Contains("Host stopped while log viewer"), "locked-log message lost");
}
Parallel.For(0, 30, i => desktopLog.Write("concurrent-" + i));
Check(File.ReadAllLines(desktopFile).Count(l => l.Contains("concurrent-")) == 30, "concurrent log messages lost");
var unavailable = Path.Combine(root, "not-a-profile"); File.WriteAllText(unavailable, "preserve");
new OperonSI.Desktop.DesktopLog(unavailable).Write("logging cannot crash shutdown");
Check(File.ReadAllText(unavailable) == "preserve", "logging changed blocking file");

var zip = Path.Combine(root, "payload.zip");
using (var archive = ZipFile.Open(zip, ZipArchiveMode.Create)) {
    var entry = archive.CreateEntry("OperonSI Studio/value.txt"); using var writer = new StreamWriter(entry.Open(), new UTF8Encoding(false)); writer.Write("hello");
}
var spec = new PayloadSpec("2.5.0", InstallFiles.Hash(zip), new FileInfo(zip).Length, 5, 1);
Check(InstallFiles.RequiredInstallBytes(spec, 4096) == 5 + 4096 + 128L * 1024 * 1024, "filesystem allocation not reserved");
Check(InstallFiles.ClusterBytes(root) > 0, "invalid allocation unit");
var engine = new InstallEngine(spec, new Progress<InstallProgress>(), Path.GetRelativePath(Environment.CurrentDirectory, Path.Combine(root, "logs")));
Check(Path.IsPathFullyQualified(engine.LogPath), "installer report path depends on child cwd");
Check(File.Exists(engine.LogPath), "log link has no file before the first install action");
Check(InstallFiles.Owner == "OperonSI.Studio.Install.v1", "new installer owns the old product");
var orphanVersions = Path.Combine(root, "orphan-tree", "versions");
var orphanAgent = Path.Combine(orphanVersions, "9.9.9-deadbeef", "runtime", "python", "python.exe");
Directory.CreateDirectory(Path.GetDirectoryName(orphanAgent)!);
File.WriteAllText(orphanAgent, "");
Check(!InstallEngine.IsOrphanAgentImage(orphanAgent), "agent of a live version marked orphaned");
Check(!InstallEngine.IsOrphanAgentImage(Path.Combine(Path.GetDirectoryName(orphanAgent)!, "operonsi.exe")), "foreign executable marked orphaned");
Check(!InstallEngine.IsOrphanAgentImage(Path.Combine(root, "python.exe")), "agent outside versions marked orphaned");
Directory.Delete(orphanVersions, true);
Check(InstallEngine.IsOrphanAgentImage(orphanAgent), "agent of a removed version not marked orphaned");
        var siblingRoot = Path.Combine(root, "orphan-sibling", "versions");
        var sibling = Path.Combine(siblingRoot, "1.2.3-abcdef", "runtime", "python", "python.exe");
        Directory.CreateDirectory(Path.GetDirectoryName(sibling)!);
        File.WriteAllText(sibling, "");
        Directory.Delete(Path.Combine(siblingRoot, "1.2.3-abcdef"), true);
        Check(InstallEngine.IsOrphanAgentImage(sibling), "agent of one removed id beside a live versions directory");
        Check(!InstallEngine.IsStaleVersion(Path.Combine(root, "versions", ".install-abc"), null), "staging tree treated as stale");
        Check(!InstallEngine.IsStaleVersion(Path.Combine(root, "versions", "5.4.5-abcdef"), "versions/5.4.5-abcdef"), "current version treated as stale");
        Check(InstallEngine.IsStaleVersion(Path.Combine(root, "versions", "5.4.4-abcdef"), "versions/5.4.5-abcdef"), "older version not treated as stale");
var occupied = Path.Combine(root, "chosen-parent"); Directory.CreateDirectory(occupied);
var untouched = Path.Combine(occupied, "research.txt"); File.WriteAllText(untouched, "keep my files");
Check(InstallEngine.ResolveDestination(occupied) == Path.Combine(occupied, "OperonSI"), "nonempty parent not redirected");
Directory.CreateDirectory(Path.Combine(occupied, "OperonSI"));
File.WriteAllText(Path.Combine(occupied, "OperonSI", "notes.txt"), "keep child files");
File.WriteAllText(Path.Combine(occupied, "OperonSI-2"), "occupied file");
Check(InstallEngine.ResolveDestination(occupied) == Path.Combine(occupied, "OperonSI-3"), "child collision overwrites user files");
var ownedChild = Path.Combine(occupied, "OperonSI-3"); Directory.CreateDirectory(ownedChild);
File.WriteAllText(Path.Combine(ownedChild, ".operonsi-setup.json"), "{\"owner\":\"" + InstallFiles.Owner + "\"}");
Check(InstallEngine.ResolveDestination(occupied) == ownedChild, "repeat parent does not reuse owned child");
Check(InstallEngine.ResolveDestination(ownedChild) == ownedChild, "owned install was nested again");
Check(File.ReadAllText(untouched) == "keep my files" && File.ReadAllText(Path.Combine(occupied, "OperonSI-2")) == "occupied file", "destination resolution changed files");
File.WriteAllText(Path.Combine(ownedChild, "installation.json"), "not-json");
try { InstallEngine.ResolveDestination(occupied); throw new Exception("accepted corrupt owned receipt"); }
catch (System.Text.Json.JsonException) { checks++; }
var legacyRoot = Path.Combine(root, "legacy-operonsi"); Directory.CreateDirectory(legacyRoot);
var legacyReceipt = "{\"owner\":\"BioPipe.Studio.Install.v1\",\"version\":\"2.6.0\",\"current\":\"versions/old\",\"profile\":\"unused\",\"versions\":[\"versions/old\"],\"shortcuts\":{},\"uninstallKey\":null}";
File.WriteAllText(Path.Combine(legacyRoot, "installation.json"), legacyReceipt);
File.WriteAllText(Path.Combine(legacyRoot, "OperonSI Studio.exe"), "preserve old software");
Reject(() => engine.Uninstall(legacyRoot), "OperonSI uninstaller accepted a BioPipe receipt");
Check(File.ReadAllText(Path.Combine(legacyRoot, "installation.json")) == legacyReceipt &&
      File.ReadAllText(Path.Combine(legacyRoot, "OperonSI Studio.exe")) == "preserve old software", "old OperonSI installation changed");
var inspection = Path.Combine(root, "inspection.json");
const string validInspection = "{\"schema_version\":1,\"status\":\"ready\",\"issues\":[]}";
Check(InstallEngine.PersistInspection(validInspection, inspection).GetProperty("status").GetString() == "ready", "stdout inspection rejected");
var inspectionBytes = File.ReadAllBytes(inspection);
foreach (var invalid in new[] { "not json", "[]", "{}", "{\"schema_version\":\"1\",\"status\":\"ready\"}", "{\"schema_version\":1,\"status\":\"unknown\"}" })
{
    Reject(() => InstallEngine.PersistInspection(invalid, inspection), "invalid inspection accepted");
    Check(File.ReadAllBytes(inspection).SequenceEqual(inspectionBytes), "invalid inspection replaced a valid report");
}
Check(!Directory.GetFiles(root, "inspection.json.tmp-*").Any(), "inspection temporary file leaked");
var stage = Path.Combine(root, "stage"); Directory.CreateDirectory(stage);
await InstallFiles.Extract(zip, stage, spec, new Progress<InstallProgress>(), CancellationToken.None);
Check(File.ReadAllText(Path.Combine(stage, "value.txt")) == "hello", "extraction mismatch");
var corrupt = Path.Combine(root, "corrupt.zip"); File.Copy(zip, corrupt); File.AppendAllText(corrupt, "corrupt");
try { await InstallFiles.MaterializePayload(spec, root, corrupt, new Progress<InstallProgress>(), CancellationToken.None); throw new Exception("accepted corrupt archive"); }
catch (InvalidDataException) { checks++; }
var malicious = Path.Combine(root, "malicious.zip");
using (var archive = ZipFile.Open(malicious, ZipArchiveMode.Create)) archive.CreateEntry("OperonSI Studio/../escaped.txt");
try { await InstallFiles.Extract(malicious, stage, spec, new Progress<InstallProgress>(), CancellationToken.None); throw new Exception("accepted zip traversal"); }
catch (InvalidDataException) { checks++; }
Check(!File.Exists(Path.Combine(root, "escaped.txt")), "zip traversal wrote outside stage");
var managed = Path.Combine(root, "managed"); var version = Path.Combine(managed, "versions", "old");
Directory.CreateDirectory(version);
var profiles = Path.Combine(root, "profiles"); var id = Guid.NewGuid().ToString("N");
File.WriteAllText(Path.Combine(version, "operonsi-install.json"), "{\"profile_id\":\"" + id + "\"}");
File.WriteAllText(Path.Combine(version, "package-manifest.json"), "{\"files\":[]}");
using (var busy = new InstallLease("Local\\OperonSIStudio-" + InstallLease.Identity(Path.Combine(profiles, id)))) {
    try { InstallEngine.CleanVersion(managed, "versions/old", profiles); throw new Exception("removed active installation"); }
    catch (InvalidOperationException) { checks++; }
    Check(File.Exists(Path.Combine(version, "package-manifest.json")), "active install manifest removed");
}
InstallEngine.CleanVersion(managed, "versions/old", profiles);
Check(!Directory.Exists(version), "stopped installation not cleaned");
var removalArgs = SetupInvocation.Normalize([], Path.Combine(root, "OperonSI_Uninstall.exe"), root);
Check(removalArgs.Contains("--uninstall"), "direct uninstaller did not select removal");
Check(removalArgs.Contains(root), "direct uninstaller lost its own installation directory");
var trailingRemoval = SetupInvocation.Normalize([], Path.Combine(root, "OperonSI_Uninstall.exe"), root + Path.DirectorySeparatorChar);
Check(SetupInvocation.RunsInsideInstallation(Path.Combine(root, "OperonSI_Uninstall.exe"),
    trailingRemoval[Array.IndexOf(trailingRemoval, "--install-dir") + 1]), "trailing separator bypassed uninstall relocation");
Check(SetupInvocation.RunsInsideInstallation(Path.Combine(root, "OperonSI_Uninstall.exe"), root), "uninstaller directory was not recognized");
Check(!SetupInvocation.RunsInsideInstallation(Path.Combine(root, "helper", "OperonSI_Uninstall.exe"), root), "temporary helper recursively relocated");
Check(!SetupInvocation.Normalize([], Path.Combine(root, "OperonSI_Setup.exe"), root).Contains("--uninstall"), "setup became uninstaller");
var lockRoot = Path.Combine(root, "locked-cleanup"); var lockVersion = Path.Combine(lockRoot, "versions", "old");
Directory.CreateDirectory(lockVersion);
var lockDll = Path.Combine(lockVersion, "_asyncio.pyd"); File.WriteAllText(lockDll, "synthetic DLL");
File.WriteAllText(Path.Combine(lockVersion, "package-manifest.json"), "{\"files\":[{\"path\":\"_asyncio.pyd\",\"sha256\":\"" + InstallFiles.Hash(lockDll) + "\"}]}");
using (var locked = new FileStream(lockDll, FileMode.Open, FileAccess.Read, FileShare.Read))
{
    try { InstallEngine.PreflightVersion(lockRoot, "versions/old"); throw new Exception("locked DLL preflight succeeded"); }
    catch (IOException) { Check(File.Exists(lockDll), "preflight removed a locked DLL"); }
}
try
{
    InstallEngine.PreflightVersion(lockRoot, "versions/old");
    File.Copy(Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.System), "version.dll"), lockDll, true);
    var loadedDll = System.Runtime.InteropServices.NativeLibrary.Load(lockDll);
    try
    {
        try { InstallEngine.PreflightVersion(lockRoot, "versions/old"); throw new Exception("loaded DLL preflight succeeded"); }
        catch (IOException) { Check(File.Exists(lockDll), "preflight removed a loaded DLL"); }
    }
    finally { System.Runtime.InteropServices.NativeLibrary.Free(loadedDll); }
    InstallEngine.PreflightVersion(lockRoot, "versions/old");
}
catch (IOException rmUnavailable) when (rmUnavailable.InnerException is System.ComponentModel.Win32Exception native && native.NativeErrorCode == 29)
{
    Console.WriteLine("SKIP: Restart Manager session storage is unavailable in this Windows token; run the native DLL probe outside the restricted token.");
}
var gated = Path.Combine(root, "gate-check"); Directory.CreateDirectory(gated);
var gateId = Guid.NewGuid().ToString("N");
File.WriteAllText(Path.Combine(gated, "operonsi-install.json"), "{\"profile_id\":\"" + gateId + "\"}");
using (await InstallUpgrade.Prepare([new UpgradeTarget(gated, Path.Combine(profiles, gateId), Path.Combine(gated, "workspace"))], _ => {}, CancellationToken.None))
{
    using var signal = EventWaitHandle.OpenExisting("Local\\OperonSIMaintenance-" + gateId + "-active");
    Check(signal.WaitOne(0), "installer maintenance signal is not visible across processes");
    // InstallLease owns its mutex on another thread, so reentrancy cannot hide a failure.
    using var mutex = Mutex.OpenExisting("Local\\OperonSIMaintenance-" + gateId);
    Check(!mutex.WaitOne(0), "installer allowed a concurrent restart");
}
using (var mutex = new Mutex(false, "Local\\OperonSIMaintenance-" + gateId))
{ Check(mutex.WaitOne(0), "completed maintenance blocked future starts"); mutex.ReleaseMutex(); }
await UpgradeTests.Run(root, Check);
var launcherRoot = Path.Combine(root, "launcher-root");
var launcherVersion = "versions" + Path.DirectorySeparatorChar + "6.0.0-abcdef123456";
Directory.CreateDirectory(Path.Combine(launcherRoot, launcherVersion, "runtime", "python"));
File.WriteAllText(Path.Combine(launcherRoot, launcherVersion, "runtime", "python", "python.exe"), "");
File.WriteAllText(Path.Combine(launcherRoot, launcherVersion, "OperonSI Studio.exe"), "");
InstallEngine.WriteLaunchers(launcherRoot, launcherVersion.Replace('\\', '/'));
var operonsiLauncher = File.ReadAllText(Path.Combine(launcherRoot, "bin", "operonsi.cmd"));
Check(operonsiLauncher.Contains("%~dp0..\\" + launcherVersion + "\\runtime\\python\\python.exe"), "launcher is not relative to its own directory");
Check(operonsiLauncher.All(ch => ch < 128), "launcher contains non-ASCII characters");
Check(!operonsiLauncher.Contains(launcherRoot), "launcher embeds an absolute install path");
Check(File.ReadAllText(Path.Combine(launcherRoot, "bin", "operonsi-studio.cmd")).Contains("OperonSI Studio.exe"), "studio launcher is missing");
Check(File.ReadAllText(Path.Combine(launcherRoot, "bin", "python.cmd")).Contains("-I -m operonsi") == false, "python launcher runs the CLI");
var identityRoot = Path.Combine(root, "identity-root");
var identityId = Guid.NewGuid().ToString("N");
var identityVersion = Path.Combine(identityRoot, "versions", "6.0.0-early");
Directory.CreateDirectory(identityVersion);
File.WriteAllText(Path.Combine(identityVersion, ".operonsi-install.json"),
    "{\"owner\":\"" + InstallFiles.Owner + "\",\"version\":\"6.0.0\"}");
var identityProfile = Path.Combine(profiles, identityId);
var identityReceipt = new InstallReceipt(InstallFiles.Owner, "6.0.0", "versions/6.0.0-early", identityProfile,
    new List<string> { "versions/6.0.0-early" }, new Dictionary<string, string>(), null, identityRoot);
var identityTargets = InstallUpgrade.Targets(identityRoot, identityReceipt);
Check(identityTargets.Count == 1 && identityTargets[0].Profile == identityProfile,
    "early 6.0 marker without profile_id broke uninstall");
Check(identityTargets[0].Workspace == identityProfile + Path.DirectorySeparatorChar + "workspace",
    "uninstall workspace drifted from the recorded receipt");
File.WriteAllText(Path.Combine(identityVersion, ".operonsi-install.json"),
    "{\"owner\":\"" + InstallFiles.Owner + "\",\"profile_id\":\"not-a-guid\"}");
Reject(() => InstallUpgrade.Targets(identityRoot, identityReceipt), "accepted malformed marker identity");
var poolCheck = Path.Combine(root, "pool-check");
Directory.CreateDirectory(Path.Combine(poolCheck, "remote"));
File.WriteAllText(Path.Combine(poolCheck, "remote", "profiles.json"),
    "{\"pending\":{},\"jobs\":{\"a\":{\"summary\":{\"status\":\"interrupted\"}}," +
    "\"b\":{\"summary\":{\"status\":\"recovery_required\"}}}}");
InstallUpgrade.CheckDataTasks(poolCheck);
File.WriteAllText(Path.Combine(poolCheck, "remote", "profiles.json"),
    "{\"pending\":{},\"jobs\":{\"a\":{\"summary\":{\"status\":\"running\"}}}}");
var runningBlocked = false;
try { InstallUpgrade.CheckDataTasks(poolCheck); } catch (InvalidOperationException) { runningBlocked = true; }
Check(runningBlocked, "running remote job did not block replacement");
await PromotionTests.Run(root, Check);
var output = $"PASS: {checks} native installer checks";
var installerDirectory = Path.Combine(AppContext.BaseDirectory, "..", "..", "..", "..", "..", "installer");
using var stream = new MemoryStream();
foreach (var file in Directory.EnumerateFiles(installerDirectory, "*.cs")
             .OrderBy(item => Path.GetFileName(item), StringComparer.Ordinal)
             .Concat(Directory.EnumerateFiles(installerDirectory, "*.csproj")
                 .OrderBy(item => Path.GetFileName(item), StringComparer.Ordinal)))
{
    stream.Write(System.Text.Encoding.UTF8.GetBytes(Path.GetFileName(file)));
    stream.Write(System.Text.Encoding.UTF8.GetBytes(
        File.ReadAllText(file).Replace("\r\n", "\n")));
}
stream.Position = 0;
var hash = Convert.ToHexString(System.Security.Cryptography.SHA256.HashData(stream)).ToLowerInvariant();
var evidence = Environment.GetEnvironmentVariable("OPERONSI_NATIVE_EVIDENCE")
    ?? Path.Combine(root, "native-setup-last-run.json");
File.WriteAllText(evidence,
    $"{{\"output\":\"{output}\",\"installer_sha256\":\"{hash}\",\"recorded_at\":\"{DateTime.UtcNow:O}\"}}");
Console.WriteLine(output);
