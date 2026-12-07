"""Turn files that the client just downloaded into archived media."""

from __future__ import annotations

from collections import defaultdict

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..archive.media import _account_keys_path, process_message_image
from ..collector.image_index import indexed_image_paths
from ..db.models import Account, Conversation, Message
from ..logging import get_logger
from .plan import WarmupTarget

logger = get_logger(__name__)
_MAX_INGEST_PER_HARVEST = 16


def _db_root(account: Account):
    from pathlib import Path

    if not account.db_dir:
        return None
    root = Path(account.db_dir)
    return root if root.name.lower() == "db_storage" else root / "db_storage"


def indexed_targets(db: Session, targets: list[WarmupTarget]) -> list[WarmupTarget]:
    """Return the targets that now have a file in WeChat's attachment index."""
    if not targets:
        return []
    messages = {
        message.id: message
        for message in db.scalars(
            select(Message).where(Message.id.in_([target.message_id for target in targets]))
        )
    }
    accounts = {
        account.id: account
        for account in db.scalars(
            select(Account).where(
                Account.id.in_({message.account_id for message in messages.values()})
            )
        )
    }
    conversations = {
        conversation.id: conversation
        for conversation in db.scalars(
            select(Conversation).where(
                Conversation.id.in_({message.conversation_id for message in messages.values()})
            )
        )
    }
    import hashlib

    found: list[WarmupTarget] = []
    for target in targets:
        message = messages.get(target.message_id)
        if message is None:
            continue
        account = accounts.get(message.account_id)
        conversation = conversations.get(message.conversation_id)
        if account is None or conversation is None:
            continue
        db_root = _db_root(account)
        if db_root is None:
            continue
        talker_hash = hashlib.md5(conversation.username.encode("utf-8")).hexdigest()
        try:
            paths = indexed_image_paths(
                db_root, _account_keys_path(account), talker_hash, target.md5
            )
        except Exception as exc:  # pragma: no cover - defensive
            logger.debug("读取图片索引失败：%s", type(exc).__name__)
            continue
        if paths:
            found.append(target)
    return found


def harvest_available(db: Session, targets: list[WarmupTarget]) -> list[str]:
    """Archive every target whose file has landed; return the newly ready MD5s."""
    grouped: dict[tuple[int, int], list[WarmupTarget]] = defaultdict(list)
    messages = {
        message.id: message
        for message in db.scalars(
            select(Message).where(Message.id.in_([target.message_id for target in targets]))
        )
    }
    for target in targets:
        message = messages.get(target.message_id)
        if message is None:
            continue
        grouped[(message.account_id, message.conversation_id)].append(target)

    conversations = {
        conversation.id: conversation
        for conversation in db.scalars(
            select(Conversation).where(
                Conversation.id.in_({key[1] for key in grouped})
            )
        )
    }
    accounts = {
        account.id: account
        for account in db.scalars(
            select(Account).where(Account.id.in_({key[0] for key in grouped}))
        )
    }

    ready: list[str] = []
    ingested = 0
    for (account_id, conversation_id), items in grouped.items():
        if ingested >= _MAX_INGEST_PER_HARVEST:
            break
        account = accounts.get(account_id)
        conversation = conversations.get(conversation_id)
        if account is None or conversation is None:
            continue
        for target in indexed_targets(db, items):
            if ingested >= _MAX_INGEST_PER_HARVEST:
                break
            message = messages.get(target.message_id)
            if message is None:
                continue
            try:
                counts = process_message_image(db, account, message, conversation.username)
            except Exception as exc:
                logger.debug("补采入库失败：%s", type(exc).__name__)
                counts = {}
            ingested += 1
            if counts.get("available"):
                ready.append(target.md5)
    if ingested:
        db.commit()
    return ready
