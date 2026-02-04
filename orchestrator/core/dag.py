"""DAG (Directed Acyclic Graph) definition and management."""

from datetime import datetime, timedelta
from typing import Optional, List, Dict, Set
import logging
from collections import deque

from .task import Task

logger = logging.getLogger(__name__)


class DAG:
    """
    Directed Acyclic Graph representing a workflow.
    
    A DAG contains tasks and their dependencies, along with scheduling information.
    """
    
    # Class-level registry of all DAGs
    _dags: Dict[str, 'DAG'] = {}
    
    def __init__(
        self,
        dag_id: str,
        description: str = "",
        schedule: Optional[str] = None,
        start_date: Optional[datetime] = None,
        end_date: Optional[datetime] = None,
        catchup: bool = False,
        max_parallel_tasks: int = 4,
        default_task_retries: int = 0,
        default_task_retry_delay: int = 60,
        tags: Optional[List[str]] = None,
        params: Optional[Dict] = None,
    ):
        self.dag_id = dag_id
        self.description = description
        self.schedule = schedule  # Cron expression
        self.start_date = start_date or datetime.now()
        self.end_date = end_date
        self.catchup = catchup
        self.max_parallel_tasks = max_parallel_tasks
        self.default_task_retries = default_task_retries
        self.default_task_retry_delay = default_task_retry_delay
        self.tags = tags or []
        self.params = params or {}
        
        self.tasks: Dict[str, Task] = {}
        self.task_dict: Dict[str, Task] = {}
        
        # Register this DAG
        DAG._dags[dag_id] = self
        
    def add_task(self, task: Task) -> None:
        """Add a task to the DAG."""
        if task.task_id in self.tasks:
            raise ValueError(f"Task {task.task_id} already exists in DAG {self.dag_id}")
        
        self.tasks[task.task_id] = task
        self.task_dict[task.task_id] = task
        task.dag = self
        
        # Apply default retry settings if not specified
        if task.retries == 0 and self.default_task_retries > 0:
            task.retries = self.default_task_retries
        if task.retry_delay_seconds == 60 and self.default_task_retry_delay != 60:
            task.retry_delay_seconds = self.default_task_retry_delay
    
    def get_task(self, task_id: str) -> Task:
        """Get a task by ID."""
        if task_id not in self.tasks:
            raise ValueError(f"Task {task_id} not found in DAG {self.dag_id}")
        return self.tasks[task_id]
    
    def validate(self) -> bool:
        """
        Validate the DAG structure.
        
        Checks:
        - No cycles (acyclic property)
        - All dependency references are valid
        - At least one task exists
        
        Returns:
            True if valid, raises ValueError otherwise
        """
        if not self.tasks:
            raise ValueError(f"DAG {self.dag_id} has no tasks")
        
        # Check for cycles using DFS
        if self._has_cycle():
            raise ValueError(f"DAG {self.dag_id} contains cycles")
        
        # Validate all dependencies exist
        for task in self.tasks.values():
            for upstream in task.upstream_tasks:
                if upstream.task_id not in self.tasks:
                    raise ValueError(
                        f"Task {task.task_id} depends on {upstream.task_id} "
                        f"which is not in DAG {self.dag_id}"
                    )
        
        logger.info(f"DAG {self.dag_id} validated successfully")
        return True
    
    def _has_cycle(self) -> bool:
        """Detect cycles using DFS."""
        visited: Set[str] = set()
        rec_stack: Set[str] = set()
        
        def visit(task_id: str) -> bool:
            visited.add(task_id)
            rec_stack.add(task_id)
            
            task = self.tasks[task_id]
            for downstream in task.downstream_tasks:
                if downstream.task_id not in visited:
                    if visit(downstream.task_id):
                        return True
                elif downstream.task_id in rec_stack:
                    return True
            
            rec_stack.remove(task_id)
            return False
        
        for task_id in self.tasks:
            if task_id not in visited:
                if visit(task_id):
                    return True
        
        return False
    
    def topological_sort(self) -> List[Task]:
        """
        Return tasks in topological order (dependencies first).
        
        Uses Kahn's algorithm for topological sorting.
        
        Returns:
            List of tasks in execution order
        """
        # Calculate in-degrees
        in_degree: Dict[str, int] = {tid: 0 for tid in self.tasks}
        for task in self.tasks.values():
            for downstream in task.downstream_tasks:
                in_degree[downstream.task_id] += 1
        
        # Queue of tasks with no dependencies
        queue = deque([tid for tid, degree in in_degree.items() if degree == 0])
        sorted_tasks: List[Task] = []
        
        while queue:
            task_id = queue.popleft()
            task = self.tasks[task_id]
            sorted_tasks.append(task)
            
            # Reduce in-degree for downstream tasks
            for downstream in task.downstream_tasks:
                in_degree[downstream.task_id] -= 1
                if in_degree[downstream.task_id] == 0:
                    queue.append(downstream.task_id)
        
        if len(sorted_tasks) != len(self.tasks):
            # Should never happen if validate() passed
            raise ValueError(f"Topological sort failed for DAG {self.dag_id}")
        
        return sorted_tasks
    
    def get_roots(self) -> List[Task]:
        """Get root tasks (tasks with no upstream dependencies)."""
        return [task for task in self.tasks.values() if not task.upstream_tasks]
    
    def get_leaves(self) -> List[Task]:
        """Get leaf tasks (tasks with no downstream dependencies)."""
        return [task for task in self.tasks.values() if not task.downstream_tasks]
    
    @classmethod
    def get_dag(cls, dag_id: str) -> Optional['DAG']:
        """Get a DAG by ID from the registry."""
        return cls._dags.get(dag_id)
    
    @classmethod
    def get_all_dags(cls) -> Dict[str, 'DAG']:
        """Get all registered DAGs."""
        return cls._dags.copy()
    
    @classmethod
    def clear_dags(cls) -> None:
        """Clear the DAG registry (useful for testing)."""
        cls._dags.clear()
    
    def __repr__(self) -> str:
        return f"<DAG: {self.dag_id} ({len(self.tasks)} tasks)>"
