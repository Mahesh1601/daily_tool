import sqlite3
conn = sqlite3.connect('orchestrator.db')
c = conn.cursor()
c.execute("UPDATE dag_runs SET state='failed' WHERE state='running'")
c.execute("UPDATE task_instances SET state='failed' WHERE state IN ('running', 'pending', 'queued')")
conn.commit()
print(f"Updated {c.rowcount} tasks and {conn.total_changes} total rows.")
conn.close()
