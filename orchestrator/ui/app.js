// Orchestrator Dashboard JavaScript

const API_BASE = '/api';

// Tab Navigation
function showTab(tabName) {
    // Hide all tabs
    document.querySelectorAll('.tab-content').forEach(tab => {
        tab.classList.remove('active');
    });

    // Remove active class from all buttons
    document.querySelectorAll('.tab-button').forEach(btn => {
        btn.classList.remove('active');
    });

    // Show selected tab
    document.getElementById(`${tabName}-tab`).classList.add('active');

    // Add active class to clicked button
    event.target.classList.add('active');

    // Load data for the tab
    if (tabName === 'dags') refreshDAGs();
    if (tabName === 'runs') refreshRuns();
}

// Load DAGs
async function refreshDAGs() {
    const container = document.getElementById('dags-list');
    container.innerHTML = '<p class="loading">Loading DAGs...</p>';

    try {
        const response = await fetch(`${API_BASE}/dags`);
        const dags = await response.json();

        if (dags.length === 0) {
            container.innerHTML = '<p class="info">No DAGs registered</p>';
            return;
        }

        container.innerHTML = dags.map(dag => `
            <div class="dag-card">
                <div>
                    <div style="display: flex; justify-content: space-between; align-items: flex-start; margin-bottom: 0.5rem;">
                        <h3>${dag.dag_id}</h3>
                        <span class="badge ${dag.is_paused ? 'badge-paused' : 'badge-active'}">
                            ${dag.is_paused ? '⏸ Paused' : '⚡ Active'}
                        </span>
                    </div>
                    <p class="description">${dag.description || 'Enterprise grade workflow orchestration logic.'}</p>
                    <div class="dag-meta">
                        <span><strong>🕒 Schedule:</strong> ${dag.schedule_interval || 'None'}</span>
                        <span><strong>🏁 Last Operation:</strong> ${dag.last_execution_date ? new Date(dag.last_execution_date).toLocaleString() : 'Never'}</span>
                    </div>
                </div>
                <div class="dag-actions" style="margin-top: 1.5rem; border-top: 1px solid var(--border-color); padding-top: 1rem;">
                    <button onclick="triggerDAG('${dag.dag_id}')" class="btn btn-primary" style="background: var(--accent-emerald); border: none;">
                        ▶ Fire Workflow
                    </button>
                    ${dag.is_paused
                ? `<button onclick="unpauseDAG('${dag.dag_id}')" class="btn btn-secondary">Resume</button>`
                : `<button onclick="pauseDAG('${dag.dag_id}')" class="btn btn-secondary" style="border-color: var(--accent-rose); color: var(--accent-rose);">Pause Engine</button>`
            }
                </div>
            </div>
        `).join('');

    } catch (error) {
        container.innerHTML = `<p class="info">Error loading DAGs: ${error.message}</p>`;
        console.error('Error loading DAGs:', error);
    }
}

// Trigger DAG
async function triggerDAG(dagId) {
    if (!confirm(`Trigger DAG "${dagId}"?`)) return;

    try {
        const response = await fetch(`${API_BASE}/dags/${dagId}/trigger`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' }
        });

        const result = await response.json();
        alert(`DAG triggered successfully!\nRun ID: ${result.run_id}`);
        refreshRuns();

    } catch (error) {
        alert(`Error triggering DAG: ${error.message}`);
        console.error('Error triggering DAG:', error);
    }
}

// Pause DAG
async function pauseDAG(dagId) {
    try {
        await fetch(`${API_BASE}/dags/${dagId}/pause`, { method: 'POST' });
        alert(`DAG "${dagId}" paused`);
        refreshDAGs();
    } catch (error) {
        alert(`Error pausing DAG: ${error.message}`);
    }
}

// Unpause DAG
async function unpauseDAG(dagId) {
    try {
        await fetch(`${API_BASE}/dags/${dagId}/unpause`, { method: 'POST' });
        alert(`DAG "${dagId}" resumed`);
        refreshDAGs();
    } catch (error) {
        alert(`Error resuming DAG: ${error.message}`);
    }
}

// Load DAG Runs
async function refreshRuns() {
    const container = document.getElementById('runs-list');
    container.innerHTML = '<p class="loading">Loading runs...</p>';

    const stateFilter = document.getElementById('state-filter')?.value || '';

    try {
        let url = `${API_BASE}/runs?limit=50`;
        if (stateFilter) url += `&state=${stateFilter}`;

        const response = await fetch(url);
        const runs = await response.json();

        if (runs.length === 0) {
            container.innerHTML = '<p class="info">No runs found</p>';
            return;
        }

        container.innerHTML = `
            <table>
                <thead>
                    <tr>
                        <th>🆔 Run ID</th>
                        <th>🧩 Workflow</th>
                        <th>🚦 State</th>
                        <th>📅 Timestamp</th>
                        <th>⏱ Duration</th>
                        <th>🛠 Actions</th>
                    </tr>
                </thead>
                <tbody>
                    ${runs.map(run => {
            const duration = run.start_date && run.end_date
                ? Math.round((new Date(run.end_date) - new Date(run.start_date)) / 1000)
                : null;

            return `
                            <tr>
                                <td style="font-family: monospace; font-size: 0.85rem; color: var(--accent-blue);">${run.run_id}</td>
                                <td style="font-weight: 600; color: #fff;">${run.dag_id}</td>
                                <td><span class="status status-${run.state}">${run.state}</span></td>
                                <td>${new Date(run.execution_date).toLocaleString()}</td>
                                <td>${duration ? `${duration}s` : (run.state === 'running' ? '<span class="status-running" style="padding: 2px 6px;">Active</span>' : '-')}</td>
                                <td>
                                    <button onclick="viewRunTasks('${run.run_id}')" class="btn btn-secondary" style="padding: 0.4rem 0.8rem; font-size: 0.8rem;">
                                        Analyze Stages
                                    </button>
                                </td>
                            </tr>
                        `;
        }).join('')}
                </tbody>
            </table>
        `;

    } catch (error) {
        container.innerHTML = `<p class="info">Error loading runs: ${error.message}</p>`;
        console.error('Error loading runs:', error);
    }
}

// Filter runs
function filterRuns() {
    refreshRuns();
}

// View tasks for a run
async function viewRunTasks(runId) {
    // Switch to tasks tab
    showTab('tasks');
    document.getElementById('run-id-input').value = runId;
    loadTasksForRun();
}

// Load tasks for run
async function loadTasksForRun() {
    const runId = document.getElementById('run-id-input').value.trim();

    if (!runId) {
        alert('Please enter a Run ID');
        return;
    }

    const container = document.getElementById('tasks-list');
    container.innerHTML = '<p class="loading">Loading tasks...</p>';

    try {
        const response = await fetch(`${API_BASE}/runs/${runId}/tasks`);
        const tasks = await response.json();

        if (tasks.length === 0) {
            container.innerHTML = '<p class="info">No tasks found</p>';
            return;
        }

        container.innerHTML = `
            <table>
                <thead>
                    <tr>
                        <th>🔹 Scope / Task</th>
                        <th>🚦 State</th>
                        <th>🔢 Iteration</th>
                        <th>⏱ Runtime</th>
                        <th>📅 Start Boundary</th>
                        <th>📊 Analysis</th>
                    </tr>
                </thead>
                <tbody>
                    ${tasks.map(task => `
                        <tr>
                            <td style="font-weight: 500; color: #fff;">📡 ${task.task_id}</td>
                            <td><span class="status status-${task.state}">${task.state}</span></td>
                            <td style="font-family: monospace; font-size: 0.85rem;">${task.try_number} / ${task.max_tries}</td>
                            <td>${task.duration_seconds ? `${task.duration_seconds}s` : '-'}</td>
                            <td>${task.start_date ? new Date(task.start_date).toLocaleString() : '-'}</td>
                            <td>
                                <button onclick="viewLogs(${task.id})" class="btn btn-secondary" style="padding: 0.4rem 0.8rem; font-size: 0.8rem;">
                                    📝 Inspect Logs
                                </button>
                            </td>
                        </tr>
                    `).join('')}
                </tbody>
            </table>
        `;

        // Render flow visualization
        if (tasks.length > 0) {
            renderDAGFlow(tasks[0].dag_id, tasks);
        }

    } catch (error) {
        container.innerHTML = `<p class="info">Error loading tasks: ${error.message}</p>`;
        console.error('Error loading tasks:', error);
    }
}

async function renderDAGFlow(dagId, taskInstances = []) {
    const container = document.getElementById('flow-container');
    const graphDiv = document.getElementById('flow-graph');

    container.style.display = 'block';
    graphDiv.innerHTML = '<p class="loading">Generating flow graph...</p>';

    try {
        let mermaidDef = 'graph LR\n';
        const statusColors = {
            'success': '#10b981',
            'failed': '#f43f5e',
            'running': '#3b82f6',
            'queued': '#f59e0b',
            'pending': '#64748b'
        };

        if (dagId === 'ad-hoc') {
            // Simple fan-out for ad-hoc runs
            mermaidDef += '    Start((Start))\n';
            taskInstances.forEach(task => {
                const color = statusColors[task.state] || '#64748b';
                mermaidDef += `    ${task.task_id}["${task.task_id}"]\n`;
                mermaidDef += `    Start --> ${task.task_id}\n`;
                mermaidDef += `    style ${task.task_id} fill:${color},stroke:#fff,stroke-width:2px,color:#fff\n`;
            });
        } else {
            const response = await fetch(`${API_BASE}/dags/${dagId}/structure`);
            if (!response.ok) throw new Error('Could not fetch DAG structure');
            const structure = await response.json();

            structure.tasks.forEach(task => {
                const instance = taskInstances.find(ti => ti.task_id === task.task_id);
                const status = instance ? instance.state : 'pending';
                const color = statusColors[status] || '#64748b';

                mermaidDef += `    ${task.task_id}["${task.task_id}<br/><small>${task.operator}</small>"]\n`;
                mermaidDef += `    style ${task.task_id} fill:${color},stroke:#fff,stroke-width:2px,color:#fff\n`;

                task.downstream.forEach(ds => {
                    mermaidDef += `    ${task.task_id} --> ${ds}\n`;
                });
            });
        }

        // Clear and render
        graphDiv.innerHTML = '';
        const { svg } = await mermaid.render('mermaid-svg-' + Math.random().toString(36).substr(2, 9), mermaidDef);
        graphDiv.innerHTML = svg;

    } catch (error) {
        graphDiv.innerHTML = `<p class="info">Flow visualization not available: ${error.message}</p>`;
        console.error('Error rendering DAG flow:', error);
    }
}

let currentTaskInstanceId = null;
let lastLogId = 0;
let logPollingInterval = null;

// View task logs
async function viewLogs(taskInstanceId) {
    currentTaskInstanceId = taskInstanceId;
    lastLogId = 0;

    // Stop any existing polling
    if (logPollingInterval) {
        clearInterval(logPollingInterval);
        logPollingInterval = null;
    }

    const modal = document.getElementById('logs-modal');
    const container = document.getElementById('logs-content');
    const toggle = document.getElementById('live-logs-toggle');
    const indicator = document.getElementById('polling-indicator');

    modal.classList.add('active');
    container.innerHTML = '<p class="loading">Loading logs...</p>';
    if (toggle) toggle.checked = false;
    if (indicator) indicator.style.display = 'none';

    try {
        const response = await fetch(`${API_BASE}/tasks/${taskInstanceId}/logs`);
        const data = await response.json();

        lastLogId = data.max_id || 0;

        if (!data.logs || data.logs.length === 0) {
            container.innerHTML = '<p class="info">No logs available</p>';
        } else {
            container.innerHTML = data.logs.map(log => renderLogEntry(log)).join('');
            container.scrollTop = container.scrollHeight;
        }

    } catch (error) {
        container.innerHTML = `<p class="info">Error loading logs: ${error.message}</p>`;
        console.error('Error loading logs:', error);
    }
}

function renderLogEntry(log) {
    return `
        <div class="log-entry" data-id="${log.id}">
            <span class="log-timestamp">${new Date(log.timestamp).toLocaleString()}</span>
            <span class="log-level log-level-${log.level}">[${log.level}]</span>
            <span>${log.message}</span>
        </div>
    `;
}

function toggleLiveLogs() {
    const isLive = document.getElementById('live-logs-toggle').checked;
    const indicator = document.getElementById('polling-indicator');

    if (isLive) {
        if (indicator) indicator.style.display = 'inline-block';
        if (!logPollingInterval) {
            logPollingInterval = setInterval(pollLogs, 2000);
        }
    } else {
        if (indicator) indicator.style.display = 'none';
        if (logPollingInterval) {
            clearInterval(logPollingInterval);
            logPollingInterval = null;
        }
    }
}

async function pollLogs() {
    if (!currentTaskInstanceId) return;

    try {
        const response = await fetch(`${API_BASE}/tasks/${currentTaskInstanceId}/logs?since_id=${lastLogId}`);
        const data = await response.json();

        if (data.logs && data.logs.length > 0) {
            const container = document.getElementById('logs-content');

            // Remove "No logs available" message if present
            if (container.querySelector('.info')) {
                container.innerHTML = '';
            }

            const newLogsHtml = data.logs.map(log => renderLogEntry(log)).join('');
            container.insertAdjacentHTML('beforeend', newLogsHtml);
            lastLogId = data.max_id;

            // Auto-scroll to bottom
            container.scrollTop = container.scrollHeight;
        }
    } catch (error) {
        console.error('Error polling logs:', error);
    }
}

// Close logs modal
function closeLogsModal() {
    document.getElementById('logs-modal').classList.remove('active');

    // Stop polling
    if (logPollingInterval) {
        clearInterval(logPollingInterval);
        logPollingInterval = null;
    }
}

// Initialize on page load
document.addEventListener('DOMContentLoaded', () => {
    refreshDAGs();
});

// Refresh data every 30 seconds
setInterval(() => {
    const activeTab = document.querySelector('.tab-content.active');
    if (activeTab.id === 'dags-tab') refreshDAGs();
    if (activeTab.id === 'runs-tab') refreshRuns();
}, 30000);
