"""Guard interface: search, admit/deny, pass printing, pass scanning, daily log."""

from datetime import datetime, timedelta
from typing import Optional

from fastapi import APIRouter, BackgroundTasks, Depends, Form, Request
from fastapi.responses import RedirectResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import get_db, localnow
from ..models import (
    DECISION_ADMITTED,
    EntryPass,
    Guest,
    PassType,
    Unit,
    User,
    Visit,
)
from ..notifications import notify_arrival, send_pass_email
from ..qrcodes import qr_svg
from ..security import require_guard, verify_csrf
from ..templating import flash, render

router = APIRouter(prefix="/guard")


def _int_or_none(value: str) -> Optional[int]:
    """Browsers submit '' for unset numeric inputs; treat as missing."""
    try:
        return int(value)
    except (TypeError, ValueError):
        return None

METHOD_PREAUTHORIZED = "preauthorized"
METHOD_PASS = "pass"
METHOD_OVERRIDE = "override"
METHOD_GATE_ADDED = "gate-added"


def _today_visits(db: Session, limit: int = 50):
    today = localnow().replace(hour=0, minute=0, second=0, microsecond=0)
    return db.scalars(
        select(Visit).where(Visit.ts >= today).order_by(Visit.ts.desc()).limit(limit)
    ).all()


@router.get("")
def checkin(request: Request, user: User = Depends(require_guard), db: Session = Depends(get_db)):
    pass_types = db.scalars(select(PassType).where(PassType.active).order_by(PassType.name)).all()
    units = db.scalars(select(Unit).where(Unit.active).order_by(Unit.label)).all()
    return render(
        request,
        "guard/checkin.html",
        user=user,
        pass_types=pass_types,
        units=units,
        visits=_today_visits(db),
    )


@router.post("/admit")
def admit(
    request: Request,
    background_tasks: BackgroundTasks,
    unit_id: str = Form(""),
    guest_id: str = Form(""),
    visitor_name: str = Form(...),
    visitor_plate: str = Form(""),
    visitor_license: str = Form(""),
    decision: str = Form(DECISION_ADMITTED),
    notes: str = Form(""),
    override: Optional[str] = Form(None),
    create_pass: Optional[str] = Form(None),
    pass_type_id: str = Form(""),
    add_to_list: Optional[str] = Form(None),
    visitor_email: str = Form(""),
    csrf: str = Form("", alias="_csrf"),
    user: User = Depends(require_guard),
    db: Session = Depends(get_db),
):
    verify_csrf(request, csrf)
    unit_pk = _int_or_none(unit_id)
    unit = db.get(Unit, unit_pk) if unit_pk else None
    visitor_name = visitor_name.strip()
    if not unit or not visitor_name:
        flash(request, "A unit and visitor name are required", "error")
        return RedirectResponse("/guard", status_code=303)

    guest_pk = _int_or_none(guest_id)
    guest = db.get(Guest, guest_pk) if guest_pk else None
    if guest and guest.unit_id != unit.id:
        guest = None  # never trust a cross-unit guest reference from the form

    authorized = bool(guest and guest.is_authorized_now())
    adding_to_list = bool(add_to_list) and not guest
    if decision == DECISION_ADMITTED and not authorized and not override and not adding_to_list:
        flash(
            request,
            f"{visitor_name} is not on the authorized guest list for {unit.label}. "
            "Tick the override box, or add them to the visitor list, to admit (both are logged).",
            "error",
        )
        return RedirectResponse("/guard", status_code=303)

    # Guards can add an unknown visitor to the resident's list at admission
    # time — mirrors how Gatekey guards create temporary visitors at the gate.
    # The new record is temporary, valid for the rest of today.
    gate_added = False
    if decision == DECISION_ADMITTED and adding_to_list:
        end_of_today = localnow().replace(hour=23, minute=59, second=59, microsecond=0)
        guest = Guest(
            unit_id=unit.id,
            name=visitor_name,
            kind="temporary",
            valid_until=end_of_today,
            plate=visitor_plate.strip().upper() or None,
            license_number=visitor_license.strip() or None,
            visitor_email=visitor_email.strip() or None,
        )
        db.add(guest)
        db.flush()
        gate_added = True

    if authorized or gate_added:
        method = METHOD_GATE_ADDED if gate_added else METHOD_PREAUTHORIZED
    else:
        method = METHOD_OVERRIDE
    visit = Visit(
        unit_id=unit.id,
        guest_id=guest.id if guest else None,
        guard_id=user.id,
        decision=decision,
        method=method,
        visitor_name=visitor_name,
        visitor_plate=visitor_plate.strip().upper() or None,
        visitor_license=visitor_license.strip() or None,
        notes=notes.strip() or None,
    )
    db.add(visit)

    # one-time passes are consumed by admission
    if decision == DECISION_ADMITTED and guest and guest.one_time and not guest.used_at:
        guest.used_at = localnow()

    db.commit()
    db.refresh(visit)

    if decision == DECISION_ADMITTED:
        background_tasks.add_task(notify_arrival, visit.id)
        flash(request, f"Admitted {visitor_name} for {unit.label} — resident notified")
    else:
        flash(request, f"Recorded denial of {visitor_name} for {unit.label}", "warning")

    if decision == DECISION_ADMITTED and create_pass:
        expiry = None
        ptype_pk = _int_or_none(pass_type_id)
        ptype = db.get(PassType, ptype_pk) if ptype_pk else None
        if ptype:
            expiry = localnow() + timedelta(hours=ptype.validity_hours)
        else:
            expiry = localnow() + timedelta(hours=24)
        entry_pass = EntryPass(
            unit_id=unit.id,
            guest_id=guest.id if guest else None,
            visitor_name=visitor_name,
            visitor_plate=visitor_plate.strip().upper() or None,
            visitor_license=visitor_license.strip() or None,
            pass_type_id=ptype.id if ptype else None,
            created_by_id=user.id,
            expires_at=expiry,
        )
        db.add(entry_pass)
        db.commit()
        db.refresh(entry_pass)

        recipient = (visitor_email.strip() or (guest.visitor_email if guest else "") or "").strip()
        if recipient:
            background_tasks.add_task(
                send_pass_email, recipient, visitor_name, unit.label, entry_pass.code, entry_pass.expires_at
            )
            flash(request, f"E-pass emailed to {recipient}")
        return RedirectResponse(f"/guard/pass/{entry_pass.id}/print", status_code=303)

    return RedirectResponse("/guard", status_code=303)


@router.get("/pass/{pass_id}/print")
def print_pass(request: Request, pass_id: int, user: User = Depends(require_guard), db: Session = Depends(get_db)):
    entry_pass = db.get(EntryPass, pass_id)
    if not entry_pass:
        flash(request, "Pass not found", "error")
        return RedirectResponse("/guard", status_code=303)
    return render(
        request,
        "guard/pass_print.html",
        user=user,
        p=entry_pass,
        qr_svg=qr_svg(entry_pass.code),
    )


@router.post("/pass/{pass_id}/void")
def void_pass(
    request: Request,
    pass_id: int,
    csrf: str = Form("", alias="_csrf"),
    user: User = Depends(require_guard),
    db: Session = Depends(get_db),
):
    verify_csrf(request, csrf)
    entry_pass = db.get(EntryPass, pass_id)
    if entry_pass:
        entry_pass.status = "void"
        db.commit()
        flash(request, f"Pass {entry_pass.code} voided")
    return RedirectResponse("/guard/scan", status_code=303)


# ---------- scanning ----------

@router.get("/scan")
def scan_page(request: Request, user: User = Depends(require_guard)):
    return render(request, "guard/scan.html", user=user, result=None)


@router.post("/scan")
def scan_submit(
    request: Request,
    background_tasks: BackgroundTasks,
    code: str = Form(...),
    csrf: str = Form("", alias="_csrf"),
    user: User = Depends(require_guard),
    db: Session = Depends(get_db),
):
    verify_csrf(request, csrf)
    normalized = code.strip().upper().replace(" ", "")
    entry_pass = db.scalar(select(EntryPass).where(EntryPass.code == normalized))

    if not entry_pass:
        return render(
            request, "guard/scan.html", user=user,
            result={"ok": False, "title": "Unknown code", "detail": f"No pass matches {normalized!r}"},
        )
    if not entry_pass.is_valid_now():
        reason = "expired" if entry_pass.expires_at and localnow() > entry_pass.expires_at else "voided"
        return render(
            request, "guard/scan.html", user=user,
            result={
                "ok": False,
                "title": f"Pass {reason.upper()}",
                "detail": f"{entry_pass.visitor_name} — pass for {entry_pass.unit.label} is no longer valid",
                "p": entry_pass,
            },
        )

    visit = Visit(
        unit_id=entry_pass.unit_id,
        guest_id=entry_pass.guest_id,
        pass_id=entry_pass.id,
        guard_id=user.id,
        decision=DECISION_ADMITTED,
        method=METHOD_PASS,
        visitor_name=entry_pass.visitor_name,
        visitor_plate=entry_pass.visitor_plate,
        visitor_license=entry_pass.visitor_license,
    )
    db.add(visit)
    db.commit()
    db.refresh(visit)
    background_tasks.add_task(notify_arrival, visit.id)
    return render(
        request, "guard/scan.html", user=user,
        result={"ok": True, "title": "ADMIT", "detail": f"{entry_pass.visitor_name} — guest of {entry_pass.unit.label}", "p": entry_pass},
    )


# ---------- log ----------

@router.get("/log")
def day_log(
    request: Request,
    date: str = "",
    user: User = Depends(require_guard),
    db: Session = Depends(get_db),
):
    try:
        day = datetime.fromisoformat(date) if date else localnow()
    except ValueError:
        day = localnow()
    start = day.replace(hour=0, minute=0, second=0, microsecond=0)
    end = start + timedelta(days=1)
    visits = db.scalars(
        select(Visit).where(Visit.ts >= start, Visit.ts < end).order_by(Visit.ts.desc())
    ).all()
    return render(request, "guard/log.html", user=user, visits=visits, day=start)
