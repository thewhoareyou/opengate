"""Resident interface: guest lists, vehicles, visit history, notification prefs, directory."""

from datetime import datetime
from typing import Optional

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import RedirectResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import get_db, localnow
from ..models import GUEST_PERMANENT, GUEST_TEMPORARY, ROLE_RESIDENT, Guest, Unit, User, Vehicle, Visit
from ..security import hash_password, require_resident, verify_csrf, verify_password
from ..templating import flash, render

router = APIRouter(prefix="/resident")


def _parse_dt(value: str) -> Optional[datetime]:
    value = (value or "").strip()
    if not value:
        return None
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        return None


def _own_guest(db: Session, user: User, guest_id: int) -> Optional[Guest]:
    guest = db.get(Guest, guest_id)
    if guest and guest.unit_id == user.unit_id:
        return guest
    return None


def _own_vehicle(db: Session, user: User, vehicle_id: int) -> Optional[Vehicle]:
    vehicle = db.get(Vehicle, vehicle_id)
    if vehicle and vehicle.unit_id == user.unit_id:
        return vehicle
    return None


@router.get("")
def dashboard(request: Request, user: User = Depends(require_resident), db: Session = Depends(get_db)):
    now = localnow()
    guests = db.scalars(
        select(Guest).where(Guest.unit_id == user.unit_id).order_by(Guest.name)
    ).all()
    active_guests = [g for g in guests if g.is_authorized_now(now)]
    upcoming = [
        g for g in guests
        if g.active and g.kind == GUEST_TEMPORARY and g.valid_from and g.valid_from > now
    ]
    visits = db.scalars(
        select(Visit).where(Visit.unit_id == user.unit_id).order_by(Visit.ts.desc()).limit(10)
    ).all()
    vehicles = db.scalars(select(Vehicle).where(Vehicle.unit_id == user.unit_id, Vehicle.active)).all()
    return render(
        request,
        "resident/dashboard.html",
        user=user,
        active_guests=active_guests,
        upcoming=upcoming,
        visits=visits,
        vehicles=vehicles,
        now=now,
    )


# ---------- guests ----------

@router.get("/guests")
def guests_page(request: Request, user: User = Depends(require_resident), db: Session = Depends(get_db)):
    guests = db.scalars(
        select(Guest).where(Guest.unit_id == user.unit_id).order_by(Guest.active.desc(), Guest.name)
    ).all()
    return render(request, "resident/guests.html", user=user, guests=guests, now=localnow())


@router.post("/guests/add")
def add_guest(
    request: Request,
    name: str = Form(...),
    kind: str = Form(GUEST_TEMPORARY),
    valid_from: str = Form(""),
    valid_until: str = Form(""),
    notes: str = Form(""),
    csrf: str = Form("", alias="_csrf"),
    user: User = Depends(require_resident),
    db: Session = Depends(get_db),
):
    verify_csrf(request, csrf)
    name = name.strip()
    if not name:
        flash(request, "Guest name is required", "error")
        return RedirectResponse("/resident/guests", status_code=303)
    if kind not in (GUEST_PERMANENT, GUEST_TEMPORARY):
        kind = GUEST_TEMPORARY
    guest = Guest(
        unit_id=user.unit_id,
        name=name,
        kind=kind,
        valid_from=None if kind == GUEST_PERMANENT else _parse_dt(valid_from),
        valid_until=None if kind == GUEST_PERMANENT else _parse_dt(valid_until),
        notes=notes.strip() or None,
    )
    db.add(guest)
    db.commit()
    flash(request, f"Added {name} to your guest list")
    return RedirectResponse("/resident/guests", status_code=303)


@router.post("/guests/{guest_id}/toggle")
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
    return RedirectResponse("/resident/guests", status_code=303)


@router.post("/guests/{guest_id}/delete")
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
        db.delete(guest)
        db.commit()
        flash(request, f"Removed {guest.name} from your guest list")
    return RedirectResponse("/resident/guests", status_code=303)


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
    vehicle = _own_vehicle(db, user, vehicle_id)
    if vehicle:
        db.delete(vehicle)
        db.commit()
        flash(request, f"Removed vehicle {vehicle.plate}")
    return RedirectResponse("/resident/vehicles", status_code=303)


# ---------- history ----------

@router.get("/history")
def history(request: Request, user: User = Depends(require_resident), db: Session = Depends(get_db)):
    visits = db.scalars(
        select(Visit).where(Visit.unit_id == user.unit_id).order_by(Visit.ts.desc()).limit(200)
    ).all()
    return render(request, "resident/history.html", user=user, visits=visits)


# ---------- settings ----------

@router.get("/settings")
def settings_page(request: Request, user: User = Depends(require_resident)):
    return render(request, "resident/settings.html", user=user)


@router.post("/settings")
def save_settings(
    request: Request,
    email: str = Form(""),
    phone: str = Form(""),
    notify_email: Optional[str] = Form(None),
    ntfy_topic: str = Form(""),
    directory_opt_out: Optional[str] = Form(None),
    csrf: str = Form("", alias="_csrf"),
    user: User = Depends(require_resident),
    db: Session = Depends(get_db),
):
    verify_csrf(request, csrf)
    user.email = email.strip() or None
    user.phone = phone.strip() or None
    user.notify_email = notify_email is not None
    user.ntfy_topic = ntfy_topic.strip() or None
    user.directory_opt_out = directory_opt_out is not None
    db.commit()
    flash(request, "Settings saved")
    return RedirectResponse("/resident/settings", status_code=303)


@router.post("/settings/password")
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
    return RedirectResponse("/resident/settings", status_code=303)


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
