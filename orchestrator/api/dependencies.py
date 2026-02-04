from typing import Optional, TYPE_CHECKING

if TYPE_CHECKING:
    from ..scheduler.scheduler import Scheduler

# Global scheduler instance
_scheduler: Optional['Scheduler'] = None

def set_scheduler(scheduler: 'Scheduler'):
    """Set the global scheduler instance."""
    global _scheduler
    _scheduler = scheduler

def get_scheduler() -> 'Scheduler':
    """Get the global scheduler instance."""
    if _scheduler is None:
        raise RuntimeError("Scheduler not initialized")
    return _scheduler
