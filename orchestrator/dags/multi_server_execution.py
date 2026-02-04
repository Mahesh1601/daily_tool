"""
Multi-Server Command Execution DAG
Execute commands on multiple servers and consolidate results via email.

SETUP:
1. Configure servers in config/servers.yaml
2. Install paramiko: pip install paramiko
3. Update the 'servers_to_execute' and 'commands' below
4. Set your email configuration
"""

from orchestrator.core.dag import DAG
from orchestrator.core.ssh_operator import SSHOperator
from orchestrator.core.operators import PythonOperator, EmailOperator, BashOperator
from datetime import datetime
import yaml
import re
import os
from pathlib import Path

# ============================================================================
# CONFIGURATION
# ============================================================================

# Load server configuration
config_path = Path(__file__).parent.parent / "config" / "servers.yaml"
with open(config_path) as f:
    config = yaml.safe_load(f)

# Servers to execute commands on (from servers.yaml)
servers_to_execute = [
    'small'
]

# Commands to execute on each server
commands_to_run = [
    'hostname',
    'uptime',
    'df -h',
    'free -m',
    'top -bn1 | head -20',
    'ws.sh -v',
    'ws.sh -ih',
    'ws.sh -ha status',
    'ws.sh -resourceCheck'
]

# Email configuration
send_email_report = True
email_recipients = config['email']['recipients']

# Schedule (None = manual trigger only)
schedule_interval = None  # or '0 * * * *' for hourly

# ============================================================================
# DAG DEFINITION
# ============================================================================

dag = DAG(
    dag_id='multi_server_health_check',
    description='Execute health check commands on multiple servers',
    schedule=schedule_interval,
    start_date=datetime(2026, 1, 28),
    max_parallel_tasks=5,  # Run on 5 servers in parallel
    tags=['multi-server', 'health-check', 'linux']
)

# ============================================================================
# TASKS
# ============================================================================

# Create SSH tasks for each server
ssh_tasks = []

for server_name in servers_to_execute:
    server_config = config['servers'][server_name]
    
    task = SSHOperator(
        task_id=f'execute_on_{server_name}',
        hostname=server_config['hostname'],
        username=server_config['username'],
        password=server_config.get('password'),
        ssh_key_path=server_config.get('ssh_key_path'),
        port=server_config.get('port', 22),
        commands=commands_to_run,
        timeout=60,
        dag=dag
    )
    
    ssh_tasks.append(task)


# Consolidate results from all servers
def consolidate_results(context, **kwargs):
    """Consolidate results from all SSH tasks."""
    all_results = {}
    
    for server_name in servers_to_execute:
        task_id = f'execute_on_{server_name}'
        results = context.xcom_pull(task_id=task_id, key='ssh_results')
        
        if results:
            all_results[server_name] = results
    
    # Store consolidated results for email task
    context.xcom_push(key='consolidated_results', value=all_results)
    
    return all_results


consolidate = PythonOperator(
    task_id='consolidate_results',
    python_callable=consolidate_results,
    dag=dag
)


# Generate email report
def generate_email_body(context, **kwargs):
    """Generate HTML email body with consolidated results."""
    all_results = context.xcom_pull(task_id='consolidate_results', key='consolidated_results')
    
    html = """
    <html>
    <head>
        <style>
            body {{ font-family: Arial, sans-serif; }}
            h1 {{ color: #2c3e50; }}
            h2 {{ color: #34495e; border-bottom: 2px solid #3498db; padding-bottom: 5px; }}
            .server {{ margin-bottom: 30px; padding: 15px; background: #ecf0f1; border-radius: 5px; }}
            .command {{ margin: 10px 0; padding: 10px; background: white; border-left: 4px solid #3498db; }}
            .success {{ border-left-color: #2ecc71; }}
            .failed {{ border-left-color: #e74c3c; }}
            pre {{ background: #2c3e50; color: #ecf0f1; padding: 10px; border-radius: 3px; overflow-x: auto; }}
            .summary {{ background: #3498db; color: white; padding: 15px; border-radius: 5px; margin-bottom: 20px; }}
            .jenkins-report table {{ border-collapse: collapse; width: 100%; margin-top: 10px; }}
            .jenkins-report th, .jenkins-report td {{ border: 1px solid #ddd; padding: 12px; text-align: left; }}
            .jenkins-report th {{ background-color: #333; color: white; }}
            .jenkins-report tr:nth-child(even) {{ background-color: #f9f9f9; }}
            .jenkins-report h2 {{ border-bottom: none; padding-bottom: 0; }}
        </style>
    </head>
    <body>
        <h1>🖥️ Multi-Server Execution Report</h1>
        <div class="summary">
            <h3>Execution Summary</h3>
            <p><strong>Total Servers:</strong> {total_servers}</p>
            <p><strong>Execution Date:</strong> {execution_date}</p>
        </div>
    """.format(
        total_servers=len(all_results) if all_results else 0,
        execution_date=context.execution_date
    )
    
    if not all_results:
        html += "<p>No results were consolidated.</p>"
    else:
        for server_name, results in all_results.items():
            server_config = config['servers'][server_name]
            
            html += f"""
            <div class="server">
                <h2>📡 {server_name}</h2>
                <p><strong>Hostname:</strong> {server_config['hostname']}</p>
                <p><strong>Description:</strong> {server_config.get('description', 'N/A')}</p>
            """
            
            for result in results:
                status_class = 'success' if result['success'] else 'failed'
                status_icon = '✅' if result['success'] else '❌'
                
                html += f"""
                <div class="command {status_class}">
                    <h4>{status_icon} Command: <code>{result['command']}</code></h4>
                    <p><strong>Exit Code:</strong> {result['exit_code']}</p>
                    <h5>Output:</h5>
                    <pre>{result['output']}</pre>
                """
                
                if result['error']:
                    html += f"<h5>Error:</h5><pre>{result['error']}</pre>"
                
                html += "</div>"
            
            html += "</div>"
    
    # Append Jenkins Automation Report if exists
    jenkins_report_path = r'C:\Daily_Mail_Automation\data\jenkins_report.html'
    if os.path.exists(jenkins_report_path):
        try:
            with open(jenkins_report_path, 'r') as f:
                jenkins_content = f.read()
            
            # Extract content from <body> tags
            body_match = re.search(r'<body>(.*?)</body>', jenkins_content, re.DOTALL | re.IGNORECASE)
            if body_match:
                html += '<br><hr style="border: 2px solid #3498db;"><br>'
                html += '<div class="jenkins-report">'
                html += body_match.group(1)
                html += '</div>'
            else:
                # If no body tags, just append the content (fallback)
                html += '<br><hr style="border: 2px solid #3498db;"><br>'
                html += '<div class="jenkins-report">' + jenkins_content + '</div>'
                
        except Exception as e:
            logger.error(f"Error merging Jenkins report: {e}")
            html += f"<p style='color:red;'>Could not merge Jenkins report: {e}</p>"

    html += """
    </body>
    </html>
    """
    
    # Store email body for email task
    context.xcom_push(key='email_body', value=html)
    
    return html


generate_email = PythonOperator(
    task_id='generate_email_report',
    python_callable=generate_email_body,
    dag=dag
)


# Send email with consolidated results
if send_email_report:
    def get_email_body(context, **kwargs):
        """Retrieve generated email body."""
        return context.xcom_pull(task_id='generate_email_report', key='email_body')
    
    send_email = EmailOperator(
        task_id='send_email_report',
        to=email_recipients,
        subject='🖥️ Multi-Server Execution Report - {{ execution_date }}',
        html_body_callable=get_email_body,
        smtp_host=config['email']['smtp_host'],
        smtp_port=config['email']['smtp_port'],
        smtp_user=config['email']['from_address'],
        smtp_password=config['email']['password'],
        dag=dag
    )
    
    # Execute local Python script
    run_python_script = BashOperator(
        task_id='run_python_at_script',
        bash_command='python C:\\Daily_Mail_Automation\\Python_AT_Script.py',
        dag=dag
    )

    # Set dependencies
    for task in ssh_tasks:
        task >> consolidate
    
    consolidate >> run_python_script >> generate_email >> send_email
else:
    # Execute local Python script
    run_python_script = BashOperator(
        task_id='run_python_at_script',
        bash_command='python C:\\Daily_Mail_Automation\\Python_AT_Script.py',
        dag=dag
    )

    # If no email, just consolidate
    for task in ssh_tasks:
        task >> consolidate
    
    consolidate >> run_python_script >> generate_email


# ============================================================================
# USAGE EXAMPLES
# ============================================================================
"""
1. MANUAL TRIGGER:
   - Web UI: http://localhost:8080 -> Click trigger
   - CLI: .\trigger_script.ps1

2. SCHEDULED EXECUTION:
   Set schedule_interval = '0 */6 * * *'  # Every 6 hours

3. CUSTOMIZE COMMANDS:
   commands_to_run = [
       'systemctl status nginx',
       'docker ps',
       'netstat -tuln'
   ]

4. ADD MORE SERVERS:
   - Add to config/servers.yaml
   - Add to servers_to_execute list
"""
