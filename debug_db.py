import sqlite3
import json

def check_status():
    conn = sqlite3.connect('orchestrator.db')
    c = conn.cursor()
    
    print("--- RECENT DAG RUNS ---")
    runs = c.execute("SELECT id, dag_id, state, run_id, start_date FROM dag_runs ORDER BY id DESC LIMIT 5").fetchall()
    for run in runs:
        print(f"ID: {run[0]} | DAG: {run[1]} | State: {run[2]} | RunID: {run[3]} | Started: {run[4]}")
        
    print("\n--- RECENT TASK INSTANCES ---")
    tasks = c.execute("SELECT id, dag_id, task_id, state, try_number, start_date, end_date FROM task_instances ORDER BY id DESC LIMIT 10").fetchall()
    for task in tasks:
        print(f"ID: {task[0]} | DAG: {task[1]} | Task: {task[2]} | State: {task[3]} | Try: {task[4]} | Started: {task[5]}")

    print("\n--- XCOM VALUES (Last 5) ---")
    xcoms = c.execute("SELECT dag_id, task_id, key, value FROM xcom ORDER BY id DESC LIMIT 5").fetchall()
    for xcom in xcoms:
        val = xcom[3]
        if len(val) > 100: val = val[:100] + "..."
        print(f"DAG: {xcom[0]} | Task: {xcom[1]} | Key: {xcom[2]} | Value: {val}")

    conn.close()

if __name__ == "__main__":
    check_status()
