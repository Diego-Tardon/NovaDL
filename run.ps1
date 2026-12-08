$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
if (-not (Test-Path ".\.venv\Scripts\python.exe")) {
    Write-Host "Primero ejecuta install.ps1" -ForegroundColor Yellow
    Read-Host "Presiona Enter para salir"
    exit 1
}
& ".\.venv\Scripts\python.exe" ".\main.py"
