"""DAG scheduler with cron-based triggering."""

import logging
import os
import importlib.util
import hashlib
from datetime import datetime, timedelta
from typing import Dict, List, Optional, Set
from pathlib import Path
from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger
from apscheduler.jobstores.memory import MemoryJobStore
from sqlalchemy.orm import Session

from ..core.dag import DAG
from ..core.task import TaskContext, TaskState
from ..persistence.database import get_db
from ..persistence.models import DAGRun, TaskInstance, DAGMetadata
from ..executor.executor import Executor

logger = logging.getLogger(__name__)


class Scheduler:
    """
    DAG scheduler with cron-based triggering.
    
    Responsibilities:
    - Scan DAG directory for DAG definitions
    - Schedule DAGs based on cron expressions
    - Trigger DAG runs
    - Manage DAG run state
    """
    
    def __init__(
        self,
        dag_directory: str,
        executor: Executor,
        max_parallel_dags: int = 5,
        scan_interval_seconds: int = 30,
        catchup_by_default: bool = False
    ):
        """
        Initialize scheduler.
        
        Args:
            dag_directory: Directory containing DAG definition files
            executor: Task executor instance
            max_parallel_dags: Maximum concurrent DAG runs
            scan_interval_seconds: How often to scan for DAG file changes
            catchup_by_default: Whether to run historical DAG instances on startup
        """
        self.dag_directory = Path(dag_directory)
        self.executor = executor
        self.max_parallel_dags = max_parallel_dags
        self.scan_interval_seconds = scan_interval_seconds
        self.catchup_by_default = catchup_by_default
        
        # APScheduler setup
        self._scheduler = BackgroundScheduler(
            jobstores={'default': MemoryJobStore()},
            timezone='UTC'
        )
        
        self._loaded_dags: Dict[str, DAG] = {}
        self._running_dag_runs: Set[str] = set()
        
        logger.info(f"Scheduler initialized with DAG directory: {dag_directory}")
    
    def start(self):
        """Start the scheduler."""
        logger.info("Starting scheduler...")
        
        # Start executor
        if not self.executor.is_running():
            self.executor.start()
        
        # Initial DAG scan
        self._scan_dags()
        
        # Schedule periodic DAG scanning
        self._scheduler.add_job(
            self._scan_dags,
            'interval',
            seconds=self.scan_interval_seconds,
            id='dag_scanner',
            replace_existing=True
        )
        
        # Start APScheduler
        self._scheduler.start()
        
        logger.info("Scheduler started")
    
    def stop(self):
        """Stop the scheduler."""
        logger.info("Stopping scheduler...")
        
        self._scheduler.shutdown(wait=True)
        self.executor.stop(wait=True)
        
        logger.info("Scheduler stopped")
    
    def _scan_dags(self):
        """Scan DAG directory for DAG definition files."""
        logger.debug(f"Scanning DAG directory: {self.dag_directory}")
        
        if not self.dag_directory.exists():
            logger.warning(f"DAG directory does not exist: {self.dag_directory}")
            return
        
        # Find all Python files
        dag_files = list(self.dag_directory.glob("*.py"))
        
        for dag_file in dag_files:
            try:
                # Calculate file hash to detect changes
                file_hash = self._calculate_file_hash(dag_file)
                
                # Load or reload DAG
                self._load_dag_file(dag_file, file_hash)
                
            except Exception as e:
                logger.error(f"Error loading DAG file {dag_file}: {e}")
    
    def _calculate_file_hash(self, filepath: Path) -> str:
        """Calculate SHA-256 hash of file."""
        sha256 = hashlib.sha256()
        with open(filepath, 'rb') as f:
            for chunk in iter(lambda: f.read(4096), b''):
                sha256.update(chunk)
        return sha256.hexdigest()
    
    def _load_dag_file(self, filepath: Path, file_hash: str):
        """
        Load a DAG definition file.
        
        Args:
            filepath: Path to DAG file
            file_hash: Hash of file contents
        """
        logger.debug(f"Loading DAG file: {filepath}")
        
        # Clear existing DAG registry
        DAG.clear_dags()
        
        # Load module
        spec = importlib.util.spec_from_file_location(filepath.stem, filepath)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        
        # Get DAGs from registry
        dags = DAG.get_all_dags()
        
        db = get_db()
        
        for dag_id, dag in dags.items():
            # Validate DAG
            try:
                dag.validate()
            except ValueError as e:
                logger.error(f"DAG {dag_id} validation failed: {e}")
                continue
            
            # Update loaded DAGs
            self._loaded_dags[dag_id] = dag
            
            # Update DAG metadata in database
            with db.get_session() as session:
                metadata = session.query(DAGMetadata).filter_by(dag_id=dag_id).first()
                
                if not metadata:
                    metadata = DAGMetadata(
                        dag_id=dag_id,
                        description=dag.description,
                        schedule_interval=dag.schedule,
                        fileloc=str(filepath),
                        file_hash=file_hash,
                        tags=dag.tags
                    )
                    session.add(metadata)
                else:
                    # Check if file changed
                    if metadata.file_hash != file_hash:
                        logger.info(f"DAG {dag_id} file changed, updating metadata")
                        metadata.description = dag.description
                        metadata.schedule_interval = dag.schedule
                        metadata.fileloc = str(filepath)
                        metadata.file_hash = file_hash
                        metadata.tags = dag.tags
                        
                        # Reschedule DAG
                        self._schedule_dag(dag)
            
                # Schedule DAG if it has a schedule
                if dag.schedule and not metadata.is_paused:
                    self._schedule_dag(dag)
            
            logger.info(f"DAG {dag_id} loaded successfully ({len(dag.tasks)} tasks)")
    
    def _schedule_dag(self, dag: DAG):
        """
        Schedule a DAG with APScheduler.
        
        Args:
            dag: DAG to schedule
        """
        if not dag.schedule:
            return
        
        try:
            # Parse cron expression
            cron_trigger = CronTrigger.from_crontab(dag.schedule)
            
            # Remove existing job if it exists
            if self._scheduler.get_job(dag.dag_id):
                self._scheduler.remove_job(dag.dag_id)
            
            # Add new job
            self._scheduler.add_job(
                func=self._trigger_dag,
                trigger=cron_trigger,
                args=[dag.dag_id],
                id=dag.dag_id,
                replace_existing=True,
                name=f"DAG: {dag.dag_id}"
            )
            
            logger.info(f"Scheduled DAG {dag.dag_id} with cron: {dag.schedule}")
            
        except Exception as e:
            logger.error(f"Error scheduling DAG {dag.dag_id}: {e}")
    
    def _trigger_dag(self, dag_id: str, execution_date: Optional[datetime] = None):
        """
        Trigger a DAG run.
        
        Args:
            dag_id: ID of DAG to run
            execution_date: Logical execution date (defaults to now)
        """
        logger.info(f"Triggering DAG: {dag_id}")
        
        # Check if we've hit max parallel DAGs
        if len(self._running_dag_runs) >= self.max_parallel_dags:
            logger.warning(f"Max parallel DAGs reached ({self.max_parallel_dags}), skipping {dag_id}")
            return
        
        # Get DAG
        dag = self._loaded_dags.get(dag_id)
        if not dag:
            logger.error(f"DAG {dag_id} not found")
            return
        
        execution_date = execution_date or datetime.utcnow()
        
        # Create DAG run in database
        db = get_db()
        
        with db.get_session() as session:
            # Generate run ID
            run_id = f"{dag_id}_{execution_date.strftime('%Y%m%d_%H%M%S')}"
            
            # Check if run already exists
            existing_run = session.query(DAGRun).filter_by(run_id=run_id).first()
            if existing_run:
                logger.warning(f"DAG run {run_id} already exists")
                return
            
            # Create DAG run
            dag_run = DAGRun(
                dag_id=dag_id,
                run_id=run_id,
                state=TaskState.RUNNING,
                execution_date=execution_date,
                start_date=datetime.utcnow()
            )
            session.add(dag_run)
            session.flush()  # Get ID
            
            # Create task instances
            for task in dag.tasks.values():
                task_instance = TaskInstance(
                    task_id=task.task_id,
                    dag_id=dag_id,
                    dag_run_id=dag_run.id,
                    state=TaskState.PENDING,
                    max_tries=task.retries + 1
                )
                session.add(task_instance)
        
        # Track running DAG run
        self._running_dag_runs.add(run_id)
        
        # Execute DAG
        self._execute_dag(dag, run_id, execution_date)
    
    def _execute_dag(self, dag: DAG, run_id: str, execution_date: datetime):
        """
        Execute a DAG run.
        
        Args:
            dag: DAG to execute
            run_id: DAG run ID
            execution_date: Execution date
        """
        logger.info(f"Executing DAG run: {run_id}")
        
        # Get topologically sorted tasks
        sorted_tasks = dag.topological_sort()
        
        # Track task completion
        completed_tasks: Set[str] = set()
        failed_tasks: Set[str] = set()
        
        def task_success_callback(task, context, result):
            """Called when task succeeds."""
            completed_tasks.add(task.task_id)
            logger.info(f"Task {task.task_id} completed")
            
            # Check if we can start downstream tasks
            for downstream in task.downstream_tasks:
                # Check if all upstream tasks completed
                if all(up.task_id in completed_tasks for up in downstream.upstream_tasks):
                    # Submit downstream task
                    submit_task_to_executor(downstream)
        
        def task_failure_callback(task, context, error):
            """Called when task fails."""
            failed_tasks.add(task.task_id)
            logger.error(f"Task {task.task_id} failed: {error}")
            
            # Mark downstream tasks as UPSTREAM_FAILED
            db = get_db()
            with db.get_session() as session:
                dag_run = session.query(DAGRun).filter_by(run_id=run_id).first()
                
                for downstream in task.downstream_tasks:
                    task_instance = session.query(TaskInstance).filter_by(
                        dag_id=dag.dag_id,
                        task_id=downstream.task_id,
                        dag_run_id=dag_run.id
                    ).first()
                    
                    if task_instance:
                        task_instance.state = TaskState.UPSTREAM_FAILED
        
        def submit_task_to_executor(task):
            """Submit task to executor."""
            context = TaskContext(
                task_id=task.task_id,
                dag_id=dag.dag_id,
                dag_run_id=run_id,
                execution_date=execution_date
            )
            
            self.executor.submit_task(
                task=task,
                context=context,
                on_success=task_success_callback,
                on_failure=task_failure_callback
            )
        
        # Submit root tasks (tasks with no upstream dependencies)
        root_tasks = dag.get_roots()
        for task in root_tasks:
            submit_task_to_executor(task)
    
    def trigger_dag_manually(self, dag_id: str) -> str:
        """
        Manually trigger a DAG run.
        
        Args:
            dag_id: ID of DAG to trigger
            
        Returns:
            Run ID of triggered DAG
        """
        self._trigger_dag(dag_id)
        return f"{dag_id}_{datetime.utcnow().strftime('%Y%m%d_%H%M%S')}"
    
    def pause_dag(self, dag_id: str):
        """Pause a DAG (stop scheduling)."""
        db = get_db()
        with db.get_session() as session:
            metadata = session.query(DAGMetadata).filter_by(dag_id=dag_id).first()
            if metadata:
                metadata.is_paused = True
                logger.info(f"DAG {dag_id} paused")
    
    def unpause_dag(self, dag_id: str):
        """Unpause a DAG (resume scheduling)."""
        db = get_db()
        with db.get_session() as session:
            metadata = session.query(DAGMetadata).filter_by(dag_id=dag_id).first()
            if metadata:
                metadata.is_paused = False
                
                # Reschedule DAG
                dag = self._loaded_dags.get(dag_id)
                if dag:
                    self._schedule_dag(dag)
                
                logger.info(f"DAG {dag_id} unpaused")
    
    def get_dag(self, dag_id: str) -> Optional[DAG]:
        """Get a loaded DAG by ID."""
        return self._loaded_dags.get(dag_id)
