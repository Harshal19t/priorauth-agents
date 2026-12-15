# Creates the two production access tokens and stores them as Cloudflare Worker secrets.
#
#   powershell -File scripts\set-prod-tokens.ps1
#
# - Generates two different random tokens (48 hex characters each).
# - Saves them to .prod.vars in this folder (gitignored) so scripts\e2e.ps1 can use them.
#   Also copy them into a password manager; Cloudflare will not show them again.
# - Stores each one with `npx wrangler secret put`, which takes effect immediately.
#
# Wrangler must be logged in as you (npx wrangler login). If CLOUDFLARE_API_TOKEN is set
# in this window it is ignored here, because the Workers AI eval token cannot set secrets.
# Run it again with -Rotate to replace both tokens (old ones stop working at once).
param([switch]$Rotate)

if ((Test-Path .prod.vars) -and -not $Rotate) {
  Write-Host ".prod.vars already exists. Use -Rotate to replace both tokens."
  exit 1
}
Remove-Item Env:CLOUDFLARE_API_TOKEN -ErrorAction SilentlyContinue

function New-Token {
  $bytes = New-Object byte[] 24
  [System.Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($bytes)
  return ([System.BitConverter]::ToString($bytes)).Replace("-", "").ToLower()
}
$client = New-Token
$reviewer = New-Token

foreach ($pair in @(@("CLIENT_TOKEN", $client), @("REVIEWER_TOKEN", $reviewer))) {
  Write-Host "Setting $($pair[0]) on the priorauth-agents Worker..."
  $pair[1] | npx wrangler secret put $pair[0] --name priorauth-agents
  if ($LASTEXITCODE -ne 0) {
    Write-Host "wrangler failed. Run 'npx wrangler login' and try again. Nothing was saved."
    exit 1
  }
}

Set-Content -Path .prod.vars -Encoding ascii -Value @("CLIENT_TOKEN=$client", "REVIEWER_TOKEN=$reviewer")
Write-Host ""
Write-Host "Done. Both secrets are set and saved to .prod.vars (gitignored)."
Write-Host "Copy them into your password manager now. Then check the live service with:"
Write-Host "  powershell -File scripts\e2e.ps1 -BaseUrl https://priorauth-agents.<you>.workers.dev -TokensFile .prod.vars"
