param(
  [string]$DownloadsUrl = 'http://127.0.0.1:8765/downloads',
  [string]$Work = 'C:\OperonSITrial',
  [string]$SshKey = "$env:USERPROFILE\.ssh\operonsi_trial",
  [int]$SshPort = 2222,
  [Parameter(Mandatory = $true)]
  [ValidateRange(1, [int]::MaxValue)]
  [int]$Build,
  [Parameter(Mandatory = $true)]
  [string]$ReleaseDir
)
$ErrorActionPreference = 'Stop'
function Step($text) {
  Write-Host ""; Write-Host "== $text" -ForegroundColor Cyan
  Add-Content -LiteralPath (Join-Path $Work 'demo-steps.txt') -Value ("{0}  {1}" -f (Get-Date -Format 'HH:mm:ss'), $text)
  Start-Sleep -Seconds 2
}
function Show($text) { Write-Host $text; Start-Sleep -Seconds 1 }
function OperonSIRun([string]$StdinFile, [string[]]$Arguments) {
  $out = Join-Path $Work ("operonsi-{0}.out" -f [guid]::NewGuid().ToString('N').Substring(0,8))
  $argv = @('/c', "`"$root\bin\operonsi.cmd`"") + $Arguments
  $proc = Start-Process -FilePath cmd.exe -ArgumentList $argv -RedirectStandardInput $StdinFile -RedirectStandardOutput $out -NoNewWindow -Wait -PassThru
  $text = Get-Content -LiteralPath $out -Raw
  Remove-Item -LiteralPath $out -Force
  return @{ rc = $proc.ExitCode; text = $text }
}

Step '1/6 list trial downloads'
$listing = Invoke-RestMethod -Uri 'http://127.0.0.1:8765/api/downloads'
$listing.files | ForEach-Object { Show ("{0}  {1} bytes  sha256={2}" -f $_.name, $_.bytes, $_.sha256) }

Step '2/6 download Windows and Linux packages from the trial page'
$dir = Join-Path $env:TEMP "operonsi-trial-$Build"
New-Item -ItemType Directory -Force -Path $dir | Out-Null
$win = $listing.files | Where-Object { $_.platform -eq 'windows' } | Select-Object -First 1
$lin = $listing.files | Where-Object { $_.platform -eq 'linux' } | Select-Object -First 1
$winPath = Join-Path $dir $win.name
$linPath = Join-Path $dir $lin.name
Invoke-WebRequest -Uri ("http://127.0.0.1:8765/downloads/" + $win.name) -OutFile $winPath
Invoke-WebRequest -Uri ("http://127.0.0.1:8765/downloads/" + $lin.name) -OutFile $linPath
foreach ($pair in @(@($winPath, $win.sha256), @($linPath, $lin.sha256))) {
  $actual = (Get-FileHash -Algorithm SHA256 -LiteralPath $pair[0]).Hash.ToLower()
  Show ("downloaded {0} sha256={1} match={2}" -f (Split-Path $pair[0] -Leaf), $actual, ($actual -eq $pair[1]))
}

Step '3/6 clean Windows root install'
$root = Join-Path $Work "root-$Build"
if (Test-Path $root) { Remove-Item -Recurse -Force $root }
$pkg = Join-Path $Work "pkg-$Build"
if (Test-Path $pkg) { Remove-Item -Recurse -Force $pkg }
Expand-Archive -LiteralPath $winPath -DestinationPath $pkg -Force
Push-Location $pkg
python "$pkg\scripts\install_server.py" install --install-root $root --source $winPath
Pop-Location
& "$root\bin\operonsi.cmd" version --json
Show ("clean Windows root: {0}" -f $root)

Step '4b/6 create the first owner account (recorded bootstrap)'
$bootstrap = & "$root\bin\operonsi.cmd" account bootstrap --user admin --token-file "$root\data\root\bootstrap-token" 2>&1
$bootstrap | ForEach-Object { Write-Host $_ }
$match = ($bootstrap | Select-String -Pattern 'One-time password:\s*(\S+)').Matches
if ($match.Count -gt 0) {
  Set-Content -LiteralPath (Join-Path $Work 'admin-password.txt') -Value $match[0].Groups[1].Value -NoNewline
  Show 'owner password captured for the UI sign-in step'
}

Step '4c/6 install the operator library from the shipped wheel (Windows)'
$wheelName = 'operonsi_library-operonsi-seed-1.0.0-py3-none-any.whl'
$wheel = Join-Path $Work $wheelName
$releaseWheel = Join-Path $ReleaseDir $wheelName
if (-not (Test-Path -LiteralPath $releaseWheel -PathType Leaf)) { throw "Operator library wheel not found: $releaseWheel" }
Copy-Item -LiteralPath $releaseWheel -Destination $wheel -Force
$pw = (Get-Content -LiteralPath (Join-Path $Work 'admin-password.txt') -Raw).Trim()
$pwFile = Join-Path $Work 'pw.tmp'
Set-Content -LiteralPath $pwFile -Value $pw -NoNewline
$empty = Join-Path $Work 'empty.tmp'
Set-Content -LiteralPath $empty -Value '' -NoNewline
$login = OperonSIRun $pwFile @('login', '--user', 'admin', '--password-stdin', '--json')
Show ("login rc={0} logged_in={1}" -f $login.rc, (($login.text | ConvertFrom-Json).logged_in))
$issued = OperonSIRun $pwFile @('elevated', 'issue', '--purpose', 'library-installer.install', '--password-stdin', '--json')
$ticket = ($issued.text | ConvertFrom-Json).token
$install = OperonSIRun $empty @('--ticket', $ticket, '--json', 'library-installer', 'install', '--file', $wheel)
$doc = $install.text | ConvertFrom-Json
$ops = OperonSIRun $empty @('--json', 'operator', 'list')
$opCount = @(($ops.text | ConvertFrom-Json).operators).Count
Show ("Windows library {0} {1} digest={2}; operators={3}" -f $doc.name, $doc.version, $doc.digest, $opCount)
Remove-Item -LiteralPath $pwFile, $empty -Force

Step '4d/6 install the same library on the Linux server (from scratch)'
& scp -i $SshKey -P $SshPort -o StrictHostKeyChecking=no -o BatchMode=yes $wheel "gavin@localhost:/tmp/$wheelName"
& scp -i $SshKey -P $SshPort -o StrictHostKeyChecking=no -o BatchMode=yes (Join-Path $PSScriptRoot 'install_seed_library.sh') "gavin@localhost:/tmp/install_seed_library.sh"
& ssh -i $SshKey -p $SshPort -o StrictHostKeyChecking=no -o BatchMode=yes gavin@localhost "for i in 1 2 3 4 5; do [ -f /tmp/install_seed_library.sh ] && [ -f /tmp/$wheelName ] && break; sleep 1; done; bash /tmp/install_seed_library.sh ~/operonsi-$Build /tmp/$wheelName"

Step '4e/6 SSH to the Linux server and install the Linux package'
& scp -i $SshKey -P $SshPort -o StrictHostKeyChecking=no -o BatchMode=yes $linPath "gavin@localhost:/tmp/$($lin.name)"
& ssh -i $SshKey -p $SshPort -o StrictHostKeyChecking=no -o BatchMode=yes gavin@localhost "rm -rf ~/operonsi-pkg-$Build ~/operonsi-$Build && mkdir -p ~/operonsi-pkg-$Build && tar xzf /tmp/$($lin.name) -C ~/operonsi-pkg-$Build --strip-components=1 && sh ~/operonsi-pkg-$Build/install.sh ~/operonsi-$Build && ~/operonsi-$Build/bin/operonsi version --json"

Step '5/6 start the installed Studio (Windows)'
$rel = Join-Path $root "releases\$Build"
$studio = Start-Process -FilePath python -ArgumentList @("$rel\scripts\host_http.py", '--root', $root, '--host', '127.0.0.1', '--port', '8766') -WorkingDirectory $rel -WindowStyle Hidden -PassThru
for ($i = 0; $i -lt 60; $i++) {
  try { Invoke-RestMethod -Uri 'http://127.0.0.1:8766/health' | Out-Null; break } catch { Start-Sleep -Milliseconds 500 }
}
Show ("installed Studio running on http://127.0.0.1:8766 (pid {0})" -f $studio.Id)

Step '6/6 hand over to the browser UI walkthrough'
Write-Host 'UI walkthrough is driven by scripts/run_ui_e2e.py (bootstrap, sign in, pages, command, receipt).'
Write-Host 'This console stays open as the recorded operator terminal. Press Ctrl+C to end.'
while ($true) { Start-Sleep -Seconds 30 }
