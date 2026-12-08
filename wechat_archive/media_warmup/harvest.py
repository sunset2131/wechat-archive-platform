"""Turn files that the client just downloaded into archived media."""

from __future__ import annotations

from collections import defaultdict

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..archive.media import (
    _account_config_path,
    _account_keys_path,
    process_message_image,
)
from ..config import get_settings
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


def learn_xor_key(db: Session, account: Account) -> int | None:
    """Recover the account-wide XOR key from one already archived image.

    ``decode_image`` brute-forces 0..255 when the key is unknown and caches the
    winner; reading that cache back makes every later file a single decrypt.
    """
    from ..collector.media import _verified_xor_cache, decode_image
    from ..db.models import MessageMedia
    from ..collector.image_index import indexed_image_paths
    import hashlib

    row = db.execute(
        select(Message, Conversation.username)
        .join(Conversation, Conversation.id == Message.conversation_id)
        .join(
            MessageMedia,
            (MessageMedia.message_id == Message.id)
            & (MessageMedia.variant == "original")
            & (MessageMedia.status == "available"),
        )
        .where(Message.account_id == account.id, Message.base_type == 3)
        .limit(1)
    ).first()
    if row is None:
        return None
    message, username = row
    digest = str((message.content_json or {}).get("md5") or "").strip().lower()
    db_root = _db_root(account)
    if not digest or db_root is None:
        return None
    talker_hash = hashlib.md5(username.encode("utf-8")).hexdigest()
    paths = indexed_image_paths(db_root, _account_keys_path(account), talker_hash, digest)
    if not paths:
        return None
    root = _db_root(account)
    root = root.parent if root is not None and root.name.lower() == "db_storage" else root
    path = root / "msg" / "attach" / paths[0] if root is not None else None
    if path is None or not path.is_file():
        return None
    result = decode_image(
        path,
        max_bytes=get_settings().max_image_bytes,
        account_config=_account_config_path(account),
        wechat_root=root,
        expected_md5=digest,
    )
    if result.status != "available":
        return None
    for (_root, _key), value in _verified_xor_cache.items():
        return int(value)
    return None


def remember_xor_key(config_path, value: int) -> None:
    """Persist the verified account-wide XOR key next to image_key.

    WeChat XORs the tail of every 4.x attachment with one account key. Guessing
    it per file fails on WXGF data that does not end in 00/FFD9, so the first
    verified key is cached in the same local config as image_key.
    """
    import json

    try:
        payload = json.loads(config_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return
    if not isinstance(payload, dict):
        return
    if payload.get("image_xor_key") == value:
        return
    payload["image_xor_key"] = int(value)
    import os
    import tempfile

    temporary = None
    try:
        fd, temporary = tempfile.mkstemp(prefix=".config-", dir=config_path.parent)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(json.dumps(payload, ensure_ascii=False, indent=2) + "\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, config_path)
        temporary = None
    except OSError:
        logger.debug("无法写入 image_xor_key", exc_info=False)
    finally:
        if temporary:
            try:
                os.unlink(temporary)
            except OSError:
                pass


def ensure_xor_key(db: Session, account: Account, config_path) -> int | None:
    """Return the verified account-wide XOR key, learning and persisting it once."""
    from ..collector.media import _image_key_config

    configured = _image_key_config(config_path).get("xor_key")
    if not isinstance(configured, int) or not 0 <= configured <= 255:
        configured = None
    learned = learn_xor_key(db, account)
    if learned is not None:
        if config_path is not None and learned != configured:
            remember_xor_key(config_path, learned)
        return learned
    return configured
