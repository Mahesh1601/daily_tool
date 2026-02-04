from orchestrator.persistence.database import get_db, init_db
from orchestrator.persistence.models import XCom, DAGRun

init_db('sqlite:///orchestrator.db')
db = get_db()
with db.get_session() as session:
    runs = session.query(DAGRun).all()
    print(f"Total DAG Runs: {len(runs)}")
    
    xcoms = session.query(XCom).all()
    print(f"Total XComs: {len(xcoms)}")
    
    for x in xcoms:
        print(f"ID: {x.id}, DAG: {x.dag_id}, Task: {x.task_id}, Key: {x.key}, RunID FK: {x.dag_run_id}")
        import json
        try:
            val = json.loads(x.value)
            print(f"Value: {json.dumps(val, indent=2)}")
        except:
            print(f"Value (raw): {x.value}")
        print("-" * 50)
