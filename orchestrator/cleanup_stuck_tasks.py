import sqlite3
from datetime import datetime

conn = sqlite3.connect('orchestrator.db')
c = conn.cursor()

print("Checking for stuck tasks...")
# Mark stuck running tasks as failed
c.execute("UPDATE task_instances SET state = 'failed', end_date = ? WHERE state = 'running'", (datetime.utcnow(),))
stuck_tasks = c.rowcount

# Mark stuck running DAG runs as failed
c.execute("UPDATE dag_runs SET state = 'failed', end_date = ? WHERE state = 'running'", (datetime.utcnow(),))
stuck_runs = c.rowcount

conn.commit()
conn.close()

print(f"Cleaned up {stuck_tasks} stuck task instances and {stuck_runs} stuck DAG runs.")
