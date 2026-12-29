# Creates the Windows scheduled task "TripLog hourly pull" in the DISABLED state.
# Nothing runs until the task is enabled by hand (see scheduler/README.md).
#
# The task runs whether or not you are logged in, so Windows asks for your Windows
# password. The password is typed into a hidden prompt and is not saved in this file.
# Run this script in PowerShell under the account that owns the TripLog folder.

$ErrorActionPreference = 'Stop'
$TaskName = 'TripLog hourly pull'
$ProjectDir = Split-Path -Parent $PSScriptRoot
$Script = Join-Path $ProjectDir 'scheduler\run_hourly.ps1'

if (-not (Test-Path $Script)) { throw "Cannot find $Script" }

$action = New-ScheduledTaskAction -Execute 'powershell.exe' `
    -Argument "-NoProfile -NonInteractive -WindowStyle Hidden -ExecutionPolicy Bypass -File `"$Script`"" `
    -WorkingDirectory $ProjectDir

# Every hour, starting at the next full hour.
$start = (Get-Date).Date.AddHours((Get-Date).Hour + 1)
$trigger = New-ScheduledTaskTrigger -Once -At $start -RepetitionInterval (New-TimeSpan -Hours 1)

# IgnoreNew: if a run is still going, the next start is skipped.
# StartWhenAvailable: if the PC was off at the scheduled time, run once when it can, not once per missed hour.
# Hidden, and a 50-minute limit so a stuck run cannot block the next hours forever.
$settings = New-ScheduledTaskSettingsSet -Hidden -MultipleInstances IgnoreNew -StartWhenAvailable `
    -ExecutionTimeLimit (New-TimeSpan -Minutes 50) -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries

$account = "$env:USERDOMAIN\$env:USERNAME"
$typed = Read-Host "Windows password for $account (needed to run whether or not you are logged in)" -AsSecureString
$password = [System.Net.NetworkCredential]::new('', $typed).Password

Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $trigger -Settings $settings `
    -User $account -Password $password -RunLevel Limited -Force | Out-Null
$password = $null

Disable-ScheduledTask -TaskName $TaskName | Out-Null
$task = Get-ScheduledTask -TaskName $TaskName
Write-Host "Created task '$TaskName'. State: $($task.State). It will not run until you enable it."
