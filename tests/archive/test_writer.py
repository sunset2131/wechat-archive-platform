from __future__ import annotations

import hashlib
import uuid
from dataclasses import replace
from datetime import timezone

from sqlalchemy import event, func, select

from wechat_mobile_office_archive.archive.cursors import advance_cursor, freeze_cursor, get_cursor
from wechat_mobile_office_archive.archive.writer import upsert_message, upsert_messages
from wechat_mobile_office_archive.collector.reader import RawMessage
from wechat_mobile_office_archive.db.models import Account, Conversation, Message, MessageSource


def _account_conversation(db):
    suffix = uuid.uuid4().hex[:8]
    account = Account(wxid=f"wxid_{suffix}", display_name="Test")
    db.add(account)
    db.flush()
    conversation = Conversation(
        account_id=account.id,
        username=f"chat_{suffix}",
        display_name="Chat",
        kind="private",
        is_group=False,
        last_message_preview="",
        unread_count=0,
    )
    db.add(conversation)
    db.flush()
    return account.id, conversation.id


def _raw(
    *,
    server_id=100,
    local_id=1,
    source_db="message/message_0.db",
    source_table="Msg_0",
    generation="gen-1",
    content="hello",
    source_message_id=None,
    create_time=1700000000,
    sender="other",
):
    return RawMessage(
        source_db=source_db,
        source_table=source_table,
        source_generation=generation,
        local_id=local_id,
        server_id=server_id,
        local_type=1,
        create_time=create_time,
        real_sender_id=2,
        sender_username=sender,
        sender_display_name="Other",
        is_self=False,
        msg_type="文本",
        content_text=content,
        content_raw=content,
        content_raw_encoding="text",
        source_meta="<msgsource/>",
        source_meta_encoding="text",
        content_json={},
        content_hash=hashlib.sha256(content.encode()).hexdigest(),
        source_message_id=source_message_id,
    )


def test_insert_is_idempotent_and_sources_merge(db):
    account_id, conversation_id = _account_conversation(db)
    first = upsert_message(db, account_id, conversation_id, _raw())
    second = upsert_message(db, account_id, conversation_id, _raw())
    db.flush()

    assert first.status == "inserted"
    assert second.status == "existing"
    count = db.scalar(
        select(func.count()).select_from(Message).where(Message.account_id == account_id)
    )
    assert count == 1

    other_shard = _raw(source_db="message/message_7.db", generation="gen-7")
    third = upsert_message(db, account_id, conversation_id, other_shard)
    db.flush()
    assert third.status == "existing"
    sources = db.scalar(
        select(func.count())
        .select_from(MessageSource)
        .where(MessageSource.account_id == account_id)
    )
    assert sources == 2


def test_mobile_office_external_identity_survives_table_generation_rebuild(db):
    account_id, conversation_id = _account_conversation(db)
    first = upsert_message(
        db,
        account_id,
        conversation_id,
        _raw(server_id=None, source_message_id="mobile-id", generation="mobile-office:0"),
    )
    replay = upsert_message(
        db,
        account_id,
        conversation_id,
        _raw(server_id=None, source_message_id="mobile-id", generation="mobile-office:1"),
    )

    assert first.status == "inserted"
    assert replay.status == "existing"
    assert replay.message_id == first.message_id
    assert db.scalar(
        select(func.count()).select_from(Message).where(Message.account_id == account_id)
    ) == 1


def test_mobile_office_external_identity_conflicting_content_is_rejected(db):
    account_id, conversation_id = _account_conversation(db)
    upsert_message(
        db,
        account_id,
        conversation_id,
        _raw(server_id=None, source_message_id="mobile-id", generation="mobile-office:0"),
    )
    conflict = upsert_message(
        db,
        account_id,
        conversation_id,
        _raw(server_id=None, source_message_id="mobile-id", generation="mobile-office:1", content="changed"),
    )

    assert conflict.status == "conflict"


def test_mobile_office_reused_row_number_with_new_external_id_is_rejected(db):
    account_id, conversation_id = _account_conversation(db)
    original = upsert_message(
        db,
        account_id,
        conversation_id,
        _raw(
            server_id=None,
            source_message_id="original-id",
            generation="mobile-office:0",
        ),
    )
    conflict = upsert_message(
        db,
        account_id,
        conversation_id,
        _raw(
            server_id=None,
            source_message_id="replacement-id",
            generation="mobile-office:0",
            content="replacement",
        ),
    )

    assert conflict.status == "conflict"
    assert conflict.message_id == original.message_id


def test_batch_writes_and_replays_with_bounded_database_calls(db):
    account_id, conversation_id = _account_conversation(db)
    batch = [_raw(local_id=i, server_id=1000 + i) for i in range(1, 101)]
    executed = []

    def count_calls(conn, cursor, statement, parameters, context, executemany):
        executed.append(statement)

    conn = db.connection()
    event.listen(conn, "before_cursor_execute", count_calls)
    try:
        rows = upsert_messages(db, account_id, conversation_id, batch)
        assert len(rows) == 100 and all(row.status == "inserted" for row in rows)
        assert len(executed) <= 8

        executed.clear()
        replayed = upsert_messages(db, account_id, conversation_id, batch)
        assert [row.message_id for row in replayed] == [row.message_id for row in rows]
        assert all(row.status == "existing" for row in replayed)
        assert len(executed) <= 2
    finally:
        event.remove(conn, "before_cursor_execute", count_calls)


def test_replayed_quote_refreshes_presentation_with_same_source_hash(db):
    account_id, conversation_id = _account_conversation(db)
    original = replace(_raw(), msg_type="链接/文件", content_text="reply\n  ↳ 回复: raw payload")
    first, = upsert_messages(db, account_id, conversation_id, [original])
    corrected = replace(
        original,
        msg_type="引用回复",
        content_text="reply\n  ↳ 回复: [图片]",
        content_json={"appmsg_type": 57, "title": "reply", "quote": {"content": "[图片]"}},
    )
    result, = upsert_messages(db, account_id, conversation_id, [corrected])
    db.flush()
    record = db.get(Message, first.message_id)
    assert result.status == "updated"
    assert result.message_id == record.id
    assert record.content_hash == original.content_hash
    assert record.msg_type == "引用回复"
    assert record.content_text == corrected.content_text
    assert record.content_json == corrected.content_json
    replayed, = upsert_messages(db, account_id, conversation_id, [corrected])
    assert replayed.status == "existing"


def test_zero_server_id_dedupes_by_source_generation(db):
    account_id, conversation_id = _account_conversation(db)
    zero = _raw(server_id=None, local_id=5, generation="gen-1")
    assert upsert_message(db, account_id, conversation_id, zero).status == "inserted"
    assert upsert_message(db, account_id, conversation_id, zero).status == "existing"

    other_generation = _raw(server_id=None, local_id=5, generation="gen-2")
    assert upsert_message(db, account_id, conversation_id, other_generation).status == "inserted"
    db.flush()
    count = db.scalar(
        select(func.count()).select_from(Message).where(Message.account_id == account_id)
    )
    assert count == 2


def test_zero_row_is_renumbered_in_place(db):
    account_id, conversation_id = _account_conversation(db)
    zero = _raw(server_id=None, local_id=7)
    upsert_message(db, account_id, conversation_id, zero)
    renumbered = _raw(server_id=777, local_id=7)
    result = upsert_message(db, account_id, conversation_id, renumbered)
    db.flush()

    assert result.status == "renumbered"
    message = db.scalar(select(Message).where(Message.account_id == account_id))
    assert int(message.server_id) == 777
    count = db.scalar(
        select(func.count()).select_from(Message).where(Message.account_id == account_id)
    )
    assert count == 1


def test_zero_row_merges_into_existing_server_row(db):
    account_id, conversation_id = _account_conversation(db)
    server = _raw(server_id=888, local_id=1, source_db="message/message_0.db")
    upsert_message(db, account_id, conversation_id, server)

    zero = _raw(server_id=None, local_id=2, source_db="message/message_7.db")
    upsert_message(db, account_id, conversation_id, zero)
    promoted = _raw(server_id=888, local_id=2, source_db="message/message_7.db")
    result = upsert_message(db, account_id, conversation_id, promoted)
    db.flush()

    assert result.status == "merged"
    messages = db.scalars(
        select(Message).where(Message.account_id == account_id)
    ).all()
    assert len(messages) == 1
    sources = db.scalar(
        select(func.count())
        .select_from(MessageSource)
        .where(MessageSource.account_id == account_id)
    )
    assert sources == 2

    replay = upsert_message(db, account_id, conversation_id, zero)
    db.flush()
    assert replay.status == "existing"
    count_after = db.scalar(
        select(func.count()).select_from(Message).where(Message.account_id == account_id)
    )
    assert count_after == 1


def test_positive_id_conflict_preserves_candidates(db):
    account_id, conversation_id = _account_conversation(db)
    first = _raw(server_id=888, local_id=1, source_db="message/message_0.db")
    upsert_message(db, account_id, conversation_id, first)
    second = _raw(server_id=999, local_id=1, source_db="message/message_0.db")
    result = upsert_message(db, account_id, conversation_id, second)
    db.flush()

    assert result.status == "conflict"
    messages = db.scalars(select(Message).where(Message.account_id == account_id)).all()
    assert len(messages) == 1
    assert int(messages[0].server_id) == 888


def test_content_change_updates_and_marks_edited(db):
    account_id, conversation_id = _account_conversation(db)
    upsert_message(db, account_id, conversation_id, _raw(content="old"))
    result = upsert_message(db, account_id, conversation_id, _raw(content="new"))
    db.flush()

    assert result.status == "updated"
    message = db.scalar(select(Message).where(Message.account_id == account_id))
    assert message.content_text == "new"
    assert message.edited_at is not None
    assert message.edited_at.tzinfo is not None


def test_cursor_advance_and_freeze(db):
    account_id, conversation_id = _account_conversation(db)
    cursor = advance_cursor(
        db,
        account_id=account_id,
        conversation_id=conversation_id,
        source_db="message/message_0.db",
        source_table="Msg_0",
        last_local_id=10,
        last_create_time=1700000000,
        source_generation="gen-1",
        table_generation=0,
        table_fingerprint="10:1",
    )
    db.flush()
    assert get_cursor(db, account_id, "message/message_0.db", "Msg_0").last_local_id == 10
    assert cursor.last_create_time.tzinfo == timezone.utc

    advance_cursor(
        db,
        account_id=account_id,
        conversation_id=conversation_id,
        source_db="message/message_0.db",
        source_table="Msg_0",
        last_local_id=20,
        last_create_time=1700000100,
        source_generation="gen-1",
        table_generation=0,
        table_fingerprint="20:1",
    )
    cursor = get_cursor(db, account_id, "message/message_0.db", "Msg_0")
    assert cursor.last_local_id == 20

    freeze_cursor(db, cursor)
    db.flush()
    assert cursor.reconcile_status == "frozen"
