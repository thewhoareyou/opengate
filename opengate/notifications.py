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
    from .db import SessionLocal  # deferred: circular import safety

    with SessionLocal() as db:
        visit = db.get(Visit, visit_id)
        if not visit or not visit.unit or visit.decision != "admitted":
            return
        residents = [u for u in visit.unit.residents if u.active and u.role == "resident"]
        unit_label = visit.unit.label
        visitor_name = visit.visitor_name
        plate = visit.visitor_plate
        ts = visit.ts

    if not residents:
        return
    subject = f"Guest arrival: {visitor_name}"
    body = (
        f"{visitor_name} was admitted at the gate for {unit_label}.\n\n"
        f"Time: {ts:%Y-%m-%d %H:%M}\n"
    )
    if plate:
        body += f"Vehicle plate: {plate}\n"
    for resident in residents:
        if resident.notify_email and resident.email:
            send_email(resident.email, subject, body)
        if resident.ntfy_topic:
            send_ntfy(resident.ntfy_topic, subject, body)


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
