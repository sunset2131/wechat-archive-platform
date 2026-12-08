from __future__ import annotations

import hashlib
import json
import struct
from datetime import datetime, timezone
from pathlib import Path

from Crypto.Cipher import AES

from wechat_mobile_office_archive.collector import media
from wechat_mobile_office_archive.archive.media import _paths_for_message, resolve_asset_path
from wechat_mobile_office_archive.collector.media import (
    V4_FIXED_KEY,
    V4_HEADER_DYNAMIC,
    decode_image,
    image_mime,
    store_asset,
)
from wechat_mobile_office_archive.config import get_settings, reset_settings_cache
from wechat_mobile_office_archive.db.models import Account, MediaAsset, Message


def test_decode_legacy_xor_image(tmp_path: Path):
    jpeg = b"\xff\xd8\xffpayload"
    encrypted = bytes(byte ^ 0x2A for byte in jpeg)
    source = tmp_path / "image.dat"
    source.write_bytes(encrypted)

    result = decode_image(source, max_bytes=1024)

    assert result.status == "available"
    assert result.data == jpeg
    assert result.mime_type == "image/jpeg"


def test_decode_wechat_v4_fixed_key(tmp_path: Path):
    jpeg = b"\xff\xd8\xff"
    padding = AES.block_size - len(jpeg)
    encrypted = AES.new(V4_FIXED_KEY, AES.MODE_ECB).encrypt(jpeg + bytes([padding]) * padding)
    header = b"\x07\x08V1\x08\x07" + struct.pack("<II", len(jpeg), 0) + b"\0"
    source = tmp_path / "image.dat"
    source.write_bytes(header + encrypted)

    result = decode_image(source, max_bytes=1024)

    assert result.status == "available"
    assert result.data == jpeg
    assert result.mime_type == "image/jpeg"


def test_decode_wechat_v4_dynamic_key_from_local_config(tmp_path: Path):
    jpeg = b"\xff\xd8\xff"
    image_key = bytes(range(AES.block_size))
    padding = AES.block_size - len(jpeg)
    encrypted = AES.new(image_key, AES.MODE_ECB).encrypt(jpeg + bytes([padding]) * padding)
    header = V4_HEADER_DYNAMIC + struct.pack("<II", len(jpeg), 0) + b"\0"
    source = tmp_path / "image.dat"
    source.write_bytes(header + encrypted)
    config = tmp_path / "config.json"
    config.write_text(json.dumps({"image_key": image_key.hex()}), encoding="utf-8")

    result = decode_image(source, max_bytes=1024, account_config=config)

    assert result.status == "available"
    assert result.data == jpeg


def test_unknown_wechat_v4_key_is_reported_without_raw_dat(tmp_path: Path):
    source = tmp_path / "image.dat"
    source.write_bytes(b"\x07\x08V2\x08\x07" + b"\0" * 64)

    result = decode_image(source, max_bytes=1024)

    assert result.status == "needs_image_key"
    assert result.data is None
    assert "密钥" in (result.error_summary or "")


def test_decode_wechat_v4_checks_wxgf_md5_before_converting(tmp_path: Path, monkeypatch):
    key = b"synthetic-key-16"
    prefix = b"wxgf" + b"\0" * 12
    middle = b"plaintext"
    tail = b"xor payload without a JPEG footer"
    content = prefix + middle + tail
    encrypted = AES.new(key, AES.MODE_ECB).encrypt(prefix + b"\x10" * 16)
    header = V4_HEADER_DYNAMIC + struct.pack("<II", len(prefix), len(tail)) + b"\0"
    source = tmp_path / "image.dat"
    source.write_bytes(header + encrypted + middle + bytes(value ^ 0x42 for value in tail))
    monkeypatch.setenv("WECHAT_CLI_IMAGE_KEY", key.decode("ascii"))
    converted = b"\xff\xd8\xffconverted"

    def convert(data, max_bytes):
        assert data == content
        return converted

    monkeypatch.setattr(media, "_convert_wxgf", convert)
    result = decode_image(source, max_bytes=1024, expected_md5=hashlib.md5(content).hexdigest())
    assert result.status == "available"
    assert result.data == converted

    result = decode_image(source, max_bytes=1024, expected_md5="0" * 32)
    assert result.status == "decode_failed"


def test_media_storage_is_content_addressed_and_resolves_below_root(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("ARCHIVE_MEDIA_DIR", str(tmp_path / "media"))
    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://u:p@localhost/db")
    monkeypatch.setenv("ARCHIVE_SECRET_KEY", "a-secure-test-secret-key-value-123")
    monkeypatch.setenv("ARCHIVE_ADMIN_PASSWORD", "another-secure-password")
    reset_settings_cache()
    image = b"\xff\xd8\xffexample"
    relative, mime, size, width, height = store_asset(
        image, get_settings().media_dir, max_bytes=1024
    )
    asset = MediaAsset(
        id=1,
        sha256=hashlib.sha256(image).hexdigest(),
        relative_path=relative,
        mime_type=mime,
        size_bytes=size,
        width=width,
        height=height,
    )

    assert relative.startswith(asset.sha256[:2])
    assert image_mime(Path(get_settings().media_dir, relative).read_bytes()) == mime
    assert resolve_asset_path(asset) == Path(get_settings().media_dir, relative).resolve()
    asset.relative_path = "../outside.jpg"
    assert resolve_asset_path(asset) is None
    reset_settings_cache()


def test_image_candidates_use_md5_and_conversation_partition(tmp_path: Path):
    db_root = tmp_path / "wxid" / "db_storage"
    conversation_name = "room@chatroom"
    talker_hash = hashlib.md5(conversation_name.encode()).hexdigest()
    account = Account(wxid="wxid-test", db_dir=str(db_root))
    message = Message(
        content_json={"md5": "0123456789abcdef0123456789abcdef"},
        create_time=datetime(2026, 12, 6, tzinfo=timezone.utc),
    )

    original, high_res, thumbnail, _root = _paths_for_message(account, message, conversation_name)

    assert original.name == "0123456789abcdef0123456789abcdef.dat"
    assert original.parent == high_res.parent == thumbnail.parent
    assert original.parent.name == "Img"
    assert original.parent.parent.parent.name == talker_hash
    assert talker_hash in original.parts
