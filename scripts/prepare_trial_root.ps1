# Prepare a clean Windows trial root from the shipped package and seed library.
param(
  [Parameter(Mandatory=$true)][string]$Root,
  [Parameter(Mandatory=$true)][string]$Zip,
  [Parameter(Mandatory=$true)][string]$Wheel
)
$ErrorActionPreference = 'Stop'
$work = Split-Path -Parent $Root
$tag = "prepare-trial-root $(Get-Date -Format o)"
Write-Host $tag
if (Test-Path $Root) { Remove-Item -Recurse -Force $Root }
$stage = Join-Path $work ("stage-" + [guid]::NewGuid().ToString('N').Substring(0,8))
Expand-Archive -LiteralPath $Zip -DestinationPath $stage -Force
Set-Location $stage
python scripts\install_server.py install --install-root $Root --source $Zip | Out-Null
$rootCmd = Join-Path $Root 'bin\operonsi.cmd'
$out = & $rootCmd account bootstrap --user admin --token-file (Join-Path $Root 'data\root\bootstrap-token') 2>&1 | Out-String
$m = [regex]::Match($out, 'One-time password:\s*(\S+)')
if (-not $m.Success) { throw 'bootstrap did not yield an owner password' }
$pwFile = Join-Path $work 'admin-password.txt'
Set-Content -LiteralPath $pwFile -Value $m.Groups[1].Value -NoNewline
$empty = Join-Path $work 'empty.tmp'
Set-Content -LiteralPath $empty -Value '' -NoNewline
function OperonSIRun([string]$StdinFile, [string[]]$Arguments) {
  $o = Join-Path $work ("op-{0}.out" -f [guid]::NewGuid().ToString('N').Substring(0,8))
  $argv = @('/c', "`"$rootCmd`"") + $Arguments
  $p = Start-Process -FilePath cmd.exe -ArgumentList $argv -RedirectStandardInput $StdinFile -RedirectStandardOutput $o -NoNewWindow -Wait -PassThru
  $text = Get-Content -LiteralPath $o -Raw
  Remove-Item -LiteralPath $o -Force
  return @{ rc = $p.ExitCode; text = $text }
}
$login = OperonSIRun $pwFile @('login', '--user', 'admin', '--password-stdin', '--json')
$issued = OperonSIRun $pwFile @('elevated', 'issue', '--purpose', 'library-installer.install', '--password-stdin', '--json')
$ticket = ($issued.text | ConvertFrom-Json).token
$wheelName = Split-Path -Leaf $Wheel
$wheelCopy = Join-Path $work $wheelName
if ($wheelCopy -ne $Wheel) { Copy-Item -LiteralPath $Wheel -Destination $wheelCopy -Force }
$install = OperonSIRun $empty @('--ticket', $ticket, '--json', 'library-installer', 'install', '--file', $wheelCopy)
$doc = $install.text | ConvertFrom-Json
$ops = OperonSIRun $empty @('--json', 'operator', 'list')
$count = @(($ops.text | ConvertFrom-Json).operators).Count
$lines = @(
  "bootstrap: administrator 'admin' created (one-time password captured)",
  "login: rc $($login.rc)",
  "library-installer install: rc $($install.rc) name=$($doc.name) version=$($doc.version) digest=$($doc.digest)",
  "operator list: $count operators"
)
Set-Content -LiteralPath (Join-Path $work 'demo-steps.txt') -Value $lines
[ordered]@{
  root = $Root
  password_file = $pwFile
  login_rc = $login.rc
  library_rc = $install.rc
  library_name = $doc.name
  library_version = $doc.version
  library_digest = $doc.digest
  operators = $count
} | ConvertTo-Json -Depth 4 | Set-Content -LiteralPath (Join-Path $work 'prepare-result.json')
Get-Content -LiteralPath (Join-Path $work 'prepare-result.json') -Raw
