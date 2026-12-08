"""Persistent administrator policy for copy-snapshot quality handling."""

from __future__ import annotations

from sqlalchemy.orm import Session

from ..config import get_settings
from ..db.models import AppSetting

SETTING_KEY = "snapshot_policy"


def allow_partial_snapshot(db: Session) -> bool:
    row = db.get(AppSetting, SETTING_KEY)
    if row is None or "allow_partial_snapshot" not in (row.value or {}):
        return get_settings().allow_partial_snapshot
    return bool(row.value["allow_partial_snapshot"])


def set_allow_partial_snapshot(db: Session, enabled: bool) -> bool:
    row = db.get(AppSetting, SETTING_KEY)
    if row is None:
        row = AppSetting(key=SETTING_KEY, value={})
        db.add(row)
    row.value = {"allow_partial_snapshot": enabled}
    db.commit()
    return enabled
