param(
  [string]$DownloadsUrl = 'http://127.0.0.1:8765/downloads',
  [string]$Work = 'C:\OperonTrial',
  [string]$SshKey = "$env:USERPROFILE\.ssh\operon_trial",
  [int]$SshPort = 2222,
  [int]$Build = 40
)
$ErrorActionPreference = 'Stop'
function Step($text) {
  Write-Host ""; Write-Host "== $text" -ForegroundColor Cyan
  Add-Content -LiteralPath (Join-Path $Work 'demo-steps.txt') -Value ("{0}  {1}" -f (Get-Date -Format 'HH:mm:ss'), $text)
  Start-Sleep -Seconds 2
}
function Show($text) { Write-Host $text; Start-Sleep -Seconds 1 }

Step '1/6 list trial downloads'
$listing = Invoke-RestMethod -Uri 'http://127.0.0.1:8765/api/downloads'
$listing.files | ForEach-Object { Show ("{0}  {1} bytes  sha256={2}" -f $_.name, $_.bytes, $_.sha256) }

Step '2/6 download Windows and Linux packages from the trial page'
$dir = Join-Path $env:TEMP "operon-trial-$Build"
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
& "$root\bin\operon.cmd" version --json
Show ("clean Windows root: {0}" -f $root)

Step '4b/6 create the first owner account (recorded bootstrap)'
$bootstrap = & "$root\bin\operon.cmd" account bootstrap --user admin --token-file "$root\data\root\bootstrap-token" 2>&1
$bootstrap | ForEach-Object { Write-Host $_ }
$match = ($bootstrap | Select-String -Pattern 'One-time password:\s*(\S+)').Matches
if ($match.Count -gt 0) {
  Set-Content -LiteralPath (Join-Path $Work 'admin-password.txt') -Value $match[0].Groups[1].Value -NoNewline
  Show 'owner password captured for the UI sign-in step'
}

Step '4/6 SSH to the Linux server and install the Linux package'
& scp -i $SshKey -P $SshPort -o StrictHostKeyChecking=no -o BatchMode=yes $linPath "gavin@localhost:/tmp/$($lin.name)"
& ssh -i $SshKey -p $SshPort -o StrictHostKeyChecking=no -o BatchMode=yes gavin@localhost "rm -rf ~/operon-pkg-$Build ~/operon-$Build && mkdir -p ~/operon-pkg-$Build && tar xzf /tmp/$($lin.name) -C ~/operon-pkg-$Build --strip-components=1 && sh ~/operon-pkg-$Build/install.sh ~/operon-$Build && ~/operon-$Build/bin/operon version --json"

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
