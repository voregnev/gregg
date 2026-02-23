"""
analyzer.py — Threshold-based and LLM analysis of collected metrics.
"""

import os
import re
import json
import logging
import httpx
import yaml
from pathlib import Path
from typing import Dict, Any, List, Optional

logger = logging.getLogger(__name__)


def load_thresholds(path: str = "thresholds.yaml") -> dict:
    try:
        with open(path) as f:
            return yaml.safe_load(f)
    except Exception:
        return {}


def load_config(path: str = "config.yaml") -> dict:
    try:
        with open(path) as f:
            return yaml.safe_load(f)
    except Exception:
        return {}


# ---------------------------------------------------------------------------
# Threshold analysis
# ---------------------------------------------------------------------------

def analyze_thresholds(parsed: Dict[str, Any], thresholds: dict) -> List[dict]:
    """
    Compare parsed metrics to thresholds.
    Returns list of issue dicts: {type, severity, description, details, category}.
    """
    issues = []
    thr_cpu = thresholds.get("cpu", {})
    thr_io = thresholds.get("iostat", {})
    thr_mem = thresholds.get("memory", {})
    thr_net = thresholds.get("network", {})
    thr_load = thresholds.get("load", {})

    # --- CPU ---
    mpstat_data = parsed.get("mpstat", {}).get("cpus", [])
    for cpu in mpstat_data:
        if cpu.get("cpu") != "all":
            continue
        iowait = cpu.get("%iowait", cpu.get("iowait", 0)) or 0
        usr = cpu.get("%usr", cpu.get("usr", 0)) or 0
        sys_pct = cpu.get("%sys", cpu.get("sys", 0)) or 0
        idle = cpu.get("%idle", cpu.get("idle", 100)) or 100

        if iowait > thr_cpu.get("iowait", 20):
            issues.append({
                "type": "threshold", "severity": "warning", "category": "cpu",
                "description": "High CPU I/O wait",
                "details": f"iowait={iowait:.1f}% (threshold {thr_cpu.get('iowait', 20)}%)",
            })
        if usr > thr_cpu.get("usr", 80):
            issues.append({
                "type": "threshold", "severity": "warning", "category": "cpu",
                "description": "High CPU user-space usage",
                "details": f"usr={usr:.1f}% (threshold {thr_cpu.get('usr', 80)}%)",
            })
        if sys_pct > thr_cpu.get("sys", 40):
            issues.append({
                "type": "threshold", "severity": "warning", "category": "cpu",
                "description": "High CPU kernel-space usage",
                "details": f"sys={sys_pct:.1f}% (threshold {thr_cpu.get('sys', 40)}%)",
            })
        if idle < thr_cpu.get("idle_min", 10):
            issues.append({
                "type": "threshold", "severity": "critical", "category": "cpu",
                "description": "CPU nearly saturated",
                "details": f"idle={idle:.1f}% (threshold min {thr_cpu.get('idle_min', 10)}%)",
            })

    # --- Load average ---
    uptime_data = parsed.get("uptime", {})
    lscpu_data = parsed.get("lscpu", {})
    try:
        ncpus = int(lscpu_data.get("CPU(s)", lscpu_data.get("CPU(s):  ", 1)))
    except (ValueError, TypeError):
        ncpus = 1
    load1 = uptime_data.get("load_1", 0)
    per_cpu_threshold = thr_load.get("per_cpu", 1.5)
    if load1 > ncpus * per_cpu_threshold:
        issues.append({
            "type": "threshold", "severity": "warning", "category": "cpu",
            "description": "High load average",
            "details": f"load1={load1} on {ncpus} CPUs (threshold {ncpus * per_cpu_threshold:.1f})",
        })

    # --- Disk I/O ---
    io_devices = parsed.get("iostat", {}).get("devices", [])
    for dev in io_devices:
        util = dev.get("%util", dev.get("util", 0)) or 0
        await_val = dev.get("await", dev.get("r_await", 0)) or 0
        name = dev.get("device", "?")
        if util > thr_io.get("util", 80):
            issues.append({
                "type": "threshold", "severity": "critical" if util > 95 else "warning",
                "category": "block",
                "description": f"High disk utilization: {name}",
                "details": f"util={util:.1f}% (threshold {thr_io.get('util', 80)}%)",
            })
        if await_val > thr_io.get("await", 20):
            issues.append({
                "type": "threshold", "severity": "warning", "category": "block",
                "description": f"High disk latency: {name}",
                "details": f"await={await_val:.1f}ms (threshold {thr_io.get('await', 20)}ms)",
            })

    # --- Memory ---
    vmstat_rows = parsed.get("vmstat", {}).get("rows", [])
    if vmstat_rows:
        last = vmstat_rows[-1]
        si = last.get("si", 0) or 0
        so = last.get("so", 0) or 0
        if si > thr_mem.get("si", 10) or so > thr_mem.get("so", 10):
            issues.append({
                "type": "threshold", "severity": "critical", "category": "memory",
                "description": "Active swap I/O detected",
                "details": f"si={si} pages/s, so={so} pages/s",
            })

    # --- Disk space ---
    filesystems = parsed.get("df", {}).get("filesystems", [])
    for fs in filesystems:
        try:
            pct = int(fs.get("use_pct", "0").replace("%", ""))
        except ValueError:
            pct = 0
        if pct >= 90:
            issues.append({
                "type": "threshold", "severity": "critical" if pct >= 95 else "warning",
                "category": "filesystem",
                "description": f"Disk space critical: {fs.get('mounted_on', '?')}",
                "details": f"Used {pct}% on {fs.get('filesystem', '?')}",
            })

    # --- Network errors ---
    interfaces = parsed.get("ip_link", {}).get("interfaces", [])
    for iface in interfaces:
        rx_err = iface.get("rx", {}).get("errors", 0) or 0
        tx_err = iface.get("tx", {}).get("errors", 0) or 0
        if rx_err + tx_err > thr_net.get("errors", 100):
            issues.append({
                "type": "threshold", "severity": "warning", "category": "network",
                "description": f"Network errors on {iface.get('name', '?')}",
                "details": f"rx_errors={rx_err}, tx_errors={tx_err}",
            })

    # --- Kernel errors ---
    dmesg = parsed.get("dmesg_errors", {})
    if dmesg.get("count", 0) > 0:
        issues.append({
            "type": "threshold", "severity": "info", "category": "kernel",
            "description": "Kernel messages with errors/warnings",
            "details": f"{dmesg['count']} messages in dmesg",
        })

    return issues


# ---------------------------------------------------------------------------
# Metrics → human readable summary
# ---------------------------------------------------------------------------

def metrics_to_text(parsed: Dict[str, Any]) -> str:
    lines = []

    uptime = parsed.get("uptime", {})
    if uptime:
        lines.append(f"Load average: {uptime.get('load_1')}/{uptime.get('load_5')}/{uptime.get('load_15')} (1/5/15 min)")

    mem = parsed.get("free", {})
    if mem:
        m = mem.get("mem", {})
        s = mem.get("swap", {})
        lines.append(f"Memory: total={m.get('total')}, used={m.get('used')}, available={m.get('available')}")
        lines.append(f"Swap: total={s.get('total')}, used={s.get('used')}")

    cpus = parsed.get("mpstat", {}).get("cpus", [])
    for c in cpus:
        if c.get("cpu") == "all":
            lines.append(
                f"CPU all: usr={c.get('%usr') or c.get('usr')}% "
                f"sys={c.get('%sys') or c.get('sys')}% "
                f"iowait={c.get('%iowait') or c.get('iowait')}% "
                f"idle={c.get('%idle') or c.get('idle')}%"
            )

    for dev in parsed.get("iostat", {}).get("devices", []):
        lines.append(
            f"Disk {dev.get('device')}: util={dev.get('%util')}%, "
            f"await={dev.get('await')}ms, r/s={dev.get('r/s')}, w/s={dev.get('w/s')}"
        )

    for fs in parsed.get("df", {}).get("filesystems", []):
        lines.append(f"FS {fs.get('mounted_on')}: {fs.get('use_pct')}% used ({fs.get('used')}/{fs.get('size')})")

    ss = parsed.get("ss_all", {})
    if ss:
        lines.append(f"Network connections: {ss.get('total')} total, states: {ss.get('state_counts')}")

    return "\n".join(lines)


# ---------------------------------------------------------------------------
# LLM analysis
# ---------------------------------------------------------------------------

async def analyze_with_llm(
    parsed: Dict[str, Any],
    raw_data: Dict[str, dict],
    config: dict,
) -> List[dict]:
    """Call LLM and return list of recommendation dicts."""
    llm_cfg = config.get("llm", {})
    if not llm_cfg.get("enabled", False):
        return []

    metrics_text = metrics_to_text(parsed)
    raw_snippet = ""
    for key in ["dmesg_errors", "ps_full", "ss_all"]:
        if key in raw_data:
            raw_snippet += f"\n--- {key} ---\n{raw_data[key].get('stdout', '')[:800]}"

    prompt = f"""You are a Linux performance expert. Analyze the following system metrics and identify bottlenecks.

METRICS SUMMARY:
{metrics_text}

RAW DATA SNIPPETS:
{raw_snippet[:2000]}

Respond ONLY with a JSON array. Each element must have:
- "problem": short description
- "cause": likely cause
- "suggestion": what to do
- "commands": list of shell commands to fix/investigate
- "severity": "info" | "warning" | "critical"

Example:
[{{"problem": "High disk utilization on sda", "cause": "Write-heavy workload", "suggestion": "Check which process writes most", "commands": ["sudo iotop -a"], "severity": "warning"}}]
"""

    provider = llm_cfg.get("provider", "openai")
    recommendations = []

    try:
        async with httpx.AsyncClient(timeout=60.0) as client:
            if provider == "openai":
                api_key = llm_cfg.get("api_key", os.environ.get("OPENAI_API_KEY", ""))
                response = await client.post(
                    "https://api.openai.com/v1/chat/completions",
                    headers={"Authorization": f"Bearer {api_key}"},
                    json={
                        "model": llm_cfg.get("model", "gpt-3.5-turbo"),
                        "messages": [{"role": "user", "content": prompt}],
                        "temperature": 0.2,
                    },
                )
                response.raise_for_status()
                content = response.json()["choices"][0]["message"]["content"]

            elif provider == "ollama":
                response = await client.post(
                    f"{llm_cfg.get('ollama_url', 'http://localhost:11434')}/api/generate",
                    json={
                        "model": llm_cfg.get("ollama_model", "llama3"),
                        "prompt": prompt,
                        "stream": False,
                    },
                )
                response.raise_for_status()
                content = response.json().get("response", "")
            else:
                logger.warning("Unknown LLM provider: %s", provider)
                return []

        # Extract JSON from response
        json_match = re.search(r"\[.*\]", content, re.DOTALL)
        if json_match:
            recommendations = json.loads(json_match.group())
        else:
            recommendations = [{"problem": "LLM analysis", "cause": "See details", "suggestion": content, "commands": [], "severity": "info"}]

    except Exception as exc:
        logger.error("LLM analysis failed: %s", exc)
        return [{"problem": "LLM unavailable", "cause": str(exc), "suggestion": "Check LLM config", "commands": [], "severity": "info"}]

    return recommendations


# ---------------------------------------------------------------------------
# Master analysis function
# ---------------------------------------------------------------------------

async def run_analysis(
    parsed: Dict[str, Any],
    raw_data: Dict[str, dict],
    thresholds_path: str = "thresholds.yaml",
    config_path: str = "config.yaml",
) -> dict:
    thresholds = load_thresholds(thresholds_path)
    config = load_config(config_path)

    issues = analyze_thresholds(parsed, thresholds)

    llm_recs = await analyze_with_llm(parsed, raw_data, config)

    # Build recommendations from threshold issues
    threshold_recs = []
    for issue in issues:
        rec = {
            "problem": issue["description"],
            "cause": issue["details"],
            "suggestion": _suggest_fix(issue),
            "commands": _suggest_commands(issue),
            "severity": issue["severity"],
            "source": "threshold",
        }
        threshold_recs.append(rec)

    for rec in llm_recs:
        rec["source"] = "llm"

    return {
        "issues": issues,
        "recommendations": threshold_recs + llm_recs,
        "summary": _build_summary(issues),
    }


def _suggest_fix(issue: dict) -> str:
    cat = issue.get("category", "")
    desc = issue.get("description", "").lower()
    if "iowait" in desc:
        return "Identify the process causing I/O with iotop, check disk health with smartctl"
    if "disk util" in desc:
        return "Check workload with iostat, consider SSD/NVMe upgrade or I/O scheduler tuning"
    if "disk latency" in desc:
        return "Check disk health, consider tuning queue depth or upgrading storage"
    if "swap" in desc:
        return "Add RAM or reduce memory pressure; adjust vm.swappiness"
    if "disk space" in desc:
        return "Free up disk space: remove old logs, archives, unused packages"
    if "cpu" in desc:
        return "Profile with perf top, identify hot processes with pidstat"
    if "network" in desc:
        return "Check interface with ethtool, review firewall rules and driver"
    if "load" in desc:
        return "Identify top consumers with top/htop, check for runaway processes"
    return "Investigate further with the relevant diagnostic tools"


def _suggest_commands(issue: dict) -> List[str]:
    cat = issue.get("category", "")
    desc = issue.get("description", "").lower()
    if "iowait" in desc or "disk util" in desc or "disk latency" in desc:
        return ["sudo iotop -a -o", "iostat -x -z 1 5"]
    if "swap" in desc:
        return ["vmstat 1 10", "sudo sysctl -w vm.swappiness=10"]
    if "disk space" in desc:
        return ["df -hT", "du -sh /var/log/* | sort -rh | head -20"]
    if "cpu" in desc or "load" in desc:
        return ["pidstat -u 1 5", "perf top -g"]
    if "network" in desc:
        return ["ethtool eth0", "ss -tunap"]
    if "kernel" in desc:
        return ["dmesg --level=err,warn -T"]
    return []


def _build_summary(issues: List[dict]) -> dict:
    categories = {}
    for issue in issues:
        cat = issue.get("category", "other")
        sev = issue.get("severity", "info")
        if cat not in categories:
            categories[cat] = "ok"
        if sev == "critical":
            categories[cat] = "critical"
        elif sev == "warning" and categories[cat] != "critical":
            categories[cat] = "warning"

    all_cats = ["apps", "kernel", "filesystem", "block", "network", "cpu", "memory", "hardware"]
    for cat in all_cats:
        if cat not in categories:
            categories[cat] = "ok"

    return categories
