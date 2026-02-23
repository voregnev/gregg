"""
executor.py — Safe execution of remediation commands.
"""

import subprocess
import shlex
import logging
import re
from datetime import datetime
from pathlib import Path
from typing import Tuple

logger = logging.getLogger(__name__)

LOG_FILE = "executed_commands.log"

# Whitelist of allowed command prefixes (base commands)
ALLOWED_COMMANDS = {
    "sysctl", "systemctl", "service", "echo",
    "df", "free", "top", "iostat", "mpstat", "pidstat", "sar",
    "ss", "ip", "ethtool", "netstat", "nstat",
    "iotop", "lsof", "lsblk", "smartctl", "nvme",
    "du", "find", "ls", "cat", "tail", "head", "grep",
    "journalctl", "dmesg", "perf", "strace", "ltrace",
    "vmstat", "numastat", "sensors", "ipmitool",
    "ps", "kill", "killall", "nice", "renice",
    "sync", "blockdev", "hdparm", "tune2fs",
    "swapoff", "swapon", "ulimit",
    "apt-get", "apt", "yum", "dnf", "pacman", "zypper",
}

# Dangerous patterns to reject
DANGEROUS_PATTERNS = [
    r"rm\s+-rf",
    r"mkfs",
    r"dd\s+if=",
    r">\s*/dev/",
    r"chmod\s+777",
    r":\(\)\{",       # fork bomb
    r"curl.*\|\s*sh",
    r"wget.*\|\s*sh",
    r"base64.*decode",
]


def validate_command(cmd: str) -> Tuple[bool, str]:
    """
    Returns (is_safe, reason).
    Checks whitelist and dangerous patterns.
    """
    # Check dangerous patterns first
    for pattern in DANGEROUS_PATTERNS:
        if re.search(pattern, cmd, re.IGNORECASE):
            return False, f"Command matches dangerous pattern: {pattern}"

    # Strip sudo prefix for whitelist check
    stripped = cmd.strip()
    if stripped.startswith("sudo "):
        stripped = stripped[5:].strip()

    # Get base command
    try:
        parts = shlex.split(stripped)
    except ValueError as e:
        return False, f"Cannot parse command: {e}"

    if not parts:
        return False, "Empty command"

    base_cmd = Path(parts[0]).name  # handle /usr/bin/sysctl → sysctl
    if base_cmd not in ALLOWED_COMMANDS:
        return False, f"Command '{base_cmd}' is not in the allowed list"

    return True, "OK"


def execute_command(cmd: str, use_sudo: bool = False, timeout: int = 60) -> dict:
    """
    Execute a command safely.
    Returns {stdout, stderr, returncode, error}.
    """
    is_safe, reason = validate_command(cmd)
    if not is_safe:
        _log_command(cmd, blocked=True, reason=reason)
        return {
            "stdout": "",
            "stderr": f"BLOCKED: {reason}",
            "returncode": -1,
            "error": reason,
        }

    full_cmd = f"sudo {cmd}" if use_sudo and not cmd.strip().startswith("sudo") else cmd
    _log_command(full_cmd, blocked=False)

    try:
        # Run without shell to avoid injection (args from validated command only)
        parts = shlex.split(full_cmd)
        proc = subprocess.run(
            parts,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            timeout=timeout,
        )
        return {
            "stdout": proc.stdout or "",
            "stderr": proc.stderr or "",
            "returncode": proc.returncode,
            "error": None,
        }
    except subprocess.TimeoutExpired:
        return {"stdout": "", "stderr": "", "returncode": -1, "error": f"Timed out after {timeout}s"}
    except Exception as exc:
        return {"stdout": "", "stderr": str(exc), "returncode": -1, "error": str(exc)}


def _log_command(cmd: str, blocked: bool, reason: str = ""):
    timestamp = datetime.now().isoformat()
    status = "BLOCKED" if blocked else "EXECUTED"
    line = f"[{timestamp}] {status}: {cmd}"
    if reason:
        line += f" | Reason: {reason}"
    logger.info(line)
    try:
        with open(LOG_FILE, "a") as f:
            f.write(line + "\n")
    except Exception:
        pass
