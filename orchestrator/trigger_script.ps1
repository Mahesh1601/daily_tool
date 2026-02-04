# Trigger Python Script via Orchestrator
# Quick script to execute Python_AT_Script.py

Write-Host "=" -NoNewline -ForegroundColor Cyan
Write-Host ("=" * 69) -ForegroundColor Cyan
Write-Host "🚀 Triggering Python Script Execution" -ForegroundColor Green
Write-Host "=" -NoNewline -ForegroundColor Cyan
Write-Host ("=" * 69) -ForegroundColor Cyan
Write-Host ""

Write-Host "Script to execute: " -NoNewline
Write-Host "C:\Daily_Mail_Automation\Python_AT_Script.py" -ForegroundColor Yellow
Write-Host ""

try {
    Write-Host "Sending trigger request..." -ForegroundColor Cyan
    
    $response = Invoke-RestMethod -Uri "http://localhost:8080/api/dags/execute_python_script/trigger" `
        -Method POST `
        -ContentType "application/json"
    
    Write-Host ""
    Write-Host "✓ SUCCESS!" -ForegroundColor Green
    Write-Host "Run ID: " -NoNewline
    Write-Host $response.run_id -ForegroundColor Yellow
    Write-Host "Execution Date: " -NoNewline
    Write-Host $response.execution_date -ForegroundColor Yellow
    Write-Host ""
    Write-Host "Your Python script is now executing!" -ForegroundColor Green
    Write-Host ""
    
}
catch {
    Write-Host ""
    Write-Host "✗ ERROR" -ForegroundColor Red
    Write-Host "Failed to trigger script: $_" -ForegroundColor Red
    Write-Host ""
    Write-Host "Make sure the orchestrator is running:" -ForegroundColor Yellow
    Write-Host "  cd C:\Daily_Mail_Automation\orchestrator" -ForegroundColor Gray
    Write-Host "  .\start.ps1" -ForegroundColor Gray
    Write-Host ""
}

Write-Host "=" -NoNewline -ForegroundColor Cyan
Write-Host ("=" * 69) -ForegroundColor Cyan
