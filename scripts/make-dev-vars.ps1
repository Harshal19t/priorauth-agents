# Creates .dev.vars with two fresh random tokens for local development.
# It refuses to overwrite an existing file. Run from the project root.
if (Test-Path .dev.vars) {
  Write-Host ".dev.vars already exists. Delete it first if you want new tokens."
  exit 1
}
function New-Token {
  $bytes = New-Object byte[] 24
  $rng = [System.Security.Cryptography.RandomNumberGenerator]::Create()
  $rng.GetBytes($bytes)
  return ([System.BitConverter]::ToString($bytes)).Replace("-", "").ToLower()
}
$lines = @("CLIENT_TOKEN=$(New-Token)", "REVIEWER_TOKEN=$(New-Token)")
Set-Content -Path .dev.vars -Value $lines -Encoding ascii
Write-Host "Created .dev.vars with two new tokens (it is gitignored). Restart 'npx wrangler dev'."
