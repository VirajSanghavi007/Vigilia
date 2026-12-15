[CmdletBinding()]
param(
    [string]$Cloudflared = "C:\Users\Viraj\cloudflared.exe",
    [int]$Port = 5173
)

$ErrorActionPreference = "Stop"
$RepoRoot = Split-Path -Parent $PSScriptRoot
$LogsDir = Join-Path $RepoRoot "data\logs"
$PidsFile = Join-Path $RepoRoot "data\demo.pids"
$TunnelLog = Join-Path $LogsDir "tunnel.log"

if (-not (Test-Path -LiteralPath $Cloudflared)) {
    Write-Host "ERROR: cloudflared not found at '$Cloudflared'. Install it with 'winget install Cloudflare.cloudflared' or pass -Cloudflared." -ForegroundColor Red
    exit 1
}
$listeners = @(Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue)
if ($listeners.Count -eq 0) {
    Write-Host "ERROR: nothing is listening on port $Port. Run scripts/demo_up.ps1 first." -ForegroundColor Red
    exit 1
}
$addresses = $listeners.LocalAddress
$origin = if ($addresses -contains "127.0.0.1" -or $addresses -contains "0.0.0.0") { "http://127.0.0.1:$Port" } else { "http://[::1]:$Port" }

New-Item -ItemType Directory -Path $LogsDir -Force | Out-Null
if (Test-Path -LiteralPath $TunnelLog) { Remove-Item -LiteralPath $TunnelLog -Force }

Write-Host "Starting a Cloudflare quick tunnel to $origin ..." -ForegroundColor Cyan
$proc = Start-Process -FilePath $Cloudflared `
    -ArgumentList @("tunnel", "--no-autoupdate", "--protocol", "http2", "--url", $origin, "--logfile", $TunnelLog) `
    -WindowStyle Hidden -PassThru
Add-Content -LiteralPath $PidsFile -Value "tunnel $($proc.Id)"

$deadline = (Get-Date).AddSeconds(60)
$url = $null
while ((Get-Date) -lt $deadline -and -not $url) {
    Start-Sleep -Seconds 1
    if ($proc.HasExited) {
        Write-Host "ERROR: cloudflared exited with code $($proc.ExitCode). See '$TunnelLog'." -ForegroundColor Red
        exit 1
    }
    if (Test-Path -LiteralPath $TunnelLog) {
        $m = Select-String -LiteralPath $TunnelLog -Pattern "https://[a-z0-9-]+\.trycloudflare\.com" | Select-Object -First 1
        if ($m) { $url = $m.Matches[0].Value }
    }
}
if (-not $url) {
    Write-Host "ERROR: no tunnel URL after 60 s. See '$TunnelLog'." -ForegroundColor Red
    exit 1
}
Write-Host ""
Write-Host "Public demo link: $url" -ForegroundColor Green
Write-Host "Anyone with this link reaches the sign-in page while the tunnel runs. Stop it with scripts/demo_down.ps1."
