"""Example DAG demonstrating Python and Bash operators."""

from orchestrator.core.dag import DAG
from orchestrator.core.operators import PythonOperator, BashOperator, HTTPOperator
from datetime import datetime
import random

# Create DAG
dag = DAG(
    dag_id='data_pipeline_example',
    description='Example data processing pipeline',
    schedule=None,  # Disabled automatic scheduling (was: '*/30 * * * *')
    start_date=datetime(2026, 1, 1),
    max_parallel_tasks=2,
    tags=['example', 'python', 'data']
)


# Python callable functions
def extract_data(**context):
    """Simulate data extraction."""
    print("Extracting data from source...")
    
    # Simulate extraction
    data = {
        'records': random.randint(100, 1000),
        'timestamp': datetime.now().isoformat()
    }
    
    print(f"Extracted {data['records']} records")
    return data


def transform_data(**context):
    """Simulate data transformation."""
    print("Transforming data...")
    
    # In real scenario, you'd pull data from previous task via XCom
    # data = context['context'].xcom_pull(task_id='extract')
    
    transformed_data = {
        'processed_records': random.randint(80, 900),
        'status': 'success'
    }
    
    print(f"Transformed {transformed_data['processed_records']} records")
    return transformed_data


def load_data(**context):
    """Simulate data loading."""
    print("Loading data to destination...")
    
    # Simulate loading
    print("Data loaded successfully")
    return {'status': 'loaded'}


# Task 1: Extract data
extract = PythonOperator(
    task_id='extract',
    python_callable=extract_data,
    dag=dag
)

# Task 2: Transform data
transform = PythonOperator(
    task_id='transform',
    python_callable=transform_data,
    dag=dag
)

# Task 3: Load data
load = PythonOperator(
    task_id='load',
    python_callable=load_data,
    dag=dag
)

# Task 4: Verify with API call
verify = HTTPOperator(
    task_id='verify_api',
    endpoint='https://jsonplaceholder.typicode.com/posts/1',
    method='GET',
    expected_status_code=200,
    dag=dag
)

# Task 5: Cleanup
cleanup = BashOperator(
    task_id='cleanup',
    bash_command='Write-Host "Cleanup completed"',
    dag=dag
)

# Define dependencies
extract >> transform >> load >> verify >> cleanup
