[CmdletBinding()]
param(
    [switch]$StopDocker
)

$ErrorActionPreference = "Stop"
$PSNativeCommandUseErrorActionPreference = $false

$RepoRoot = Split-Path -Parent $PSScriptRoot
$PidsFile = Join-Path $RepoRoot "data\demo.pids"

function Get-DescendantProcessIds {
    param(
        [int]$RootPid,
        [object[]]$AllProcesses,
        [System.Collections.Generic.HashSet[int]]$Visited
    )

    $descendants = [System.Collections.Generic.List[int]]::new()
    if (-not $Visited.Add($RootPid)) {
        return $descendants
    }

    $children = $AllProcesses | Where-Object { [int]$_.ParentProcessId -eq $RootPid }
    foreach ($child in $children) {
        $childPid = [int]$child.ProcessId
        $nested = Get-DescendantProcessIds -RootPid $childPid -AllProcesses $AllProcesses -Visited $Visited
        foreach ($n in $nested) {
            $descendants.Add($n)
        }
        $descendants.Add($childPid)
    }

    return $descendants
}

$stoppedAny = $false

if (-not (Test-Path -LiteralPath $PidsFile)) {
    Write-Host "Nothing is running (no PID file found at '$PidsFile')."
}
else {
    $lines = Get-Content -LiteralPath $PidsFile | Where-Object { -not [string]::IsNullOrWhiteSpace($_) }
    if ($lines.Count -eq 0) {
        Write-Host "Nothing is running (PID file '$PidsFile' is empty)."
    }
    else {
        $allProcesses = Get-CimInstance -ClassName Win32_Process -Property ProcessId, ParentProcessId, Name
        $visited = [System.Collections.Generic.HashSet[int]]::new()

        foreach ($line in $lines) {
            $parts = $line.Trim() -split "\s+"
            if ($parts.Count -lt 2) {
                continue
            }

            $procName = $parts[0]
            [int]$rootPid = 0
            if (-not [int]::TryParse($parts[1], [ref]$rootPid)) {
                continue
            }

            $rootProc = Get-Process -Id $rootPid -ErrorAction SilentlyContinue
            if (-not $rootProc) {
                Write-Host "$procName (PID $rootPid) is not running."
                continue
            }

            $childPids = Get-DescendantProcessIds -RootPid $rootPid -AllProcesses $allProcesses -Visited $visited
            foreach ($childPid in $childPids) {
                $childProc = Get-Process -Id $childPid -ErrorAction SilentlyContinue
                if ($childProc) {
                    Stop-Process -Id $childPid -Force -ErrorAction SilentlyContinue
                    Write-Host "Stopped $procName child process (PID $childPid)."
                    $stoppedAny = $true
                }
            }

            Stop-Process -Id $rootPid -Force -ErrorAction SilentlyContinue
            Write-Host "Stopped $procName (PID $rootPid)."
            $stoppedAny = $true
        }

        if (-not $stoppedAny) {
            Write-Host "No running demo processes found."
        }
    }

    Remove-Item -LiteralPath $PidsFile -Force
    Write-Host "Removed PID file '$PidsFile'."
}

if ($StopDocker) {
    Write-Host "Stopping Docker services..." -ForegroundColor Cyan
    Push-Location $RepoRoot
    try {
        & docker compose stop
        if ($LASTEXITCODE -ne 0) {
            Write-Host "ERROR: 'docker compose stop' failed (exit code $LASTEXITCODE)." -ForegroundColor Red
            exit 1
        }
        Write-Host "Docker services stopped."
    }
    finally {
        Pop-Location
    }
}
