from __future__ import annotations

from wechat_mobile_office_archive.collector.reader import find_archive_msg_db_keys


def test_find_archive_msg_db_keys_excludes_biz_and_fts():
    keys = {
        "message/message_0.db": {},
        r"message\message_7.db": {},
        "message/biz_message_0.db": {},
        "message/message_fts.db": {},
        "contact/contact.db": {},
    }
    assert find_archive_msg_db_keys(keys) == [
        "message/message_0.db",
        r"message\message_7.db",
    ]
