# One-line installer for Windows PowerShell:
#   irm https://raw.githubusercontent.com/yzw15/sse-keepalive-fix/main/install.ps1 | iex
param(
    [switch]$SkillOnly,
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
Write-Host "==> Downloading sse-keepalive-fix to $ScriptPath"
Invoke-WebRequest -UseBasicParsing "$RepoRaw/skills/sse-keepalive-fix/scripts/sse_keepalive.py" -OutFile $ScriptPath

function Install-SkillTo([string]$BaseDir) {
    $SkillDir = Join-Path $BaseDir "skills\sse-keepalive-fix"
    New-Item -ItemType Directory -Force -Path (Join-Path $SkillDir "scripts") | Out-Null
    New-Item -ItemType Directory -Force -Path (Join-Path $SkillDir "references") | Out-Null
    Invoke-WebRequest -UseBasicParsing "$RepoRaw/skills/sse-keepalive-fix/SKILL.md" -OutFile (Join-Path $SkillDir "SKILL.md")
    Copy-Item $ScriptPath (Join-Path $SkillDir "scripts\sse_keepalive.py") -Force
    Invoke-WebRequest -UseBasicParsing "$RepoRaw/skills/sse-keepalive-fix/references/root-cause.md" -OutFile (Join-Path $SkillDir "references\root-cause.md")
    Invoke-WebRequest -UseBasicParsing "$RepoRaw/skills/sse-keepalive-fix/references/clash-verge-templates.md" -OutFile (Join-Path $SkillDir "references\clash-verge-templates.md")
    Write-Host "    Installed Agent Skill -> $SkillDir"
}

Write-Host "==> Detecting AI Agent skill directories..."
$Found = $false
foreach ($Dir in @(
    (Join-Path $HOME ".gemini\config"),
    (Join-Path $HOME ".codex"),
    (Join-Path $HOME ".claude"),
    (Join-Path $HOME ".cursor")
)) {
    if (Test-Path $Dir) {
        Install-SkillTo $Dir
        $Found = $true
    }
}
if (-not $Found) {
    Install-SkillTo (Join-Path $HOME ".gemini\config")
}

if ($SkillOnly -or $NoRun) {
    Write-Host "`nDone! Run: python `"$ScriptPath`" auto"
    exit 0
}

Write-Host "`n==> Running sse-keepalive-fix auto..."
if ($DryRun) {
    & $Python.Source $ScriptPath auto --dry-run
} else {
    & $Python.Source $ScriptPath auto
}
