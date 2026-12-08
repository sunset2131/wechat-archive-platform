"""Re-scan local WeChat media and archive any file that matches a pending image.

This is the Phase 0 recovery path from the design: it needs no UI control and no
new dependency. If the operator can get the bytes onto this machine by any
route (another client, a phone export, a manual save), the sweep proves identity
by MD5 before anything is written.
"""

from __future__ import annotations

import hashlib
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterable

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..archive.media import (
    _account_config_path,
    _save_decoded,
    _upsert_reference,
)
from ..collector.media import (
    V4_FIXED_KEY,
    V4_HEADER_DYNAMIC,
    V4_HEADER_FIXED,
    MediaDecodeError,
    _decrypt_aes_ecb,
    _image_key_config,
    _xor_tables,
    decode_image,
    image_mime,
)
from ..config import get_settings
from ..db.models import Account, Message
from ..logging import get_logger
from .plan import WarmupTarget

logger = get_logger(__name__)

_DEFAULT_MAX_FILE_BYTES = 64 * 1024 * 1024
_HEARTBEAT_EVERY = 500


class OwnershipLost(RuntimeError):
    """Raised when the caller is told it no longer owns the running task."""
_IMAGE_SUFFIXES = (".dat", ".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp")


@dataclass
class SweepResult:
    scanned_files: int = 0
    decoded_files: int = 0
    matched: list[str] = None  # type: ignore[assignment]
    matched_messages: int = 0
    skipped_large: int = 0

    def __post_init__(self) -> None:
        if self.matched is None:
            self.matched = []


def _wechat_root(account: Account) -> Path | None:
    if not account.db_dir:
        return None
    root = Path(account.db_dir)
    return root.parent if root.name.lower() == "db_storage" else root


def iter_media_files(
    root: Path,
    *,
    max_files: int | None = None,
    since: float | None = None,
    talker_hash: str | None = None,
) -> Iterable[Path]:
    """Yield candidate files from the three places WeChat stores images.

    ``talker_hash`` narrows the walk to one conversation's attachment and bubble
    directories, which keeps a per-step harvest in the sub-second range.
    """
    if talker_hash:
        attach = root / "msg" / "attach" / talker_hash
        bases = [attach] if attach.is_dir() else []
        for month_dir in (root / "cache").glob("*"):
            candidate = month_dir / "Message" / talker_hash
            if candidate.is_dir():
                bases.append(candidate)
    else:
        bases = (root / "msg" / "attach", root / "cache", root / "temp")
    seen = 0
    for base in bases:
        if not base.is_dir():
            continue
        for current, directories, names in os.walk(base, topdown=True, followlinks=False):
            directories[:] = [name for name in directories if not _is_redirected(Path(current) / name)]
            for name in sorted(names):
                path = Path(current) / name
                if path.suffix.lower() not in _IMAGE_SUFFIXES and "_b.dat" not in name:
                    continue
                if _is_redirected(path):
                    continue
                if since is not None:
                    try:
                        if path.stat().st_mtime < since:
                            continue
                    except OSError:
                        continue
                seen += 1
                if max_files is not None and seen > max_files:
                    return
                yield path


def _plaintext_candidates(
    data: bytes, keys: list[bytes], xor_key: int | None = None
) -> Iterable[bytes]:
    """Decode just enough to hash a 4.x attachment without running ffmpeg.

    The storage path still goes through ``decode_image`` (which converts WXGF
    and re-verifies); this fast path only decides whether a file is interesting.
    """
    if data[:6] not in (V4_HEADER_FIXED, V4_HEADER_DYNAMIC):
        yield data
        return
    if len(data) < 15:
        return
    aes_size = int.from_bytes(data[6:10], "little")
    xor_size = int.from_bytes(data[10:14], "little")
    body = data[15:]
    aligned = aes_size + 16 - aes_size % 16 if aes_size else 0
    if aligned > len(body) or xor_size > len(body) - aligned:
        return
    encrypted = body[:aligned]
    remaining = body[aligned:]
    raw_length = len(remaining) - xor_size
    tail = remaining[raw_length:]
    attempts = [V4_FIXED_KEY] if data[:6] == V4_HEADER_FIXED else keys
    for key in attempts:
        try:
            head = _decrypt_aes_ecb(encrypted, key)
        except MediaDecodeError:
            continue
        if len(head) != aes_size:
            continue
        prefix = head + remaining[:raw_length]
        if not tail:
            yield prefix
            continue
        guesses = {xor_key} if xor_key is not None else {0x37, tail[-1], tail[-1] ^ 0xD9}
        for guess in guesses:
            yield prefix + tail.translate(_xor_tables[guess])


def _is_redirected(path: Path) -> bool:
    try:
        stat = path.lstat()
    except OSError:
        return True
    return path.is_symlink() or bool(getattr(stat, "st_file_attributes", 0) & 0x400)


def sweep_missing(
    db: Session,
    account: Account,
    targets: list[WarmupTarget],
    *,
    apply: bool = False,
    max_files: int | None = None,
    max_file_bytes: int = _DEFAULT_MAX_FILE_BYTES,
    since: float | None = None,
    talker_hash: str | None = None,
    xor_key: int | None = None,
    heartbeat: Callable[[], bool] | None = None,
) -> SweepResult:
    """Decode local files and archive every one whose MD5 matches a target."""
    result = SweepResult()
    wanted: dict[str, list[WarmupTarget]] = {}
    for target in targets:
        wanted.setdefault(target.md5, []).append(target)
    if not wanted:
        return result
    root = _wechat_root(account)
    if root is None:
        return result

    messages = {
        message.id: message
        for message in db.scalars(
            select(Message).where(Message.id.in_([target.message_id for target in targets]))
        )
    }
    account_config = _account_config_path(account)
    settings = get_settings()

    key_config = _image_key_config(account_config)
    keys = list(key_config.get("keys") or [])
    if not keys:
        from ..collector.media import _refresh_image_key

        refreshed, refreshed_xor = _refresh_image_key(root)
        keys = list(refreshed)
        if refreshed_xor is not None:
            key_config["xor_key"] = refreshed_xor
    configured_xor = key_config.get("xor_key")
    if xor_key is None and isinstance(configured_xor, int) and 0 <= configured_xor <= 255:
        xor_key = configured_xor
    for path in iter_media_files(root, max_files=max_files, since=since, talker_hash=talker_hash):
        result.scanned_files += 1
        if (
            heartbeat is not None
            and result.scanned_files % _HEARTBEAT_EVERY == 0
            and not heartbeat()
        ):
            raise OwnershipLost("task ownership lost")
        try:
            size = path.stat().st_size
        except OSError:
            continue
        if size <= 0:
            continue
        if size > max_file_bytes:
            result.skipped_large += 1
            continue
        try:
            data = path.read_bytes()
        except OSError:
            continue
        digest = None
        attempted = False
        for plaintext in _plaintext_candidates(data, keys, xor_key):
            attempted = True
            candidate = hashlib.md5(plaintext).hexdigest()
            if candidate in wanted:
                digest = candidate
                break
        if attempted:
            result.decoded_files += 1
        if digest is None:
            continue
        matches = wanted[digest]
        if apply:
            decoded = decode_image(
                path,
                max_bytes=settings.max_image_bytes,
                account_config=account_config,
                wechat_root=root,
                expected_md5=digest,
            )
            if decoded.status != "available" or decoded.data is None:
                logger.debug("图片 %s 复核未通过：%s", digest[:8], decoded.status)
                continue
            for target in matches:
                message = messages.get(target.message_id)
                if message is None:
                    continue
                _save_decoded(db, message, "original", decoded)
                result.matched_messages += 1
                logger.info("本地扫描补回图片：消息 %s", message.id)
            if matches:
                db.commit()
        result.matched.append(digest)
        wanted.pop(digest, None)
        if not wanted:
            break
    if apply and result.matched:
        db.commit()
    return result


def mark_expired(db: Session, targets: list[WarmupTarget], reason: str = "server_expired") -> int:
    """Label targets we could not fetch without inventing a new media status.

    The schema only allows the documented status values, so the marker rides on
    ``error_summary`` while the status stays retryable.
    """
    messages = {
        message.id: message
        for message in db.scalars(
            select(Message).where(Message.id.in_([target.message_id for target in targets]))
        )
    }
    updated = 0
    for target in targets:
        message = messages.get(target.message_id)
        if message is None:
            continue
        _upsert_reference(
            db,
            message.id,
            "original",
            "not_downloaded",
            error_summary=reason,
            recovery_hint="微信服务端可能已不再提供该图片，或需要在客户端中重新打开",
        )
        updated += 1
    if updated:
        db.commit()
    return updated
