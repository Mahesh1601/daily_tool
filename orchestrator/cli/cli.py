"""Command-line interface for the orchestrator."""

import click
import logging
import yaml
import sys
from pathlib import Path
from rich.console import Console
from rich.table import Table
from tabulate import tabulate

# Add parent directory to path for imports
sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from orchestrator.persistence.database import init_db, get_db
from orchestrator.persistence.models import DAGMetadata, DAGRun, TaskInstance
from orchestrator.scheduler.scheduler import Scheduler
from orchestrator.executor.executor import Executor
from orchestrator.api.main import app, set_scheduler
import uvicorn

console = Console()
logger = logging.getLogger(__name__)


def load_config(config_path: str = "config.yaml") -> dict:
    """Load configuration from YAML file."""
    config_file = Path(config_path)
    
    if not config_file.exists():
        console.print(f"[red]Config file not found: {config_path}[/red]")
        sys.exit(1)
    
    with open(config_file) as f:
        return yaml.safe_load(f)


@click.group()
def cli():
    """Orchestrator CLI - Workflow orchestration system."""
    pass


@cli.group()
def dags():
    """Manage DAGs."""
    pass


@dags.command("list")
@click.option("--config", default="config.yaml", help="Path to config file")
def list_dags(config):
    """List all registered DAGs."""
    cfg = load_config(config)
    init_db(cfg['database']['url'])
    
    db = get_db()
    with db.get_session() as session:
        dag_list = session.query(DAGMetadata).all()
        
        if not dag_list:
            console.print("[yellow]No DAGs found[/yellow]")
            return
        
        # Create table
        table = Table(title="Registered DAGs")
        table.add_column("DAG ID", style="cyan")
        table.add_column("Schedule", style="green")
        table.add_column("Paused", style="yellow")
        table.add_column("Last Run", style="blue")
        table.add_column("Tags", style="magenta")
        
        for dag in dag_list:
            table.add_row(
                dag.dag_id,
                dag.schedule_interval or "None",
                "Yes" if dag.is_paused else "No",
                str(dag.last_execution_date) if dag.last_execution_date else "Never",
                ", ".join(dag.tags) if dag.tags else ""
            )
        
        console.print(table)


@dags.command("trigger")
@click.argument("dag_id")
@click.option("--config", default="config.yaml", help="Path to config file")
def trigger_dag(dag_id, config):
    """Manually trigger a DAG run."""
    cfg = load_config(config)
    init_db(cfg['database']['url'])
    
    # Initialize executor and scheduler
    executor = Executor(
        max_workers=cfg['executor']['max_workers'],
        queue_size=cfg['executor']['queue_size']
    )
    
    scheduler = Scheduler(
        dag_directory=cfg['scheduler']['dag_directory'],
        executor=executor,
        max_parallel_dags=cfg['scheduler']['max_parallel_dags']
    )
    
    console.print(f"[green]Triggering DAG: {dag_id}[/green]")
    
    try:
        run_id = scheduler.trigger_dag_manually(dag_id)
        console.print(f"[green]✓ DAG triggered successfully: {run_id}[/green]")
    except Exception as e:
        console.print(f"[red]✗ Error triggering DAG: {e}[/red]")
        sys.exit(1)


@dags.command("pause")
@click.argument("dag_id")
@click.option("--config", default="config.yaml", help="Path to config file")
def pause_dag(dag_id, config):
    """Pause a DAG (stop scheduling)."""
    cfg = load_config(config)
    init_db(cfg['database']['url'])
    
    db = get_db()
    with db.get_session() as session:
        dag = session.query(DAGMetadata).filter_by(dag_id=dag_id).first()
        
        if not dag:
            console.print(f"[red]DAG not found: {dag_id}[/red]")
            sys.exit(1)
        
        dag.is_paused = True
        console.print(f"[green]✓ DAG paused: {dag_id}[/green]")


@dags.command("unpause")
@click.argument("dag_id")
@click.option("--config", default="config.yaml", help="Path to config file")
def unpause_dag(dag_id, config):
    """Unpause a DAG (resume scheduling)."""
    cfg = load_config(config)
    init_db(cfg['database']['url'])
    
    db = get_db()
    with db.get_session() as session:
        dag = session.query(DAGMetadata).filter_by(dag_id=dag_id).first()
        
        if not dag:
            console.print(f"[red]DAG not found: {dag_id}[/red]")
            sys.exit(1)
        
        dag.is_paused = False
        console.print(f"[green]✓ DAG unpaused: {dag_id}[/green]")


@cli.group()
def scheduler():
    """Manage scheduler."""
    pass


@scheduler.command("start")
@click.option("--config", default="config.yaml", help="Path to config file")
def start_scheduler(config):
    """Start the scheduler daemon."""
    cfg = load_config(config)
    
    # Setup logging
    logging.basicConfig(
        level=getattr(logging, cfg['logging']['level']),
        format=cfg['logging']['format']
    )
    
    console.print("[green]Starting orchestrator scheduler...[/green]")
    
    # Initialize database
    init_db(cfg['database']['url'], cfg['database']['echo'])
    
    # Initialize executor
    executor = Executor(
        max_workers=cfg['executor']['max_workers'],
        queue_size=cfg['executor']['queue_size']
    )
    
    # Initialize scheduler
    sched = Scheduler(
        dag_directory=cfg['scheduler']['dag_directory'],
        executor=executor,
        max_parallel_dags=cfg['scheduler']['max_parallel_dags'],
        scan_interval_seconds=cfg['scheduler']['scan_interval_seconds'],
        catchup_by_default=cfg['scheduler']['catchup_by_default']
    )
    
    # Start scheduler
    sched.start()
    
    console.print("[green]✓ Scheduler started successfully[/green]")
    console.print(f"DAG directory: {cfg['scheduler']['dag_directory']}")
    console.print(f"Max parallel DAGs: {cfg['scheduler']['max_parallel_dags']}")
    console.print("\nPress Ctrl+C to stop...")
    
    try:
        import time
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        console.print("\n[yellow]Stopping scheduler...[/yellow]")
        sched.stop()
        console.print("[green]✓ Scheduler stopped[/green]")


@cli.group()
def webserver():
    """Manage web server."""
    pass


@webserver.command("start")
@click.option("--config", default="config.yaml", help="Path to config file")
@click.option("--host", help="Host to bind to")
@click.option("--port", type=int, help="Port to bind to")
def start_webserver(config, host, port):
    """Start the web UI server."""
    cfg = load_config(config)
    
    # Setup logging
    logging.basicConfig(
        level=getattr(logging, cfg['logging']['level']),
        format=cfg['logging']['format']
    )
    
    console.print("[green]Starting orchestrator web server...[/green]")
    
    # Initialize database
    init_db(cfg['database']['url'], cfg['database']['echo'])
    
    # Initialize executor and scheduler
    executor = Executor(
        max_workers=cfg['executor']['max_workers'],
        queue_size=cfg['executor']['queue_size']
    )
    
    sched = Scheduler(
        dag_directory=cfg['scheduler']['dag_directory'],
        executor=executor,
        max_parallel_dags=cfg['scheduler']['max_parallel_dags'],
        scan_interval_seconds=cfg['scheduler']['scan_interval_seconds']
    )
    
    # Start scheduler in background
    sched.start()
    
    # Set scheduler for API
    set_scheduler(sched)
    
    # Start web server
    host = host or cfg['webserver']['host']
    port = port or cfg['webserver']['port']
    
    console.print(f"[green]✓ Web server starting on http://{host}:{port}[/green]")
    console.print("\nPress Ctrl+C to stop...")
    
    try:
        uvicorn.run(
            app,
            host=host,
            port=port,
            reload=cfg['webserver'].get('reload', False)
        )
    except KeyboardInterrupt:
        console.print("\n[yellow]Stopping web server...[/yellow]")
        sched.stop()
        console.print("[green]✓ Web server stopped[/green]")


@cli.command("test")
@click.argument("dag_file")
def test_dag(dag_file):
    """Test/validate a DAG file."""
    from orchestrator.core.dag import DAG
    
    console.print(f"[cyan]Testing DAG file: {dag_file}[/cyan]")
    
    # Clear registry
    DAG.clear_dags()
    
    # Load and execute DAG file
    import importlib.util
    spec = importlib.util.spec_from_file_location("test_dag", dag_file)
    module = importlib.util.module_from_spec(spec)
    
    try:
        spec.loader.exec_module(module)
    except Exception as e:
        console.print(f"[red]✗ Error loading DAG file: {e}[/red]")
        sys.exit(1)
    
    # Get DAGs
    dags = DAG.get_all_dags()
    
    if not dags:
        console.print("[yellow]⚠ No DAGs found in file[/yellow]")
        return
    
    # Validate each DAG
    for dag_id, dag in dags.items():
        console.print(f"\n[bold]DAG: {dag_id}[/bold]")
        console.print(f"  Tasks: {len(dag.tasks)}")
        console.print(f"  Schedule: {dag.schedule or 'None'}")
        
        try:
            dag.validate()
            console.print("[green]  ✓ Validation passed[/green]")
            
            # Show task order
            sorted_tasks = dag.topological_sort()
            console.print("\n  Task execution order:")
            for i, task in enumerate(sorted_tasks, 1):
                console.print(f"    {i}. {task.task_id}")
            
        except ValueError as e:
            console.print(f"[red]  ✗ Validation failed: {e}[/red]")
            sys.exit(1)


@cli.command("init")
@click.option("--config", default="config.yaml", help="Path to config file")
def init_database(config):
    """Initialize the database."""
    cfg = load_config(config)
    
    console.print("[cyan]Initializing database...[/cyan]")
    init_db(cfg['database']['url'], cfg['database']['echo'])
    console.print("[green]✓ Database initialized successfully[/green]")


if __name__ == "__main__":
    cli()
