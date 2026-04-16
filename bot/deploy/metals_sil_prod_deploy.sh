#!/bin/bash
# metals_sil_prod_deploy.sh - Deploy SIL production bot to Oracle Cloud

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/../.." && pwd)"

SERVER="${DEPLOY_SERVER:-}"
KEY="${DEPLOY_SSH_KEY:-}"
REMOTE_DIR="/home/ubuntu/metals-sil-prod"
REMOTE_PROD_DIR="$REMOTE_DIR/bot/production"
REMOTE_EXEC_DIR="$REMOTE_DIR/bot/execution"
SERVICE_NAME="metals-sil-prod"

REQUIREMENTS_FILE="$REPO_ROOT/requirements.txt"
PRODUCTION_FILE="$REPO_ROOT/bot/production/metals_sil_production.py"
BOOTSTRAP_FILE="$REPO_ROOT/bot/production/execution_bootstrap.py"
EXECUTION_FILE="$REPO_ROOT/bot/execution/webull_metals_trade_v2.py"

require_env() {
  local name="$1"
  if [ -z "${!name:-}" ]; then
    echo "Missing required environment variable: $name" >&2
    exit 1
  fi
}

require_file() {
  local path="$1"
  if [ ! -f "$path" ]; then
    echo "Missing required file: $path" >&2
    exit 1
  fi
}

echo "=== Deploying SIL Production Bot ==="

require_file "$REQUIREMENTS_FILE"
require_file "$PRODUCTION_FILE"
require_file "$BOOTSTRAP_FILE"
require_file "$EXECUTION_FILE"

require_env DATABENTO_API_KEY
require_env SIL_PROD_DISCORD_WEBHOOK_URL
require_env WEBULL_APP_KEY
require_env WEBULL_APP_SECRET
require_env WEBULL_ACCOUNT_ID
require_env WEBULL_ACCESS_TOKEN
require_env DEPLOY_SERVER
require_env DEPLOY_SSH_KEY

echo "Creating remote directories..."
ssh -i "$KEY" "$SERVER" "mkdir -p '$REMOTE_PROD_DIR/logs' '$REMOTE_EXEC_DIR'"

echo "Copying bot files..."
scp -i "$KEY" "$REQUIREMENTS_FILE" "$SERVER:$REMOTE_DIR/requirements.txt"
scp -i "$KEY" "$PRODUCTION_FILE" "$BOOTSTRAP_FILE" "$SERVER:$REMOTE_PROD_DIR/"
scp -i "$KEY" "$EXECUTION_FILE" "$SERVER:$REMOTE_EXEC_DIR/"

echo "Creating environment file..."
ssh -i "$KEY" "$SERVER" "cat > '$REMOTE_DIR/.env' << EOF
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

echo "Setting up Python venv..."
ssh -i "$KEY" "$SERVER" "cd '$REMOTE_DIR' && python3.9 -m venv venv && venv/bin/pip install --upgrade pip && venv/bin/pip install -r requirements.txt"

echo "Creating systemd service..."
ssh -i "$KEY" "$SERVER" "sudo tee /etc/systemd/system/${SERVICE_NAME}.service > /dev/null << EOF
[Unit]
Description=SIL Elephant Bar Production Bot (Webull)
After=network.target
Wants=network-online.target

[Service]
Type=simple
User=ubuntu
WorkingDirectory=${REMOTE_PROD_DIR}
EnvironmentFile=${REMOTE_DIR}/.env
ExecStart=${REMOTE_DIR}/venv/bin/python3 metals_sil_production.py
Restart=always
RestartSec=30
Environment=PYTHONUNBUFFERED=1
StandardOutput=journal
StandardError=journal

[Install]
WantedBy=multi-user.target
EOF"

echo "Starting service..."
ssh -i "$KEY" "$SERVER" "sudo systemctl daemon-reload && sudo systemctl enable ${SERVICE_NAME} && sudo systemctl restart ${SERVICE_NAME}"

echo ""
echo "=== Deployed ==="
echo "Monitor logs:"
echo "  ssh -i $KEY $SERVER 'sudo journalctl -u ${SERVICE_NAME} -f'"
echo "Check status:"
echo "  ssh -i $KEY $SERVER 'sudo systemctl status ${SERVICE_NAME}'"
echo "View state:"
echo "  ssh -i $KEY $SERVER 'cat $REMOTE_PROD_DIR/sil_sil_prod_state.json'"
echo "View debug logs:"
echo "  ssh -i $KEY $SERVER 'tail -100 $REMOTE_PROD_DIR/logs/sil_production.log'"
echo "Emergency stop:"
echo "  ssh -i $KEY $SERVER 'touch $REMOTE_EXEC_DIR/STOP'"
echo "Go live when ready:"
echo "  ssh -i $KEY $SERVER 'sed -i s/LIVE_TRADING_ENABLED=false/LIVE_TRADING_ENABLED=true/ $REMOTE_DIR/.env && sed -i s/MAX_LIVE_TRADES=0/MAX_LIVE_TRADES=1/ $REMOTE_DIR/.env && sudo systemctl restart ${SERVICE_NAME}'"
