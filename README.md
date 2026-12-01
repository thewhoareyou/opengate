# OpenGate

Self-hosted visitor management for gated communities — the features your HOA
pays Gatekey ~**$195/month** for, running on hardware you control for
**$0–6/month**.

## Why

Gatekey starts at $195/mo (~$2,340/yr) and charges extra for scanning. It's a
web app. There is no magic in it — it's a database of residents, guests, and
entries with three interfaces. OpenGate reimplements that core so your HOA can
stop paying the subscription.

| | Gatekey | OpenGate |
|---|---|---|
| Cost | from $195/mo + $20/mo scanning add-on | $0 software; $0–6/mo hosting |
| Resident interface (guest lists, vehicles, history, notifications) | yes | yes — same structure & terminology, zero relearning |
| Recurring visitors (day-of-week + time-of-day windows) | yes | yes |
| One-time passes (deliveries, one-off vendors) | yes | yes — consumed on admission |
| Events with guest lists | yes | yes — paste-import names, no per-guest typing |
| Denied visitors list | yes | yes — guard sees a warning, resident notified either way |
| E-passes emailed to visitors | yes | yes — QR + code, any smartphone |
| Guards add visitors at the gate | yes | yes — "gate-added", valid until end of day, fully logged |
| Guard interface (instant search, admit/deny, print passes) | yes | yes |
| Pass scanning | +$20/mo | included (any $25 USB scanner, or type the code) |
| Admin (users, pass types, reports, exports) | yes | yes |
| Email blasts | yes | yes |
| Push notifications on guest arrival | yes (their app) | yes — Web Push direct to the installed home-screen app, no third-party service |
| SMS notifications | yes | no — SMS costs money per message; Web Push + email are free and arguably better |
| Native mobile apps | yes | no — mobile web works in any phone browser |
| RFID/transponder hardware integration | yes | no — decals/transponders are tracked as records, not scanned |
| Driver's license imaging | yes | no |
| Your data | their cloud | **yours** — one SQLite file, export everything anytime |

## The one-sentence spec and what I assumed

The spec was: *"create a version of Gatekey for my HOA so we can stop paying
fees."* These were the judgment calls — change what doesn't fit:

1. **Your gate is staffed or kiosked, not hardware-integrated.** Gatekey itself
   is visitor-management software for a guard/attendant workflow — it doesn't
   actuate gate motors. OpenGate matches that. If your community is unstaffed
   (telephone entry / keypad), this still works for pre-authorization and
   passes, but the check-in flow assumes someone (or a kiosk tablet) operates it.
2. **Three roles: resident, guard, admin.** Roles are exclusive. A board member
   who is also a resident gets two accounts (e.g. `jsmith` + `jsmith-admin`).
3. **QR passes replace barcode passes**, and validation works with any
   keyboard-wedge USB/Bluetooth scanner or plain typed codes — no camera-scanning
   app needed (roadmap item).
4. **Free beats features for notifications**: SMTP email and direct Web Push. No SMS.
5. **SQLite, single container, one file to back up.** An HOA has no DevOps.
6. **Times are server-local.** Set `TZ` to the community timezone and everything
   (pass windows, logs, notifications) is in that timezone.

## Quick start (evaluate in 2 minutes)

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
export OPENGATE_DEV_MODE=1          # random demo key; never use in production
python3 -m opengate.seed            # creates demo community + first admin
python3 run.py                      # http://127.0.0.1:8000
```

Demo logins (password `demo-password-1`): `smith` / `lee` (residents), `guard` (guard).
The first-run **admin** password is printed once in the server log.

## Production (Docker, ~10 minutes)

```bash
cp .env.example .env
# edit .env: set OPENGATE_SECRET_KEY, OPENGATE_COMMUNITY_NAME, TZ, SMTP_*
docker compose up -d --build
```

Then see **[docs/DEPLOYMENT.md](docs/DEPLOYMENT.md)** for where to host it
(guardhouse Raspberry Pi vs cheap VPS), how to expose it safely (Tailscale or
HTTPS), and backup. The `deploy/` directory additionally contains the automated
Ternbridge VPS/systemd production deployment and operations runbook. See
**[docs/MIGRATION.md](docs/MIGRATION.md)** for the step-by-step plan to move
your HOA off Gatekey, including the CSV importer (**Admin → Import**) that
turns a Gatekey/spreadsheet export into resident accounts in minutes.

## How the pieces fit

- **Residents** (`/resident`) manage visitors the way Gatekey taught them:
  Temporary / Permanent / Events / Denied lists, recurring day-of-week and
  time-of-day windows, one-time passes for deliveries, per-visitor notification
  muting, household info (secret word, pets, health, guard notes), vehicles,
  access history. Changes are visible to the guard instantly.
- **Guards** (`/guard`) get a single search box matching guests, residents,
  units, and plates. Pre-authorized guests admit in two clicks; anyone else
  requires an explicit, logged **override**. Optionally prints a pass with a QR
  code; returning visitors scan it (`/guard/scan`) for one-touch entry.
  Every admit/deny is in the immutable log.
- **Admins** (`/admin`) manage units, accounts (random one-time passwords),
  pass types, community email/push blasts, reports, CSV exports, and CSV import.

Notifications: on admission, residents are notified by email (any SMTP — a free
Gmail app password works) and/or Web Push. Both are optional and
fail-soft: a misconfigured server never blocks the gate line.

## Security notes

- PBKDF2-HMAC-SHA256 password hashing (stdlib), signed-cookie sessions,
  CSRF tokens on every mutating form, SameSite=Lax cookies, role checks
  server-side on every route. No plaintext password is ever stored — temporary
  passwords are shown to the admin exactly once.
- Pass codes are 8 characters from an unambiguous alphabet (~42 bits) and are
  only useful to someone physically at your gate.
- Internet exposure is your decision: Tailscale-only (private tailnet) is the
  safest and is what we recommend; see the deployment doc.

## Development

```bash
pip install -r requirements-dev.txt
python3 -m pytest tests/ -q     # 54 tests covering auth, roles, all workflows
```

Layout: `opengate/` (app package: `models.py`, `routes/`, `templates/`, `static/`),
`tests/`, `docs/`. Server-rendered Jinja + a pinch of vanilla JS — no build step,
no JavaScript toolchain.

## License

Business Source License 1.1 — source-available, **not** open source. You may
use it in production to run visitor management for a residential community
for free; you may not sell it or offer it as a hosted/commercial service.
Each version converts to the MIT license four years after its release. See
[LICENSE](LICENSE) and [CONTRIBUTING.md](CONTRIBUTING.md).

## Honest roadmap (not in this version)

- SMS/text-message notifications — the one channel with hard ongoing cost (Twilio et al.); Web Push and email are free
- Camera-based pass scanning in the browser (currently: scanner hardware or typing)
- Kiosk mode (self-service visitor tablet)
- Telephone entry integration (e.g. Twilio "dial 9 to open") — costs money, needs hardware analysis
- Native mobile apps, license imaging, RFID integration, guard photo capture
- Multi-community support for guard companies
