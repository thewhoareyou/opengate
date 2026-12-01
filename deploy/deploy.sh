#!/usr/bin/env bash
# Deploy OpenGate and the Ternbridge landing page to an Ubuntu VPS.
#
#   deploy/deploy.sh ubuntu@host
#
# Server layout:
#   /opt/ternbridge/app/          this repository checkout (rsynced)
#   /opt/ternbridge/site/         static landing page
#   /opt/ternbridge/data/         SQLite database and runtime data
#   /opt/ternbridge/opengate.env  secrets and instance settings (never git)
set -euo pipefail

HOST="${1:?usage: deploy/deploy.sh user@host}"
SRC="$(cd "$(dirname "$0")/.." && pwd)"

echo "→ preparing $HOST"
ssh "$HOST" 'sudo mkdir -p /opt/ternbridge/app /opt/ternbridge/data /opt/ternbridge/site /opt/ternbridge-backup &&
             sudo chown -R "$USER":"$USER" /opt/ternbridge /opt/ternbridge-backup &&
             sudo apt-get update -qq &&
             sudo apt-get install -y -qq python3 python3-venv rsync'

echo "→ pushing application"
rsync -az --delete \
  --exclude '.git' --exclude '.venv' --exclude '__pycache__' --exclude '*.pyc' \
  --exclude '.pytest_cache' --exclude '.env' --exclude 'opengate.db' \
  --exclude 'data/' --exclude 'site/' \
  "$SRC/" "$HOST:/opt/ternbridge/app/"

echo "→ pushing landing page"
rsync -az --delete "$SRC/site/" "$HOST:/opt/ternbridge/site/"

echo "→ ensuring instance environment"
ssh "$HOST" 'set -e
if [ ! -f /opt/ternbridge/opengate.env ]; then
    key=$(python3 -c "import secrets; print(secrets.token_hex(32))")
    {
        echo "OPENGATE_DB_PATH=/opt/ternbridge/data/opengate.db"
        echo "OPENGATE_SECRET_KEY=$key"
        echo "OPENGATE_COMMUNITY_NAME=Ternbridge"
        echo "OPENGATE_BASE_URL=https://app.ternbridge.app"
        echo "OPENGATE_SECURE_COOKIES=1"
        echo "TZ=America/New_York"
        echo "SMTP_HOST="
        echo "SMTP_PORT=587"
        echo "SMTP_USER="
        echo "SMTP_PASSWORD="
        echo "SMTP_FROM="
        echo "NTFY_BASE_URL=https://ntfy.sh"
    } | sudo tee /opt/ternbridge/opengate.env >/dev/null
    sudo chmod 600 /opt/ternbridge/opengate.env
    sudo chown "$USER":"$USER" /opt/ternbridge/opengate.env
fi'

echo "→ installing dependencies"
ssh "$HOST" 'set -e
cd /opt/ternbridge/app
if [ ! -x .venv/bin/pip ]; then
    python3 -m venv .venv
fi
.venv/bin/pip install -q -r requirements.txt'

echo "→ installing systemd service"
UNIT=/tmp/opengate.service.$$
OGUSER=$(ssh "$HOST" 'whoami')
sed "s/__USER__/$OGUSER/" "$SRC/deploy/opengate.service" > "$UNIT"
scp -q "$UNIT" "$HOST:/tmp/opengate.service"
rm -f "$UNIT"
ssh "$HOST" 'sudo mv /tmp/opengate.service /etc/systemd/system/opengate.service &&
             sudo systemctl daemon-reload &&
             sudo systemctl enable --now opengate &&
             sudo systemctl restart opengate'

echo
echo "deployed — OpenGate binds 127.0.0.1:8788 on $HOST"
echo "landing files are in /opt/ternbridge/site"
echo "instance settings are in /opt/ternbridge/opengate.env"
