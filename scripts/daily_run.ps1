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

# Area comps (median sold $/sqft by neighborhood) change slowly: refresh them weekly, about a minute.
$compsFile = Join-Path $repo "data/comps.json"
if (-not (Test-Path $compsFile) -or ((Get-Date) - (Get-Item $compsFile).LastWriteTime).TotalDays -gt 7) {
    Log "refreshing area comps"
    uv run comps 2>&1 | Tee-Object -FilePath $log -Append | Out-Null
    uv run comps --track multi 2>&1 | Tee-Object -FilePath $log -Append | Out-Null
    uv run comps --track west 2>&1 | Tee-Object -FilePath $log -Append | Out-Null
}

foreach ($t in "single", "multi", "west") {
    Log "track $t"
    uv run listings --track $t --limit 800 2>&1 | Tee-Object -FilePath $log -Append | Out-Null
    uv run details --track $t --limit 300 2>&1 | Tee-Object -FilePath $log -Append | Out-Null
    uv run filter --track $t 2>&1 | Tee-Object -FilePath $log -Append | Out-Null
    uv run rank --track $t --max-rent-calls $RentCastCallsPerTrack 2>&1 | Tee-Object -FilePath $log -Append | Out-Null
}
    uv run sentiment 2>&1 | Tee-Object -FilePath $log -Append | Out-Null   # houses you clicked Dislike on in OneHome drop out of the pages and emails
    uv run oh-estimate --limit 60 2>&1 | Tee-Object -FilePath $log -Append | Out-Null   # OneHome's own monthly estimate, shown next to ours; only new or re-priced listings are opened
    uv run sync-searches 2>&1 | Tee-Object -FilePath $log -Append | Out-Null   # keeps the two hand-check saved searches in step with the zone; never blocks the run
}
uv run report 2>&1 | Tee-Object -FilePath $log -Append | Out-Null
uv run report --west 2>&1 | Tee-Object -FilePath $log -Append | Out-Null   # the separate west-side watch list (SW + NW Atlanta)
uv run archive 2>&1 | Tee-Object -FilePath $log -Append | Out-Null   # a dated, compressed copy of every stage file: nothing is lost when the files are overwritten
# Two emails with the same template: the east-side zone, then the west side (SW + NW Atlanta). Each has its own tracker and attachment.
function Send-Digest($side) {
    $west = ($side -eq "west")
    $stem = if ($west) { "west_digest" } else { "digest" }
    $verdict = (uv run digest $(if ($west) { "--west" }) $(if ($Force) { "--force" }) 2>&1 | Out-String).Trim()
    Log "$side $verdict"
    if ($NoEmail -or $verdict -notmatch "SEND") { Log "$side done (no email)"; return }
    $subject = (Get-Content (Join-Path $repo "data/$stem.txt") -Raw).Trim()
    $page = if ($west) { "data/west_all.html" } else { "data/all.html" }
    $pageFile = (Join-Path $repo $page).Replace([char]92, [char]47)
    $pageHash = (Get-FileHash $pageFile -Algorithm SHA256).Hash.ToLower()
    $namePrefix = if ($west) { "west-side-" } else { "houses-" }
    $pageName = $namePrefix + (Get-Date -Format yyyy-MM-dd) + ".html"
    $prompt = @"
Reply with one line.
Read data/$stem.html in $repo. Send it with the Gmail send_message tool to $Email as an HTML email (htmlBody, not plain text). Subject exactly: $subject
Attach the full ranking page so it opens in Chrome: attachments = one item with filename "$pageName", mimeType "text/html", and content set to the file reference sha256:${pageHash}:${pageFile} (the app fills in the file's content; do not type base64).
End your reply with the single word SENT only if the email was sent with the attachment.
"@
    $out = Send-Claude $prompt "mcp__claude_ai_Gmail__send_message Read"
    if ($out -match "SENT") { uv run digest $(if ($west) { "--west" }) --mark-sent 2>&1 | Tee-Object -FilePath $log -Append | Out-Null; Log "$side emailed, marked sent" }
    else { Log "$side email NOT confirmed; listings stay new for the next run" }
}
Send-Digest "east"
Send-Digest "west"