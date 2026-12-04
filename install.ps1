# One-line installer for Windows PowerShell:
#   irm https://raw.githubusercontent.com/yzw15/sse-keepalive-fix/main/install.ps1 | iex
param(
    [switch]$NoRun,
    [switch]$DryRun
)

$ErrorActionPreference = "Stop"
$RepoRaw = "https://raw.githubusercontent.com/yzw15/sse-keepalive-fix/main"
$InstallDir = Join-Path $HOME ".local\bin"
$ScriptPath = Join-Path $InstallDir "sse-keepalive-fix.py"

$Python = Get-Command python -ErrorAction SilentlyContinue
if (-not $Python) { $Python = Get-Command python3 -ErrorAction SilentlyContinue }
if (-not $Python) {
    Write-Error "Python 3.9+ is required. Install Python from https://www.python.org/downloads/ and re-run."
    exit 1
}

New-Item -ItemType Directory -Force -Path $InstallDir | Out-Null
Write-Host "==> Installing sse-keepalive-fix to $ScriptPath"
Invoke-WebRequest -UseBasicParsing "$RepoRaw/sse_keepalive_fix/cli.py" -OutFile $ScriptPath

if ($NoRun) {
    Write-Host "`nDone! Run: python `"$ScriptPath`" auto"
    exit 0
}

Write-Host "`n==> Running sse-keepalive-fix auto..."
if ($DryRun) {
    & $Python.Source $ScriptPath auto --dry-run
} else {
    & $Python.Source $ScriptPath auto
}
