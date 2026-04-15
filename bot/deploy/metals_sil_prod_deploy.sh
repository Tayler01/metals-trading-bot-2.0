#!/bin/bash
# metals_sil_prod_deploy.sh — Deploy SIL PRODUCTION Bot to Oracle Cloud

set -euo pipefail

SERVER="ubuntu@129.80.232.26"
KEY="/Users/aaronfraser/.ssh/oracle_key"
REMOTE_DIR="/home/ubuntu/metals-sil-prod"
SERVICE_NAME="metals-sil-prod"

require_env() {
  local name="$1"
  if [ -z "${!name:-}" ]; then
    echo "Missing required environment variable: $name" >&2
    exit 1
  fi
}

echo "=== Deploying SIL PRODUCTION Bot ==="

# 1. Create remote directory + logs dir
echo "Creating remote directory..."
ssh -i "$KEY" "$SERVER" "mkdir -p $REMOTE_DIR/logs"

# 2. Copy bot files
echo "Copying bot files..."
scp -i "$KEY" metals_sil_production.py webull_metals_trade.py "$SERVER:$REMOTE_DIR/"

# 3. Create requirements.txt
echo "Creating requirements.txt..."
ssh -i "$KEY" "$SERVER" "cat > $REMOTE_DIR/requirements.txt << 'EOF'
databento
requests
pytz
EOF"

# 4. Create .env
echo "Creating .env..."
require_env DATABENTO_API_KEY
require_env SIL_PROD_DISCORD_WEBHOOK_URL
require_env WEBULL_APP_KEY
require_env WEBULL_APP_SECRET
require_env WEBULL_ACCOUNT_ID
require_env WEBULL_ACCESS_TOKEN
ssh -i "$KEY" "$SERVER" "cat > $REMOTE_DIR/.env << EOF
DATABENTO_API_KEY=${DATABENTO_API_KEY}
SIL_PROD_DISCORD_WEBHOOK_URL=${SIL_PROD_DISCORD_WEBHOOK_URL}
WEBULL_APP_KEY=${WEBULL_APP_KEY}
WEBULL_APP_SECRET=${WEBULL_APP_SECRET}
WEBULL_ACCOUNT_ID=${WEBULL_ACCOUNT_ID}
WEBULL_ACCESS_TOKEN=${WEBULL_ACCESS_TOKEN}
LIVE_TRADING_ENABLED=false
MAX_LIVE_TRADES=0
LIVE_INSTRUMENTS=SIL
EOF"

# 5. Setup Python venv
echo "Setting up Python venv..."
ssh -i "$KEY" "$SERVER" "cd $REMOTE_DIR && python3.9 -m venv venv && venv/bin/pip install --upgrade pip && venv/bin/pip install -r requirements.txt"

# 6. Create systemd service
echo "Creating systemd service..."
ssh -i "$KEY" "$SERVER" "sudo tee /etc/systemd/system/${SERVICE_NAME}.service > /dev/null << 'EOF'
[Unit]
Description=SIL Elephant Bar PRODUCTION Bot (baseline, Webull)
After=network.target
Wants=network-online.target

[Service]
Type=simple
User=ubuntu
WorkingDirectory=/home/ubuntu/metals-sil-prod
ExecStart=/home/ubuntu/metals-sil-prod/venv/bin/python3 metals_sil_production.py
Restart=always
RestartSec=30
Environment=PYTHONUNBUFFERED=1
StandardOutput=journal
StandardError=journal

[Install]
WantedBy=multi-user.target
EOF"

# 7. Enable and start
echo "Starting service..."
ssh -i "$KEY" "$SERVER" "sudo systemctl daemon-reload && sudo systemctl enable ${SERVICE_NAME} && sudo systemctl restart ${SERVICE_NAME}"

echo ""
echo "=== Deployed! ==="
echo ""
echo "Monitor logs:"
echo "  ssh -i $KEY $SERVER 'sudo journalctl -u ${SERVICE_NAME} -f'"
echo ""
echo "Check status:"
echo "  ssh -i $KEY $SERVER 'sudo systemctl status ${SERVICE_NAME}'"
echo ""
echo "View state:"
echo "  ssh -i $KEY $SERVER 'cat $REMOTE_DIR/sil_sil_prod_state.json'"
echo ""
echo "EMERGENCY STOP:"
echo "  ssh -i $KEY $SERVER 'touch $REMOTE_DIR/STOP'"
echo ""
echo "Go live (when ready):"
echo "  ssh -i $KEY $SERVER 'sed -i s/LIVE_TRADING_ENABLED=false/LIVE_TRADING_ENABLED=true/ $REMOTE_DIR/.env && sudo systemctl restart ${SERVICE_NAME}'"
