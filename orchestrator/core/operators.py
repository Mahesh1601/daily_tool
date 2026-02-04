"""Operator implementations for various task types."""

import subprocess
import logging
import os
import shlex
from typing import Any, Callable, Dict, Optional, List
from pathlib import Path
from abc import ABC, abstractmethod
import xml.etree.ElementTree as ET
import requests
import smtplib
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart

from .task import Task, TaskContext

logger = logging.getLogger(__name__)


class BaseOperator(Task, ABC):
    """
    Base class for all operators.
    
    Operators are specialized tasks that implement specific execution logic.
    """
    
    def __init__(self, task_id: str, dag=None, **kwargs):
        super().__init__(task_id, **kwargs)
        self.dag_instance = dag
        if dag:
            dag.add_task(self)
    
    @abstractmethod
    def execute(self, context: TaskContext) -> Any:
        """Execute the operator logic."""
        pass


class BashOperator(BaseOperator):
    """
    Execute a Bash command or script.
    
    Supports:
    - Command execution with environment variables
    - Working directory specification
    - Output capture
    """
    
    def __init__(
        self,
        task_id: str,
        bash_command: str,
        env: Optional[Dict[str, str]] = None,
        cwd: Optional[str] = None,
        **kwargs
    ):
        super().__init__(task_id, **kwargs)
        self.bash_command = bash_command
        self.env = env or {}
        self.cwd = cwd
    
    def execute(self, context: TaskContext) -> str:
        """Execute the bash command."""
        logger.info(f"Executing bash command: {self.bash_command}")
        
        # Merge environment variables
        env = os.environ.copy()
        env.update(self.env)
        
        try:
            # On Windows, use PowerShell instead of bash
            if os.name == 'nt':
                result = subprocess.run(
                    ["powershell", "-Command", self.bash_command],
                    capture_output=True,
                    text=True,
                    cwd=self.cwd,
                    env=env,
                    timeout=self.timeout_seconds
                )
            else:
                result = subprocess.run(
                    self.bash_command,
                    shell=True,
                    capture_output=True,
                    text=True,
                    cwd=self.cwd,
                    env=env,
                    timeout=self.timeout_seconds
                )
            
            if result.returncode != 0:
                logger.error(f"Command failed with exit code {result.returncode}")
                logger.error(f"STDERR: {result.stderr}")
                raise RuntimeError(f"Bash command failed: {result.stderr}")
            
            logger.info(f"Command output: {result.stdout}")
            return result.stdout
            
        except subprocess.TimeoutExpired:
            raise RuntimeError(f"Command timed out after {self.timeout_seconds} seconds")
        except Exception as e:
            logger.error(f"Error executing bash command: {e}")
            raise


class PythonOperator(BaseOperator):
    """
    Execute a Python callable.
    
    The callable receives the task context and can return a value.
    """
    
    def __init__(
        self,
        task_id: str,
        python_callable: Callable,
        op_args: Optional[tuple] = None,
        op_kwargs: Optional[Dict] = None,
        **kwargs
    ):
        super().__init__(task_id, **kwargs)
        self.python_callable = python_callable
        self.op_args = op_args or ()
        self.op_kwargs = op_kwargs or {}
    
    def execute(self, context: TaskContext) -> Any:
        """Execute the Python callable."""
        logger.info(f"Executing Python callable: {self.python_callable.__name__}")
        
        try:
            # Inject context into kwargs
            kwargs = self.op_kwargs.copy()
            kwargs['context'] = context
            
            result = self.python_callable(*self.op_args, **kwargs)
            logger.info(f"Python callable completed successfully")
            return result
            
        except Exception as e:
            logger.error(f"Error executing Python callable: {e}")
            raise


class TestNGOperator(BaseOperator):
    """
    Execute TestNG test suites.
    
    Supports:
    - TestNG XML suite files
    - Maven project execution
    - Direct Java execution
    - Test group filtering
    - Parallel execution
    - Result parsing from testng-results.xml
    """
    
    def __init__(
        self,
        task_id: str,
        testng_xml: Optional[str] = None,
        maven_project_dir: Optional[str] = None,
        maven_command: str = "mvn test",
        java_command: Optional[str] = None,
        classpath: Optional[List[str]] = None,
        groups: Optional[List[str]] = None,
        parallel: Optional[str] = None,  # 'methods', 'tests', 'classes'
        thread_count: int = 1,
        output_directory: Optional[str] = None,
        **kwargs
    ):
        super().__init__(task_id, **kwargs)
        self.testng_xml = testng_xml
        self.maven_project_dir = maven_project_dir
        self.maven_command = maven_command
        self.java_command = java_command
        self.classpath = classpath or []
        self.groups = groups or []
        self.parallel = parallel
        self.thread_count = thread_count
        self.output_directory = output_directory or "test-output"
        
        # Validate configuration
        if not maven_project_dir and not java_command:
            raise ValueError("Either maven_project_dir or java_command must be specified")
    
    def execute(self, context: TaskContext) -> Dict[str, Any]:
        """Execute TestNG tests."""
        logger.info(f"Executing TestNG tests for task: {self.task_id}")
        
        if self.maven_project_dir:
            result = self._execute_maven()
        else:
            result = self._execute_java()
        
        # Parse TestNG results
        test_results = self._parse_testng_results()
        
        # Fail task if tests failed
        if test_results['failed'] > 0:
            raise RuntimeError(
                f"TestNG tests failed: {test_results['failed']} failed, "
                f"{test_results['passed']} passed, {test_results['skipped']} skipped"
            )
        
        logger.info(
            f"TestNG tests passed: {test_results['passed']} passed, "
            f"{test_results['skipped']} skipped"
        )
        
        return test_results
    
    def _execute_maven(self) -> subprocess.CompletedProcess:
        """Execute tests using Maven."""
        logger.info(f"Executing Maven command in {self.maven_project_dir}")
        
        cmd_parts = self.maven_command.split()
        
        # Add TestNG suite file if specified
        if self.testng_xml:
            cmd_parts.append(f"-DsuiteXmlFile={self.testng_xml}")
        
        # Add groups if specified
        if self.groups:
            groups_str = ",".join(self.groups)
            cmd_parts.append(f"-Dgroups={groups_str}")
        
        # Add parallel execution settings
        if self.parallel:
            cmd_parts.append(f"-Dparallel={self.parallel}")
            cmd_parts.append(f"-DthreadCount={self.thread_count}")
        
        logger.info(f"Maven command: {' '.join(cmd_parts)}")
        
        result = subprocess.run(
            cmd_parts,
            cwd=self.maven_project_dir,
            capture_output=True,
            text=True,
            timeout=self.timeout_seconds
        )
        
        logger.info(f"Maven output:\n{result.stdout}")
        if result.stderr:
            logger.warning(f"Maven stderr:\n{result.stderr}")
        
        return result
    
    def _execute_java(self) -> subprocess.CompletedProcess:
        """Execute tests using direct Java command."""
        logger.info(f"Executing Java command: {self.java_command}")
        
        cmd = self.java_command
        
        # Add classpath if specified
        if self.classpath:
            classpath_str = os.pathsep.join(self.classpath)
            cmd = f"java -cp {classpath_str} org.testng.TestNG"
            
            if self.testng_xml:
                cmd += f" {self.testng_xml}"
        
        result = subprocess.run(
            cmd,
            shell=True,
            capture_output=True,
            text=True,
            timeout=self.timeout_seconds
        )
        
        logger.info(f"Java output:\n{result.stdout}")
        if result.stderr:
            logger.warning(f"Java stderr:\n{result.stderr}")
        
        return result
    
    def _parse_testng_results(self) -> Dict[str, Any]:
        """
        Parse TestNG XML results file.
        
        Returns:
            Dictionary with test counts (passed, failed, skipped)
        """
        results_file = Path(self.output_directory) / "testng-results.xml"
        
        if self.maven_project_dir:
            results_file = Path(self.maven_project_dir) / "target" / "surefire-reports" / "testng-results.xml"
        
        if not results_file.exists():
            logger.warning(f"TestNG results file not found: {results_file}")
            return {"passed": 0, "failed": 0, "skipped": 0, "total": 0}
        
        try:
            tree = ET.parse(results_file)
            root = tree.getroot()
            
            # Parse <testng-results> attributes
            total = int(root.get('total', 0))
            passed = int(root.get('passed', 0))
            failed = int(root.get('failed', 0))
            skipped = int(root.get('skipped', 0))
            
            return {
                "passed": passed,
                "failed": failed,
                "skipped": skipped,
                "total": total,
                "results_file": str(results_file)
            }
            
        except Exception as e:
            logger.error(f"Error parsing TestNG results: {e}")
            return {"passed": 0, "failed": 0, "skipped": 0, "total": 0, "error": str(e)}


class EmailOperator(BaseOperator):
    """
    Send email notifications.
    
    Supports:
    - SMTP with TLS
    - HTML and plain text emails
    - Template rendering with Jinja2
    """
    
    def __init__(
        self,
        task_id: str,
        to: List[str],
        subject: str,
        body: str = "",
        html_body: Optional[str] = None,
        html_body_callable: Optional[Callable] = None,
        smtp_host: str = "smtp.gmail.com",
        smtp_port: int = 587,
        smtp_user: Optional[str] = None,
        smtp_password: Optional[str] = None,
        from_address: Optional[str] = None,
        **kwargs
    ):
        super().__init__(task_id, **kwargs)
        self.to = to if isinstance(to, list) else [to]
        self.subject = subject
        self.body = body
        self.html_body = html_body
        self.html_body_callable = html_body_callable
        self.smtp_host = smtp_host
        self.smtp_port = smtp_port
        self.smtp_user = smtp_user
        self.smtp_password = smtp_password
        self.from_address = from_address or smtp_user
    
    def execute(self, context: TaskContext) -> None:
        """Send email."""
        logger.info(f"Sending email to {', '.join(self.to)}")
        
        # specific handling for callable
        if self.html_body_callable:
             try:
                 self.html_body = self.html_body_callable(context=context)
             except Exception as e:
                 logger.error(f"Error executing html_body_callable: {e}")
                 # Fallback or re-raise? Re-raise seems appropriate
                 raise

        
        # Create message
        msg = MIMEMultipart('alternative')
        msg['Subject'] = self._render_template(self.subject, context)
        msg['From'] = self.from_address
        msg['To'] = ', '.join(self.to)
        
        # Add plain text part
        text_part = MIMEText(self._render_template(self.body, context), 'plain')
        msg.attach(text_part)
        
        # Add HTML part if provided
        if self.html_body:
            html_part = MIMEText(self._render_template(self.html_body, context), 'html')
            msg.attach(html_part)
        
        try:
            # Connect and send
            with smtplib.SMTP(self.smtp_host, self.smtp_port) as server:
                # Try to use TLS if possible (standard for port 587, optional for others)
                try:
                    server.starttls()
                except (smtplib.SMTPException, RuntimeError) as e:
                    logger.warning(f"STARTTLS failed or not supported: {e}")
                
                # Only login if credentials provided
                if self.smtp_user and self.smtp_password:
                    try:
                        server.login(self.smtp_user, self.smtp_password)
                    except smtplib.SMTPNotSupportedError:
                        logger.warning("SMTP server does not support authentication. Proceeding without login.")
                    except Exception as e:
                        logger.error(f"SMTP login failed: {e}")
                        raise
                        
                server.send_message(msg)
            
            logger.info(f"Email sent successfully to {', '.join(self.to)}")
            
        except Exception as e:
            logger.error(f"Error sending email: {e}")
            raise
    
    def _render_template(self, template: str, context: TaskContext) -> str:
        """Simple template rendering (replace with Jinja2 for production)."""
        # Basic variable substitution
        result = template.replace("{{ dag_id }}", context.dag_id)
        result = result.replace("{{ task_id }}", context.task_id)
        result = result.replace("{{ execution_date }}", str(context.execution_date))
        return result


class HTTPOperator(BaseOperator):
    """
    Make HTTP requests.
    
    Supports:
    - GET, POST, PUT, DELETE, PATCH
    - Request headers and data
    - Response validation
    - Retry logic (inherited from BaseOperator)
    """
    
    def __init__(
        self,
        task_id: str,
        endpoint: str,
        method: str = "GET",
        headers: Optional[Dict[str, str]] = None,
        data: Optional[Dict] = None,
        json: Optional[Dict] = None,
        expected_status_code: int = 200,
        **kwargs
    ):
        super().__init__(task_id, **kwargs)
        self.endpoint = endpoint
        self.method = method.upper()
        self.headers = headers or {}
        self.data = data
        self.json = json
        self.expected_status_code = expected_status_code
    
    def execute(self, context: TaskContext) -> Dict[str, Any]:
        """Make HTTP request."""
        logger.info(f"Making {self.method} request to {self.endpoint}")
        
        try:
            response = requests.request(
                method=self.method,
                url=self.endpoint,
                headers=self.headers,
                data=self.data,
                json=self.json,
                timeout=self.timeout_seconds or 30
            )
            
            logger.info(f"Response status: {response.status_code}")
            
            if response.status_code != self.expected_status_code:
                raise RuntimeError(
                    f"Unexpected status code: {response.status_code}, "
                    f"expected: {self.expected_status_code}"
                )
            
            return {
                "status_code": response.status_code,
                "headers": dict(response.headers),
                "body": response.text,
                "json": response.json() if response.headers.get('content-type', '').startswith('application/json') else None
            }
            
        except requests.exceptions.RequestException as e:
            logger.error(f"HTTP request failed: {e}")
            raise


class DockerOperator(BaseOperator):
    """
    Execute commands in Docker containers.
    
    Supports:
    - Image pull and execution
    - Volume mounting
    - Environment variables
    - Network configuration
    """
    
    def __init__(
        self,
        task_id: str,
        image: str,
        command: Optional[str] = None,
        volumes: Optional[Dict[str, str]] = None,
        environment: Optional[Dict[str, str]] = None,
        network_mode: Optional[str] = None,
        auto_remove: bool = True,
        **kwargs
    ):
        super().__init__(task_id, **kwargs)
        self.image = image
        self.command = command
        self.volumes = volumes or {}
        self.environment = environment or {}
        self.network_mode = network_mode
        self.auto_remove = auto_remove
    
    def execute(self, context: TaskContext) -> str:
        """Execute Docker container."""
        logger.info(f"Running Docker container: {self.image}")
        
        docker_cmd = ["docker", "run"]
        
        # Add auto-remove flag
        if self.auto_remove:
            docker_cmd.append("--rm")
        
        # Add volumes
        for host_path, container_path in self.volumes.items():
            docker_cmd.extend(["-v", f"{host_path}:{container_path}"])
        
        # Add environment variables
        for key, value in self.environment.items():
            docker_cmd.extend(["-e", f"{key}={value}"])
        
        # Add network mode
        if self.network_mode:
            docker_cmd.extend(["--network", self.network_mode])
        
        # Add image
        docker_cmd.append(self.image)
        
        # Add command
        if self.command:
            docker_cmd.extend(shlex.split(self.command))
        
        logger.info(f"Docker command: {' '.join(docker_cmd)}")
        
        try:
            result = subprocess.run(
                docker_cmd,
                capture_output=True,
                text=True,
                timeout=self.timeout_seconds
            )
            
            if result.returncode != 0:
                logger.error(f"Docker container failed: {result.stderr}")
                raise RuntimeError(f"Docker execution failed: {result.stderr}")
            
            logger.info(f"Docker output: {result.stdout}")
            return result.stdout
            
        except subprocess.TimeoutExpired:
            raise RuntimeError(f"Docker execution timed out after {self.timeout_seconds} seconds")
        except Exception as e:
            logger.error(f"Error executing Docker container: {e}")
            raise
