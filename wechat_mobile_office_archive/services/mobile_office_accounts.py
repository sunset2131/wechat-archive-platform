"""Synchronize Mobile Office group metadata into archive conversations."""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from ..config import get_settings
from ..db.models import Account, Contact, Conversation
from ..mobile_office.reader import MobileOfficeReader, MobileOfficeReadError


def reader_for_platform() -> MobileOfficeReader:
    settings = get_settings()
    if settings.mobile_office_data_dir is None:
        raise MobileOfficeReadError(
            "MOBILE_OFFICE_DATA_DIR is not configured and no init state was found"
        )
    return MobileOfficeReader(
        settings.mobile_office_data_dir,
        settings.secret_key,
        settings.mobile_office_sqlcipher_dll,
        settings.mobile_office_keys_file,
    )


def sync_mobile_office_groups(db: Session, account: Account) -> dict[str, int]:
    reader = reader_for_platform()
    groups = reader.list_groups(account.source_identity)
    db.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"),
        {"key": f"wechat-archive-metadata:{account.id}"},
    )
    contacts = {
        item.username: item
        for item in db.scalars(select(Contact).where(Contact.account_id == account.id))
    }
    conversations = {
        item.username: item
        for item in db.scalars(select(Conversation).where(Conversation.account_id == account.id))
    }
    contacts_added = 0
    contacts_updated = 0
    conversations_added = 0
    conversations_updated = 0
    for group in groups:
        username = f"mobile-office-group:{group.group_id}"
        name = group.display_name or f"群聊 {group.group_id}"
        contact = contacts.get(username)
        if contact is None:
            contact = Contact(account_id=account.id, username=username)
            db.add(contact)
            contacts_added += 1
        else:
            contacts_updated += 1
        contact.display_name = name
        contact.nick_name = name
        contact.remark = ""
        contact.kind = "group"
        contact.is_group = True
        contact.missing_at = None

        conversation = conversations.get(username)
        if conversation is None:
            conversation = Conversation(account_id=account.id, username=username)
            db.add(conversation)
            conversations_added += 1
        else:
            conversations_updated += 1
        conversation.display_name = name
        conversation.kind = "group"
        conversation.is_group = True
        conversation.missing_at = None
    account.last_metadata_sync_at = datetime.now(timezone.utc)
    db.flush()
    return {
        "groups": len(groups),
        "contacts_added": contacts_added,
        "contacts_updated": contacts_updated,
        "conversations_added": conversations_added,
        "conversations_updated": conversations_updated,
        "contacts_added_or_updated": contacts_added + contacts_updated,
        "conversations_added_or_updated": conversations_added + conversations_updated,
        "groups_with_local_messages": sum(group.has_local_messages for group in groups),
    }
