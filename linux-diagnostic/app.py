"""
app.py — FastAPI backend for Linux Diagnostic System.
"""

import asyncio
import uuid
import logging
import json
from datetime import datetime
from pathlib import Path
from typing import Optional

import yaml
from fastapi import FastAPI, BackgroundTasks, HTTPException, Depends, Header
from fastapi.staticfiles import StaticFiles
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

from collector import DataCollector
from parsers import parse_all
from analyzer import run_analysis
from executor import execute_command, validate_command
from installer import ensure_tools

# ---------------------------------------------------------------------------
# Logging
# ---------------------------------------------------------------------------
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("app")

# ---------------------------------------------------------------------------
# Config (loaded at startup; server runs on localhost only)
# ---------------------------------------------------------------------------
def _load_app_config() -> dict:
    try:
        with open("config.yaml") as f:
            return yaml.safe_load(f) or {}
    except Exception:
        return {}

CONFIG = _load_app_config()
SERVER = CONFIG.get("server", {})
SECURITY = CONFIG.get("security", {})
_HOST = SERVER.get("host", "127.0.0.1")
_PORT = SERVER.get("port", 8000)
_LOCALHOST_ORIGINS = [
    f"http://127.0.0.1:{_PORT}",
    f"http://localhost:{_PORT}",
]

# ---------------------------------------------------------------------------
# App
# ---------------------------------------------------------------------------
app = FastAPI(title="Linux Diagnostic System", version="1.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=_LOCALHOST_ORIGINS,
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type", "X-API-Token"],
)

def require_privileged_api(x_api_token: Optional[str] = Header(None, alias="X-API-Token")):
    """Require valid API token for /execute and /install when security.api_token is set."""
    token = SECURITY.get("api_token") or ""
    if not token:
        return
    if not x_api_token or x_api_token != token:
        raise HTTPException(status_code=403, detail="Invalid or missing X-API-Token")

# In-memory task store
tasks: dict = {}

# ---------------------------------------------------------------------------
# Pydantic models
# ---------------------------------------------------------------------------

class ExecuteRequest(BaseModel):
    cmd: str
    sudo: bool = False
    confirmed: bool = False


class AnalyzeRequest(BaseModel):
    categories: Optional[list] = None


# ---------------------------------------------------------------------------
# Background task
# ---------------------------------------------------------------------------

async def run_diagnostic(task_id: str, categories: Optional[list] = None):
    tasks[task_id]["status"] = "running"
    tasks[task_id]["progress"] = 0
    tasks[task_id]["message"] = "Starting collection..."

    try:
        async def progress_cb(pct: int, msg: str):
            tasks[task_id]["progress"] = pct
            tasks[task_id]["message"] = msg

        collector = DataCollector(progress_callback=progress_cb)
        raw_data = await collector.collect(categories=categories)

        tasks[task_id]["message"] = "Parsing outputs..."
        tasks[task_id]["progress"] = 80
        parsed = parse_all(raw_data)

        tasks[task_id]["message"] = "Analyzing metrics..."
        tasks[task_id]["progress"] = 90
        analysis = await run_analysis(parsed, raw_data)

        # Store result
        tasks[task_id]["result"] = {
            "task_id": task_id,
            "timestamp": datetime.now().isoformat(),
            "metrics": parsed,
            "raw_keys": list(raw_data.keys()),
            "issues": analysis["issues"],
            "recommendations": analysis["recommendations"],
            "summary": analysis["summary"],
        }

        # Persist to disk
        _save_result(task_id, tasks[task_id]["result"])

        tasks[task_id]["status"] = "done"
        tasks[task_id]["progress"] = 100
        tasks[task_id]["message"] = "Analysis complete"

    except Exception as exc:
        logger.exception("Diagnostic task %s failed", task_id)
        tasks[task_id]["status"] = "error"
        tasks[task_id]["message"] = str(exc)


def _save_result(task_id: str, result: dict):
    """Persist result to a JSON file for history."""
    history_dir = Path("history")
    history_dir.mkdir(exist_ok=True)
    path = history_dir / f"{task_id}.json"
    with open(path, "w") as f:
        json.dump(result, f, ensure_ascii=False, indent=2)


def _load_history() -> list:
    history_dir = Path("history")
    if not history_dir.exists():
        return []
    entries = []
    for path in sorted(history_dir.glob("*.json"), reverse=True)[:20]:
        try:
            with open(path) as f:
                data = json.load(f)
            entries.append({
                "task_id": data["task_id"],
                "timestamp": data["timestamp"],
                "issue_count": len(data.get("issues", [])),
                "summary": data.get("summary", {}),
            })
        except Exception:
            pass
    return entries


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------

@app.get("/", response_class=HTMLResponse)
async def index():
    html_path = Path("static/index.html")
    if html_path.exists():
        return html_path.read_text(encoding="utf-8")
    return HTMLResponse("<h1>Linux Diagnostic System</h1><p>Static files not found.</p>")


@app.post("/analyze")
async def start_analysis(request: AnalyzeRequest, background_tasks: BackgroundTasks):
    task_id = str(uuid.uuid4())
    tasks[task_id] = {
        "task_id": task_id,
        "status": "pending",
        "progress": 0,
        "message": "Queued",
        "result": None,
    }
    background_tasks.add_task(run_diagnostic, task_id, request.categories)
    return {"task_id": task_id, "status": "started"}


@app.get("/status/{task_id}")
async def get_status(task_id: str):
    task = tasks.get(task_id)
    if not task:
        raise HTTPException(status_code=404, detail="Task not found")
    return {
        "task_id": task_id,
        "status": task["status"],
        "progress": task["progress"],
        "message": task["message"],
    }


@app.get("/results/{task_id}")
async def get_results(task_id: str):
    task = tasks.get(task_id)
    if not task:
        # Try loading from history
        path = Path("history") / f"{task_id}.json"
        if path.exists():
            with open(path) as f:
                return json.load(f)
        raise HTTPException(status_code=404, detail="Task not found")
    if task["status"] != "done":
        raise HTTPException(status_code=202, detail="Task not complete yet")
    return task["result"]


@app.post("/execute")
async def execute_cmd(
    request: ExecuteRequest,
    _auth: None = Depends(require_privileged_api),
):
    if not SECURITY.get("allow_execute", True):
        raise HTTPException(status_code=403, detail="Execute endpoint is disabled in config")
    is_safe, reason = validate_command(request.cmd)
    if not is_safe:
        raise HTTPException(status_code=400, detail=f"Command blocked: {reason}")

    if not request.confirmed:
        return {
            "confirmation_required": True,
            "message": f"This will execute: `{request.cmd}`. Proceed?",
        }

    result = execute_command(request.cmd, use_sudo=request.sudo)
    return result


@app.get("/history")
async def get_history():
    return _load_history()


@app.post("/install")
async def install_tools_endpoint(_auth: None = Depends(require_privileged_api)):
    """Install required diagnostic tools."""
    if not SECURITY.get("allow_install", True):
        raise HTTPException(status_code=403, detail="Install endpoint is disabled in config")
    result = ensure_tools()
    return result


@app.get("/health")
async def health():
    return {"status": "ok", "timestamp": datetime.now().isoformat()}


# ---------------------------------------------------------------------------
# Mount static files and run
# ---------------------------------------------------------------------------

static_dir = Path("static")
static_dir.mkdir(exist_ok=True)
app.mount("/static", StaticFiles(directory="static"), name="static")


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(
        "app:app",
        host=SERVER.get("host", "127.0.0.1"),
        port=SERVER.get("port", 8000),
        reload=False,
        log_level="info",
    )
