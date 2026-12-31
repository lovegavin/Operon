<#
.SYNOPSIS
  Visible trial console: clean Windows + Linux roots, then the MCP stdio
  walkthrough against BOTH roots (Windows locally, Linux over SSH).
#>
param(
  [string]$RepoUrl = "http://127.0.0.1:8765/",
  [string]$SshTarget = "gavin@localhost",
  [int]$SshPort = 2222,
  [string]$SshKey = "$env:USERPROFILE\.ssh\operonsi_trial"
)
$ErrorActionPreference = "Continue"
$Work = "C:\OperonSITrial"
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
if (Test-Path "$Work\root-41-mcp") { Remove-Item -Recurse -Force "$Work\root-41-mcp" -ErrorAction SilentlyContinue }
if (Test-Path "$Work\pkg-mcp") { Remove-Item -Recurse -Force "$Work\pkg-mcp" -ErrorAction SilentlyContinue }
RunSsh "linux clean roots" "rm -rf ~/operonsi-41-mcp ~/operonsi-pkg-mcp ~/mcp-evidence && mkdir -p ~/operonsi-pkg-mcp && echo linux-roots-clean"
Say ("[clean] windows-root-exists-before-install={0}" -f (Test-Path "$Work\root-41-mcp"))
Start-Sleep -Seconds 2

Step "download the trial packages"
$WindowsZip = Join-Path $Work "operonsi-0.0.0-41-windows-x86_64.zip"
$LinuxTar = Join-Path $Work "operonsi-0.0.0-41-linux-x86_64.tar.gz"
$base = $RepoUrl.TrimEnd('/')
Invoke-WebRequest -UseBasicParsing "$base/downloads/operonsi-0.0.0-41-windows-x86_64.zip" -OutFile $WindowsZip
Invoke-WebRequest -UseBasicParsing "$base/downloads/operonsi-0.0.0-41-linux-x86_64.tar.gz" -OutFile $LinuxTar
Say ("[sha256] windows " + (Get-FileHash -Algorithm SHA256 -LiteralPath $WindowsZip).Hash.ToLower())
Say ("[sha256] linux   " + (Get-FileHash -Algorithm SHA256 -LiteralPath $LinuxTar).Hash.ToLower())

Step "install the clean Windows root"
Expand-Archive -LiteralPath $WindowsZip -DestinationPath "$Work\pkg-mcp" -Force
$root = "$Work\root-41-mcp"
Run "windows install" "python" @("$Work\pkg-mcp\scripts\install_server.py", "install", "--source", $WindowsZip, "--install-root", $root)
if ($Global:LastCode -ne 0) { Say "[abort] windows install failed"; return }
$rel = (Get-ChildItem "$root\releases" -Directory | Sort-Object Name | Select-Object -Last 1).FullName
$operonsi = Join-Path $root "bin\operonsi.cmd"
Run "windows version" $operonsi @("version", "--json")

Step "install the clean Linux root over SSH"
& scp -i $SshKey -P $SshPort -o StrictHostKeyChecking=no -o BatchMode=yes $LinuxTar "${SshTarget}:~/operonsi-41-linux.tar.gz" | Out-Null
RunSsh "linux install" "rm -rf ~/operonsi-41-mcp ~/operonsi-pkg-mcp && mkdir -p ~/operonsi-pkg-mcp && tar -xzf ~/operonsi-41-linux.tar.gz -C ~/operonsi-pkg-mcp --strip-components=1 && sh ~/operonsi-pkg-mcp/install.sh ~/operonsi-41-mcp"
if ($Global:LastCode -ne 0) { Say "[abort] linux install failed"; return }
RunSsh "linux version" "~/operonsi-41-mcp/bin/operonsi version --json"

Step "bootstrap both roots and issue MCP tokens"
Run "windows bootstrap" $operonsi @("account", "bootstrap", "--user", "admin", "--token-file", "$root\data\root\bootstrap-token")
if ($Global:LastCode -ne 0) { Say "[abort] windows bootstrap failed"; return }
$password = ""
if ($Global:LastOut -match "One-time password:\s*(\S+)") { $password = $Matches[1] }
$password | & $operonsi auth login --user admin --password-stdin | Out-Null
Say ("[login] windows admin rc=" + $LASTEXITCODE)
Run "windows mcp-token issue" $operonsi @("mcp-token", "issue", "--account", "admin", "--scope", "*", "--expires", "1h", "--json")
$tokenWin = ""
if ($Global:LastOut -match '"key"\s*:\s*"([^"]+)"') { $tokenWin = $Matches[1] }
if (-not $tokenWin) { Say "[abort] no windows mcp token"; return }
Say ("[token] windows issued={0} chars" -f $tokenWin.Length)

RunSsh "linux bootstrap" "~/operonsi-41-mcp/bin/operonsi account bootstrap --user admin --token-file ~/operonsi-41-mcp/data/root/bootstrap-token"
if ($Global:LastCode -ne 0) { Say "[abort] linux bootstrap failed"; return }
$linuxPassword = ""
if ($Global:LastOut -match "One-time password:\s*(\S+)") { $linuxPassword = $Matches[1] }
$linuxPassword | & ssh "-i" $SshKey "-p" "$SshPort" "-o" "StrictHostKeyChecking=no" "-o" "BatchMode=yes" $SshTarget "~/operonsi-41-mcp/bin/operonsi auth login --user admin --password-stdin" | Out-Null
Say ("[login] linux admin rc=" + $LASTEXITCODE)
RunSsh "linux profile" "~/operonsi-41-mcp/bin/operonsi auth profile --json"
RunSsh "linux mcp-token issue" "~/operonsi-41-mcp/bin/operonsi mcp-token issue --account admin --scope '*' --expires 1h --json"
$tokenLinux = ""
if ($Global:LastOut -match '"key"\s*:\s*"([^"]+)"') { $tokenLinux = $Matches[1] }
if (-not $tokenLinux) { Say "[abort] no linux mcp token"; return }

Step "MCP stdio walkthrough on the clean Windows root"
Run "windows mcp client" "python" @((Join-Path $PSScriptRoot "mcp_walkthrough.py"), "--root", $root, "--token", $tokenWin, "--module", "operonsi.mcp_server", "--pythonpath", $rel, "--evidence", $Evidence)

Step "MCP stdio walkthrough on the clean Linux root over SSH"
& scp -i $SshKey -P $SshPort -o StrictHostKeyChecking=no -o BatchMode=yes (Join-Path $PSScriptRoot "mcp_walkthrough.py") "${SshTarget}:~/mcp_walkthrough.py" | Out-Null
$releaseName = Split-Path -Leaf $rel
RunSsh "linux mcp client" "mkdir -p ~/mcp-evidence && python3 ~/mcp_walkthrough.py --root ~/operonsi-41-mcp --token $tokenLinux --module operonsi.mcp_server --pythonpath /home/gavin/operonsi-41-mcp/releases/$releaseName --evidence ~/mcp-evidence"
& scp -i $SshKey -P $SshPort -o StrictHostKeyChecking=no -o BatchMode=yes "${SshTarget}:~/mcp-evidence/mcp-transcript.jsonl" (Join-Path $Evidence "mcp-transcript-linux.jsonl") | Out-Null

Set-Content -LiteralPath (Join-Path $Work "mcp-done.txt") -Value "ok"
Step "mcp round complete"
