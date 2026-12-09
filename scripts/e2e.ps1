# End-to-end check against a running `npx wrangler dev` (default http://localhost:8787).
# Run from the project root:  powershell -File scripts\e2e.ps1
$base = "http://localhost:8787"
$note = '{"requested_service":"MRI lumbar spine","clinical_notes":"Low back pain for 8 weeks. Tried physical therapy and ibuprofen."}'
Set-Content -Path case.json -Value $note
Write-Host "1. create"
$r = curl.exe -s -X POST "$base/cases" -H "content-type: application/json" --data-binary "@case.json" | ConvertFrom-Json
$id = $r.case_id; Write-Host "   case $id"
Start-Sleep -Seconds 5
Write-Host "2. state (expect AWAITING_APPROVAL)"
(curl.exe -s "$base/cases/$id" | ConvertFrom-Json).state
Set-Content -Path d.json -Value '{"reviewer":"dr_test","approved":true,"note":"ok"}'
Write-Host "3. approve (expect 200, APPROVED)"
curl.exe -s -X POST "$base/cases/$id/decision" -H "content-type: application/json" --data-binary "@d.json"
Write-Host ""
Write-Host "4. approve again (expect 409)"
curl.exe -s -w " HTTP %{http_code}" -X POST "$base/cases/$id/decision" -H "content-type: application/json" --data-binary "@d.json"
Write-Host ""
Write-Host "5. bad input (expect 422)"
Set-Content -Path bad.json -Value '{"reviewer":"x","approved":"true"}'
curl.exe -s -w " HTTP %{http_code}" -X POST "$base/cases/$id/decision" -H "content-type: application/json" --data-binary "@bad.json"
Write-Host ""
Write-Host "6. history (after approval the simulated payer answers; expect PAYER_APPROVED last)"
Start-Sleep -Seconds 3
$final = curl.exe -s "$base/cases/$id" | ConvertFrom-Json
$final.state
$final.history | Format-Table event, from, to, actor

Write-Host "7. strict payer: denial then a drafted appeal (expect APPEAL_DRAFTED)"
Set-Content -Path strict.json -Value '{"requested_service":"lumbar MRI","clinical_notes":"Low back pain for 8 weeks. Took ibuprofen. No red flags.","strict_payer":true}'
$r2 = curl.exe -s -X POST "$base/cases" -H "content-type: application/json" --data-binary "@strict.json" | ConvertFrom-Json
$id2 = $r2.case_id
Start-Sleep -Seconds 5
Set-Content -Path d2.json -Value '{"reviewer":"dr_test","approved":true}'
curl.exe -s -X POST "$base/cases/$id2/decision" -H "content-type: application/json" --data-binary "@d2.json" | Out-Null
Start-Sleep -Seconds 5
$c2 = curl.exe -s "$base/cases/$id2" | ConvertFrom-Json
$c2.state
$c2.history | Format-Table event, from, to, actor
$c2.data.appeal.letter

Write-Host "8. no grounds: no treatment documented (expect DENIED_NO_APPEAL)"
Set-Content -Path nog.json -Value '{"requested_service":"lumbar MRI","clinical_notes":"Low back pain for 8 weeks. No treatment so far."}'
$r3 = curl.exe -s -X POST "$base/cases" -H "content-type: application/json" --data-binary "@nog.json" | ConvertFrom-Json
$id3 = $r3.case_id
Start-Sleep -Seconds 5
curl.exe -s -X POST "$base/cases/$id3/decision" -H "content-type: application/json" --data-binary "@d2.json" | Out-Null
Start-Sleep -Seconds 5
$c3 = curl.exe -s "$base/cases/$id3" | ConvertFrom-Json
$c3.state
$c3.data.appeal.reason
Remove-Item case.json, d.json, bad.json, strict.json, d2.json, nog.json
