"""Continuously archive exact image matches from account temp directories."""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

from sqlalchemy import and_, exists, func, or_, select

from ..archive.media import process_temp_image_candidate, _account_config_path
from ..archive.temp_media import TempImageCacheEntry, index_temp_images
from ..config import get_settings
from ..db.models import Account, ChannelSource, Message, MessageMedia
from ..db.session import advisory_session, session_scope
from ..logging import get_logger

logger = get_logger(__name__)
SCAN_INTERVAL_SECONDS = 5
MAX_FILES_PER_PASS = 256
MAX_BYTES_PER_PASS = 64 * 1024 * 1024


@dataclass
class _AccountScanState:
    root: Path
    cursor: str | None = None
    cache: dict[str, TempImageCacheEntry] = field(default_factory=dict)
    last_scan_at: float = 0.0


_states: dict[int, _AccountScanState] = {}
_state_lock = threading.RLock()
_last_account_id: int | None = None


def _wechat_root(account: Account) -> Path | None:
    if not account.db_dir:
        return None
    db_dir = Path(account.db_dir)
    return db_dir.parent if db_dir.name.lower() == "db_storage" else db_dir


def _next_account_id(db, requested_id: int | None) -> int | None:
    if requested_id is not None:
        return db.scalar(select(Account.id).where(Account.id == requested_id, Account.source_type == "wechat"))

    has_authorized_images = (
        select(Message.id)
        .join(
            ChannelSource,
            and_(
                ChannelSource.conversation_id == Message.conversation_id,
                ChannelSource.account_id == Message.account_id,
            ),
        )
        .where(
            Message.account_id == Account.id,
            Message.base_type == 3,
        )
        .exists()
    )
    has_unavailable_original = ~exists(
        select(MessageMedia.id).where(
            MessageMedia.message_id == Message.id,
            MessageMedia.variant == "original",
            MessageMedia.status == "available",
        )
    )
    account_ids = db.scalars(
        select(Account.id)
        .where(
            Account.source_type == "wechat",
            Account.db_dir.is_not(None),
            has_authorized_images,
            exists(
                select(Message.id)
                .join(
                    ChannelSource,
                    and_(
                        ChannelSource.conversation_id == Message.conversation_id,
                        ChannelSource.account_id == Message.account_id,
                    ),
                )
                .where(
                    Message.account_id == Account.id,
                    Message.base_type == 3,
                    has_unavailable_original,
                )
            ),
        )
        .order_by(Account.id)
    ).all()
    if not account_ids:
        return None
    if _last_account_id is None:
        return account_ids[0]
    return next((item for item in account_ids if item > _last_account_id), account_ids[0])


def _original_unavailable_query(account: Account, content_md5s: list[str]):
    return (
        select(Message)
        .join(
            ChannelSource,
            and_(
                ChannelSource.conversation_id == Message.conversation_id,
                ChannelSource.account_id == Message.account_id,
            ),
        )
        .outerjoin(
            MessageMedia,
            and_(
                MessageMedia.message_id == Message.id,
                MessageMedia.variant == "original",
            ),
        )
        .where(
            Message.account_id == account.id,
            ChannelSource.account_id == account.id,
            Message.base_type == 3,
            func.lower(Message.content_json["md5"].as_string()).in_(content_md5s),
            or_(MessageMedia.id.is_(None), MessageMedia.status != "available"),
        )
        .distinct()
    )


def scan_temp_media_once(
    account_id: int | None = None,
    *,
    force: bool = False,
) -> int:
    """Run one bounded temp scan and archive its authorized message matches."""
    global _last_account_id

    now = time.monotonic()
    with _state_lock:
        if not force and now - max(
            (state.last_scan_at for state in _states.values()), default=0.0
        ) < SCAN_INTERVAL_SECONDS:
            return 0

        with session_scope() as db:
            selected_account_id = _next_account_id(db, account_id)
        if selected_account_id is None:
            return 0

        with advisory_session(f"wechat-media-temp-scan:{selected_account_id}") as db:
            account = db.get(Account, selected_account_id)
            if account is None:
                return 0
            root = _wechat_root(account)
            if root is None:
                return 0
            temp_root = root / "temp"
            state = _states.get(selected_account_id)
            if state is None or state.root != temp_root:
                state = _AccountScanState(root=temp_root)
                _states[selected_account_id] = state
            state.last_scan_at = now
            _last_account_id = selected_account_id

            settings = get_settings()
            index = index_temp_images(
                temp_root,
                account_config=_account_config_path(account),
                wechat_root=root,
                max_file_bytes=settings.max_image_bytes,
                max_files=MAX_FILES_PER_PASS,
                max_read_bytes=MAX_BYTES_PER_PASS,
                cursor=state.cursor,
                cache=state.cache,
            )
            state.cursor = index.cursor or index.last_path
            if not index.by_md5:
                return 0

            rows = db.scalars(
                _original_unavailable_query(account, list(index.by_md5))
            ).all()
            recovered = 0
            for message in rows:
                expected_md5 = str((message.content_json or {}).get("md5") or "").strip().lower()
                for candidate in index.by_md5.get(expected_md5, []):
                    try:
                        with db.begin_nested():
                            counts = process_temp_image_candidate(
                                db, account, message, candidate
                            )
                    except Exception as exc:
                        logger.warning(
                            "消息 %s 的本机图片归档失败，异常类型：%s",
                            message.id,
                            type(exc).__name__,
                        )
                        continue
                    if counts.get("available"):
                        recovered += 1
                        break
            return recovered


def reset_temp_media_scan_state() -> None:
    """Clear process-local state for tests and worker shutdown handling."""
    global _last_account_id
    with _state_lock:
        _states.clear()
        _last_account_id = None
