"""Task state management and execution context."""

from enum import Enum
from datetime import datetime
from typing import Any, Dict, Optional
import logging

logger = logging.getLogger(__name__)


class TaskState(str, Enum):
    """Possible states for a task instance."""
    PENDING = "pending"
    QUEUED = "queued"
    RUNNING = "running"
    SUCCESS = "success"
    FAILED = "failed"
    RETRY = "retry"
    SKIPPED = "skipped"
    UPSTREAM_FAILED = "upstream_failed"


class TaskContext:
    """Context object passed to task execution."""
    
    def __init__(
        self,
        task_id: str,
        dag_id: str,
        dag_run_id: str,
        execution_date: datetime,
        **kwargs
    ):
        self.task_id = task_id
        self.dag_id = dag_id
        self.dag_run_id = dag_run_id
        self.execution_date = execution_date
        self.params = kwargs
        
    def get_param(self, key: str, default: Any = None) -> Any:
        """Get a parameter from the context."""
        return self.params.get(key, default)
    
    def xcom_pull(self, task_id: str, key: str = "return_value") -> Any:
        """Pull value from XCom via database."""
        from ..persistence.database import get_db
        from ..persistence.models import XCom, DAGRun
        
        db = get_db()
        with db.get_session() as session:
            # We need to map self.dag_run_id (string) to the DB integer ID
            # Or assume run_id is passed as string in context and query by string
            
            dag_run = session.query(DAGRun).filter_by(run_id=self.dag_run_id).first()
            if not dag_run:
                logger.error(f"Cannot pull XCom: DAG run {self.dag_run_id} not found")
                return None
                
            xcom = session.query(XCom).filter_by(
                dag_id=self.dag_id,
                task_id=task_id,
                dag_run_id=dag_run.id,
                key=key
            ).first()
            
            if xcom:
                return xcom.value
            return None
    
    def xcom_push(self, key: str, value: Any) -> None:
        """Push value to XCom via database."""
        from ..persistence.database import get_db
        from ..persistence.models import XCom, DAGRun
        
        db = get_db()
        with db.get_session() as session:
            dag_run = session.query(DAGRun).filter_by(run_id=self.dag_run_id).first()
            if not dag_run:
                print(f"ERROR: Cannot push XCom: DAG run {self.dag_run_id} not found")
                return
            
            print(f"DEBUG: Pushing XCom: dag_id={self.dag_id}, task_id={self.task_id}, run_id={dag_run.id}, key={key}")

            # Check if exists to update or create
            xcom = session.query(XCom).filter_by(
                dag_id=self.dag_id,
                task_id=self.task_id,
                dag_run_id=dag_run.id,
                key=key
            ).first()
            
            if xcom:
                xcom.value = value
                xcom.timestamp = datetime.utcnow()
            else:
                xcom = XCom(
                    dag_id=self.dag_id,
                    task_id=self.task_id,
                    dag_run_id=dag_run.id,
                    key=key,
                    value=value
                )
                session.add(xcom)
            
            # CRITICAL: Commit to save XCom to database
            session.commit()
            print(f"DEBUG: XCom committed successfully for task {self.task_id}, key={key}")



class Task:
    """
    Base task class representing a unit of work in a DAG.
    """
    
    def __init__(
        self,
        task_id: str,
        retries: int = 0,
        retry_delay_seconds: int = 60,
        retry_exponential_backoff: bool = True,
        max_retry_delay_seconds: int = 600,
        timeout_seconds: Optional[int] = None,
        depends_on: Optional[list] = None,
        **kwargs
    ):
        self.task_id = task_id
        self.retries = retries
        self.retry_delay_seconds = retry_delay_seconds
        self.retry_exponential_backoff = retry_exponential_backoff
        self.max_retry_delay_seconds = max_retry_delay_seconds
        self.timeout_seconds = timeout_seconds
        self.depends_on = depends_on or []
        self.kwargs = kwargs
        
        # Runtime attributes
        self.upstream_tasks: list[Task] = []
        self.downstream_tasks: list[Task] = []
        self.dag: Optional['DAG'] = None
        
    def set_upstream(self, task: 'Task') -> None:
        """Set an upstream dependency."""
        if task not in self.upstream_tasks:
            self.upstream_tasks.append(task)
        if self not in task.downstream_tasks:
            task.downstream_tasks.append(self)
    
    def set_downstream(self, task: 'Task') -> None:
        """Set a downstream dependency."""
        task.set_upstream(self)
    
    def __rshift__(self, other: 'Task') -> 'Task':
        """Implement >> operator for dependencies."""
        self.set_downstream(other)
        return other
    
    def __lshift__(self, other: 'Task') -> 'Task':
        """Implement << operator for dependencies."""
        self.set_upstream(other)
        return other
    
    def get_retry_delay(self, attempt: int) -> int:
        """Calculate retry delay based on attempt number."""
        if not self.retry_exponential_backoff:
            return self.retry_delay_seconds
        
        # Exponential backoff: delay * 2^(attempt-1)
        delay = self.retry_delay_seconds * (2 ** (attempt - 1))
        return min(delay, self.max_retry_delay_seconds)
    
    def execute(self, context: TaskContext) -> Any:
        """
        Execute the task logic. Override in subclasses.
        
        Args:
            context: Task execution context
            
        Returns:
            Task execution result
        """
        raise NotImplementedError("Subclasses must implement execute()")
    
    def __repr__(self) -> str:
        return f"<Task: {self.task_id}>"
