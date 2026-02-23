#!/bin/bash
# ============================================================
# Linux Diagnostic System — Installation Script
# ============================================================
set -e

REPO_DIR="$(cd "$(dirname "$0")" && pwd)"
VENV_DIR="$REPO_DIR/venv"
PYTHON="python3"

echo ""
echo "======================================"
echo "  Linux Diagnostic System — Install"
echo "======================================"
echo ""

# Check Python
if ! command -v "$PYTHON" &>/dev/null; then
  echo "[ERROR] python3 not found. Please install Python 3.9+."
  exit 1
fi

PY_VER=$("$PYTHON" -c "import sys; print(sys.version_info.minor)")
if [ "$PY_VER" -lt 9 ]; then
  echo "[ERROR] Python 3.9+ required. Found: $("$PYTHON" --version)"
  exit 1
fi

echo "[OK] Python: $("$PYTHON" --version)"

# Create virtual environment
if [ ! -d "$VENV_DIR" ]; then
  echo "[*] Creating virtual environment..."
  "$PYTHON" -m venv "$VENV_DIR"
fi

# Activate venv
source "$VENV_DIR/bin/activate"

# Install Python dependencies
echo "[*] Installing Python dependencies..."
pip install --quiet --upgrade pip
pip install --quiet -r "$REPO_DIR/requirements.txt"

echo ""
echo "[OK] Python dependencies installed."
echo ""

# Create necessary directories
mkdir -p "$REPO_DIR/history"
mkdir -p "$REPO_DIR/static"

echo "======================================"
echo "  Installation complete!"
echo "======================================"
echo ""
echo "To start the server:"
echo "  cd $REPO_DIR"
echo "  source venv/bin/activate"
echo "  python app.py"
echo ""
echo "Then open: http://127.0.0.1:8000"
echo ""
echo "Optional: install Linux diagnostic tools via the web UI"
echo "  or run: python -c 'from installer import ensure_tools; ensure_tools()'"
echo ""
