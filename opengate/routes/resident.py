"""Resident interface, organized the way migrating residents already know:
visitors split by type (temporary/permanent/denied), events with guest lists,
household information, vehicles, access history, account, and notification settings.
"""

from datetime import datetime, time
from typing import Optional

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import RedirectResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import get_db, localnow
from ..models import (
    GUEST_DENIED,
    GUEST_EVENT,
    GUEST_PERMANENT,
    GUEST_TEMPORARY,
    ROLE_RESIDENT,
    Event,
    Guest,
    PassType,
    Unit,
    User,
    Vehicle,
    Visit,
)
from ..security import hash_password, require_resident, verify_csrf, verify_password
from ..templating import flash, render

router = APIRouter(prefix="/resident")

WEEKDAY_FIELDS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]


def _parse_dt(value: str) -> Optional[datetime]:
    value = (value or "").strip()
    if not value:
        return None
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        return None


def _parse_time(value: str) -> Optional[time]:
    value = (value or "").strip()
    if not value:
        return None
    try:
        parts = value.split(":")
        return time(int(parts[0]), int(parts[1]))
    except (ValueError, IndexError):
        return None


def _days_mask(form) -> Optional[str]:
    # If no day checkboxes appear in the form at all, the section was not part
    # of the submission — treat as no day restriction rather than "no days".
    if not any(f"day_{d}" in form for d in WEEKDAY_FIELDS):
        return None
    return "".join("1" if form.get(f"day_{d}") else "0" for d in WEEKDAY_FIELDS)


def _own_guest(db: Session, user: User, guest_id: int) -> Optional[Guest]:
    guest = db.get(Guest, guest_id)
    if guest and guest.unit_id == user.unit_id:
        return guest
    return None


def _own_event(db: Session, user: User, event_id: int) -> Optional[Event]:
    event = db.get(Event, event_id)
    if event and event.unit_id == user.unit_id:
        return event
    return None


def _pass_types(db: Session):
    return db.scalars(select(PassType).where(PassType.active).order_by(PassType.name)).all()


# ---------- home ----------

@router.get("")
def dashboard(request: Request, user: User = Depends(require_resident), db: Session = Depends(get_db)):
    now = localnow()
    guests = db.scalars(
        select(Guest).where(Guest.unit_id == user.unit_id, Guest.active).order_by(Guest.name)
    ).all()
    current = [g for g in guests if not g.is_denied and g.is_authorized_now(now)]
    events = db.scalars(
        select(Event).where(Event.unit_id == user.unit_id).order_by(Event.valid_from.desc()).limit(20)
    ).all()
    current_events = [e for e in events if e.is_active_now(now)]
    upcoming_events = [e for e in events if e.valid_from and e.valid_from > now]
    visits = db.scalars(
        select(Visit).where(Visit.unit_id == user.unit_id).order_by(Visit.ts.desc()).limit(10)
    ).all()
    return render(
        request, "resident/dashboard.html", user=user, current=current,
        current_events=current_events, upcoming_events=upcoming_events,
        visits=visits, now=now,
    )


# ---------- notifications feed ----------

@router.get("/notifications")
def notifications_page(request: Request, user: User = Depends(require_resident), db: Session = Depends(get_db)):
    visits = db.scalars(
        select(Visit).where(Visit.unit_id == user.unit_id).order_by(Visit.ts.desc()).limit(100)
    ).all()
    return render(request, "resident/notifications.html", user=user, visits=visits)


# ---------- visitors (temporary / permanent / denied) ----------

def _visitors_page(request, user, db, kind: str):
    guests = db.scalars(
        select(Guest)
        .where(Guest.unit_id == user.unit_id, Guest.kind == kind)
        .order_by(Guest.active.desc(), Guest.name)
    ).all()
    return render(
        request, "resident/visitors.html", user=user, guests=guests, kind=kind,
        pass_types=_pass_types(db), now=localnow(), weekday_fields=WEEKDAY_FIELDS,
    )


@router.get("/visitors/temporary")
def temporary_visitors(request: Request, user: User = Depends(require_resident), db: Session = Depends(get_db)):
    return _visitors_page(request, user, db, GUEST_TEMPORARY)


@router.get("/visitors/permanent")
def permanent_visitors(request: Request, user: User = Depends(require_resident), db: Session = Depends(get_db)):
    return _visitors_page(request, user, db, GUEST_PERMANENT)


@router.get("/visitors/denied")
def denied_visitors(request: Request, user: User = Depends(require_resident), db: Session = Depends(get_db)):
    return _visitors_page(request, user, db, GUEST_DENIED)


@router.post("/visitors/add")
async def add_visitor(
    request: Request,
    kind: str = Form(GUEST_TEMPORARY),
    name: str = Form(...),
    pass_type_id: str = Form(""),
    valid_from: str = Form(""),
    valid_until: str = Form(""),
    start_time: str = Form(""),
    end_time: str = Form(""),
    plate: str = Form(""),
    license_number: str = Form(""),
    visitor_email: str = Form(""),
    notes: str = Form(""),
    one_time: Optional[str] = Form(None),
    notify: Optional[str] = Form(None),
    csrf: str = Form("", alias="_csrf"),
    user: User = Depends(require_resident),
    db: Session = Depends(get_db),
):
    verify_csrf(request, csrf)
    if kind not in (GUEST_TEMPORARY, GUEST_PERMANENT, GUEST_DENIED):
        kind = GUEST_TEMPORARY
    back = f"/resident/visitors/{kind}"
    name = name.strip()
    if not name:
        flash(request, "Visitor name is required", "error")
        return RedirectResponse(back, status_code=303)

    try:
        pt_id = int(pass_type_id) if pass_type_id else None
    except ValueError:
        pt_id = None

    guest = Guest(
        unit_id=user.unit_id,
        name=name,
        kind=kind,
        pass_type_id=pt_id,
        valid_from=_parse_dt(valid_from) if kind == GUEST_TEMPORARY else None,
        valid_until=_parse_dt(valid_until) if kind == GUEST_TEMPORARY else None,
        start_time=_parse_time(start_time),
        end_time=_parse_time(end_time),
        days_mask=_days_mask(await request.form()),
        plate=plate.strip().upper() or None,
        license_number=license_number.strip() or None,
        visitor_email=visitor_email.strip() or None,
        notes=notes.strip() or None,
        one_time=(one_time is not None) and kind == GUEST_TEMPORARY,
        notify=notify is not None,
    )
    db.add(guest)
    db.commit()
    flash(request, f"Added {name} to your {kind} visitors list")
    return RedirectResponse(back, status_code=303)


@router.post("/visitors/{guest_id}/toggle")
def toggle_guest(
    request: Request,
    guest_id: int,
    csrf: str = Form("", alias="_csrf"),
    user: User = Depends(require_resident),
    db: Session = Depends(get_db),
):
    verify_csrf(request, csrf)
    guest = _own_guest(db, user, guest_id)
    if guest:
        guest.active = not guest.active
        db.commit()
        flash(request, f"{'Reactivated' if guest.active else 'Deactivated'} {guest.name}")
        if guest.event_id:
            return RedirectResponse(f"/resident/events/{guest.event_id}", status_code=303)
        return RedirectResponse(f"/resident/visitors/{guest.kind}", status_code=303)
    return RedirectResponse("/resident", status_code=303)


@router.post("/visitors/{guest_id}/delete")
def delete_guest(
    request: Request,
    guest_id: int,
    csrf: str = Form("", alias="_csrf"),
    user: User = Depends(require_resident),
    db: Session = Depends(get_db),
):
    verify_csrf(request, csrf)
    guest = _own_guest(db, user, guest_id)
    if guest:
        kind = guest.kind
        event_id = guest.event_id
        db.delete(guest)
        db.commit()
        flash(request, f"Removed {guest.name}")
        if event_id:
            return RedirectResponse(f"/resident/events/{event_id}", status_code=303)
        return RedirectResponse(f"/resident/visitors/{kind}", status_code=303)
    return RedirectResponse("/resident", status_code=303)


# ---------- events ----------

@router.get("/events")
def events_page(request: Request, user: User = Depends(require_resident), db: Session = Depends(get_db)):
    events = db.scalars(
        select(Event).where(Event.unit_id == user.unit_id).order_by(Event.valid_from.desc())
    ).all()
    return render(
        request, "resident/events.html", user=user, events=events,
        pass_types=_pass_types(db), now=localnow(),
    )


@router.post("/events/add")
def add_event(
    request: Request,
    name: str = Form(...),
    pass_type_id: str = Form(""),
    valid_from: str = Form(""),
    valid_until: str = Form(""),
    notes: str = Form(""),
    guest_names: str = Form(""),
    csrf: str = Form("", alias="_csrf"),
    user: User = Depends(require_resident),
    db: Session = Depends(get_db),
):
    verify_csrf(request, csrf)
    name = name.strip()
    if not name:
        flash(request, "Event name is required", "error")
        return RedirectResponse("/resident/events", status_code=303)
    try:
        pt_id = int(pass_type_id) if pass_type_id else None
    except ValueError:
        pt_id = None
    event = Event(
        unit_id=user.unit_id,
        name=name,
        pass_type_id=pt_id,
        valid_from=_parse_dt(valid_from),
        valid_until=_parse_dt(valid_until),
        notes=notes.strip() or None,
    )
    db.add(event)
    db.flush()
    added = 0
    for line in guest_names.splitlines():
        guest_name = line.strip()
        if not guest_name:
            continue
        db.add(Guest(unit_id=user.unit_id, event_id=event.id, name=guest_name, kind=GUEST_EVENT, pass_type_id=pt_id))
        added += 1
    db.commit()
    flash(request, f"Created event {name}" + (f" with {added} guests" if added else ""))
    return RedirectResponse(f"/resident/events/{event.id}", status_code=303)


@router.get("/events/{event_id}")
def event_detail(request: Request, event_id: int, user: User = Depends(require_resident), db: Session = Depends(get_db)):
    event = _own_event(db, user, event_id)
    if not event:
        flash(request, "Event not found", "error")
        return RedirectResponse("/resident/events", status_code=303)
    guests = db.scalars(select(Guest).where(Guest.event_id == event.id).order_by(Guest.name)).all()
    return render(request, "resident/event_detail.html", user=user, event=event, guests=guests, now=localnow())


@router.post("/events/{event_id}/guests/add")
def add_event_guests(
    request: Request,
    event_id: int,
    guest_names: str = Form(""),
    csrf: str = Form("", alias="_csrf"),
    user: User = Depends(require_resident),
    db: Session = Depends(get_db),
):
    verify_csrf(request, csrf)
    event = _own_event(db, user, event_id)
    if event:
        added = 0
        for line in guest_names.splitlines():
            name = line.strip()
            if not name:
                continue
            db.add(Guest(unit_id=user.unit_id, event_id=event.id, name=name, kind=GUEST_EVENT, pass_type_id=event.pass_type_id))
            added += 1
        db.commit()
        flash(request, f"Added {added} guest(s) to {event.name}")
    return RedirectResponse(f"/resident/events/{event_id}", status_code=303)


@router.post("/events/{event_id}/delete")
def delete_event(
    request: Request,
    event_id: int,
    csrf: str = Form("", alias="_csrf"),
    user: User = Depends(require_resident),
    db: Session = Depends(get_db),
):
    verify_csrf(request, csrf)
    event = _own_event(db, user, event_id)
    if event:
        for guest in db.scalars(select(Guest).where(Guest.event_id == event.id)).all():
            db.delete(guest)
        db.delete(event)
        db.commit()
        flash(request, f"Deleted event {event.name}")
    return RedirectResponse("/resident/events", status_code=303)


# ---------- vehicles ----------

@router.get("/vehicles")
def vehicles_page(request: Request, user: User = Depends(require_resident), db: Session = Depends(get_db)):
    vehicles = db.scalars(
        select(Vehicle).where(Vehicle.unit_id == user.unit_id).order_by(Vehicle.active.desc(), Vehicle.plate)
    ).all()
    return render(request, "resident/vehicles.html", user=user, vehicles=vehicles)


@router.post("/vehicles/add")
def add_vehicle(
    request: Request,
    plate: str = Form(...),
    description: str = Form(""),
    csrf: str = Form("", alias="_csrf"),
    user: User = Depends(require_resident),
    db: Session = Depends(get_db),
):
    verify_csrf(request, csrf)
    plate = plate.strip().upper()
    if not plate:
        flash(request, "Plate is required", "error")
        return RedirectResponse("/resident/vehicles", status_code=303)
    db.add(Vehicle(unit_id=user.unit_id, plate=plate, description=description.strip() or None))
    db.commit()
    flash(request, f"Registered vehicle {plate}")
    return RedirectResponse("/resident/vehicles", status_code=303)


@router.post("/vehicles/{vehicle_id}/delete")
def delete_vehicle(
    request: Request,
    vehicle_id: int,
    csrf: str = Form("", alias="_csrf"),
    user: User = Depends(require_resident),
    db: Session = Depends(get_db),
):
    verify_csrf(request, csrf)
    vehicle = db.get(Vehicle, vehicle_id)
    if vehicle and vehicle.unit_id == user.unit_id:
        db.delete(vehicle)
        db.commit()
        flash(request, f"Removed vehicle {vehicle.plate}")
    return RedirectResponse("/resident/vehicles", status_code=303)


# ---------- household information ----------

@router.get("/information")
def information_page(request: Request, user: User = Depends(require_resident)):
    return render(request, "resident/information.html", user=user)


@router.post("/information")
def save_information(
    request: Request,
    secret_word: str = Form(""),
    health_info: str = Form(""),
    emergency_contact: str = Form(""),
    pets: str = Form(""),
    resident_note: str = Form(""),
    csrf: str = Form("", alias="_csrf"),
    user: User = Depends(require_resident),
    db: Session = Depends(get_db),
):
    verify_csrf(request, csrf)
    unit = db.get(Unit, user.unit_id)
    if unit:
        unit.secret_word = secret_word.strip() or None
        unit.health_info = health_info.strip() or None
        unit.emergency_contact = emergency_contact.strip() or None
        unit.pets = pets.strip() or None
        unit.resident_note = resident_note.strip() or None
        db.commit()
        flash(request, "Household information saved — guards see it at check-in")
    return RedirectResponse("/resident/information", status_code=303)


# ---------- access history ----------

@router.get("/history")
def history(request: Request, user: User = Depends(require_resident), db: Session = Depends(get_db)):
    visits = db.scalars(
        select(Visit).where(Visit.unit_id == user.unit_id).order_by(Visit.ts.desc()).limit(200)
    ).all()
    return render(request, "resident/history.html", user=user, visits=visits)


# ---------- account ----------

@router.get("/account")
def account_page(request: Request, user: User = Depends(require_resident)):
    return render(request, "resident/account.html", user=user)


@router.post("/account")
def save_account(
    request: Request,
    email: str = Form(""),
    phone: str = Form(""),
    call_in_pin: str = Form(""),
    notify_email: Optional[str] = Form(None),
    ntfy_topic: str = Form(""),
    directory_opt_out: Optional[str] = Form(None),
    csrf: str = Form("", alias="_csrf"),
    user: User = Depends(require_resident),
    db: Session = Depends(get_db),
):
    verify_csrf(request, csrf)
    pin = call_in_pin.strip()
    if pin and (not pin.isdigit() or len(pin) < 4):
        flash(request, "Call-in PIN must be at least 4 digits", "error")
        return RedirectResponse("/resident/account", status_code=303)
    user.email = email.strip() or None
    user.phone = phone.strip() or None
    user.call_in_pin = pin or None
    user.notify_email = notify_email is not None
    user.ntfy_topic = ntfy_topic.strip() or None
    user.directory_opt_out = directory_opt_out is not None
    db.commit()
    flash(request, "Account saved")
    return RedirectResponse("/resident/account", status_code=303)


@router.post("/account/password")
def change_password(
    request: Request,
    current_password: str = Form(...),
    new_password: str = Form(...),
    csrf: str = Form("", alias="_csrf"),
    user: User = Depends(require_resident),
    db: Session = Depends(get_db),
):
    verify_csrf(request, csrf)
    if not verify_password(current_password, user.password_hash):
        flash(request, "Current password is incorrect", "error")
    elif len(new_password) < 8:
        flash(request, "New password must be at least 8 characters", "error")
    else:
        user.password_hash = hash_password(new_password)
        db.commit()
        flash(request, "Password changed")
    return RedirectResponse("/resident/account", status_code=303)


# ---------- directory ----------

@router.get("/directory")
def directory(request: Request, user: User = Depends(require_resident), db: Session = Depends(get_db)):
    units = db.scalars(select(Unit).where(Unit.active).order_by(Unit.label)).all()
    rows = []
    for unit in units:
        visible = [
            r for r in unit.residents
            if r.active and r.role == ROLE_RESIDENT and not r.directory_opt_out
        ]
        rows.append({"unit": unit, "residents": visible})
    return render(request, "resident/directory.html", user=user, rows=rows)
