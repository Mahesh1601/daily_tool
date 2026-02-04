import sqlite3
import os

db_path = r'C:\Daily_Mail_Automation\orchestrator.db'

def cleanup():
    if not os.path.exists(db_path):
        print(f"DB not found at {db_path}")
        return

    conn = sqlite3.connect(db_path)
    cursor = conn.cursor()

    print("Marking all 'running' DAG runs as 'failed' to clear slots...")
    cursor.execute("UPDATE dag_runs SET state = 'failed' WHERE state = 'running'")
    print(f"Updated {cursor.rowcount} DAG runs.")

    print("Marking all 'running' or 'queued' or 'pending' task instances as 'failed'...")
    cursor.execute("UPDATE task_instances SET state = 'failed' WHERE state IN ('running', 'queued', 'pending')")
    print(f"Updated {cursor.rowcount} task instances.")

    conn.commit()
    conn.close()
    print("Cleanup complete.")

if __name__ == '__main__':
    cleanup()
