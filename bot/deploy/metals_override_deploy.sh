#!/bin/bash
# metals_override_deploy.sh — Deploy Metals OVERRIDE Paper Bot (+15t lock override)

set -euo pipefail

SERVER="ubuntu@129.80.232.26"
KEY="/Users/aaronfraser/.ssh/oracle_key"
REMOTE_DIR="/home/ubuntu/metals-override-bot"
SERVICE_NAME="metals-override-bot"

require_env() {
  local name="$1"
  if [ -z "${!name:-}" ]; then
    echo "Missing required environment variable: $name" >&2
    exit 1
  fi
}

echo "=== Deploying Metals OVERRIDE Paper Bot (+15t) ==="

# 1. Create remote directory + logs dir
echo "Creating remote directory..."
ssh -i "$KEY" "$SERVER" "mkdir -p $REMOTE_DIR/logs"

# 2. Copy bot file
echo "Copying bot file..."
scp -i "$KEY" metals_override_paper.py "$SERVER:$REMOTE_DIR/"

# 3. Create requirements.txt
echo "Creating requirements.txt..."
ssh -i "$KEY" "$SERVER" "cat > $REMOTE_DIR/requirements.txt << 'EOF'
databento
requests
pytz
EOF"

# 4. Create .env (paper only, override webhook)
echo "Creating .env..."
require_env DATABENTO_API_KEY
require_env OVERRIDE_DISCORD_WEBHOOK_URL
ssh -i "$KEY" "$SERVER" "cat > $REMOTE_DIR/.env << EOF
DATABENTO_API_KEY=${DATABENTO_API_KEY}
OVERRIDE_DISCORD_WEBHOOK_URL=${OVERRIDE_DISCORD_WEBHOOK_URL}
EOF"

# 5. Setup Python venv
echo "Setting up Python venv..."
ssh -i "$KEY" "$SERVER" "cd $REMOTE_DIR && python3.9 -m venv venv && venv/bin/pip install --upgrade pip && venv/bin/pip install -r requirements.txt"

# 6. Create systemd service
echo "Creating systemd service..."
ssh -i "$KEY" "$SERVER" "sudo tee /etc/systemd/system/${SERVICE_NAME}.service > /dev/null << 'EOF'
[Unit]
Description=Metals Elephant Bar OVERRIDE Paper Bot (+15t lock override)
After=network.target
Wants=network-online.target

[Service]
Type=simple
User=ubuntu
WorkingDirectory=/home/ubuntu/metals-override-bot
ExecStart=/home/ubuntu/metals-override-bot/venv/bin/python3 metals_override_paper.py --paper-only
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
echo "  ssh -i $KEY $SERVER 'cat $REMOTE_DIR/mgc_override_state.json'"
echo "  ssh -i $KEY $SERVER 'cat $REMOTE_DIR/sil_override_state.json'"
