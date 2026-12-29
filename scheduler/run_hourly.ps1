# Runs one TripLog hourly pull from the repository that contains this script and writes a log file.
# Windows Task Scheduler starts this script. It does not show a window when the task is hidden.
# The Unsplash key is read by Python from the UNSPLASH_ACCESS_KEY environment variable.
# This script never prints or writes the key.

$ErrorActionPreference = 'Stop'
$ProjectDir = Split-Path -Parent $PSScriptRoot
$LogDir = Join-Path $ProjectDir 'logs'
$LogFile = Join-Path $LogDir ('hourly-' + (Get-Date -Format 'yyyy-MM') + '.log')

function Write-Log([string]$Message) {
    $stamp = Get-Date -Format 'yyyy-MM-dd HH:mm:ss zzz'
    Add-Content -Path $LogFile -Value "$stamp  $Message" -Encoding UTF8
}

try {
    New-Item -ItemType Directory -Force -Path $LogDir | Out-Null
    Set-Location $ProjectDir
    Write-Log 'Hourly pull started.'

    # uv may be installed per user; Task Scheduler does not always have the same PATH.
    $uv = (Get-Command uv -ErrorAction SilentlyContinue).Source
    if (-not $uv) {
        $candidate = Join-Path $env:USERPROFILE '.local\bin\uv.exe'
        if (Test-Path $candidate) { $uv = $candidate }
    }
    if (-not $uv) { throw 'uv was not found. Install uv or add it to PATH.' }

    $output = & $uv run python -m triplog.hourly --scheduled 2>&1
    $code = $LASTEXITCODE
    foreach ($line in $output) { Write-Log ([string]$line) }
    Write-Log "Hourly pull finished with exit code $code."
    exit $code
}
catch {
    Write-Log ("Hourly pull failed: " + $_.Exception.Message)
    exit 1
}
