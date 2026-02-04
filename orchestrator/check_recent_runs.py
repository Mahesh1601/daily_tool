import sys
sys.path.insert(0, 'C:\\Daily_Mail_Automation')

from orchestrator.persistence.database import Database
from orchestrator.persistence.models import DAGRun, TaskInstance, XCom
import os

# Initialize database
db_path = os.path.join(os.path.dirname(__file__), 'orchestrator.db')
db = Database(f'sqlite:///{db_path}')

# Don't create tables, just connect
with db.get_session() as session:
    # Get recent adhoc_multi_server runs
    runs = session.query(DAGRun).filter(
        DAGRun.dag_id == 'adhoc_multi_server'
    ).order_by(DAGRun.id.desc()).limit(5).all()
    
    print("=" * 60)
    print("RECENT ADHOC_MULTI_SERVER RUNS:")
    print("=" * 60)
    for r in runs:
        print(f"ID: {r.id} | RunID: {r.run_id} | State: {r.state} | Started: {r.start_date}")
        
        # Get tasks for this run
        tasks = session.query(TaskInstance).filter(
            TaskInstance.dag_run_id == r.id
        ).all()
        
        print(f"  Tasks: {len(tasks)}")
        for t in tasks:
            print(f"    - {t.task_id}: {t.state} (Host: {t.hostname})")
            
            # Check XCom for this task
            xcoms = session.query(XCom).filter(
                XCom.dag_run_id == r.id,
                XCom.task_id == t.task_id
            ).all()
            
            if xcoms:
                for x in xcoms:
                    print(f"      XCom: {x.key} = {str(x.value)[:100]}...")
            else:
                print(f"      XCom: NONE!")
        print()
