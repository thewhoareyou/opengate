# Ternbridge production operations

This directory contains the opinionated production deployment for
`ternbridge.app`. It follows the same service pattern as mealunload:

Cloudflare Registrar/DNS/proxy → AWS Lightsail Ubuntu VPS → Caddy HTTPS →
systemd Python service → GitHub Actions deployment.

## Topology

- `ternbridge.app` — static landing page from `site/`
- `www.ternbridge.app` — redirects to the apex
- `app.ternbridge.app` — OpenGate, reverse-proxied to `127.0.0.1:8788`
- `/opt/ternbridge/app` — rsynced application checkout on the VPS
- `/opt/ternbridge/site` — rsynced static landing files
- `/opt/ternbridge/data/opengate.db` — production SQLite database
- `/opt/ternbridge/opengate.env` — secrets and community settings, mode `600`

## One-time VPS setup

Create an Ubuntu 24.04 Lightsail instance with ports 22, 80, and 443 open.
Copy its static public IP into Cloudflare DNS:

| Type | Name | Target | Cloudflare proxy |
|---|---|---|---|
| A | `@` | VPS static IP | enabled |
| CNAME | `www` | `ternbridge.app` | enabled |
| A | `app` | VPS static IP | enabled |

Use Full (strict) SSL/TLS mode once Caddy has its first certificate. Then,
from a checkout of this repository:

```bash
deploy/bootstrap-server.sh ubuntu@<vps-ip>
deploy/deploy.sh ubuntu@<vps-ip>
```

`deploy.sh` creates a random `OPENGATE_SECRET_KEY` if the environment file is
absent. Edit the instance settings, then restart:

```bash
ssh ubuntu@<vps-ip>
sudoedit /opt/ternbridge/opengate.env
sudo systemctl restart opengate
```

The bootstrap admin password is printed once in the service journal on first
start. Treat it as a secret, log in immediately, create the real admin account,
then deactivate the bootstrap account.

## GitHub Actions deployment

`deploy.yml` runs after `tests` passes on `main` or manually through
`workflow_dispatch`. Configure these repository entries once:

| Kind | Name | Value |
|---|---|---|
| variable | `TB_HOST` | VPS static public IP |
| variable | `TB_USER` | usually `ubuntu` |
| secret | `TB_DEPLOY_KEY` | private half of a dedicated ed25519 deploy keypair |
| secret | `TB_HOST_KEY` | pinned `ssh-keyscan` output for the VPS |

The public half of `TB_DEPLOY_KEY` belongs in `/home/ubuntu/.ssh/authorized_keys`
on the VPS. Do not reuse a personal key.

## Backups

`backup-data.sh` snapshots the live database through SQLite's backup API and
pushes `opengate.db` to the private `thewhoareyou/opengate-data` repository. The
VPS needs a dedicated SSH key registered as a write deploy key on that private
repository. Example cron entry on the VPS:

```cron
17 4 * * * /opt/ternbridge/app/deploy/backup-data.sh
```

Restore procedure: stop `opengate`, replace `/opt/ternbridge/data/opengate.db`
with a known-good backup snapshot, start `opengate`, and verify `/healthz`.
Test this once before the system is depended on.

## Routine operations

```bash
# deploy current main manually
deploy/deploy.sh ubuntu@<vps-ip>

# service status and logs
ssh ubuntu@<vps-ip> 'sudo systemctl status opengate --no-pager'
ssh ubuntu@<vps-ip> 'sudo journalctl -u opengate -n 100 --no-pager'

# Caddy status and configuration test
ssh ubuntu@<vps-ip> 'sudo systemctl status caddy --no-pager'
ssh ubuntu@<vps-ip> 'sudo caddy validate --config /etc/caddy/Caddyfile'
```
