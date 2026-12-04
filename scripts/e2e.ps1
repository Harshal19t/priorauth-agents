# End-to-end check against a running `npx wrangler dev` (default http://localhost:8788).
# Run from the project root:  powershell -File scripts\e2e.ps1
$base = "http://localhost:8788"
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
Write-Host "6. history"
(curl.exe -s "$base/cases/$id" | ConvertFrom-Json).history | Format-Table event, from, to, actor
Remove-Item case.json, d.json, bad.json
