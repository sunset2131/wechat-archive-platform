from __future__ import annotations

import ctypes
import json
import os
import sqlite3

import pytest

from wechat_mobile_office_archive.mobile_office.reader import (
    MobileOfficeAccount,
    MobileOfficeReader,
    MobileOfficeReadError,
    _SqlCipher,
)


def _row(**updates):
    row = {
        "id": "42",
        "msgId": "external-42",
        "uuid": "fallback",
        "timeStamp": "1796700000123",
        "sender": "user-1",
        "fromNickname": "Alice",
        "isOwn": "0",
        "contentType": "text",
        "contentBuffer": "hello",
    }
    row.update(updates)
    return row


def test_message_maps_text_and_millisecond_timestamp() -> None:
    message = MobileOfficeReader._message(_row())

    assert message.external_id == "external-42"
    assert message.timestamp_ms == 1796700000123
    assert message.content_text == "hello"
    assert message.msg_type == "text"
    assert message.sender_name == "Alice"


def test_message_uses_uuid_when_msg_id_missing() -> None:
    message = MobileOfficeReader._message(_row(msgId=None))

    assert message.external_id == "fallback"


def test_message_maps_base_type_and_redacts_phone_nickname() -> None:
    message = MobileOfficeReader._message(
        _row(contentType="image", fromNickname="13800138000")
    )

    assert message.base_type == 3
    assert message.sender_name == "成员"


def test_known_media_does_not_use_source_annex() -> None:
    message = MobileOfficeReader._message(_row(contentType="image", contentBuffer="", annex="private/path"))

    assert message.msg_type == "image"
    assert message.content_text == "[图片]"
    assert "annex" not in message.content_json


@pytest.mark.parametrize("content_type", ["image/jpeg", "image/png"])
def test_archive_mobile_office_image_message(content_type):
    raw = '{"hdFile":{"fileUrl":"https://example.test/private","localUrl":"private/path"}}'
    message = MobileOfficeReader._message(_row(contentType=content_type, contentBuffer=raw))

    assert (message.base_type, message.msg_type, message.content_text) == (3, "image", "[图片]")
    assert message.content_raw == raw
    assert message.content_json == {"source": "mobile_office", "content_type": content_type}


@pytest.mark.parametrize(("content_type", "placeholder"), [
    ("recalls", "[消息已撤回]"),
    ("notify/groupmemberchangenotify", "[群成员变更]"),
])
def test_archive_mobile_office_system_events(content_type, placeholder):
    message = MobileOfficeReader._message(_row(contentType=content_type, contentBuffer=b"\xff"))

    assert (message.base_type, message.msg_type, message.content_text) == (10000, "system", placeholder)
    assert message.content_json == {"source": "mobile_office", "content_type": content_type}


def test_unknown_notification_is_not_a_member_change():
    message = MobileOfficeReader._message(_row(contentType="notify/example"))
    assert message.base_type == 0
    assert message.msg_type == "unknown"


def test_unknown_type_preserves_type_and_placeholder() -> None:
    message = MobileOfficeReader._message(_row(contentType="custom-card", contentBuffer="opaque"))

    assert message.content_text == "[移动办公消息：custom-card]"
    assert message.content_json["content_type"] == "custom-card"


def test_message_identity_and_timestamp_errors_raise() -> None:
    try:
        MobileOfficeReader._message(_row(msgId=None, uuid=None))
    except MobileOfficeReadError as exc:
        assert "identity" in str(exc)
    else:
        raise AssertionError("missing external identity must fail")

    try:
        MobileOfficeReader._message(_row(timeStamp="invalid"))
    except MobileOfficeReadError as exc:
        assert "timestamp" in str(exc)
    else:
        raise AssertionError("invalid timestamp must fail")


def test_message_page_reads_fingerprint_and_rows_from_one_sqlite_snapshot(
    tmp_path, monkeypatch
) -> None:
    (tmp_path / "sqlite").mkdir()
    database = tmp_path / "sqlite" / "DataBases_msg.db"
    schema = (
        "id INTEGER PRIMARY KEY, msgId TEXT, uuid TEXT, timeStamp INTEGER, "
        "sender TEXT, fromNickname TEXT, isOwn INTEGER, contentType TEXT, contentBuffer TEXT"
    )
    with sqlite3.connect(database) as connection:
        connection.execute(f"CREATE TABLE messageGroup_123 ({schema})")
        connection.execute(
            "INSERT INTO messageGroup_123 VALUES "
            "(1, 'old-id', NULL, 1796700000123, 'sender', 'Name', 0, 'text', 'old snapshot')"
        )
        connection.commit()
        connection.execute("PRAGMA journal_mode=WAL")

    class ReadOnlyConnection:
        def __init__(self, replaced=False):
            self.connection = sqlite3.connect(database)
            self.replaced = replaced

        def query(self, sql):
            cursor = self.connection.execute(sql)
            columns = [column[0] for column in cursor.description or ()]
            rows = [dict(zip(columns, row, strict=True)) for row in cursor.fetchall()]
            if sql.startswith("SELECT rootpage, sql FROM sqlite_master") and not self.replaced:
                self.replaced = True
                with sqlite3.connect(database) as writer:
                    writer.execute("DROP TABLE messageGroup_123")
                    writer.execute(f"CREATE TABLE messageGroup_123 ({schema})")
                    writer.execute(
                        "INSERT INTO messageGroup_123 VALUES "
                        "(1, 'new-id', NULL, 1796700001123, 'sender', 'Name', 0, 'text', 'new snapshot')"
                    )
            return rows

        def close(self):
            self.connection.close()

        def __enter__(self):
            return self

        def __exit__(self, *_):
            self.close()

    reader = MobileOfficeReader(tmp_path, "secret", tmp_path / "sqlcipher.dll")
    account = MobileOfficeAccount("opaque-id", "account", tmp_path)
    monkeypatch.setattr(reader, "_account", lambda _account_id: account)
    monkeypatch.setattr(reader, "_connect", lambda _account, _database: ReadOnlyConnection())

    page = reader.read_messages("opaque-id", "123", 0, 10)

    assert page.items[0].external_id == "old-id"
    assert page.items[0].content_text == "old snapshot"
    monkeypatch.setattr(reader, "_connect", lambda *_: ReadOnlyConnection(replaced=True))
    assert reader.read_messages("opaque-id", "123", 0, 10).items[0].external_id == "new-id"


def test_sqlcipher_open_error_closes_non_null_native_handle(tmp_path, monkeypatch) -> None:
    dll_path = tmp_path / "sqlcipher.dll"
    pe_header = bytearray(0x80 + 6)
    pe_header[0x3C:0x40] = (0x80).to_bytes(4, "little")
    pe_header[0x80:0x84] = b"PE\0\0"
    pe_header[0x84:0x86] = (0x8664).to_bytes(2, "little")
    dll_path.write_bytes(pe_header)
    calls = {"close": 0}

    class StubFunction:
        argtypes = None
        restype = None

        def __init__(self, name):
            self.name = name

        def __call__(self, *args):
            if self.name == "sqlite3_open_v2":
                ctypes.cast(args[1], ctypes.POINTER(ctypes.c_void_p))[0] = ctypes.c_void_p(77)
                return 14
            if self.name == "sqlite3_errmsg":
                return b"unable to open database"
            if self.name == "sqlite3_close":
                calls["close"] += 1
                return 0
            return 0

    class StubLibrary:
        def __getattr__(self, name):
            return StubFunction(name)

    loader = "WinDLL" if os.name == "nt" else "CDLL"
    monkeypatch.setattr(ctypes, loader, lambda _path: StubLibrary())

    try:
        _SqlCipher(tmp_path / "db.sqlite", "key", dll_path)
    except MobileOfficeReadError as exc:
        assert "open failed" in str(exc)
    else:
        raise AssertionError("failing SQLite open must fail")

    assert calls["close"] == 1


def _stub_sqlcipher(monkeypatch, accepted: set[str], calls: list[str]):
    from wechat_mobile_office_archive.mobile_office import reader as reader_module

    class Stub:
        def __init__(self, path, key, dll_path):
            calls.append(key)
            self.key = key

        def __enter__(self):
            if self.key not in accepted:
                raise MobileOfficeReadError("wrong key")
            return self

        def __exit__(self, *args) -> None:
            return None

        def query(self, sql):
            return []

    monkeypatch.setattr(reader_module, "_SqlCipher", Stub)


def test_derives_the_working_credential_without_a_keys_file(tmp_path, monkeypatch) -> None:
    from wechat_mobile_office_archive.mobile_office.credentials import derive_candidates

    account_dir = tmp_path / "13800138000"
    account_dir.mkdir()
    account = MobileOfficeAccount("fixture-account", "Fixture", account_dir)
    candidates = derive_candidates(account_dir.name)
    expected = candidates[-1]
    calls: list[str] = []
    _stub_sqlcipher(monkeypatch, {expected}, calls)

    reader = MobileOfficeReader(tmp_path, "identity-fixture", tmp_path / "fixture.dll")

    assert reader.credential(account) == expected
    assert calls[0] != expected and calls[-1] == expected
    cached = len(calls)
    assert reader.credential(account) == expected
    assert len(calls) == cached


def test_keys_file_entry_overrides_the_derived_credential(tmp_path, monkeypatch) -> None:
    account_dir = tmp_path / "13800138000"
    account_dir.mkdir()
    account = MobileOfficeAccount("fixture-account", "Fixture", account_dir)
    calls: list[str] = []
    _stub_sqlcipher(monkeypatch, {"issued-credential"}, calls)
    keys = tmp_path / "keys.json"
    keys.write_text(json.dumps({account.account_id: "issued-credential"}), encoding="utf-8")

    reader = MobileOfficeReader(tmp_path, "identity-fixture", tmp_path / "fixture.dll", keys)

    assert reader.credential(account) == "issued-credential"
    assert calls == ["issued-credential"]


def test_unusable_keys_file_entry_fails_instead_of_falling_back(tmp_path, monkeypatch) -> None:
    account_dir = tmp_path / "13800138000"
    account_dir.mkdir()
    account = MobileOfficeAccount("fixture-account", "Fixture", account_dir)
    _stub_sqlcipher(monkeypatch, {"issued-credential"}, [])
    keys = tmp_path / "keys.json"
    keys.write_text(json.dumps({account.account_id: "stale"}), encoding="utf-8")

    reader = MobileOfficeReader(tmp_path, "identity-fixture", tmp_path / "fixture.dll", keys)

    with pytest.raises(MobileOfficeReadError, match="Configured credential"):
        reader.credential(account)


def test_no_working_credential_names_the_keys_file_override(tmp_path, monkeypatch) -> None:
    account_dir = tmp_path / "13800138000"
    account_dir.mkdir()
    account = MobileOfficeAccount("fixture-account", "Fixture", account_dir)
    _stub_sqlcipher(monkeypatch, set(), [])

    reader = MobileOfficeReader(tmp_path, "identity-fixture", tmp_path / "fixture.dll")

    with pytest.raises(MobileOfficeReadError, match="MOBILE_OFFICE_KEYS_FILE"):
        reader.credential(account)
