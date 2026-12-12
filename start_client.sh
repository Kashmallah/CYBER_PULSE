#!/usr/bin/env bash
# ======================================================================
# CYBER PULSE Client Node Launcher (Linux / Kali / Ubuntu)
# Zero-Touch Autonomous Runtime & Dependency Bootstrap
# ======================================================================
set -e

DIR="$( cd "$( dirname "${BASH_SOURCE[0]}" )" >/dev/null 2>&1 && pwd )"
cd "$DIR"

# 1. Verify Host Python
if ! command -v python3 &>/dev/null; then
    echo "[!] python3 not found. Attempting package manager installation..."
    if command -v apt-get &>/dev/null; then
        sudo apt-get update && sudo apt-get install -y python3 python3-pip python3-venv
    elif command -v dnf &>/dev/null; then
        sudo dnf install -y python3 python3-pip
    fi
fi

# 2. Initialize Dedicated Virtual Environment (.venv)
VENV_DIR="$DIR/.venv"
VENV_PY="$VENV_DIR/bin/python3"
if [ ! -f "$VENV_PY" ]; then
    echo "[*] Initializing dedicated client virtual environment (.venv)..."
    python3 -m venv "$VENV_DIR" || python3 -m venv --without-pip "$VENV_DIR" || true
    if [ ! -f "$VENV_PY" ]; then
        VENV_PY="python3"
    fi
fi

# 3. Automated Dependency Verification & Installation
if [ -f "$DIR/client_bootstrap.py" ]; then
    "$VENV_PY" "$DIR/client_bootstrap.py" || true
fi

# 4. SOC Master Discovery
CLIENT_ID="${1:-kali-sec-01}"
OS_TYPE="${2:-kali}"
DETECTED_HOST="$("$VENV_PY" -c "from client_server import discover_soc_server; print(discover_soc_server().split('://')[-1].split(':')[0])" 2>/dev/null || echo 127.0.0.1)"
[ -z "$DETECTED_HOST" ] && DETECTED_HOST="127.0.0.1"
SERVER_WS="${3:-ws://${DETECTED_HOST}:8000/ws/agent}"

# 5. Startup Auto-Update Check
if [ -f "$DIR/client_autoupdate.py" ]; then
    "$VENV_PY" "$DIR/client_autoupdate.py" --target_dir "$DIR" --server_host "$DETECTED_HOST" || true
fi

echo "======================================================================"
echo "          CYBER PULSE ENDPOINT CLIENT ENCLAVE v2.3 (POSIX)"
echo "======================================================================"
echo " Node Identifier:   $CLIENT_ID"
echo " OS Architecture:   $OS_TYPE"
echo " SOC Master Server: $SERVER_WS"
echo " Python Runtime:    $VENV_PY"
echo "======================================================================"

# Clean up any previous listener on 9099
fuser -k 9099/tcp 2>/dev/null || true

echo "[1/2] Starting Local Sniffer Daemon in STANDBY (Port 9099)..."
"$VENV_PY" client_sniffer.py --client_id "$CLIENT_ID" --os_type "$OS_TYPE" --server_ws "$SERVER_WS" &
SNIFFER_PID=$!

echo "[2/2] Starting Standalone Client Dashboard UI (Port 5174)..."
"$VENV_PY" client_server.py 5174 &
SERVER_PID=$!

sleep 2
echo "Client Enclave HUD Dashboard running at: http://localhost:5174/client"

# Try opening in browser if DISPLAY is set
if [ -n "$DISPLAY" ]; then
    if command -v xdg-open &>/dev/null; then
        xdg-open "http://localhost:5174/client" &>/dev/null &
    fi
fi

trap "kill $SNIFFER_PID $SERVER_PID 2>/dev/null || true" EXIT
wait
