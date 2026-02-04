# Orchestrator - Airflow-like Workflow Orchestration

A powerful workflow orchestration system with support for **TestNG**, **Linux/Bash**, and **Python** operators. Built with FastAPI, SQLAlchemy, and APScheduler.

## 🚀 Features

- **🔄 DAG-based Workflows**: Define complex workflows as Directed Acyclic Graphs
- **⚡ Parallel Execution**: Run multiple tasks concurrently with configurable worker pools
- **🔁 Retry Logic**: Automatic retry with exponential backoff
- **📅 Cron Scheduling**: Schedule DAGs using cron expressions
- **🧪 TestNG Support**: Execute TestNG test suites with Maven or direct Java
- **🐍 Python Support**: Run Python functions as tasks
- **💻 Bash Support**: Execute shell commands (PowerShell on Windows)
- **📊 Web UI**: Modern dashboard for monitoring and control
- **🛠️ CLI**: Comprehensive command-line interface
- **📧 Notifications**: Email and Slack alerts
- **🐳 Docker Support**: Run tasks in containers

## 📁 Project Structure

```
orchestrator/
├── core/               # Core DAG and task logic
│   ├── dag.py         # DAG definition and management
│   ├── task.py        # Task state and context
│   └── operators.py   # All operators (TestNG, Bash, Python, etc.)
├── scheduler/          # Cron-based scheduler
├── executor/           # Parallel task executor
├── persistence/        # Database models and ORM
├── api/                # FastAPI REST API
├── cli/                # Command-line interface
├── ui/                 # Web dashboard
├── dags/               # DAG definition files
├── config.yaml         # Configuration
└── requirements.txt    # Python dependencies
```

## 🛠️ Installation

### 1. Install Dependencies

```powershell
cd C:\Daily_Mail_Automation\orchestrator
pip install -r requirements.txt
```

### 2. Install Package

```powershell
pip install -e .
```

### 3. Initialize Database

```powershell
orchestrator init
```

## 🎯 Quick Start

### 1. Configure the System

Edit `config.yaml` to set your preferences:

```yaml
database:
  url: "sqlite:///orchestrator.db"

scheduler:
  dag_directory: "./dags"
  max_parallel_dags: 5

executor:
  max_workers: 4

email:
  smtp_host: "smtp.gmail.com"
  smtp_user: "your-email@gmail.com"
  smtp_password: "your-app-password"
```

### 2. Create a DAG

Create a new file in the `dags/` directory:

```python
# dags/my_first_dag.py
from orchestrator.core.dag import DAG
from orchestrator.core.operators import PythonOperator, BashOperator
from datetime import datetime

dag = DAG(
    dag_id='my_first_dag',
    description='My first workflow',
    schedule='0 * * * *',  # Run every hour
    start_date=datetime(2026, 1, 1)
)

def hello_world(**context):
    print(f"Hello from DAG: {context['context'].dag_id}")
    return "Success!"

task1 = PythonOperator(
    task_id='say_hello',
    python_callable=hello_world,
    dag=dag
)

task2 = BashOperator(
    task_id='print_date',
    bash_command='Get-Date',
    dag=dag
)

task1 >> task2  # task1 runs before task2
```

### 3. Start the Scheduler

```powershell
orchestrator scheduler start
```

### 4. Start the Web UI

In a new terminal:

```powershell
orchestrator webserver start
```

Visit **http://localhost:8080** to see the dashboard!

## 🧪 TestNG Integration

### Example TestNG DAG

```python
from orchestrator.core.dag import DAG
from orchestrator.core.operators import TestNGOperator, EmailOperator

dag = DAG(
    dag_id='testng_tests',
    schedule='0 2 * * *',  # Daily at 2 AM
    max_parallel_tasks=3
)

smoke_tests = TestNGOperator(
    task_id='smoke_tests',
    testng_xml='tests/smoke-suite.xml',
    maven_project_dir='C:\\path\\to\\maven\\project',
    groups=['smoke'],
    parallel='methods',
    thread_count=5,
    dag=dag
)

regression_tests = TestNGOperator(
    task_id='regression_tests',
    testng_xml='tests/regression-suite.xml',
    maven_project_dir='C:\\path\\to\\maven\\project',
    timeout_seconds=3600,
    dag=dag
)

notify = EmailOperator(
    task_id='notify',
    to=['team@example.com'],
    subject='Test Results - {{ dag_id }}',
    body='Tests completed. Check dashboard for details.',
    dag=dag
)

smoke_tests >> regression_tests >> notify
```

### TestNG Operator Features

- ✅ Maven project execution (`mvn test`)
- ✅ Direct Java execution
- ✅ TestNG XML suite files
- ✅ Test group filtering
- ✅ Parallel execution (methods, classes, tests)
- ✅ Result parsing from `testng-results.xml`
- ✅ Automatic failure detection

## 📖 CLI Commands

### DAG Management

```powershell
# List all DAGs
orchestrator dags list

# Trigger a DAG manually
orchestrator dags trigger my_first_dag

# Pause a DAG
orchestrator dags pause my_first_dag

# Resume a paused DAG
orchestrator dags unpause my_first_dag

# Validate a DAG file
orchestrator test dags/my_first_dag.py
```

### Scheduler Control

```powershell
# Start scheduler
orchestrator scheduler start

# Start web server
orchestrator webserver start --port 8080
```

### Database

```powershell
# Initialize database
orchestrator init
```

## 🌐 REST API

The orchestrator exposes a REST API at `http://localhost:8080/api`:

| Endpoint | Method | Description |
|----------|--------|-------------|
| `/api/dags` | GET | List all DAGs |
| `/api/dags/{dag_id}` | GET | Get DAG details |
| `/api/dags/{dag_id}/trigger` | POST | Trigger DAG run |
| `/api/dags/{dag_id}/pause` | POST | Pause DAG |
| `/api/dags/{dag_id}/unpause` | POST | Unpause DAG |
| `/api/runs` | GET | List DAG runs |
| `/api/runs/{run_id}` | GET | Get run details |
| `/api/runs/{run_id}/tasks` | GET | Get tasks for run |
| `/api/tasks/{task_id}/logs` | GET | Get task logs |
| `/api/health` | GET | Health check |

## 🔧 Available Operators

### 1. **TestNGOperator**
Execute TestNG test suites

```python
TestNGOperator(
    task_id='tests',
    testng_xml='tests/suite.xml',
    maven_project_dir='/path/to/project',
    groups=['smoke', 'regression'],
    parallel='methods',
    thread_count=5
)
```

### 2. **BashOperator**
Execute shell commands

```python
BashOperator(
    task_id='run_script',
    bash_command='python script.py',
    cwd='/path/to/dir'
)
```

### 3. **PythonOperator**
Execute Python functions

```python
def my_function(**context):
    return "Hello!"

PythonOperator(
    task_id='run_python',
    python_callable=my_function
)
```

### 4. **EmailOperator**
Send email notifications

```python
EmailOperator(
    task_id='send_email',
    to=['user@example.com'],
    subject='Alert',
    body='Task completed'
)
```

### 5. **HTTPOperator**
Make HTTP requests

```python
HTTPOperator(
    task_id='api_call',
    endpoint='https://api.example.com/data',
    method='POST',
    json={'key': 'value'}
)
```

### 6. **DockerOperator**
Run tasks in Docker containers

```python
DockerOperator(
    task_id='docker_task',
    image='python:3.9',
    command='python script.py',
    volumes={'/local/path': '/container/path'}
)
```

## 🎨 Web Dashboard

The web UI provides:

- 📊 **DAG Overview**: See all registered DAGs
- 🏃 **Run History**: Monitor DAG executions
- 📝 **Task Details**: View individual task status
- 📋 **Logs**: Real-time log viewing
- ⚡ **Manual Triggers**: Start DAGs on-demand
- ⏸️ **Pause/Resume**: Control DAG scheduling

## ⚙️ Configuration

Key configuration options in `config.yaml`:

```yaml
# Scheduler
scheduler:
  dag_directory: "./dags"
  max_parallel_dags: 5
  scan_interval_seconds: 30
  catchup_by_default: false

# Executor
executor:
  max_workers: 4
  queue_size: 100

# TestNG
testng:
  default_maven_command: "mvn test"
  default_timeout_seconds: 3600
  report_directory: "./testng-reports"

# Retry
retry:
  default_retries: 3
  default_retry_delay_seconds: 60
  exponential_backoff: true
```

## 🧪 Example DAGs

Check the `dags/` directory for example workflows:

- **`testng_example.py`**: TestNG test suite execution
- **`python_example.py`**: Python data pipeline

## 📝 Best Practices

1. **DAG IDs**: Use descriptive, unique IDs
2. **Task IDs**: Keep them concise and meaningful
3. **Dependencies**: Use `>>` for clarity (`task1 >> task2`)
4. **Retries**: Set appropriate retry counts for flaky tasks
5. **Timeouts**: Always set timeouts for long-running tasks
6. **Logging**: Use print statements in Python operators

## 🐛 Troubleshooting

### DAGs not appearing in UI
- Check `dag_directory` in `config.yaml`
- Ensure DAG files are valid Python
- Run `orchestrator test dags/your_dag.py`

### Tasks failing
- Check task logs in the web UI
- Verify operator parameters
- Check database for error messages

### TestNG tests not running
- Verify `maven_project_dir` path
- Ensure TestNG XML files exist
- Check Maven is installed and in PATH

## 🚀 Advanced Usage

### Custom Operators

Create custom operators by extending `BaseOperator`:

```python
from orchestrator.core.operators import BaseOperator

class CustomOperator(BaseOperator):
    def __init__(self, task_id, custom_param, **kwargs):
        super().__init__(task_id, **kwargs)
        self.custom_param = custom_param
    
    def execute(self, context):
        # Your custom logic here
        print(f"Executing with {self.custom_param}")
        return "Success"
```

## 📄 License

MIT License

## 🤝 Contributing

Contributions welcome! Please submit pull requests or open issues.

---

**Built with ❤️ for workflow orchestration**
