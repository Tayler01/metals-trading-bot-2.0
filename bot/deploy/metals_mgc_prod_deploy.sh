#!/bin/bash
# metals_mgc_prod_deploy.sh — Deploy MGC PRODUCTION Bot to Oracle Cloud

set -euo pipefail

SERVER="ubuntu@129.80.232.26"
KEY="/Users/aaronfraser/.ssh/oracle_key"
REMOTE_DIR="/home/ubuntu/metals-mgc-prod"
SERVICE_NAME="metals-mgc-prod"

require_env() {
  local name="$1"
  if [ -z "${!name:-}" ]; then
    echo "Missing required environment variable: $name" >&2
    exit 1
  fi
}

echo "=== Deploying MGC PRODUCTION Bot ==="

# 1. Create remote directory + logs dir
echo "Creating remote directory..."
ssh -i "$KEY" "$SERVER" "mkdir -p $REMOTE_DIR/logs"

# 2. Copy bot files
echo "Copying bot files..."
scp -i "$KEY" metals_mgc_production.py webull_metals_trade.py "$SERVER:$REMOTE_DIR/"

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
require_env MGC_PROD_DISCORD_WEBHOOK_URL
require_env WEBULL_APP_KEY
require_env WEBULL_APP_SECRET
require_env WEBULL_ACCOUNT_ID
require_env WEBULL_ACCESS_TOKEN
ssh -i "$KEY" "$SERVER" "cat > $REMOTE_DIR/.env << EOF
DATABENTO_API_KEY=${DATABENTO_API_KEY}
MGC_PROD_DISCORD_WEBHOOK_URL=${MGC_PROD_DISCORD_WEBHOOK_URL}
WEBULL_APP_KEY=${WEBULL_APP_KEY}
WEBULL_APP_SECRET=${WEBULL_APP_SECRET}
WEBULL_ACCOUNT_ID=${WEBULL_ACCOUNT_ID}
WEBULL_ACCESS_TOKEN=${WEBULL_ACCESS_TOKEN}
LIVE_TRADING_ENABLED=true
MAX_LIVE_TRADES=4
LIVE_INSTRUMENTS=MGC
EOF"

# 5. Setup Python venv
echo "Setting up Python venv..."
ssh -i "$KEY" "$SERVER" "cd $REMOTE_DIR && python3.9 -m venv venv && venv/bin/pip install --upgrade pip && venv/bin/pip install -r requirements.txt"

# 6. Create systemd service
echo "Creating systemd service..."
ssh -i "$KEY" "$SERVER" "sudo tee /etc/systemd/system/${SERVICE_NAME}.service > /dev/null << 'EOF'
[Unit]
Description=MGC Elephant Bar PRODUCTION Bot (+15t override, Webull)
After=network.target
Wants=network-online.target

[Service]
Type=simple
User=ubuntu
WorkingDirectory=/home/ubuntu/metals-mgc-prod
ExecStart=/home/ubuntu/metals-mgc-prod/venv/bin/python3 metals_mgc_production.py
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
echo "  ssh -i $KEY $SERVER 'cat $REMOTE_DIR/mgc_prod_state.json'"
echo ""
echo "View debug logs:"
echo "  ssh -i $KEY $SERVER 'tail -100 $REMOTE_DIR/logs/mgc_production.log'"
echo ""
echo "EMERGENCY STOP:"
echo "  ssh -i $KEY $SERVER 'touch $REMOTE_DIR/STOP'"
echo ""
echo "Go live (when ready):"
echo "  ssh -i $KEY $SERVER 'sed -i s/LIVE_TRADING_ENABLED=false/LIVE_TRADING_ENABLED=true/ $REMOTE_DIR/.env && sudo systemctl restart ${SERVICE_NAME}'"
