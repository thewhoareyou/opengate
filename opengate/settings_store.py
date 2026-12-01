"""Community-wide feature lockdowns, backed by the community_settings table.

Gatekey lets communities disable individual resident features (e.g. vehicle
editing). Absent keys default to enabled — lockdowns are opt-in.
"""

from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import CommunitySettings

EDIT_VEHICLES = "residents_edit_vehicles"
EDIT_VISITORS = "residents_edit_visitors"
EDIT_INFO = "residents_edit_info"

ALL_FLAGS = [EDIT_VEHICLES, EDIT_VISITORS, EDIT_INFO]


def is_enabled(db: Session, key: str) -> bool:
    row = db.get(CommunitySettings, key)
    return row is None or row.value != "0"


def set_enabled(db: Session, key: str, enabled: bool) -> None:
    row = db.get(CommunitySettings, key)
    if row is None:
        row = CommunitySettings(key=key)
        db.add(row)
    row.value = "1" if enabled else "0"
    db.commit()
