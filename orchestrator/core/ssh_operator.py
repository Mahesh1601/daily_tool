"""SSH Operator for remote command execution."""

import logging
from typing import Optional, Dict, Any, List
import paramiko
from datetime import datetime
from .task import Task
from .operators import BaseOperator
from ..persistence.database import get_db
from ..persistence.models import Log, TaskInstance

logger = logging.getLogger(__name__)


class SSHOperator(BaseOperator):
    """Execute commands on remote servers via SSH."""
    
    def __init__(
        self,
        task_id: str,
        hostname: str,
        username: str,
        commands: List[str],
        password: Optional[str] = None,
        ssh_key_path: Optional[str] = None,
        port: int = 22,
        timeout: int = 60,
        **kwargs
    ):
        """
        Initialize SSH Operator.
        
        Args:
            task_id: Unique task identifier
            hostname: Server hostname or IP
            username: SSH username
            commands: List of commands to execute
            password: SSH password (or use ssh_key_path)
            ssh_key_path: Path to SSH private key
            port: SSH port (default 22)
            timeout: Command timeout in seconds
        """
        super().__init__(task_id, **kwargs)
        self.hostname = hostname
        self.username = username
        self.commands = commands if isinstance(commands, list) else [commands]
        self.password = password
        self.ssh_key_path = ssh_key_path
        self.port = port
        self.timeout = timeout
        self.results = []
    
    def execute(self, context: Dict[str, Any]) -> Dict[str, Any]:
        """Execute commands on remote server."""
        logger.info(f"Connecting to {self.hostname}:{self.port} as {self.username}")
        
        # Create SSH client
        ssh = paramiko.SSHClient()
        ssh.set_missing_host_key_policy(paramiko.AutoAddPolicy())
        
        try:
            # Connect
            if self.ssh_key_path:
                ssh.connect(
                    hostname=self.hostname,
                    port=self.port,
                    username=self.username,
                    key_filename=self.ssh_key_path,
                    timeout=self.timeout,
                    banner_timeout=60,
                    auth_timeout=60
                )
            else:
                ssh.connect(
                    hostname=self.hostname,
                    port=self.port,
                    username=self.username,
                    password=self.password,
                    timeout=self.timeout,
                    banner_timeout=60,
                    auth_timeout=60
                )
            
            # Helper to log to DB
            def log_to_db(level, msg):
                logger.log(getattr(logging, level), msg)

            # Actually, querying DB every log line is expensive. 
            # Better: The caller (Executor) should setup logging context. 
            # But avoiding major refactor, let's just log the connection status and results block.
            
            logger.info(f"Connected to {self.hostname}")
            
            # Execute each command
            results = []
            for cmd in self.commands:
                logger.info(f"Executing: {cmd}")
                
                stdin, stdout, stderr = ssh.exec_command(cmd, timeout=self.timeout)
                
                exit_code = stdout.channel.recv_exit_status()
                output = stdout.read().decode('utf-8')
                error = stderr.read().decode('utf-8')
                
                result = {
                    'command': cmd,
                    'exit_code': exit_code,
                    'output': output,
                    'error': error,
                    'success': exit_code == 0
                }
                
                results.append(result)
                
                log_msg = f"Command: {cmd}\nExit Code: {exit_code}\nOutput: {output}\nError: {error}"
                logger.info(f"Command completed with exit code: {exit_code}")
                
                # Log to DB (Manual implementation for quick fix)
                try:
                    # We need to resolve DAG Run ID to DB ID.
                    run_id = context.dag_run_id
                    task_id = self.task_id
                    
                    with get_db().get_session() as session:
                        # Join to find the task instance
                        # TaskInstance -> DAGRun (where run_id = run_id)
                        # This works even if run_id is "manual_..."
                        from ..persistence.models import DAGRun
                        ti = session.query(TaskInstance).join(DAGRun).filter(
                            DAGRun.run_id == run_id,
                            TaskInstance.task_id == task_id
                        ).first()
                        
                        if ti:
                            session.add(Log(
                                task_instance_id=ti.id,
                                log_level='INFO',
                                message=log_msg,
                                source='ssh_operator'
                            ))
                            if exit_code != 0:
                                 session.add(Log(
                                    task_instance_id=ti.id,
                                    log_level='ERROR',
                                    message=f"Command failed: {error}",
                                    source='ssh_operator'
                                ))
                except Exception as log_err:
                    logger.error(f"Failed to write log to DB: {log_err}")

                if exit_code != 0:
                    logger.error(f"Command failed: {error}")
                    # Continue to next command even if this one failed
            
            self.results = results
            
            # Store results in XCom for downstream tasks
            # Store results in XCom for downstream tasks
            context.xcom_push(key='ssh_results', value=results)
            
            return {
                'hostname': self.hostname,
                'results': results,
                'total_commands': len(results),
                'successful': sum(1 for r in results if r['success'])
            }
            
        except Exception as e:
            logger.error(f"SSH execution failed: {e}")
            raise
        
        finally:
            ssh.close()
            logger.info(f"Disconnected from {self.hostname}")
