"""Task executor with parallel execution support."""

import logging
import threading
import queue
import time
from concurrent.futures import ThreadPoolExecutor, Future
from typing import Dict, Optional, Callable
from datetime import datetime
import socket
import os

from ..core.task import Task, TaskContext, TaskState
from ..persistence.database import get_db
from ..persistence.models import TaskInstance

logger = logging.getLogger(__name__)


class Executor:
    """
    Task executor with parallel execution capabilities.
    
    Uses ThreadPoolExecutor to run tasks concurrently with configurable worker pool.
    """
    
    def __init__(self, max_workers: int = 4, queue_size: int = 100):
        """
        Initialize executor.
        
        Args:
            max_workers: Maximum number of concurrent tasks
            queue_size: Maximum queue size for pending tasks
        """
        self.max_workers = max_workers
        self.queue_size = queue_size
        
        self._executor = ThreadPoolExecutor(max_workers=max_workers)
        self._task_queue: queue.PriorityQueue = queue.PriorityQueue(maxsize=queue_size)
        self._futures: Dict[str, Future] = {}
        self._running = False
        self._worker_thread: Optional[threading.Thread] = None
        
        logger.info(f"Executor initialized with {max_workers} workers")
    
    def start(self):
        """Start the executor worker thread."""
        if self._running:
            logger.warning("Executor already running")
            return
        
        self._running = True
        self._worker_thread = threading.Thread(target=self._process_queue, daemon=True)
        self._worker_thread.start()
        logger.info("Executor started")
    
    def stop(self, wait: bool = True):
        """Stop the executor and shutdown worker pool."""
        logger.info("Stopping executor...")
        self._running = False
        
        if wait and self._worker_thread:
            self._worker_thread.join(timeout=10)
        
        self._executor.shutdown(wait=wait)
        logger.info("Executor stopped")
    
    def submit_task(
        self,
        task: Task,
        context: TaskContext,
        priority: int = 0,
        on_success: Optional[Callable] = None,
        on_failure: Optional[Callable] = None
    ) -> str:
        """
        Submit a task for execution.
        
        Args:
            task: Task to execute
            context: Task execution context
            priority: Task priority (lower number = higher priority)
            on_success: Callback for successful execution
            on_failure: Callback for failed execution
            
        Returns:
            Task instance ID
        """
        task_key = f"{context.dag_run_id}_{task.task_id}"
        
        try:
            self._task_queue.put_nowait((
                priority,
                time.time(),  # Timestamp as tiebreaker
                task,
                context,
                on_success,
                on_failure
            ))
            logger.info(f"Task {task_key} queued with priority {priority}")
            return task_key
            
        except queue.Full:
            logger.error(f"Task queue full, cannot submit {task_key}")
            raise RuntimeError("Task queue is full")
    
    def _process_queue(self):
        """Process tasks from the queue (runs in worker thread)."""
        logger.info("Executor worker thread started")
        
        while self._running:
            try:
                # Get task from queue with timeout
                priority, timestamp, task, context, on_success, on_failure = \
                    self._task_queue.get(timeout=1.0)
                
                task_key = f"{context.dag_run_id}_{task.task_id}"
                
                # Submit to thread pool
                future = self._executor.submit(
                    self._execute_task,
                    task,
                    context,
                    on_success,
                    on_failure
                )
                self._futures[task_key] = future
                
            except queue.Empty:
                continue
            except Exception as e:
                logger.error(f"Error processing queue: {e}")
        
        logger.info("Executor worker thread stopped")
    
    def _execute_task(
        self,
        task: Task,
        context: TaskContext,
        on_success: Optional[Callable] = None,
        on_failure: Optional[Callable] = None
    ):
        """
        Execute a single task with retry logic.
        
        Args:
            task: Task to execute
            context: Task execution context
            on_success: Success callback
            on_failure: Failure callback
        """
        task_key = f"{context.dag_run_id}_{task.task_id}"
        logger.info(f"Executing task: {task_key}")
        
        db = get_db()
        
        for attempt in range(1, task.retries + 2):  # +1 for initial attempt, +1 for range
            try:
                # Update task instance state to RUNNING
                with db.get_session() as session:
                    # Lookup DAG run by run_id string to get its integer ID
                    from ..persistence.models import DAGRun
                    dag_run = session.query(DAGRun).filter_by(run_id=context.dag_run_id).first()
                    if not dag_run:
                        logger.error(f"DAG run {context.dag_run_id} not found, cannot update task state")
                        continue
                    
                    task_instance = session.query(TaskInstance).filter_by(
                        dag_id=context.dag_id,
                        task_id=task.task_id,
                        dag_run_id=dag_run.id  # Use integer ID from DAG run
                    ).first()
                    
                    if task_instance:
                        task_instance.state = TaskState.RUNNING
                        task_instance.try_number = attempt
                        task_instance.start_date = datetime.utcnow()
                        task_instance.hostname = socket.gethostname()
                        task_instance.pid = os.getpid()
                
                # Execute task
                start_time = datetime.utcnow()
                result = task.execute(context)
                end_time = datetime.utcnow()
                duration = int((end_time - start_time).total_seconds())
                
                # Update task instance state to SUCCESS
                with db.get_session() as session:
                    # Lookup DAG run by run_id string to get its integer ID
                    from ..persistence.models import DAGRun
                    dag_run = session.query(DAGRun).filter_by(run_id=context.dag_run_id).first()
                    if not dag_run:
                        logger.error(f"DAG run {context.dag_run_id} not found, cannot update task state")
                        return result
                    
                    task_instance = session.query(TaskInstance).filter_by(
                        dag_id=context.dag_id,
                        task_id=task.task_id,
                        dag_run_id=dag_run.id  # Use integer ID from DAG run
                    ).first()
                    
                    if task_instance:
                        task_instance.state = TaskState.SUCCESS
                        task_instance.end_date = end_time
                        task_instance.duration_seconds = duration
                        logger.info(f"Task {task_key} state updated to SUCCESS")
                
                logger.info(f"Task {task_key} completed successfully in {duration}s")
                
                if on_success:
                    on_success(task, context, result)
                
                return result
                
            except Exception as e:
                logger.error(f"Task {task_key} failed (attempt {attempt}/{task.retries + 1}): {e}")
                
                # Check if we should retry
                if attempt <= task.retries:
                    retry_delay = task.get_retry_delay(attempt)
                    logger.info(f"Retrying task {task_key} in {retry_delay}s")
                    
                    # Update state to RETRY
                    with db.get_session() as session:
                        from ..persistence.models import DAGRun
                        dag_run = session.query(DAGRun).filter_by(run_id=context.dag_run_id).first()
                        if dag_run:
                            task_instance = session.query(TaskInstance).filter_by(
                                dag_id=context.dag_id,
                                task_id=task.task_id,
                                dag_run_id=dag_run.id
                            ).first()
                            
                            if task_instance:
                                task_instance.state = TaskState.RETRY
                    
                    time.sleep(retry_delay)
                else:
                    # No more retries, mark as FAILED
                    with db.get_session() as session:
                        from ..persistence.models import DAGRun
                        dag_run = session.query(DAGRun).filter_by(run_id=context.dag_run_id).first()
                        if dag_run:
                            task_instance = session.query(TaskInstance).filter_by(
                                dag_id=context.dag_id,
                                task_id=task.task_id,
                                dag_run_id=dag_run.id
                            ).first()
                            
                            if task_instance:
                                task_instance.state = TaskState.FAILED
                                task_instance.end_date = datetime.utcnow()
                    
                    logger.error(f"Task {task_key} failed after {task.retries + 1} attempts")
                    
                    if on_failure:
                        on_failure(task, context, e)
                    
                    raise
    
    def get_queue_size(self) -> int:
        """Get current queue size."""
        return self._task_queue.qsize()
    
    def is_running(self) -> bool:
        """Check if executor is running."""
        return self._running
