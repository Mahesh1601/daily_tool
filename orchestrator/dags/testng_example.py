"""Example DAG demonstrating TestNG test execution."""

from orchestrator.core.dag import DAG
from orchestrator.core.operators import TestNGOperator, EmailOperator, BashOperator
from datetime import datetime

# Create DAG
dag = DAG(
    dag_id='testng_regression_suite',
    description='Daily regression testing with TestNG',
    schedule=None,  # Disabled automatic scheduling (was: '0 2 * * *')
    start_date=datetime(2026, 1, 1),
    max_parallel_tasks=3,
    default_task_retries=2,
    default_task_retry_delay=60,
    tags=['testing', 'testng', 'regression']
)

# Task 1: Clean old test reports
clean_reports = BashOperator(
    task_id='clean_reports',
    bash_command='Remove-Item -Path "./test-output/*" -Recurse -Force -ErrorAction SilentlyContinue',
    dag=dag
)

# Task 2: Run smoke tests
smoke_tests = TestNGOperator(
    task_id='smoke_tests',
    testng_xml='tests/smoke-suite.xml',
    maven_project_dir='C:\\path\\to\\your\\maven\\project',  # Update this path
    groups=['smoke'],
    parallel='methods',
    thread_count=5,
    timeout_seconds=1800,  # 30 minutes
    retries=1,
    dag=dag
)

# Task 3: Run regression tests (only if smoke tests pass)
regression_tests = TestNGOperator(
    task_id='regression_tests',
    testng_xml='tests/regression-suite.xml',
    maven_project_dir='C:\\path\\to\\your\\maven\\project',  # Update this path
    parallel='classes',
    thread_count=3,
    timeout_seconds=3600,  # 1 hour
    dag=dag
)

# Task 4: Run integration tests
integration_tests = TestNGOperator(
    task_id='integration_tests',
    testng_xml='tests/integration-suite.xml',
    maven_project_dir='C:\\path\\to\\your\\maven\\project',  # Update this path
    groups=['integration'],
    timeout_seconds=2400,  # 40 minutes
    dag=dag
)

# Task 5: Send email notification
notify_team = EmailOperator(
    task_id='send_results',
    to=['team@example.com'],
    subject='TestNG Test Results - {{ dag_id }}',
    body='''
    TestNG test execution completed.
    
    DAG: {{ dag_id }}
    Execution Date: {{ execution_date }}
    
    Please check the dashboard for detailed results.
    ''',
    smtp_host='smtp.gmail.com',
    smtp_port=587,
    smtp_user='your-email@gmail.com',  # Update this
    smtp_password='your-app-password',  # Update this
    dag=dag
)

# Define task dependencies
# Define task dependencies
clean_reports >> smoke_tests
smoke_tests >> regression_tests
smoke_tests >> integration_tests
regression_tests >> notify_team
integration_tests >> notify_team

"""
Task execution flow:
1. Clean test reports
2. Run smoke tests
3. Run regression and integration tests in parallel (only if smoke tests pass)
4. Send email notification with results

To use this DAG:
1. Update the maven_project_dir paths to your actual TestNG Maven project
2. Ensure your TestNG XML suite files exist at the specified locations
3. Configure email settings
4. Place this file in the DAGs directory
"""
