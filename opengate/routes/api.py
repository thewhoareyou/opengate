"""JSON endpoints backing the guard interface's typeahead search."""

import json

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import ROLE_RESIDENT, Guest, PushSubscription, Unit, User, Vehicle
from ..security import require_guard, require_user, verify_csrf

router = APIRouter(prefix="/api")


def _unit_info(unit: Unit) -> dict:
    """Verification details the guard may need when someone is at the gate."""
    return {
        "label": unit.label,
        "secret_word": unit.secret_word or "",
        "health_info": unit.health_info or "",
        "emergency_contact": unit.emergency_contact or "",
        "pets": unit.pets or "",
        "resident_note": unit.resident_note or "",
        "directions": unit.directions or "",
        "call_in_pins": [
            f"{r.display_name}: {r.call_in_pin}"
            for r in unit.residents
            if r.active and r.call_in_pin
        ],
    }


def _like(term: str) -> str:
    escaped = term.replace("%", "").replace("_", "").strip()
    return f"%{escaped}%"


@router.get("/search")
def search(
    q: str = Query("", min_length=0, max_length=80),
    db: Session = Depends(get_db),
    _guard=Depends(require_guard),
):
    term = q.strip()
    if len(term) < 2:
        return {"results": []}
    pat = _like(term)
    results = []

    guests = db.scalars(
        select(Guest).join(Unit).where(Guest.active, Guest.name.ilike(pat)).limit(8)
    ).all()
    for g in guests:
        authorized = g.is_authorized_now()
        if g.is_denied:
            sub = f"DENIED by {g.unit.label} — do not admit without manager approval"
        else:
            sub = f"guest of {g.unit.label}" + ("" if authorized else " — NOT currently authorized")
            if g.kind == "event" and g.event:
                sub += f" (event: {g.event.name})"
        results.append(
            {
                "type": "guest",
                "guest_id": g.id,
                "unit_id": g.unit_id,
                "visitor_name": g.name,
                "visitor_email": g.visitor_email or "",
                "label": g.name,
                "sublabel": sub,
                "authorized": authorized,
                "denied": g.is_denied,
                "one_time": g.one_time,
                "unit_info": _unit_info(g.unit),
            }
        )

    residents = db.scalars(
        select(User)
        .join(Unit, User.unit_id == Unit.id)
        .where(User.role == ROLE_RESIDENT, User.active, User.display_name.ilike(pat))
        .limit(5)
    ).all()
    for r in residents:
        results.append(
            {
                "type": "resident",
                "unit_id": r.unit_id,
                "visitor_name": "",
                "photo_url": f"/photos/{r.id}" if r.photo_filename else "",
                "label": r.display_name,
                "sublabel": f"resident, {r.unit.label if r.unit else ''}",
                "authorized": True,
                "unit_info": _unit_info(r.unit) if r.unit else None,
            }
        )

    units = db.scalars(select(Unit).where(Unit.active, Unit.label.ilike(pat)).limit(5)).all()
    for u in units:
        results.append(
            {
                "type": "unit",
                "unit_id": u.id,
                "visitor_name": "",
                "label": u.label,
                "sublabel": "unit / address",
                "authorized": True,
                "unit_info": _unit_info(u),
            }
        )

    vehicles = db.scalars(
        select(Vehicle).where(
            Vehicle.active, or_(Vehicle.plate.ilike(pat), Vehicle.decal.ilike(pat))
        ).limit(5)
    ).all()
    for v in vehicles:
        results.append(
            {
                "type": "vehicle",
                "unit_id": v.unit_id,
                "visitor_name": "",
                "label": f"{v.plate} — {v.description or 'vehicle'}",
                "sublabel": f"registered to {v.unit.label}",
                "authorized": True,
                "plate": v.plate,
                "unit_info": _unit_info(v.unit),
            }
        )

    return {"results": results[:15]}


# ---------- web push subscription management ----------

@router.get("/push/public-key")
def push_public_key(db: Session = Depends(get_db), _user=Depends(require_user)):
    """The VAPID public key browsers subscribe with. Not secret — public by design."""
    from ..pushkeys import get_or_create_keypair

    _priv, pub_b64 = get_or_create_keypair(db)
    return {"publicKey": pub_b64}


class PushSubscriptionIn(BaseModel):
    endpoint: str
    keys: dict
    csrf: str = ""


@router.post("/push/subscribe")
def push_subscribe(
    request: Request,
    payload: PushSubscriptionIn,
    db: Session = Depends(get_db),
    user: User = Depends(require_user),
):
    verify_csrf(request, payload.csrf)
    if not payload.endpoint.startswith("https://") or "p256dh" not in payload.keys:
        return {"ok": False}
    existing = db.scalar(select(PushSubscription).where(PushSubscription.endpoint == payload.endpoint))
    if existing:
        existing.user_id = user.id  # same browser, possibly a different login — re-own it
        existing.keys_json = json.dumps(payload.keys)
    else:
        db.add(PushSubscription(user_id=user.id, endpoint=payload.endpoint, keys_json=json.dumps(payload.keys)))
    db.commit()
    return {"ok": True}


class PushReceiptIn(BaseModel):
    id: str = ""
    stage: str = ""
    detail: str = ""


@router.post("/push/receipt")
def push_receipt(payload: PushReceiptIn, user: User = Depends(require_user)):
    """Service-worker delivery receipt — diagnostics only, so it is just logged."""
    import logging

    clean = lambda v, n: "".join(c for c in v[:n] if c.isprintable())
    logging.getLogger("opengate.push").info(
        "push receipt user=%s id=%s stage=%s detail=%s",
        user.username, clean(payload.id, 40), clean(payload.stage, 20), clean(payload.detail, 200),
    )
    return {"ok": True}


@router.post("/push/unsubscribe")
def push_unsubscribe(
    request: Request,
    payload: PushSubscriptionIn,
    db: Session = Depends(get_db),
    user: User = Depends(require_user),
):
    verify_csrf(request, payload.csrf)
    sub = db.scalar(select(PushSubscription).where(PushSubscription.endpoint == payload.endpoint))
    if sub and sub.user_id == user.id:
        db.delete(sub)
        db.commit()
    return {"ok": True}
