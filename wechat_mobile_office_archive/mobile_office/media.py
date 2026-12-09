"""Resolve verified Mobile Office image variants from cache or their origin."""

from __future__ import annotations

import base64
import binascii
import ctypes
import hashlib
import http.client
import io
import ipaddress
import json
import os
import queue
import re
import socket
import ssl
import stat
import threading
import time
from dataclasses import dataclass
from itertools import islice
from pathlib import Path, PureWindowsPath
from urllib.parse import unquote, urlsplit

from ..collector.media import DecodeResult, _dimensions_exceed_limit, image_dimensions, image_mime

_ORIGIN = "d.andfx.net"
_ORIGIN_PATH = re.compile(r"/v1/[A-Za-z0-9_-]{6}/file/[A-Za-z0-9_-]{6}/file/downOrigin/[A-Za-z0-9_-]{32}")
_MONTH_DIRECTORY = re.compile(r"\d{4}-(?:0[1-9]|1[0-2])")
_SOURCE_HASH = re.compile(r"(?:[0-9a-f]{32}|[0-9a-f]{40})")
_MAX_CACHE_DIRECTORIES = 128
_REMOTE_TIMEOUT = 10.0
_CHUNK_SIZE = 64 * 1024
_DNS_SLOT = threading.BoundedSemaphore(1)
LOCAL_SOURCE = "local"
CDN_SOURCE = "cdn"


@dataclass(frozen=True, repr=False)
class MobileOfficeImageReference:
    original_path: str | None = None
    original_name: str | None = None
    thumbnail_path: str | None = None
    thumbnail_name: str | None = None
    original_url: str | None = None
    original_size: int | None = None
    original_hash: str | None = None


@dataclass(frozen=True, repr=False)
class MobileOfficeMediaResult:
    original: DecodeResult
    thumbnail: DecodeResult | None = None


class _ImageFailure(Exception):
    def __init__(self, status: str, reason: str):
        super().__init__(reason)
        self.result = DecodeResult(status, error_summary=reason)


def _text(value: object, *, limit: int = 4096) -> str | None:
    if isinstance(value, str) and 0 < len(value) <= limit and not any(ord(char) < 32 for char in value):
        return value.strip() or None
    return None


def _positive_size(value: object) -> int | None:
    if type(value) is int and value > 0:
        return value
    if isinstance(value, str) and re.fullmatch(r"[0-9]{1,12}", value):
        return int(value) or None
    return None


def parse_image_reference(content_raw: str, content_encoding: str) -> MobileOfficeImageReference | None:
    """Extract private pointers without copying them into public message metadata."""
    if not content_raw or len(content_raw) > 64 * 1024:
        return None
    try:
        if content_encoding == "base64":
            content_raw = base64.b64decode(content_raw, validate=True).decode("utf-8")
        elif content_encoding != "text":
            return None
        payload = json.loads(content_raw.strip().removeprefix("CMC|"))
    except (ValueError, RecursionError):
        return None
    if not isinstance(payload, dict):
        return None
    original = payload.get("hdFile")
    if not isinstance(original, dict):
        original = {}
    reference = MobileOfficeImageReference(
        original_path=_text(original.get("localUrl")),
        original_name=_text(original.get("fileName")),
        thumbnail_path=_text(payload.get("localUrl")),
        thumbnail_name=_text(payload.get("file")),
        original_url=_text(original.get("fileUrl")),
        original_size=_positive_size(original.get("fileSize")),
        original_hash=_text(original.get("fileHash"), limit=128),
    )
    if not any((reference.original_path, reference.original_name, reference.thumbnail_path,
                reference.thumbnail_name, reference.original_url, reference.original_hash)):
        return None
    return reference


def _cache_path(temp: Path, raw: str | None) -> Path | None:
    if raw is None:
        return None
    try:
        if raw.lower().startswith("file:"):
            uri = urlsplit(raw)
            if uri.netloc or uri.query or uri.fragment:
                return None
            raw = unquote(uri.path)
            if os.name == "nt" and re.match(r"^/[A-Za-z]:/", raw):
                raw = raw[1:]
        if "\x00" in raw:
            return None
        path = Path(raw)
        if not path.is_absolute():
            if path.anchor or PureWindowsPath(raw).anchor:
                return None
            if path.parts and path.parts[0].lower() == "temp":
                path = Path(*path.parts[1:])
            path = temp / path
        relative = path.relative_to(temp)
        if not relative.parts or any(part in ("..", ".") or ":" in part for part in relative.parts):
            return None
        return path
    except ValueError:
        return None


def _is_regular_path(path: Path, *, directory: bool = False) -> bool:
    def safe(info: os.stat_result) -> bool:
        return not (stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400)

    try:
        # Check ancestors from the drive or filesystem root before traversing them.
        for parent in reversed(path.parents):
            info = parent.lstat()
            if not safe(info) or not stat.S_ISDIR(info.st_mode):
                return False
        info = path.lstat()
        return safe(info) and (stat.S_ISDIR(info.st_mode) if directory else stat.S_ISREG(info.st_mode))
    except OSError:
        return False


def _filename(raw: str | None) -> str | None:
    if raw and raw not in {".", ".."} and not any(char in raw for char in "/\\:"):
        return raw
    return None


def _read_cache_file(path: Path, max_bytes: int) -> bytes | None:
    if not _is_regular_path(path):
        return None
    before = path.lstat()
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
    fd = os.open(path, flags | getattr(os, "O_NONBLOCK", 0))
    with os.fdopen(fd, "rb") as source:
        opened = os.fstat(source.fileno())
        if not stat.S_ISREG(opened.st_mode) or not os.path.samestat(before, opened):
            return None
        if not _is_regular_path(path) or not os.path.samestat(path.lstat(), opened):
            return None
        if os.name == "nt" and not _matches_windows_handle(path, source.fileno()):
            return None
        if opened.st_size > max_bytes:
            raise _ImageFailure("too_large", "图片超过配置的大小上限")
        data = source.read(max_bytes + 1)
        if len(data) > max_bytes:
            raise _ImageFailure("too_large", "图片超过配置的大小上限")
        after = os.fstat(source.fileno())
        if after.st_size != len(data) or after.st_mtime_ns != opened.st_mtime_ns:
            raise _ImageFailure("decode_failed", "本机缓存仍在写入")
        return data


def _matches_windows_handle(path: Path, fd: int) -> bool:
    import msvcrt
    from ctypes import wintypes

    # Recheck the path Windows actually opened before reading the handle.
    getter = ctypes.WinDLL("kernel32", use_last_error=True).GetFinalPathNameByHandleW
    getter.argtypes = (wintypes.HANDLE, wintypes.LPWSTR, wintypes.DWORD, wintypes.DWORD)
    getter.restype = wintypes.DWORD
    buffer = ctypes.create_unicode_buffer(32768)
    length = getter(msvcrt.get_osfhandle(fd), buffer, len(buffer), 0)
    if not 0 < length < len(buffer):
        return False
    final_path = buffer.value
    if final_path.startswith("\\\\?\\UNC\\"):
        final_path = "\\\\" + final_path[8:]
    else:
        final_path = final_path.removeprefix("\\\\?\\")
    return Path(final_path) == path


def _valid_png(data: bytes) -> bool:
    image = memoryview(data)
    if len(image) < 45 or data[8:16] != b"\0\0\0\rIHDR":
        return False
    position = 8
    saw_data = False
    while position + 12 <= len(image):
        length = int.from_bytes(image[position : position + 4], "big")
        start = position + 4
        end = start + 4 + length
        if end + 4 > len(image):
            return False
        kind = data[start : start + 4]
        if binascii.crc32(image[start:end]) != int.from_bytes(image[end : end + 4], "big"):
            return False
        if kind == b"IDAT" and length:
            saw_data = True
        if kind == b"IEND":
            return saw_data and length == 0 and end + 4 == len(image)
        position = end + 4
    return False


def _valid_jpeg(data: bytes) -> bool:
    if not data.endswith(b"\xff\xd9"):
        return False
    position = 2
    # Validate the header segment lengths up to the first scan and require scan data.
    while position + 4 < len(data) and data[position] == 0xFF:
        position += 1
        while position < len(data) and data[position] == 0xFF:
            position += 1
        marker = data[position]
        if marker in (0x00, 0xD8, 0xD9) or 0xD0 <= marker <= 0xD7:
            return False
        length = int.from_bytes(data[position + 1 : position + 3], "big")
        position += length + 1
        if length < 2 or position >= len(data) - 2:
            return False
        if marker == 0xDA:
            return length >= 8
    return False


def _validate_image(
    data: bytes, *, expected_size: int | None = None, expected_hash: str | None = None,
    source: str = LOCAL_SOURCE,
) -> DecodeResult:
    # Vendor CDN copies can differ from the message's original (live samples
    # disagree with fileHash), so only local cache entries are hash/size checked.
    if source != CDN_SOURCE:
        if expected_hash is not None:
            expected_hash = expected_hash.lower()
            if not _SOURCE_HASH.fullmatch(expected_hash):
                raise _ImageFailure("decode_failed", "消息记录中的原图校验值格式不受支持")
            algorithm = "md5" if len(expected_hash) == 32 else "sha1"
            if hashlib.new(algorithm, data, usedforsecurity=False).hexdigest() != expected_hash:
                raise _ImageFailure("decode_failed", "原图内容与消息校验值不一致")
        elif expected_size is not None and expected_size != len(data):
            # A verified source digest identifies exact bytes more reliably than
            # the client's size field, which is inconsistent for some live samples.
            raise _ImageFailure("decode_failed", "原图大小与消息记录不一致")
    mime = image_mime(data)
    if mime not in ("image/jpeg", "image/png"):
        raise _ImageFailure("unsupported_format", "中移办公图片格式不受支持")
    width, height = image_dimensions(data, mime)
    if not width or not height:
        raise _ImageFailure("decode_failed", "图片缺少有效宽高")
    if _dimensions_exceed_limit(width, height):
        raise _ImageFailure("too_large", "图片像素尺寸超过安全解码上限")
    if not (_valid_png(data) if mime == "image/png" else _valid_jpeg(data)):
        raise _ImageFailure("decode_failed", "图片文件不完整")
    return DecodeResult("available", data, mime, width, height, source=source)


def _candidate_paths(temp: Path, paths: tuple[str | None, ...], names: tuple[str | None, ...]):
    seen = set()
    for raw in paths:
        path = _cache_path(temp, raw)
        if path is not None and path not in seen:
            seen.add(path)
            yield path
    safe_names = tuple(dict.fromkeys(name for raw in names if (name := _filename(raw))))
    if not safe_names:
        return
    try:
        with os.scandir(temp) as entries:
            months = [temp / entry.name for entry in islice(entries, _MAX_CACHE_DIRECTORIES)
                      if _MONTH_DIRECTORY.fullmatch(entry.name)]
    except OSError:
        return
    for directory in (temp, *sorted(months, reverse=True)):
        for name in safe_names:
            path = directory / name
            if path not in seen:
                yield path


def _cached_variant(
    temp: Path | None, paths, names, max_bytes: int, stopping,
    *, expected_size: int | None = None, expected_hash: str | None = None,
) -> DecodeResult:
    missing = DecodeResult("not_downloaded", error_summary="本机缓存中未找到图片")
    if temp is None or not _is_regular_path(temp, directory=True):
        return missing
    result = missing
    for path in _candidate_paths(temp, paths, names):
        if stopping is not None and stopping.is_set():
            break
        try:
            data = _read_cache_file(path, max_bytes)
            if data is not None:
                return _validate_image(data, expected_size=expected_size, expected_hash=expected_hash)
        except _ImageFailure as exc:
            result = exc.result
        except OSError:
            result = DecodeResult("decode_failed", error_summary="无法读取本机缓存图片")
    return result


def _origin_path(url: str) -> str:
    try:
        parts = urlsplit(url)
    except ValueError:
        raise _ImageFailure("not_downloaded", "消息中的原图地址格式无效") from None
    if (parts.scheme == "https" and parts.netloc in {_ORIGIN, f"{_ORIGIN}:443"}
            and not parts.query and not parts.fragment and "?" not in url and "#" not in url
            and _ORIGIN_PATH.fullmatch(parts.path)):
        return parts.path
    raise _ImageFailure("not_downloaded", "消息中的原图地址不属于允许的厂商接口")


def _time_left(deadline: float, stopping) -> float:
    if stopping is not None and stopping.is_set():
        raise _ImageFailure("not_downloaded", "图片获取已取消")
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise _ImageFailure("not_downloaded", "获取远端原图超时")
    return remaining


def _resolve_origin(deadline: float, stopping):
    # Winsock resolver calls do not accept a socket timeout. Keep at most one
    # outstanding lookup if resolution outlasts the request deadline.
    if not _DNS_SLOT.acquire(blocking=False):
        raise _ImageFailure("not_downloaded", "厂商域名暂未解析")
    outcome = queue.SimpleQueue()

    def lookup():
        try:
            outcome.put(socket.getaddrinfo(_ORIGIN, 443, type=socket.SOCK_STREAM, proto=socket.IPPROTO_TCP))
        except OSError:
            outcome.put(())
        finally:
            _DNS_SLOT.release()

    try:
        threading.Thread(target=lookup, name="mobile-office-origin-dns", daemon=True).start()
    except RuntimeError:
        _DNS_SLOT.release()
        raise _ImageFailure("not_downloaded", "厂商域名暂未解析") from None
    while True:
        try:
            return outcome.get(timeout=min(_time_left(deadline, stopping), 0.1))
        except queue.Empty:
            continue


def _public_address(raw: str):
    address = ipaddress.ip_address(raw)
    if isinstance(address, ipaddress.IPv6Address):
        if address.scope_id is not None:
            return None
        address = address.ipv4_mapped or address
    if address.is_global and not (address.is_multicast or address.is_reserved):
        return address
    return None


def _connect_origin(deadline: float, stopping) -> ssl.SSLSocket:
    targets = _resolve_origin(deadline, stopping)
    context = ssl.create_default_context()
    for family, kind, proto, _, target in targets:
        address = _public_address(target[0])
        if address is None:
            continue
        channel = socket.socket(family, kind, proto)
        try:
            channel.settimeout(_time_left(deadline, stopping))
            channel.connect(target)
            if _public_address(channel.getpeername()[0]) != address:
                continue
            channel.settimeout(_time_left(deadline, stopping))
            return context.wrap_socket(channel, server_hostname=_ORIGIN)
        except OSError:
            continue
        finally:
            # SSL takes ownership of the descriptor when the wrap succeeds.
            channel.close()
    raise _ImageFailure("not_downloaded", "无法连接允许的厂商原图接口")


class _DeadlineReader(io.RawIOBase):
    def __init__(self, channel: ssl.SSLSocket, deadline: float, stopping):
        self.channel = channel
        self.deadline = deadline
        self.stopping = stopping

    def makefile(self, mode):
        return io.BufferedReader(self)

    def readable(self):
        return True

    def readinto(self, buffer):
        self.channel.settimeout(_time_left(self.deadline, self.stopping))
        return self.channel.recv_into(buffer)


def _download_original(url: str, max_bytes: int, stopping) -> bytes:
    path = _origin_path(url)
    deadline = time.monotonic() + _REMOTE_TIMEOUT
    try:
        with _connect_origin(deadline, stopping) as channel:
            channel.settimeout(_time_left(deadline, stopping))
            request = f"GET {path} HTTP/1.1\r\nHost: {_ORIGIN}\r\nAccept-Encoding: identity\r\nConnection: close\r\n\r\n"
            channel.sendall(request.encode("ascii"))
            reader = _DeadlineReader(channel, deadline, stopping)
            with http.client.HTTPResponse(reader) as response, io.BytesIO() as output:
                response.begin()
                if response.status != 200:
                    raise _ImageFailure("not_downloaded", "厂商原图暂不可取")
                if response.getheader("Content-Encoding", "identity").lower() != "identity":
                    raise _ImageFailure("decode_failed", "厂商原图使用了不支持的传输编码")
                length_header = response.getheader("Content-Length")
                declared = _positive_size(length_header)
                if length_header is not None and declared is None:
                    raise _ImageFailure("decode_failed", "厂商原图返回的大小无效")
                if declared is not None and declared > max_bytes:
                    raise _ImageFailure("too_large", "图片超过配置的大小上限")
                while True:
                    _time_left(deadline, stopping)
                    chunk = response.read1(min(_CHUNK_SIZE, max_bytes + 1 - output.tell()))
                    if not chunk:
                        break
                    output.write(chunk)
                    if output.tell() > max_bytes:
                        raise _ImageFailure("too_large", "图片超过配置的大小上限")
                if declared is not None and output.tell() != declared:
                    raise _ImageFailure("decode_failed", "厂商原图传输不完整")
                return output.getvalue()
    except (OSError, http.client.HTTPException, ValueError):
        raise _ImageFailure("not_downloaded", "无法取得厂商原图") from None


def resolve_mobile_office_image(
    reference: MobileOfficeImageReference | None, account_dir: Path | None, *, max_bytes: int,
    stopping=None,
) -> MobileOfficeMediaResult:
    if reference is None:
        return MobileOfficeMediaResult(DecodeResult("not_downloaded", error_summary="消息缺少可验证的图片引用"))
    temp = account_dir.absolute() / "temp" if account_dir is not None else None
    source_hash = (reference.original_hash or "").lower()
    verified_hash = _SOURCE_HASH.fullmatch(source_hash) is not None
    # A basename alone is not enough to distinguish original files in different cache months.
    original_name = reference.original_name if verified_hash else None
    original = _cached_variant(
        temp, (reference.original_path,), (original_name,), max_bytes, stopping,
        expected_size=reference.original_size, expected_hash=reference.original_hash,
    )
    thumb_by_hash = f"{source_hash}.compress" if verified_hash else None
    thumbnail = _cached_variant(
        temp, (reference.thumbnail_path,), (reference.thumbnail_name, thumb_by_hash), max_bytes, stopping,
    )
    if original.status != "available" and reference.original_url and (stopping is None or not stopping.is_set()):
        try:
            data = _download_original(reference.original_url, max_bytes, stopping)
            # Message fileHash/fileSize describe the client's original, not the
            # vendor CDN copy; validate transport completeness and image
            # integrity, then persist the non-original provenance.
            original = _validate_image(data, source=CDN_SOURCE)
        except _ImageFailure as exc:
            original = exc.result
    return MobileOfficeMediaResult(original, thumbnail if thumbnail.status == "available" else None)
