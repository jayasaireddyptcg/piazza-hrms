param(
    [string]$DatabaseUrl = $env:DATABASE_URL,
    [string]$DumpFile = "./db/dumps/assetcore.dump",
    [switch]$CreateDb,
    [switch]$Migrate,
    [switch]$Restore,
    [switch]$Seed,
    [switch]$All,
    [switch]$Force
)

$ErrorActionPreference = "Stop"

function Ensure-Command([string]$Name) {
    if (-not (Get-Command $Name -ErrorAction SilentlyContinue)) {
        throw "Required command not found: '$Name'. Make sure it is installed and available in PATH."
    }
}

function Get-DbParams([string]$Url) {
    if ([string]::IsNullOrWhiteSpace($Url)) {
        throw "DATABASE_URL is empty. Set DATABASE_URL env var or pass -DatabaseUrl."
    }

    if ($Url -notmatch '^postgres(ql)?\+asyncpg://') {
        throw "This script currently supports postgresql+asyncpg URLs. Got: $Url"
    }

    $u = $Url -replace '^postgres(ql)?\+asyncpg://', 'postgresql://'
    $uri = [System.Uri]$u

    $userInfo = $uri.UserInfo.Split(':', 2)
    $user = $userInfo[0]
    $pass = if ($userInfo.Length -gt 1) { $userInfo[1] } else { "" }

    $db = $uri.AbsolutePath.TrimStart('/')
    if ([string]::IsNullOrWhiteSpace($db)) {
        throw "Could not parse DB name from DATABASE_URL: $Url"
    }

    return [PSCustomObject]@{
        Host = $uri.Host
        Port = if ($uri.Port -gt 0) { $uri.Port } else { 5432 }
        User = $user
        Password = $pass
        Database = $db
    }
}

function Confirm-Danger([string]$Message) {
    if ($Force) { return }
    $resp = Read-Host "$Message (type 'YES' to continue)"
    if ($resp -ne 'YES') {
        throw "Cancelled by user."
    }
}

if ($All) {
    $CreateDb = $true
    $Migrate = $true
    $Restore = $true
}

if (-not ($CreateDb -or $Migrate -or $Restore -or $Seed)) {
    throw "Nothing to do. Use -All or one of: -CreateDb -Migrate -Restore -Seed"
}

Ensure-Command psql
Ensure-Command pg_restore

# Alembic is invoked via venv/python, so only required if -Migrate is set.
if ($Migrate) {
    Ensure-Command python
}

$params = Get-DbParams $DatabaseUrl

# Use PGPASSWORD for non-interactive auth for this PowerShell session only.
$env:PGPASSWORD = $params.Password

if ($CreateDb) {
    # Create DB if missing (connect to 'postgres' maintenance DB)
    $exists = psql -h $params.Host -p $params.Port -U $params.User -d postgres -tAc "SELECT 1 FROM pg_database WHERE datname = '$($params.Database)'" 2>$null
    if ($exists -ne "1") {
        Write-Host "Creating database '$($params.Database)'..."
        psql -h $params.Host -p $params.Port -U $params.User -d postgres -c "CREATE DATABASE \"$($params.Database)\";"
    } else {
        Write-Host "Database '$($params.Database)' already exists."
    }
}

if ($Migrate) {
    Write-Host "Running Alembic migrations..."
    python -m alembic upgrade head
}

if ($Restore) {
    if (-not (Test-Path $DumpFile)) {
        throw "Dump file not found: $DumpFile"
    }

    Confirm-Danger "About to restore dump into '$($params.Database)'. This may overwrite data."

    Write-Host "Restoring dump '$DumpFile' into '$($params.Database)'..."

    # Drop and recreate schema objects via pg_restore options.
    # --clean removes objects before recreating them.
    # --if-exists prevents errors when objects don't exist.
    pg_restore -h $params.Host -p $params.Port -U $params.User -d $params.Database --clean --if-exists --no-owner --no-privileges $DumpFile
}

if ($Seed) {
    Write-Host "Running demo seed (python -m app.seed)..."
    python -m app.seed
}

Write-Host "Done."
