$ErrorActionPreference = "Stop"
$Work = "C:\OperonSITrial\verify56"
$Root = "C:\OperonSITrial\root-fetch56b"
$Pkg = Join-Path $Work "pkg"
if (Test-Path $Work) { Remove-Item $Work -Recurse -Force }
New-Item -ItemType Directory -Path $Pkg -Force | Out-Null
if (Test-Path $Root) { Remove-Item $Root -Recurse -Force }
Expand-Archive -Path ("C:\OperonSITrial\operonsi-0.0.0-56-windows-x86_64.zip") -DestinationPath $Pkg -Force
Push-Location $Pkg
& python install.py $Root | Write-Host
if ($LASTEXITCODE -ne 0) { throw "install failed $LASTEXITCODE" }
Pop-Location
$env:PYTHONPATH = ""
$env:PYTHONIOENCODING = "utf-8"
$bin = Join-Path $Root "bin\operonsi.cmd"
$pwFile = Join-Path $Work "password.txt"
$tokenFile = Join-Path $Root "data\root\bootstrap-token"
& $bin --json account bootstrap-token --token-file $tokenFile | Out-Null
cmd /c "`"$bin`" --json account bootstrap --user admin --token-file `"$tokenFile`" > `"$pwFile`" 2>&1" | Out-Null
$pw = ([regex]::Match((Get-Content $pwFile -Raw), "one-time password for '[^']+':\s*(\S+)")).Groups[1].Value
if (-not $pw) { $pw = ([regex]::Match((Get-Content $pwFile -Raw), '"password"\s*:\s*"([^"]+)"')).Groups[1].Value }
if (-not $pw) { throw "no password" }
$login = $pw | & $bin --json login --user admin --password-stdin | ConvertFrom-Json
Write-Host ("login={0}" -f $login.logged_in)
$ticket = $pw | & $bin --json elevated issue --purpose library-installer.install --password-stdin | ConvertFrom-Json
$inst = & $bin --ticket $ticket.token --json library-installer install --file "C:\OperonSITrial\operonsi_library-operonsi-seed-0.0.0-py3-none-any.whl" | ConvertFrom-Json
if ($inst -and $inst.digest) { Write-Host ("library={0} digest={1}" -f $inst.name, $inst.digest.Substring(0,12)) } else { Write-Host "library install failed" }
$dry = & $bin --json library-installer fetch-assets --dry-run | ConvertFrom-Json
Write-Host ("dry-run files={0} pending={1} bytes_pending={2}" -f $dry.files_total, $dry.files_pending, $dry.bytes_pending)
$dry | ConvertTo-Json -Depth 6 | Set-Content (Join-Path $Work "dry-run.json") -Encoding UTF8
