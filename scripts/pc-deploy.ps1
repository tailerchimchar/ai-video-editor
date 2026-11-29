<#
pc-deploy: bring this PC up to date with master.

Run from any folder in PowerShell:

    powershell -ExecutionPolicy Bypass -File C:\Users\taile\source\repos\ai-video-editor\scripts\pc-deploy.ps1

(From the Claude Code prompt with the `!` prefix, write the path with forward
slashes: Git Bash eats backslashes.)

What it does, in order (each step prints what it did):
  1. Code checkout (C:\Users\taile\source\repos\ai-video-editor): git pull. This is what
     the web dev server on :5173 serves, so the page updates by itself. If the pull
     changed web/package.json or web/bun.lock, runs `bun install` in web/.
  2. Runner checkout (C:\Users\taile\source\repos\ai-video-editor-runner): fetch and
     check out origin/master (detached, pinned). This is what the AVE API and the
     Grok runner scheduled tasks run from.
  3. Stops both tasks (and kills dev.exe / grokbot-runner.exe if they linger).
  4. `uv sync` in the runner's api/ so new Python deps are installed.
  5. Starts both tasks again and waits for http://127.0.0.1:8000/health.

Stops at the first failure and says which step failed. Nothing here renders
anything, runs tests, or touches the workspace videos.
#>

$ErrorActionPreference = 'Stop'
$Code   = 'C:\Users\taile\source\repos\ai-video-editor'
$Runner = 'C:\Users\taile\source\repos\ai-video-editor-runner'
$Api    = 'http://127.0.0.1:8000/health'

function Step($n, $text) { Write-Host ""; Write-Host "[$n] $text" -ForegroundColor Cyan }
function Fail($text) { Write-Host "FAILED: $text" -ForegroundColor Red; exit 1 }

# Runs a native exe and returns its combined output as strings. Native stderr
# must not throw under $ErrorActionPreference = 'Stop' (git and uv both chat on
# stderr while succeeding), so the preference is relaxed inside this scope only.
# The exit code lands in $script:NativeExit.
function Invoke-Native([string]$exe, [string[]]$argList) {
    $ErrorActionPreference = 'Continue'
    $out = & $exe @argList 2>&1 | ForEach-Object { "$_" }
    $script:NativeExit = $LASTEXITCODE
    return $out
}

# Named Invoke-Git, not Git: PowerShell function names are case-insensitive,
# so a function called Git that runs `git` calls itself until the stack dies.
function Invoke-Git($dir, [string[]]$gitArgs) {
    $out = Invoke-Native 'git' (@('-C', $dir) + $gitArgs)
    if ($script:NativeExit -ne 0) { Fail "git $($gitArgs -join ' ') in $dir`n$($out -join "`n")" }
    return $out
}

# 1. code checkout
Step 1 "pull the code checkout ($Code)"
Set-Location $Code
$branch = (Invoke-Git $Code @('rev-parse', '--abbrev-ref', 'HEAD')) | Select-Object -Last 1
if ($branch -ne 'master') { Write-Host "  note: this checkout is on '$branch', pulling that branch" -ForegroundColor Yellow }
$before = (Invoke-Git $Code @('rev-parse', 'HEAD')) | Select-Object -Last 1
Invoke-Native 'git' @('-C', $Code, 'rev-parse', '--abbrev-ref', '@{u}') | Out-Null
if ($script:NativeExit -ne 0) { Write-Host "  note: '$branch' has no upstream, nothing to pull" -ForegroundColor Yellow }
else { Invoke-Git $Code @('pull', '--ff-only') | ForEach-Object { Write-Host "  $_" } }
$after = (Invoke-Git $Code @('rev-parse', 'HEAD')) | Select-Object -Last 1
if ($before -eq $after) { Write-Host "  already up to date at $($after.Substring(0,7))" }
else {
    Write-Host "  $($before.Substring(0,7)) -> $($after.Substring(0,7))"
    $changed = Invoke-Git $Code @('diff', '--name-only', $before, $after)
    if ($changed -match '^web/(package\.json|bun\.lock)$') {
        Write-Host "  web dependencies changed: bun install"
        Set-Location (Join-Path $Code 'web')
        Invoke-Native 'bun' @('install') | ForEach-Object { Write-Host "  $_" }
        if ($script:NativeExit -ne 0) { Fail 'bun install' }
    }
}

# 2. runner checkout
Step 2 "point the runner checkout at origin/master ($Runner)"
Set-Location $Runner
Invoke-Git $Runner @('fetch', '--quiet', 'origin') | Out-Null
$target = (Invoke-Git $Runner @('rev-parse', 'origin/master')) | Select-Object -Last 1
$current = (Invoke-Git $Runner @('rev-parse', 'HEAD')) | Select-Object -Last 1
if ($current -eq $target) { Write-Host "  already at $($target.Substring(0,7))" }
else {
    Invoke-Git $Runner @('checkout', '--quiet', '--detach', $target) | Out-Null
    Write-Host "  $($current.Substring(0,7)) -> $($target.Substring(0,7))"
}

# 3. stop the services
Step 3 'stop AVE API and AVE Grok Runner'
foreach ($t in 'AVE API', 'AVE Grok Runner') {
    try { Stop-ScheduledTask -TaskName $t -ErrorAction Stop; Write-Host "  stopped task '$t'" } catch { Write-Host "  task '$t' was not running" }
}
foreach ($p in 'dev.exe', 'grokbot-runner.exe') {
    Invoke-Native 'taskkill' @('/T', '/F', '/IM', $p) | Out-Null
}

# 4. python deps
Step 4 'uv sync in the runner api/'
Set-Location (Join-Path $Runner 'api')
$sync = Invoke-Native 'uv' @('sync')
$sync | Select-Object -Last 1 | ForEach-Object { Write-Host "  $_" }
if ($script:NativeExit -ne 0) { Fail "uv sync`n$($sync -join "`n")" }

# 5. start and check
Step 5 'start the services and wait for the API'
foreach ($t in 'AVE API', 'AVE Grok Runner') {
    Start-ScheduledTask -TaskName $t
    Write-Host "  started task '$t'"
}
$ok = $false
for ($i = 0; $i -lt 30; $i++) {
    Start-Sleep -Seconds 1
    try { $r = Invoke-WebRequest -UseBasicParsing -Uri $Api -TimeoutSec 2; if ($r.StatusCode -eq 200) { $ok = $true; break } } catch { }
}
if (-not $ok) { Fail "the API did not answer at $Api within 30 s (check Task Scheduler > 'AVE API')" }
Write-Host "  API up at $Api"

Set-Location $Code
Write-Host ""
Write-Host "done: code $($after.Substring(0,7)), runner $($target.Substring(0,7))" -ForegroundColor Green
