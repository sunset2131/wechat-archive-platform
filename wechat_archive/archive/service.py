"""High-level archive collection helpers."""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from wechat_cli.core.key_utils import get_key_info, strip_key_metadata
from ..collector.reader import (
    count_at_or_below,
    find_archive_msg_db_keys,
    find_message_tables,
    read_table_batch,
)
from ..collector.snapshot import Snapshotter
from ..config import get_settings
from ..db.models import Account, Conversation, Message, SourceShard, SyncCursor
from .cursors import advance_cursor, freeze_cursor, get_cursor
from .metadata import sync_metadata
from .writer import SourceConflict, upsert_message


@dataclass
class AccountPaths:
    wxid: str
    db_dir: Path
    keys_file: Path
    decrypted_dir: Path


@dataclass
class SourceSnapshots:
    message_paths: dict[str, str]
    generation_by_db: dict[str, str]
    session_db: str | None
    contact_db: str | None
    quality: str = "consistent"
    errors: dict[str, str] = field(default_factory=dict)
    shards: dict[str, dict] = field(default_factory=dict)
    cleanup: list = field(default_factory=list)


@dataclass
class CollectionStats:
    conversations: int = 0
    seen: int = 0
    inserted: int = 0
    updated: int = 0
    errors: list[str] = field(default_factory=list)

    @property
    def partial(self) -> bool:
        return bool(self.errors)


def _derive_wxid(db_dir: Path) -> str:
    return db_dir.parent.name or db_dir.name


def discover_account_paths(wechat_home: Path | None = None) -> list[AccountPaths]:
    home = Path(wechat_home) if wechat_home else Path.home() / ".wechat-cli"
    accounts: list[AccountPaths] = []
    index_file = home / "accounts.json"
    if index_file.exists():
        try:
            wxids = json.loads(index_file.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            wxids = []
        for wxid in wxids:
            config_file = home / "accounts" / wxid / "config.json"
            keys_file = home / "accounts" / wxid / "keys.json"
            if not config_file.exists() or not keys_file.exists():
                continue
            try:
                cfg = json.loads(config_file.read_text(encoding="utf-8"))
            except (json.JSONDecodeError, OSError):
                continue
            db_dir = Path(cfg.get("db_dir", ""))
            if not db_dir:
                continue
            accounts.append(
                AccountPaths(
                    wxid=wxid,
                    db_dir=db_dir,
                    keys_file=keys_file,
                    decrypted_dir=Path(cfg.get("decrypted_dir", home / "accounts" / wxid / "decrypted")),
                )
            )
        return accounts

    config_file = home / "config.json"
    keys_file = home / "all_keys.json"
    if not config_file.exists() or not keys_file.exists():
        return []
    try:
        cfg = json.loads(config_file.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return []
    db_dir = Path(cfg.get("db_dir", ""))
    if not db_dir:
        return []
    return [
        AccountPaths(
            wxid=_derive_wxid(db_dir),
            db_dir=db_dir,
            keys_file=keys_file,
            decrypted_dir=Path(cfg.get("decrypted_dir", home / "decrypted")),
        )
    ]


def _load_keys(paths: AccountPaths) -> dict:
    return strip_key_metadata(json.loads(paths.keys_file.read_text(encoding="utf-8")))


def _snapshot_one(
    snapshotter: Snapshotter,
    all_keys: dict,
    db_dir: Path,
    rel_key: str,
) -> tuple[str, str, str] | None:
    key_info = get_key_info(all_keys, rel_key)
    source = db_dir / rel_key.replace("/", os.sep)
    if key_info is None or not source.exists():
        return None
    enc_key = bytes.fromhex(key_info["enc_key"])
    snapshot = snapshotter.create(rel_key, source, enc_key)
    return str(snapshot.db_path), snapshot.generation, snapshot.quality


def _disk_shards(db_dir: Path) -> dict[str, Path]:
    message_dir = db_dir / "message"
    if not message_dir.is_dir():
        return {}
    result: dict[str, Path] = {}
    for path in message_dir.glob("message_*.db"):
        if not re.fullmatch(r"message_\d+\.db", path.name, re.IGNORECASE):
            continue
        result[f"message/{path.name.lower()}"] = path
    return result


def snapshot_sources(
    paths: AccountPaths,
    snapshotter: Snapshotter,
    db: Session | None = None,
    account_id: int | None = None,
) -> SourceSnapshots:
    all_keys = _load_keys(paths)
    key_map = {
        rel_key.replace("\\", "/").lower(): rel_key
        for rel_key in find_archive_msg_db_keys(all_keys)
    }
    disk_map = _disk_shards(paths.db_dir)
    settings = get_settings()
    if settings.shard_filter:
        allowed = {
            f"message/{item.strip().lower()}"
            for item in settings.shard_filter.split(",")
            if item.strip()
        }
        key_map = {key: value for key, value in key_map.items() if key in allowed}
        disk_map = {key: value for key, value in disk_map.items() if key in allowed}
    message_paths: dict[str, str] = {}
    generation_by_db: dict[str, str] = {}
    errors: dict[str, str] = {}
    shards: dict[str, dict] = {}
    qualities: list[str] = []

    historical: dict[str, SourceShard] = {}
    if db is not None and account_id is not None:
        for shard in db.scalars(
            select(SourceShard).where(SourceShard.account_id == account_id)
        ):
            historical[shard.source_db] = shard
        if settings.shard_filter:
            historical = {
                key: value for key, value in historical.items() if key in allowed
            }
    all_sources = sorted(set(key_map) | set(disk_map) | set(historical))
    if not all_sources:
        errors["message"] = "no message shards discovered"
    for source_db in all_sources:
        disk_path = disk_map.get(source_db)
        if source_db in historical and source_db not in key_map and disk_path is None:
            errors[source_db] = "previously registered shard disappeared (file and key missing)"
            shards[source_db] = {"status": "missing"}
            continue
        if source_db not in key_map:
            errors[source_db] = "shard exists but no key is configured"
            shards[source_db] = {
                "status": "missing_key",
                "size": disk_path.stat().st_size if disk_path else None,
                "mtime_ns": disk_path.stat().st_mtime_ns if disk_path else None,
            }
            continue
        if disk_path is None:
            errors[source_db] = "key exists but shard file is missing"
            shards[source_db] = {"status": "missing_file"}
            continue
        try:
            snapshot_info = _snapshot_one(
                snapshotter, all_keys, paths.db_dir, key_map[source_db]
            )
        except Exception as exc:
            errors[source_db] = str(exc)
            shards[source_db] = {"status": "unreadable"}
            continue
        if snapshot_info is None:
            errors[source_db] = "snapshot missing or key/db not readable"
            shards[source_db] = {"status": "unreadable"}
            continue
        db_path, generation, quality = snapshot_info
        message_paths[source_db] = db_path
        generation_by_db[source_db] = generation
        qualities.append(quality)
        stat = disk_path.stat()
        shards[source_db] = {
            "status": "present",
            "generation": generation,
            "size": stat.st_size,
            "mtime_ns": stat.st_mtime_ns,
        }

    try:
        session_info = _snapshot_one(
            snapshotter, all_keys, paths.db_dir, "session/session.db"
        )
        if session_info:
            qualities.append(session_info[2])
    except Exception as exc:
        errors["session/session.db"] = str(exc)
        session_info = None
    try:
        contact_info = _snapshot_one(
            snapshotter, all_keys, paths.db_dir, "contact/contact.db"
        )
        if contact_info:
            qualities.append(contact_info[2])
    except Exception as exc:
        errors["contact/contact.db"] = str(exc)
        contact_info = None
    quality = (
        "partial"
        if errors or any(item != "consistent" for item in qualities)
        else "consistent"
    )
    return SourceSnapshots(
        message_paths=message_paths,
        generation_by_db=generation_by_db,
        session_db=session_info[0] if session_info else None,
        contact_db=contact_info[0] if contact_info else None,
        quality=quality,
        errors=errors,
        shards=shards,
    )


def snapshot_metadata_sources(
    paths: AccountPaths,
    snapshotter: Snapshotter,
) -> SourceSnapshots:
    """Snapshot only session/contact DBs for a fast metadata refresh."""
    all_keys = _load_keys(paths)
    errors: dict[str, str] = {}
    qualities: list[str] = []
    session_info = None
    contact_info = None
    try:
        session_info = _snapshot_one(
            snapshotter, all_keys, paths.db_dir, "session/session.db"
        )
        if session_info:
            qualities.append(session_info[2])
    except Exception as exc:
        errors["session/session.db"] = str(exc)
    try:
        contact_info = _snapshot_one(
            snapshotter, all_keys, paths.db_dir, "contact/contact.db"
        )
        if contact_info:
            qualities.append(contact_info[2])
    except Exception as exc:
        errors["contact/contact.db"] = str(exc)
    return SourceSnapshots(
        message_paths={},
        generation_by_db={},
        session_db=session_info[0] if session_info else None,
        contact_db=contact_info[0] if contact_info else None,
        quality=(
            "partial"
            if errors or any(item != "consistent" for item in qualities)
            else "consistent"
        ),
        errors=errors,
    )


def record_source_shards(db: Session, account_id: int, sources: SourceSnapshots) -> None:
    now = datetime.now(timezone.utc)
    for source_db, info in sources.shards.items():
        shard = db.scalar(
            select(SourceShard).where(
                SourceShard.account_id == account_id,
                SourceShard.source_db == source_db,
            )
        )
        if shard is None:
            shard = SourceShard(account_id=account_id, source_db=source_db)
            db.add(shard)
        shard.generation = info.get("generation")
        shard.size = info.get("size")
        shard.mtime_ns = info.get("mtime_ns")
        shard.status = info.get("status", "unknown")
        shard.last_seen_at = now
    db.flush()


def ensure_account(db: Session, paths: AccountPaths) -> Account:
    account = db.scalar(select(Account).where(Account.wxid == paths.wxid))
    if account is None:
        account = Account(wxid=paths.wxid, display_name=paths.wxid)
        db.add(account)
        db.flush()
    account.db_dir = str(paths.db_dir)
    return account


def sync_account_metadata(db: Session, account_id: int, sources: SourceSnapshots):
    if not sources.session_db or not sources.contact_db:
        return None
    return sync_metadata(db, account_id, sources.session_db, sources.contact_db)


def _parse_fingerprint(value: str | None) -> tuple[int | None, int | None]:
    if not value:
        return None, None
    try:
        count, max_id = value.split(":", 1)
        return int(count), int(max_id)
    except (TypeError, ValueError):
        return None, None


def _freeze_source_cursors(db: Session, account_id: int, source_db: str) -> None:
    for cursor in db.scalars(
        select(SyncCursor).where(
            SyncCursor.account_id == account_id,
            SyncCursor.source_db == source_db,
        )
    ):
        freeze_cursor(db, cursor)


def _identity_break(
    db: Session, account_id: int, table, raw
) -> bool:
    old = db.scalar(
        select(Message).where(
            Message.account_id == account_id,
            Message.source_db == table.source_db,
            Message.source_table == table.source_table,
            Message.source_generation == table.source_generation,
            Message.local_id == raw.local_id,
        )
    )
    if old is None:
        return False
    old_server = int(old.server_id) if old.server_id and int(old.server_id) > 0 else None
    new_server = raw.server_id if raw.server_id and raw.server_id > 0 else None
    if old_server is not None and new_server is not None:
        return old_server != new_server
    if old_server is None and new_server is None:
        return old.content_hash != raw.content_hash
    return False


def collect_conversation_messages(
    db: Session,
    account_id: int,
    conversation: Conversation,
    sources: SourceSnapshots,
    names: dict[str, str],
    display_name_fn,
    self_username: str,
    batch_size: int = 500,
    max_messages: int | None = None,
    guard=None,
) -> CollectionStats:
    db.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"),
        {"key": f"wechat-archive:{account_id}"},
    )
    if guard is not None:
        guard.check(db)

    tables, errors = find_message_tables(sources.message_paths, conversation.username)
    stats = CollectionStats(
        conversations=1,
        errors=[
            f"{error.source_db}: {error.message}" if error.source_db else error.message
            for error in errors
        ],
    )

    for source_db, message in sources.errors.items():
        stats.errors.append(f"{source_db}: {message}")
        _freeze_source_cursors(db, account_id, source_db)
    for error in errors:
        if error.source_db:
            _freeze_source_cursors(db, account_id, error.source_db)

    if not tables:
        return stats

    for table in tables:
        if max_messages is not None and stats.seen >= max_messages:
            break
        if table.source_db in sources.errors:
            continue

        cursor = get_cursor(db, account_id, table.source_db, table.source_table)
        shard_generation = sources.generation_by_db.get(table.source_db, "")
        previous_shard = (
            (cursor.source_generation or "").split(":t", 1)[0] if cursor else ""
        )
        prev_count, prev_max = (
            _parse_fingerprint(cursor.table_fingerprint) if cursor else (None, None)
        )
        table_generation = cursor.table_generation if cursor else 0
        after_local_id = cursor.last_local_id if cursor else 0

        now = datetime.now(timezone.utc)
        full_due = cursor is not None and (
            cursor.last_full_reconcile_at is None
            or now - cursor.last_full_reconcile_at > timedelta(hours=24)
        )
        old_count = None
        if cursor is not None:
            try:
                old_count = count_at_or_below(table, cursor.last_local_id)
            except Exception as exc:
                stats.errors.append(f"{table.source_db}: {exc}")
                freeze_cursor(db, cursor)
                continue

        old_count_changed = cursor is not None and (
            cursor.old_range_count is None or old_count != cursor.old_range_count
        )
        resuming_full = (
            cursor is not None
            and cursor.reconcile_status == "reconciling"
            and cursor.reconcile_local_id is not None
        )
        full_reconcile = (
            cursor is None or full_due or old_count_changed or resuming_full
        )
        if cursor is not None and (
            previous_shard != shard_generation
            or after_local_id > table.max_local_id
        ):
            table_generation += 1
            after_local_id = 0
            full_reconcile = True
            resuming_full = False
        elif cursor is not None and (prev_count is None or prev_max is None):
            full_reconcile = True
            if not resuming_full:
                after_local_id = 0
        elif cursor is not None and not full_reconcile:
            if table.max_local_id > prev_max and table.row_count >= prev_count:
                pass  # normal append
            elif table.row_count != prev_count or table.max_local_id != prev_max:
                full_reconcile = True
                after_local_id = 0

        table.source_generation = f"{shard_generation}:t{table_generation}"
        if full_reconcile:
            after_local_id = (
                cursor.reconcile_local_id
                if resuming_full and cursor is not None
                else 0
            )

        generation_bumped = False
        attempt = 0
        last_id = after_local_id
        last_create_time = None
        reached_end = False
        table_failed = False

        while True:
            last_id = after_local_id
            last_create_time = None
            reached_end = False
            table_failed = False
            restart = False

            while True:
                if guard is not None:
                    guard.check(db)
                if max_messages is not None:
                    remaining = max_messages - stats.seen
                    if remaining <= 0:
                        break
                    limit = min(batch_size, remaining)
                else:
                    limit = batch_size
                batch, batch_errors = read_table_batch(
                    table,
                    after_local_id=last_id,
                    limit=limit,
                    is_group=conversation.is_group,
                    chat_username=conversation.username,
                    chat_display_name=conversation.display_name,
                    names=names,
                    display_name_fn=display_name_fn,
                    self_username=self_username,
                )
                stats.errors.extend(
                    f"{error.source_db}: {error.message}" for error in batch_errors
                )
                if batch_errors:
                    table_failed = True
                    break
                if not batch:
                    reached_end = True
                    break

                for raw in batch:
                    if full_reconcile and not generation_bumped and _identity_break(
                        db, account_id, table, raw
                    ):
                        restart = True
                        break
                    try:
                        result = upsert_message(db, account_id, conversation.id, raw)
                    except SourceConflict as exc:
                        if full_reconcile and not generation_bumped:
                            restart = True
                            break
                        stats.errors.append(str(exc))
                        table_failed = True
                        break
                    stats.seen += 1
                    if result.status == "conflict":
                        if full_reconcile and not generation_bumped:
                            restart = True
                            break
                        stats.errors.append(
                            f"{raw.source_db}/{raw.source_table} local_id={raw.local_id}: "
                            "positive server_id conflict; candidates preserved"
                        )
                        table_failed = True
                        break
                    if result.status == "inserted":
                        stats.inserted += 1
                    elif result.status == "updated":
                        stats.updated += 1
                    last_id = raw.local_id
                    last_create_time = raw.create_time
                if restart or table_failed:
                    break
                if len(batch) < limit:
                    reached_end = True
                    break
                if last_id >= table.max_local_id:
                    reached_end = True
                    break
                if max_messages is not None and stats.seen >= max_messages:
                    break

            if restart and attempt == 0:
                attempt = 1
                generation_bumped = True
                table_generation += 1
                table.source_generation = f"{shard_generation}:t{table_generation}"
                after_local_id = 0
                continue
            break

        if table_failed:
            if cursor is not None:
                freeze_cursor(db, cursor)
            continue

        completed = full_reconcile and (
            reached_end or last_id >= table.max_local_id
        )
        if full_reconcile and not completed:
            advance_cursor(
                db,
                account_id=account_id,
                conversation_id=conversation.id,
                source_db=table.source_db,
                source_table=table.source_table,
                last_local_id=cursor.last_local_id if cursor else 0,
                last_create_time=None,
                source_generation=table.source_generation,
                table_generation=table_generation,
                table_fingerprint=cursor.table_fingerprint if cursor else None,
                status="reconciling",
                old_range_count=cursor.old_range_count if cursor else None,
                full_reconcile_completed=False,
                reconcile_local_id=last_id,
            )
            continue

        if guard is not None:
            guard.check(db)
        try:
            old_count_after = count_at_or_below(table, last_id)
        except Exception as exc:
            stats.errors.append(f"{table.source_db}: {exc}")
            if cursor is not None:
                freeze_cursor(db, cursor)
            continue
        advance_cursor(
            db,
            account_id=account_id,
            conversation_id=conversation.id,
            source_db=table.source_db,
            source_table=table.source_table,
            last_local_id=last_id,
            last_create_time=last_create_time,
            source_generation=table.source_generation,
            table_generation=table_generation,
            table_fingerprint=f"{table.row_count}:{table.max_local_id}",
            status="idle",
            old_range_count=old_count_after,
            full_reconcile_completed=full_reconcile,
            reconcile_local_id=None,
        )
    return stats
