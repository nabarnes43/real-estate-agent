# One-off health check of the daily house-search job: did it run each morning, did it email, did new listings arrive?
# Gathers the facts from the logs and tracker, then a headless `claude -p` confirms delivery in Gmail and emails the verdict.
# Usage: powershell -File scripts\check_automation.ps1 [-Days 3]
param([int]$Days = 3)
$ErrorActionPreference = "Continue"
$repo = Split-Path $PSScriptRoot -Parent
Set-Location $repo
$Email = (Get-Content (Join-Path $repo "data\profile.json") -Raw | ConvertFrom-Json).email   # private: lives in git-ignored data/profile.json
$facts = @()
for ($i = 0; $i -lt $Days; $i++) {
    $d = (Get-Date).AddDays(-$i).ToString("yyyy-MM-dd")
    $log = Join-Path $repo "data\logs\daily-$d.log"
    if (-not (Test-Path $log)) { $facts += "${d}: NO LOG (the job did not run)"; continue }
    $txt = Get-Content $log -Raw
    $emailed = $txt -match "emailed, marked sent"
    $expired = $txt -match "OneHome session expired"
    $errs = ([regex]::Matches($txt, "Traceback|Error")).Count
    $facts += "${d}: log found; emailed=$emailed; onehome_expired=$expired; error_mentions=$errs; last line: " + ((Get-Content $log -Tail 1) -join " ")
}
$ledger = Get-Content (Join-Path $repo "data\tracker.json") -Raw | ConvertFrom-Json
$cut = (Get-Date).AddDays(-$Days).ToString("yyyy-MM-dd")
$new = @($ledger.PSObject.Properties | Where-Object { $_.Value.first_seen -ge $cut -and $_.Value.first_seen -ne "2026-12-28" }).Count
$last = ($ledger.PSObject.Properties | ForEach-Object { $_.Value.last_seen } | Sort-Object | Select-Object -Last 1)
$facts += "Listings first seen in the last $Days days (excluding the 2026-12-28 backfill): $new. Most recent last_seen in the tracker: $last."
$factText = $facts -join "`n"
Write-Host $factText

$prompt = @"
You are checking that a daily house-search automation works. Facts gathered from the PC:
$factText

Do this: 1) Use the Gmail search_threads tool to find emails to $Email with subject starting 'Houses:' from the last $($Days + 1) days, and count them (expected: one per day). 2) Decide the verdict: working only if every day has a log with emailed=True, no expired OneHome session, and the Gmail count matches; new listings arriving (count above) is expected but zero new listings in $Days days alone is a note, not a failure. 3) Send an email to $Email with the Gmail send_message tool. Subject: 'Check: house search automation - working' or '- problem'. Body: one line with the verdict, then a short list of the facts above and the Gmail count, and if there is a problem say what looks wrong (for an expired OneHome session the fix is to run 'uv run login' in the real-estate-agent folder). Reply with the verdict in one line.
"@
& claude -p $prompt --model claude-sonnet-5-5 --allowedTools "mcp__claude_ai_Gmail__search_threads mcp__claude_ai_Gmail__send_message" 2>&1 | Out-String | Tee-Object -FilePath (Join-Path $repo "data\logs\check-$(Get-Date -Format yyyy-MM-dd).log")
