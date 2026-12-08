"""High-level archive collection helpers."""

from __future__ import annotations

import json
import os
import re
import sqlite3
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from functools import partial
from pathlib import Path

from sqlalchemy import delete, select, text
from sqlalchemy.orm import Session

from wechat_cli.core.key_utils import get_key_info, strip_key_metadata
from ..collector.reader import (
    count_at_or_below,
    find_archive_msg_db_keys,
    find_message_tables,
    read_table_batch,
)
from ..collector.snapshot import Snapshot, SnapshotError, Snapshotter
from ..config import get_settings
from ..db.models import Account, Conversation, Message, MessageMedia, MessageSource, SourceShard, SyncCursor
from .media import process_message_image
from .cursors import advance_cursor, freeze_cursor, get_cursor
from .metadata import sync_metadata
from .writer import SourceConflict, upsert_messages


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
    home = Path(wechat_home) if wechat_home is not None else get_settings().wechat_cli_home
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
            if not cfg.get("db_dir"):
                continue
            db_dir = Path(cfg["db_dir"])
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
    if not cfg.get("db_dir"):
        return []
    db_dir = Path(cfg["db_dir"])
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
) -> Snapshot | None:
    key_info = get_key_info(all_keys, rel_key)
    source = db_dir / rel_key.replace("/", os.sep)
    if key_info is None or not source.exists():
        return None
    enc_key = bytes.fromhex(key_info["enc_key"])
    snapshot = snapshotter.create(rel_key, source, enc_key)
    if snapshot.coverage_uncertain:
        raise SnapshotError("WAL 覆盖范围无法验证：" + "；".join(snapshot.warnings))
    return snapshot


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
        errors["message"] = "未发现消息数据库分片"
    for source_db in all_sources:
        disk_path = disk_map.get(source_db)
        if source_db in historical and source_db not in key_map and disk_path is None:
            errors[source_db] = "历史记录中的分片文件和密钥均已缺失"
            shards[source_db] = {"status": "missing"}
            continue
        if source_db not in key_map:
            errors[source_db] = "分片文件存在，但尚未配置数据库密钥"
            shards[source_db] = {
                "status": "missing_key",
                "size": disk_path.stat().st_size if disk_path else None,
                "mtime_ns": disk_path.stat().st_mtime_ns if disk_path else None,
            }
            continue
        if disk_path is None:
            errors[source_db] = "数据库密钥存在，但分片文件已缺失"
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
            errors[source_db] = "快照缺失，或数据库密钥和文件无法读取"
            shards[source_db] = {"status": "unreadable"}
            continue
        message_paths[source_db] = str(snapshot_info.db_path)
        generation_by_db[source_db] = snapshot_info.generation
        qualities.append(snapshot_info.quality)
        stat = disk_path.stat()
        shards[source_db] = {
            "status": "present",
            "generation": snapshot_info.generation,
            "size": stat.st_size,
            "mtime_ns": stat.st_mtime_ns,
        }

    try:
        session_info = _snapshot_one(
            snapshotter, all_keys, paths.db_dir, "session/session.db"
        )
        if session_info:
            qualities.append(session_info.quality)
    except Exception as exc:
        errors["session/session.db"] = str(exc)
        session_info = None
    try:
        contact_info = _snapshot_one(
            snapshotter, all_keys, paths.db_dir, "contact/contact.db"
        )
        if contact_info:
            qualities.append(contact_info.quality)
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
        session_db=str(session_info.db_path) if session_info else None,
        contact_db=str(contact_info.db_path) if contact_info else None,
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
            qualities.append(session_info.quality)
    except Exception as exc:
        errors["session/session.db"] = str(exc)
    try:
        contact_info = _snapshot_one(
            snapshotter, all_keys, paths.db_dir, "contact/contact.db"
        )
        if contact_info:
            qualities.append(contact_info.quality)
    except Exception as exc:
        errors["contact/contact.db"] = str(exc)
    return SourceSnapshots(
        message_paths={},
        generation_by_db={},
        session_db=str(session_info.db_path) if session_info else None,
        contact_db=str(contact_info.db_path) if contact_info else None,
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
    account = db.scalar(
        select(Account).where(
            Account.source_type == "wechat",
            Account.source_identity == f"wechat:{paths.wxid}",
        )
    )
    if account is None:
        account = Account(
            wxid=paths.wxid,
            source_type="wechat",
            source_identity=f"wechat:{paths.wxid}",
            display_name=paths.wxid,
        )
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


def _generation_broke(db: Session, account_id: int, table, read_batch, batch_size: int):
    """Check old identities before writing any rows under the old generation."""
    after = 0
    while after < table.max_local_id:
        rows, errors = read_batch(after_local_id=after, limit=batch_size)
        if errors or not rows:
            return False, errors
        old_rows = db.execute(
            select(Message.local_id, Message.server_id, Message.content_hash).where(
                Message.account_id == account_id,
                Message.source_db == table.source_db,
                Message.source_table == table.source_table,
                Message.source_generation == table.source_generation,
                Message.local_id.in_([row.local_id for row in rows]),
            )
        )
        old_by_id = {local_id: (server_id, content_hash) for local_id, server_id, content_hash in old_rows}
        aliases = dict(db.execute(
            select(MessageSource.local_id, Message.server_id)
            .join(Message, Message.id == MessageSource.message_id)
            .where(
                MessageSource.account_id == account_id,
                MessageSource.source_db == table.source_db,
                MessageSource.source_table == table.source_table,
                MessageSource.source_generation == table.source_generation,
                MessageSource.local_id.in_([row.local_id for row in rows]),
                Message.server_id > 0,
            )
        ).all())
        for row in rows:
            server_id = row.server_id if row.server_id and row.server_id > 0 else None
            if server_id is not None and row.local_id in aliases and aliases[row.local_id] != server_id:
                return True, []
            old = old_by_id.get(row.local_id)
            if old is None:
                continue
            old_server_id = old[0] if old[0] and old[0] > 0 else None
            if (
                (old_server_id and server_id and old_server_id != server_id)
                or (old_server_id is None and server_id is None and old[1] != row.content_hash)
            ):
                return True, []
        after = rows[-1].local_id
    return False, []


def collection_lock_key(account_id: int) -> str:
    return f"wechat-archive:{account_id}"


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
    *,
    commit_batches: bool = False,
    progress_callback=None,
) -> CollectionStats:
    if not commit_batches:
        db.execute(
            text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"),
            {"key": collection_lock_key(account_id)},
        )
    # The Worker uses an advisory session lock across commits. This lets it
    # release the run/channel row locks between batches without sharing cursors.
    def checkpoint(seen: int = 0, inserted: int = 0) -> None:
        if guard is not None:
            if commit_batches:
                guard.checkpoint(db, seen, inserted)
            else:
                guard.check(db)
        if commit_batches:
            db.commit()

    tables, errors = find_message_tables(sources.message_paths, conversation.username)
    stats = CollectionStats(
        conversations=1,
        errors=[f"{error.source_db}: {error.message}" for error in errors],
    )
    last_progress_seen = 0
    stats.errors.extend(f"{source}：{err}" for source, err in sources.errors.items())
    source_errors = set(sources.errors) | {error.source_db for error in errors if error.source_db}
    for source_db in source_errors:
        _freeze_source_cursors(db, account_id, source_db)
    if source_errors:
        checkpoint()

    for table in tables:
        if max_messages is not None and stats.seen >= max_messages:
            stats.errors.append("达到本次消息数量上限，部分数据库分片尚未扫描")
            break
        if table.source_db in source_errors:
            continue

        cursor = get_cursor(db, account_id, table.source_db, table.source_table)
        shard_generation = sources.generation_by_db.get(table.source_db, "")
        generation = cursor.table_generation if cursor else 0
        high_watermark = cursor.last_local_id if cursor else 0
        reconcile_from = None
        full_reconcile = cursor is None
        old_count = 0
        rotated = False
        if cursor is not None:
            try:
                old_count = count_at_or_below(table, high_watermark)
            except (OSError, sqlite3.Error) as exc:
                stats.errors.append(f"{table.source_db}：{exc}")
                freeze_cursor(db, cursor)
                checkpoint()
                continue

            old_shard = (cursor.source_generation or "").split(":t", 1)[0]
            previous_count, previous_max = _parse_fingerprint(cursor.table_fingerprint)
            rotated = old_shard != shard_generation or high_watermark > table.max_local_id
            if rotated:
                generation += 1
                high_watermark = old_count = 0
            elif cursor.reconcile_status == "reconciling":
                reconcile_from = cursor.reconcile_local_id

            append_only = (
                previous_count is not None
                and previous_max is not None
                and table.row_count >= previous_count
                and (
                    table.max_local_id > previous_max
                    or (table.max_local_id == previous_max and table.row_count == previous_count)
                )
            )
            full_reconcile = (
                rotated
                or cursor.reconcile_status != "idle"
                or cursor.old_range_count != old_count
                or not append_only
                or cursor.last_full_reconcile_at is None
                or datetime.now(timezone.utc) - cursor.last_full_reconcile_at > timedelta(hours=24)
            )

        table.source_generation = f"{shard_generation}:t{generation}"
        read_batch = partial(
            read_table_batch,
            table,
            is_group=conversation.is_group,
            chat_username=conversation.username,
            chat_display_name=conversation.display_name,
            names=names,
            display_name_fn=display_name_fn,
            self_username=self_username,
        )
        if cursor is not None and not rotated and full_reconcile:
            broke, errors = _generation_broke(db, account_id, table, read_batch, batch_size)
            if errors:
                stats.errors.extend(f"{error.source_db}：{error.message}" for error in errors)
                freeze_cursor(db, cursor)
                checkpoint()
                continue
            if broke:
                generation += 1
                high_watermark = old_count = 0
                reconcile_from = None
                table.source_generation = f"{shard_generation}:t{generation}"

        after = (reconcile_from or 0) if full_reconcile else high_watermark
        while True:
            limit = batch_size
            if max_messages is not None:
                limit = min(limit, max_messages - stats.seen)
                if limit == 0:
                    stats.errors.append("达到本次消息数量上限，当前数据库分片尚未扫描完成")
                    break

            batch, errors = read_batch(after_local_id=after, limit=limit)
            if errors:
                stats.errors.extend(f"{error.source_db}：{error.message}" for error in errors)
                if cursor is not None:
                    freeze_cursor(db, cursor)
                checkpoint()
                break

            last_id = batch[-1].local_id if batch else after
            at_end = len(batch) < limit or last_id >= table.max_local_id
            reconciling = full_reconcile and not at_end
            if at_end:
                old_count = table.row_count
            elif not full_reconcile:
                old_count += len(batch)

            try:
                with db.begin_nested():
                    results = upsert_messages(db, account_id, conversation.id, batch)
                    if any(result.status == "conflict" for result in results):
                        raise SourceConflict(f"{table.source_db}/{table.source_table}: server ID conflict")
                    account = db.get(Account, account_id)
                    if account is not None:
                        for raw_message, write_result in zip(batch, results):
                            if write_result.content_updated:
                                db.execute(
                                    delete(MessageMedia).where(
                                        MessageMedia.message_id == write_result.message_id
                                    )
                                )
                            if raw_message.base_type != 3:
                                continue
                            already_available = db.scalar(
                                select(MessageMedia.id).where(
                                    MessageMedia.message_id == write_result.message_id,
                                    MessageMedia.variant == "original",
                                    MessageMedia.status == "available",
                                )
                            )
                            if already_available:
                                continue
                            try:
                                with db.begin_nested():
                                    process_message_image(
                                        db,
                                        account,
                                        db.get(Message, write_result.message_id),
                                        conversation.username,
                                    )
                            except Exception as exc:
                                stats.errors.append(
                                    f"消息 {write_result.message_id} 的图片处理失败：{type(exc).__name__}"
                                )
                    cursor = advance_cursor(
                        db,
                        account_id=account_id,
                        conversation_id=conversation.id,
                        source_db=table.source_db,
                        source_table=table.source_table,
                        last_local_id=high_watermark if reconciling else last_id,
                        last_create_time=batch[-1].create_time if batch and not reconciling else None,
                        source_generation=table.source_generation,
                        table_generation=generation,
                        table_fingerprint=f"{table.row_count}:{table.max_local_id}",
                        status="reconciling" if reconciling else "idle",
                        old_range_count=old_count,
                        full_reconcile_completed=full_reconcile and at_end,
                        reconcile_local_id=last_id if reconciling else None,
                    )
            except SourceConflict as exc:
                stats.errors.append(str(exc))
                if cursor is not None:
                    freeze_cursor(db, cursor)
                checkpoint()
                break

            seen = len(results)
            inserted = sum(result.status == "inserted" for result in results)
            checkpoint(seen, inserted)
            stats.seen += seen
            stats.inserted += inserted
            stats.updated += sum(result.status == "updated" for result in results)
            if (
                progress_callback is not None
                and stats.seen - last_progress_seen >= 10_000
            ):
                progress_callback(stats)
                last_progress_seen = stats.seen
            if at_end:
                break
            after = last_id
    return stats
