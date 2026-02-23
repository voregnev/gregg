# 🐧 Linux Diagnostic System

Automated Linux performance bottleneck analyzer with a web dashboard.

Русская версия: [README.ru.md](README.ru.md)

## Features

- **Automatic data collection** across 8 subsystems: CPU, Memory, Disk I/O, Filesystem, Network, Applications, Kernel, Hardware
- **Threshold-based analysis** with configurable thresholds (`thresholds.yaml`)
- **LLM analysis** via OpenAI API or local Ollama (optional)
- **Web dashboard** with Charts.js visualizations
- **Safe command execution** with whitelist and confirmation dialog
- **History** — all analysis results are saved to JSON

## Architecture

```
linux-diagnostic/
├── app.py              # FastAPI backend — routes, task management
├── installer.py        # Auto-detect distro and install tools
├── collector.py        # Run CLI commands and collect raw output
├── parsers/
│   └── __init__.py     # Output parsers for each utility
├── analyzer.py         # Threshold + LLM analysis, recommendations
├── executor.py         # Safe command execution with whitelist
├── static/
│   ├── index.html      # SPA frontend
│   ├── style.css
│   └── script.js
├── config.yaml         # Server, LLM settings
├── thresholds.yaml     # Alert thresholds
└── requirements.txt
```

## Quick Start

```bash
git clone <repo>
cd linux-diagnostic
bash install.sh
source venv/bin/activate
python app.py
```

Open: **http://127.0.0.1:8000**

## Configuration

### config.yaml

```yaml
llm:
  enabled: true          # Enable LLM analysis
  provider: "openai"     # "openai" or "ollama"
  api_key: "sk-..."      # Your OpenAI API key
```

### thresholds.yaml

```yaml
iostat:
  util: 80     # Disk util % alert threshold
cpu:
  iowait: 20   # CPU iowait % alert threshold
memory:
  si: 10       # Swap-in pages/sec threshold
```

## Monitored Subsystems

| Subsystem   | Key Commands                            |
|-------------|----------------------------------------|
| CPU         | `mpstat`, `pidstat`, `perf`, `top`     |
| Memory      | `free`, `vmstat`, `numastat`, `sar`    |
| Disk I/O    | `iostat`, `iotop`, `lsblk`, `smartctl`|
| Filesystem  | `df`, `lsof`, `slabtop`               |
| Network     | `ss`, `ip`, `ethtool`, `nstat`        |
| Applications| `ps`, `lsof`, `journalctl`            |
| Kernel      | `perf`, `dmesg`, `sysctl`             |
| Hardware    | `sensors`, `ipmitool`, `lspci`        |

## API Endpoints

| Method | Path                  | Description                    |
|--------|-----------------------|--------------------------------|
| POST   | `/analyze`            | Start analysis task            |
| GET    | `/status/{task_id}`   | Poll task status               |
| GET    | `/results/{task_id}`  | Get full results               |
| POST   | `/execute`            | Execute a safe command         |
| GET    | `/history`            | List past analyses             |
| POST   | `/install`            | Install diagnostic tools       |

## Security

- **Localhost only**: server binds to `127.0.0.1` only. For remote access use an SSH tunnel, e.g. `ssh -L 8000:127.0.0.1:8000 user@host`, then open `http://127.0.0.1:8000` locally.
- **CORS**: only `http://127.0.0.1:*` and `http://localhost:*` are allowed; no `*` origins.
- **Privileged endpoints**: optional `security.api_token` in `config.yaml` requires `X-API-Token` header for `/execute` and `/install`. You can disable these with `allow_execute: false` / `allow_install: false`.
- Command execution uses a strict whitelist and runs **without** a shell (no `shell=True`) to avoid injection.
- Dangerous patterns (e.g., `rm -rf`, `mkfs`) are blocked.
- All executed commands are logged to `executed_commands.log`.
- Every command requires explicit user confirmation in the UI (and, if token is set, a valid API token).

## Requirements

- Linux (Debian/Ubuntu, RHEL/CentOS/Fedora, Arch, openSUSE)
- Python 3.9+
- `sudo` access for some diagnostic commands
