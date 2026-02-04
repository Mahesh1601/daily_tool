import sqlite3
from datetime import datetime

conn = sqlite3.connect('orchestrator.db')
c = conn.cursor()

print("=" * 70)
print("RECENT DAG RUNS")
print("=" * 70)
for row in c.execute('SELECT id, dag_id, state, start_date, end_date FROM dag_runs ORDER BY id DESC LIMIT 5'):
    print(f"ID: {row[0]}, DAG: {row[1]}, State: {row[2]}")
    print(f"  Start: {row[3]}, End: {row[4]}")
    print()

print("=" * 70)
print("RECENT TASK INSTANCES")
print("=" * 70)
for row in c.execute('SELECT id, task_id, state, start_date, end_date, try_number FROM task_instances ORDER BY id DESC LIMIT 5'):
    print(f"ID: {row[0]}, Task: {row[1]}, State: {row[2]}, Try: {row[5]}")
    print(f"  Start: {row[3]}, End: {row[4]}")
    print()

# Check for running tasks
print("=" * 70)
print("CURRENTLY RUNNING TASKS")
print("=" * 70)
running = c.execute("SELECT id, task_id, start_date FROM task_instances WHERE state = 'running'").fetchall()
if running:
    for row in running:
        print(f"Task ID: {row[0]}, Task: {row[1]}, Started: {row[2]}")
else:
    print("No tasks currently running")

conn.close()
