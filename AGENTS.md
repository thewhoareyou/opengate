# OpenGate — agent notes

## What this is

Self-hosted HOA visitor management system (Gatekey replacement). FastAPI +
SQLAlchemy + SQLite, server-rendered Jinja, no JS build step. Product decisions
and assumptions are documented in README.md — read it before changing scope.

## Verify changes

```bash
.venv/bin/python -m pytest tests/ -q     # full suite, ~5s, uses isolated temp DB
```

Tests must stay hermetic: `tests/conftest.py` sets env vars BEFORE any opengate
import because `opengate/config.py` reads settings at import time. Never import
opengate modules at the top of conftest before the env block.

Run the app locally: `OPENGATE_DEV_MODE=1 .venv/bin/python run.py`
(demo data: `OPENGATE_DEV_MODE=1 .venv/bin/python -m opengate.seed`).

## Conventions

- Times are naive server-local everywhere (`opengate.db.localnow`). Do not
  introduce timezone-aware datetimes or UTC conversions.
- Every mutating form posts `_csrf`; every POST route verifies it. New forms
  must follow the same pattern or tests will fail.
- Roles are exclusive (resident/guard/admin). Admin can use the guard
  interface; nobody can use the resident interface except residents.
- Browser forms submit empty strings for unset inputs — coerce with
  `_int_or_none`-style helpers rather than `Optional[int] = Form(None)`,
  which 422s on `""`.
- No JavaScript framework and no build step. Static JS is vanilla, in
  `opengate/static/`.
- Background notification tasks open their own DB session; never pass
  request-scoped sessions or ORM objects into them.

## Web Push debugging (production)

- Every send logs `webpush sent id=... endpoint=...<tail>`; the service worker posts
  receipts (`received`, `shown`, `show-failed`, `active-after-2s`, `closed`) to
  `/api/push/receipt`. Read them with:
  `ssh ternbridge "sudo journalctl -u opengate --since '15 min ago' | grep -E 'webpush sent|push receipt'"`
- `received` + `shown` with nothing visible on the phone = device/browser display problem,
  not the server. Known case (verified via adb on a Galaxy, Samsung Internet 31): when the
  site is installed as an app from Samsung Internet, `TinNotificationPlatformBridge`
  logs displayNotification but never posts to Android — even from a plain tab. Without
  the installed app, tab notifications work. Chrome-installed app works. Account page
  warns Samsung users accordingly.
- pywebpush gotchas already fixed: pass a `Vapid` object (not PEM bytes), and override the
  default TTL 0 (`ttl=900`, `Urgency: high`).
