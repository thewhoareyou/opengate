"""Outbound notifications: SMTP email and ntfy.sh push.

Both channels are optional and fail-soft: a misconfigured or down server logs a
warning and never blocks the guard workflow. Everything runs in FastAPI
background tasks so the gate UI stays instant.
"""

import logging
import smtplib
from email.message import EmailMessage

import httpx2 as httpx

from .config import settings
from .models import User, Visit

log = logging.getLogger("opengate.notify")


def send_email(to: str, subject: str, body: str) -> bool:
    if not settings.email_enabled:
        log.info("email disabled; would send to %s: %s", to, subject)
        return False
    msg = EmailMessage()
    msg["From"] = settings.smtp_from
    msg["To"] = to
    msg["Subject"] = subject
    msg.set_content(body)
    try:
        with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=15) as smtp:
            smtp.ehlo()
            if settings.smtp_port != 465:
                smtp.starttls()
            if settings.smtp_user:
                smtp.login(settings.smtp_user, settings.smtp_password)
            smtp.send_message(msg)
        return True
    except Exception:
        log.exception("failed to send email to %s", to)
        return False


def send_ntfy(topic: str, title: str, body: str) -> bool:
    if not topic:
        return False
    try:
        resp = httpx.post(
            f"{settings.ntfy_base_url}/{topic}",
            content=body.encode(),
            headers={"Title": title.encode("ascii", "replace").decode()},
            timeout=10,
        )
        return resp.status_code < 300
    except Exception:
        log.exception("failed to post ntfy notification")
        return False


def notify_arrival(visit_id: int) -> None:
    """Notify all residents of the visited unit that a guest arrived.

    Runs as a background task and opens its own session — request-scoped
    sessions are closed by the time background tasks execute.
    """
    from sqlalchemy import select

    from .db import SessionLocal  # deferred: circular import safety

    with SessionLocal() as db:
        visit = db.get(Visit, visit_id)
        if not visit or not visit.unit:
            return
        # denied-list visitors notify on any outcome — the household wants to
        # know that person showed up. Everyone else notifies on admission only.
        guest = visit.guest
        if visit.decision != "admitted" and not (guest and guest.is_denied):
            return
        # residents can mute notifications per visitor (e.g. weekly housekeeper)
        if guest and not guest.notify and not guest.is_denied:
            return
        residents = [u for u in visit.unit.residents if u.active and u.role == "resident"]
        unit_label = visit.unit.label
        visitor_name = visit.visitor_name
        plate = visit.visitor_plate
        ts = visit.ts
        decision = visit.decision
        is_denied_guest = bool(guest and guest.is_denied)

    if not residents:
        return
    if is_denied_guest:
        subject = f"DENIED visitor at gate: {visitor_name}"
        body = (
            f"{visitor_name} — who is on your DENIED visitors list — was {decision} "
            f"at the gate for {unit_label}.\n\n"
            f"Time: {ts:%Y-%m-%d %H:%M}\n"
        )
    else:
        subject = f"Guest arrival: {visitor_name}"
        body = (
            f"{visitor_name} was admitted at the gate for {unit_label}.\n\n"
            f"Time: {ts:%Y-%m-%d %H:%M}\n"
        )
    if plate:
        body += f"Vehicle plate: {plate}\n"
    # per-visitor contact routing overrides household default when configured
    override_emails: list[str] = []
    if guest and guest.notify_contact_ids:
        import json as _json

        from .models import Contact as _Contact
        try:
            ids = [int(i) for i in _json.loads(guest.notify_contact_ids)]
        except (ValueError, TypeError):
            ids = []
        if ids:
            with SessionLocal() as db:
                contacts = db.scalars(
                    select(_Contact).where(_Contact.id.in_(ids), _Contact.active, _Contact.kind == "email")
                ).all()
                override_emails = [c.value for c in contacts]

    for resident in residents:
        send_webpush(resident.id, subject, body.strip(), url="/resident/notifications")

    if override_emails:
        for email in override_emails:
            send_email(email, subject, body)
        return
    for resident in residents:
        if resident.notify_email and resident.email:
            send_email(resident.email, subject, body)
        if resident.ntfy_topic:
            send_ntfy(resident.ntfy_topic, subject, body)


def send_pass_email(to: str, visitor_name: str, unit_label: str, code: str, expires_at) -> bool:
    """Send an e-pass: the visitor shows the code/QR at the gate instead of
    waiting while the guard searches. QR is a pure-python PNG attachment —
    no external dependencies, renders in every mail client."""
    import io

    import qrcode
    from qrcode.image.pure import PymagingImage

    if not settings.email_enabled:
        log.info("email disabled; would send e-pass to %s", to)
        return False
    msg = EmailMessage()
    msg["From"] = settings.smtp_from
    msg["To"] = to
    msg["Subject"] = f"Your entry pass for {settings.community_name}"
    expiry = expires_at.strftime("%A %Y-%m-%d %H:%M") if expires_at else "see pass"
    msg.set_content(
        f"Hello {visitor_name},\n\n"
        f"You have been issued an entry pass for {settings.community_name}, "
        f"visiting {unit_label}.\n\n"
        f"Pass code: {code}\n"
        f"Valid until: {expiry}\n\n"
        f"Show the code or the attached QR image at the gate.\n"
    )
    img = qrcode.make(code, image_factory=PymagingImage, box_size=8)
    buf = io.BytesIO()
    img.save(buf)
    msg.add_attachment(buf.getvalue(), maintype="image", subtype="png", filename="pass-qr.png")
    try:
        with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=15) as smtp:
            smtp.ehlo()
            if settings.smtp_port != 465:
                smtp.starttls()
            if settings.smtp_user:
                smtp.login(settings.smtp_user, settings.smtp_password)
            smtp.send_message(msg)
        return True
    except Exception:
        log.exception("failed to send e-pass to %s", to)
        return False


def send_webpush(user_id: int, title: str, body: str, url: str = "/") -> int:
    """Send a Web Push notification to every device a user has registered.

    Returns the number of devices reached. Dead subscriptions (uninstalled app,
    expired registration) are pruned automatically. Fail-soft per device.
    """
    import json

    from py_vapid import Vapid
    from pywebpush import WebPushException, webpush
    from sqlalchemy import select

    from .db import SessionLocal
    from .models import PushSubscription
    from .pushkeys import get_or_create_keypair

    with SessionLocal() as db:
        subs = db.scalars(select(PushSubscription).where(PushSubscription.user_id == user_id)).all()
        if not subs:
            return 0
        priv_pem, _pub = get_or_create_keypair(db)
        # webpush() isinstance-checks the key as a Vapid object; passing raw PEM
        # bytes falls through to Vapid.from_string() which crashes on them.
        vapid = Vapid.from_pem(priv_pem)
        import secrets as _secrets

        push_id = _secrets.token_hex(6)
        payload = json.dumps({"title": title, "body": body, "url": url, "id": push_id})
        sent = 0
        for sub in subs:
            try:
                webpush(
                    subscription_info={"endpoint": sub.endpoint, "keys": json.loads(sub.keys_json)},
                    data=payload,
                    vapid_private_key=vapid,
                    vapid_claims={"sub": settings.vapid_contact},
                    # pywebpush defaults to TTL 0 — "deliver immediately or discard",
                    # which silently drops messages to dozing phones. Gate alerts are
                    # time-critical: high urgency wakes the device, and a 15-minute
                    # TTL allows brief unreachability without delivering stale news.
                    ttl=900,
                    headers={"Urgency": "high"},
                )
                sent += 1
                log.info("webpush sent id=%s user=%s endpoint=...%s", push_id, user_id, sub.endpoint[-12:])
            except WebPushException as exc:
                status = getattr(exc.response, "status_code", None)
                if status in (404, 410):
                    db.delete(sub)  # device is gone for good — stop trying
                log.warning("webpush to user %s failed (%s)", user_id, status or exc)
            except Exception:
                log.exception("webpush to user %s failed", user_id)
        db.commit()
        return sent


def send_blast(users: list[User], subject: str, body: str) -> tuple[int, int]:
    """Send a message blast; returns (sent, failed)."""
    sent = failed = 0
    for user in users:
        ok = False
        if user.email:
            ok = send_email(user.email, subject, body)
        if user.ntfy_topic:
            ok = send_ntfy(user.ntfy_topic, subject, body) or ok
        if ok:
            sent += 1
        else:
            failed += 1
    return sent, failed
