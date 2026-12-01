"""Resident interface, organized the way migrating residents already know:
visitors split by type (temporary/permanent/denied), events with guest lists,
household information, vehicles, access history, account, and notification settings.
"""

from datetime import datetime, time
from typing import Optional

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import RedirectResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from datetime import timedelta

from ..db import get_db, localnow
from ..models import (
    GUEST_DENIED,
    GUEST_EVENT,
    GUEST_PERMANENT,
    GUEST_TEMPORARY,
    ROLE_RESIDENT,
    Contact,
    EntryPass,
    Event,
    Guest,
    PassType,
    Unit,
    User,
    Vehicle,
    Visit,
)
from ..notifications import send_pass_email
import secrets as _secrets

from ..security import hash_password, require_resident, verify_csrf, verify_password
from ..settings_store import EDIT_INFO, EDIT_VEHICLES, EDIT_VISITORS, is_enabled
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


PERMISSIONS = [
    ("manage_visitors", "Manage visitors & events"),
    ("manage_vehicles", "Manage vehicles"),
    ("manage_info", "Edit household information"),
    ("manage_contacts", "Manage contacts"),
    ("manage_household", "Manage additional residents"),
    ("view_history", "View access history"),
]


def _perm(user: User, permission: str) -> None:
    """Additional residents can be restricted per-feature. Full-access users pass through."""
    if not user.can(permission):
        raise HTTPException(status_code=403, detail="Your account does not have permission for this")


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


def _email_contacts(db: Session, unit_id: int):
    return db.scalars(
        select(Contact).where(Contact.unit_id == unit_id, Contact.active, Contact.kind == "email")
    ).all()


def _selected_contact_ids(guest: Guest) -> list:
    import json

    if not guest or not guest.notify_contact_ids:
        return []
    try:
        return [int(i) for i in json.loads(guest.notify_contact_ids)]
    except (ValueError, TypeError):
        return []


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
    _perm(user, "view_history")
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
        email_contacts=_email_contacts(db, user.unit_id), selected_contact_ids=None,
        edit_locked=not is_enabled(db, EDIT_VISITORS),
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
    _perm(user, "manage_visitors")
    if not is_enabled(db, EDIT_VISITORS):
        flash(request, "Adding/editing visitors has been disabled by your community", "error")
        return RedirectResponse("/resident", status_code=303)
    if kind not in (GUEST_TEMPORARY, GUEST_PERMANENT, GUEST_DENIED):
        kind = GUEST_TEMPORARY
    back = f"/resident/visitors/{kind}"
    name = name.strip()
    if not name:
        flash(request, "Visitor name is required", "error")
        return RedirectResponse(back, status_code=303)

    form = await request.form()
    guest = Guest(unit_id=user.unit_id, kind=kind)
    _apply_guest_form(
        guest, form, name=name, pass_type_id=pass_type_id, valid_from=valid_from,
        valid_until=valid_until, start_time=start_time, end_time=end_time,
        plate=plate, license_number=license_number, visitor_email=visitor_email,
        notes=notes, one_time=one_time, notify=notify,
    )
    db.add(guest)
    db.commit()
    flash(request, f"Added {name} to your {kind} visitors list")
    return RedirectResponse(back, status_code=303)


def _apply_guest_form(
    guest: Guest, form, *, name, pass_type_id, valid_from, valid_until,
    start_time, end_time, plate, license_number, visitor_email, notes, one_time, notify,
) -> None:
    """Shared parsing for add/edit. Checkbox absence semantics matter:
    unchecked HTML checkboxes submit nothing, so callers must pass the raw form."""
    try:
        pt_id = int(pass_type_id) if pass_type_id else None
    except ValueError:
        pt_id = None
    guest.name = name.strip()
    guest.pass_type_id = pt_id
    guest.valid_from = _parse_dt(valid_from) if guest.kind == GUEST_TEMPORARY else None
    guest.valid_until = _parse_dt(valid_until) if guest.kind == GUEST_TEMPORARY else None
    guest.start_time = _parse_time(start_time)
    guest.end_time = _parse_time(end_time)
    guest.days_mask = _days_mask(form)
    guest.plate = plate.strip().upper() or None
    guest.license_number = license_number.strip() or None
    guest.visitor_email = visitor_email.strip() or None
    guest.notes = notes.strip() or None
    guest.one_time = (one_time is not None) and guest.kind == GUEST_TEMPORARY
    guest.notify = notify is not None
    # per-contact routing: checkboxes contact_<id>; absent section = default routing
    import json

    contact_ids = [int(k.split("_")[1]) for k in form.keys() if k.startswith("contact_") and k.split("_")[1].isdigit()]
    if contact_ids:
        guest.notify_contact_ids = json.dumps(contact_ids)


# ---------- visitor editing ----------

@router.get("/visitors/{guest_id}/edit")
def edit_visitor_form(
    request: Request, guest_id: int,
    user: User = Depends(require_resident), db: Session = Depends(get_db),
):
    guest = _own_guest(db, user, guest_id)
    if not guest or guest.event_id:
        return RedirectResponse("/resident", status_code=303)
    return render(
        request, "resident/visitor_edit.html", user=user, g=guest, kind=guest.kind,
        pass_types=_pass_types(db), weekday_fields=WEEKDAY_FIELDS,
        email_contacts=_email_contacts(db, user.unit_id),
        selected_contact_ids=_selected_contact_ids(guest),
    )


@router.post("/visitors/{guest_id}/edit")
async def edit_visitor(
    request: Request,
    guest_id: int,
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
    _perm(user, "manage_visitors")
    if not is_enabled(db, EDIT_VISITORS):
        flash(request, "Adding/editing visitors has been disabled by your community", "error")
        return RedirectResponse("/resident", status_code=303)
    guest = _own_guest(db, user, guest_id)
    if not guest:
        return RedirectResponse("/resident", status_code=303)
    back = f"/resident/visitors/{guest.kind}"
    if not name.strip():
        flash(request, "Visitor name is required", "error")
        return RedirectResponse(back, status_code=303)
    _apply_guest_form(
        guest, await request.form(), name=name, pass_type_id=pass_type_id,
        valid_from=valid_from, valid_until=valid_until, start_time=start_time,
        end_time=end_time, plate=plate, license_number=license_number,
        visitor_email=visitor_email, notes=notes, one_time=one_time, notify=notify,
    )
    db.commit()
    flash(request, f"Updated {guest.name}")
    return RedirectResponse(back, status_code=303)


# ---------- resident-issued e-passes ----------

@router.post("/visitors/{guest_id}/send-pass")
def send_visitor_pass(
    request: Request,
    guest_id: int,
    csrf: str = Form("", alias="_csrf"),
    user: User = Depends(require_resident),
    db: Session = Depends(get_db),
):
    from fastapi import BackgroundTasks
    verify_csrf(request, csrf)
    _perm(user, "manage_visitors")
    guest = _own_guest(db, user, guest_id)
    back = f"/resident/visitors/{guest.kind}" if guest else "/resident"
    if not guest or guest.event_id or guest.is_denied:
        return RedirectResponse(back, status_code=303)
    if not guest.visitor_email:
        flash(request, f"Add an email address for {guest.name} first (edit visitor)", "error")
        return RedirectResponse(back, status_code=303)
    # expiry: pass type validity if set, else the visitor's own window end, else 48h
    if guest.pass_type:
        expiry = localnow() + timedelta(hours=guest.pass_type.validity_hours)
    elif guest.valid_until:
        expiry = guest.valid_until
    else:
        expiry = localnow() + timedelta(hours=48)
    entry_pass = EntryPass(
        unit_id=user.unit_id, guest_id=guest.id, visitor_name=guest.name,
        visitor_plate=guest.plate, pass_type_id=guest.pass_type_id,
        created_by_id=user.id, expires_at=expiry,
    )
    db.add(entry_pass)
    db.commit()
    if send_pass_email(guest.visitor_email, guest.name, user.unit.label, entry_pass.code, expiry):
        flash(request, f"E-pass emailed to {guest.visitor_email}")
    else:
        flash(request, f"Pass created (code {entry_pass.code}) but email is not configured — share the code with your visitor", "warning")
    return RedirectResponse(back, status_code=303)


# ---------- previous visitors ----------

@router.get("/visitors/previous")
def previous_visitors(request: Request, user: User = Depends(require_resident), db: Session = Depends(get_db)):
    now = localnow()
    guests = db.scalars(
        select(Guest).where(Guest.unit_id == user.unit_id).order_by(Guest.name)
    ).all()
    # "previous" = inactive, expired temporary, or consumed one-time passes
    previous = [
        g for g in guests
        if not g.active
        or (g.one_time and g.used_at)
        or (g.kind == GUEST_TEMPORARY and g.valid_until and g.valid_until < now)
    ]
    return render(
        request, "resident/previous.html", user=user, guests=previous,
        now=now, weekday_fields=WEEKDAY_FIELDS,
    )


@router.post("/visitors/{guest_id}/toggle")
def toggle_guest(
    request: Request,
    guest_id: int,
    csrf: str = Form("", alias="_csrf"),
    user: User = Depends(require_resident),
    db: Session = Depends(get_db),
):
    verify_csrf(request, csrf)
    _perm(user, "manage_visitors")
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
    _perm(user, "manage_visitors")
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


# ---------- contacts (My Contacts) ----------

def _unit_contacts(db: Session, unit_id: int):
    return db.scalars(
        select(Contact).where(Contact.unit_id == unit_id, Contact.active).order_by(Contact.is_primary.desc(), Contact.label)
    ).all()


@router.get("/contacts")
def contacts_page(request: Request, user: User = Depends(require_resident), db: Session = Depends(get_db)):
    return render(request, "resident/contacts.html", user=user, contacts=_unit_contacts(db, user.unit_id))


@router.post("/contacts/add")
def add_contact(
    request: Request,
    label: str = Form(...),
    kind: str = Form("mobile"),
    value: str = Form(...),
    is_primary: Optional[str] = Form(None),
    csrf: str = Form("", alias="_csrf"),
    user: User = Depends(require_resident),
    db: Session = Depends(get_db),
):
    verify_csrf(request, csrf)
    _perm(user, "manage_contacts")
    if kind not in ("mobile", "landline", "email"):
        kind = "mobile"
    if not label.strip() or not value.strip():
        flash(request, "Label and value are required", "error")
        return RedirectResponse("/resident/contacts", status_code=303)
    if is_primary:
        for c in _unit_contacts(db, user.unit_id):
            c.is_primary = False
    db.add(Contact(
        unit_id=user.unit_id, label=label.strip(), kind=kind,
        value=value.strip(), is_primary=is_primary is not None,
    ))
    db.commit()
    flash(request, f"Added contact {label.strip()}")
    return RedirectResponse("/resident/contacts", status_code=303)


@router.post("/contacts/{contact_id}/delete")
def delete_contact(
    request: Request,
    contact_id: int,
    csrf: str = Form("", alias="_csrf"),
    user: User = Depends(require_resident),
    db: Session = Depends(get_db),
):
    verify_csrf(request, csrf)
    _perm(user, "manage_contacts")
    contact = db.get(Contact, contact_id)
    if contact and contact.unit_id == user.unit_id:
        contact.active = False
        db.commit()
        flash(request, f"Removed contact {contact.label}")
    return RedirectResponse("/resident/contacts", status_code=303)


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
    _perm(user, "manage_visitors")
    if not is_enabled(db, EDIT_VISITORS):
        flash(request, "Adding/editing visitors has been disabled by your community", "error")
        return RedirectResponse("/resident", status_code=303)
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
    _perm(user, "manage_visitors")
    if not is_enabled(db, EDIT_VISITORS):
        flash(request, "Adding/editing visitors has been disabled by your community", "error")
        return RedirectResponse("/resident", status_code=303)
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
    _perm(user, "manage_visitors")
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
    return render(request, "resident/vehicles.html", user=user, vehicles=vehicles,
                  edit_locked=not is_enabled(db, EDIT_VEHICLES))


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
    _perm(user, "manage_vehicles")
    if not is_enabled(db, EDIT_VEHICLES):
        flash(request, "Adding vehicles has been disabled by your community", "error")
        return RedirectResponse("/resident/vehicles", status_code=303)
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
    _perm(user, "manage_vehicles")
    vehicle = db.get(Vehicle, vehicle_id)
    if vehicle and vehicle.unit_id == user.unit_id:
        db.delete(vehicle)
        db.commit()
        flash(request, f"Removed vehicle {vehicle.plate}")
    return RedirectResponse("/resident/vehicles", status_code=303)


# ---------- household information ----------

@router.get("/information")
def information_page(request: Request, user: User = Depends(require_resident), db: Session = Depends(get_db)):
    return render(request, "resident/information.html", user=user,
                  edit_locked=not is_enabled(db, EDIT_INFO))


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
    _perm(user, "manage_info")
    if not is_enabled(db, EDIT_INFO):
        flash(request, "Editing household information has been disabled by your community", "error")
        return RedirectResponse("/resident/information", status_code=303)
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
    _perm(user, "view_history")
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


@router.post("/account/test-notification")
def test_notification(
    request: Request,
    csrf: str = Form("", alias="_csrf"),
    user: User = Depends(require_resident),
):
    """Send a live test through the resident's configured channels so they can
    confirm alerts actually reach their phone before relying on them."""
    verify_csrf(request, csrf)
    from ..config import settings
    from ..notifications import send_email, send_webpush

    devices = send_webpush(
        user.id,
        f"{settings.community_name} test alert",
        "This is how visitor arrival alerts will appear on this device.",
        url="/resident",
    )
    parts = []
    if devices:
        parts.append(f"push sent to {devices} device{'s' if devices != 1 else ''}")
    else:
        parts.append("no push devices registered — tap Enable push notifications first")
    if user.notify_email and user.email:
        ok = send_email(
            user.email,
            f"{settings.community_name} test alert",
            "This is how visitor arrival alert emails will look.",
        )
        parts.append("test email sent" if ok else "email configured but sending failed — ask your admin")
    flash(request, "Test: " + "; ".join(parts))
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
        user.must_change_password = False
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


# ---------- additional residents (household sub-accounts) ----------

@router.get("/household")
def household_page(request: Request, user: User = Depends(require_resident), db: Session = Depends(get_db)):
    members = [u for u in user.unit.residents if u.role == ROLE_RESIDENT]
    members.sort(key=lambda u: (u.id != user.id, u.display_name))
    generated = request.session.pop("generated_password", None)
    return render(
        request, "resident/household.html", user=user, members=members,
        permissions=PERMISSIONS, generated=generated,
    )


@router.post("/household/add")
async def add_household_member(
    request: Request,
    username: str = Form(...),
    display_name: str = Form(...),
    relation: str = Form(""),
    email: str = Form(""),
    csrf: str = Form("", alias="_csrf"),
    user: User = Depends(require_resident),
    db: Session = Depends(get_db),
):
    verify_csrf(request, csrf)
    _perm(user, "manage_household")
    username = username.strip().lower()
    if not username or not display_name.strip():
        flash(request, "Username and name are required", "error")
        return RedirectResponse("/resident/household", status_code=303)
    if db.scalar(select(User).where(User.username == username)):
        flash(request, f"Username {username} is taken", "error")
        return RedirectResponse("/resident/household", status_code=303)
    import json

    form = await request.form()
    perms = {key: (f"perm_{key}" in form) for key, _label in PERMISSIONS}
    password = _secrets.token_urlsafe(9)
    member = User(
        username=username,
        password_hash=hash_password(password),
        must_change_password=True,
        display_name=display_name.strip(),
        role=ROLE_RESIDENT,
        unit_id=user.unit_id,
        email=email.strip() or None,
        relation=relation.strip() or None,
        permissions=json.dumps(perms),
    )
    db.add(member)
    db.commit()
    request.session["generated_password"] = {"username": username, "password": password}
    flash(request, f"Added {display_name.strip()} — give them the one-time password below")
    return RedirectResponse("/resident/household", status_code=303)


@router.post("/household/{member_id}/permissions")
async def update_member_permissions(
    request: Request,
    member_id: int,
    csrf: str = Form("", alias="_csrf"),
    user: User = Depends(require_resident),
    db: Session = Depends(get_db),
):
    verify_csrf(request, csrf)
    _perm(user, "manage_household")
    import json

    member = db.get(User, member_id)
    if not member or member.unit_id != user.unit_id or member.role != ROLE_RESIDENT:
        return RedirectResponse("/resident/household", status_code=303)
    if member.id == user.id:
        flash(request, "You always have full access to your own account", "warning")
        return RedirectResponse("/resident/household", status_code=303)
    form = await request.form()
    perms = {key: (f"perm_{key}" in form) for key, _label in PERMISSIONS}
    member.permissions = json.dumps(perms)
    db.commit()
    flash(request, f"Updated permissions for {member.display_name}")
    return RedirectResponse("/resident/household", status_code=303)


@router.post("/household/{member_id}/toggle")
def toggle_household_member(
    request: Request,
    member_id: int,
    csrf: str = Form("", alias="_csrf"),
    user: User = Depends(require_resident),
    db: Session = Depends(get_db),
):
    verify_csrf(request, csrf)
    _perm(user, "manage_household")
    member = db.get(User, member_id)
    if member and member.unit_id == user.unit_id and member.id != user.id and member.role == ROLE_RESIDENT:
        member.active = not member.active
        db.commit()
        flash(request, f"{'Reactivated' if member.active else 'Deactivated'} {member.display_name}")
    return RedirectResponse("/resident/household", status_code=303)


# ---------- resident photo ----------

_ALLOWED_PHOTO_TYPES = {"image/jpeg": ".jpg", "image/png": ".png", "image/webp": ".webp"}
_MAX_PHOTO_BYTES = 5 * 1024 * 1024


@router.post("/account/photo")
async def upload_photo(
    request: Request,
    csrf: str = Form("", alias="_csrf"),
    user: User = Depends(require_resident),
    db: Session = Depends(get_db),
):
    from pathlib import Path

    from ..config import settings

    verify_csrf(request, csrf)
    form = await request.form()
    upload = form.get("photo")
    if not upload or not hasattr(upload, "content_type"):
        flash(request, "Choose a photo file first", "error")
        return RedirectResponse("/resident/account", status_code=303)
    ext = _ALLOWED_PHOTO_TYPES.get(upload.content_type)
    if not ext:
        flash(request, "Photo must be JPEG, PNG or WebP", "error")
        return RedirectResponse("/resident/account", status_code=303)
    data = await upload.read()
    if len(data) > _MAX_PHOTO_BYTES:
        flash(request, "Photo must be under 5 MB", "error")
        return RedirectResponse("/resident/account", status_code=303)
    photos_dir = Path(settings.photos_dir)
    photos_dir.mkdir(parents=True, exist_ok=True)
    filename = f"{user.id}{ext}"
    # remove any prior photo with a different extension
    for old in photos_dir.glob(f"{user.id}.*"):
        old.unlink()
    (photos_dir / filename).write_bytes(data)
    user.photo_filename = filename
    db.commit()
    flash(request, "Photo updated — the guard can use it to verify you")
    return RedirectResponse("/resident/account", status_code=303)
