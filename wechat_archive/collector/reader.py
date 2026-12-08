"""Read raw WeChat messages from a decrypted SQLite snapshot."""

from __future__ import annotations

import base64
import hashlib
import re
import sqlite3
from contextlib import closing
from dataclasses import dataclass, field
from typing import Any, Callable, Iterable

import zstandard as zstd

from wechat_cli.core.key_utils import key_path_variants
from wechat_cli.core.messages import (
    _format_message_text,
    _is_safe_msg_table_name,
    _load_name2id_maps,
    _parse_message_content,
    _split_msg_type,
    format_msg_type,
)

from .parser import format_quote_text, parse_content_json, redact_urls

_zstd_dctx = zstd.ZstdDecompressor()
_REQUIRED_COLUMNS = {
    "local_id",
    "local_type",
    "create_time",
    "real_sender_id",
    "message_content",
}

_MESSAGE_COLUMNS = (
    "local_id",
    "server_id",
    "local_type",
    "create_time",
    "real_sender_id",
    "message_content",
    "WCDB_CT_message_content",
    "source",
    "WCDB_CT_source",
    "sort_seq",
    "server_seq",
)


@dataclass
class TableError:
    source_db: str
    message: str


@dataclass
class TableInfo:
    source_db: str
    source_table: str
    path: str
    columns: set[str]
    max_local_id: int
    row_count: int
    source_generation: str = ""


@dataclass
class RawMessage:
    source_db: str
    source_table: str
    source_generation: str
    local_id: int
    server_id: int | None
    local_type: int
    create_time: int | float
    real_sender_id: int
    sender_username: str
    sender_display_name: str
    is_self: bool
    msg_type: str
    content_text: str
    content_raw: str
    content_raw_encoding: str
    source_meta: str
    source_meta_encoding: str
    content_json: dict[str, Any]
    content_hash: str
    sort_seq: int | None = None
    server_seq: int | None = None
    base_type: int = 0
    sub_type: int = 0
    extra: dict[str, Any] = field(default_factory=dict)
    source_message_id: str | None = None


def find_archive_msg_db_keys(all_keys: dict[str, object]) -> list[str]:
    """Archive-only shard filter: exclude biz_message/fts/media shards."""
    keys: list[str] = []
    for key in all_keys:
        for variant in key_path_variants(key):
            normalized = variant.replace("\\", "/")
            if re.fullmatch(r"message/message_\d+\.db", normalized, re.IGNORECASE):
                keys.append(key)
                break
    return sorted(keys, key=lambda item: item.replace("\\", "/").lower())


def normalize_source_db(rel_key: str) -> str:
    normalized = rel_key.replace("\\", "/").strip("/")
    if not normalized.startswith("message/"):
        raise ValueError(f"不是消息数据库分片：{rel_key}")
    return normalized.lower()


def _decode_payload(value: Any, ct: int | None) -> tuple[str, str]:
    """Return (text, encoding). Binary/compressed failures are base64-encoded."""
    if value is None:
        return "", "text"
    if isinstance(value, str):
        return value, "text"
    if not isinstance(value, (bytes, bytearray)):
        return str(value), "text"
    data = bytes(value)
    if ct == 4:
        try:
            data = _zstd_dctx.decompress(data)
        except Exception:
            return base64.b64encode(data).decode("ascii"), "base64"
    try:
        return data.decode("utf-8"), "text"
    except UnicodeDecodeError:
        return base64.b64encode(data).decode("ascii"), "base64"


def _content_hash(
    local_type: int,
    create_time: int,
    sender_username: str,
    content_raw: str,
    content_encoding: str,
    source_meta: str,
    source_encoding: str,
) -> str:
    digest = hashlib.sha256()
    fields = (
        ("local_type", str(local_type)),
        ("create_time", str(create_time)),
        ("sender", sender_username),
        ("content_encoding", content_encoding),
        ("content", content_raw),
        ("source_encoding", source_encoding),
        ("source", source_meta),
    )
    for label, value in fields:
        payload = value.encode("utf-8", errors="replace")
        digest.update(label.encode("ascii"))
        digest.update(len(payload).to_bytes(8, "big"))
        digest.update(payload)
    return digest.hexdigest()


def find_message_tables(
    db_paths: dict[str, str],
    username: str,
) -> tuple[list[TableInfo], list[TableError]]:
    """Find the Msg_<md5> table in every shard, collecting errors."""
    table_name = "Msg_" + hashlib.md5(username.encode()).hexdigest()
    if not _is_safe_msg_table_name(table_name):
        return [], [TableError("", f"会话表名称无效：{username}")]

    tables: list[TableInfo] = []
    errors: list[TableError] = []
    for source_db, path in sorted(db_paths.items()):
        normalized_db = source_db.replace("\\", "/").strip("/").lower()
        try:
            with closing(sqlite3.connect(path)) as conn:
                exists = conn.execute(
                    "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
                    (table_name,),
                ).fetchone()
                if not exists:
                    continue
                columns = {
                    row[1]
                    for row in conn.execute(f"PRAGMA table_info([{table_name}])").fetchall()
                }
                missing = _REQUIRED_COLUMNS - columns
                if missing:
                    errors.append(
                        TableError(
                            normalized_db,
                            f"缺少必需的数据列：{', '.join(sorted(missing))}",
                        )
                    )
                    continue
                max_local_id = conn.execute(
                    f"SELECT COALESCE(MAX(local_id), 0) FROM [{table_name}]"
                ).fetchone()[0]
                row_count = conn.execute(f"SELECT COUNT(*) FROM [{table_name}]").fetchone()[0]
                tables.append(
                    TableInfo(
                        source_db=normalize_source_db(source_db),
                        source_table=table_name,
                        path=path,
                        columns=columns,
                        max_local_id=int(max_local_id or 0),
                        row_count=int(row_count or 0),
                    )
                )
        except Exception as exc:
            errors.append(TableError(normalized_db, str(exc)))
    tables.sort(key=lambda item: (item.max_local_id, item.source_db), reverse=True)
    return tables, errors


def count_at_or_below(table: TableInfo, local_id: int) -> int:
    if not _is_safe_msg_table_name(table.source_table):
        raise ValueError(f"数据表名称无效：{table.source_table}")
    with closing(sqlite3.connect(table.path)) as conn:
        return int(
            conn.execute(
                f"SELECT COUNT(*) FROM [{table.source_table}] WHERE local_id <= ?",
                (local_id,),
            ).fetchone()[0]
        )


def _select_columns(columns: set[str]) -> str:
    parts = []
    for column in _MESSAGE_COLUMNS:
        if column in columns:
            parts.append(f"[{column}]")
        else:
            parts.append(f"NULL AS {column}")
    return ", ".join(parts)


def read_table_batch(
    table: TableInfo,
    after_local_id: int,
    limit: int,
    is_group: bool,
    chat_username: str,
    chat_display_name: str,
    names: dict[str, str],
    display_name_fn: Callable[[str, dict[str, str]], str],
    self_username: str,
    id_to_username: dict[int, str] | None = None,
) -> tuple[list[RawMessage], list[TableError]]:
    """Read messages with local_id > after_local_id from one table."""
    messages: list[RawMessage] = []
    errors: list[TableError] = []
    if not _is_safe_msg_table_name(table.source_table):
        return [], [TableError(table.source_db, f"unsafe table name: {table.source_table}")]

    select_sql = _select_columns(table.columns)
    try:
        with closing(sqlite3.connect(table.path)) as conn:
            if id_to_username is None:
                id_to_username = _load_name2id_maps(conn)
            rows = conn.execute(
                f"SELECT {select_sql} FROM [{table.source_table}] "
                "WHERE local_id > ? ORDER BY local_id ASC LIMIT ?",
                (after_local_id, limit),
            ).fetchall()
    except Exception as exc:
        return [], [TableError(table.source_db, str(exc))]

    for row in rows:
        try:
            messages.append(
                _build_message(
                    row,
                    table,
                    is_group,
                    chat_username,
                    chat_display_name,
                    names,
                    display_name_fn,
                    self_username,
                    id_to_username,
                )
            )
        except Exception as exc:
            errors.append(
                TableError(
                    table.source_db,
                    f"数据表 {table.source_table}，本地消息编号={row[0]}：{exc}",
                )
            )
    return messages, errors


_SENSITIVE_MARKERS = (
    "aeskey=",
    "cdnurl=",
    "cdnthumburl=",
    "cdnvideourl=",
    "cdnthumbaeskey=",
)


def _safe_content_text(content_text: str, content_json: dict[str, Any], base_type: int, msg_type: str) -> str:
    lowered = content_text.lower()
    if any(marker in lowered for marker in _SENSITIVE_MARKERS):
        return f"[{msg_type}]"
    if base_type not in (1, 49, 50, 10000, 10002) and "<" in content_text and ">" in content_text:
        if base_type == 48:
            label = content_json.get("label") or content_json.get("poi") or ""
            return f"[位置] {label}".strip()
        return f"[{msg_type}]"
    if base_type in (10000, 10002) and "<" in content_text and ">" in content_text:
        return "[系统]"
    return redact_urls(content_text)


def _build_message(
    row: Iterable[Any],
    table: TableInfo,
    is_group: bool,
    chat_username: str,
    chat_display_name: str,
    names: dict[str, str],
    display_name_fn: Callable[[str, dict[str, str]], str],
    self_username: str,
    id_to_username: dict[int, str],
) -> RawMessage:
    values = dict(zip(_MESSAGE_COLUMNS, row))
    local_id = int(values["local_id"] or 0)
    server_id_raw = values["server_id"]
    server_id = int(server_id_raw) if server_id_raw not in (None, "") else None
    if server_id is not None and server_id <= 0:
        server_id = None
    local_type = int(values["local_type"] or 0)
    create_time = int(values["create_time"] or 0)
    real_sender_id = int(values["real_sender_id"] or 0)
    base_type, sub_type = _split_msg_type(local_type)

    content_raw, content_encoding = _decode_payload(
        values["message_content"], values["WCDB_CT_message_content"]
    )
    source_meta, source_encoding = _decode_payload(
        values["source"], values["WCDB_CT_source"]
    )

    # Some group app messages contain XML directly. A sender prefix inside
    # a quoted payload must not split the outer message's XML.
    appmsg_is_xml = base_type == 49 and content_raw.lstrip().startswith("<")
    sender_from_content, text_body = _parse_message_content(
        content_raw, local_type, is_group and not appmsg_is_xml
    )
    content_json = parse_content_json(text_body or content_raw, local_type)
    if base_type == 49 and content_json.get("appmsg_type") == 57:
        content_text = format_quote_text(content_json)
        msg_type_label = "引用回复"
    else:
        _, content_text = _format_message_text(
            local_id,
            local_type,
            content_raw,
            is_group,
            chat_username,
            chat_display_name,
            names,
            display_name_fn,
            create_time_ts=create_time,
            resolve_media=False,
        )
        msg_type_label = format_msg_type(local_type)

    sender_username = id_to_username.get(real_sender_id, "")
    if not sender_username and sender_from_content:
        sender_username = sender_from_content.strip()
    if base_type in (10000, 10002):
        sender_username = ""
        sender_display_name = "系统"
    else:
        sender_display_name = (
            display_name_fn(sender_username, names) if sender_username else ""
        )

    is_self = False
    if base_type not in (10000, 10002) and self_username:
        is_self = sender_username == self_username or (
            not sender_username and real_sender_id == 1
        )

    if content_encoding == "base64":
        content_json = {**content_json, "raw_encoding": "base64"}
    if source_encoding == "base64":
        content_json = {**content_json, "source_encoding": "base64"}
    content_text = _safe_content_text(content_text, content_json, base_type, msg_type_label)

    return RawMessage(
        source_db=table.source_db,
        source_table=table.source_table,
        source_generation=table.source_generation,
        local_id=local_id,
        server_id=server_id,
        local_type=local_type,
        create_time=create_time,
        real_sender_id=real_sender_id,
        sender_username=sender_username,
        sender_display_name=sender_display_name,
        is_self=is_self,
        msg_type=msg_type_label,
        content_text=content_text,
        content_raw=content_raw,
        content_raw_encoding=content_encoding,
        source_meta=source_meta,
        source_meta_encoding=source_encoding,
        content_json=content_json,
        content_hash=_content_hash(
            local_type,
            create_time,
            sender_username,
            content_raw,
            content_encoding,
            source_meta,
            source_encoding,
        ),
        sort_seq=_optional_int(values["sort_seq"]),
        server_seq=_optional_int(values["server_seq"]),
        base_type=base_type,
        sub_type=sub_type,
    )


def _optional_int(value: Any) -> int | None:
    if value in (None, ""):
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None
