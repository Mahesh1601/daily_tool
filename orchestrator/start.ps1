# Orchestrator Web UI Launcher
# Easy-to-use PowerShell script to start the orchestrator

Write-Host "=" -NoNewline -ForegroundColor Cyan
Write-Host ("=" * 69) -ForegroundColor Cyan
Write-Host "🚀 Starting Orchestrator Web UI" -ForegroundColor Green
Write-Host "=" -NoNewline -ForegroundColor Cyan
Write-Host ("=" * 69) -ForegroundColor Cyan
Write-Host ""

# Navigate to orchestrator directory
Set-Location -Path "C:\Daily_Mail_Automation\orchestrator"

# Set Python path
$env:PYTHONPATH = "C:\Daily_Mail_Automation"

# Start the web UI
Write-Host "Starting server..." -ForegroundColor Yellow
Write-Host ""

python start_web_ui.py

Write-Host ""
Write-Host "Stopped." -ForegroundColor Red
