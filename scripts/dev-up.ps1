# Start local dev dependencies + API (aura_app), Celery worker/beat, print frontend command.
$ErrorActionPreference = "Stop"
$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$BackendRoot = Join-Path $RepoRoot "backend"
$EnvDev = Join-Path $RepoRoot ".env.dev"
$ComposeFile = Join-Path $RepoRoot "docker-compose.dev.yml"

function Write-Step([string]$Message) {
    Write-Host ""
    Write-Host "==> $Message" -ForegroundColor Cyan
}

if (-not (Test-Path $EnvDev)) {
    $Example = Join-Path $RepoRoot "scripts\env.dev.example"
    Write-Error "Missing .env.dev. Copy scripts/env.dev.example to .env.dev and edit passwords."
}

function Import-DotEnv([string]$Path) {
    Get-Content $Path | ForEach-Object {
        $line = $_.Trim()
        if ($line -and -not $line.StartsWith("#") -and $line -match "=") {
            $parts = $line -split "=", 2
            Set-Item -Path "env:$($parts[0].Trim())" -Value $parts[1].Trim()
        }
    }
}
Import-DotEnv $EnvDev

Write-Step "Docker: postgres, redis, mailpit"
docker compose -f $ComposeFile --env-file $EnvDev up -d
if ($LASTEXITCODE -ne 0) { throw "docker compose up failed" }

$pgPort = if ($env:DEV_POSTGRES_PORT) { $env:DEV_POSTGRES_PORT } else { "5433" }
$deadline = (Get-Date).AddSeconds(90)
while ((Get-Date) -lt $deadline) {
    docker compose -f $ComposeFile --env-file $EnvDev exec -T postgres pg_isready -U $env:POSTGRES_USER *> $null
    if ($LASTEXITCODE -eq 0) { break }
    Start-Sleep -Seconds 2
}

$VenvPython = Join-Path $BackendRoot ".venv\Scripts\python.exe"
if (-not (Test-Path $VenvPython)) {
    Write-Step "Creating backend venv"
    python -m venv (Join-Path $BackendRoot ".venv")
    & (Join-Path $BackendRoot ".venv\Scripts\pip.exe") install -r (Join-Path $BackendRoot "requirements.txt")
    $VenvPython = Join-Path $BackendRoot ".venv\Scripts\python.exe"
}

Write-Step "Alembic upgrade head (owner role)"
Push-Location $BackendRoot
$env:MIGRATION_DATABASE_URL = $env:MIGRATION_DATABASE_URL
$env:AURA_APP_DB_PASSWORD = $env:AURA_APP_DB_PASSWORD
& $VenvPython -m alembic upgrade head
if ($LASTEXITCODE -ne 0) { Pop-Location; throw "alembic upgrade failed" }
Pop-Location

Write-Step "Optional seed (tenants A/B) — run scripts/seed-dev.ps1 if needed"

Write-Step "Starting API on :8000 (DATABASE_URL must be aura_app)"
$apiCmd = "Set-Location '$BackendRoot'; Get-Content '$EnvDev' | ForEach-Object { if (`$_ -match '^([^#=]+)=(.*)$') { Set-Item env:`$matches[1] `$matches[2] } }; `$env:PYTHONPATH='$BackendRoot'; & '$VenvPython' -m uvicorn main:app --host 127.0.0.1 --port 8000 --reload"
Start-Process powershell -ArgumentList "-NoExit", "-Command", $apiCmd | Out-Null

$workerCmd = "Set-Location '$BackendRoot'; Get-Content '$EnvDev' | ForEach-Object { if (`$_ -match '^([^#=]+)=(.*)$') { Set-Item env:`$matches[1] `$matches[2] } }; & '$VenvPython' -m celery -A celery_app worker -l info -Q default,sla,knowledge,social,dlq"
Start-Process powershell -ArgumentList "-NoExit", "-Command", $workerCmd | Out-Null

$beatCmd = "Set-Location '$BackendRoot'; Get-Content '$EnvDev' | ForEach-Object { if (`$_ -match '^([^#=]+)=(.*)$') { Set-Item env:`$matches[1] `$matches[2] } }; & '$VenvPython' -m celery -A celery_app beat -l info"
Start-Process powershell -ArgumentList "-NoExit", "-Command", $beatCmd | Out-Null

Write-Host ""
Write-Host "Mailpit UI: http://127.0.0.1:8025" -ForegroundColor Green
Write-Host "API health: http://127.0.0.1:8000/health" -ForegroundColor Green
Write-Host "DB identity: http://127.0.0.1:8000/health/db-identity (development only)" -ForegroundColor Green
Write-Host "Frontend: cd frontend && npm run dev" -ForegroundColor Yellow
Write-Host "Verify DB role: curl http://127.0.0.1:8000/health/db-identity" -ForegroundColor Yellow