"""Sync contacts and conversations from WeChat metadata databases."""

from __future__ import annotations

import sqlite3
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime, timezone

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from wechat_cli.core.messages import decompress_content

from ..db.models import Contact, Conversation

_SYSTEM_USERNAMES = {
    "brandsessionholder",
    "filehelper",
    "fmessage",
    "medianote",
    "newsapp",
    "qqmail",
    "weixin",
}


def kind_for_username(username: str) -> tuple[str, bool]:
    if username.endswith("@chatroom"):
        return "group", True
    if username.startswith("gh_"):
        return "official", False
    if username in _SYSTEM_USERNAMES or username.startswith("weixin"):
        return "system", False
    if username.startswith("wxid_") or username:
        return "private", False
    return "other", False


def _display(remark: str | None, nick: str | None, username: str) -> str:
    return (remark or nick or username).strip() or username


def _summary(value, ct: int = 4) -> str:
    if isinstance(value, bytes):
        text = decompress_content(value, ct) or ""
    else:
        text = str(value or "")
    if ":\n" in text:
        text = text.split(":\n", 1)[1]
    return text.strip()


@dataclass
class MetadataStats:
    contacts: int
    conversations: int
    contact_source_ok: bool
    session_source_ok: bool


def sync_metadata(
    db: Session,
    account_id: int,
    session_db_path: str,
    contact_db_path: str,
) -> MetadataStats:
    contact_names: dict[str, dict[str, str]] = {}
    contact_source_ok = False
    try:
        with closing(sqlite3.connect(contact_db_path)) as conn:
            rows = conn.execute(
                "SELECT username, nick_name, remark, local_type, verify_flag FROM contact"
            ).fetchall()
        for username, nick, remark, local_type, verify in rows:
            if not username:
                continue
            kind, is_group = kind_for_username(username)
            contact_names[username] = {
                "nick_name": nick or "",
                "remark": remark or "",
                "display_name": _display(remark, nick, username),
                "kind": kind,
                "is_group": is_group,
            }
        contact_source_ok = True
    except Exception:
        contact_names = {}

    session_rows = []
    session_source_ok = False
    try:
        with closing(sqlite3.connect(session_db_path)) as conn:
            session_rows = conn.execute(
                "SELECT username, unread_count, summary, last_timestamp, "
                "last_msg_locald_id FROM SessionTable WHERE last_timestamp > 0"
            ).fetchall()
        session_source_ok = True
    except Exception:
        session_rows = []

    now = datetime.now(timezone.utc)
    db.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"),
        {"key": f"wechat-archive-metadata:{account_id}"},
    )
    contacts = {
        item.username: item
        for item in db.scalars(select(Contact).where(Contact.account_id == account_id))
    } if contact_source_ok else {}
    conversations = {
        item.username: item
        for item in db.scalars(select(Conversation).where(Conversation.account_id == account_id))
    } if session_source_ok else {}
    seen_contacts: set[str] = set()
    for username, info in contact_names.items():
        contact = contacts.get(username)
        if contact is None:
            contact = Contact(account_id=account_id, username=username)
            db.add(contact)
        contact.remark = info["remark"]
        contact.nick_name = info["nick_name"]
        contact.display_name = info["display_name"]
        contact.kind = info["kind"]
        contact.is_group = info["is_group"]
        contact.missing_at = None
        seen_contacts.add(username)

    seen_conversations: set[str] = set()
    for username, unread, summary, timestamp, last_local_id in session_rows:
        if not username:
            continue
        info = contact_names.get(username)
        conversation = conversations.get(username)
        if conversation is None:
            conversation = Conversation(account_id=account_id, username=username)
            db.add(conversation)
            conversations[username] = conversation
        if info:
            display_name = info["display_name"]
        elif conversation.display_name:
            display_name = conversation.display_name
        else:
            display_name = username
        kind, is_group = (
            (info["kind"], info["is_group"])
            if info
            else kind_for_username(username)
        )
        conversation.display_name = display_name
        conversation.kind = kind
        conversation.is_group = is_group
        conversation.unread_count = int(unread or 0)
        conversation.last_message_preview = _summary(summary)
        conversation.last_message_at = (
            datetime.fromtimestamp(int(timestamp), tz=timezone.utc)
            if timestamp
            else None
        )
        conversation.last_msg_local_id = int(last_local_id or 0) or None
        conversation.missing_at = None
        seen_conversations.add(username)

    for username, contact in contacts.items():
        if username not in seen_contacts and contact.missing_at is None:
            contact.missing_at = now
    for username, conversation in conversations.items():
        if username not in seen_conversations and conversation.missing_at is None:
            conversation.missing_at = now

    db.flush()
    return MetadataStats(
        contacts=len(seen_contacts),
        conversations=len(seen_conversations),
        contact_source_ok=contact_source_ok,
        session_source_ok=session_source_ok,
    )
