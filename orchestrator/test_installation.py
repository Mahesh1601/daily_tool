"""Quick test script to verify orchestrator functionality."""

import sys
from pathlib import Path

# Add parent directory to Python path
sys.path.insert(0, str(Path(__file__).parent))

from orchestrator.core.dag import DAG
from orchestrator.core.operators import PythonOperator, BashOperator

print("✓ Imports successful!")

# Test DAG creation
dag = DAG(
    dag_id='test_dag',
    description='Test DAG for verification',
    schedule='0 * * * *'
)

print(f"✓ Created DAG: {dag.dag_id}")

# Test task creation
def test_function(**context):
    print("Hello from test function!")
    return "Success"

task1 = PythonOperator(
    task_id='test_python',
    python_callable=test_function,
    dag=dag
)

task2 = BashOperator(
    task_id='test_bash',
    bash_command='Write-Host "Hello from PowerShell!"',
    dag=dag
)

# Set dependency
task1 >> task2

print(f"✓ Created tasks: {list(dag.tasks.keys())}")

# Validate DAG
try:
    dag.validate()
    print("✓ DAG validation passed!")
except Exception as e:
    print(f"✗ DAG validation failed: {e}")
    sys.exit(1)

# Get execution order
sorted_tasks = dag.topological_sort()
print(f"✓ Task execution order: {[t.task_id for t in sorted_tasks]}")

print("\n🎉 All tests passed! Orchestrator is working correctly.")
