"""Look up local image filenames in the account's WeChat attachment index."""

from __future__ import annotations

import json
import re
import sqlite3
from collections import defaultdict
from contextlib import closing
from functools import lru_cache
from pathlib import Path

from wechat_cli.core.key_utils import get_key_info

from ..logging import get_logger
from .snapshot import FileIdentity, SnapshotError, Snapshotter, file_identity

_INDEX = "hardlink/hardlink.db"
_HASH = re.compile(r"[0-9a-fA-F]{32}")
_MONTH = re.compile(r"[0-9]{4}-(0[1-9]|1[0-2])")
_FILENAME = re.compile(r"[a-zA-Z0-9_-]+\.dat", re.IGNORECASE)
logger = get_logger(__name__)


def _identity(path: Path) -> FileIdentity | None:
    try:
        return file_identity(path)
    except FileNotFoundError:
        return None


def _check_index_path(path: Path) -> None:
    try:
        stat = path.lstat()
    except FileNotFoundError:
        return
    if path.is_symlink() or getattr(stat, "st_file_attributes", 0) & 0x400:
        raise OSError("图片索引路径指向重定向位置")


@lru_cache(maxsize=4)
def _attachment_index(
    source: Path,
    keys_file: Path,
    version: tuple[FileIdentity | None, ...],
) -> dict[tuple[str, str], list[Path]]:
    if version[0] is None:
        return {}
    with source.open("rb") as handle:
        encrypted = handle.read(16) != b"SQLite format 3\x00"
    key = None
    if encrypted:
        if version[2] is None:
            return {}
        keys = json.loads(keys_file.read_text(encoding="utf-8"))
        info = get_key_info(keys, _INDEX)
        if not info:
            return {}
        key = bytes.fromhex(info["enc_key"])

    index: dict[tuple[str, str], list[Path]] = defaultdict(list)
    with Snapshotter(encrypted=encrypted) as snapshotter:
        snapshot = snapshotter.create(_INDEX, source, key)
        with closing(sqlite3.connect(snapshot.db_path.as_uri() + "?mode=ro", uri=True)) as db:
            rows = db.execute(
                """SELECT image.md5, talker.username, month.username, image.file_name
                   FROM image_hardlink_info_v4 AS image
                   JOIN dir2id AS talker ON talker.rowid = image.dir1
                   JOIN dir2id AS month ON month.rowid = image.dir2"""
            )
            for digest, talker, month, filename in rows:
                if not all(isinstance(value, str) for value in (digest, talker, month, filename)):
                    continue
                if not (_HASH.fullmatch(digest) and _HASH.fullmatch(talker)):
                    continue
                if _MONTH.fullmatch(month) and _FILENAME.fullmatch(filename):
                    index[talker.lower(), digest.lower()].append(Path(talker, month, "Img", filename))
        if snapshot.coverage_uncertain:
            # Verified pages still provide candidates. The caller checks the
            # decoded bytes against the message digest before archiving.
            logger.debug("图片索引快照的 WAL 覆盖范围不完整")
    return index


def indexed_image_paths(db_root: Path, keys_file: Path, talker_hash: str, digest: str) -> list[Path]:
    source = db_root / _INDEX
    wal = source.with_suffix(".db-wal")
    try:
        for path in (source.parent, source, wal):
            _check_index_path(path)
        version = (_identity(source), _identity(wal), _identity(keys_file))
        return _attachment_index(source, keys_file, version).get((talker_hash, digest), [])
    except (OSError, SnapshotError, sqlite3.Error, ValueError, KeyError, TypeError) as exc:
        logger.debug("暂时无法读取本机图片索引：%s", type(exc).__name__)
        return []
