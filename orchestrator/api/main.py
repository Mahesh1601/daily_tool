"""FastAPI web application for orchestrator UI."""

import logging
from datetime import datetime
from typing import List, Optional
from fastapi import FastAPI, Depends, HTTPException, Query
from fastapi.staticfiles import StaticFiles
from fastapi.responses import HTMLResponse, FileResponse
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy.orm import Session
from pydantic import BaseModel
from pathlib import Path

from ..persistence.database import get_session
from ..persistence.models import DAGRun, TaskInstance, DAGMetadata, Log, XCom
from ..scheduler.scheduler import Scheduler
from .dependencies import get_scheduler, set_scheduler

logger = logging.getLogger(__name__)

# Initialize FastAPI app
app = FastAPI(
    title="Orchestrator API",
    description="Airflow-like workflow orchestration system",
    version="1.0.0"
)

# CORS middleware
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # Configure appropriately for production
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Include server management routes
from .server_routes import router as server_router
app.include_router(server_router, prefix="/api", tags=["servers"])


# Pydantic models for API
class DAGInfo(BaseModel):
    dag_id: str
    description: Optional[str]
    schedule_interval: Optional[str]
    is_paused: bool
    is_active: bool
    tags: Optional[List[str]]
    last_execution_date: Optional[datetime]
    next_execution_date: Optional[datetime]

    class Config:
        from_attributes = True


class DAGRunInfo(BaseModel):
    id: int
    dag_id: str
    run_id: str
    state: str
    execution_date: datetime
    start_date: Optional[datetime]
    end_date: Optional[datetime]

    class Config:
        from_attributes = True


class TaskInstanceInfo(BaseModel):
    id: int
    task_id: str
    dag_id: str
    state: str
    try_number: int
    max_tries: int
    start_date: Optional[datetime]
    end_date: Optional[datetime]
    duration_seconds: Optional[int]

    class Config:
        from_attributes = True


class TriggerDAGRequest(BaseModel):
    execution_date: Optional[datetime] = None


class TriggerDAGResponse(BaseModel):
    run_id: str
    message: str


class TaskDependencyInfo(BaseModel):
    task_id: str
    upstream: List[str]
    downstream: List[str]
    operator: str


class DAGStructureInfo(BaseModel):
    dag_id: str
    tasks: List[TaskDependencyInfo]


# API Endpoints

@app.get("/api/dags", response_model=List[DAGInfo])
async def list_dags(
    paused: Optional[bool] = Query(None, description="Filter by paused state"),
    db: Session = Depends(get_session)
):
    """List all registered DAGs."""
    query = db.query(DAGMetadata)
    
    if paused is not None:
        query = query.filter(DAGMetadata.is_paused == paused)
    
    dags = query.all()
    return dags


@app.get("/api/dags/{dag_id}", response_model=DAGInfo)
async def get_dag(dag_id: str, db: Session = Depends(get_session)):
    """Get details for a specific DAG."""
    dag = db.query(DAGMetadata).filter(DAGMetadata.dag_id == dag_id).first()
    
    if not dag:
        raise HTTPException(status_code=404, detail=f"DAG {dag_id} not found")
    
    return dag


@app.post("/api/dags/{dag_id}/trigger", response_model=TriggerDAGResponse)
async def trigger_dag(
    dag_id: str,
    request: TriggerDAGRequest = None,
    db: Session = Depends(get_session)
):
    """Manually trigger a DAG run."""
    scheduler = get_scheduler()
    
    # Check if DAG exists
    dag = db.query(DAGMetadata).filter(DAGMetadata.dag_id == dag_id).first()
    if not dag:
        raise HTTPException(status_code=404, detail=f"DAG {dag_id} not found")
    
    # Trigger DAG
    try:
        run_id = scheduler.trigger_dag_manually(dag_id)
        return TriggerDAGResponse(
            run_id=run_id,
            message=f"DAG {dag_id} triggered successfully"
        )
    except Exception as e:
        logger.error(f"Error triggering DAG {dag_id}: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/api/dags/{dag_id}/pause")
async def pause_dag(dag_id: str, db: Session = Depends(get_session)):
    """Pause a DAG (stop scheduling)."""
    scheduler = get_scheduler()
    
    dag = db.query(DAGMetadata).filter(DAGMetadata.dag_id == dag_id).first()
    if not dag:
        raise HTTPException(status_code=404, detail=f"DAG {dag_id} not found")
    
    scheduler.pause_dag(dag_id)
    return {"message": f"DAG {dag_id} paused"}


@app.post("/api/dags/{dag_id}/unpause")
async def unpause_dag(dag_id: str, db: Session = Depends(get_session)):
    """Unpause a DAG (resume scheduling)."""
    scheduler = get_scheduler()
    
    dag = db.query(DAGMetadata).filter(DAGMetadata.dag_id == dag_id).first()
    if not dag:
        raise HTTPException(status_code=404, detail=f"DAG {dag_id} not found")
    
    scheduler.unpause_dag(dag_id)
    return {"message": f"DAG {dag_id} unpaused"}


@app.get("/api/runs", response_model=List[DAGRunInfo])
async def list_runs(
    dag_id: Optional[str] = Query(None, description="Filter by DAG ID"),
    state: Optional[str] = Query(None, description="Filter by state"),
    limit: int = Query(50, description="Maximum number of runs to return"),
    db: Session = Depends(get_session)
):
    """List DAG runs."""
    query = db.query(DAGRun).order_by(DAGRun.execution_date.desc())
    
    if dag_id:
        query = query.filter(DAGRun.dag_id == dag_id)
    
    if state:
        query = query.filter(DAGRun.state == state)
    
    runs = query.limit(limit).all()
    return runs


@app.get("/api/runs/{run_id}", response_model=DAGRunInfo)
async def get_run(run_id: str, db: Session = Depends(get_session)):
    """Get details for a specific DAG run."""
    run = db.query(DAGRun).filter(DAGRun.run_id == run_id).first()
    
    if not run:
        raise HTTPException(status_code=404, detail=f"Run {run_id} not found")
    
    return run


@app.get("/api/runs/{run_id}/tasks", response_model=List[TaskInstanceInfo])
async def get_run_tasks(run_id: str, db: Session = Depends(get_session)):
    """Get all task instances for a DAG run."""
    run = db.query(DAGRun).filter(DAGRun.run_id == run_id).first()
    
    if not run:
        raise HTTPException(status_code=404, detail=f"Run {run_id} not found")
    
    tasks = db.query(TaskInstance).filter(TaskInstance.dag_run_id == run.id).all()
    return tasks


@app.get("/api/tasks/{task_instance_id}/logs")
async def get_task_logs(
    task_instance_id: int,
    since_id: Optional[int] = Query(None, description="Only return logs with ID greater than this"),
    db: Session = Depends(get_session)
):
    """Get logs for a specific task instance."""
    task = db.query(TaskInstance).filter(TaskInstance.id == task_instance_id).first()
    
    if not task:
        raise HTTPException(status_code=404, detail=f"Task instance {task_instance_id} not found")
    
    query = db.query(Log).filter(Log.task_instance_id == task_instance_id)
    
    if since_id is not None:
        query = query.filter(Log.id > since_id)
        
    logs = query.order_by(Log.timestamp).all()
    
    max_id = since_id or 0
    if logs:
        max_id = max(log.id for log in logs)
    
    return {
        "task_id": task.task_id,
        "dag_id": task.dag_id,
        "max_id": max_id,
        "logs": [
            {
                "id": log.id,
                "timestamp": log.timestamp,
                "level": log.log_level,
                "message": log.message,
                "source": log.source
            }
            for log in logs
        ]
    }


@app.get("/api/tasks/{task_instance_id}/xcom")
async def get_task_xcom(
    task_instance_id: int,
    key: Optional[str] = Query(None, description="XCom key to retrieve"),
    db: Session = Depends(get_session)
):
    """Get XCom values for a specific task instance."""
    task = db.query(TaskInstance).filter(TaskInstance.id == task_instance_id).first()
    
    if not task:
        raise HTTPException(status_code=404, detail=f"Task instance {task_instance_id} not found")
    
    query = db.query(XCom).filter(XCom.task_id == task.task_id, XCom.dag_run_id == task.dag_run_id)
    
    if key:
        query = query.filter(XCom.key == key)
        xcom = query.first()
        if not xcom:
            raise HTTPException(status_code=404, detail=f"XCom key '{key}' not found for task {task_instance_id}")
        return {
            "key": xcom.key,
            "value": xcom.value,
            "timestamp": xcom.timestamp
        }
    else:
        # Return all XCom values for this task
        xcoms = query.all()
        return {
            "task_id": task.task_id,
            "dag_id": task.dag_id,
            "xcoms": [
                {
                    "key": x.key,
                    "value": x.value,
                    "timestamp": x.timestamp
                }
                for x in xcoms
            ]
        }


@app.get("/api/dags/{dag_id}/structure", response_model=DAGStructureInfo)
async def get_dag_structure(dag_id: str):
    """Get the structure (tasks and dependencies) of a DAG."""
    scheduler = get_scheduler()
    dag = scheduler.get_dag(dag_id)
    
    if not dag:
        raise HTTPException(status_code=404, detail=f"DAG {dag_id} not found")
    
    tasks_info = []
    for task_id, task in dag.tasks.items():
        tasks_info.append(TaskDependencyInfo(
            task_id=task_id,
            upstream=[t.task_id for t in task.upstream_tasks],
            downstream=[t.task_id for t in task.downstream_tasks],
            operator=task.__class__.__name__
        ))
        
    return DAGStructureInfo(
        dag_id=dag_id,
        tasks=tasks_info
    )


@app.get("/api/health")
async def health_check():
    """Health check endpoint."""
    scheduler = get_scheduler()
    
    return {
        "status": "healthy",
        "scheduler_running": scheduler._scheduler.running if scheduler else False,
        "executor_running": scheduler.executor.is_running() if scheduler else False,
        "timestamp": datetime.utcnow()
    }


# Serve static files for UI
ui_dir = Path(__file__).parent.parent / "ui"
if ui_dir.exists():
    # Mount static files
    app.mount("/static", StaticFiles(directory=str(ui_dir)), name="static")

# Serve server management UI
@app.get("/servers", response_class=HTMLResponse)
async def serve_servers_ui():
    servers_html = Path(__file__).parent.parent / "ui" / "servers.html"
    if servers_html.exists():
        with open(servers_html, 'r', encoding='utf-8') as f:
            return f.read()
    return "<h1>Server Management UI not found</h1>"

# Serve UI at root with live status monitoring
@app.get("/", response_class=HTMLResponse)
async def serve_ui():
    return"""<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Orchestrator - Live Monitor</title>
    <style>
        body { font-family: system-ui, -apple-system, sans-serif; background: #0d1117; color: #e6edf3; padding: 1rem; max-width: 1200px; margin: 0 auto; }
        h1 { color: #58a6ff; margin-bottom: 1rem; }
        .card { background: #161b22; border: 1px solid #30363d; border-radius: 6px; padding: 1.25rem; margin-bottom: 1rem; }
        button { background: #3fb950; color: white; border: none; padding: 0.65rem 1.25rem; border-radius: 6px; cursor: pointer; font-size: 0.95rem; margin: 0.25rem 0.5rem 0.25rem 0; }
        button:hover { background: #2ea043; }
        button:disabled { background: #484f58; cursor: not-allowed; }
        .refresh-btn { background: #1f6feb; font-size: 0.85rem; padding: 0.5rem 1rem; }
        .refresh-btn:hover { background: #1a56db; }
        code { background: #000; padding: 0.2rem 0.4rem; border-radius: 3px; font-size: 0.9rem; }
        table { width: 100%; border-collapse: collapse; margin-top: 1rem; }
        th { background: #1f2937; padding: 0.75rem; text-align: left; font-weight: 600; border-bottom: 2px solid #30363d; }
        td { padding: 0.75rem; border-bottom: 1px solid #30363d; }
        tr:hover { background: #1f2937; }
        .status-badge { display: inline-block; padding: 0.25rem 0.6rem; border-radius: 12px; font-size: 0.8rem; font-weight: 600; text-transform: uppercase; }
        .status-running { background: #1f6feb; color: white; }
        .status-success { background: #2ea043; color: white; }
        .status-failed { background: #da3633; color: white; }
        .status-pending { background: #d29922; color: #000; }
        .auto-refresh { font-size: 0.85rem; color: #8b949e; margin-left: 1rem; }
        .live-indicator { display: inline-block; width: 8px; height: 8px; background: #2ea043; border-radius: 50%; margin-right: 0.5rem; animation: pulse 2s infinite; }
        @keyframes pulse { 0%, 100% { opacity: 1; } 50% { opacity: 0.5; } }
        .header-row { display: flex; justify-content: space-between; align-items: center; margin-bottom: 1rem; }
    </style>
</head>
<body>
    <div class="header-row">
        <h1><span class="live-indicator"></span>Orchestrator - Live Monitor</h1>
        <div>
            <a href="/servers" style="color: #58a6ff; text-decoration: none; margin-right: 1rem; font-size: 0.9rem;">🖥️ Multi-Server Management</a>
            <button class="refresh-btn" onclick="refreshStatus()">🔄 Refresh Now</button>
            <span class="auto-refresh" id="autoRefreshText">Auto-refresh: 5s</span>
        </div>
    </div>
    
    <div class="card">
        <h2>Quick Actions</h2>
        <p><strong>Script:</strong> <code>C:\\Daily_Mail_Automation\\Python_AT_Script.py</code></p>
        <button onclick="triggerScript()">▶ Run Script Now</button>
        <button onclick="refreshStatus()">📊 Refresh Status</button>
        <button onclick="window.location.href='/servers'">🖥️ Manage Servers</button>
    </div>
    
    <div class="card">
        <h2>Recent Executions</h2>
        <div id="executions">
            <p style="color: #8b949e;">Loading...</p>
        </div>
    </div>

    <script>
        let refreshInterval;
        let countdown = 5;

        async function triggerScript() {
            try {
                const res = await fetch('/api/dags/execute_python_script/trigger', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' }
                });
                const data = await res.json();
                alert(`✓ Script triggered!\\nRun ID: ${data.run_id}`);
                refreshStatus();
            } catch (err) {
                alert(`✗ Error: ${err.message}`);
            }
        }

        async function refreshStatus() {
            try {
                // Fetch ALL DAG runs, not just execute_python_script
                const res = await fetch('/api/runs?limit=20');
                const runs = await res.json();
                
                if (runs.length === 0) {
                    document.getElementById('executions').innerHTML = '<p style="color: #8b949e;">No executions yet. Trigger tasks from the Servers page or click "Run Script Now".</p>';
                    return;
                }

                let html = '<table><thead><tr><th>DAG</th><th>Run ID</th><th>Status</th><th>Started</th><th>Duration</th></tr></thead><tbody>';
                
                for (const run of runs) {
                    const statusClass = 'status-' + run.state;
                    const startTime = run.start_date ? new Date(run.start_date).toLocaleString() : 'Not started';
                    
                    let duration = '-';
                    if (run.start_date && run.end_date) {
                        const diff = Math.round((new Date(run.end_date) - new Date(run.start_date)) / 1000);
                        duration = diff + 's';
                    } else if (run.start_date) {
                        const diff = Math.round((new Date() - new Date(run.start_date)) / 1000);
                        duration = diff + 's (running)';
                    }
                    
                    html += `<tr>
                        <td><code style="font-size: 0.75rem;">${run.dag_id}</code></td>
                        <td><code style="font-size: 0.75rem;">${run.run_id.substring(0, 35)}...</code></td>
                        <td><span class="status-badge ${statusClass}">${run.state}</span></td>
                        <td style="font-size: 0.85rem;">${startTime}</td>
                        <td>${duration}</td>
                    </tr>`;
                }
                
                html += '</tbody></table>';
                document.getElementById('executions').innerHTML = html;
                
            } catch (err) {
                document.getElementById('executions').innerHTML = `<p style="color: #da3633;">Error loading status: ${err.message}</p>`;
            }
        }

        function startAutoRefresh() {
            refreshStatus();
            
            refreshInterval = setInterval(() => {
                countdown--;
                document.getElementById('autoRefreshText').textContent = `Auto-refresh: ${countdown}s`;
                
                if (countdown <= 0) {
                    refreshStatus();
                    countdown = 5;
                }
            }, 1000);
        }

        window.onload = startAutoRefresh;
    </script>
</body>
</html>"""


# Initialize scheduler on startup
@app.on_event("startup")
async def startup_event():
    """Initialize scheduler and executor on app startup."""
    logger.info("Initializing scheduler and executor...")
    
    # Get DAG directory
    dag_directory = str(Path(__file__).parent.parent / "dags")
    logger.info(f"DAG directory: {dag_directory}")
    
    # Import Executor
    from ..executor.executor import Executor
    
    # Initialize executor
    executor = Executor(max_workers=5)
    executor.start()
    logger.info("Executor started")
    
    # Initialize scheduler with dag directory and executor
    scheduler = Scheduler(
        dag_directory=dag_directory,
        executor=executor,
        max_parallel_dags=5,
        scan_interval_seconds=30
    )
    
    # Note: We don't start the scheduler's own thread since we're only using manual triggers
    # for the ad-hoc executions. If you want scheduled DAGs, call scheduler.start()
    
    # Set global scheduler instance
    set_scheduler(scheduler)
    logger.info("Scheduler initialized and set globally")


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8080)
