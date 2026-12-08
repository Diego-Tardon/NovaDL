$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

Write-Host "== Media Downloader: instalador ==" -ForegroundColor Magenta

if (-not (Get-Command py -ErrorAction SilentlyContinue)) {
    Write-Host "No se encontró Python. Instala Python 3.11 o superior desde https://www.python.org/downloads/windows/" -ForegroundColor Red
    Write-Host "Durante la instalación marca 'Add python.exe to PATH'."
    Read-Host "Presiona Enter para salir"
    exit 1
}

py -3 -m venv .venv
& ".\.venv\Scripts\python.exe" -m pip install --upgrade pip
& ".\.venv\Scripts\python.exe" -m pip install -r requirements.txt

Write-Host ""
Write-Host "Dependencias de Python instaladas." -ForegroundColor Green
Write-Host "Ahora instala FFmpeg siguiendo README.md y ejecuta run.ps1."
Read-Host "Presiona Enter para terminar"
