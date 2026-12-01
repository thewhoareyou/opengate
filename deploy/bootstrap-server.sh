#!/usr/bin/env bash
# One-time host bootstrap for the TernBridge VPS. Creates no application data.
#
#   deploy/bootstrap-server.sh ubuntu@host
set -euo pipefail

HOST="${1:?usage: deploy/bootstrap-server.sh user@host}"
SRC="$(cd "$(dirname "$0")/.." && pwd)"

echo "→ installing base packages on $HOST"
ssh "$HOST" 'sudo apt-get update -qq &&
             sudo apt-get install -y -qq caddy python3 python3-venv rsync'

echo "→ installing Caddy configuration"
scp -q "$SRC/deploy/Caddyfile" "$HOST:/tmp/Caddyfile"
ssh "$HOST" 'sudo mv /tmp/Caddyfile /etc/caddy/Caddyfile &&
             sudo systemctl enable caddy &&
             sudo systemctl restart caddy'

echo "bootstrapped — next run deploy/deploy.sh $HOST"
