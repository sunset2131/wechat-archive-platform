"""Safe local decoding for WeChat image attachments."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import struct
import subprocess
import tempfile
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from Crypto.Cipher import AES

V4_HEADER_FIXED = b"\x07\x08V1\x08\x07"
V4_HEADER_DYNAMIC = b"\x07\x08V2\x08\x07"
V4_FIXED_KEY = b"cfcd208495d565ef"
JPEG_END = b"\xff\xd9"
SUPPORTED_MIME = {
    b"\xff\xd8\xff": "image/jpeg",
    b"\x89PNG\r\n\x1a\n": "image/png",
    b"GIF87a": "image/gif",
    b"GIF89a": "image/gif",
    b"RIFF": "image/webp",
    b"BM": "image/bmp",
}
_image_key_lock = threading.Lock()
_image_key_cache: dict[str, tuple[list[bytes], int | None, float]] = {}
_verified_xor_cache: dict[tuple[Path, bytes], int] = {}
_xor_tables = tuple(bytes(value ^ key for value in range(256)) for key in range(256))


@dataclass(frozen=True)
class DecodeResult:
    status: str
    data: bytes | None = None
    mime_type: str | None = None
    width: int | None = None
    height: int | None = None
    error_summary: str | None = None
    recovery_hint: str | None = None
    # Provenance of the stored bytes: "local" for verified source files,
    # "cdn" for vendor CDN copies that are not the message's original.
    source: str = "local"


class MediaDecodeError(ValueError):
    pass


def image_mime(data: bytes) -> str | None:
    for header, mime in SUPPORTED_MIME.items():
        if data.startswith(header):
            if mime != "image/webp" or data[8:12] == b"WEBP":
                return mime
    return None


def image_dimensions(data: bytes, mime: str) -> tuple[int | None, int | None]:
    if mime == "image/png" and len(data) >= 24:
        return struct.unpack(">II", data[16:24])
    if mime == "image/gif" and len(data) >= 10:
        return struct.unpack("<HH", data[6:10])
    if mime == "image/bmp" and len(data) >= 26:
        return struct.unpack("<ii", data[18:26])
    if mime == "image/webp" and len(data) >= 30:
        chunk = data[12:16]
        if chunk == b"VP8X":
            width = int.from_bytes(data[24:27], "little") + 1
            height = int.from_bytes(data[27:30], "little") + 1
            return width, height
    if mime == "image/jpeg":
        return _jpeg_dimensions(data)
    return None, None


def _dimensions_exceed_limit(width: int | None, height: int | None) -> bool:
    return bool(
        width is not None
        and height is not None
        and (width > 30_000 or height > 30_000 or width * height > 50_000_000)
    )


def _jpeg_dimensions(data: bytes) -> tuple[int | None, int | None]:
    position = 2
    sof_markers = {0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF}
    while position + 4 < len(data) and data[position] == 0xFF:
        marker = data[position + 1]
        segment_size = int.from_bytes(data[position + 2 : position + 4], "big")
        if marker in sof_markers and position + 9 < len(data):
            height = int.from_bytes(data[position + 5 : position + 7], "big")
            width = int.from_bytes(data[position + 7 : position + 9], "big")
            return width, height
        if segment_size < 2:
            break
        position += segment_size + 2
    return None, None


def _image_key_config(account_config: Path | None) -> dict[str, Any]:
    values: list[str] = []
    payload: dict[str, Any] = {}
    env_key = os.environ.get("WECHAT_CLI_IMAGE_KEY", "").strip()
    if env_key:
        values.append(env_key)
    candidates = [Path.home() / ".config" / "wxcli" / "config.json", account_config]
    for config_path in candidates:
        if not config_path or not config_path.is_file():
            continue
        try:
            loaded = json.loads(config_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if isinstance(loaded, dict):
            payload.update(loaded)
    for name in ("image_key", "image_aes_key"):
        value = payload.get(name)
        if isinstance(value, str) and value.strip():
            values.append(value.strip())
    result: list[bytes] = []
    seen: set[bytes] = set()
    for value in values:
        candidates = [value.encode("utf-8")[:AES.block_size]]
        try:
            decoded = bytes.fromhex(value)
        except ValueError:
            decoded = b""
        if len(decoded) >= AES.block_size:
            candidates.append(decoded[: AES.block_size])
        for candidate in candidates:
            if len(candidate) == AES.block_size and candidate not in seen:
                seen.add(candidate)
                result.append(candidate)
    return {"keys": result, "xor_key": payload.get("image_xor_key")}


def _refresh_image_key(wechat_root: Path) -> tuple[list[bytes], int | None]:
    cache_key = str(wechat_root.resolve())
    now = time.monotonic()
    with _image_key_lock:
        cached = _image_key_cache.get(cache_key)
        if cached and now - cached[2] < (3600 if cached[0] else 60):
            return cached[0], cached[1]
    executable = os.environ.get("WX_KEY_BIN") or shutil.which("wxkey")
    if not executable:
        return [], None
    try:
        completed = subprocess.run(
            [executable, "image-key", "--quiet", "--root", str(wechat_root)],
            capture_output=True,
            text=True,
            timeout=45,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return [], None
    if completed.returncode != 0:
        with _image_key_lock:
            _image_key_cache[cache_key] = ([], None, now)
        return [], None
    start = completed.stdout.find("{")
    if start < 0:
        with _image_key_lock:
            _image_key_cache[cache_key] = ([], None, now)
        return [], None
    try:
        result = json.loads(completed.stdout[start:])
    except json.JSONDecodeError:
        with _image_key_lock:
            _image_key_cache[cache_key] = ([], None, now)
        return [], None
    image_key = result.get("image_key") or {}
    value = image_key.get("key")
    if not isinstance(value, str):
        with _image_key_lock:
            _image_key_cache[cache_key] = ([], None, now)
        return [], None
    xor_key = image_key.get("xor_key")
    xor_key = xor_key if isinstance(xor_key, int) and 0 <= xor_key <= 255 else None
    keys = _configured_image_key_from_value(value)
    with _image_key_lock:
        _image_key_cache[cache_key] = (keys, xor_key, now)
    return keys, xor_key


def _configured_image_key_from_value(value: str) -> list[bytes]:
    keys = []
    raw = value.encode("utf-8")
    if len(raw) >= AES.block_size:
        keys.append(raw[: AES.block_size])
    try:
        decoded = bytes.fromhex(value)
    except ValueError:
        decoded = b""
    if len(decoded) >= AES.block_size:
        keys.append(decoded[: AES.block_size])
    return list(dict.fromkeys(keys))


def _xor_key(data: bytes, thumbnail: bytes | None) -> int:
    for candidate in (thumbnail, data):
        if candidate is None or len(candidate) < 17 or candidate[:6] not in (V4_HEADER_FIXED, V4_HEADER_DYNAMIC):
            continue
        xor_size = int.from_bytes(candidate[10:14], "little")
        tail = candidate[15:]
        if xor_size < 2 or len(tail) < xor_size:
            continue
        encrypted = tail[len(tail) - xor_size :]
        key0 = encrypted[-2] ^ JPEG_END[0]
        key1 = encrypted[-1] ^ JPEG_END[1]
        if key0 == key1:
            return key0
    return 0x37


def _decrypt_aes_ecb(data: bytes, key: bytes) -> bytes:
    if not data:
        return b""
    if len(data) % AES.block_size:
        raise MediaDecodeError("图片 AES 数据长度无效")
    decrypted = AES.new(key, AES.MODE_ECB).decrypt(data)
    pad = decrypted[-1]
    if pad == 0 or pad > AES.block_size or decrypted[-pad:] != bytes([pad]) * pad:
        raise MediaDecodeError("图片 AES 填充无效")
    return decrypted[:-pad]


def _decode_v4(
    data: bytes,
    keys: list[bytes],
    thumbnail: bytes | None,
    configured_xor_key: int | None,
    *,
    expected_md5: str | None = None,
    wechat_root: Path | None = None,
) -> bytes:
    if len(data) < 15:
        raise MediaDecodeError("微信 4.x 图片头不完整")
    aes_size = int.from_bytes(data[6:10], "little")
    xor_size = int.from_bytes(data[10:14], "little")
    body = data[15:]
    aligned_size = aes_size + AES.block_size - aes_size % AES.block_size if aes_size else 0
    if aligned_size > len(body) or xor_size > len(body) - aligned_size:
        raise MediaDecodeError("微信 4.x 图片分段长度无效")
    encrypted = body[:aligned_size]
    remaining = body[aligned_size:]
    raw_length = len(remaining) - xor_size
    xor_tail = remaining[raw_length:]
    xor_key = configured_xor_key if configured_xor_key is not None else _xor_key(data, thumbnail)
    candidates = [V4_FIXED_KEY] if data[:6] == V4_HEADER_FIXED else keys
    if not candidates:
        raise LookupError("needs_image_key")
    error = "图片 AES 填充无效"
    for key in candidates:
        try:
            aes_data = _decrypt_aes_ecb(encrypted, key)
        except MediaDecodeError as exc:
            error = str(exc)
            continue
        if len(aes_data) != aes_size:
            continue
        prefix = aes_data + remaining[:raw_length]
        scope = (wechat_root, key) if wechat_root is not None else None
        cached = _verified_xor_cache.get(scope) if scope is not None else None
        if expected_md5 is None:
            preferred = cached if configured_xor_key is None and cached is not None else xor_key
            return prefix + xor_tail.translate(_xor_tables[preferred])
        error = "图片内容与消息 MD5 不一致"
        if len(prefix) >= 12 and image_mime(prefix) is None and not prefix.startswith(b"wxgf"):
            continue
        guesses = dict.fromkeys(guess for guess in (cached, xor_key, *range(256)) if guess is not None)
        prefix_hash = hashlib.md5(prefix)
        for guess in guesses if xor_tail else (xor_key,):
            tail = xor_tail.translate(_xor_tables[guess])
            digest = prefix_hash.copy()
            digest.update(tail)
            if digest.hexdigest() == expected_md5:
                if scope is not None and xor_tail:
                    _verified_xor_cache[scope] = guess
                return prefix + tail
    raise MediaDecodeError(error)


def _wxgf_hevc(data: bytes) -> bytes:
    if len(data) < 15 or data[:4] != b"wxgf":
        raise MediaDecodeError("WXGF 图片头无效")
    header_end = data[4]
    position = header_end
    partitions: list[bytes] = []
    start_code = b"\x00\x00\x00\x01"
    while position < len(data):
        marker = data.find(start_code, position)
        if marker < 4:
            break
        size = int.from_bytes(data[marker - 4 : marker], "big")
        if size <= 0 or marker + size > len(data):
            position = marker + 1
            continue
        partitions.append(data[marker : marker + size])
        position = marker + size
    if not partitions:
        raise MediaDecodeError("WXGF 图片缺少 HEVC 数据")
    return b"".join(partitions)


def _convert_wxgf(data: bytes, max_bytes: int) -> bytes:
    hevc = _wxgf_hevc(data)
    executable = shutil.which("ffmpeg")
    if not executable:
        raise FileNotFoundError("needs_ffmpeg")
    try:
        completed = subprocess.run(
            [executable, "-hide_banner", "-loglevel", "error", "-f", "hevc", "-i", "pipe:0", "-frames:v", "1", "-q:v", "3", "-fs", str(max_bytes), "-f", "image2", "-c:v", "mjpeg", "pipe:1"],
            input=hevc,
            capture_output=True,
            timeout=20,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise TimeoutError("WXGF 图片转换超时") from exc
    if (
        completed.returncode != 0
        or len(completed.stdout) > max_bytes
        or image_mime(completed.stdout) != "image/jpeg"
    ):
        raise MediaDecodeError("WXGF 图片转换失败")
    return completed.stdout


def decode_image(
    source: Path,
    *,
    max_bytes: int,
    account_config: Path | None = None,
    wechat_root: Path | None = None,
    thumbnail: Path | None = None,
    expected_md5: str | None = None,
) -> DecodeResult:
    try:
        stat = source.stat(follow_symlinks=False)
        if not source.is_file() or source.is_symlink():
            return DecodeResult("decode_failed", error_summary="图片文件不可安全读取")
        if stat.st_size > max_bytes:
            return DecodeResult("too_large", error_summary="图片超过配置的大小上限")
        data = source.read_bytes()
        if len(data) > max_bytes:
            return DecodeResult("too_large", error_summary="图片超过配置的大小上限")
        candidate_thumbnail = None
        if thumbnail and thumbnail.exists() and thumbnail.stat().st_size <= max_bytes:
            candidate_thumbnail = thumbnail.read_bytes()
        mime = image_mime(data)
        if mime:
            if expected_md5 is not None and hashlib.md5(data).hexdigest() != expected_md5:
                raise MediaDecodeError("图片内容与消息 MD5 不一致")
            width, height = image_dimensions(data, mime)
            if _dimensions_exceed_limit(width, height):
                return DecodeResult("too_large", error_summary="图片像素尺寸超过安全解码上限")
            return DecodeResult("available", data, mime, width, height)
        if data[:6] in (V4_HEADER_FIXED, V4_HEADER_DYNAMIC):
            key_config = _image_key_config(account_config)
            keys = key_config["keys"]
            configured_xor_key = key_config["xor_key"]
            if not isinstance(configured_xor_key, int) or not 0 <= configured_xor_key <= 255:
                configured_xor_key = None
            if data[:6] == V4_HEADER_DYNAMIC and not keys and wechat_root:
                keys, refreshed_xor_key = _refresh_image_key(wechat_root)
                if configured_xor_key is None:
                    configured_xor_key = refreshed_xor_key
            try:
                decoded = _decode_v4(
                    data, keys, candidate_thumbnail, configured_xor_key,
                    expected_md5=expected_md5, wechat_root=wechat_root,
                )
            except LookupError:
                return DecodeResult(
                    "needs_image_key",
                    error_summary="微信 4.x 图片缺少可用密钥",
                    recovery_hint="配置本机图片密钥或 wxkey 后重试",
                )
            if decoded[:4] == b"wxgf":
                try:
                    decoded = _convert_wxgf(decoded, max_bytes)
                except FileNotFoundError:
                    return DecodeResult(
                        "needs_ffmpeg",
                        error_summary="已解密图片，需要 ffmpeg 才能显示原图",
                        recovery_hint="安装 ffmpeg 后重新运行媒体处理",
                    )
            mime = image_mime(decoded)
            if not mime:
                return DecodeResult("unsupported_format", error_summary="解密后的图片格式不受支持")
            width, height = image_dimensions(decoded, mime)
            if _dimensions_exceed_limit(width, height):
                return DecodeResult("too_large", error_summary="图片像素尺寸超过安全解码上限")
            return DecodeResult("available", decoded, mime, width, height)
        decoded = _decode_xor(data)
        if decoded is None:
            return DecodeResult("unsupported_format", error_summary="无法识别微信图片格式")
        if expected_md5 is not None and hashlib.md5(decoded).hexdigest() != expected_md5:
            raise MediaDecodeError("图片内容与消息 MD5 不一致")
        mime = image_mime(decoded)
        width, height = image_dimensions(decoded, mime or "")
        if _dimensions_exceed_limit(width, height):
            return DecodeResult("too_large", error_summary="图片像素尺寸超过安全解码上限")
        return DecodeResult("available", decoded, mime, width, height)
    except FileNotFoundError:
        return DecodeResult(
            "not_downloaded",
            error_summary="归档器尚未在标准附件目录找到图片文件",
            recovery_hint="后台 Worker 会继续检查账号临时图片目录",
        )
    except OSError:
        return DecodeResult("decode_failed", error_summary="无法安全读取本机图片文件")
    except (MediaDecodeError, TimeoutError) as exc:
        return DecodeResult("decode_failed", error_summary=str(exc)[:300])


def _decode_xor(data: bytes) -> bytes | None:
    if len(data) < 4:
        return None
    for header, _mime in SUPPORTED_MIME.items():
        if header == b"RIFF":
            continue
        key = data[0] ^ header[0]
        if all((data[i] ^ key) == header[i] for i in range(min(len(header), len(data)))):
            return bytes(value ^ key for value in data)
    return None


def store_asset(data: bytes, media_root: Path, *, max_bytes: int) -> tuple[str, str, int, int | None, int | None]:
    if not data or len(data) > max_bytes:
        raise ValueError("media output is empty or exceeds configured size limit")
    mime = image_mime(data)
    if mime is None:
        raise ValueError("media output format is unsupported")
    digest = hashlib.sha256(data).hexdigest()
    relative = Path(digest[:2]) / f"{digest}.{mime.rsplit('/', 1)[-1]}"
    root = media_root.resolve()
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    parent = root / relative.parent
    parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    if parent.resolve().parent != root and root not in parent.resolve().parents:
        raise OSError("media cache path escaped the configured root")
    target = root / relative
    if target.exists():
        if (
            target.is_symlink()
            or target.stat().st_size != len(data)
            or hashlib.sha256(target.read_bytes()).hexdigest() != digest
        ):
            raise OSError("existing media cache entry failed validation")
    else:
        fd, temporary = tempfile.mkstemp(prefix=".media-", dir=parent)
        try:
            with os.fdopen(fd, "wb") as output:
                output.write(data)
                output.flush()
                os.fsync(output.fileno())
            os.replace(temporary, target)
        finally:
            try:
                os.unlink(temporary)
            except FileNotFoundError:
                pass
    width, height = image_dimensions(data, mime)
    return relative.as_posix(), mime, len(data), width, height
