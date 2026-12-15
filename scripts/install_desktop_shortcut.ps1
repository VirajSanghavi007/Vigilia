[CmdletBinding()]
param(
    [string]$Python = "C:\Users\Viraj\venv\Scripts\python.exe",
    [switch]$Remove
)

$ErrorActionPreference = "Stop"
$RepoRoot = Split-Path -Parent $PSScriptRoot
$Launcher = Join-Path $RepoRoot "scripts\vigilia_desktop.pyw"
$Icon = Join-Path $RepoRoot "src\vigilia\desktop\vigilia.ico"
$Pythonw = Join-Path (Split-Path -Parent $Python) "pythonw.exe"

$Targets = @(
    (Join-Path ([Environment]::GetFolderPath("Desktop")) "Vigilia.lnk"),
    (Join-Path ([Environment]::GetFolderPath("Programs")) "Vigilia.lnk")
)

if ($Remove) {
    foreach ($t in $Targets) {
        if (Test-Path -LiteralPath $t) { Remove-Item -LiteralPath $t -Force; Write-Host "Removed $t" }
    }
    exit 0
}

if (-not (Test-Path -LiteralPath $Pythonw)) {
    Write-Host "ERROR: pythonw.exe not found next to '$Python'. Pass -Python <path to python.exe>." -ForegroundColor Red
    exit 1
}
& $Python -c "import webview" 2>$null
if ($LASTEXITCODE -ne 0) {
    Write-Host "ERROR: pywebview is not installed for '$Python'. Install the 'desktop' extra first." -ForegroundColor Red
    exit 1
}

$shell = New-Object -ComObject WScript.Shell
foreach ($t in $Targets) {
    $lnk = $shell.CreateShortcut($t)
    $lnk.TargetPath = $Pythonw
    $lnk.Arguments = "`"$Launcher`""
    $lnk.WorkingDirectory = $RepoRoot
    $lnk.IconLocation = "$Icon,0"
    $lnk.Description = "Vigilia AML dashboard"
    $lnk.Save()
    Write-Host "Created $t"
}
Write-Host "Double-click Vigilia on the Desktop or in the Start Menu. Docker Desktop must be running." -ForegroundColor Green
