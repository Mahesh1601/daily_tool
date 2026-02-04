"""
DAG to execute your Python script using BashOperator.

INSTRUCTIONS:
1. Update the 'script_path' variable below with your Python script location
2. Optionally update the schedule and other settings
3. Save this file
4. The scheduler will automatically detect and run it
"""

from orchestrator.core.dag import DAG
from orchestrator.core.operators import BashOperator, EmailOperator
from datetime import datetime

# ============================================================================
# CONFIGURATION - UPDATE THESE VALUES
# ============================================================================

# Your Python script path (REQUIRED - update this!)
script_path = r'C:\Daily_Mail_Automation\Python_AT_Script.py'

# Working directory (optional - where the script should run from)
working_directory = r'C:\Daily_Mail_Automation'

# Schedule (cron format, or None for manual trigger only)
# Examples:
#   None              -> Manual trigger only
#   '0 * * * *'       -> Every hour
#   '*/30 * * * *'    -> Every 30 minutes
#   '0 9 * * 1-5'     -> 9 AM on weekdays
#   '0 2 * * *'       -> Daily at 2 AM
schedule_interval = None  # Set to None for manual trigger

# Email notification
# NOTE: Your Python script already sends emails, so orchestrator email is disabled
send_email = False  # Disabled - your script handles email notifications
email_recipients = ['your-email@example.com']

# SMTP Configuration (Not needed - your script has this configured)
smtp_host = 'smtp.gmail.com'
smtp_port = 587
smtp_user = 'your-email@gmail.com'
smtp_password = 'your-app-password'

# ============================================================================
# DAG DEFINITION
# ============================================================================

dag = DAG(
    dag_id='execute_python_script',
    description='Execute external Python script',
    schedule=schedule_interval,
    start_date=datetime(2026, 1, 28),
    max_parallel_tasks=1,
    default_task_retries=2,  # Retry twice on failure
    default_task_retry_delay=60,  # Wait 60 seconds between retries
    tags=['python', 'script', 'automation']
)

# Task 1: Execute your Python script
run_script = BashOperator(
    task_id='run_python_script',
    bash_command=f'python "{script_path}"',
    cwd=working_directory,
    timeout_seconds=3600,  # 1 hour timeout (adjust as needed)
    dag=dag
)

# Task 2: Send email notification
if send_email:
    notify = EmailOperator(
        task_id='send_notification',
        to=email_recipients,
        subject='✅ Python Script Complete - {{ dag_id }}',
        body='''
        ✅ Python script execution completed successfully!
        
        📄 Script: ''' + script_path + '''
        📅 Execution Date: {{ execution_date }}
        ✅ Status: SUCCESS
        
        Check the dashboard at http://localhost:8080 for detailed logs.
        ''',
        smtp_host=smtp_host,
        smtp_port=smtp_port,
        smtp_user=smtp_user,
        smtp_password=smtp_password,
        dag=dag
    )
    
    # Set dependency: script runs first, then email
    run_script >> notify

# ============================================================================
# HOW TO USE THIS DAG
# ============================================================================
"""
1. UPDATE the 'script_path' variable above with your Python script location

2. TEST the DAG (from orchestrator directory):
   $env:PYTHONPATH="C:\Daily_Mail_Automation"
   python -c "from orchestrator.core.dag import DAG; import orchestrator.dags.run_my_script"

3. MANUALLY TRIGGER (if schedule is None):
   From web UI: http://localhost:8080 -> Click "Trigger" button
   
   OR from command line:
   $env:PYTHONPATH="C:\Daily_Mail_Automation"
   python -c "from orchestrator.scheduler.scheduler import Scheduler; from orchestrator.executor.executor import Executor; s = Scheduler('./dags', Executor()); s._trigger_dag('execute_python_script')"

4. START SCHEDULER (if you set a schedule):
   From orchestrator directory:
   $env:PYTHONPATH="C:\Daily_Mail_Automation"
   python -c "from orchestrator.scheduler.scheduler import Scheduler; from orchestrator.executor.executor import Executor; from orchestrator.persistence.database import init_db; init_db('sqlite:///orchestrator.db'); s = Scheduler('./dags', Executor()); s.start(); import time; time.sleep(999999)"

5. VIEW LOGS:
   Check web UI at http://localhost:8080 or database for task logs
"""
