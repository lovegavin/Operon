<#
.SYNOPSIS
  Visible trial console: clean Windows + Linux roots, then the CLI walkthrough
  (TRIAL-GUIDE driven) on both sides with a transcript.
#>
param(
  [string]$RepoUrl = "http://127.0.0.1:8765/",
  [string]$SshTarget = "gavin@localhost",
  [int]$SshPort = 2222,
  [string]$SshKey = "$env:USERPROFILE\.ssh\operon_trial"
)
$ErrorActionPreference = "Continue"
$Work = "C:\OperonTrial"
$Evidence = Join-Path $Work "cli-evidence"
New-Item -ItemType Directory -Force -Path $Evidence | Out-Null
$Transcript = Join-Path $Evidence "cli-transcript.txt"
Remove-Item -LiteralPath $Transcript -Force -ErrorAction SilentlyContinue
$Global:LastOut = ""
$Global:LastCode = 0

function Say($line) {
  Write-Host $line
  Add-Content -LiteralPath $Transcript -Value $line
}
function Step($text) {
  Write-Host ""
  Say ("== {0}  {1}" -f (Get-Date -Format 'HH:mm:ss'), $text)
  Start-Sleep -Seconds 1
}
function Run($label, $exe, [string[]]$argv) {
  $Global:LastOut = (& $exe @argv 2>&1 | Out-String)
  $Global:LastCode = $LASTEXITCODE
  Say ("`$ {0} {1}" -f $label, ($argv -join " "))
  Say $Global:LastOut
  Say ("[rc] {0} ({1})" -f $Global:LastCode, $label)
}
function RunSsh($label, $command) {
  $Global:LastOut = (& ssh "-i" $SshKey "-p" "$SshPort" "-o" "StrictHostKeyChecking=no" "-o" "BatchMode=yes" $SshTarget $command 2>&1 | Out-String)
  $Global:LastCode = $LASTEXITCODE
  Say ("`$ ssh {0}" -f $label)
  Say $Global:LastOut
  Say ("[rc] {0} (ssh {1})" -f $Global:LastCode, $label)
}

Step "prepare clean install roots (Windows + Linux, both empty)"
if (Test-Path "$Work\root-40-cli") { Remove-Item -Recurse -Force "$Work\root-40-cli" -ErrorAction SilentlyContinue }
if (Test-Path "$Work\pkg-cli") { Remove-Item -Recurse -Force "$Work\pkg-cli" -ErrorAction SilentlyContinue }
RunSsh "linux clean roots" "rm -rf ~/operon-40-cli ~/operon-pkg-cli && mkdir -p ~/operon-pkg-cli && echo linux-roots-clean"
Say ("[clean] windows-root-exists-before-install={0}" -f (Test-Path "$Work\root-40-cli"))
Start-Sleep -Seconds 2

Step "download the trial packages from the Studio downloads page"
$WindowsZip = Join-Path $Work "operon-0.0.0-40-windows-x86_64.zip"
$LinuxTar = Join-Path $Work "operon-0.0.0-40-linux-x86_64.tar.gz"
$base = $RepoUrl.TrimEnd('/')
Invoke-WebRequest -UseBasicParsing "$base/downloads/operon-0.0.0-40-windows-x86_64.zip" -OutFile $WindowsZip
Invoke-WebRequest -UseBasicParsing "$base/downloads/operon-0.0.0-40-linux-x86_64.tar.gz" -OutFile $LinuxTar
Say ("[sha256] windows " + (Get-FileHash -Algorithm SHA256 -LiteralPath $WindowsZip).Hash.ToLower())
Say ("[sha256] linux   " + (Get-FileHash -Algorithm SHA256 -LiteralPath $LinuxTar).Hash.ToLower())

Step "install the clean Windows root"
Expand-Archive -LiteralPath $WindowsZip -DestinationPath "$Work\pkg-cli" -Force
$root = "$Work\root-40-cli"
Run "windows install" "python" @("$Work\pkg-cli\scripts\install_server.py", "install", "--source", $WindowsZip, "--install-root", $root)
$rel = (Get-ChildItem "$root\releases" -Directory | Sort-Object Name | Select-Object -Last 1).FullName
if ($Global:LastCode -ne 0) { Say "[abort] windows install failed"; return }
$operon = Join-Path $root "bin\operon.cmd"
Run "windows version" $operon @("version", "--json")

Step "install the clean Linux root over SSH"
& scp -i $SshKey -P $SshPort -o StrictHostKeyChecking=no -o BatchMode=yes $LinuxTar "${SshTarget}:~/operon-40-linux.tar.gz" | Out-Null
RunSsh "linux install" "rm -rf ~/operon-40-cli ~/operon-pkg-cli && mkdir -p ~/operon-pkg-cli && tar -xzf ~/operon-40-linux.tar.gz -C ~/operon-pkg-cli --strip-components=1 && sh ~/operon-pkg-cli/install.sh ~/operon-40-cli"
RunSsh "linux version" "~/operon-40-cli/bin/operon version --json"
if ($Global:LastCode -ne 0) { Say "[abort] linux install failed"; return }

Step "bootstrap the Windows root and log in"
Run "windows bootstrap" $operon @("account", "bootstrap", "--user", "admin", "--token-file", "$root\data\root\bootstrap-token")
$password = ""
if ($Global:LastOut -match "One-time password:\s*(\S+)") { $password = $Matches[1] }
if ($Global:LastCode -ne 0) { Say "[abort] windows bootstrap failed"; return }
if ($password) {
  Set-Content -LiteralPath (Join-Path $Work "admin-password.txt") -Value $password
  $password | & $operon auth login --user admin --password-stdin | Out-Null
  Say ("[login] windows admin rc=" + $LASTEXITCODE)
}

Step "linux bootstrap and login (second clean root)"
RunSsh "linux bootstrap" "~/operon-40-cli/bin/operon account bootstrap --user admin --token-file ~/operon-40-cli/data/root/bootstrap-token"
$linuxPassword = ""
if ($Global:LastOut -match "One-time password:\s*(\S+)") { $linuxPassword = $Matches[1] }
if ($linuxPassword) {
  $linuxPassword | & ssh "-i" $SshKey "-p" "$SshPort" "-o" "StrictHostKeyChecking=no" "-o" "BatchMode=yes" $SshTarget "~/operon-40-cli/bin/operon auth login --user admin --password-stdin" | Out-Null
  Say ("[login] linux admin rc=" + $LASTEXITCODE)
}
RunSsh "linux profile" "~/operon-40-cli/bin/operon auth profile --json"

Step "windows CLI walkthrough"
Run "windows host status" $operon @("host", "status", "--json")
Run "windows audit verify" $operon @("root", "audit", "--verify", "--json")
Run "windows operator list" $operon @("operator", "list", "--json")
Run "windows graph list" $operon @("graph", "list", "--json")
Run "windows mailbox list" $operon @("mailbox", "ls", "--json")
Run "windows receipts" $operon @("receipt", "ls", "--json")

Step "linux CLI walkthrough (SSH)"
RunSsh "linux host status" "~/operon-40-cli/bin/operon host status --json"
RunSsh "linux audit verify" "~/operon-40-cli/bin/operon root audit --verify --json"
RunSsh "linux receipts" "~/operon-40-cli/bin/operon receipt ls --json"

Set-Content -LiteralPath (Join-Path $Work "cli-done.txt") -Value "ok"
Step "cli round complete"
