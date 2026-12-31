# From-zero demo: install OperonSI, install the shipped operator library, and
# resolve an asset plan. Every step runs the real CLI against a fresh root.
param(
  [Parameter(Mandatory=$true)][string]$Work,
  [Parameter(Mandatory=$true)][string]$Root,
  [Parameter(Mandatory=$true)][string]$Zip,
  [Parameter(Mandatory=$true)][string]$Wheel,
  [string]$StopFile = ""
)

$ErrorActionPreference = 'Stop'
try {
  Add-Type -TypeDefinition @"
using System;
using System.Runtime.InteropServices;
public class OperonSICon {
  [DllImport("kernel32.dll", SetLastError=true)] public static extern IntPtr GetStdHandle(int n);
  [DllImport("kernel32.dll", SetLastError=true)] public static extern bool SetCurrentConsoleFontEx(IntPtr h, bool b, ref CONSOLE_FONT_INFOEX f);
  [StructLayout(LayoutKind.Sequential)] public struct CONSOLE_FONT_INFOEX {
    public int cbSize; public int nFont; public short dwFontSizeX; public short dwFontSizeY;
    public int FontFamily; public int FontWeight;
    [MarshalAs(UnmanagedType.ByValTStr, SizeConst=32)] public string FaceName;
  }
  [DllImport("kernel32.dll")] public static extern IntPtr GetConsoleWindow();
  [DllImport("user32.dll")] public static extern bool ShowWindow(IntPtr hWnd, int n);
}
"@
  $f = New-Object OperonSICon+CONSOLE_FONT_INFOEX
  $f.cbSize = [Runtime.InteropServices.Marshal]::SizeOf($f)
  $f.dwFontSizeY = 20
  $f.FontFamily = 54
  $f.FontWeight = 400
  $f.FaceName = 'Consolas'
  [OperonSICon]::SetCurrentConsoleFontEx([OperonSICon]::GetStdHandle(-11), $false, [ref]$f) | Out-Null
  [OperonSICon]::ShowWindow([OperonSICon]::GetConsoleWindow(), 3) | Out-Null
} catch { Write-Host "console style unavailable" }
function Say([string]$line) { Write-Host $line -ForegroundColor Yellow; Start-Sleep -Milliseconds 900 }
function Fail([string]$line) { Write-Host "FAILED: $line" -ForegroundColor Red; if ($StopFile) { Set-Content -LiteralPath $StopFile -Value 'stop' -NoNewline }; exit 1 }

Say "== OperonSI 1.0.0: deploy root + operator library + asset plan from zero =="
Say ("work dir: {0}" -f $Work)
if (Test-Path $Root) { Say ("removing previous root: {0}" -f $Root); Remove-Item -Recurse -Force $Root }
New-Item -ItemType Directory -Force -Path $Work | Out-Null
if ($StopFile -and (Test-Path $StopFile)) { Remove-Item -LiteralPath $StopFile -Force }

$stage = Join-Path $Work ("stage-" + [guid]::NewGuid().ToString('N').Substring(0,8))
Say ("extracting platform package -> {0}" -f $stage)
Expand-Archive -LiteralPath $Zip -DestinationPath $stage -Force
Set-Location $stage
Say ("install --install-root {0}" -f $Root)
python scripts\install_server.py install --install-root $Root --source $Zip | Out-Null
$rootCmd = Join-Path $Root 'bin\operonsi.cmd'
if (-not (Test-Path $rootCmd)) { Fail 'installed operonsi.cmd is missing' }

$empty = Join-Path $Work 'empty.tmp'
Set-Content -LiteralPath $empty -Value '' -NoNewline
function OperonSIRun([string]$StdinFile, [string[]]$Arguments) {
  $o = Join-Path $Work ("op-{0}.out" -f [guid]::NewGuid().ToString('N').Substring(0,8))
  $e = $o + '.err'
  $argv = @('/c', "`"$rootCmd`"") + $Arguments
  $sp = @{ FilePath = 'cmd.exe'; ArgumentList = $argv; RedirectStandardOutput = $o; RedirectStandardError = $e; NoNewWindow = $true; Wait = $true; PassThru = $true }
  if ($StdinFile) { $sp.RedirectStandardInput = $StdinFile }
  $p = Start-Process @sp
  $text = (Get-Content -LiteralPath $o -Raw) + (Get-Content -LiteralPath $e -Raw)
  Remove-Item -LiteralPath $o -Force
  if (Test-Path $e) { Remove-Item -LiteralPath $e -Force }
  return @{ rc = $p.ExitCode; text = $text }
}

Say 'account bootstrap --user admin'
Start-Sleep -Milliseconds 700
$boot = OperonSIRun '' @('account', 'bootstrap', '--user', 'admin', '--json')
$pw = [regex]::Match($boot.text, '(?i)one-time password[^:]*:\s*(\S+)')
if (-not $pw.Success) { Fail ("bootstrap did not yield a password (rc {0})" -f $boot.rc) }
$pwFile = Join-Path $Work 'admin-password.txt'
Set-Content -LiteralPath $pwFile -Value $pw.Groups[1].Value -NoNewline
Say 'login --user admin --password-stdin'
Start-Sleep -Milliseconds 700
$login = OperonSIRun $pwFile @('login', '--user', 'admin', '--password-stdin', '--json')
if ($login.rc -ne 0) { Fail ("login rc {0}: {1}" -f $login.rc, $login.text) }
Say "login ok (admin session recorded)"

Say 'elevated issue --purpose library-installer.install (one-shot ticket)'
Start-Sleep -Milliseconds 700
$issued = OperonSIRun $pwFile @('elevated', 'issue', '--purpose', 'library-installer.install', '--password-stdin', '--json')
$ticket = ($issued.text | ConvertFrom-Json).token
if (-not $ticket) { Fail 'elevated issue returned no ticket' }
$wheelCopy = Join-Path $Work (Split-Path -Leaf $Wheel)
if ($wheelCopy -ne $Wheel) { Copy-Item -LiteralPath $Wheel -Destination $wheelCopy -Force }
Say ("library-installer install --file {0}" -f (Split-Path -Leaf $Wheel))
Start-Sleep -Milliseconds 700
$install = OperonSIRun $empty @('--ticket', $ticket, '--json', 'library-installer', 'install', '--file', $wheelCopy)
$doc = $install.text | ConvertFrom-Json
if ($install.rc -ne 0) { Fail ("library install rc {0}: {1}" -f $install.rc, $install.text) }
Say ("library installed: {0} {1}" -f $doc.name, $doc.version)
Say ("library digest:   {0}" -f $doc.digest)

Say 'library-installer list'
Start-Sleep -Milliseconds 700
$libs = OperonSIRun $empty @('--json', 'library-installer', 'list')
$libDoc = $libs.text | ConvertFrom-Json
Say ("libraries: {0}" -f (($libDoc.libraries | ForEach-Object { $_.name }) -join ', '))

Say 'operator list (operators contributed by the library)'
Start-Sleep -Milliseconds 700
$ops = OperonSIRun $empty @('--json', 'operator', 'list')
$opDoc = $ops.text | ConvertFrom-Json
$count = @($opDoc.operators).Count
Say ("operators available: {0}" -f $count)

Say 'asset plan: author asset-requirements/1, resolve it into asset-plan/1'
Start-Sleep -Milliseconds 700
$ws = Join-Path $Root 'data\workspaces\admin'
New-Item -ItemType Directory -Force -Path (Join-Path $ws 'demo') | Out-Null
Set-Content -LiteralPath (Join-Path $ws 'demo\sample.csv') -Value "gene,value`nA,1`nB,2" -NoNewline
$req = @{
  schema = 'asset-requirements/1'
  requirements = @(
    @{ id = 'sample'; kind = 'file'; mount = 'sample.csv'; required = $true; selector = @{ path_hint = 'demo/sample.csv'; format = 'csv' } }
  )
} | ConvertTo-Json -Depth 6
$reqPath = Join-Path $ws 'demo\requirements.json'
Set-Content -LiteralPath $reqPath -Value $req -NoNewline
$resolved = OperonSIRun $empty @('--json', 'asset', 'resolve', '--requirements', $reqPath, '--save')
$plan = $resolved.text | ConvertFrom-Json
if ($resolved.rc -ne 0) { Fail ("asset resolve rc {0}: {1}" -f $resolved.rc, $resolved.text) }
$planDoc = $plan.receipt.detail
Say ("asset plan id: {0}" -f $planDoc.plan_id)
Say ("asset plan path: {0}" -f (Join-Path $Root ("data\plans\" + $planDoc.plan_id + '.json')))

Say 'asset list --plans (saved plans include the new one)'
$plans = OperonSIRun $empty @('--json', 'asset', 'list', '--plans')
$planCount = @((($plans.text | Out-String) | ConvertFrom-Json).receipt.detail.plans).Count
Say ("plans saved under the root: {0}" -f $planCount)
Say 'asset status'
$status = OperonSIRun $empty @('--json', 'asset', 'status')
$stat = ($status.text | Out-String) | ConvertFrom-Json
Say ("asset store: plans={0} assets={1}" -f @($stat.receipt.detail.plans).Count, @($stat.receipt.detail.assets).Count)

[ordered]@{
  root = $Root
  build = 41
  library_name = $doc.name
  library_version = $doc.version
  library_digest = $doc.digest
  operators = $count
  plan_id = $planDoc.plan_id
  plan_path = (Join-Path $Root ("data\plans\" + $planDoc.plan_id + '.json'))
  result = 'ASSET-DEPLOY-OK'
} | ConvertTo-Json -Depth 4 | Set-Content -LiteralPath (Join-Path $Work 'deploy-result.json')
Say 'ASSET-DEPLOY-OK'
Say ('result: {0}' -f (Join-Path $Work 'deploy-result.json'))
if ($StopFile) { Set-Content -LiteralPath $StopFile -Value 'stop' -NoNewline }
Start-Sleep -Seconds 3
