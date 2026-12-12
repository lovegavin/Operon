<#
.SYNOPSIS
  Visible trial console: clean Windows + Linux roots, then the MCP stdio
  walkthrough against BOTH roots (Windows locally, Linux over SSH).
#>
param(
  [string]$RepoUrl = "http://127.0.0.1:8765/",
  [string]$SshTarget = "gavin@localhost",
  [int]$SshPort = 2222,
  [string]$SshKey = "$env:USERPROFILE\.ssh\operon_trial"
)
$ErrorActionPreference = "Continue"
$Work = "C:\OperonTrial"
$Evidence = Join-Path $Work "mcp-evidence"
New-Item -ItemType Directory -Force -Path $Evidence | Out-Null
$Transcript = Join-Path $Evidence "mcp-console.txt"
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
if (Test-Path "$Work\root-40-mcp") { Remove-Item -Recurse -Force "$Work\root-40-mcp" -ErrorAction SilentlyContinue }
if (Test-Path "$Work\pkg-mcp") { Remove-Item -Recurse -Force "$Work\pkg-mcp" -ErrorAction SilentlyContinue }
RunSsh "linux clean roots" "rm -rf ~/operon-40-mcp ~/operon-pkg-mcp ~/mcp-evidence && mkdir -p ~/operon-pkg-mcp && echo linux-roots-clean"
Say ("[clean] windows-root-exists-before-install={0}" -f (Test-Path "$Work\root-40-mcp"))
Start-Sleep -Seconds 2

Step "download the trial packages"
$WindowsZip = Join-Path $Work "operon-0.0.0-40-windows-x86_64.zip"
$LinuxTar = Join-Path $Work "operon-0.0.0-40-linux-x86_64.tar.gz"
$base = $RepoUrl.TrimEnd('/')
Invoke-WebRequest -UseBasicParsing "$base/downloads/operon-0.0.0-40-windows-x86_64.zip" -OutFile $WindowsZip
Invoke-WebRequest -UseBasicParsing "$base/downloads/operon-0.0.0-40-linux-x86_64.tar.gz" -OutFile $LinuxTar
Say ("[sha256] windows " + (Get-FileHash -Algorithm SHA256 -LiteralPath $WindowsZip).Hash.ToLower())
Say ("[sha256] linux   " + (Get-FileHash -Algorithm SHA256 -LiteralPath $LinuxTar).Hash.ToLower())

Step "install the clean Windows root"
Expand-Archive -LiteralPath $WindowsZip -DestinationPath "$Work\pkg-mcp" -Force
$root = "$Work\root-40-mcp"
Run "windows install" "python" @("$Work\pkg-mcp\scripts\install_server.py", "install", "--source", $WindowsZip, "--install-root", $root)
if ($Global:LastCode -ne 0) { Say "[abort] windows install failed"; return }
$rel = (Get-ChildItem "$root\releases" -Directory | Sort-Object Name | Select-Object -Last 1).FullName
$operon = Join-Path $root "bin\operon.cmd"
Run "windows version" $operon @("version", "--json")

Step "install the clean Linux root over SSH"
& scp -i $SshKey -P $SshPort -o StrictHostKeyChecking=no -o BatchMode=yes $LinuxTar "${SshTarget}:~/operon-40-linux.tar.gz" | Out-Null
RunSsh "linux install" "rm -rf ~/operon-40-mcp ~/operon-pkg-mcp && mkdir -p ~/operon-pkg-mcp && tar -xzf ~/operon-40-linux.tar.gz -C ~/operon-pkg-mcp --strip-components=1 && sh ~/operon-pkg-mcp/install.sh ~/operon-40-mcp"
if ($Global:LastCode -ne 0) { Say "[abort] linux install failed"; return }
RunSsh "linux version" "~/operon-40-mcp/bin/operon version --json"

Step "bootstrap both roots and issue MCP tokens"
Run "windows bootstrap" $operon @("account", "bootstrap", "--user", "admin", "--token-file", "$root\data\root\bootstrap-token")
if ($Global:LastCode -ne 0) { Say "[abort] windows bootstrap failed"; return }
$password = ""
if ($Global:LastOut -match "One-time password:\s*(\S+)") { $password = $Matches[1] }
$password | & $operon auth login --user admin --password-stdin | Out-Null
Say ("[login] windows admin rc=" + $LASTEXITCODE)
Run "windows mcp-token issue" $operon @("mcp-token", "issue", "--account", "admin", "--scope", "*", "--expires", "1h", "--json")
$tokenWin = ""
if ($Global:LastOut -match '"key"\s*:\s*"([^"]+)"') { $tokenWin = $Matches[1] }
if (-not $tokenWin) { Say "[abort] no windows mcp token"; return }
Say ("[token] windows issued={0} chars" -f $tokenWin.Length)

RunSsh "linux bootstrap" "~/operon-40-mcp/bin/operon account bootstrap --user admin --token-file ~/operon-40-mcp/data/root/bootstrap-token"
if ($Global:LastCode -ne 0) { Say "[abort] linux bootstrap failed"; return }
$linuxPassword = ""
if ($Global:LastOut -match "One-time password:\s*(\S+)") { $linuxPassword = $Matches[1] }
$linuxPassword | & ssh "-i" $SshKey "-p" "$SshPort" "-o" "StrictHostKeyChecking=no" "-o" "BatchMode=yes" $SshTarget "~/operon-40-mcp/bin/operon auth login --user admin --password-stdin" | Out-Null
Say ("[login] linux admin rc=" + $LASTEXITCODE)
RunSsh "linux profile" "~/operon-40-mcp/bin/operon auth profile --json"
RunSsh "linux mcp-token issue" "~/operon-40-mcp/bin/operon mcp-token issue --account admin --scope '*' --expires 1h --json"
$tokenLinux = ""
if ($Global:LastOut -match '"key"\s*:\s*"([^"]+)"') { $tokenLinux = $Matches[1] }
if (-not $tokenLinux) { Say "[abort] no linux mcp token"; return }

Step "MCP stdio walkthrough on the clean Windows root"
Run "windows mcp client" "python" @((Join-Path $PSScriptRoot "mcp_walkthrough.py"), "--root", $root, "--token", $tokenWin, "--module", "operon.mcp_server", "--pythonpath", $rel, "--evidence", $Evidence)

Step "MCP stdio walkthrough on the clean Linux root over SSH"
& scp -i $SshKey -P $SshPort -o StrictHostKeyChecking=no -o BatchMode=yes (Join-Path $PSScriptRoot "mcp_walkthrough.py") "${SshTarget}:~/mcp_walkthrough.py" | Out-Null
$releaseName = Split-Path -Leaf $rel
RunSsh "linux mcp client" "mkdir -p ~/mcp-evidence && python3 ~/mcp_walkthrough.py --root ~/operon-40-mcp --token $tokenLinux --module operon.mcp_server --pythonpath /home/gavin/operon-40-mcp/releases/$releaseName --evidence ~/mcp-evidence"
& scp -i $SshKey -P $SshPort -o StrictHostKeyChecking=no -o BatchMode=yes "${SshTarget}:~/mcp-evidence/mcp-transcript.jsonl" (Join-Path $Evidence "mcp-transcript-linux.jsonl") | Out-Null

Set-Content -LiteralPath (Join-Path $Work "mcp-done.txt") -Value "ok"
Step "mcp round complete"
