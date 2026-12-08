from __future__ import annotations

import base64
import hashlib
import json
import sqlite3

import pytest
import zstandard as zstd

from wechat_mobile_office_archive.collector.reader import (
    find_message_tables,
    read_table_batch,
)


def _make_message_db(path, username, rows):
    table = "Msg_" + hashlib.md5(username.encode()).hexdigest()
    conn = sqlite3.connect(path)
    conn.execute("CREATE TABLE Name2Id(user_name TEXT PRIMARY KEY, is_session INTEGER)")
    for rowid, name in ((1, "self"), (2, "wxid_other"), (17, "")):
        conn.execute("INSERT INTO Name2Id(rowid, user_name, is_session) VALUES (?, ?, 0)", (rowid, name))
    conn.execute(
        f"""
        CREATE TABLE [{table}] (
            local_id INTEGER PRIMARY KEY,
            server_id INTEGER,
            local_type INTEGER,
            create_time INTEGER,
            real_sender_id INTEGER,
            message_content BLOB,
            WCDB_CT_message_content INTEGER,
            source BLOB,
            WCDB_CT_source INTEGER,
            sort_seq INTEGER,
            server_seq INTEGER
        )
        """
    )
    conn.executemany(
        f"INSERT INTO [{table}] VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        rows,
    )
    conn.commit()
    return conn, table


def _rows():
    z = zstd.ZstdCompressor()
    image = z.compress(
        b'<msg><img cdnthumbwidth="100" cdnthumbheight="200" length="1234" '
        b'aeskey="secret" cdnurl="http://secret"/></msg>'
    )
    link = (
        b"<msg><appmsg><title>Example</title><type>5</type>"
        b"<url>https://example.com/a?x=1&amp;y=2&amp;token=secret</url></appmsg></msg>"
    )
    file_msg = (
        b"<msg><appmsg><title>report.pdf</title><type>6</type>"
        b"<appattach><fileext>https://x?token=secret</fileext></appattach>"
        b"</appmsg></msg>"
    )
    quote = (
        b"<msg><appmsg><title>reply</title><type>57</type>"
        b"<refermsg><displayname>Other</displayname><content>quoted</content></refermsg>"
        b"</appmsg></msg>"
    )
    location = (
        b'<msg><location x="30.1" y="120.2" label="lab" poiname="poi"/></msg>'
    )
    system = (
        '<sysmsg type="revokemsg"><revokemsg><content>"Other" 撤回了一条消息 '
        'https://x.com/r?token=secret</content></revokemsg></sysmsg>'
    ).encode("utf-8")
    source = z.compress(b"<msgsource><signature>abc</signature></msgsource>")
    return [
        (1, 100, 1, 1700000000, 1, "hello", 0, "<msgsource/>", 0, 1700000000000, 1),
        (2, 101, 1, 1700000001, 2, "hi", 0, "<msgsource/>", 0, 1700000001000, 2),
        (3, 102, 3, 1700000002, 2, image, 4, source, 4, 1700000002000, 3),
        (4, 103, (5 << 32) + 49, 1700000003, 2, link, 0, "<msgsource/>", 0, 1700000003000, 4),
        (5, 104, (6 << 32) + 49, 1700000004, 2, file_msg, 0, "<msgsource/>", 0, 1700000004000, 5),
        (6, 105, (57 << 32) + 49, 1700000005, 2, quote, 0, "<msgsource/>", 0, 1700000005000, 6),
        (7, 106, 48, 1700000006, 2, location, 0, "<msgsource/>", 0, 1700000006000, 7),
        (8, 107, 10000, 1700000007, 17, system, 0, "<msgsource/>", 0, 1700000007000, 8),
        (9, 0, 1, 1700000008, 2, "wxid_other:\nhey", 0, "<msgsource/>", 0, 1700000008000, 9),
        (10, 108, 42, 1700000009, 2, '<msg><card aeskey="secret"/></msg>', 0, "<msgsource/>", 0, 1700000009000, 10),
        (11, 109, 1, 1700000010, 2, "see //x.com/a?token=secret", 0, "<msgsource/>", 0, 1700000010000, 11),
    ]


def test_read_layout_and_parser(tmp_path):
    username = "chat@chatroom"
    db = tmp_path / "message_0.db"
    conn, table = _make_message_db(db, username, _rows())
    conn.close()

    tables, errors = find_message_tables({"message/message_0.db": str(db)}, username)
    assert errors == []
    assert len(tables) == 1
    table_info = tables[0]
    assert table_info.source_db == "message/message_0.db"
    assert table_info.row_count == 11
    table_info.source_generation = "gen-1"

    messages, errors = read_table_batch(
        table_info,
        after_local_id=0,
        limit=100,
        is_group=True,
        chat_username=username,
        chat_display_name="Chat",
        names={"self": "Me", "other": "Other", "wxid_other": "Other"},
        display_name_fn=lambda name, names: names.get(name, name),
        self_username="self",
    )
    assert errors == []
    assert len(messages) == 11
    by_id = {m.local_id: m for m in messages}

    assert by_id[1].is_self is True
    assert by_id[2].is_self is False
    assert by_id[3].msg_type == "图片"
    assert by_id[3].content_text == "[图片]"
    assert by_id[3].content_json["media_type"] == "image"
    assert by_id[3].content_json["width"] == "100"
    assert "aeskey" not in by_id[3].content_json
    assert "cdnurl" not in by_id[3].content_json
    assert by_id[4].content_json["url"] == "https://example.com/a"
    assert "secret" not in by_id[4].content_json["url"]
    assert by_id[5].content_json["filename"] == "report.pdf"
    assert "file_ext" not in by_id[5].content_json
    assert by_id[6].msg_type == "引用回复"
    assert by_id[6].content_text == "reply\n  ↳ 回复 Other: quoted"
    assert by_id[6].content_json["quote"]["content"] == "quoted"
    assert by_id[7].content_json["lat"] == "30.1"
    assert by_id[8].sender_display_name == "系统"
    assert by_id[8].is_self is False
    assert by_id[9].sender_username == "wxid_other"
    assert by_id[9].content_text.endswith("hey")
    assert by_id[9].server_id is None
    assert by_id[3].source_meta.startswith("<msgsource>")
    assert by_id[3].source_generation == "gen-1"
    assert "token" not in by_id[8].content_text
    assert "token" not in by_id[11].content_text
    assert "//x.com" not in by_id[11].content_text
    assert by_id[10].content_text == "[名片]"
    assert "aeskey" not in by_id[10].content_text


_ENCODED_QUOTE = base64.urlsafe_b64encode(json.dumps({"opaque": "A" * 96}).encode()).decode().rstrip("=")


@pytest.mark.parametrize(("local_type", "app_type_xml", "ref_xml", "expected_preview", "sender_prefix"), [
    (49, "<type>57</type>", f"<content>wxid_example:\n{_ENCODED_QUOTE}</content>", "[引用内容不可预览]", ""),
    ((57 << 32) + 49, "", "<type>3</type><content>&lt;msg&gt;&lt;img /&gt;&lt;/msg&gt;</content>", "[图片]", "wxid_example:\n"),
    (49, "<type>57</type>", "<content><msg><unknown /></msg></content>", "[引用内容不可预览]", ""),
    (49, "<type>57</type>", f"<type>1</type><content>{_ENCODED_QUOTE}</content>", _ENCODED_QUOTE, ""),
    (49, "<type>57</type>", f"<content>eyJ{'a' * 80}</content>", f"eyJ{'a' * 80}", ""),
])
def test_quote_preview_distinguishes_media_and_encoded_objects_from_text(
    tmp_path, local_type, app_type_xml, ref_xml, expected_preview, sender_prefix,
):
    reply = "回复正文" * 100
    xml = (
        f"<msg><appmsg><title>{reply}</title>{app_type_xml}"
        f"<refermsg><displayname>Example</displayname>{ref_xml}</refermsg></appmsg></msg>"
    )
    path = tmp_path / "message_0.db"
    conn, _ = _make_message_db(path, "quote-chat", [
        (1, 100, local_type, 1700000000, 2, sender_prefix + xml, 0, "", 0, 0, 0),
    ])
    conn.close()
    tables, errors = find_message_tables({"message/message_0.db": str(path)}, "quote-chat")
    assert not errors
    messages, errors = read_table_batch(
        tables[0], after_local_id=0, limit=1, is_group=True, chat_username="quote-chat",
        chat_display_name="Quote Chat", names={}, display_name_fn=lambda name, _: name,
        self_username="self",
    )
    assert not errors
    message, = messages
    assert message.msg_type == "引用回复"
    assert message.content_json["appmsg_type"] == 57
    assert message.content_json["quote"]["content"] == expected_preview
    assert message.content_text == f"{reply}\n  ↳ 回复 Example: {expected_preview}"
    assert message.content_raw.endswith(xml)


def test_find_message_tables_collects_errors(tmp_path):
    bad = tmp_path / "bad.db"
    bad.write_text("not sqlite", encoding="utf-8")
    tables, errors = find_message_tables({"message/message_0.db": str(bad)}, "user")
    assert tables == []
    assert errors
