#Requires -Version 5.1
<#
.SYNOPSIS
  Install, update or uninstall Operon 0.0.0 on Windows.

.DESCRIPTION
  Thin wrapper around ``scripts/install_server.py`` (the only component that
  replaces the application tree).  After a successful install it asks the
  installed launcher to register the headless host service; when the service
  command is not available in this build it falls back to a logon scheduled
  task so the root still drains its mailbox.

  Layout and exit codes follow docs/design/OPERON-MODEL-0.0.0.md section 10:
  0 success, 1 runtime failure, 2 usage, 3 target, 4 port.
#>
[CmdletBinding()]
param(
    [ValidateSet('install', 'update', 'uninstall', 'status', 'rollback', 'list')]
    [string]$Action = 'install',
    [string]$Source = '',
    [string]$InstallRoot = '',
    [string]$DataRoot = '',
    [string]$BootstrapTokenOut = '',
    [switch]$Silent,
    [switch]$Yes,
    [switch]$PurgeData,
    [switch]$KeepData,
    [switch]$NoService
)

$ErrorActionPreference = 'Stop'

function Get-PythonCommand {
    if ($env:OPERON_INSTALLER_PYTHON) { return @($env:OPERON_INSTALLER_PYTHON) }
    $command = Get-Command python -ErrorAction SilentlyContinue
    if ($command) { return @($command.Source) }
    $launcher = Get-Command py -ErrorAction SilentlyContinue
    if ($launcher) { return @($launcher.Source, '-3') }
    throw 'python 3 is required to run the Operon installer (set OPERON_INSTALLER_PYTHON)'
}

$server = Join-Path $PSScriptRoot 'install_server.py'
if (-not (Test-Path -LiteralPath $server)) { throw "install_server.py not found next to $PSCommandPath" }

$arguments = @($server, $Action)
switch ($Action) {
    'install' {
        if (-not $Source) { throw '-Source PATH is required for -Action install' }
        $arguments += @('--source', (Resolve-Path -LiteralPath $Source).Path)
        if ($DataRoot) { $arguments += @('--data-root', $DataRoot) }
        if ($BootstrapTokenOut) { $arguments += @('--bootstrap-token-out', $BootstrapTokenOut) }
    }
    'update' {
        if (-not $Source) { throw '-Source PATH is required for -Action update' }
        $arguments += @('--source', (Resolve-Path -LiteralPath $Source).Path)
    }
    'uninstall' {
        if (-not $Yes) { throw '-Action uninstall needs -Yes (it removes the application tree)' }
        $arguments += @('--yes')
        if ($PurgeData) { $arguments += @('--purge-data') }
        if ($KeepData) { $arguments += @('--keep-data') }
    }
}
if ($InstallRoot) { $arguments += @('--install-root', $InstallRoot) }
if ($Silent) { $arguments += @('--silent') }

$python = Get-PythonCommand
& $python[0] @($python[1..($python.Count - 1)] + $arguments)
$code = $LASTEXITCODE
if ($code -ne 0) { exit $code }

if ($Action -ne 'install' -or $NoService) { exit 0 }

# Headless host: prefer the model's host.service contract; fall back to a
# per-user logon task while the service command is not implemented.
$root = if ($InstallRoot) { $InstallRoot } else { Join-Path $env:LOCALAPPDATA 'Operon' }
$launcher = Join-Path $root 'bin\operon.cmd'
if (-not (Test-Path -LiteralPath $launcher)) {
    Write-Warning "launcher not found at $launcher; start the host manually"
    exit 0
}

$serviceReady = $false
try {
    & $launcher host service install --start | Out-Host
    $serviceReady = ($LASTEXITCODE -eq 0)
} catch {
    $serviceReady = $false
}
if ($serviceReady) { exit 0 }

Write-Warning 'host.service is not available in this build; registering a logon task instead'
try {
    $taskAction = New-ScheduledTaskAction -Execute $launcher -Argument 'host run'
    $trigger = New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME
    Register-ScheduledTask -TaskName 'OperonHost' -Action $taskAction -Trigger $trigger -Force | Out-Null
} catch {
    Write-Warning "could not register the OperonHost task: $($_.Exception.Message)"
    Write-Warning "start the host manually with: `"$launcher`" host run"
}
exit 0
