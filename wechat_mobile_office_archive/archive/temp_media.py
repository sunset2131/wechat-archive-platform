"""Bounded, content-based discovery of images in a WeChat account temp tree."""

from __future__ import annotations

import hashlib
import os
from dataclasses import dataclass
from pathlib import Path

from ..collector.media import DecodeResult, decode_image, image_mime


@dataclass(frozen=True)
class TempImageCandidate:
    path: Path
    content_md5: str
    signature: tuple[int, int, int, int, int]


@dataclass(frozen=True)
class TempImageCacheEntry:
    signature: tuple[int, int, int, int, int]
    candidate: TempImageCandidate | None


@dataclass(frozen=True)
class TempImageIndexResult:
    by_md5: dict[str, list[TempImageCandidate]]
    cursor: str | None
    last_path: str | None
    complete: bool
    files_examined: int
    bytes_read: int


def _is_redirected(path: Path) -> bool:
    try:
        stat = path.lstat()
    except OSError:
        return True
    return path.is_symlink() or bool(getattr(stat, "st_file_attributes", 0) & 0x400)


def _file_signature(path: Path) -> tuple[int, int, int, int, int] | None:
    try:
        stat = path.stat(follow_symlinks=False)
    except OSError:
        return None
    if not path.is_file() or path.is_symlink() or getattr(stat, "st_file_attributes", 0) & 0x400:
        return None
    return (
        stat.st_dev,
        stat.st_ino,
        stat.st_size,
        stat.st_mtime_ns,
        stat.st_ctime_ns,
    )


def _safe_temp_files(root: Path) -> list[Path]:
    if _is_redirected(root) or not root.is_dir():
        return []
    files: list[Path] = []
    for current, directories, names in os.walk(root, topdown=True, followlinks=False):
        directory = Path(current)
        directories[:] = sorted(
            name
            for name in directories
            if not _is_redirected(directory / name)
        )
        for name in sorted(names):
            path = directory / name
            if _file_signature(path) is not None:
                files.append(path)
    files.sort(key=lambda path: path.relative_to(root).as_posix().casefold())
    return files


def _is_image_candidate(path: Path, prefix: bytes) -> bool:
    return image_mime(prefix) is not None or path.suffix.lower() == ".dat"


def _stable_signature(
    path: Path, root: Path, before: tuple[int, int, int, int, int]
) -> bool:
    try:
        path.resolve(strict=True).relative_to(root)
    except (OSError, ValueError):
        return False
    if _is_redirected(path):
        return False
    return _file_signature(path) == before


def is_stable_candidate(candidate: TempImageCandidate, root: Path) -> bool:
    try:
        safe_root = root.resolve(strict=True)
    except OSError:
        return False
    return _stable_signature(candidate.path, safe_root, candidate.signature)


def _decode_candidate(
    path: Path,
    *,
    max_file_bytes: int,
    account_config: Path | None,
    wechat_root: Path,
) -> DecodeResult:
    return decode_image(
        path,
        max_bytes=max_file_bytes,
        account_config=account_config,
        wechat_root=wechat_root,
    )


def index_temp_images(
    root: Path,
    *,
    account_config: Path | None,
    wechat_root: Path,
    max_file_bytes: int,
    max_files: int,
    max_read_bytes: int,
    cursor: str | None = None,
    cache: dict[str, TempImageCacheEntry] | None = None,
) -> TempImageIndexResult:
    """Index a bounded slice of stable temp files by decoded image MD5."""
    if _is_redirected(root):
        return TempImageIndexResult({}, None, None, True, 0, 0)
    try:
        safe_root = root.resolve(strict=True)
        safe_wechat_root = wechat_root.resolve(strict=True)
        safe_root.relative_to(safe_wechat_root)
    except OSError:
        return TempImageIndexResult({}, None, None, True, 0, 0)
    except ValueError:
        return TempImageIndexResult({}, None, None, True, 0, 0)

    files = _safe_temp_files(safe_root)
    seen_paths = {path.relative_to(safe_root).as_posix().casefold() for path in files}
    if cursor is not None:
        remaining_files = [
            path
            for path in files
            if path.relative_to(safe_root).as_posix().casefold() > cursor.casefold()
        ]
        # A completed pass keeps its final path as the next cursor. Wrap at the
        # end so files beyond the first budgeted slice are revisited fairly.
        files = remaining_files or files

    cache = cache if cache is not None else {}
    bytes_read = 0
    files_examined = 0
    last_path: str | None = None
    complete = True

    for path in files:
        if files_examined >= max_files:
            complete = False
            break
        before = _file_signature(path)
        if before is None:
            continue
        if _is_redirected(path):
            continue
        relative = path.relative_to(safe_root).as_posix()
        key = relative.casefold()
        cached = cache.get(key)
        if cached is not None and cached.signature == before:
            files_examined += 1
            last_path = relative
            continue
        if before[2] <= 0 or before[2] > max_file_bytes:
            cache.pop(key, None)
            files_examined += 1
            last_path = relative
            continue
        if bytes_read + min(16, before[2]) > max_read_bytes:
            complete = False
            break
        try:
            with path.open("rb") as source:
                prefix = source.read(16)
        except OSError:
            cache.pop(key, None)
            files_examined += 1
            last_path = relative
            continue
        bytes_read += min(16, before[2])
        if not _is_image_candidate(path, prefix):
            cache.pop(key, None)
            files_examined += 1
            last_path = relative
            continue
        if not _stable_signature(path, safe_root, before):
            cache.pop(key, None)
            files_examined += 1
            last_path = relative
            continue
        if bytes_read + before[2] > max_read_bytes:
            complete = False
            break

        result = _decode_candidate(
            path,
            max_file_bytes=max_file_bytes,
            account_config=account_config,
            wechat_root=wechat_root,
        )
        bytes_read += before[2]
        files_examined += 1
        last_path = relative
        if result.status != "available" or not result.data:
            cache[key] = TempImageCacheEntry(before, None)
            continue
        if not _stable_signature(path, safe_root, before):
            cache.pop(key, None)
            continue
        digest = hashlib.md5(result.data).hexdigest()
        candidate = TempImageCandidate(path, digest, before)
        cache[key] = TempImageCacheEntry(before, candidate)

    if complete:
        for key in set(cache) - seen_paths:
            del cache[key]
    by_md5: dict[str, list[TempImageCandidate]] = {}
    for entry in cache.values():
        if entry.candidate is not None:
            by_md5.setdefault(entry.candidate.content_md5, []).append(entry.candidate)
    next_cursor = last_path if not complete else None
    return TempImageIndexResult(
        by_md5=by_md5,
        cursor=next_cursor,
        last_path=last_path,
        complete=complete,
        files_examined=files_examined,
        bytes_read=bytes_read,
    )
