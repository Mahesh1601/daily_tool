"""
Cleanup script to fix stale DAG runs that are stuck in RUNNING state.

This script identifies DAG runs that have been running for too long or have
all their tasks completed but haven't updated their status.
"""

import sqlite3
from datetime import datetime, timedelta
import os
import sys

# Set UTF-8 encoding for Windows console
if sys.platform == 'win32':
    sys.stdout.reconfigure(encoding='utf-8')

# Database path
DB_PATH = os.path.join(os.path.dirname(__file__), 'orchestrator.db')

def cleanup_stale_runs():
    """Clean up stale DAG runs stuck in RUNNING state."""
    
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    
    print("=" * 70)
    print("STALE DAG RUN CLEANUP")
    print("=" * 70)
    
    # Find all DAG runs in RUNNING state
    cursor.execute("""
        SELECT id, dag_id, run_id, start_date, execution_date
        FROM dag_runs 
        WHERE state = 'running'
        ORDER BY start_date
    """)
    
    running_dags = cursor.fetchall()
    
    if not running_dags:
        print("\n✓ No stale DAG runs found. All clean!")
        conn.close()
        return
    
    print(f"\nFound {len(running_dags)} DAG run(s) in RUNNING state:\n")
    
    updated_count = 0
    
    for dag_id, dag_name, run_id, start_date, execution_date in running_dags:
        print(f"Analyzing DAG Run #{dag_id}: {run_id}")
        print(f"  DAG: {dag_name}")
        print(f"  Started: {start_date}")
        
        # Check task completion status - use dag_run_id foreign key
        cursor.execute("""
            SELECT state, COUNT(*) as count
            FROM task_instances
            WHERE dag_run_id = ?
            GROUP BY state
        """, (dag_id,))
        
        task_states = {row[0]: row[1] for row in cursor.fetchall()}
        print(f"  Task States: {task_states}")
        
        # Determine final state
        new_state = None
        
        if not task_states:
            # No tasks at all - mark as failed
            new_state = 'failed'
            reason = "No tasks found"
        elif 'failed' in task_states:
            # Any failed task = DAG failed
            new_state = 'failed'
            reason = f"{task_states['failed']} task(s) failed"
        elif 'running' in task_states:
            # Still has running tasks - check if it's been too long
            start_time = datetime.fromisoformat(start_date)
            elapsed = datetime.now() - start_time
            
            if elapsed > timedelta(hours=24):
                # Running for more than 24 hours = timeout
                new_state = 'failed'
                reason = f"Timeout after {elapsed.total_seconds():.0f}s"
            else:
                # Still legitimately running
                print(f"  → Still actively running ({elapsed.total_seconds():.0f}s)")
                continue
        elif task_states.get('success', 0) > 0 and len(task_states) == 1:
            # All tasks are successful
            new_state = 'success'
            reason = f"All {task_states['success']} task(s) completed"
        elif 'pending' in task_states or 'queued' in task_states:
            # Has pending/queued tasks but started long ago = stale
            start_time = datetime.fromisoformat(start_date)
            elapsed = datetime.now() - start_time
            
            if elapsed > timedelta(hours=1):
                new_state = 'failed'
                reason = f"Stale with pending tasks after {elapsed.total_seconds():.0f}s"
            else:
                print(f"  → Recently started, tasks still pending")
                continue
        else:
            # Mixed states or unknown - mark as failed for safety
            new_state = 'failed'
            reason = "Mixed/uncertain task states"
        
        if new_state:
            # Update DAG run
            end_date = datetime.now().isoformat()
            cursor.execute("""
                UPDATE dag_runs
                SET state = ?, end_date = ?
                WHERE id = ?
            """, (new_state, end_date, dag_id))
            
            print(f"  ✓ Updated to: {new_state.upper()} ({reason})")
            updated_count += 1
        
        print()
    
    conn.commit()
    conn.close()
    
    print("=" * 70)
    print(f"CLEANUP COMPLETE: Updated {updated_count} DAG run(s)")
    print("=" * 70)

if __name__ == '__main__':
    try:
        cleanup_stale_runs()
    except Exception as e:
        print(f"\n✗ Error during cleanup: {e}")
        import traceback
        traceback.print_exc()
