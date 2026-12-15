# End-to-end check of the whole flow over real HTTP.
#
# Local (against `npx wrangler dev`, tokens from .dev.vars):
#   powershell -File scripts\e2e.ps1
# Production (tokens from .prod.vars, written by scripts\set-prod-tokens.ps1):
#   powershell -File scripts\e2e.ps1 -BaseUrl https://priorauth-agents.<you>.workers.dev -TokensFile .prod.vars
#
# Locally it creates 15 cases and proves the rate limit (wait a minute between runs).
# Against a remote URL it creates 3 cases (about 7 model calls) and skips the rate-limit
# flood, so it stays cheap and well inside the daily cap.
param(
  [string]$BaseUrl = "http://localhost:8787",
  [string]$TokensFile = ".dev.vars"
)
$base = $BaseUrl.TrimEnd("/")
$remote = $base -notmatch "localhost|127\.0\.0\.1"
$waitSeconds = if ($remote) { 90 } else { 20 }
if (-not (Test-Path $TokensFile)) {
  if ($remote) { Write-Host "No $TokensFile. Run scripts\set-prod-tokens.ps1 first." }
  else { Write-Host "No $TokensFile. Run scripts\make-dev-vars.ps1 first." }
  exit 1
}
$vars = @{}
Get-Content $TokensFile | ForEach-Object {
  if ($_ -match '^\s*([A-Z_]+)\s*=\s*(.+?)\s*$') { $vars[$Matches[1]] = $Matches[2] }
}
Write-Host "Target: $base"
$client = "authorization: Bearer $($vars.CLIENT_TOKEN)"
$reviewer = "authorization: Bearer $($vars.REVIEWER_TOKEN)"
$script:failures = 0

function Call($method, $path, $auth, $file) {
  $a = @("-s", "-w", "`n%{http_code}", "-X", $method, "$base$path", "-H", "content-type: application/json")
  if ($auth) { $a += @("-H", $auth) }
  if ($file) { $a += @("--data-binary", "@$file") }
  $out = (curl.exe @a) -join "`n"
  $lines = $out -split "`n"
  $code = 0
  [int]::TryParse($lines[-1], [ref]$code) | Out-Null
  $body = ""
  if ($lines.Count -gt 1) { $body = ($lines[0..($lines.Count - 2)] -join "`n") }
  return [pscustomobject]@{ Code = $code; Body = $body }
}
function Expect($name, $actual, $expected) {
  if ("$actual" -eq "$expected") { Write-Host "  OK    $name" }
  else { Write-Host "  FAIL  $name (got '$actual', wanted '$expected')"; $script:failures++ }
}
function Wait-State($id, $want) {
  for ($i = 0; $i -lt $waitSeconds; $i++) {
    $c = (Call "GET" "/cases/$id" $client $null).Body | ConvertFrom-Json
    if ($c.state -eq $want) { return $c }
    Start-Sleep -Seconds 1
  }
  return $c
}

Set-Content -Path ok.json -Value '{"requested_service":"MRI lumbar spine","clinical_notes":"Low back pain for 8 weeks. Tried physical therapy and ibuprofen."}'
Set-Content -Path strict.json -Value '{"requested_service":"lumbar MRI","clinical_notes":"Low back pain for 8 weeks. Took ibuprofen. No red flags.","strict_payer":true}'
Set-Content -Path nog.json -Value '{"requested_service":"lumbar MRI","clinical_notes":"Low back pain for 8 weeks. No treatment so far."}'
Set-Content -Path yes.json -Value '{"reviewer":"dr_test","approved":true,"note":"ok"}'
Set-Content -Path bad.json -Value '{"reviewer":"x","approved":"true"}'

Write-Host "1. doors"
Expect "health is open" (Call "GET" "/health" $null $null).Code 200
Expect "no token is refused" (Call "POST" "/cases" $null "ok.json").Code 401
Expect "reviewer cannot create" (Call "POST" "/cases" $reviewer "ok.json").Code 403
Expect "wrong token is refused" (Call "POST" "/cases" "authorization: Bearer nope-nope-nope-nope-nope" "ok.json").Code 401

Write-Host "2. normal case: create, approve, payer approves"
$r = Call "POST" "/cases" $client "ok.json"
Expect "create" $r.Code 202
$id = ($r.Body | ConvertFrom-Json).case_id
Expect "waits for a person" (Wait-State $id "AWAITING_APPROVAL").state "AWAITING_APPROVAL"
Expect "client cannot approve" (Call "POST" "/cases/$id/decision" $client "yes.json").Code 403
$d = Call "POST" "/cases/$id/decision" $reviewer "yes.json"
Expect "reviewer approves" $d.Code 200
Expect "second approval" (Call "POST" "/cases/$id/decision" $reviewer "yes.json").Code 409
Expect "bad input" (Call "POST" "/cases/$id/decision" $reviewer "bad.json").Code 422
$final = Wait-State $id "PAYER_APPROVED"
Expect "payer approved" $final.state "PAYER_APPROVED"
$final.history | Format-Table event, from, to, actor, detail -Wrap

Write-Host "3. strict payer: denial, then a drafted appeal"
$id2 = ((Call "POST" "/cases" $client "strict.json").Body | ConvertFrom-Json).case_id
Wait-State $id2 "AWAITING_APPROVAL" | Out-Null
Call "POST" "/cases/$id2/decision" $reviewer "yes.json" | Out-Null
$c2 = Wait-State $id2 "APPEAL_DRAFTED"
Expect "appeal drafted" $c2.state "APPEAL_DRAFTED"
Write-Host "  letter: $($c2.data.appeal.letter)"

Write-Host "4. no grounds: no appeal"
$id3 = ((Call "POST" "/cases" $client "nog.json").Body | ConvertFrom-Json).case_id
Wait-State $id3 "AWAITING_APPROVAL" | Out-Null
Call "POST" "/cases/$id3/decision" $reviewer "yes.json" | Out-Null
Expect "denied, not appealed" (Wait-State $id3 "DENIED_NO_APPEAL").state "DENIED_NO_APPEAL"

Write-Host "5. odd ids"
Expect "sql-looking id" (Call "GET" "/cases/x'%20OR%20'1'='1" $client $null).Code 404
Expect "unknown case" (Call "GET" "/cases/$('0' * 32)" $client $null).Code 404

Write-Host "6. stats (reviewer only)"
Expect "client cannot read stats" (Call "GET" "/stats" $client $null).Code 403
$s = Call "GET" "/stats" $reviewer $null
Expect "reviewer reads stats" $s.Code 200
$stats = $s.Body | ConvertFrom-Json
Write-Host "  cases by state: $($stats.cases_by_state | ConvertTo-Json -Compress)"
Write-Host "  today: $($stats.model_today.calls) model calls, $($stats.model_today.input_tokens) tokens in, est. `$$($stats.model_today.est_cost_usd); cases left today: $($stats.daily_cap_left)"

if ($remote) {
  Write-Host "7. rate limit: skipped against a remote URL (it would spend 12 model runs)"
} else {
  Write-Host "7. rate limit: 12 quick creations, at least one must be 429"
  $codes = 1..12 | ForEach-Object { (Call "POST" "/cases" $client "nog.json").Code }
  Expect "limit kicks in" (($codes | Where-Object { $_ -eq 429 }).Count -ge 1) $true
}

Remove-Item ok.json, strict.json, nog.json, yes.json, bad.json
if ($script:failures -eq 0) { Write-Host "`nALL CHECKS PASSED" } else { Write-Host "`n$($script:failures) CHECK(S) FAILED"; exit 1 }
