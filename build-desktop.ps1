# Build Studio Portal as a Windows .exe (onedir) with PyInstaller.
# Run from the project root, with the venv activated:
#   pip install -r requirements-build.txt
#   .\build-desktop.ps1
#
# Output: dist\StudioPortal\StudioPortal.exe
# Data folder at runtime: %APPDATA%\StudioPortal (or STUDIO_INSTANCE).

$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

python -m PyInstaller `
  --noconfirm `
  --clean `
  --windowed `
  --name StudioPortal `
  --icon "assets\studio-portal.ico" `
  --paths . `
  --add-data "app\templates;app\templates" `
  --add-data "app\static;app\static" `
  --add-data "app\schema.sql;app" `
  --add-data "assets\studio-portal.ico;assets" `
  --hidden-import flask `
  --hidden-import jinja2 `
  --hidden-import werkzeug `
  --hidden-import click `
  --hidden-import pystray `
  --hidden-import PIL `
  --collect-all webview `
  --collect-all pystray `
  desktop.py

Write-Host ""
Write-Host "Built: dist\StudioPortal\StudioPortal.exe"
Write-Host "Data will live in %APPDATA%\StudioPortal unless STUDIO_INSTANCE is set."
