# Daily refresh: search OneHome, rank everything, and email what is new. Run by Windows Task Scheduler (see README).
# Usage: powershell -File scripts\daily_run.ps1 [-Force] [-NoEmail] [-SkipSearch]  (-SkipSearch reuses today's data: only report + email)
param([switch]$Force, [switch]$NoEmail, [switch]$SkipSearch)
$ErrorActionPreference = "Continue"
$repo = Split-Path $PSScriptRoot -Parent
Set-Location $repo
$logDir = Join-Path $repo "data\logs"; New-Item -ItemType Directory -Force $logDir | Out-Null
$log = Join-Path $logDir ("daily-" + (Get-Date -Format "yyyy-MM-dd") + ".log")
function Log($m) { "$(Get-Date -Format 'HH:mm:ss') $m" | Tee-Object -FilePath $log -Append }

$RentCastCallsPerTrack = 8   # new RentCast calls allowed per track per day; cached estimates are free
$ArtifactAll = "https://claude.ai/artifact/EMs5Rknd9sSnR6RtLEeTGs"

function Send-Claude($prompt, $tools) {
    $out = & claude -p $prompt --model claude-sonnet-5-5 --allowedTools $tools 2>&1 | Out-String
    Log $out
    return $out
}

$Email = (Get-Content (Join-Path $repo "data\profile.json") -Raw | ConvertFrom-Json).email   # private: lives in git-ignored data/profile.json
Log "start"
if (-not $SkipSearch) {
uv run check 2>&1 | Tee-Object -FilePath $log -Append | Out-Null
if ($LASTEXITCODE -ne 0) {
    Log "OneHome session expired"
    if (-not $NoEmail) {
        Send-Claude "Send a plain email to $Email with the Gmail send_message tool. Subject: House search: OneHome sign-in expired. Body: The daily house search could not run because the OneHome session expired. Run 'uv run login' in the real-estate-agent folder. Reply with the word SENT." "mcp__claude_ai_Gmail__send_message" | Out-Null
    }
    exit 1
}

foreach ($t in "single", "multi") {
    Log "track $t"
    uv run listings --track $t --limit 800 2>&1 | Tee-Object -FilePath $log -Append | Out-Null
    uv run details --track $t --limit 300 2>&1 | Tee-Object -FilePath $log -Append | Out-Null
    uv run filter --track $t 2>&1 | Tee-Object -FilePath $log -Append | Out-Null
    uv run rank --track $t --max-rent-calls $RentCastCallsPerTrack 2>&1 | Tee-Object -FilePath $log -Append | Out-Null
}
    uv run sync-searches 2>&1 | Tee-Object -FilePath $log -Append | Out-Null   # keeps the two hand-check saved searches in step with the zone; never blocks the run
}
uv run report 2>&1 | Tee-Object -FilePath $log -Append | Out-Null
$verdict = (uv run digest $(if ($Force) { "--force" }) 2>&1 | Out-String).Trim()
Log $verdict
if ($NoEmail -or $verdict -notmatch "SEND") { Log "done (no email)"; exit 0 }

$subject = Get-Content (Join-Path $repo "data\digest.txt") -Raw
$prompt = @"
Do these in order, then reply with one line.
1. Read data/digest.html in $repo. Send it as an HTML email (HTML body, not plain text) to $Email with the Gmail send_message tool. Subject exactly: $subject
2. Refresh one private artifact: first Artifact action read on $ArtifactAll, then Artifact publish with url $ArtifactAll and file_path $repo\data\artifact_all.html. Omit icon and description. If the publish fails, say so but still finish.
End your reply with the single word SENT only if the email was sent.
"@
$out = Send-Claude $prompt "mcp__claude_ai_Gmail__send_message Artifact Read"
if ($out -match "SENT") { uv run digest --mark-sent 2>&1 | Tee-Object -FilePath $log -Append | Out-Null; Log "emailed, marked sent" }
else { Log "email NOT confirmed; listings stay new for the next run" }
