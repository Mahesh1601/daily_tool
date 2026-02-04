
import asyncio
from typing import List, Dict, Any
from datetime import datetime
import logging
import smtplib
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
import yaml
from pathlib import Path
import os
import re

from orchestrator.persistence.database import get_db
from orchestrator.persistence.models import DAGRun, TaskInstance, Log, XCom

# Server configuration file path (duplicated to avoid circular import)
SERVERS_CONFIG = Path(__file__).parent.parent / "config" / "servers.yaml"

def load_servers_config():
    if not SERVERS_CONFIG.exists():
        return {}
    with open(SERVERS_CONFIG) as f:
        config = yaml.safe_load(f) or {}
    return config.get('servers', {})

def load_full_config():
    if not SERVERS_CONFIG.exists():
        return {}
    with open(SERVERS_CONFIG) as f:
        config = yaml.safe_load(f) or {}
    return config

logger = logging.getLogger(__name__)

def parse_ws_health_check(output: str) -> str:
    """Parses ws.sh -ih output for age analysis - returns plain text."""
    try:
        # Regex for '27-Nov-25' at end of line 
        # Matches: comma, optional space, DD-Mon-YY, end of string
        match = re.search(r',\s*(\d{2}-[A-Za-z]{3}-\d{2})\s*$', output.strip())
        if match:
            date_str = match.group(1)
            # Parse date (e.g. 27-Nov-25)
            install_date = datetime.strptime(date_str, "%d-%b-%y")
            days_running = (datetime.utcnow() - install_date).days
            
            return f'Running for {days_running} Days (since {date_str})'
    except Exception as e:
        logger.warning(f"Failed to parse ws.sh -ih output: {e}")
    return output.strip()

def parse_ws_ha_status(output: str) -> str:
    """Parses ws.sh -ha status output for replication health - returns plain text."""
    try:
        # 1. Check for failure keywords
        failures = []
        for kw in ['in-error', 'aborted', 'stopped']:
            if kw.lower() in output.lower():
                failures.append(kw)
        
        if failures:
            return f'Replication has issue (Found: {", ".join(failures)})'

        # 2. Check Active Site (Table Parsing)
        lines = output.splitlines()
        for i, line in enumerate(lines):
            if "Current Site(NOC)" in line and "Companion Site(DRC)" in line:
                # The next line usually contains the status
                if i + 1 < len(lines):
                    status_line = lines[i+1]
                    parts = status_line.split('|')
                    if len(parts) >= 2:
                        noc_status = parts[0].strip()
                        drc_status = parts[1].strip()
                        
                        if "ACTIVE" in noc_status:
                            return 'NOC active and replication working'
                        elif "ACTIVE" in drc_status:
                            return 'DRC active and replication working'
        
        # Fallback
        return 'Status Unknown (Could not parse table)'

    except Exception as e:
        logger.warning(f"Failed to parse HA status output: {e}")
    return output.strip()

def parse_ws_version(output: str) -> str:
    """
    Parses ws.sh -v output to extract just the version string.
    Example: WS-NOC 25.12.0-6244251126-Kaveri
    """
    try:
        # Look for pattern like: WS-NOC or WS-DRC followed by version
        # Pattern: optional WS-NOC/WS-DRC, then version number
        match = re.search(r'(WS-[A-Z]+\s+)?(\d+\.\d+\.\d+-\d+-[A-Za-z0-9]+)', output)
        if match:
            prefix = match.group(1).strip() if match.group(1) else ""
            version = match.group(2)
            if prefix:
                return f'{prefix} {version}'
            return version
        
        # Fallback: just look for version pattern
        match = re.search(r'(\d+\.\d+\.\d+-\d+-[A-Za-z0-9]+)', output)
        if match:
            return match.group(1)
        
        # If no pattern found, return cleaned output
        return output.strip()
    except Exception as e:
        logger.warning(f"Failed to parse ws.sh -v output: {e}")
    return output.strip()

def parse_ws_resource_check(output: str) -> str:
    """
    Parses ws.sh -resourceCheck output and formats as HTML table.
    Creates structured table with VM, Hostname, CPU, Memory, etc.
    """
    try:
        # Remove ANSI color codes
        clean_output = re.sub(r'\x1b\[[0-9;]*m', '', output)
        clean_output = re.sub(r'\[[\d]+m', '', clean_output)
        
        lines = clean_output.strip().split('\n')
        
        # Find header line and data lines
        header_line = None
        data_lines = []
        
        for line in lines:
            # Skip empty lines and separator lines (dashes)
            if not line.strip() or line.strip().replace('-', '').replace(' ', '') == '':
                continue
            
            # Skip lines with "All" or "Expected"
            if '*All' in line or '*Expected' in line or 'All' == line.strip() or 'Expected' == line.strip():
                continue
            
            if 'VM' in line and 'Hostname' in line and 'CPU' in line:
                header_line = line
            elif line.strip() and header_line:
                # This is a data line - skip if it's mostly dashes
                if line.count('-') > len(line) * 0.5:
                    continue
                data_lines.append(line)
        
        if not header_line or not data_lines:
            # Fallback if no proper structure found
            return clean_output.strip()
        
        # Parse header to get column names - handle multi-word headers
        header_parts = header_line.split()
        headers = []
        i = 0
        while i < len(header_parts):
            current = header_parts[i]
            
            # Check if next word should be merged with current
            # Common patterns: "Swap Memory", "Disk Partition"
            if i + 1 < len(header_parts):
                next_word = header_parts[i + 1]
                
                # If current is "Swap" and next is "Memory", merge them
                if current == "Swap" and next_word == "Memory":
                    headers.append(f"{current} {next_word}")
                    i += 2
                    continue
                
                # If current is "Disk" and next starts with "Partition", merge them
                elif current == "Disk" and next_word.startswith("Partition"):
                    headers.append(f"{current} {next_word}")
                    i += 2
                    continue
            
            # Otherwise, keep as is
            headers.append(current)
            i += 1
        
        # Build HTML table
        table_html = '<table style="border-collapse: collapse; margin: 10px 0; font-size: 12px; width: auto;">\n'
        table_html += '  <thead>\n    <tr style="background: #f0f0f0;">\n'
        
        # Add header cells
        for header in headers:
            table_html += f'      <th style="border: 1px solid #ddd; padding: 8px; text-align: left; white-space: nowrap;">{header}</th>\n'
        table_html += '    </tr>\n  </thead>\n  <tbody>\n'
        
        # Add data rows
        for data_line in data_lines:
            if not data_line.strip():
                continue
            
            # Split but try to preserve grouped items
            parts = data_line.split()
            
            # Filter out empty parts
            parts = [p for p in parts if p.strip()]
            
            if not parts:
                continue
            
            # Merge items with their parenthetical parts (e.g., "16" + "(16)" -> "16 (16)")
            merged_parts = []
            i = 0
            while i < len(parts):
                if i + 1 < len(parts) and parts[i + 1].startswith('(') and parts[i + 1].endswith(')'):
                    # Merge current part with next parenthetical part
                    merged_parts.append(f"{parts[i]} {parts[i + 1]}")
                    i += 2
                else:
                    merged_parts.append(parts[i])
                    i += 1
            
            table_html += '    <tr>\n'
            for part in merged_parts:
                # Check if value has asterisk (indicates issue)
                cell_style = 'border: 1px solid #ddd; padding: 8px; white-space: nowrap;'
                
                if '*' in part:
                    cell_style += ' color: #d32f2f; font-weight: bold;'
                elif 'NOT' in part and 'OK' in part:
                    cell_style += ' color: #d32f2f; font-weight: bold;'
                elif 'OK' == part.upper():
                    cell_style += ' color: #388e3c; font-weight: bold;'
                
                table_html += f'      <td style="{cell_style}">{part}</td>\n'
            table_html += '    </tr>\n'
        
        table_html += '  </tbody>\n</table>'
        
        return table_html
        
    except Exception as e:
        logger.warning(f"Failed to parse ws.sh -resourceCheck output: {e}")
    return output.strip()

def parse_df_h(output: str) -> str:
    """
    Parses df -h output and formats as HTML table.
    Creates structured table with Filesystem, Size, Used, Avail, Use%, Mounted on columns.
    """
    try:
        lines = output.strip().split('\n')
        
        if not lines:
            return output.strip()
        
        # Find header line (usually first line with "Filesystem", "Size", etc.)
        header_line = None
        data_lines = []
        
        for i, line in enumerate(lines):
            if 'Filesystem' in line and 'Size' in line:
                header_line = line
                # All subsequent lines are data
                data_lines = lines[i+1:]
                break
        
        if not header_line or not data_lines:
            # Fallback if no proper structure
            return output.strip()
        
        # Parse header columns
        headers = header_line.split()
        
        # Build HTML table
        table_html = '<table style="border-collapse: collapse; margin: 10px 0; font-size: 11px; width: auto;">\n'
        table_html += '  <thead>\n    <tr style="background: #f0f0f0;">\n'
        
        # Add header cells
        for header in headers:
            table_html += f'      <th style="border: 1px solid #ddd; padding: 6px; text-align: left; white-space: nowrap;">{header}</th>\n'
        table_html += '    </tr>\n  </thead>\n  <tbody>\n'
        
        # Add data rows
        for data_line in data_lines:
            if not data_line.strip():
                continue
            
            # Filter out overlay lines
            if data_line.strip().startswith('overlay') or '/overlay' in data_line:
                continue
            
            # Split the line into parts
            parts = data_line.split()
            
            if len(parts) < 2:
                continue
            
            table_html += '    <tr>\n'
            for part in parts:
                cell_style = 'border: 1px solid #ddd; padding: 6px; white-space: nowrap;'
                
                # Highlight high usage (90% or more) in red
                if '%' in part and part.replace('%', '').isdigit():
                    usage = int(part.replace('%', ''))
                    if usage >= 90:
                        cell_style += ' color: #d32f2f; font-weight: bold;'
                    elif usage >= 75:
                        cell_style += ' color: #f57c00; font-weight: bold;'
                
                table_html += f'      <td style="{cell_style}">{part}</td>\n'
            table_html += '    </tr>\n'
        
        table_html += '  </tbody>\n</table>'
        
        return table_html
        
    except Exception as e:
        logger.warning(f"Failed to parse df -h output: {e}")
    return output.strip()

def parse_free_m(output: str) -> str:
    """
    Parses free -m output and formats as HTML table.
    """
    try:
        lines = output.strip().split('\n')
        if not lines:
            return output.strip()
            
        header_line = None
        data_lines = []
        
        for i, line in enumerate(lines):
            if 'total' in line and 'used' in line:
                header_line = line
                data_lines = lines[i+1:]
                break
        
        if not header_line:
            return output.strip()
            
        # Parse headers
        headers = header_line.split()
        headers.insert(0, "") # Empty header for the row label (Mem:/Swap:)
        
        # Build HTML table
        table_html = '<table style="border-collapse: collapse; margin: 10px 0; font-size: 11px; width: auto;">\n'
        table_html += '  <thead>\n    <tr style="background: #f0f0f0;">\n'
        
        for header in headers:
            table_html += f'      <th style="border: 1px solid #ddd; padding: 6px; text-align: right; white-space: nowrap;">{header}</th>\n'
        table_html += '    </tr>\n  </thead>\n  <tbody>\n'
        
        for line in data_lines:
            if not line.strip():
                continue
            
            parts = line.split()
            if not parts:
                continue
                
            table_html += '    <tr>\n'
            
            # First part is Label (Mem: or Swap:) - Align left
            table_html += f'      <td style="border: 1px solid #ddd; padding: 6px; font-weight: bold; text-align: left;">{parts[0]}</td>\n'
            
            # Rest are numbers - Align right
            for part in parts[1:]:
                table_html += f'      <td style="border: 1px solid #ddd; padding: 6px; text-align: right;">{part}</td>\n'
            
            # Fill missing cells if any (Swap row might have fewer columns)
            if len(parts) < len(headers):
                for _ in range(len(headers) - len(parts)):
                     table_html += f'      <td style="border: 1px solid #ddd; padding: 6px;"></td>\n'
                     
            table_html += '    </tr>\n'
            
        table_html += '  </tbody>\n</table>'
        return table_html

    except Exception as e:
        logger.warning(f"Failed to parse free -m output: {e}")
    return output.strip()


async def monitor_and_send_email(run_id: str, recipients: List[str]):
    """
    Monitor a DAG run and send email when completed.
    This is a background task.
    """
    logger.info(f"Starting email monitor for run {run_id}")
    
    # Wait for completion (poll every 2 seconds)
    loop_count = 0
    while True:
        with get_db().get_session() as session:
            dag_run = session.query(DAGRun).filter(DAGRun.run_id == run_id).first()
            if not dag_run:
                logger.error(f"Run {run_id} not found")
                return
            
            # Check if all tasks are done
            tasks = session.query(TaskInstance).filter(TaskInstance.dag_run_id == dag_run.id).all()
            pending_tasks = [t for t in tasks if t.state in ['queued', 'running', 'pending']]
            
            if loop_count % 5 == 0:
                logger.info(f"Monitor {run_id}: found {len(tasks)} tasks, {len(pending_tasks)} pending")

            if not pending_tasks and tasks: # All done
                logger.info(f"Monitor {run_id}: All tasks completed. Updating DAG Run status.")
                
                # Determine final status
                failed_tasks = [t for t in tasks if t.state == 'failed']
                final_state = 'failed' if failed_tasks else 'success'
                
                dag_run.state = final_state
                dag_run.end_date = datetime.utcnow()
                session.commit()
                
                break
                
            if not tasks:
                # No tasks generated yet?
                if loop_count > 10:
                     logger.warning(f"Monitor {run_id}: No tasks found after 20s. Aborting.")
                     return
                pass
        
        loop_count += 1
        await asyncio.sleep(2)

    logger.info(f"Run {run_id} completed. Generating email report.")
    
    # improved implementation of generate_email_body logic
    with get_db().get_session() as session:
        dag_run = session.query(DAGRun).filter(DAGRun.run_id == run_id).first()
        if not dag_run:
            logger.error(f"Run {run_id} not found for report generation")
            return

        tasks = session.query(TaskInstance).filter(TaskInstance.dag_run_id == dag_run.id).all()
        
        logger.info(f"Found {len(tasks)} tasks for run {run_id}")
        
        results_map = {}
        for task in tasks:
            logger.info(f"Processing task {task.id}: task_id={task.task_id}, hostname={task.hostname}, state={task.state}")
            # Try to get XCom results
            xcom = session.query(XCom).filter(
                XCom.dag_run_id == dag_run.id,
                XCom.task_id == task.task_id,
                XCom.key == 'ssh_results'
            ).first()
            
            logger.info(f"XCom query: dag_run_id={dag_run.id}, task_id={task.task_id}")
            logger.info(f"XCom found: {xcom is not None}")
            
            key = task.hostname or task.task_id
            if key not in results_map:
                results_map[key] = []
                
            if xcom and xcom.value:
                logger.info(f"XCom value type: {type(xcom.value)}")
                if isinstance(xcom.value, list):
                    results_map[key].extend(xcom.value)
                else:
                    results_map[key].append(xcom.value)
            else:
                # Fallback: Try to get logs
                logger.warning(f"No XCom for task {task.id}, trying logs...")
                logs = session.query(Log).filter(Log.task_instance_id == task.id).all()
                
                if logs:
                    logger.info(f"Found {len(logs)} log entries")
                    log_text = "\n".join([f"[{l.log_level}] {l.message}" for l in logs[-20:]])
                    results_map[key].append({
                        'command': 'Task execution (from logs)',
                        'exit_code': 1 if task.state == 'failed' else 0,
                        'output': log_text,
                        'error': '',
                        'success': task.state == 'success'
                    })
                else:
                    # Only report failure if task actually failed. 
                    # For successful local tasks with no output (like scripts), we can be less alarming
                    if task.state == 'failed':
                        logger.error(f"No XCom or logs for FAILED task {task.id}")
                        results_map[key].append({
                            'command': 'N/A',
                            'exit_code': -1,
                            'output': f'Task failed and no output captured',
                            'error': 'Check orchestrator logs',
                            'success': False
                        })
                    else:
                        logger.info(f"Task {task.id} success but no XCom (likely local script). Skipping noise.")
                        # Optional: Add a success marker if desired, or just rely on the Jenkins report
                        results_map[key].append({
                            'command': 'Orchestrator Local Task',
                            'exit_code': 0,
                            'output': 'Task executed successfully on Orchestrator',
                            'error': '',
                            'success': True
                        })

    # Send email
    if not recipients:
         # Fallback to config
        config = load_full_config()
        recipients = config.get('email', {}).get('recipients', [])

    if recipients:
        send_email_report(run_id, results_map, recipients)

def send_email_report(run_id: str, results: Dict[str, Any], recipients: List[str]):
    config = load_full_config().get('email', {})
    if not config:
        logger.error("No email configuration found")
        return

    msg = MIMEMultipart()
    msg['From'] = config.get('from_address')
    msg['To'] = ", ".join(recipients)
    msg['Subject'] = f"Ad-Hoc Execution Report - {run_id}"

    html_content = generate_html_report(run_id, results)
    msg.attach(MIMEText(html_content, 'html'))

    smtp_host = config.get('smtp_host')
    smtp_port = config.get('smtp_port', 25)
    
    logger.info(f"Attempting to send email via {smtp_host}:{smtp_port}")
    logger.info(f"From: {config.get('from_address')} To: {recipients}")

    try:
        with smtplib.SMTP(smtp_host, smtp_port, timeout=30) as server:
            server.set_debuglevel(0)  # Set to 1 for detailed SMTP debugging
            
            # Only use TLS for ports that typically support it (587, 465)
            # Port 25 is usually plain SMTP relay without TLS
            if smtp_port in [587, 465]:
                try:
                    logger.info("Attempting STARTTLS...")
                    server.starttls()
                    logger.info("STARTTLS successful")
                except Exception as tls_error:
                    logger.warning(f"STARTTLS not supported or failed: {tls_error}. Continuing without TLS.")
            else:
                logger.info(f"Port {smtp_port} - skipping TLS (typically used for plain SMTP relay)")
            
            # Only attempt login if credentials are provided
            if config.get('password') and config.get('from_address'):
                try:
                    logger.info("Attempting SMTP authentication...")
                    server.login(config['from_address'], config['password'])
                    logger.info("SMTP authentication successful")
                except smtplib.SMTPAuthenticationError as auth_error:
                    logger.warning(f"SMTP authentication failed: {auth_error}. Attempting to send without auth (open relay).")
                except smtplib.SMTPNotSupportedError:
                    logger.info("SMTP server does not require authentication")
            else:
                logger.info("No credentials provided - using as open relay")
            
            server.send_message(msg)
            logger.info(f"✓ Email report successfully sent to {recipients}")
            
    except smtplib.SMTPException as smtp_err:
        logger.error(f"SMTP error while sending email: {smtp_err}")
        logger.exception("Full SMTP error traceback:")
    except Exception as e:
        logger.error(f"Failed to send email: {e}")
        logger.exception("Full error traceback:")

def extract_server_info(hostname: str, servers_config: dict) -> dict:
    """Extract server information for VM Information panel."""
    server_data = servers_config.get(hostname, {})
    
    # Get IP from config or set to Unknown
    ip_address = server_data.get('host', 'Unknown')
    
    # Extract OS info if available
    os_info = server_data.get('os', 'Linux')
    
    return {
        'vm_name': hostname,
        'status': 'Running',  # Assume running if we got results
        'ip_address': ip_address,
        'os': os_info
    }

def extract_metrics_from_output(all_results: Dict[str, Any]) -> dict:
    """Extract CPU, Memory metrics from command outputs."""
    metrics = {
        'cpu_count': None,
        'memory_used': None,
        'memory_total': None,
        'memory_percent': 0
    }
    
    # Search through all command outputs for metrics
    for hostname, results in all_results.items():
        for result in results:
            output = result.get('output', '')
            
            # Try to parse CPU count
            cpu_match = re.search(r'(\d+)\s*CPUs?', output, re.IGNORECASE)
            if cpu_match and not metrics['cpu_count']:
                metrics['cpu_count'] = int(cpu_match.group(1))
            
            # Try to parse memory (format: "200Gi / 226Gi")
            mem_match = re.search(r'(\d+)Gi?\s*/\s*(\d+)Gi?', output, re.IGNORECASE)
            if mem_match:
                metrics['memory_used'] = int(mem_match.group(1))
                metrics['memory_total'] = int(mem_match.group(2))
                if metrics['memory_total'] > 0:
                    metrics['memory_percent'] = int((metrics['memory_used'] / metrics['memory_total']) * 100)
            
            # Alternative: parse percentage directly
            mem_pct_match = re.search(r'Memory.*?(\d+)%', output, re.IGNORECASE)
            if mem_pct_match and metrics['memory_percent'] == 0:
                metrics['memory_percent'] = int(mem_pct_match.group(1))
    
    return metrics

def generate_html_report(run_id: str, all_results: Dict[str, Any]):
    """Generate a simple HTML report with command outputs in table format."""
    
    # Determine primary hostname for title from 'hostname' command output
    primary_host = "System"
    found_hostname_cmd = False
    
    # Try to find 'hostname' command output first
    for host_key, results in all_results.items():
        for result in results:
            cmd = result.get('command', '').strip()
            if cmd == 'hostname':
                output = result.get('output', '').strip()
                if output:
                    primary_host = output
                    found_hostname_cmd = True
                    break
        if found_hostname_cmd:
            break
            
    # Fallback to map key if no hostname command found
    if not found_hostname_cmd and all_results:
         primary_host = next(iter(all_results.keys()))

    # Simple, clean HTML with basic table
    html = f"""
    <html>
    <head>
        <style>
            body {{
                font-family: 'Segoe UI', Tahoma, Geneva, Verdana, sans-serif;
                margin: 0;
                padding: 20px;
                background-color: #f5f5f5;
                color: #333333;
            }}
            .container {{
                max-width: 1200px;
                margin: 0 auto;
                background-color: #ffffff;
                padding: 30px;
                border-radius: 8px;
                box-shadow: 0 2px 10px rgba(0,0,0,0.1);
            }}
            h1 {{
                color: #124191; /* Nokia Blue style */
                border-bottom: 2px solid #124191;
                padding-bottom: 15px;
                margin-top: 0;
                font-size: 24px;
            }}
            .info {{
                color: #666666;
                margin-bottom: 30px;
                font-size: 14px;
                background-color: #eef2f8;
                padding: 10px;
                border-radius: 4px;
                display: inline-block;
            }}
            table {{
                width: 100%;
                border-collapse: collapse;
                margin: 20px 0;
                background: #ffffff;
                border: 1px solid #e0e0e0;
            }}
            th {{
                background-color: #f8f9fa;
                color: #333333;
                padding: 12px 15px;
                text-align: left;
                border-bottom: 2px solid #124191;
                font-weight: 600;
                font-size: 13px;
            }}
            td {{
                padding: 10px 15px;
                border: 1px solid #e0e0e0;
                vertical-align: top;
                font-family: 'Consolas', 'Courier New', monospace;
                font-size: 12px;
                line-height: 1.5;
            }}
            tr:nth-child(even) {{
                background-color: #fdfdfd;
            }}
            tr:hover {{
                background-color: #f0f4f8;
            }}
            .server-name {{
                font-size: 18px;
                font-weight: bold;
                margin-top: 40px;
                margin-bottom: 15px;
                color: #333333;
                background-color: #e8eaed;
                padding: 10px 15px;
                border-left: 5px solid #124191;
                border-radius: 0 4px 4px 0;
            }}
        </style>
    </head>
    <body>
        <div class="container">
            <h1>{primary_host} Mail Report</h1>
            <div class="info">Run ID: {run_id} | {datetime.utcnow().strftime('%Y-%m-%d %H:%M UTC')}</div>
    """
    
    # Generate simple table for each server
    for hostname, results in all_results.items():
        html += f"""
        <!-- Server name removed -->
        <table>
            <thead>
                <tr>
                    <th style="width: 30%;">Command</th>
                    <th style="width: 70%;">Output</th>
                </tr>
            </thead>
            <tbody>
        """
        
        
        for result in results:
            command_str = result.get('command', 'N/A')
            
            # Filter out Orchestrator Local Task
            if 'Orchestrator Local Task' in command_str:
                continue
                
            output_content = result.get('output') or result.get('error') or ""
            
            # Apply command-specific parsing to clean output
            is_html_output = False  # Flag for outputs that are already HTML
            if command_str and output_content:
                if 'ws.sh -v' in command_str:
                    # Extract clean version string only
                    output_content = parse_ws_version(output_content)
                elif 'ws.sh -ih' in command_str:
                    # Calculate days and show clean summary
                    output_content = parse_ws_health_check(output_content)
                elif 'ws.sh -ha status' in command_str:
                    # Parse HA status cleanly
                    output_content = parse_ws_ha_status(output_content)
                elif 'ws.sh -resourceCheck' in command_str:
                    # Parse resource check - returns HTML table
                    output_content = parse_ws_resource_check(output_content)
                    is_html_output = True  # Skip HTML escaping for this
                elif 'df -h' in command_str or 'df-h' in command_str:
                    # Parse df -h output - returns HTML table
                    output_content = parse_df_h(output_content)
                    is_html_output = True  # Skip HTML escaping for this
                elif 'free -m' in command_str or 'free-m' in command_str:
                    # Parse free -m output - returns HTML table
                    output_content = parse_free_m(output_content)
                    is_html_output = True  # Skip HTML escaping for this
            
            # Clean and escape HTML (unless already HTML)
            if not is_html_output:
                output_content = output_content.strip().replace('<', '&lt;').replace('>', '&gt;')
            command_str = command_str.replace('<', '&lt;').replace('>', '&gt;')
            
            html += f"""
                <tr>
                    <td>{command_str}</td>
                    <td style="white-space: pre-wrap;">{output_content}</td>
                </tr>
            """

        
        html += """
            </tbody>
        </table>
        """
    
    
    # Check for Jenkins Report from Python Automation Script
    jenkins_report_path = r'C:\Daily_Mail_Automation\data\jenkins_report.html'
    if os.path.exists(jenkins_report_path):
        try:
            with open(jenkins_report_path, 'r') as f:
                jenkins_content = f.read()
            
            # Extract content from body tags if present
            body_match = re.search(r'<body>(.*?)</body>', jenkins_content, re.DOTALL | re.IGNORECASE)
            
            html += """
            <h2 style="margin-top: 40px; color: #333333; border-bottom: 2px solid #cccccc; padding-bottom: 10px;">Automated Test Summary</h2>
            """
            
            if body_match:
                html += body_match.group(1)
            else:
                html += jenkins_content
                
            logger.info(f"Attached Jenkins report from {jenkins_report_path}")
            
        except Exception as e:
            logger.error(f"Error reading Jenkins report: {e}")
            html += f"<p style='color:red;'>Failed to attach Jenkins report: {e}</p>"
    
    html += """
        </div>
    </body>
    </html>
    """
    return html
