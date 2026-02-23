"""
collector.py — Runs diagnostic commands and collects raw output.
"""

import asyncio
import subprocess
import logging
from typing import Dict, List, Optional

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Command definitions by category
# ---------------------------------------------------------------------------

COMMANDS: Dict[str, List[dict]] = {
    "apps": [
        {"key": "lsof_all", "cmd": "lsof -n -P", "sudo": False, "timeout": 15},
        {"key": "journal_errors", "cmd": "journalctl -p err -n 50 --no-pager", "sudo": False, "timeout": 10},
        {"key": "ps_full", "cmd": "ps aux --sort=-%cpu", "sudo": False, "timeout": 10},
    ],
    "kernel": [
        {"key": "perf_stat", "cmd": "perf stat -a -- sleep 2", "sudo": True, "timeout": 15},
        {"key": "dmesg_errors", "cmd": "dmesg --level=err,warn -T", "sudo": False, "timeout": 10},
        {"key": "sysctl_all", "cmd": "sysctl -a", "sudo": False, "timeout": 10},
    ],
    "filesystem": [
        {"key": "df", "cmd": "df -hT", "sudo": False, "timeout": 10},
        {"key": "slabtop", "cmd": "slabtop -o -s c", "sudo": False, "timeout": 10},
        {"key": "findmnt", "cmd": "findmnt -D", "sudo": False, "timeout": 10},
    ],
    "block": [
        {"key": "lsblk", "cmd": "lsblk -o NAME,SIZE,TYPE,FSTYPE,MOUNTPOINT,UUID", "sudo": False, "timeout": 10},
        {"key": "iostat", "cmd": "iostat -x -z 1 3", "sudo": False, "timeout": 20},
        {"key": "iotop_batch", "cmd": "iotop -b -n 3 -d 1", "sudo": True, "timeout": 20},
        {"key": "smartctl_scan", "cmd": "smartctl --scan", "sudo": True, "timeout": 15},
    ],
    "network": [
        {"key": "ss_all", "cmd": "ss -tunap", "sudo": False, "timeout": 10},
        {"key": "ip_link", "cmd": "ip -s link", "sudo": False, "timeout": 10},
        {"key": "ip_route", "cmd": "ip route show", "sudo": False, "timeout": 10},
        {"key": "nstat", "cmd": "nstat -z", "sudo": False, "timeout": 10},
        {"key": "netstat_stats", "cmd": "netstat -s", "sudo": False, "timeout": 10},
    ],
    "cpu": [
        {"key": "mpstat", "cmd": "mpstat -P ALL 1 3", "sudo": False, "timeout": 20},
        {"key": "pidstat", "cmd": "pidstat -u 1 3", "sudo": False, "timeout": 20},
        {"key": "top_batch", "cmd": "top -b -n 2 -d 1", "sudo": False, "timeout": 15},
        {"key": "uptime", "cmd": "uptime", "sudo": False, "timeout": 5},
        {"key": "lscpu", "cmd": "lscpu", "sudo": False, "timeout": 5},
        {"key": "softirqs", "cmd": "cat /proc/softirqs", "sudo": False, "timeout": 5},
        {"key": "interrupts", "cmd": "cat /proc/interrupts", "sudo": False, "timeout": 5},
    ],
    "memory": [
        {"key": "free", "cmd": "free -h", "sudo": False, "timeout": 5},
        {"key": "vmstat", "cmd": "vmstat 1 5", "sudo": False, "timeout": 15},
        {"key": "vmstat_mem", "cmd": "vmstat -s", "sudo": False, "timeout": 5},
        {"key": "numastat", "cmd": "numastat", "sudo": False, "timeout": 5},
        {"key": "sar_mem", "cmd": "sar -r 1 3", "sudo": False, "timeout": 15},
        {"key": "ps_mem", "cmd": "ps aux --sort=-rss", "sudo": False, "timeout": 10},
    ],
    "hardware": [
        {"key": "lscpu_detail", "cmd": "lscpu -J", "sudo": False, "timeout": 5},
        {"key": "sensors", "cmd": "sensors", "sudo": False, "timeout": 5},
        {"key": "dmi", "cmd": "dmidecode -t system", "sudo": True, "timeout": 10},
        {"key": "lspci", "cmd": "lspci", "sudo": False, "timeout": 10},
    ],
}


def _run_command(key: str, cmd: str, use_sudo: bool, timeout: int) -> dict:
    """Synchronous command runner with timeout."""
    full_cmd = f"sudo {cmd}" if use_sudo else cmd
    result = {
        "key": key,
        "cmd": full_cmd,
        "stdout": "",
        "stderr": "",
        "returncode": -1,
        "error": None,
    }
    try:
        proc = subprocess.run(
            full_cmd,
            shell=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            timeout=timeout,
        )
        result["stdout"] = proc.stdout
        result["stderr"] = proc.stderr
        result["returncode"] = proc.returncode
    except subprocess.TimeoutExpired:
        result["error"] = f"Timeout after {timeout}s"
        logger.warning("Command '%s' timed out", key)
    except Exception as exc:
        result["error"] = str(exc)
        logger.error("Command '%s' failed: %s", key, exc)
    return result


class DataCollector:
    def __init__(self, progress_callback=None):
        self.progress_callback = progress_callback  # async callable(pct, msg)

    async def collect(self, categories: Optional[List[str]] = None) -> Dict[str, dict]:
        """
        Collects data from all (or selected) categories.
        Returns dict keyed by command key.
        """
        if categories is None:
            categories = list(COMMANDS.keys())

        all_cmds = []
        for cat in categories:
            for entry in COMMANDS.get(cat, []):
                all_cmds.append((cat, entry))

        raw_data: Dict[str, dict] = {}
        total = len(all_cmds)

        for idx, (cat, entry) in enumerate(all_cmds):
            key = entry["key"]
            cmd = entry["cmd"]
            sudo = entry.get("sudo", False)
            timeout = entry.get("timeout", 30)

            logger.info("[%d/%d] Collecting: %s", idx + 1, total, key)

            # Run in executor to avoid blocking the event loop
            loop = asyncio.get_event_loop()
            result = await loop.run_in_executor(
                None, _run_command, key, cmd, sudo, timeout
            )
            result["category"] = cat
            raw_data[key] = result

            if self.progress_callback:
                pct = int((idx + 1) / total * 100)
                await self.progress_callback(pct, f"Collected: {key}")

        return raw_data
