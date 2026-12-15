# Run backend pytest against local Postgres 16 + Redis 7 (CI-parity, no full compose stack).
$ErrorActionPreference = "Stop"

$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$BackendRoot = Join-Path $RepoRoot "backend"
$RequirementsFile = Join-Path $BackendRoot "requirements.txt"
$VenvDir = Join-Path $BackendRoot ".venv"
$VenvPython = Join-Path $VenvDir "Scripts\python.exe"
$HashFile = Join-Path $VenvDir ".requirements-sha256"

$PostgresContainer = "aura-cx-ci-postgres"
$RedisContainer = "aura-cx-ci-redis"

$PostgresUser = "aura"
$PostgresPassword = "aura"
$PostgresDb = "aura_cx"
$TestDb = "aura_cx_test"
$PostgresPort = 5432
$RedisPort = 6379

function Write-Step([string]$Message) {
    Write-Host ""
    Write-Host "==> $Message" -ForegroundColor Cyan
}

function Assert-Docker {
    if (-not (Get-Command docker -ErrorAction SilentlyContinue)) {
        Write-Error "docker is not on PATH. Install Docker Desktop and retry."
    }
    docker info *> $null
    if ($LASTEXITCODE -ne 0) {
        Write-Error "Docker daemon is not running. Start Docker Desktop and retry."
    }
}

function Wait-ContainerHealthy([string]$Name, [scriptblock]$Probe, [int]$TimeoutSeconds = 90) {
    $deadline = (Get-Date).AddSeconds($TimeoutSeconds)
    while ((Get-Date) -lt $deadline) {
        $running = docker inspect -f "{{.State.Running}}" $Name 2>$null
        if ($running -eq "true") {
            try {
                & $Probe | Out-Null
                return
            } catch {
                # probe failed, keep waiting
            }
        }
        Start-Sleep -Seconds 2
    }
    throw "Timed out waiting for container '$Name' to become ready."
}

function Ensure-PostgresContainer {
    $running = docker ps --filter "name=^/${PostgresContainer}$" --format "{{.Names}}"
    if ($running -eq $PostgresContainer) {
        Write-Host "Reusing running Postgres container: $PostgresContainer"
        return
    }

    $exists = docker ps -a --filter "name=^/${PostgresContainer}$" --format "{{.Names}}"
    if ($exists -eq $PostgresContainer) {
        Write-Host "Starting existing Postgres container: $PostgresContainer"
        docker start $PostgresContainer | Out-Null
    } else {
        Write-Host "Creating Postgres 16 container: $PostgresContainer"
        docker run -d `
            --name $PostgresContainer `
            -e "POSTGRES_USER=$PostgresUser" `
            -e "POSTGRES_PASSWORD=$PostgresPassword" `
            -e "POSTGRES_DB=$PostgresDb" `
            -p "${PostgresPort}:5432" `
            postgres:16 | Out-Null
    }

    Wait-ContainerHealthy -Name $PostgresContainer -Probe {
        docker exec $PostgresContainer pg_isready -U $PostgresUser | Out-Null
    }
}

function Ensure-RedisContainer {
    $running = docker ps --filter "name=^/${RedisContainer}$" --format "{{.Names}}"
    if ($running -eq $RedisContainer) {
        Write-Host "Reusing running Redis container: $RedisContainer"
        return
    }

    $exists = docker ps -a --filter "name=^/${RedisContainer}$" --format "{{.Names}}"
    if ($exists -eq $RedisContainer) {
        Write-Host "Starting existing Redis container: $RedisContainer"
        docker start $RedisContainer | Out-Null
    } else {
        Write-Host "Creating Redis 7 container: $RedisContainer"
        docker run -d `
            --name $RedisContainer `
            -p "${RedisPort}:6379" `
            redis:7-alpine | Out-Null
    }

    Wait-ContainerHealthy -Name $RedisContainer -Probe {
        docker exec $RedisContainer redis-cli ping | Out-Null
    }
}

function Ensure-TestDatabase {
    $exists = docker exec $PostgresContainer psql -U $PostgresUser -d $PostgresDb -tAc `
        "SELECT 1 FROM pg_database WHERE datname = '$TestDb';"
    $exists = "$(if ($null -eq $exists) { '' } else { $exists })".Trim()
    if ($exists -ne "1") {
        Write-Host "Creating database: $TestDb"
        docker exec $PostgresContainer psql -U $PostgresUser -d $PostgresDb -c "CREATE DATABASE $TestDb;" | Out-Null
    } else {
        Write-Host "Database already exists: $TestDb"
    }
}

function Ensure-Venv {
    if (-not (Get-Command python -ErrorAction SilentlyContinue)) {
        Write-Error "python is not on PATH. Install Python 3.12+ (see backend/Dockerfile) and retry."
    }

    if (-not (Test-Path $VenvPython)) {
        Write-Host "Creating virtualenv at backend/.venv"
        python -m venv $VenvDir
    }

    $currentHash = (Get-FileHash -Algorithm SHA256 -Path $RequirementsFile).Hash
    $installedHash = $null
    if (Test-Path $HashFile) {
        $installedHash = (Get-Content -Path $HashFile -Raw).Trim()
    }

    if ($installedHash -ne $currentHash) {
        Write-Host "Installing dependencies (requirements.txt changed or first install)"
        & $VenvPython -m pip install --upgrade pip
        & $VenvPython -m pip install -r $RequirementsFile
        Set-Content -Path $HashFile -Value $currentHash -NoNewline
    } else {
        Write-Host "Reusing backend/.venv (requirements.txt unchanged)"
    }
}

function Set-CiTestEnv {
    $env:CI = "true"
    $env:DATABASE_URL = "postgresql+asyncpg://${PostgresUser}:${PostgresPassword}@localhost:${PostgresPort}/${TestDb}"
    $env:MIGRATION_DATABASE_URL = $env:DATABASE_URL
    $env:AURA_APP_DB_PASSWORD = "aura_app_ci_test"
    $env:REDIS_PASSWORD = ""
    $env:REDIS_URL = "redis://localhost:${RedisPort}/0"
    $env:CELERY_BROKER_URL = "redis://localhost:${RedisPort}/1"
    $env:CELERY_RESULT_BACKEND = "redis://localhost:${RedisPort}/2"
}

Assert-Docker

Write-Step "Postgres 16 (CI credentials)"
Ensure-PostgresContainer

Write-Step "Redis 7"
Ensure-RedisContainer

Write-Step "Test database"
Ensure-TestDatabase

Write-Step "Python virtualenv"
Ensure-Venv

Write-Step "pytest (CI=true, 120s per test)"
Set-CiTestEnv
Push-Location $BackendRoot
try {
    & $VenvPython -m pytest -q --timeout=120
    $exitCode = $LASTEXITCODE
} finally {
    Pop-Location
}

if ($exitCode -ne 0) {
    Write-Host ""
    Write-Host "pytest failed with exit code $exitCode" -ForegroundColor Red
    exit $exitCode
}

Write-Host ""
Write-Host "All tests passed." -ForegroundColor Green
exit 0