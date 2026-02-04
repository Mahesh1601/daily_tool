"""
DAG to execute 'ws.sh -v', extract output, and send via email.
"""

from orchestrator.core.dag import DAG
from orchestrator.core.ssh_operator import SSHOperator
from orchestrator.core.operators import PythonOperator, EmailOperator
from datetime import datetime
import yaml
from pathlib import Path

# ============================================================================
# CONFIGURATION
# ============================================================================

# Load server configuration
config_path = Path(__file__).parent.parent / "config" / "servers.yaml"
with open(config_path) as f:
    config = yaml.safe_load(f)

# Server to execute on (using 'small' as default based on previous context)
server_name = 'small'
server_config = config['servers'][server_name]

# Command to execute
command_to_run = 'ws.sh -v'

# Email configuration
email_recipients = config['email']['recipients']

# ============================================================================
# DAG DEFINITION
# ============================================================================

dag = DAG(
    dag_id='execute_ws_script',
    description='Execute ws.sh -v and email output',
    schedule=None,
    start_date=datetime(2026, 1, 30),
    tags=['ssh', 'script', 'email']
)

# ============================================================================
# TASKS
# ============================================================================

# Task 1: Execute command via SSH
run_script = SSHOperator(
    task_id='run_ws_script',
    hostname=server_config['hostname'],
    username=server_config['username'],
    password=server_config.get('password'),
    port=server_config.get('port', 22),
    commands=[command_to_run],
    timeout=60,
    dag=dag
)

# Task 2: Format Email Body
def format_email_body(context, **kwargs):
    """Format the output for the email."""
    # Context is passed as the first argument because we configured PythonOperator to pass it
    # However, PythonOperator passes it as a kwarg named 'context'
    # So the signature should handle that.
    # Actually, PythonOperator calls: python_callable(*args, **kwargs) where kwargs['context'] = context
    # So if we define def func(context, **kwargs), 'context' arg will be filled.
    
    ssh_results = context.xcom_pull(task_id='run_ws_script', key='ssh_results')
    
    if not ssh_results:
        return "No results found."
    
    # We only ran one command
    result = ssh_results[0]
    output = result['output']
    error = result['error']
    exit_code = result['exit_code']

    import logging
    print(f"DEBUG: result object: {result}")
    print(f"====== WS SCRIPT OUTPUT ======\n{output}\n============================")
    logging.info(f"====== WS SCRIPT OUTPUT (LOG) ======\n{output}\n============================")
    
    status_icon = "✅" if result['success'] else "❌"
    
    html = f"""
    <html>
    <head>
        <style>
            body {{ font-family: Arial, sans-serif; }}
            .header {{ background-color: #f8f9fa; padding: 15px; border-bottom: 2px solid #e9ecef; }}
            .content {{ padding: 20px; }}
            .output {{ background-color: #2b2b2b; color: #f8f8f2; padding: 15px; border-radius: 5px; overflow-x: auto; font-family: 'Courier New', Courier, monospace; }}
            .error {{ color: #dc3545; }}
        </style>
    </head>
    <body>
        <div class="header">
            <h2>{status_icon} Execution Report: {command_to_run}</h2>
            <p><strong>Server:</strong> {server_config['hostname']}</p>
            <p><strong>Date:</strong> {context.execution_date}</p>
            <p><strong>Exit Code:</strong> {exit_code}</p>
        </div>
        <div class="content">
            <h3>Standard Output:</h3>
            <pre class="output">{output}</pre>
    """
    
    if error:
        html += f"""
            <h3 class="error">Error Output:</h3>
            <pre class="output">{error}</pre>
        """
        
    html += """
        </div>
    </body>
    </html>
    """
    
    # Push formatted body to XCom
    context.xcom_push(key='email_body', value=html)
    return html

format_email = PythonOperator(
    task_id='format_email',
    python_callable=format_email_body,
    dag=dag
)

# Task 3: Send Email
def get_email_body(context, **kwargs):
    return context.xcom_pull(task_id='format_email', key='email_body')

send_email = EmailOperator(
    task_id='send_email',
    to=email_recipients,
    subject=f'Execution Report: {command_to_run}',
    html_body_callable=get_email_body,
    smtp_host=config['email']['smtp_host'],
    smtp_port=config['email']['smtp_port'],
    smtp_user=config['email']['from_address'],
    smtp_password=config['email']['password'],
    dag=dag
)

# Define dependencies
run_script >> format_email >> send_email
