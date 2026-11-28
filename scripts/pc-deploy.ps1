<#
pc-deploy: bring this PC up to date with master.

Run from any folder in PowerShell:

    powershell -ExecutionPolicy Bypass -File C:\Users\taile\source\repos\ai-video-editor\scripts\pc-deploy.ps1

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
function Git($dir, [string[]]$args) {
    $out = & git -C $dir @args 2>&1
    if ($LASTEXITCODE -ne 0) { Fail "git $($args -join ' ') in $dir`n$out" }
    return $out
}

# 1. code checkout
Step 1 "pull the code checkout ($Code)"
Set-Location $Code
$branch = (Git $Code @('rev-parse', '--abbrev-ref', 'HEAD')) | Select-Object -Last 1
if ($branch -ne 'master') { Write-Host "  note: this checkout is on '$branch', pulling that branch" -ForegroundColor Yellow }
$before = (Git $Code @('rev-parse', 'HEAD')) | Select-Object -Last 1
& git -C $Code rev-parse --abbrev-ref '@{u}' 2>$null | Out-Null
if ($LASTEXITCODE -ne 0) { Write-Host "  note: '$branch' has no upstream, nothing to pull" -ForegroundColor Yellow }
else { Git $Code @('pull', '--ff-only') | ForEach-Object { "  $_" } }
$after = (Git $Code @('rev-parse', 'HEAD')) | Select-Object -Last 1
if ($before -eq $after) { Write-Host "  already up to date at $($after.Substring(0,7))" }
else {
    Write-Host "  $($before.Substring(0,7)) -> $($after.Substring(0,7))"
    $changed = Git $Code @('diff', '--name-only', $before, $after)
    if ($changed -match '^web/(package\.json|bun\.lock)$') {
        Write-Host "  web dependencies changed: bun install"
        Set-Location (Join-Path $Code 'web')
        & bun install
        if ($LASTEXITCODE -ne 0) { Fail 'bun install' }
    }
}

# 2. runner checkout
Step 2 "point the runner checkout at origin/master ($Runner)"
Set-Location $Runner
Git $Runner @('fetch', '--quiet', 'origin') | Out-Null
$target = (Git $Runner @('rev-parse', 'origin/master')) | Select-Object -Last 1
$current = (Git $Runner @('rev-parse', 'HEAD')) | Select-Object -Last 1
if ($current -eq $target) { Write-Host "  already at $($target.Substring(0,7))" }
else {
    Git $Runner @('checkout', '--quiet', '--detach', $target) | Out-Null
    Write-Host "  $($current.Substring(0,7)) -> $($target.Substring(0,7))"
}

# 3. stop the services
Step 3 'stop AVE API and AVE Grok Runner'
foreach ($t in 'AVE API', 'AVE Grok Runner') {
    try { Stop-ScheduledTask -TaskName $t -ErrorAction Stop; Write-Host "  stopped task '$t'" } catch { Write-Host "  task '$t' was not running" }
}
foreach ($p in 'dev.exe', 'grokbot-runner.exe') {
    & taskkill /T /F /IM $p 2>$null | Out-Null
}

# 4. python deps
Step 4 'uv sync in the runner api/'
Set-Location (Join-Path $Runner 'api')
& uv sync 2>&1 | Select-Object -Last 1 | ForEach-Object { "  $_" }
if ($LASTEXITCODE -ne 0) { Fail 'uv sync' }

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
