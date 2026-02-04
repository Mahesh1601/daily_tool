# Check Script Execution Results
# Shows recent executions of your Python script

Write-Host "=" * 70 -ForegroundColor Cyan
Write-Host "📊 Script Execution Results" -ForegroundColor Green
Write-Host "=" * 70 -ForegroundColor Cyan
Write-Host ""

try {
    # Get recent runs
    $runs = Invoke-RestMethod -Uri "http://localhost:8080/api/runs?dag_id=execute_python_script&limit=5"
    
    if ($runs.Count -eq 0) {
        Write-Host "No executions found yet." -ForegroundColor Yellow
        Write-Host "Run .\trigger_script.ps1 to execute your script." -ForegroundColor Yellow
    }
    else {
        Write-Host "Recent Executions:" -ForegroundColor Cyan
        Write-Host ""
        
        foreach ($run in $runs) {
            $stateColor = switch ($run.state) {
                "success" { "Green" }
                "failed" { "Red" }
                "running" { "Yellow" }
                default { "Gray" }
            }
            
            Write-Host "Run ID: " -NoNewline
            Write-Host $run.run_id -ForegroundColor Yellow
            Write-Host "  State: " -NoNewline
            Write-Host $run.state.ToUpper() -ForegroundColor $stateColor
            Write-Host "  Time: " -NoNewline
            Write-Host $run.execution_date
            
            # Get tasks for this run
            $tasks = Invoke-RestMethod -Uri "http://localhost:8080/api/runs/$($run.run_id)/tasks"
            
            if ($tasks.Count -gt 0) {
                Write-Host "  Task: $($tasks[0].task_id) - $($tasks[0].state)" -ForegroundColor Gray
                
                # Show log preview if available
                if ($tasks[0].id) {
                    try {
                        $logs = Invoke-RestMethod -Uri "http://localhost:8080/api/tasks/$($tasks[0].id)/logs"
                        if ($logs.logs.Count -gt 0) {
                            Write-Host "  Last log:" -ForegroundColor Gray
                            $lastLog = $logs.logs[-1]
                            Write-Host "    [$($lastLog.level)] $($lastLog.message)" -ForegroundColor DarkGray
                        }
                    }
                    catch {
                        # Logs not available yet
                    }
                }
            }
            Write-Host ""
        }
    }
    
}
catch {
    Write-Host "Error fetching results: $_" -ForegroundColor Red
    Write-Host "Make sure the orchestrator is running (.\start.ps1)" -ForegroundColor Yellow
}

Write-Host "=" * 70 -ForegroundColor Cyan
Write-Host ""
Write-Host "💡 Tip: Run this script anytime to check your execution history!" -ForegroundColor Cyan
