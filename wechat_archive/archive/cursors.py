"""Per-shard/table sync cursors."""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db.models import SyncCursor


def get_cursor(
    db: Session, account_id: int, source_db: str, source_table: str
) -> SyncCursor | None:
    return db.scalar(
        select(SyncCursor).where(
            SyncCursor.account_id == account_id,
            SyncCursor.source_db == source_db,
            SyncCursor.source_table == source_table,
        )
    )


def advance_cursor(
    db: Session,
    *,
    account_id: int,
    conversation_id: int | None,
    source_db: str,
    source_table: str,
    last_local_id: int,
    last_create_time: int | float | None,
    source_generation: str | None,
    table_generation: int,
    table_fingerprint: str | None,
    status: str = "idle",
    old_range_count: int | None = None,
    full_reconcile_completed: bool = False,
    reconcile_local_id: int | None = None,
    last_source_message_id: str | None = None,
) -> SyncCursor:
    cursor = get_cursor(db, account_id, source_db, source_table)
    if cursor is None:
        cursor = SyncCursor(
            account_id=account_id,
            conversation_id=conversation_id,
            source_db=source_db,
            source_table=source_table,
            last_local_id=last_local_id,
            last_source_message_id=last_source_message_id,
            last_create_time=(
                datetime.fromtimestamp(last_create_time, tz=timezone.utc)
                if last_create_time
                else None
            ),
            source_generation=source_generation,
            table_generation=table_generation,
            table_fingerprint=table_fingerprint,
            reconcile_status=status,
            old_range_count=old_range_count,
            reconcile_local_id=reconcile_local_id,
            last_full_reconcile_at=(
                datetime.now(timezone.utc) if full_reconcile_completed else None
            ),
            last_checked_at=datetime.now(timezone.utc),
        )
        db.add(cursor)
    else:
        cursor.conversation_id = conversation_id
        cursor.last_local_id = last_local_id
        if last_source_message_id is not None:
            cursor.last_source_message_id = last_source_message_id
        if last_create_time is not None:
            cursor.last_create_time = datetime.fromtimestamp(
                last_create_time, tz=timezone.utc
            )
        cursor.source_generation = source_generation
        cursor.table_generation = table_generation
        cursor.table_fingerprint = table_fingerprint
        cursor.reconcile_status = status
        if old_range_count is not None:
            cursor.old_range_count = old_range_count
        if reconcile_local_id is not None:
            cursor.reconcile_local_id = reconcile_local_id
        if full_reconcile_completed:
            cursor.reconcile_local_id = None
            cursor.last_full_reconcile_at = datetime.now(timezone.utc)
        cursor.last_checked_at = datetime.now(timezone.utc)
    db.flush()
    return cursor


def freeze_cursor(db: Session, cursor: SyncCursor) -> None:
    cursor.reconcile_status = "frozen"
    db.flush()
