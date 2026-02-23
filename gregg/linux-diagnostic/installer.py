"""
installer.py — Automatic tool installation for Linux diagnostic system.
Detects distro and installs required utilities via the native package manager.
"""

import subprocess
import shutil
import platform
import logging
from typing import Tuple, List, Dict

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Package mapping per distro family
# ---------------------------------------------------------------------------

PACKAGES: Dict[str, List[str]] = {
    "debian": [
        "strace", "ltrace", "sysstat", "iotop", "fatrace",
        "nvme-cli", "iproute2", "ethtool", "tcpdump", "htop",
        "bpftrace", "lsof", "numactl", "smartmontools",
        "lm-sensors", "ipmitool", "dstat", "nicstat",
        "linux-tools-common", "trace-cmd", "lttng-tools", "babeltrace",
        "bcc-tools", "sysdig",
    ],
    "rhel": [
        "strace", "ltrace", "sysstat", "iotop",
        "nvme-cli", "iproute", "ethtool", "tcpdump", "htop",
        "bpftrace", "lsof", "numactl", "smartmontools",
        "lm_sensors", "ipmitool", "dstat",
        "perf", "trace-cmd",
        "bcc-tools", "bcc",
    ],
    "arch": [
        "strace", "ltrace", "sysstat", "iotop",
        "nvme-cli", "iproute2", "ethtool", "tcpdump", "htop",
        "bpftrace", "lsof", "numactl", "smartmontools",
        "lm_sensors", "ipmitool", "dstat",
        "perf", "trace-cmd", "bcc",
    ],
    "suse": [
        "strace", "ltrace", "sysstat", "iotop",
        "nvme-cli", "iproute2", "ethtool", "tcpdump", "htop",
        "lsof", "numactl", "smartmontools",
        "sensors", "ipmitool",
        "perf", "trace-cmd",
    ],
}

# CLI commands to verify after installation
TOOL_COMMANDS = [
    "strace", "ltrace", "iostat", "mpstat", "pidstat", "sar",
    "iotop", "lsof", "ss", "ip", "ethtool", "tcpdump",
    "htop", "numactl", "smartctl", "nvme", "lsblk",
    "free", "vmstat", "dstat", "perf",
    "sensors", "ipmitool",
]


def detect_distro() -> Tuple[str, str, List[str]]:
    """
    Returns (family, distro_id, base_install_cmd).
    family: 'debian' | 'rhel' | 'arch' | 'suse' | 'unknown'
    """
    try:
        info = platform.freedesktop_os_release()
    except AttributeError:
        # Python < 3.10 fallback
        info = _parse_os_release()

    distro_id = info.get("ID", "").lower()
    id_like = info.get("ID_LIKE", "").lower()

    if distro_id in ("ubuntu", "debian", "linuxmint", "pop") or "debian" in id_like:
        return "debian", distro_id, ["apt-get", "install", "-y"]
    if distro_id in ("rhel", "centos", "fedora", "rocky", "almalinux") or "rhel" in id_like or "fedora" in id_like:
        mgr = "dnf" if shutil.which("dnf") else "yum"
        return "rhel", distro_id, [mgr, "install", "-y"]
    if distro_id == "arch" or "arch" in id_like:
        return "arch", distro_id, ["pacman", "-S", "--noconfirm"]
    if distro_id in ("opensuse", "sles") or "suse" in id_like:
        return "suse", distro_id, ["zypper", "install", "-y"]

    return "unknown", distro_id, []


def _parse_os_release() -> dict:
    result = {}
    try:
        with open("/etc/os-release") as f:
            for line in f:
                line = line.strip()
                if "=" in line:
                    k, v = line.split("=", 1)
                    result[k] = v.strip('"')
    except FileNotFoundError:
        pass
    return result


def get_required_packages(family: str) -> List[str]:
    return PACKAGES.get(family, PACKAGES["debian"])


def check_tools() -> Dict[str, bool]:
    """Returns {tool: is_available} for all tracked CLI tools."""
    return {cmd: shutil.which(cmd) is not None for cmd in TOOL_COMMANDS}


def install_packages(package_list: List[str], install_cmd: List[str]) -> List[str]:
    """
    Runs the package manager to install the given packages.
    Returns list of log lines.
    """
    logs = []
    if not install_cmd:
        logs.append("ERROR: Unknown distro — cannot install packages automatically.")
        return logs

    cmd = ["sudo"] + install_cmd + package_list
    logs.append(f"Running: {' '.join(cmd)}")
    try:
        proc = subprocess.run(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            timeout=300,
        )
        logs.extend(proc.stdout.splitlines())
        if proc.returncode != 0:
            logs.append(f"WARNING: Package manager exited with code {proc.returncode}")
    except subprocess.TimeoutExpired:
        logs.append("ERROR: Package installation timed out after 300 seconds.")
    except Exception as exc:
        logs.append(f"ERROR: {exc}")
    return logs


def ensure_tools() -> Dict[str, object]:
    """
    Main entry point: checks tools, installs missing ones, returns status.
    Returns {
        'distro': str,
        'family': str,
        'missing_before': [...],
        'install_log': [...],
        'tools_status': {tool: bool},
    }
    """
    family, distro_id, install_cmd = detect_distro()
    tools_status = check_tools()
    missing = [t for t, ok in tools_status.items() if not ok]

    install_log = []
    if missing:
        packages = get_required_packages(family)
        install_log = install_packages(packages, install_cmd)
        # Re-check after installation
        tools_status = check_tools()
    else:
        install_log = ["All required tools are already installed."]

    return {
        "distro": distro_id,
        "family": family,
        "missing_before": missing,
        "install_log": install_log,
        "tools_status": tools_status,
    }
