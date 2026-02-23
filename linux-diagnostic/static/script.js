'use strict';

// ── State ──────────────────────────────────────────────────────────────────
let currentTaskId = null;
let pollInterval  = null;
let lastResults   = null;
let charts        = {};

const SUBSYSTEMS = [
  { key: 'cpu',        icon: '🖥',  label: 'CPU'        },
  { key: 'memory',     icon: '🧠',  label: 'Memory'     },
  { key: 'block',      icon: '💾',  label: 'Disk I/O'   },
  { key: 'filesystem', icon: '📁',  label: 'Filesystem' },
  { key: 'network',    icon: '🌐',  label: 'Network'    },
  { key: 'apps',       icon: '📦',  label: 'Apps'       },
  { key: 'kernel',     icon: '⚙',  label: 'Kernel'     },
  { key: 'hardware',   icon: '🔩',  label: 'Hardware'   },
];

// ── Init ───────────────────────────────────────────────────────────────────
document.addEventListener('DOMContentLoaded', () => {
  renderSubsystemGrid(null);
});

function renderSubsystemGrid(summary) {
  const grid = document.getElementById('subsystemGrid');
  grid.innerHTML = SUBSYSTEMS.map(s => {
    const status = summary ? (summary[s.key] || 'ok') : 'ok';
    return `<div class="ss-dot ${status}" title="${s.label}: ${status}">${s.icon}</div>`;
  }).join('');
}

// ── Analysis ───────────────────────────────────────────────────────────────
async function startAnalysis() {
  const categories = [...document.querySelectorAll('.cat-check:checked')].map(el => el.value);

  document.getElementById('progressSection').classList.remove('d-none');
  document.getElementById('summarySection').classList.add('d-none');
  document.getElementById('resultsSection').classList.add('d-none');
  setProgress(0, 'Starting analysis...');

  const btn = document.getElementById('btnAnalyze');
  btn.disabled = true;
  btn.textContent = '⏳ Analyzing...';

  try {
    const res = await fetch('/analyze', {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({ categories }),
    });
    const data = await res.json();
    currentTaskId = data.task_id;
    pollInterval = setInterval(pollStatus, 1500);
  } catch (e) {
    showError('Failed to start analysis: ' + e.message);
    resetBtn();
  }
}

async function pollStatus() {
  if (!currentTaskId) return;
  try {
    const res  = await fetch(`/status/${currentTaskId}`);
    const data = await res.json();
    setProgress(data.progress, data.message);

    if (data.status === 'done') {
      clearInterval(pollInterval);
      fetchResults(currentTaskId);
    } else if (data.status === 'error') {
      clearInterval(pollInterval);
      showError('Analysis error: ' + data.message);
      resetBtn();
    }
  } catch (e) { /* network hiccup, try again */ }
}

async function fetchResults(taskId) {
  try {
    const res  = await fetch(`/results/${taskId}`);
    lastResults = await res.json();
    renderResults(lastResults);
    resetBtn();
  } catch (e) {
    showError('Failed to load results: ' + e.message);
    resetBtn();
  }
}

// ── Render results ─────────────────────────────────────────────────────────
function renderResults(data) {
  // Summary cards
  const summary = data.summary || {};
  renderSubsystemGrid(summary);
  renderSummaryCards(summary);

  document.getElementById('summarySection').classList.remove('d-none');
  document.getElementById('resultsSection').classList.remove('d-none');
  document.getElementById('progressSection').classList.add('d-none');

  // Recommendations
  renderRecommendations(data.recommendations || []);

  // CPU
  renderMpstat(data.metrics?.mpstat);
  renderLoadPanel(data.metrics?.uptime);

  // Memory
  renderMemChart(data.metrics?.free);
  renderVmstat(data.metrics?.vmstat);

  // Disk
  renderDiskChart(data.metrics?.iostat);
  renderIostatTable(data.metrics?.iostat);
  renderDfTable(data.metrics?.df);

  // Network
  renderNetChart(data.metrics?.ss_all);
  renderIfaceTable(data.metrics?.ip_link);

  // Processes
  renderProcessTable(data.metrics?.ps_full);

  showTab('recommendations');
}

// ── Summary cards ──────────────────────────────────────────────────────────
function renderSummaryCards(summary) {
  const container = document.getElementById('summaryCards');
  container.innerHTML = SUBSYSTEMS.map(s => {
    const status = summary[s.key] || 'ok';
    return `
      <div class="col-sm-6 col-md-4 col-lg-3">
        <div class="summary-card ${status}">
          <span class="icon">${s.icon}</span>
          <span>${s.label}</span>
          <span class="badge-status ${status}">${status}</span>
        </div>
      </div>`;
  }).join('');
}

// ── Recommendations ────────────────────────────────────────────────────────
function renderRecommendations(recs) {
  const container = document.getElementById('tab-recommendations');
  if (!recs.length) {
    container.innerHTML = '<div class="alert alert-success">✅ No significant issues detected!</div>';
    return;
  }

  // Sort: critical first
  const order = { critical: 0, warning: 1, info: 2 };
  recs = [...recs].sort((a, b) => (order[a.severity] ?? 9) - (order[b.severity] ?? 9));

  container.innerHTML = recs.map((rec, i) => {
    const sev = rec.severity || 'info';
    const sevIcon = { critical: '🔴', warning: '🟡', info: '🔵' }[sev] || '⚪';
    const badge = `<span class="badge bg-${sev === 'critical' ? 'danger' : sev === 'warning' ? 'warning text-dark' : 'secondary'}">${sev}</span>`;
    const source = rec.source === 'llm' ? '<span class="badge bg-info text-dark ms-1">AI</span>' : '';

    const cmds = (rec.commands || []).map((cmd, ci) => `
      <div class="d-flex align-items-center gap-2 mb-1">
        <code>${escHtml(cmd)}</code>
        <button class="btn btn-sm btn-outline-success btn-run" onclick="confirmExecute(${JSON.stringify(cmd)})">▶ Run</button>
      </div>`).join('');

    return `
      <div class="rec-card">
        <div class="rec-header">
          <span style="font-size:1.2rem">${sevIcon}</span>
          <strong>${escHtml(rec.problem || '')}</strong>
          ${badge}${source}
        </div>
        <div class="rec-body">
          ${rec.cause ? `<p class="text-muted mb-1"><strong>Cause:</strong> ${escHtml(rec.cause)}</p>` : ''}
          ${rec.suggestion ? `<p class="mb-1"><strong>Suggestion:</strong> ${escHtml(rec.suggestion)}</p>` : ''}
          ${cmds ? `<div class="rec-cmds">${cmds}</div>` : ''}
        </div>
      </div>`;
  }).join('');
}

// ── CPU ────────────────────────────────────────────────────────────────────
function renderMpstat(data) {
  const cpus = data?.cpus || [];
  // Table
  const tbl = document.getElementById('mpstatTable');
  if (!cpus.length) { tbl.innerHTML = '<p class="text-muted">No data</p>'; return; }
  const keys = Object.keys(cpus[0]);
  tbl.innerHTML = makeTable(keys, cpus);

  // Bar chart
  const cores = cpus.filter(c => c.cpu !== 'all');
  const labels = cores.map(c => 'CPU ' + c.cpu);
  const getVal = (c, ...fields) => {
    for (const f of fields) if (c[f] != null) return parseFloat(c[f]) || 0;
    return 0;
  };
  const usr   = cores.map(c => getVal(c, '%usr','usr'));
  const sys   = cores.map(c => getVal(c, '%sys','sys'));
  const iowait= cores.map(c => getVal(c, '%iowait','iowait'));
  const idle  = cores.map(c => getVal(c, '%idle','idle'));

  destroyChart('cpuChart');
  charts['cpuChart'] = new Chart(document.getElementById('cpuChart'), {
    type: 'bar',
    data: {
      labels,
      datasets: [
        { label: 'User',   data: usr,    backgroundColor: '#4e79a7' },
        { label: 'System', data: sys,    backgroundColor: '#e15759' },
        { label: 'IOWait', data: iowait, backgroundColor: '#f28e2b' },
        { label: 'Idle',   data: idle,   backgroundColor: '#d3d3d3' },
      ]
    },
    options: { plugins: { legend: { position: 'bottom' } }, scales: { x: { stacked: true }, y: { stacked: true, max: 100 } }, responsive: true }
  });
}

function renderLoadPanel(data) {
  const el = document.getElementById('loadPanel');
  if (!data) { el.innerHTML = '<p class="text-muted">No data</p>'; return; }
  const badge = v => `<span class="badge bg-secondary">${v}</span>`;
  el.innerHTML = `
    <div class="d-flex justify-content-around text-center">
      <div><div class="h4 mb-0">${data.load_1 ?? '—'}</div><small class="text-muted">1 min</small></div>
      <div><div class="h4 mb-0">${data.load_5 ?? '—'}</div><small class="text-muted">5 min</small></div>
      <div><div class="h4 mb-0">${data.load_15 ?? '—'}</div><small class="text-muted">15 min</small></div>
    </div>`;
}

// ── Memory ─────────────────────────────────────────────────────────────────
function renderMemChart(data) {
  if (!data?.mem) return;
  const parseSize = s => {
    if (!s) return 0;
    s = s.toString();
    const n = parseFloat(s);
    if (s.endsWith('G') || s.endsWith('Gi')) return n * 1024;
    if (s.endsWith('M') || s.endsWith('Mi')) return n;
    if (s.endsWith('K') || s.endsWith('Ki')) return n / 1024;
    return n;
  };
  const m = data.mem;
  const used = parseSize(m.used);
  const buffcache = parseSize(m.buff_cache);
  const free = parseSize(m.free);

  destroyChart('memChart');
  charts['memChart'] = new Chart(document.getElementById('memChart'), {
    type: 'doughnut',
    data: {
      labels: ['Used', 'Buff/Cache', 'Free'],
      datasets: [{ data: [used, buffcache, free], backgroundColor: ['#e15759','#f28e2b','#59a14f'] }]
    },
    options: { plugins: { legend: { position: 'bottom' } }, responsive: true }
  });
}

function renderVmstat(data) {
  const rows = data?.rows || [];
  const el = document.getElementById('vmstatTable');
  if (!rows.length) { el.innerHTML = '<p class="text-muted">No data</p>'; return; }
  const last = rows.slice(-3);
  const keys = Object.keys(last[0]);
  el.innerHTML = makeTable(keys, last);
}

// ── Disk ───────────────────────────────────────────────────────────────────
function renderDiskChart(data) {
  const devs = data?.devices || [];
  if (!devs.length) return;
  const labels = devs.map(d => d.device);
  const utils  = devs.map(d => parseFloat(d['%util'] ?? d.util ?? 0));

  destroyChart('diskChart');
  charts['diskChart'] = new Chart(document.getElementById('diskChart'), {
    type: 'bar',
    data: {
      labels,
      datasets: [{ label: '% Utilization', data: utils, backgroundColor: utils.map(u => u > 80 ? '#e15759' : u > 50 ? '#f28e2b' : '#59a14f') }]
    },
    options: { indexAxis: 'y', plugins: { legend: { display: false } }, scales: { x: { max: 100 } }, responsive: true }
  });
}

function renderIostatTable(data) {
  const devs = data?.devices || [];
  const el = document.getElementById('iostatTable');
  if (!devs.length) { el.innerHTML = '<p class="text-muted">No data</p>'; return; }
  el.innerHTML = makeTable(Object.keys(devs[0]), devs);
}

function renderDfTable(data) {
  const fss = data?.filesystems || [];
  const el = document.getElementById('dfTable');
  if (!fss.length) { el.innerHTML = '<p class="text-muted">No data</p>'; return; }
  el.innerHTML = `<table class="diag-table">
    <thead><tr><th>Filesystem</th><th>Type</th><th>Size</th><th>Used</th><th>Avail</th><th>Use%</th><th>Mount</th></tr></thead>
    <tbody>${fss.map(f => {
      const pct = parseInt(f.use_pct) || 0;
      const color = pct >= 90 ? 'text-danger fw-bold' : pct >= 75 ? 'text-warning' : '';
      return `<tr>
        <td>${escHtml(f.filesystem)}</td>
        <td>${escHtml(f.type)}</td>
        <td>${escHtml(f.size)}</td>
        <td>${escHtml(f.used)}</td>
        <td>${escHtml(f.avail)}</td>
        <td class="${color}">${escHtml(f.use_pct)}%</td>
        <td>${escHtml(f.mounted_on)}</td>
      </tr>`;
    }).join('')}</tbody></table>`;
}

// ── Network ────────────────────────────────────────────────────────────────
function renderNetChart(data) {
  const states = data?.state_counts || {};
  const labels = Object.keys(states);
  if (!labels.length) return;

  destroyChart('netChart');
  charts['netChart'] = new Chart(document.getElementById('netChart'), {
    type: 'doughnut',
    data: {
      labels,
      datasets: [{ data: Object.values(states), backgroundColor: ['#4e79a7','#f28e2b','#e15759','#76b7b2','#59a14f','#edc948','#b07aa1'] }]
    },
    options: { plugins: { legend: { position: 'bottom' } }, responsive: true }
  });
}

function renderIfaceTable(data) {
  const ifaces = data?.interfaces || [];
  const el = document.getElementById('ifaceTable');
  if (!ifaces.length) { el.innerHTML = '<p class="text-muted">No data</p>'; return; }
  el.innerHTML = `<table class="diag-table">
    <thead><tr><th>Interface</th><th>State</th><th>RX Bytes</th><th>RX Err</th><th>TX Bytes</th><th>TX Err</th></tr></thead>
    <tbody>${ifaces.map(i => `<tr>
      <td><strong>${escHtml(i.name)}</strong></td>
      <td><span class="badge bg-${i.state === 'UP' ? 'success' : 'secondary'}">${escHtml(i.state||'?')}</span></td>
      <td>${fmtBytes(i.rx?.bytes)}</td>
      <td class="${(i.rx?.errors||0) > 0 ? 'text-danger' : ''}">${i.rx?.errors ?? 0}</td>
      <td>${fmtBytes(i.tx?.bytes)}</td>
      <td class="${(i.tx?.errors||0) > 0 ? 'text-danger' : ''}">${i.tx?.errors ?? 0}</td>
    </tr>`).join('')}</tbody></table>`;
}

// ── Processes ──────────────────────────────────────────────────────────────
function renderProcessTable(data) {
  const procs = data?.processes || [];
  const el = document.getElementById('processTable');
  if (!procs.length) { el.innerHTML = '<p class="text-muted">No data</p>'; return; }
  el.innerHTML = `<table class="diag-table">
    <thead><tr><th>PID</th><th>User</th><th>CPU%</th><th>MEM%</th><th>RSS</th><th>Command</th></tr></thead>
    <tbody>${procs.map(p => `<tr>
      <td>${escHtml(p.pid)}</td>
      <td>${escHtml(p.user)}</td>
      <td class="${parseFloat(p.cpu)>50?'text-danger fw-bold':''}">${escHtml(p.cpu)}%</td>
      <td>${escHtml(p.mem)}%</td>
      <td>${fmtBytes(parseInt(p.rss)*1024)}</td>
      <td class="text-truncate" style="max-width:300px" title="${escHtml(p.command)}">${escHtml(p.command)}</td>
    </tr>`).join('')}</tbody></table>`;
}

// ── Execute command ────────────────────────────────────────────────────────
let pendingCmd = null;
let pendingSudo = false;

function confirmExecute(cmd, sudo = false) {
  pendingCmd  = cmd;
  pendingSudo = sudo || cmd.startsWith('sudo ');
  document.getElementById('confirmCmd').textContent = cmd;
  const modal = new bootstrap.Modal(document.getElementById('confirmModal'));
  modal.show();

  document.getElementById('confirmBtn').onclick = async () => {
    modal.hide();
    await runCommand(pendingCmd, pendingSudo);
  };
}

async function runCommand(cmd, sudo) {
  try {
    const res = await fetch('/execute', {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({ cmd, sudo, confirmed: true }),
    });
    const data = await res.json();
    const output = (data.stdout || '') + (data.stderr ? '\n[stderr]\n' + data.stderr : '');
    document.getElementById('cmdOutput').textContent = output || '(no output)';
    new bootstrap.Modal(document.getElementById('outputModal')).show();
  } catch (e) {
    alert('Execute failed: ' + e.message);
  }
}

// ── Install tools ──────────────────────────────────────────────────────────
async function installTools() {
  const log = document.getElementById('installLog');
  log.textContent = 'Installing tools...';
  const modal = new bootstrap.Modal(document.getElementById('installModal'));
  modal.show();
  try {
    const res  = await fetch('/install', { method: 'POST' });
    const data = await res.json();
    let out = `Distro: ${data.distro} (${data.family})\n`;
    out += `Missing before: ${data.missing_before.join(', ') || 'none'}\n\n`;
    out += (data.install_log || []).join('\n');
    out += '\n\nTool status:\n';
    for (const [tool, ok] of Object.entries(data.tools_status || {})) {
      out += `  ${ok ? '✓' : '✗'} ${tool}\n`;
    }
    log.textContent = out;
  } catch (e) {
    log.textContent = 'Error: ' + e.message;
  }
}

// ── History ────────────────────────────────────────────────────────────────
async function showHistory() {
  const el = document.getElementById('historyList');
  el.innerHTML = 'Loading...';
  const modal = new bootstrap.Modal(document.getElementById('historyModal'));
  modal.show();
  try {
    const res  = await fetch('/history');
    const data = await res.json();
    if (!data.length) { el.innerHTML = '<p class="text-muted">No history yet.</p>'; return; }
    el.innerHTML = `<table class="diag-table">
      <thead><tr><th>Timestamp</th><th>Issues</th><th>Summary</th><th></th></tr></thead>
      <tbody>${data.map(h => `<tr>
        <td>${h.timestamp}</td>
        <td>${h.issue_count}</td>
        <td>${summarizeSummary(h.summary)}</td>
        <td><button class="btn btn-sm btn-outline-primary" onclick="loadHistoryResult('${h.task_id}')">View</button></td>
      </tr>`).join('')}</tbody></table>`;
  } catch (e) {
    el.innerHTML = 'Error: ' + e.message;
  }
}

async function loadHistoryResult(taskId) {
  bootstrap.Modal.getInstance(document.getElementById('historyModal'))?.hide();
  const res = await fetch(`/results/${taskId}`);
  lastResults = await res.json();
  renderResults(lastResults);
}

function summarizeSummary(summary) {
  return Object.entries(summary || {}).map(([k,v]) =>
    `<span class="badge me-1 bg-${v==='critical'?'danger':v==='warning'?'warning text-dark':'success'}">${k}</span>`
  ).join('');
}

// ── Tabs ───────────────────────────────────────────────────────────────────
function showTab(name) {
  document.querySelectorAll('.tab-pane').forEach(el => el.classList.add('d-none'));
  document.querySelectorAll('#resultTabs .nav-link').forEach(el => el.classList.remove('active'));
  document.getElementById('tab-' + name)?.classList.remove('d-none');
  const links = document.querySelectorAll('#resultTabs .nav-link');
  links.forEach(l => { if (l.getAttribute('onclick')?.includes(name)) l.classList.add('active'); });
}

// ── Helpers ────────────────────────────────────────────────────────────────
function setProgress(pct, msg) {
  document.getElementById('progressBar').style.width = pct + '%';
  document.getElementById('progressPct').textContent = pct + '%';
  document.getElementById('progressMsg').textContent = msg;
}

function resetBtn() {
  const btn = document.getElementById('btnAnalyze');
  btn.disabled = false;
  btn.textContent = '▶ Run Full Analysis';
}

function showError(msg) {
  document.getElementById('progressSection').classList.add('d-none');
  alert('⚠ ' + msg);
}

function escHtml(s) {
  if (s == null) return '';
  return String(s).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;');
}

function fmtBytes(bytes) {
  if (bytes == null || isNaN(bytes)) return '—';
  const units = ['B','KB','MB','GB','TB'];
  let i = 0;
  while (bytes >= 1024 && i < units.length - 1) { bytes /= 1024; i++; }
  return bytes.toFixed(1) + ' ' + units[i];
}

function makeTable(keys, rows) {
  const header = keys.map(k => `<th>${escHtml(k)}</th>`).join('');
  const body = rows.map(r =>
    '<tr>' + keys.map(k => `<td>${escHtml(r[k] ?? '')}</td>`).join('') + '</tr>'
  ).join('');
  return `<div style="overflow-x:auto"><table class="diag-table"><thead><tr>${header}</tr></thead><tbody>${body}</tbody></table></div>`;
}

function destroyChart(id) {
  if (charts[id]) { charts[id].destroy(); delete charts[id]; }
}
