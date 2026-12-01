"""Admin interface: units, users, pass types, message blasts, reports, CSV export."""

import csv
import io
import secrets
from datetime import timedelta
from typing import Optional

from fastapi import APIRouter, Depends, Form, Request, UploadFile
from fastapi.responses import RedirectResponse, Response
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..db import get_db, localnow
from ..models import (
    ROLE_ADMIN,
    ROLE_GUARD,
    ROLE_RESIDENT,
    Blast,
    EntryPass,
    Guest,
    PassType,
    Unit,
    User,
    Vehicle,
    Visit,
)
from ..importer import import_residents_csv
from ..notifications import send_blast
from ..security import hash_password, require_admin, verify_csrf
from ..templating import flash, render

router = APIRouter(prefix="/admin")

ROLES = (ROLE_RESIDENT, ROLE_GUARD, ROLE_ADMIN)


# ---------- dashboard ----------

@router.get("")
def dashboard(request: Request, user: User = Depends(require_admin), db: Session = Depends(get_db)):
    week_ago = localnow() - timedelta(days=7)
    stats = {
        "units": db.scalar(select(func.count(Unit.id)).where(Unit.active)),
        "residents": db.scalar(select(func.count(User.id)).where(User.role == ROLE_RESIDENT, User.active)),
        "guards": db.scalar(select(func.count(User.id)).where(User.role == ROLE_GUARD, User.active)),
        "guests": db.scalar(select(func.count(Guest.id)).where(Guest.active)),
        "entries_7d": db.scalar(select(func.count(Visit.id)).where(Visit.ts >= week_ago, Visit.decision == "admitted")),
        "active_passes": db.scalar(select(func.count(EntryPass.id)).where(EntryPass.status == "active")),
    }
    recent = db.scalars(select(Visit).order_by(Visit.ts.desc()).limit(10)).all()
    return render(request, "admin/dashboard.html", user=user, stats=stats, recent=recent)


# ---------- units ----------

@router.get("/units")
def units_page(request: Request, user: User = Depends(require_admin), db: Session = Depends(get_db)):
    units = db.scalars(select(Unit).order_by(Unit.label)).all()
    return render(request, "admin/units.html", user=user, units=units)


@router.post("/units/add")
def add_unit(
    request: Request,
    label: str = Form(...),
    csrf: str = Form("", alias="_csrf"),
    user: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    verify_csrf(request, csrf)
    label = label.strip()
    if not label:
        flash(request, "Unit label is required", "error")
    elif db.scalar(select(Unit).where(Unit.label == label)):
        flash(request, f"{label} already exists", "error")
    else:
        db.add(Unit(label=label))
        db.commit()
        flash(request, f"Added unit {label}")
    return RedirectResponse("/admin/units", status_code=303)


@router.post("/units/{unit_id}/edit")
def edit_unit(
    request: Request,
    unit_id: int,
    label: str = Form(...),
    directions: str = Form(""),
    secret_word: str = Form(""),
    health_info: str = Form(""),
    emergency_contact: str = Form(""),
    active: Optional[str] = Form(None),
    csrf: str = Form("", alias="_csrf"),
    user: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    verify_csrf(request, csrf)
    unit = db.get(Unit, unit_id)
    if not unit:
        flash(request, "Unit not found", "error")
        return RedirectResponse("/admin/units", status_code=303)
    unit.label = label.strip() or unit.label
    unit.directions = directions.strip() or None
    unit.secret_word = secret_word.strip() or None
    unit.health_info = health_info.strip() or None
    unit.emergency_contact = emergency_contact.strip() or None
    unit.active = active is not None
    db.commit()
    flash(request, f"Updated {unit.label}")
    return RedirectResponse("/admin/units", status_code=303)


# ---------- users ----------

@router.get("/users")
def users_page(request: Request, user: User = Depends(require_admin), db: Session = Depends(get_db)):
    users = db.scalars(select(User).order_by(User.role, User.display_name)).all()
    units = db.scalars(select(Unit).where(Unit.active).order_by(Unit.label)).all()
    # surface generated passwords once, right after creation/reset
    generated = request.session.pop("generated_password", None)
    return render(request, "admin/users.html", user=user, users=users, units=units, roles=ROLES, generated=generated)


@router.post("/users/add")
def add_user(
    request: Request,
    username: str = Form(...),
    display_name: str = Form(...),
    role: str = Form(ROLE_RESIDENT),
    unit_id: str = Form(""),
    email: str = Form(""),
    phone: str = Form(""),
    csrf: str = Form("", alias="_csrf"),
    user: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    verify_csrf(request, csrf)
    username = username.strip().lower()
    try:
        unit_pk = int(unit_id) if unit_id else None
    except ValueError:
        unit_pk = None
    if role not in ROLES:
        role = ROLE_RESIDENT
    if not username or not display_name.strip():
        flash(request, "Username and display name are required", "error")
        return RedirectResponse("/admin/users", status_code=303)
    if db.scalar(select(User).where(User.username == username)):
        flash(request, f"Username {username} is taken", "error")
        return RedirectResponse("/admin/users", status_code=303)
    if role == ROLE_RESIDENT and not unit_pk:
        flash(request, "Residents must be assigned to a unit", "error")
        return RedirectResponse("/admin/users", status_code=303)

    password = secrets.token_urlsafe(9)
    db.add(
        User(
            username=username,
            password_hash=hash_password(password),
            must_change_password=True,
            display_name=display_name.strip(),
            role=role,
            unit_id=unit_pk if role == ROLE_RESIDENT else None,
            email=email.strip() or None,
            phone=phone.strip() or None,
        )
    )
    db.commit()
    request.session["generated_password"] = {"username": username, "password": password}
    flash(request, f"Created {role} account {username}")
    return RedirectResponse("/admin/users", status_code=303)


@router.post("/users/{target_id}/reset-password")
def reset_password(
    request: Request,
    target_id: int,
    csrf: str = Form("", alias="_csrf"),
    user: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    verify_csrf(request, csrf)
    target = db.get(User, target_id)
    if target:
        password = secrets.token_urlsafe(9)
        target.password_hash = hash_password(password)
        target.must_change_password = True
        db.commit()
        request.session["generated_password"] = {"username": target.username, "password": password}
        flash(request, f"Reset password for {target.username}")
    return RedirectResponse("/admin/users", status_code=303)


@router.post("/users/{target_id}/toggle")
def toggle_user(
    request: Request,
    target_id: int,
    csrf: str = Form("", alias="_csrf"),
    user: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    verify_csrf(request, csrf)
    target = db.get(User, target_id)
    if target and target.id != user.id:
        target.active = not target.active
        db.commit()
        flash(request, f"{'Reactivated' if target.active else 'Deactivated'} {target.username}")
    return RedirectResponse("/admin/users", status_code=303)


# ---------- pass types ----------

@router.get("/pass-types")
def pass_types_page(request: Request, user: User = Depends(require_admin), db: Session = Depends(get_db)):
    types = db.scalars(select(PassType).order_by(PassType.name)).all()
    return render(request, "admin/pass_types.html", user=user, types=types)


@router.post("/pass-types/add")
def add_pass_type(
    request: Request,
    name: str = Form(...),
    validity_hours: int = Form(24),
    pass_text: str = Form(""),
    csrf: str = Form("", alias="_csrf"),
    user: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    verify_csrf(request, csrf)
    name = name.strip()
    if name and not db.scalar(select(PassType).where(PassType.name == name)):
        db.add(PassType(name=name, validity_hours=max(1, validity_hours), pass_text=pass_text.strip() or None))
        db.commit()
        flash(request, f"Added pass type {name}")
    else:
        flash(request, "Name missing or already exists", "error")
    return RedirectResponse("/admin/pass-types", status_code=303)


@router.post("/pass-types/{type_id}/toggle")
def toggle_pass_type(
    request: Request,
    type_id: int,
    csrf: str = Form("", alias="_csrf"),
    user: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    verify_csrf(request, csrf)
    ptype = db.get(PassType, type_id)
    if ptype:
        ptype.active = not ptype.active
        db.commit()
    return RedirectResponse("/admin/pass-types", status_code=303)


# ---------- message blasts ----------

@router.get("/blasts")
def blasts_page(request: Request, user: User = Depends(require_admin), db: Session = Depends(get_db)):
    blasts = db.scalars(select(Blast).order_by(Blast.sent_at.desc()).limit(50)).all()
    return render(request, "admin/blasts.html", user=user, blasts=blasts)


@router.post("/blasts/send")
def send_blast_action(
    request: Request,
    subject: str = Form(...),
    body: str = Form(...),
    audience: str = Form("residents"),
    csrf: str = Form("", alias="_csrf"),
    user: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    verify_csrf(request, csrf)
    if not subject.strip() or not body.strip():
        flash(request, "Subject and body are required", "error")
        return RedirectResponse("/admin/blasts", status_code=303)
    stmt = select(User).where(User.active)
    if audience == "residents":
        stmt = stmt.where(User.role == ROLE_RESIDENT)
    recipients = db.scalars(stmt).all()
    recipients = [u for u in recipients if u.email or u.ntfy_topic]
    sent, failed = send_blast(recipients, subject.strip(), body.strip())
    db.add(Blast(sender_id=user.id, subject=subject.strip(), body=body.strip(), recipient_count=sent, failed_count=failed))
    db.commit()
    flash(request, f"Blast sent to {sent} recipient(s)" + (f", {failed} unreachable" if failed else ""))
    return RedirectResponse("/admin/blasts", status_code=303)


# ---------- CSV import ----------

@router.get("/import")
def import_page(request: Request, user: User = Depends(require_admin)):
    return render(request, "admin/import.html", user=user, result=None)


@router.post("/import")
async def import_submit(
    request: Request,
    file: UploadFile,
    csrf: str = Form("", alias="_csrf"),
    user: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    verify_csrf(request, csrf)
    content = await file.read()
    if len(content) > 2_000_000:
        flash(request, "File too large (max 2 MB)", "error")
        return RedirectResponse("/admin/import", status_code=303)
    result = import_residents_csv(db, content)
    return render(request, "admin/import.html", user=user, result=result)


# ---------- reports ----------

@router.get("/reports")
def reports(request: Request, user: User = Depends(require_admin), db: Session = Depends(get_db)):
    since = localnow() - timedelta(days=30)
    per_day = db.execute(
        select(func.date(Visit.ts), func.count(Visit.id))
        .where(Visit.ts >= since, Visit.decision == "admitted")
        .group_by(func.date(Visit.ts))
        .order_by(func.date(Visit.ts))
    ).all()
    top_visitors = db.execute(
        select(Visit.visitor_name, func.count(Visit.id))
        .where(Visit.ts >= since)
        .group_by(Visit.visitor_name)
        .order_by(func.count(Visit.id).desc())
        .limit(10)
    ).all()
    by_unit = db.execute(
        select(Unit.label, func.count(Visit.id))
        .join(Visit, Visit.unit_id == Unit.id)
        .where(Visit.ts >= since)
        .group_by(Unit.label)
        .order_by(func.count(Visit.id).desc())
        .limit(10)
    ).all()
    return render(request, "admin/reports.html", user=user, per_day=per_day, top_visitors=top_visitors, by_unit=by_unit)


# ---------- CSV export ----------

def _csv_response(filename: str, rows: list[list]) -> Response:
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerows(rows)
    return Response(
        buf.getvalue(),
        media_type="text/csv",
        headers={"Content-Disposition": f"attachment; filename={filename}"},
    )


@router.get("/export/visits.csv")
def export_visits(user: User = Depends(require_admin), db: Session = Depends(get_db)):
    visits = db.scalars(select(Visit).order_by(Visit.ts.desc())).all()
    rows = [["timestamp", "visitor", "unit", "decision", "method", "plate", "notes"]]
    for v in visits:
        rows.append([
            v.ts.isoformat(sep=" ", timespec="seconds"),
            v.visitor_name,
            v.unit.label if v.unit else "",
            v.decision,
            v.method,
            v.visitor_plate or "",
            (v.notes or "").replace("\n", " "),
        ])
    return _csv_response("visits.csv", rows)


@router.get("/export/guests.csv")
def export_guests(user: User = Depends(require_admin), db: Session = Depends(get_db)):
    guests = db.scalars(select(Guest).order_by(Guest.unit_id, Guest.name)).all()
    rows = [["unit", "guest", "kind", "valid_from", "valid_until", "active", "notes"]]
    for g in guests:
        rows.append([
            g.unit.label,
            g.name,
            g.kind,
            g.valid_from.isoformat(sep=" ", timespec="minutes") if g.valid_from else "",
            g.valid_until.isoformat(sep=" ", timespec="minutes") if g.valid_until else "",
            "yes" if g.active else "no",
            (g.notes or "").replace("\n", " "),
        ])
    return _csv_response("guests.csv", rows)


@router.get("/export/directory.csv")
def export_directory(user: User = Depends(require_admin), db: Session = Depends(get_db)):
    units = db.scalars(select(Unit).order_by(Unit.label)).all()
    rows = [["unit", "resident", "email", "phone", "vehicles"]]
    for unit in units:
        residents = [r for r in unit.residents if r.active and r.role == ROLE_RESIDENT]
        vehicles = db.scalars(select(Vehicle).where(Vehicle.unit_id == unit.id, Vehicle.active)).all()
        plates = "; ".join(f"{v.plate} ({v.description or ''})".strip() for v in vehicles)
        if not residents:
            rows.append([unit.label, "", "", "", plates])
        for r in residents:
            rows.append([unit.label, r.display_name, r.email or "", r.phone or "", plates])
    return _csv_response("directory.csv", rows)


# ---------- community settings (feature lockdowns) ----------

@router.get("/settings")
def settings_page(request: Request, user: User = Depends(require_admin), db: Session = Depends(get_db)):
    from ..settings_store import ALL_FLAGS, is_enabled

    flags = {key: is_enabled(db, key) for key in ALL_FLAGS}
    return render(request, "admin/settings.html", user=user, flags=flags)


@router.post("/settings")
async def save_settings(
    request: Request,
    csrf: str = Form("", alias="_csrf"),
    user: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    from ..settings_store import ALL_FLAGS, set_enabled

    verify_csrf(request, csrf)
    form = await request.form()
    for key in ALL_FLAGS:
        set_enabled(db, key, key in form)
    flash(request, "Community settings saved")
    return RedirectResponse("/admin/settings", status_code=303)
