"""
parsers/__init__.py — Parsers for CLI tool output.
Each parser takes a stdout string and returns a structured dict.
"""

import re
import logging
from typing import Dict, Any, Optional

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Individual parsers
# ---------------------------------------------------------------------------

def parse_iostat(output: str) -> dict:
    """Parse iostat -x -z output."""
    devices = []
    in_device_section = False
    headers = []

    for line in output.splitlines():
        line = line.strip()
        if line.startswith("Device"):
            headers = line.split()
            in_device_section = True
            continue
        if in_device_section and line:
            parts = line.split()
            if len(parts) >= len(headers) and parts[0] not in ("Device", "avg-cpu:"):
                dev = {"device": parts[0]}
                for i, h in enumerate(headers[1:], 1):
                    try:
                        dev[h] = float(parts[i])
                    except (ValueError, IndexError):
                        dev[h] = None
                devices.append(dev)
        elif in_device_section and not line:
            # Reset between multiple snapshots
            in_device_section = False

    return {"devices": devices}


def parse_mpstat(output: str) -> dict:
    """Parse mpstat -P ALL output."""
    cpus = []
    headers = []

    for line in output.splitlines():
        line = line.strip()
        if re.match(r"\d{2}:\d{2}:\d{2}\s+CPU", line) or line.startswith("CPU"):
            parts = line.split()
            # Find header after time or at start
            if "CPU" in parts:
                idx = parts.index("CPU")
                headers = parts[idx:]
            continue
        m = re.match(r"\d{2}:\d{2}:\d{2}\s+(all|\d+)\s+(.*)", line)
        if m and headers:
            cpu_id = m.group(1)
            values = m.group(2).split()
            entry = {"cpu": cpu_id}
            for i, h in enumerate(headers[1:]):
                try:
                    entry[h] = float(values[i])
                except (ValueError, IndexError):
                    entry[h] = None
            cpus.append(entry)

    return {"cpus": cpus}


def parse_vmstat(output: str) -> dict:
    """Parse vmstat output."""
    rows = []
    lines = [l for l in output.splitlines() if l.strip()]
    if len(lines) < 2:
        return {"rows": rows}

    # Find header line
    header_line = None
    data_lines = []
    for line in lines:
        if re.match(r"\s*procs", line):
            continue
        if re.match(r"\s*-+", line):
            continue
        if re.match(r"\s*r\s+b\s+swpd", line):
            header_line = line.split()
            continue
        if header_line:
            parts = line.split()
            if parts:
                row = {}
                for i, h in enumerate(header_line):
                    try:
                        row[h] = int(parts[i])
                    except (ValueError, IndexError):
                        pass
                rows.append(row)

    return {"rows": rows}


def parse_free(output: str) -> dict:
    """Parse free -h output."""
    result = {}
    lines = output.splitlines()
    for line in lines:
        line = line.strip()
        if line.startswith("Mem:"):
            parts = line.split()
            result["mem"] = {
                "total": parts[1],
                "used": parts[2],
                "free": parts[3],
                "shared": parts[4] if len(parts) > 4 else "0",
                "buff_cache": parts[5] if len(parts) > 5 else "0",
                "available": parts[6] if len(parts) > 6 else "0",
            }
        elif line.startswith("Swap:"):
            parts = line.split()
            result["swap"] = {
                "total": parts[1],
                "used": parts[2],
                "free": parts[3],
            }
    return result


def parse_df(output: str) -> dict:
    """Parse df -hT output."""
    filesystems = []
    lines = output.splitlines()
    for line in lines[1:]:
        parts = line.split()
        if len(parts) >= 7:
            filesystems.append({
                "filesystem": parts[0],
                "type": parts[1],
                "size": parts[2],
                "used": parts[3],
                "avail": parts[4],
                "use_pct": parts[5].replace("%", ""),
                "mounted_on": parts[6],
            })
    return {"filesystems": filesystems}


def parse_ss(output: str) -> dict:
    """Parse ss -tunap output."""
    connections = []
    lines = output.splitlines()
    for line in lines[1:]:
        parts = line.split()
        if len(parts) >= 5:
            connections.append({
                "netid": parts[0],
                "state": parts[1],
                "recv_q": parts[2],
                "send_q": parts[3],
                "local": parts[4],
                "peer": parts[5] if len(parts) > 5 else "",
                "process": " ".join(parts[6:]) if len(parts) > 6 else "",
            })
    # Summarize states
    state_counts: dict = {}
    for c in connections:
        state = c["state"]
        state_counts[state] = state_counts.get(state, 0) + 1

    return {"connections": connections, "state_counts": state_counts, "total": len(connections)}


def parse_ip_link(output: str) -> dict:
    """Parse ip -s link output."""
    interfaces = []
    current: Optional[dict] = None

    for line in output.splitlines():
        # New interface
        m = re.match(r"^\d+:\s+(\S+):", line)
        if m:
            if current:
                interfaces.append(current)
            current = {"name": m.group(1).rstrip("@"), "rx": {}, "tx": {}}
            # flags
            flags_m = re.search(r"<([^>]+)>", line)
            if flags_m:
                current["flags"] = flags_m.group(1)
            # state
            state_m = re.search(r"state (\S+)", line)
            if state_m:
                current["state"] = state_m.group(1)
            continue

        if current is None:
            continue

        # RX/TX counters
        if "RX:" in line or "TX:" in line:
            continue
        parts = line.split()
        if len(parts) >= 5 and all(p.isdigit() for p in parts[:5]):
            # Heuristic: first numeric block after RX label is RX stats
            if not current["rx"]:
                current["rx"] = {
                    "bytes": int(parts[0]),
                    "packets": int(parts[1]),
                    "errors": int(parts[2]),
                    "dropped": int(parts[3]),
                }
            elif not current["tx"]:
                current["tx"] = {
                    "bytes": int(parts[0]),
                    "packets": int(parts[1]),
                    "errors": int(parts[2]),
                    "dropped": int(parts[3]),
                }

    if current:
        interfaces.append(current)

    return {"interfaces": interfaces}


def parse_lsblk(output: str) -> dict:
    """Parse lsblk output."""
    devices = []
    lines = output.splitlines()
    if not lines:
        return {"devices": devices}
    headers = lines[0].split()
    for line in lines[1:]:
        parts = line.split()
        dev: dict = {}
        for i, h in enumerate(headers):
            dev[h.lower()] = parts[i] if i < len(parts) else ""
        devices.append(dev)
    return {"devices": devices}


def parse_uptime(output: str) -> dict:
    """Parse uptime output."""
    m = re.search(r"load average:\s+([\d.]+),\s+([\d.]+),\s+([\d.]+)", output)
    if m:
        return {
            "load_1": float(m.group(1)),
            "load_5": float(m.group(2)),
            "load_15": float(m.group(3)),
        }
    return {}


def parse_lscpu(output: str) -> dict:
    """Parse lscpu output."""
    result: dict = {}
    for line in output.splitlines():
        if ":" in line:
            key, _, val = line.partition(":")
            result[key.strip()] = val.strip()
    return result


def parse_sensors(output: str) -> dict:
    """Parse lm-sensors output."""
    chips = []
    current_chip: Optional[dict] = None

    for line in output.splitlines():
        if not line.startswith(" ") and line.strip() and not line.startswith("Adapter"):
            if current_chip:
                chips.append(current_chip)
            current_chip = {"chip": line.strip(), "readings": []}
        elif current_chip and ":" in line:
            label, _, value = line.partition(":")
            current_chip["readings"].append({
                "label": label.strip(),
                "value": value.strip(),
            })

    if current_chip:
        chips.append(current_chip)

    return {"chips": chips}


def parse_ps_full(output: str) -> dict:
    """Parse ps aux output — top 20 by CPU."""
    processes = []
    lines = output.splitlines()
    for line in lines[1:21]:  # header + top 20
        parts = line.split(None, 10)
        if len(parts) >= 11:
            processes.append({
                "user": parts[0],
                "pid": parts[1],
                "cpu": parts[2],
                "mem": parts[3],
                "vsz": parts[4],
                "rss": parts[5],
                "stat": parts[7],
                "command": parts[10],
            })
    return {"processes": processes}


def parse_dmesg_errors(output: str) -> dict:
    """Parse dmesg errors."""
    errors = []
    for line in output.splitlines():
        line = line.strip()
        if line:
            errors.append(line)
    return {"errors": errors, "count": len(errors)}


def parse_netstat_stats(output: str) -> dict:
    """Extract key TCP/UDP stats from netstat -s."""
    stats: dict = {}
    for line in output.splitlines():
        line = line.strip()
        m = re.match(r"(\d+)\s+(.+)", line)
        if m:
            stats[m.group(2).strip()] = int(m.group(1))
    return stats


# ---------------------------------------------------------------------------
# Dispatcher
# ---------------------------------------------------------------------------

PARSER_MAP = {
    "iostat": parse_iostat,
    "mpstat": parse_mpstat,
    "vmstat": parse_vmstat,
    "vmstat_mem": parse_vmstat,
    "free": parse_free,
    "df": parse_df,
    "ss_all": parse_ss,
    "ip_link": parse_ip_link,
    "lsblk": parse_lsblk,
    "uptime": parse_uptime,
    "lscpu": parse_lscpu,
    "lscpu_detail": parse_lscpu,
    "sensors": parse_sensors,
    "ps_full": parse_ps_full,
    "ps_mem": parse_ps_full,
    "dmesg_errors": parse_dmesg_errors,
    "netstat_stats": parse_netstat_stats,
}


def parse_all(raw_data: Dict[str, dict]) -> Dict[str, Any]:
    """Parse all collected raw data using the appropriate parser."""
    parsed: dict = {}
    for key, data in raw_data.items():
        stdout = data.get("stdout", "")
        if not stdout.strip():
            continue
        parser = PARSER_MAP.get(key)
        if parser:
            try:
                parsed[key] = parser(stdout)
            except Exception as exc:
                logger.warning("Parser for '%s' failed: %s", key, exc)
                parsed[key] = {"parse_error": str(exc)}
        else:
            # No parser — store first 500 chars as raw text
            parsed[key] = {"raw": stdout[:500]}
    return parsed
