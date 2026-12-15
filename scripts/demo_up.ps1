[CmdletBinding()]
param(
    [switch]$SkipLoad,
    [switch]$SkipDetector,
    [string]$Python = "C:\Users\Viraj\venv\Scripts\python.exe"
)

$ErrorActionPreference = "Stop"
$PSNativeCommandUseErrorActionPreference = $false

$RepoRoot = Split-Path -Parent $PSScriptRoot
$SrcDir = Join-Path $RepoRoot "src"
$DataDir = Join-Path $RepoRoot "data"
$LogsDir = Join-Path $DataDir "logs"
$PidsFile = Join-Path $DataDir "demo.pids"
$SyntheticDataDir = Join-Path $RepoRoot "data\synthetic\dev-7"
$DetectorScript = Join-Path $RepoRoot "scripts\run_detector.py"
$CreateUserScript = Join-Path $RepoRoot "scripts\create_user.py"
$FrontendDir = Join-Path $RepoRoot "frontend"
$FrontendNodeModules = Join-Path $FrontendDir "node_modules"

$BackendOutLog = Join-Path $LogsDir "backend.out.log"
$BackendErrLog = Join-Path $LogsDir "backend.err.log"
$FrontendOutLog = Join-Path $LogsDir "frontend.out.log"
$FrontendErrLog = Join-Path $LogsDir "frontend.err.log"

$env:PYTHONPATH = $SrcDir

function Stop-WithError {
    param([string]$Message)
    Write-Host "ERROR: $Message" -ForegroundColor Red
    exit 1
}

if (-not (Get-Command -Name $Python -ErrorAction SilentlyContinue)) {
    Stop-WithError "Python executable not found at '$Python'. Pass -Python <path> or create the virtual environment."
}

Push-Location $RepoRoot
try {
    Write-Host "[1/7] Starting Docker services..." -ForegroundColor Cyan

    $prevEap = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    & docker info *> $null
    $dockerInfoExit = $LASTEXITCODE
    $ErrorActionPreference = $prevEap
    if ($dockerInfoExit -ne 0) {
        Write-Host "ERROR: Docker is not running or cannot be reached. Please start Docker Desktop and re-run this script." -ForegroundColor Red
        exit 1
    }

    & docker compose up -d postgres memgraph
    if ($LASTEXITCODE -ne 0) {
        Stop-WithError "Failed to start Docker services (exit code $LASTEXITCODE). Check docker-compose.yml and run 'docker compose logs' for details."
    }

    $pgContainerRaw = (& docker compose ps -q postgres | Out-String).Trim()
    if ($LASTEXITCODE -ne 0 -or [string]::IsNullOrWhiteSpace($pgContainerRaw)) {
        Stop-WithError "Could not find the 'postgres' container. Run 'docker compose ps' to inspect service status."
    }
    $pgContainerId = ($pgContainerRaw -split "\r?\n")[0].Trim()

    Write-Host "Waiting for postgres to become healthy (up to 120 s)..."
    $pgDeadline = (Get-Date).AddSeconds(120)
    $pgHealthy = $false
    while ((Get-Date) -lt $pgDeadline) {
        $healthStatus = (& docker inspect --format "{{.State.Health.Status}}" $pgContainerId | Out-String).Trim()
        if ($LASTEXITCODE -ne 0) {
            Stop-WithError "Failed to inspect postgres container '$pgContainerId'. Run 'docker compose ps' to check container status."
        }
        if ($healthStatus -eq "healthy") {
            $pgHealthy = $true
            break
        }
        if ($healthStatus -eq "unhealthy") {
            Stop-WithError "Postgres container reported unhealthy. Check logs with 'docker compose logs postgres'."
        }
        Start-Sleep -Seconds 2
    }
    if (-not $pgHealthy) {
        Stop-WithError "Timed out after 120 s waiting for postgres to become healthy. Check logs with 'docker compose logs postgres'."
    }
    Write-Host "Postgres is healthy."

    Write-Host "[2/7] Running database migrations..." -ForegroundColor Cyan
    & $Python -m vigilia.infra.db.migrate
    if ($LASTEXITCODE -ne 0) {
        Stop-WithError "Database migration failed (exit code $LASTEXITCODE). Check that postgres is reachable and review the migration output above."
    }

    Write-Host "[3/7] Checking dataset..." -ForegroundColor Cyan
    if ($SkipLoad) {
        Write-Host "Skipping dataset load (-SkipLoad specified)."
    }
    else {
        $prevEap = $ErrorActionPreference
        $ErrorActionPreference = "Continue"
        $txRaw = & docker compose exec -T postgres psql -U vigilia -d vigilia -tAc "select count(*) from transactions" 2>&1
        $txExit = $LASTEXITCODE
        $ErrorActionPreference = $prevEap
        $txOutput = ($txRaw | Out-String).Trim()

        $shouldLoad = $false
        if ($txExit -ne 0) {
            if ($txOutput -match "does not exist") {
                Write-Host "Table 'transactions' does not exist yet; dataset load is required."
                $shouldLoad = $true
            }
            else {
                Stop-WithError "Failed to query 'transactions' table (exit code $txExit): $txOutput. Verify postgres is running with 'docker compose ps'."
            }
        }
        else {
            [long]$txCount = 0
            if (-not [long]::TryParse($txOutput, [ref]$txCount)) {
                Stop-WithError "Unexpected output when counting transactions: '$txOutput'. Inspect the database manually."
            }
            if ($txCount -eq 0) {
                Write-Host "Transactions table is empty (0 rows); loading dataset..."
                $shouldLoad = $true
            }
            else {
                Write-Host "Transactions table already contains $txCount rows; skipping dataset load."
            }
        }

        if ($shouldLoad) {
            if (-not (Test-Path -LiteralPath $SyntheticDataDir)) {
                Stop-WithError "Synthetic dataset directory not found at '$SyntheticDataDir'. Ensure the data directory exists or pass -SkipLoad."
            }
            & $Python -m vigilia.infra.db.loader --data $SyntheticDataDir --workers 8
            if ($LASTEXITCODE -ne 0) {
                Stop-WithError "Dataset loader failed (exit code $LASTEXITCODE). Review the loader output above and re-run."
            }
        }
    }

    Write-Host "[4/7] Running detector..." -ForegroundColor Cyan
    if ($SkipDetector) {
        Write-Host "Skipping detector (-SkipDetector specified)."
    }
    elseif (-not (Test-Path -LiteralPath $DetectorScript)) {
        Write-Warning "Detector script not found at '$DetectorScript'. Skipping detector step."
    }
    else {
        & $Python $DetectorScript
        if ($LASTEXITCODE -ne 0) {
            Stop-WithError "Detector script failed (exit code $LASTEXITCODE). Review the output above or pass -SkipDetector to bypass."
        }
    }

    Write-Host "[5/7] Checking users..." -ForegroundColor Cyan
    $userOutput = (& docker compose exec -T postgres psql -U vigilia -d vigilia -tAc "select count(*) from users" | Out-String).Trim()
    if ($LASTEXITCODE -ne 0) {
        Stop-WithError "Failed to query 'users' table (exit code $LASTEXITCODE). Ensure migrations completed and postgres is running."
    }
    [long]$userCount = 0
    if (-not [long]::TryParse($userOutput, [ref]$userCount)) {
        Stop-WithError "Unexpected output when counting users: '$userOutput'. Inspect the database manually."
    }

    if ($userCount -eq 0) {
        if (-not (Test-Path -LiteralPath $CreateUserScript)) {
            Stop-WithError "User creation script not found at '$CreateUserScript'. Restore the script and re-run."
        }
        $userName = ""
        while ([string]::IsNullOrWhiteSpace($userName)) {
            $userName = (Read-Host "No users found. Enter username for the demo user").Trim()
        }
        & $Python $CreateUserScript $userName --display-name $userName --role analyst --role auditor
        if ($LASTEXITCODE -ne 0) {
            Stop-WithError "Failed to create user '$userName' (exit code $LASTEXITCODE). Fix the error above and re-run."
        }
    }
    else {
        Write-Host "Found $userCount existing user(s); skipping user creation."
    }

    Write-Host "[6/7] Starting backend and frontend..." -ForegroundColor Cyan
    New-Item -ItemType Directory -Path $LogsDir -Force | Out-Null

    $backendProc = $null
    $frontendProc = $null

    $backendListening = Get-NetTCPConnection -LocalPort 8000 -State Listen -ErrorAction SilentlyContinue
    if ($backendListening) {
        Write-Host "Port 8000 is already listening; skipping backend startup."
    }
    else {
        $backendArgs = @("-m", "uvicorn", "vigilia.api.main:app", "--host", "127.0.0.1", "--port", "8000")
        $backendProc = Start-Process -FilePath $Python `
            -ArgumentList $backendArgs `
            -WorkingDirectory $RepoRoot `
            -WindowStyle Hidden `
            -RedirectStandardOutput $BackendOutLog `
            -RedirectStandardError $BackendErrLog `
            -PassThru
        Add-Content -LiteralPath $PidsFile -Value "backend $($backendProc.Id)"
        Write-Host "Started backend (PID $($backendProc.Id))."
    }

    $frontendListening = Get-NetTCPConnection -LocalPort 5173 -State Listen -ErrorAction SilentlyContinue
    if ($frontendListening) {
        Write-Host "Port 5173 is already listening; skipping frontend startup."
    }
    else {
        $npmCmdInfo = Get-Command -Name "npm.cmd" -ErrorAction SilentlyContinue
        if (-not $npmCmdInfo) {
            $npmCmdInfo = Get-Command -Name "npm" -ErrorAction SilentlyContinue
        }
        if (-not $npmCmdInfo) {
            Stop-WithError "'npm' was not found on PATH. Install Node.js and ensure npm is available in your PATH."
        }
        $npmPath = $npmCmdInfo.Source

        if (-not (Test-Path -LiteralPath $FrontendNodeModules)) {
            Write-Host "frontend\node_modules is missing; running 'npm --prefix frontend ci'..."
            & $npmPath --prefix $FrontendDir ci
            if ($LASTEXITCODE -ne 0) {
                Stop-WithError "'npm --prefix frontend ci' failed (exit code $LASTEXITCODE). Resolve npm errors above and re-run."
            }
        }

        $frontendArgs = @("--prefix", "`"$FrontendDir`"", "run", "dev")
        $frontendProc = Start-Process -FilePath $npmPath `
            -ArgumentList $frontendArgs `
            -WorkingDirectory $RepoRoot `
            -WindowStyle Hidden `
            -RedirectStandardOutput $FrontendOutLog `
            -RedirectStandardError $FrontendErrLog `
            -PassThru
        Add-Content -LiteralPath $PidsFile -Value "frontend $($frontendProc.Id)"
        Write-Host "Started frontend (PID $($frontendProc.Id))."
    }

    Write-Host "[7/7] Waiting for backend and frontend to respond..." -ForegroundColor Cyan

    $backendDeadline = (Get-Date).AddSeconds(60)
    $backendReady = $false
    while ((Get-Date) -lt $backendDeadline) {
        if ($null -ne $backendProc -and $backendProc.HasExited) {
            Stop-WithError "Backend process exited early with code $($backendProc.ExitCode). Check logs at '$BackendErrLog' and '$BackendOutLog'."
        }
        try {
            $healthResp = Invoke-WebRequest -Uri "http://127.0.0.1:8000/health" -TimeoutSec 5
            if ($healthResp.StatusCode -eq 200 -and ($healthResp.Content -match "\bok\b")) {
                $backendReady = $true
                break
            }
        }
        catch {
            Start-Sleep -Seconds 1
            continue
        }
        Start-Sleep -Seconds 1
    }
    if (-not $backendReady) {
        Stop-WithError "Timed out after 60 s waiting for http://127.0.0.1:8000/health to return ok. Check logs at '$BackendErrLog' and '$BackendOutLog'."
    }

    $frontendDeadline = (Get-Date).AddSeconds(60)
    $frontendReady = $false
    while ((Get-Date) -lt $frontendDeadline) {
        if ($null -ne $frontendProc -and $frontendProc.HasExited) {
            Stop-WithError "Frontend process exited early with code $($frontendProc.ExitCode). Check logs at '$FrontendErrLog' and '$FrontendOutLog'."
        }
        try {
            $feResp = Invoke-WebRequest -Uri "http://127.0.0.1:5173" -TimeoutSec 5
            if ($feResp.StatusCode -ge 200 -and $feResp.StatusCode -lt 500) {
                $frontendReady = $true
                break
            }
        }
        catch {
            Start-Sleep -Seconds 1
            continue
        }
        Start-Sleep -Seconds 1
    }
    if (-not $frontendReady) {
        Stop-WithError "Timed out after 60 s waiting for http://127.0.0.1:5173 to respond. Check logs at '$FrontendErrLog' and '$FrontendOutLog'."
    }

    Write-Host ""
    Write-Host "Vigilia is running: http://localhost:5173" -ForegroundColor Green
    Write-Host "Logs:"
    Write-Host "  Backend stdout : $BackendOutLog"
    Write-Host "  Backend stderr : $BackendErrLog"
    Write-Host "  Frontend stdout: $FrontendOutLog"
    Write-Host "  Frontend stderr: $FrontendErrLog"
}
finally {
    Pop-Location
}
