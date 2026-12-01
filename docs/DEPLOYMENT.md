# Deploying OpenGate

The app is one container with one SQLite file. The only real decisions are
**where it runs** and **who can reach it**.

## Decision 1: where it runs

| Option | Cost | Best when |
|---|---|---|
| Raspberry Pi 4/5 at the guardhouse (~$80 one-time) | ~$0/mo | You have power + network at the gate and want zero recurring cost |
| Cheap VPS (Hetzner/DigitalOcean/etc) | $4–6/mo | You want zero hardware babysitting and easy remote access |
| Existing HOA/office machine | $0/mo | There's already an always-on computer |

A Pi 4 with a $15 SD card handles a large community trivially — the workload is
a few thousand tiny web requests a day.

## Decision 2: who can reach it (important)

Residents need access from their phones, which means the internet. Safest first:

### Option A — Tailscale (recommended)

Residents, guards, and admins install the free Tailscale app and join your
tailnet; the app is invisible to the public internet. Free tier covers 100
devices / 3 users — note the device model: each resident phone/laptop is a
device but they share the user seats loosely; check current Tailscale pricing
for your household count. For a small community board + guards this is perfect
and costs nothing.

```bash
# on the host running OpenGate
tailscale serve --bg 8000   # serves https://your-host.tailnet-name.ts.net
```

HTTPS is automatic via Tailscale certificates.

### Option B — Public HTTPS with Caddy

If 100+ resident devices make Tailscale impractical, put it behind Caddy on a VPS:

```
# Caddyfile
gate.yourhoa.org {
    reverse_proxy 127.0.0.1:8000
}
```

Caddy gets and renews the certificate automatically. You now have a public
login page — it is hardened (PBKDF2, rate-of-guessing is limited by realistic
password strength), but consider fail2ban and keep the software updated.
Enforce decent passwords when creating accounts.

## Setup steps

For the Ternbridge-hosted Ubuntu/systemd deployment, use the operations
runbook in [`../deploy/README.md`](../deploy/README.md). For a generic Docker
installation, continue here:

```bash
git clone <your-repo> opengate && cd opengate
cp .env.example .env
```

Edit `.env`:

```
OPENGATE_SECRET_KEY=<output of: python3 -c "import secrets; print(secrets.token_hex(32))">
OPENGATE_COMMUNITY_NAME=Oakwood Estates
TZ=America/Chicago          # the community's timezone — all times are server-local
SMTP_HOST=smtp.gmail.com    # optional but recommended
SMTP_USER=your-hoa@gmail.com
SMTP_PASSWORD=<gmail app password>
SMTP_FROM=your-hoa@gmail.com
```

```bash
docker compose up -d --build
docker compose logs opengate   # first-run admin password is printed ONCE here
```

1. Log in as `admin` at your URL.
2. Create your real admin account (Admin → Users), then deactivate the bootstrap `admin`.
3. Create guard accounts.
4. Import residents (Admin → Import) — see MIGRATION.md.
5. Create pass types (e.g. Guest Pass 24h, Contractor Pass 12h).

## Notifications

- **Email**: any SMTP account. A free Gmail account with an app password works
  fine for a community-sized volume. Without SMTP configured, email is silently
  skipped — nothing breaks.
- **Push**: residents install the free ntfy app (iOS/Android), pick a long
  random topic name, subscribe, and paste it into Settings. No accounts, no cost.
  For maximum privacy you can self-host ntfy on the same box and set `NTFY_BASE_URL`.

## Backups

The entire system state is the SQLite file plus the resident-photos directory —
both live in the container volume at `/data/`. Back them up with a cron job on the host:

```bash
# daily, keeps 30 copies
cp /var/lib/docker/volumes/opengate_opengate-data/_data/opengate.db \
   ~/backups/opengate-$(date +%F).db
```

Or use `sqlite3` online backup for zero risk of copying mid-write. Restore =
stop container, replace the db file and photos directory, start. Test a restore
once before you trust it.

## Updates

```bash
git pull && docker compose up -d --build
```

SQLite schema changes between versions, if any, ship as migrations in the release notes.
