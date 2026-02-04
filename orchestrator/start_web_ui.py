"""
Orchestrator Web UI Launcher
Starts the scheduler and web interface for managing your workflows.
"""

import sys
from pathlib import Path

# Add project root to Python path
sys.path.insert(0, str(Path(__file__).parent.parent))

from orchestrator.persistence.database import init_db
from orchestrator.api.main import app
from orchestrator.api.dependencies import set_scheduler
from orchestrator.scheduler.scheduler import Scheduler
from orchestrator.executor.executor import Executor
import uvicorn
import logging
import io

# Force UTF-8 for stdout/stderr to avoid encoding errors on Windows
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')
sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding='utf-8')

# Setup logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    handlers=[
        logging.StreamHandler(sys.stdout)
    ]
)

logger = logging.getLogger(__name__)

def main():
    """Start the orchestrator web UI."""
    
    print("=" * 70)
    print("🚀 Starting Orchestrator Web UI")
    print("=" * 70)
    
    # Initialize database
    print("\n📊 Initializing database...")
    init_db('sqlite:///orchestrator.db')
    print("✓ Database initialized")
    
    # Create executor
    print("\n⚙️ Starting executor (4 workers)...")
    executor = Executor(max_workers=4, queue_size=100)
    executor.start()
    print("✓ Executor started")
    
    # Create and start scheduler
    print("\n📅 Starting scheduler...")
    scheduler = Scheduler(
        dag_directory=str(Path(__file__).parent / "dags"),
        executor=executor,
        max_parallel_dags=5,
        scan_interval_seconds=30
    )
    scheduler.start()
    print("✓ Scheduler started")
    
    # Set scheduler for API
    set_scheduler(scheduler)
    
    # Start web server
    print("\n🌐 Starting web server...")
    print("=" * 70)
    print("✓ Web UI available at: http://localhost:8080")
    print("✓ API docs available at: http://localhost:8080/docs")
    print("=" * 70)
    print("\nPress Ctrl+C to stop\n")
    
    try:
        uvicorn.run(
            app,
            host="0.0.0.0",
            port=8080,
            log_level="info"
        )
    except KeyboardInterrupt:
        print("\n\n⏹️ Stopping orchestrator...")
        scheduler.stop()
        executor.stop()
        print("✓ Orchestrator stopped")

if __name__ == "__main__":
    main()
