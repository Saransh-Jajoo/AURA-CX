param(
    [Parameter(Mandatory = $true)]
    [ValidateSet("A", "B")]
    [string]$Tenant,

    [Parameter(Mandatory = $true)]
    [string]$Text,

    [string]$ApiBase = "http://127.0.0.1:8000"
)

$ErrorActionPreference = "Stop"
$SecretsFile = Join-Path $PSScriptRoot ".dev-secrets.json"
if (-not (Test-Path $SecretsFile)) {
    Write-Error "Run scripts/seed-dev.ps1 first (missing $SecretsFile)"
}
$secrets = Get-Content $SecretsFile -Raw | ConvertFrom-Json
$tenantId = if ($Tenant -eq "A") { "tenant-acme" } else { "tenant-beta" }
$wh = $secrets.webhooks.$tenantId
if (-not $wh) { Write-Error "No webhook entry for $tenantId" }

$payload = @{
    raw_content = $Text
    sender_id   = "manual-tester@example.com"
    sender_name = "Manual Tester"
    external_id = [guid]::NewGuid().ToString()
    metadata    = @{ form_id = "manual-test" }
} | ConvertTo-Json -Compress
$bytes = [System.Text.Encoding]::UTF8.GetBytes($payload)
$hmac = New-Object System.Security.Cryptography.HMACSHA256
$hmac.Key = [System.Text.Encoding]::UTF8.GetBytes($wh.secret)
$sig = -join ($hmac.ComputeHash($bytes) | ForEach-Object { $_.ToString("x2") })
$uri = "$ApiBase/api/v1/webhooks/sources/$($wh.source_id)"

Write-Host "POST $uri"
$res = Invoke-WebRequest -Uri $uri -Method POST -Body $bytes -ContentType "application/json" -Headers @{
    "X-Aura-Webhook-Signature" = $sig
} -UseBasicParsing
Write-Host $res.StatusCode
Write-Host $res.Content

Write-Host ""
Write-Host "Examples (PII patterns for scrubbing tests):"
Write-Host '  .\scripts\send-test-complaint.ps1 -Tenant A -Text "Call me on +91-9876543210"'
Write-Host '  .\scripts\send-test-complaint.ps1 -Tenant B -Text "Email fraud@beta.test"'
Write-Host '  .\scripts\send-test-complaint.ps1 -Tenant A -Text "PAN ABCDE1234F misuse"'
Write-Host '  .\scripts\send-test-complaint.ps1 -Tenant B -Text "Aadhaar 1234 5678 9012 linked wrongly"'