"""Read Mobile Office SQLCipher databases through read-only SQLite handles."""

from __future__ import annotations

import ctypes
import hashlib
import hmac
import json
import os
import re
import struct
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .credentials import derive_candidates
from .discovery import default_dll
from .identity import IdentityError, account_identity

BUSY_TIMEOUT_MS = 5000
MAX_PAGE_SIZE = 500
_GROUP_ID_RE = re.compile(r"[0-9]{1,51}\Z")


def is_x64_pe_dll(path: Path) -> bool:
    try:
        with path.open("rb") as source:
            source.seek(0x3C)
            offset_bytes = source.read(4)
            if len(offset_bytes) != 4:
                return False
            pe_offset = struct.unpack("<I", offset_bytes)[0]
            source.seek(pe_offset)
            header = source.read(6)
        return len(header) == 6 and header[:4] == b"PE\0\0" and struct.unpack("<H", header[4:])[0] == 0x8664
    except OSError:
        return False


class MobileOfficeReadError(RuntimeError):
    pass


@dataclass(frozen=True)
class MobileOfficeAccount:
    account_id: str
    display_name: str
    account_dir: Path


@dataclass(frozen=True)
class MobileOfficeGroup:
    group_id: str
    display_name: str
    table_name: str | None
    has_local_messages: bool


@dataclass(frozen=True)
class MobileOfficeMessage:
    local_id: int
    external_id: str
    timestamp_ms: int
    sender_id: str
    sender_name: str
    is_self: bool
    content_type: str
    base_type: int
    msg_type: str
    content_text: str
    content_json: dict[str, Any]
    content_raw: str
    content_raw_encoding: str


@dataclass(frozen=True)
class MobileOfficeTableFingerprint:
    file_identity: str
    schema_version: int
    rootpage: int
    create_sql_sha256: str


@dataclass(frozen=True)
class MobileOfficeReadPage:
    items: list[MobileOfficeMessage]
    next_after_local_id: int
    has_more: bool
    scanned: int
    table_fingerprint: MobileOfficeTableFingerprint | None
    anchor_external_id: str | None
    upper_local_id: int = 0
    prior_external_id: str | None = None


class _SqlCipher:
    SQLITE_OK = 0
    SQLITE_ROW = 100
    SQLITE_DONE = 101
    SQLITE_BUSY = 5
    SQLITE_LOCKED = 6
    OPEN_READONLY = 0x00000001

    def __init__(self, path: Path, key: str, dll_path: Path) -> None:
        if struct.calcsize("P") != 8:
            raise MobileOfficeReadError("Mobile Office SQLCipher requires a 64-bit Python runtime")
        if not dll_path.is_file():
            raise MobileOfficeReadError("MOBILE_OFFICE_SQLCIPHER_DLL must point to a 64-bit SQLCipher library")
        if not is_x64_pe_dll(dll_path):
            raise MobileOfficeReadError("MOBILE_OFFICE_SQLCIPHER_DLL must be a 64-bit Windows DLL")
        try:
            key_bytes = key.encode("utf-8")
        except UnicodeEncodeError:
            raise MobileOfficeReadError("SQLCipher credential is not valid Unicode") from None
        try:
            if os.name == "nt" and hasattr(os, "add_dll_directory"):
                self._dll_directory = os.add_dll_directory(str(dll_path.parent))
            self.lib = ctypes.WinDLL(str(dll_path)) if os.name == "nt" else ctypes.CDLL(str(dll_path))
            self._configure()
        except (OSError, AttributeError):
            self.close()
            raise MobileOfficeReadError("Unable to load SQLCipher DLL or required exports") from None
        self.handle = ctypes.c_void_p()
        flags = self.OPEN_READONLY
        rc = self.lib.sqlite3_open_v2(os.fsencode(path), ctypes.byref(self.handle), flags, None)
        if rc != self.SQLITE_OK:
            message = self.lib.sqlite3_errmsg(self.handle) if self.handle else None
            detail = message.decode("utf-8", "replace") if message else "SQLite error"
            self.close()
            if rc in (self.SQLITE_BUSY, self.SQLITE_LOCKED):
                raise MobileOfficeReadError("SQLITE_BUSY while attempting to open database")
            raise MobileOfficeReadError(f"SQLCipher open failed ({rc}): {detail}")
        rc = self.lib.sqlite3_key(self.handle, key_bytes, len(key_bytes))
        if rc != self.SQLITE_OK:
            self.close()
            raise MobileOfficeReadError("Unable to set SQLCipher key")
        self.lib.sqlite3_busy_timeout(self.handle, BUSY_TIMEOUT_MS)

    def _configure(self) -> None:
        lib = self.lib
        lib.sqlite3_open_v2.argtypes = [ctypes.c_char_p, ctypes.POINTER(ctypes.c_void_p), ctypes.c_int, ctypes.c_char_p]
        lib.sqlite3_open_v2.restype = ctypes.c_int
        lib.sqlite3_key.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_int]
        lib.sqlite3_key.restype = ctypes.c_int
        lib.sqlite3_busy_timeout.argtypes = [ctypes.c_void_p, ctypes.c_int]
        lib.sqlite3_busy_timeout.restype = ctypes.c_int
        lib.sqlite3_prepare_v2.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_int, ctypes.POINTER(ctypes.c_void_p), ctypes.c_void_p]
        lib.sqlite3_prepare_v2.restype = ctypes.c_int
        lib.sqlite3_step.argtypes = [ctypes.c_void_p]
        lib.sqlite3_step.restype = ctypes.c_int
        lib.sqlite3_finalize.argtypes = [ctypes.c_void_p]
        lib.sqlite3_finalize.restype = ctypes.c_int
        lib.sqlite3_column_count.argtypes = [ctypes.c_void_p]
        lib.sqlite3_column_count.restype = ctypes.c_int
        lib.sqlite3_column_name.argtypes = [ctypes.c_void_p, ctypes.c_int]
        lib.sqlite3_column_name.restype = ctypes.c_char_p
        lib.sqlite3_column_type.argtypes = [ctypes.c_void_p, ctypes.c_int]
        lib.sqlite3_column_type.restype = ctypes.c_int
        lib.sqlite3_column_text.argtypes = [ctypes.c_void_p, ctypes.c_int]
        lib.sqlite3_column_text.restype = ctypes.c_void_p
        lib.sqlite3_column_blob.argtypes = [ctypes.c_void_p, ctypes.c_int]
        lib.sqlite3_column_blob.restype = ctypes.c_void_p
        lib.sqlite3_column_bytes.argtypes = [ctypes.c_void_p, ctypes.c_int]
        lib.sqlite3_column_bytes.restype = ctypes.c_int
        lib.sqlite3_errmsg.argtypes = [ctypes.c_void_p]
        lib.sqlite3_errmsg.restype = ctypes.c_char_p
        lib.sqlite3_close.argtypes = [ctypes.c_void_p]
        lib.sqlite3_close.restype = ctypes.c_int

    def _raise_sqlite(self, action: str, code: int) -> None:
        message = self.lib.sqlite3_errmsg(self.handle)
        detail = message.decode("utf-8", "replace") if message else "SQLite error"
        if code in (self.SQLITE_BUSY, self.SQLITE_LOCKED):
            raise MobileOfficeReadError(f"SQLITE_BUSY while attempting to {action}")
        raise MobileOfficeReadError(f"SQLCipher {action} failed ({code}): {detail}")

    def query(self, sql: str) -> list[dict[str, Any]]:
        statement = ctypes.c_void_p()
        rc = self.lib.sqlite3_prepare_v2(self.handle, sql.encode("utf-8"), -1, ctypes.byref(statement), None)
        if rc != self.SQLITE_OK:
            self._raise_sqlite("prepare query", rc)
        rows: list[dict[str, Any]] = []
        try:
            columns = self.lib.sqlite3_column_count(statement)
            names = [self.lib.sqlite3_column_name(statement, i).decode("utf-8", "replace") for i in range(columns)]
            while True:
                rc = self.lib.sqlite3_step(statement)
                if rc == self.SQLITE_DONE:
                    return rows
                if rc != self.SQLITE_ROW:
                    self._raise_sqlite("read query", rc)
                row: dict[str, Any] = {}
                for index, name in enumerate(names):
                    value_type = self.lib.sqlite3_column_type(statement, index)
                    if value_type == 5:
                        row[name] = None
                        continue
                    pointer = self.lib.sqlite3_column_blob(statement, index)
                    length = self.lib.sqlite3_column_bytes(statement, index)
                    data = ctypes.string_at(pointer, length) if pointer and length else b""
                    if value_type in (1, 2, 3):
                        try:
                            row[name] = data.decode("utf-8")
                        except UnicodeDecodeError:
                            raise MobileOfficeReadError("SQLCipher returned an invalid UTF-8 field") from None
                    else:
                        row[name] = data
                rows.append(row)
        finally:
            self.lib.sqlite3_finalize(statement)

    def close(self) -> None:
        if getattr(self, "handle", None):
            self.lib.sqlite3_close(self.handle)
            self.handle = ctypes.c_void_p()
        dll_directory = getattr(self, "_dll_directory", None)
        if dll_directory is not None:
            dll_directory.close()
            self._dll_directory = None

    def __enter__(self) -> _SqlCipher:  # noqa: PYI034
        return self

    def __exit__(self, *_: object) -> None:
        self.close()


class MobileOfficeReader:
    def __init__(
        self,
        data_dir: Path | str,
        secret_key: str,
        dll_path: Path | str | None = None,
        keys_file: Path | str | None = None,
    ) -> None:
        self.data_dir = Path(data_dir).expanduser().resolve()
        self.secret_key = secret_key
        self.dll_path = Path(dll_path).expanduser().resolve() if dll_path else None
        self.keys_file = Path(keys_file).expanduser().resolve() if keys_file else None
        self._explicit_key_cache: dict[str, str] | None = None
        self._credentials: dict[str, str] = {}

    def list_accounts(self) -> list[MobileOfficeAccount]:
        if not self.data_dir.is_dir():
            raise MobileOfficeReadError("MOBILE_OFFICE_DATA_DIR must point to an existing directory")
        accounts = []
        for account_dir in sorted(self.data_dir.iterdir(), key=lambda path: path.name.casefold()):
            msg_db = account_dir / "sqlite" / "DataBases_msg.db"
            if not account_dir.is_dir() or not msg_db.is_file():
                continue
            try:
                account_id = account_identity(account_dir.name, self.secret_key)
            except IdentityError:
                continue
            accounts.append(MobileOfficeAccount(account_id, "移动办公账号", account_dir))
        return accounts

    def _account(self, account_id: str) -> MobileOfficeAccount:
        for account in self.list_accounts():
            if account.account_id == account_id:
                return account
        raise MobileOfficeReadError("Mobile Office account not found or identity does not match this host")

    def _dll(self) -> Path:
        if self.dll_path is not None:
            return self.dll_path
        resolved = default_dll()
        if resolved is None:
            raise MobileOfficeReadError(
                "No SQLCipher DLL found; run `mobile-office-cli init` "
                "or set MOBILE_OFFICE_SQLCIPHER_DLL"
            )
        return resolved

    def _configured_keys(self) -> dict[str, str]:
        if self._explicit_key_cache is not None:
            return self._explicit_key_cache
        keys: dict[str, str] = {}
        if self.keys_file is not None:
            try:
                data = json.loads(self.keys_file.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                raise MobileOfficeReadError("Unable to read MOBILE_OFFICE_KEYS_FILE as UTF-8 JSON") from None
            if isinstance(data, dict):
                keys = {
                    str(name): value
                    for name, value in data.items()
                    if isinstance(value, str) and value and "\0" not in value
                }
        self._explicit_key_cache = keys
        return keys

    def _opens(self, account: MobileOfficeAccount, credential: str) -> bool:
        try:
            with _SqlCipher(
                account.account_dir / "sqlite" / "DataBases_msg.db", credential, self._dll()
            ) as db:
                db.query("SELECT count(*) AS n FROM sqlite_master")
        except MobileOfficeReadError:
            return False
        return True

    def credential(self, account: MobileOfficeAccount) -> str:
        """Return a credential proven to open this account's message database."""

        cached = self._credentials.get(account.account_id)
        if cached:
            return cached
        configured = self._configured_keys().get(account.account_id)
        if configured is not None:
            if not self._opens(account, configured):
                raise MobileOfficeReadError(
                    "Configured credential for this account cannot open the database"
                )
            self._credentials[account.account_id] = configured
            return configured
        for candidate in derive_candidates(account.account_dir.name):
            if self._opens(account, candidate):
                self._credentials[account.account_id] = candidate
                return candidate
        raise MobileOfficeReadError(
            "No SQLCipher credential could open this account; "
            "configure MOBILE_OFFICE_KEYS_FILE to supply one"
        )

    def verify(self, account_id: str) -> None:
        """Raise unless a working credential opens this account."""

        self.credential(self._account(account_id))

    def _connect(self, account: MobileOfficeAccount, database: str) -> _SqlCipher:
        credential = self.credential(account)
        path = account.account_dir / "sqlite" / database
        return _SqlCipher(path, credential, self._dll())

    def list_groups(self, account_id: str) -> list[MobileOfficeGroup]:
        account = self._account(account_id)
        with self._connect(account, "DataBases_group.db") as groups_db, self._connect(account, "DataBases_msg.db") as msg_db:
            group_rows = groups_db.query("SELECT name, uri FROM groups")
            tables = {row["name"] for row in msg_db.query("SELECT name FROM sqlite_master WHERE type='table'")}
        groups = []
        for row in group_rows:
            match = re.search(r"group:([0-9]+)", str(row.get("uri") or ""))
            if not match or not _GROUP_ID_RE.fullmatch(match.group(1)):
                continue
            group_id = match.group(1)
            table = f"messageGroup_{group_id}"
            exists = table in tables
            groups.append(MobileOfficeGroup(group_id, str(row.get("name") or "").strip(), table if exists else None, exists))
        return groups

    def table_fingerprint(self, account_id: str, group_id: str) -> MobileOfficeTableFingerprint | None:
        if not _GROUP_ID_RE.fullmatch(group_id):
            raise MobileOfficeReadError("Invalid group ID")
        account = self._account(account_id)
        path = account.account_dir / "sqlite" / "DataBases_msg.db"
        with self._connect(account, "DataBases_msg.db") as db:
            rows = db.query(
                "SELECT rootpage, sql FROM sqlite_master WHERE type='table' "
                f"AND name='messageGroup_{group_id}'"
            )
            if not rows:
                return None
            schema_version = int(db.query("PRAGMA schema_version")[0]["schema_version"])
            stat = path.stat()
            file_identity = f"{stat.st_dev}:{stat.st_ino}"
            create_sql = str(rows[0].get("sql") or "")
            return MobileOfficeTableFingerprint(file_identity, schema_version, int(rows[0]["rootpage"]), hashlib.sha256(create_sql.encode()).hexdigest())

    def table_anchor(self, account_id: str, group_id: str, local_id: int) -> tuple[int, str] | None:
        if not _GROUP_ID_RE.fullmatch(group_id):
            raise MobileOfficeReadError("Invalid group ID")
        account = self._account(account_id)
        table = f"messageGroup_{group_id}"
        with self._connect(account, "DataBases_msg.db") as db:
            rows = db.query(f"SELECT id, msgId, uuid FROM {table} WHERE id = {int(local_id)}")
        if not rows:
            return None
        external_id = rows[0].get("msgId") or rows[0].get("uuid")
        return (int(rows[0]["id"]), str(external_id)) if external_id else None

    def read_messages(
        self, account_id: str, group_id: str, after_local_id: int, limit: int,
        *, upper_local_id: int | None = None,
    ) -> MobileOfficeReadPage:
        if not _GROUP_ID_RE.fullmatch(group_id) or after_local_id < 0 or not 1 <= limit <= MAX_PAGE_SIZE:
            raise MobileOfficeReadError("Invalid group, cursor, or page size")
        account = self._account(account_id)
        table = f"messageGroup_{group_id}"
        with self._connect(account, "DataBases_msg.db") as db:
            db.query("BEGIN")
            try:
                fingerprint_rows = db.query(
                    "SELECT rootpage, sql FROM sqlite_master WHERE type='table' "
                    f"AND name='{table}'"
                )
                if not fingerprint_rows:
                    db.query("COMMIT")
                    return MobileOfficeReadPage([], after_local_id, False, 0, None, None)
                schema_version = int(db.query("PRAGMA schema_version")[0]["schema_version"])
                stat = (account.account_dir / "sqlite" / "DataBases_msg.db").stat()
                create_sql = str(fingerprint_rows[0].get("sql") or "")
                fingerprint = MobileOfficeTableFingerprint(
                    f"{stat.st_dev}:{stat.st_ino}", schema_version,
                    int(fingerprint_rows[0]["rootpage"]),
                    hashlib.sha256(create_sql.encode()).hexdigest(),
                )
                if upper_local_id is None:
                    upper_local_id = int(
                        db.query(f"SELECT COALESCE(MAX(id), 0) AS max_id FROM {table}")[0]["max_id"]
                    )
                prior = db.query(
                    f"SELECT msgId, uuid FROM {table} WHERE id = {int(after_local_id)}"
                ) if after_local_id else []
                prior_external_id = (prior[0]["msgId"] or prior[0]["uuid"]) if prior else None
                rows = db.query(
                    f"SELECT id, msgId, uuid, timeStamp, sender, fromNickname, isOwn, contentType, "
                    f"CAST(contentBuffer AS BLOB) AS contentBuffer "
                    f"FROM {table} WHERE id > {int(after_local_id)} AND id <= {int(upper_local_id)} "
                    f"ORDER BY id ASC LIMIT {int(limit) + 1}"
                )
                db.query("COMMIT")
            except (MobileOfficeReadError, OSError, ValueError, TypeError):
                db.query("ROLLBACK")
                raise
        selected = rows[:limit]
        items = []
        account_digits = "".join(re.findall(r"[0-9]", account.account_dir.name))
        for row in selected:
            message = self._message(row)
            sender_digits = "".join(re.findall(r"[0-9]", message.sender_id))
            if message.is_self or (account_digits and sender_digits == account_digits):
                message = MobileOfficeMessage(
                    **{
                        **message.__dict__,
                        "sender_id": account.account_id,
                        "sender_name": "我",
                        "is_self": True,
                    }
                )
            elif sender_digits and (
                sender_digits == message.sender_id or len(sender_digits) in {11, 13}
            ):
                sender_hash = hmac.new(
                    self.secret_key.encode("utf-8"),
                    b"mobile-office-sender:v1\0" + sender_digits.encode("ascii"),
                    hashlib.sha256,
                ).hexdigest()
                message = MobileOfficeMessage(
                    **{**message.__dict__, "sender_id": f"mobile-office-sender:v1:{sender_hash}"}
                )
            items.append(message)
        next_id = int(selected[-1]["id"]) if selected else after_local_id
        anchor_id = str(selected[-1].get("msgId") or selected[-1].get("uuid") or "") if selected else ""
        return MobileOfficeReadPage(
            items, next_id, len(rows) > limit, len(selected), fingerprint, anchor_id or None, upper_local_id,
            str(prior_external_id) if prior_external_id else None,
        )

    @staticmethod
    def _message(row: dict[str, Any]) -> MobileOfficeMessage:
        external_id = row.get("msgId") or row.get("uuid")
        if not external_id or len(str(external_id)) > 255:
            raise MobileOfficeReadError("Message identity is missing or exceeds the supported length")
        try:
            timestamp_ms = int(float(row.get("timeStamp")))
            datetime.fromtimestamp(timestamp_ms / 1000, tz=timezone.utc)
        except (ValueError, TypeError, OverflowError, OSError):
            raise MobileOfficeReadError("Message timestamp is invalid") from None
        raw = row.get("contentBuffer")
        encoding = "text"
        if isinstance(raw, bytes):
            try:
                content = raw.decode("utf-8", "strict")
            except UnicodeDecodeError:
                import base64
                content = base64.b64encode(raw).decode("ascii")
                encoding = "base64"
        else:
            content = str(raw or "")
        content_type = str(row.get("contentType") or "").strip().lower()
        sender_name = str(row.get("fromNickname") or "").strip()
        nickname_digits = "".join(re.findall(r"[0-9]", sender_name))
        if len(nickname_digits) in {11, 13}:
            sender_name = "成员"
        type_map = {
            "text": ("text", ""), "funguide": ("text", ""), "notice": ("text", ""),
            "image": ("image", "[图片]"), "img": ("image", "[图片]"), "picture": ("image", "[图片]"),
            "video": ("video", "[视频]"), "audio": ("audio", "[语音]"), "voice": ("audio", "[语音]"),
            "file": ("file", "[文件]"), "document": ("file", "[文件]"),
            "card": ("contact", "[名片]"), "vcard": ("contact", "[名片]"), "contact": ("contact", "[名片]"),
            "location": ("location", "[位置]"), "geo": ("location", "[位置]"),
        }
        msg_type, placeholder = type_map.get(content_type, ("unknown", f"[移动办公消息：{content_type or '未知类型'}]"))
        content_text = content if msg_type == "text" else placeholder
        base_type = {
            "text": 1, "funguide": 1, "notice": 1,
            "image": 3, "img": 3, "picture": 3,
            "video": 43, "audio": 34, "voice": 34,
            "file": 49, "document": 49, "card": 42, "vcard": 42,
            "contact": 42, "location": 48, "geo": 48,
        }.get(content_type, 0)
        content_json = {"source": "mobile_office", "content_type": content_type}
        if encoding == "base64":
            content_text = f"[移动办公消息：{content_type or '未知类型'}]"
        return MobileOfficeMessage(
            int(row["id"]), str(external_id), timestamp_ms,
            str(row.get("sender") or ""), sender_name or "成员",
            str(row.get("isOwn") or "0") == "1", content_type, base_type, msg_type,
            content_text, content_json, content, encoding,
        )
