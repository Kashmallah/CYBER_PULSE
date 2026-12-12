#!/usr/bin/env bash
# ======================================================================
# CYBER PULSE Client Enclave - Automated Linux (Kali / Ubuntu) Installer
# Usage: curl -sSL http://<SERVER_IP>:8000/install.sh | bash
# ======================================================================
set -e

SERVER_IP="${SERVER_IP:-127.0.0.1}"
SERVER_PORT="${SERVER_PORT:-8000}"
SERVER_HTTP="http://${SERVER_IP}:${SERVER_PORT}"
CLIENT_ID="${CLIENT_ID:-}"
OS_TYPE="linux"

# Detect Kali vs Ubuntu vs Generic Debian
if [ -f /etc/os-release ]; then
    . /etc/os-release
    if [[ "$ID" =~ "kali" ]] || [[ "$ID_LIKE" =~ "kali" ]]; then
        OS_TYPE="kali"
        DEFAULT_ID="kali-sec-01"
    elif [[ "$ID" =~ "ubuntu" ]] || [[ "$ID_LIKE" =~ "ubuntu" ]]; then
        OS_TYPE="ubuntu"
        DEFAULT_ID="ubuntu-srv-01"
    else
        OS_TYPE="linux"
        DEFAULT_ID="linux-node-01"
    fi
else
    DEFAULT_ID="linux-node-01"
fi

if [ -z "$CLIENT_ID" ]; then
    CLIENT_ID="$DEFAULT_ID"
fi

INSTALL_DIR="$HOME/.cyberpulse/client_enclave"
ZIP_URL="${SERVER_HTTP}/download/client_enclave.zip"

echo "======================================================================"
echo "       CYBER PULSE AUTOMATED LINUX CLIENT NODE DEPLOYMENT"
echo "======================================================================"
echo " Detected OS:       $OS_TYPE ($PRETTY_NAME)"
echo " Target SOC Master: $SERVER_HTTP"
echo " Node Identifier:   $CLIENT_ID"
echo " Install Location:  $INSTALL_DIR"
echo "======================================================================"

# 1. Install prerequisites (Python 3, venv, curl, unzip, libpcap)
echo "[1/5] Checking system prerequisites..."
if ! command -v python3 >/dev/null 2>&1; then
    echo "Installing Python 3 and build tools..."
    sudo apt-get update -qq && sudo apt-get install -y -qq python3 python3-pip python3-venv curl unzip libpcap-dev
fi

# Ensure python3-venv is present
if ! python3 -m venv --help >/dev/null 2>&1; then
    echo "Installing python3-venv..."
    sudo apt-get update -qq && sudo apt-get install -y -qq python3-venv libpcap-dev
fi

# 2. Prepare Directory & Download Enclave Archive
echo "[2/5] Downloading Client Enclave package from SOC Master..."
mkdir -p "$INSTALL_DIR"
TMP_ZIP="/tmp/cyberpulse_client_enclave.zip"
curl -sSL -o "$TMP_ZIP" "$ZIP_URL"

echo "[3/5] Extracting Enclave Core, Neural Models & Static Assets..."
unzip -q -o "$TMP_ZIP" -d "$INSTALL_DIR"
rm -f "$TMP_ZIP"

# 3. Virtual Environment & Dependencies
echo "[4/5] Initializing dedicated virtual environment (.venv)..."
VENV_DIR="$INSTALL_DIR/.venv"
if [ ! -d "$VENV_DIR" ]; then
    python3 -m venv "$VENV_DIR"
fi
VENV_PY="$VENV_DIR/bin/python3"

echo "      Verifying and installing PyTorch CPU inference runtime..."
$VENV_PY -m pip install --upgrade pip --quiet
$VENV_PY -m pip install torch --index-url https://download.pytorch.org/whl/cpu --quiet
if [ -f "$INSTALL_DIR/requirements.txt" ]; then
    $VENV_PY -m pip install -r "$INSTALL_DIR/requirements.txt" --quiet
fi
$VENV_PY -m pip install psutil websockets joblib numpy scapy --quiet 2>/dev/null || true

# 4. Create Configured Startup Script
echo "[5/5] Creating configured Linux launch script 'start_client.sh'..."
cat << 'EOF_LAUNCH' > "$INSTALL_DIR/start_client.sh"
#!/usr/bin/env bash
cd "$(dirname "$0")"
VENV_PY="./.venv/bin/python3"
if [ ! -f "$VENV_PY" ]; then
    VENV_PY="python3"
fi

CLIENT_ID="${CLIENT_ID:-__CLIENT_ID__}"
OS_TYPE="${OS_TYPE:-__OS_TYPE__}"
SERVER_WS="ws://__SERVER_IP__:__SERVER_PORT__/ws/agent"

# Kill previous instances on ports 9099 and 5174
fuser -k 9099/tcp >/dev/null 2>&1 || true
fuser -k 5174/tcp >/dev/null 2>&1 || true

echo "Starting CYBER PULSE Local Sniffer Daemon..."
nohup $VENV_PY client_sniffer.py --client_id "$CLIENT_ID" --os_type "$OS_TYPE" --server_ws "$SERVER_WS" > sniffer.log 2>&1 &

echo "Starting CYBER PULSE Client Web Dashboard on port 5174..."
nohup $VENV_PY client_server.py 5174 > client_server.log 2>&1 &

sleep 2
echo "Opening Client Dashboard at http://localhost:5174/client..."
if command -v xdg-open >/dev/null 2>&1; then
    xdg-open "http://localhost:5174/client" >/dev/null 2>&1 || true
fi
echo "CYBER PULSE Enclave running. Web UI: http://localhost:5174/client"
EOF_LAUNCH

sed -i "s/__CLIENT_ID__/$CLIENT_ID/g" "$INSTALL_DIR/start_client.sh"
sed -i "s/__OS_TYPE__/$OS_TYPE/g" "$INSTALL_DIR/start_client.sh"
sed -i "s/__SERVER_IP__/$SERVER_IP/g" "$INSTALL_DIR/start_client.sh"
sed -i "s/__SERVER_PORT__/$SERVER_PORT/g" "$INSTALL_DIR/start_client.sh"
chmod +x "$INSTALL_DIR/start_client.sh"

# Persist target server configuration
cat << EOF_CFG > "$INSTALL_DIR/client_config.json"
{
  "server_url": "${SERVER_HTTP}",
  "client_id": "${CLIENT_ID}",
  "is_logged_in": false
}
EOF_CFG

# Create Desktop Shortcut & sync test attack suite if Desktop directory exists
DESKTOP_DIR="$HOME/Desktop"
if [ -d "$DESKTOP_DIR" ]; then
    cat << EOF_DESKTOP > "$DESKTOP_DIR/cyberpulse-client.desktop"
[Desktop Entry]
Version=1.0
Type=Application
Name=CYBER PULSE Client Dashboard
Comment=CYBER PULSE Autonomous Enclave Defense HUD
Exec=$INSTALL_DIR/start_client.sh
Icon=security-high
Terminal=true
Categories=Security;Network;
EOF_DESKTOP
    chmod +x "$DESKTOP_DIR/cyberpulse-client.desktop"

    if [ -d "$INSTALL_DIR/testattack" ]; then
        mkdir -p "$DESKTOP_DIR/testattack"
        cp -rf "$INSTALL_DIR/testattack/"* "$DESKTOP_DIR/testattack/"
        cp -f "$INSTALL_DIR/client_config.json" "$DESKTOP_DIR/testattack/client_config.json"
        echo "[+] Synchronized test attack suite to $DESKTOP_DIR/testattack"
    fi
fi

echo "======================================================================"
echo " [SUCCESS] CYBER PULSE Client Node ($CLIENT_ID) successfully installed!"
echo " Launching enclave now..."
echo "======================================================================"
bash "$INSTALL_DIR/start_client.sh"
