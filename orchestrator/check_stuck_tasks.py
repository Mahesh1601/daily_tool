from orchestrator.persistence.database import get_db, init_db
from orchestrator.persistence.models import TaskInstance, DAGRun

init_db('sqlite:///orchestrator.db')
db = get_db()
with db.get_session() as session:
    # Check the stuck runs
    stuck_run_ids = ['manual_multi_20260202_171629']
    
    for run_id in stuck_run_ids:
        print(f"\n--- Checking Run: {run_id} ---")
        dag_run = session.query(DAGRun).filter(DAGRun.run_id == run_id).first()
        if not dag_run:
            print(f"Run {run_id} NOT FOUND")
            continue
            
        print(f"Run State: {dag_run.state}")
        
        tasks = session.query(TaskInstance).filter(TaskInstance.dag_run_id == dag_run.id).all()
        for t in tasks:
            print(f"Task: {t.task_id} | Host: {t.hostname} | State: {t.state} | ID: {t.id}")
