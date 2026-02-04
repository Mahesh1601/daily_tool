"""Server management API endpoints."""

from fastapi import APIRouter, HTTPException, Depends, BackgroundTasks
import logging
from pydantic import BaseModel
from typing import List, Optional, Dict, Any
from datetime import datetime
import yaml
from pathlib import Path
from sqlalchemy.orm import Session
from ..persistence.database import get_session
from ..persistence.models import DAGRun, TaskInstance
from ..core.task import TaskState, TaskContext
from ..core.ssh_operator import SSHOperator
from ..core.operators import BashOperator
from .dependencies import get_scheduler
from .background_tasks import monitor_and_send_email

router = APIRouter()
logger = logging.getLogger(__name__)

# Server configuration file path
SERVERS_CONFIG = Path(__file__).parent.parent / "config" / "servers.yaml"


class ServerConfig(BaseModel):
    """Server configuration model."""
    name: str
    hostname: str
    username: str
    password: Optional[str] = None
    ssh_key_path: Optional[str] = None
    port: int = 22
    description: Optional[str] = ""
    tags: List[str] = []


class TaskRequest(BaseModel):
    """Individual task request model."""
    type: str  # 'commands', 'testng', 'python'
    data: Dict[str, Any]


class CommandExecutionRequest(BaseModel):
    """Command execution request model."""
    server_names: List[str]
    tasks: List[TaskRequest]
    send_email: bool = True
    email_recipients: Optional[List[str]] = None


def load_servers():
    """Load servers from YAML config."""
    if not SERVERS_CONFIG.exists():
        return {}
    
    with open(SERVERS_CONFIG) as f:
        config = yaml.safe_load(f) or {}
    
    return config.get('servers', {})


def save_servers(servers: Dict):
    """Save servers to YAML config."""
    config = {}
    
    if SERVERS_CONFIG.exists():
        with open(SERVERS_CONFIG) as f:
            config = yaml.safe_load(f) or {}
    
    config['servers'] = servers
    
    SERVERS_CONFIG.parent.mkdir(parents=True, exist_ok=True)
    with open(SERVERS_CONFIG, 'w') as f:
        yaml.dump(config, f, default_flow_style=False)


@router.get("/servers")
async def list_servers():
    """List all configured servers."""
    servers = load_servers()
    return {"servers": servers}


@router.post("/servers")
async def add_server(server: ServerConfig):
    """Add a new server."""
    servers = load_servers()
    
    if server.name in servers:
        raise HTTPException(status_code=400, detail=f"Server '{server.name}' already exists")
    
    servers[server.name] = {
        "hostname": server.hostname,
        "username": server.username,
        "port": server.port,
        "description": server.description,
        "tags": server.tags
    }
    
    if server.password:
        servers[server.name]["password"] = server.password
    if server.ssh_key_path:
        servers[server.name]["ssh_key_path"] = server.ssh_key_path
    
    save_servers(servers)
    
    return {"message": f"Server '{server.name}' added successfully", "server": servers[server.name]}


@router.put("/servers/{server_name}")
async def update_server(server_name: str, server: ServerConfig):
    """Update an existing server."""
    servers = load_servers()
    
    if server_name not in servers:
        raise HTTPException(status_code=404, detail=f"Server '{server_name}' not found")
    
    # Remove old entry if name changed
    if server_name != server.name:
        del servers[server_name]
    
    servers[server.name] = {
        "hostname": server.hostname,
        "username": server.username,
        "port": server.port,
        "description": server.description,
        "tags": server.tags
    }
    
    if server.password:
        servers[server.name]["password"] = server.password
    if server.ssh_key_path:
        servers[server.name]["ssh_key_path"] = server.ssh_key_path
    
    save_servers(servers)
    
    return {"message": f"Server '{server.name}' updated successfully"}


@router.delete("/servers/{server_name}")
async def delete_server(server_name: str):
    """Delete a server."""
    servers = load_servers()
    
    if server_name not in servers:
        raise HTTPException(status_code=404, detail=f"Server '{server_name}' not found")
    
    del servers[server_name]
    save_servers(servers)
    
    return {"message": f"Server '{server_name}' deleted successfully"}


@router.post("/execute-commands")
async def execute_commands(
    request: CommandExecutionRequest, 
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_session)
):
    """Execute multiple types of tasks on selected servers and record in DB."""
    servers = load_servers()
    triggered_tasks = []
    
    # Create a unique run ID for this ad-hoc execution
    execution_date = datetime.utcnow()
    run_id = f"manual_multi_{execution_date.strftime('%Y%m%d_%H%M%S')}"
    
    # Create DAGRun entry
    dag_run = DAGRun(
        dag_id="adhoc_multi_server",
        run_id=run_id,
        state="running",
        execution_date=execution_date,
        start_date=execution_date,
        conf={"tasks": [t.dict() for t in request.tasks]}
    )
    db.add(dag_run)
    db.commit() # COMMIT DAG Run so it's visible to executor immediately
    db.refresh(dag_run)
    
    for server_name in request.server_names:
        # Handle Local Execution for 'orchestrator'
        if server_name == 'orchestrator':
             server_config = {"hostname": "localhost", "username": "local"} # Dummy config
             is_local = True
        elif server_name not in servers:
            continue
        else:
            server_config = servers[server_name]
            is_local = False
            
        all_commands = []
        
        for task in request.tasks:
            if task.type == 'commands':
                all_commands.extend(task.data.get('commands', []))
            elif task.type == 'testng':
                xml_path = task.data.get('testng_xml_path')
                maven_cmd = task.data.get('maven_command', 'mvn test')
                work_dir = task.data.get('working_directory')
                maven_args = task.data.get('maven_args', '')
                cmd = f"cd {work_dir} && " if work_dir else ""
                cmd += f"{maven_cmd} -DsuiteXmlFile={xml_path} {maven_args}"
                all_commands.append(cmd)
            elif task.type == 'python':
                # Skip orchestrator-local tasks for remote execution
                if task.data.get('method') == 'orchestrator':
                    continue
                    
                if 'python_script_path' in task.data:
                    script_path = task.data.get('python_script_path')
                    interpreter = task.data.get('python_interpreter', 'python3')
                    work_dir = task.data.get('working_directory')
                    args = task.data.get('script_args', '')
                    cmd = f"cd {work_dir} && " if work_dir else ""
                    cmd += f"{interpreter} {script_path} {args}"
                    all_commands.append(cmd)
                elif 'python_script_content' in task.data:
                    dest_path = task.data.get('remote_dest_path', '/tmp/script.py')
                    all_commands.append(f"python3 {dest_path}")

        if all_commands:
            # Create TaskInstance for this server
            task_inst = TaskInstance(
                task_id=f"execute_on_{server_name}",
                dag_id="adhoc_multi_server",
                dag_run_id=dag_run.id,
                state="queued", # Start as queued
                start_date=datetime.utcnow(),
                hostname=server_config['hostname']
            )
            db.add(task_inst)
            db.commit()  # COMMIT needed (not just flush) so executor's session sees it immediately
            db.refresh(task_inst)
            
            # Trigger actual execution
            try:
                scheduler = get_scheduler()
                
                if is_local:
                    # Execute locally using BashOperator
                    # PowerShell (v5.1 default) doesn't support '&&'. Use ';' and ErrorActionPreference
                    # Also replace inner '&&' (from cd ... && mvn ...) with ';'
                    joined_cmd = " ; ".join(all_commands)
                    full_cmd = f"$ErrorActionPreference = 'Stop'; {joined_cmd}".replace(" && ", " ; ")
                    
                    operator = BashOperator(
                        task_id=f"execute_on_{server_name}",
                        bash_command=full_cmd
                    )
                else:
                    # Create SSH Operator
                    operator = SSHOperator(
                    task_id=f"execute_on_{server_name}",
                    hostname=server_config['hostname'],
                    username=server_config['username'],
                    password=server_config.get('password'),
                    ssh_key_path=server_config.get('ssh_key_path'),
                    port=server_config.get('port', 22),
                    commands=all_commands
                )
                
                # Create Task Context
                context = TaskContext(
                    task_id=f"execute_on_{server_name}",
                    dag_id="adhoc_multi_server",
                    dag_run_id=dag_run.run_id,  # FIX: Use run_id string, not integer ID
                    execution_date=execution_date
                )
                
                # Submit to executor
                scheduler.executor.submit_task(operator, context)
                
                triggered_tasks.append({
                    "server": server_name,
                    "commands_count": len(all_commands),
                    "task_instance_id": task_inst.id
                })
                logger.info(f"Submitted {len(all_commands)} commands for {server_name} to executor")
                
            except Exception as e:
                logger.error(f"Failed to submit task for {server_name}: {e}")
                task_inst.state = "failed"
                task_inst.error_message = str(e)
                task_inst.error_message = str(e)
    
    # Handle Local Orchestrator Tasks (Python)
    for task in request.tasks:
        if task.type == 'python' and task.data.get('method') == 'orchestrator':
            script_path = task.data.get('python_script_path')
            if not script_path:
                continue
                
            server_name = "orchestrator"
            logger.info(f"Preparing to execute local script: {script_path}")
            
            # Create TaskInstance for local execution
            task_inst = TaskInstance(
                task_id=f"execute_local_script",
                dag_id="adhoc_multi_server",
                dag_run_id=dag_run.id,
                state="queued",
                start_date=datetime.utcnow(),
                hostname="localhost"
            )
            db.add(task_inst)
            db.commit()  # COMMIT needed (not just flush) so executor's session sees it immediately
            db.refresh(task_inst)
            
            try:
                scheduler = get_scheduler()
                
                # Execute using BashOperator (runs locally)
                # Use python or python3 depending on OS/Needs. On Windows 'python' is standard.
                cmd = f"python {script_path}"
                
                operator = BashOperator(
                    task_id=f"execute_local_script",
                    bash_command=cmd
                )
                
                context = TaskContext(
                    task_id=f"execute_local_script",
                    dag_id="adhoc_multi_server",
                    dag_run_id=dag_run.run_id,
                    execution_date=execution_date
                )
                
                scheduler.executor.submit_task(operator, context)
                
                triggered_tasks.append({
                    "server": "orchestrator",
                    "commands_count": 1,
                    "task_instance_id": task_inst.id
                })
                logger.info(f"Submitted local script {script_path} to executor")
                
            except Exception as e:
                logger.error(f"Failed to submit local script task: {e}")
                task_inst.state = "failed"
                task_inst.error_message = str(e)
    
    if triggered_tasks and request.send_email:
        background_tasks.add_task(
            monitor_and_send_email, 
            run_id=run_id, 
            recipients=request.email_recipients
        )

    return {
        "message": f"Execution triggered on {len(triggered_tasks)} servers",
        "details": triggered_tasks,
        "run_id": run_id
    }
