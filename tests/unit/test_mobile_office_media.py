from __future__ import annotations

import base64
import hashlib
import json
import struct
import threading
import time
import zlib

import pytest

from wechat_mobile_office_archive.mobile_office import media


ORIGIN = "https://d.andfx.net/v1/public/file/public/file/downOrigin/" + "A" * 32
JPEG = base64.b64decode(
    "/9j/4AAQSkZJRgABAgAAAQABAAD//gAPTGF2YzYzLjEuMTAxAP/bAEMACAQEBAQEBQUFBQUFBgYGBgYGBgYGBgYGBgcH"
    "BwgICAcHBwYGBwcICAgICQkJCAgICAkJCgoKDAwLCw4ODhERFP/EAEwAAQEAAAAAAAAAAAAAAAAAAAAGAQEBAAAAAAAAAAAA"
    "AAAAAAAGBxABAAAAAAAAAAAAAAAAAAAAABEBAAAAAAAAAAAAAAAAAAAAAP/AABEIAAIAAgMBIgACEQADEQD/2gAMAwEAAhED"
    "EQA/AIsATX9//9k="
)


def _png(*, width=1, value=0):
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    header = struct.pack(">IIBBBBB", width, 1, 8, 0, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", zlib.compress(bytes((0, value)))) + chunk(b"IEND", b"")


@pytest.mark.parametrize("encoding", ["text", "base64"])
def test_parse_source_reference(encoding):
    raw = "CMC|" + json.dumps({
        "hdFile": {"localUrl": "temp/2026-12/source.jpg", "fileUrl": ORIGIN,
                   "fileName": "source.jpg", "fileSize": 432, "fileHash": "a" * 32},
        "localUrl": "temp/2026-12/thumbnail.compress", "file": "thumbnail.compress", "size": "432",
    })
    if encoding == "base64":
        raw = base64.b64encode(raw.encode()).decode()
    ref = media.parse_image_reference(raw, encoding)

    assert ref is not None
    assert ref.original_path == "temp/2026-12/source.jpg"
    assert ref.original_url == ORIGIN
    assert ref.original_size == 432
    assert ref.original_hash == "a" * 32
    assert ref.thumbnail_path == "temp/2026-12/thumbnail.compress"
    assert ref.thumbnail_name == "thumbnail.compress"
    assert ORIGIN not in repr(ref)


@pytest.mark.parametrize(("payload", "encoding"), [("CMC|oops", "text"), ("[]", "text"),
                                                    ("no-blob!", "base64"), ("{}", "other")])
def test_bad_references_fall_back_to_image_without_asset(payload, encoding):
    reference = media.parse_image_reference(payload, encoding)
    assert reference is None
    assert media.resolve_mobile_office_image(reference, None, max_bytes=1024).original.status == "not_downloaded"


def test_local_original_prevents_outbound_request_and_keeps_thumbnail(tmp_path, monkeypatch):
    account = tmp_path / "account"
    month = account / "temp" / "2026-12"
    month.mkdir(parents=True)
    original = _png(value=120)
    thumbnail = _png(value=42)
    (month / "original.png").write_bytes(original)
    (month / "thumb.compress").write_bytes(thumbnail)
    monkeypatch.setattr(media, "_download_original", lambda *_: pytest.fail("valid local original must be reused"))
    reference = media.MobileOfficeImageReference(
        original_path=(month / "original.png").as_uri(), thumbnail_name="thumb.compress",
        original_url=ORIGIN, original_size=len(original), original_hash=hashlib.md5(original).hexdigest(),
    )

    result = media.resolve_mobile_office_image(reference, account, max_bytes=1024)
    assert result.original.data == original
    assert result.original.source == "local"
    assert result.thumbnail is not None and result.thumbnail.data == thumbnail
    assert result.thumbnail.source == "local"


def test_local_thumbnail_and_remote_original_use_separate_integrity(tmp_path, monkeypatch):
    temp = tmp_path / "temp"
    temp.mkdir()
    thumbnail = _png(value=11)
    original = _png(value=22)
    (temp / "thumb.compress").write_bytes(thumbnail)
    monkeypatch.setattr(media, "_download_original", lambda *_: original)
    reference = media.MobileOfficeImageReference(
        thumbnail_path="thumb.compress", original_url=ORIGIN,
        original_hash=hashlib.sha1(original).hexdigest(), original_size=len(original),
    )

    result = media.resolve_mobile_office_image(reference, tmp_path, max_bytes=1024)
    assert result.original.data == original
    assert result.thumbnail is not None and result.thumbnail.data == thumbnail


def test_matching_source_hash_allows_inaccurate_declared_size(monkeypatch):
    original = _png()
    monkeypatch.setattr(media, "_download_original", lambda *_: original)
    reference = media.MobileOfficeImageReference(
        original_url=ORIGIN, original_size=1, original_hash=hashlib.sha1(original).hexdigest(),
    )

    result = media.resolve_mobile_office_image(reference, None, max_bytes=1024)

    assert result.original.status == "available"
    assert result.original.data == original
    assert result.original.source == "cdn"


def test_unverified_original_basename_does_not_promote_a_thumbnail(tmp_path):
    temp = tmp_path / "temp"
    temp.mkdir()
    thumbnail = _png()
    (temp / "same-name.png").write_bytes(thumbnail)
    reference = media.MobileOfficeImageReference(
        original_name="same-name.png", thumbnail_name="same-name.png",
    )

    result = media.resolve_mobile_office_image(reference, tmp_path, max_bytes=1024)
    assert result.original.status == "not_downloaded"
    assert result.thumbnail is not None and result.thumbnail.data == thumbnail


def test_remote_hash_mismatch_is_accepted_and_marked_non_original(tmp_path, monkeypatch):
    temp = tmp_path / "temp"
    temp.mkdir()
    thumbnail = _png(value=11)
    original = _png(value=22)
    (temp / "thumb.compress").write_bytes(thumbnail)
    monkeypatch.setattr(media, "_download_original", lambda *_: original)
    reference = media.MobileOfficeImageReference(
        thumbnail_name="thumb.compress", original_url=ORIGIN, original_hash="0" * 40,
        original_size=len(original) + 1,
    )

    result = media.resolve_mobile_office_image(reference, tmp_path, max_bytes=1024)
    # The vendor CDN copy need not match the client's fileHash/fileSize, but it
    # must still be a complete, structurally valid image with provenance marked.
    assert result.original.status == "available"
    assert result.original.data == original
    assert result.original.source == "cdn"
    assert result.thumbnail is not None and result.thumbnail.data == thumbnail
    assert result.thumbnail.source == "local"


@pytest.mark.parametrize(("expected_size", "expected_hash", "reason"), [
    (1, None, "原图大小与消息记录不一致"),
    (None, "0" * 40, "原图内容与消息校验值不一致"),
])
def test_local_cache_still_rejects_mismatched_declared_original(
    tmp_path, monkeypatch, expected_size, expected_hash, reason,
):
    temp = tmp_path / "temp"
    temp.mkdir()
    (temp / "image.png").write_bytes(_png())
    monkeypatch.setattr(media, "_download_original", lambda *_: pytest.fail("local mismatch must not fall back to CDN"))
    reference = media.MobileOfficeImageReference(
        original_path="image.png", original_size=expected_size, original_hash=expected_hash,
    )

    result = media.resolve_mobile_office_image(reference, tmp_path, max_bytes=1024)
    assert result.original.status == "decode_failed"
    assert result.original.error_summary == reason
    assert result.original.data is None
    assert result.original.source == "local"


@pytest.mark.parametrize(("data", "status"), [(_png()[:-8], "decode_failed"), (_png(width=30001), "too_large")])
def test_invalid_or_oversized_image_never_becomes_a_valid_variant(tmp_path, data, status):
    temp = tmp_path / "temp"
    temp.mkdir()
    (temp / "image.png").write_bytes(data)

    result = media.resolve_mobile_office_image(
        media.MobileOfficeImageReference(original_path="image.png"), tmp_path, max_bytes=1024,
    )
    assert result.original.status == status
    assert result.original.data is None


def test_jpeg_dimensions_and_required_scan_data():
    result = media._validate_image(JPEG)
    assert (result.mime_type, result.width, result.height) == ("image/jpeg", 2, 2)
    with pytest.raises(media._ImageFailure, match="图片文件不完整"):
        media._validate_image(JPEG[:-7] + b"\xff\xd9")


def test_cache_reader_rejects_cross_account_path_and_links(tmp_path):
    other = tmp_path / "other-account"
    other.mkdir()
    source = other / "image.png"
    source.write_bytes(_png())
    temp = tmp_path / "account" / "temp"
    temp.mkdir(parents=True)
    result = media.resolve_mobile_office_image(
        media.MobileOfficeImageReference(original_path=str(source)), temp.parent, max_bytes=1024,
    )
    assert result.original.status == "not_downloaded"
    try:
        (temp / "link.png").symlink_to(source)
    except OSError:
        pytest.skip("test environment cannot create a symbolic link")
    result = media.resolve_mobile_office_image(
        media.MobileOfficeImageReference(original_path="link.png"), temp.parent, max_bytes=1024,
    )
    assert result.original.status == "not_downloaded"


@pytest.mark.parametrize("url", [ORIGIN.replace("https", "http"), ORIGIN + "?x=y", ORIGIN.replace("d.andfx.net", "evil.test"),
                                  ORIGIN.replace("downOrigin", "downThumb"), ORIGIN.replace("d.andfx.net", "d.andfx.net:8443"),
                                  "https://["])
def test_invalid_origin_is_rejected_before_network(monkeypatch, url):
    monkeypatch.setattr(media, "_connect_origin", lambda *_: pytest.fail("unsafe origin reached transport"))
    result = media.resolve_mobile_office_image(
        media.MobileOfficeImageReference(original_url=url), None, max_bytes=1024,
    )
    assert result.original.status == "not_downloaded"


class FakeHttpSocket:
    def __init__(self, payload):
        self.payload = payload
        self.closed = False

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.closed = True

    def settimeout(self, timeout):
        assert 0 <= timeout <= 10

    def sendall(self, request):
        assert b"Host: d.andfx.net\r\n" in request

    def recv_into(self, buffer):
        size = min(len(buffer), len(self.payload), 16)
        buffer[:size] = self.payload[:size]
        self.payload = self.payload[size:]
        return size


@pytest.mark.parametrize(("response", "status"), [
    (b"HTTP/1.1 302 Found\r\nLocation: https://example.test/\r\n\r\n", "not_downloaded"),
    (b"HTTP/1.1 200 OK\r\nContent-Length: 2000\r\n\r\n", "too_large"),
    (b"HTTP/1.1 200 OK\r\nContent-Length: 100\r\n\r\n" + _png(), "decode_failed"),
    (b"HTTP/1.1 200 OK\r\n\r\n" + _png(), "available"),
    (b"HTTP/1.1 200 OK\r\n\r\n" + (b"x" * 1025), "too_large"),
])
def test_origin_transport_caps_bytes_and_does_not_follow_redirects(monkeypatch, response, status):
    channel = FakeHttpSocket(response)
    monkeypatch.setattr(media, "_connect_origin", lambda *_: channel)
    result = media.resolve_mobile_office_image(
        media.MobileOfficeImageReference(original_url=ORIGIN), None, max_bytes=1024,
    )
    assert result.original.status == status
    assert channel.closed


def test_resolved_private_and_multicast_targets_never_open_socket(monkeypatch):
    monkeypatch.setattr(media, "_resolve_origin", lambda *_: [
        (media.socket.AF_INET, media.socket.SOCK_STREAM, 6, "", (address, 443))
        for address in ("127.0.0.1", "192.168.0.1", "224.0.0.1")
    ])
    monkeypatch.setattr(media.socket, "socket", lambda *_: pytest.fail("non-public address reached connect"))
    with pytest.raises(media._ImageFailure):
        media._connect_origin(time.monotonic() + 1, None)


def test_tls_connection_uses_dns_address_and_vendor_server_name(monkeypatch):
    target = ("93.184.215.14", 443)
    monkeypatch.setattr(media, "_resolve_origin", lambda *_: [
        (media.socket.AF_INET, media.socket.SOCK_STREAM, 6, "", target),
    ])
    calls = []

    class Socket:
        def settimeout(self, timeout):
            assert 0 < timeout <= 1

        def connect(self, address):
            calls.append(address)

        def getpeername(self):
            return target

        def close(self):
            pass

    class Context:
        def wrap_socket(self, socket, *, server_hostname):
            assert isinstance(socket, Socket)
            calls.append(server_hostname)
            return "tls socket"

    monkeypatch.setattr(media.socket, "socket", lambda *_: Socket())
    monkeypatch.setattr(media.ssl, "create_default_context", Context)
    assert media._connect_origin(time.monotonic() + 1, None) == "tls socket"
    assert calls == [target, "d.andfx.net"]


def test_request_deadline_closes_socket_and_cancellation_does_not_request(monkeypatch):
    channel = FakeHttpSocket(b"HTTP/1.1 200 OK\r\n\r\n" + _png())
    monkeypatch.setattr(media, "_connect_origin", lambda *_: channel)
    monkeypatch.setattr(media, "_REMOTE_TIMEOUT", 0)
    reference = media.MobileOfficeImageReference(original_url=ORIGIN)
    result = media.resolve_mobile_office_image(reference, None, max_bytes=1024)
    assert result.original.status == "not_downloaded"
    assert channel.closed

    stopping = threading.Event()
    stopping.set()
    monkeypatch.setattr(media, "_connect_origin", lambda *_: pytest.fail("cancelled request connected"))
    assert media.resolve_mobile_office_image(reference, None, max_bytes=1024, stopping=stopping).original.data is None
