# Multi-Server Execution Setup Guide

## 🎯 What You Can Do Now

Execute commands on **multiple Linux servers** in parallel and get consolidated email reports!

## 📋 Setup Steps

### 1. Install Dependencies

```powershell
pip install paramiko pyyaml
```

### 2. Configure Your Servers

Edit `config/servers.yaml` and add your servers:

```yaml
servers:
  my_prod_server:
    hostname: "192.168.1.100"
    username: "admin"
    ssh_key_path: "C:\\Users\\YourUser\\.ssh\\id_rsa"
    port: 22
    description: "Production Server"
    tags: ["production", "linux"]
```

### 3. Configure Commands

Edit `dags/multi_server_execution.py`:

```python
# Line 22: Select which servers to run on
servers_to_execute = [
    'my_prod_server',
    'my_dev_server'
]

# Line 28: Define commands to execute
commands_to_run = [
    'hostname',
    'uptime',
    'df -h',
    'free -m',
    'docker ps'  # Any Linux command!
]
```

### 4. Configure Email (Optional)

Update `config/servers.yaml`:

```yaml
email:
  smtp_host: "smtp.gmail.com"
  smtp_port: 587
  from_address: "your-email@gmail.com"
  password: "your-app-password"
  recipients:
    - "admin@example.com"
```

## 🚀 Usage

### Trigger from Web UI

1. Go to http://localhost:8080
2. Find DAG: `multi_server_health_check`
3. Click **"▶ Trigger"**

### Trigger from CLI

```powershell
Invoke-RestMethod -Uri "http://localhost:8080/api/dags/multi_server_health_check/trigger" -Method POST -ContentType "application/json"
```

## ✨ Features

✅ **Parallel Execution** - Runs on all servers simultaneously  
✅ **SSH Support** - Uses SSH keys or passwords  
✅ **Result Consolidation** - Combines output from all servers  
✅ **HTML Email Reports** - Beautiful formatted emails with all results  
✅ **Error Handling** - Continues even if one server fails  
✅ **Execution History** - Track all runs in the dashboard  

## 📊 What You Get

### Email Report Includes:
- ✅ Summary of all servers
- ✅ Each command's output per server
- ✅ Success/failure indicators
- ✅ Color-coded results
- ✅ Execution timestamps

### Dashboard Shows:
- ✅ Live execution status
- ✅ Duration per server
- ✅ Success/failure status
- ✅ Historical runs

## 🔧 Common Use Cases

### 1. Health Check Multiple Servers

```python
commands_to_run = [
    'uptime',
    'df -h | grep -v tmpfs',
    'free -m',
    'systemctl status nginx'
]
```

### 2. Deploy to Multiple Servers

```python
commands_to_run = [
    'cd /opt/myapp && git pull',
    'systemctl restart myapp',
    'systemctl status myapp'
]
```

### 3. Collect Logs from Multiple Servers

```python
commands_to_run = [
    'tail -100 /var/log/nginx/error.log',
    'journalctl -u myapp -n 50'
]
```

## 🔐 SSH Authentication

### Option 1: SSH Keys (Recommended)

1. Generate SSH key: `ssh-keygen`
2. Copy to servers: `ssh-copy-id user@server`
3. Set path in `servers.yaml`:
   ```yaml
   ssh_key_path: "C:\\Users\\YourUser\\.ssh\\id_rsa"
   ```

### Option 2: Password

```yaml
servers:
  my_server:
    hostname: "192.168.1.100"
    username: "admin"
    password: "your_password"  # Not recommended for production
```

## 📅 Scheduling

Make it run automatically:

```python
# In dags/multi_server_execution.py, line 39:
schedule_interval = '0 */6 * * *'  # Every 6 hours
```

## 🎯 Next Steps

1. Update `config/servers.yaml` with your servers
2. Modify `dags/multi_server_execution.py` with your commands
3. Restart orchestrator: `.\start.ps1`
4. Trigger from UI or CLI!
