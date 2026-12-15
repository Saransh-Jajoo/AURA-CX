$ErrorActionPreference = "Stop"
$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$EnvDev = Join-Path $RepoRoot ".env.dev"
$VenvPython = Join-Path $RepoRoot "backend\.venv\Scripts\python.exe"

if (-not (Test-Path $EnvDev)) {
    Write-Error "Missing .env.dev — copy scripts/env.dev.example to .env.dev"
}
Get-Content $EnvDev | ForEach-Object {
    $line = $_.Trim()
    if ($line -and -not $line.StartsWith("#") -and $line -match "=") {
        $parts = $line -split "=", 2
        Set-Item -Path "env:$($parts[0].Trim())" -Value $parts[1].Trim()
    }
}
if (-not (Test-Path $VenvPython)) {
    Write-Error "Run scripts/dev-up.ps1 once to create backend .venv"
}
& $VenvPython (Join-Path $RepoRoot "scripts\seed_dev.py")