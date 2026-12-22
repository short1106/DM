# Brings a Docker installation on Windows up to date: the app itself and yt-dlp. If the new version
# does not start, the previous one comes back.
#
#   powershell -ExecutionPolicy Bypass -File scripts\update.ps1            update now
#   powershell -ExecutionPolicy Bypass -File scripts\update.ps1 -Install   update every 15 minutes
param([switch]$Install)
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
Set-Location (Split-Path $PSScriptRoot -Parent)
$root = (Get-Location).Path
$gitDir = Join-Path $root '.git'
$log = Join-Path $gitDir 'dulidan-update.log'
$bad = Join-Path $gitDir 'dulidan-bad'
$envFile = Join-Path $root '.env'

function Say($text) {
    $line = "$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss') $text"
    Write-Host $line
    Add-Content -Path $log -Value $line
}

function Invoke-Native {
    # Output goes to the screen only. Returns whether the command succeeded.
    $program, $arguments = $args
    & $program @arguments | Out-Host
    return $LASTEXITCODE -eq 0
}

function Get-Lines { if (Test-Path $envFile) { @([IO.File]::ReadAllLines($envFile)) } else { @() } }

function Read-Version {
    $line = Get-Lines | Where-Object { $_ -match '^YTDLP_VERSION=' } | Select-Object -Last 1
    if ($line) { return $line.Substring(14).Trim() }
    return ''
}

function Write-Version($version) {
    $lines = @(Get-Lines | Where-Object { $_ -notmatch '^YTDLP_VERSION=' }) + "YTDLP_VERSION=$version"
    # Without the byte order mark that Set-Content would write.
    [IO.File]::WriteAllText($envFile, ($lines -join "`n") + "`n")
}

$saveCode = "import os, sqlite3; c = '/data/before-update.db'; os.path.exists(c) and os.remove(c); sqlite3.connect('/data/dulidan.db').execute('VACUUM INTO ?', [c])"
$restoreCode = "import os; d = '/data/dulidan.db'; c = '/data/before-update.db'; os.path.exists(c) and ([os.remove(d + e) for e in ('-wal', '-shm') if os.path.exists(d + e)], os.replace(c, d))"

if ($Install) {
    $action = New-ScheduledTaskAction -Execute 'powershell.exe' -Argument (
        "-NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File `"$PSCommandPath`"")
    $trigger = New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(5) `
        -RepetitionInterval (New-TimeSpan -Minutes 15)
    $settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries `
        -DontStopIfGoingOnBatteries -ExecutionTimeLimit (New-TimeSpan -Hours 1)
    Register-ScheduledTask -TaskName 'Dulidan Music Update' -Action $action -Trigger $trigger `
        -Settings $settings -Force | Out-Null
    Say "Automatic updates are on. Log: $log"
    exit 0
}

# After signing in to Windows, Docker Desktop needs a while.
$ready = $false
foreach ($attempt in 1..20) {
    docker version --format '{{.Server.Version}}' | Out-Null
    if ($LASTEXITCODE -eq 0) { $ready = $true; break }
    if ($attempt -lt 20) { Start-Sleep -Seconds 15 }
}
if (-not $ready) { Say 'Docker is not running.'; exit 1 }

$commit = git rev-parse HEAD
$version = Read-Version
if (-not (Invoke-Native git fetch --quiet)) { Say 'The repository cannot be reached.' }
$target = git rev-parse '@{u}'
# Own commits stay as they are.
if (-not (Invoke-Native git merge-base --is-ancestor $commit $target)) { $target = $commit }
try {
    [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
    $latest = (Invoke-RestMethod 'https://pypi.org/pypi/yt-dlp/json' -TimeoutSec 30).info.version
} catch { $latest = $version }

$candidate = "$target $latest"
if ("$commit $version" -eq $candidate) { Say 'Everything is up to date.'; exit 0 }
if ((Test-Path $bad) -and (Get-Content $bad -TotalCount 1) -eq $candidate) {
    Say 'The new version did not start last time, waiting for the next one.'
    exit 0
}

Say "Updating to $($target.Substring(0, 7)) with yt-dlp $latest"
if (-not (Invoke-Native git merge --quiet --ff-only $target)) { Say 'Changed files are in the way.'; exit 1 }
Write-Version $latest
if (-not (Invoke-Native docker compose build --pull)) {
    $null = Invoke-Native git reset --quiet --keep $commit
    Write-Version $version
    Say 'The new version could not be built, the old one keeps running.'
    exit 1
}
if (-not (Invoke-Native docker compose exec -T backend python -c $saveCode)) {
    Say 'No copy of the database, the app is not running.'
}
if (Invoke-Native docker compose up -d --wait --wait-timeout 300) {
    if (Test-Path $bad) { Remove-Item $bad }
    # Only images of this app that no longer have a name.
    $null = Invoke-Native docker image prune --force --filter label=app=dulidan-music
    Say 'Done.'
    exit 0
}

Say 'The new version does not start, going back.'
Set-Content -Path $bad -Value $candidate
$null = Invoke-Native git reset --quiet --keep $commit
Write-Version $version
$null = Invoke-Native docker compose build
$null = Invoke-Native docker compose stop backend
# An older version cannot open a database that a newer one has changed.
$null = Invoke-Native docker compose run --rm --no-deps -T backend python -c $restoreCode
$null = Invoke-Native docker compose up -d --wait --wait-timeout 300
exit 1
