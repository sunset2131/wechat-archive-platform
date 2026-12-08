from __future__ import annotations

import hashlib
import struct
from pathlib import Path

import pytest

from wechat_mobile_office_archive.archive.temp_media import TempImageCacheEntry, index_temp_images
from wechat_mobile_office_archive.collector.media import DecodeResult


def _png(name: str, payload: bytes) -> bytes:
    return (
        b"\x89PNG\r\n\x1a\n"
        + b"\x00\x00\x00\x0dIHDR"
        + struct.pack(">II", 1, 1)
        + name.encode("ascii")
        + payload
    )


def test_temp_index_finds_nested_images_without_relying_on_extension(tmp_path: Path):
    root = tmp_path / "temp"
    expected = _png("image", b"unique-payload")
    image_path = root / "RWTemp" / "nested" / "random-cache-name"
    image_path.parent.mkdir(parents=True)
    image_path.write_bytes(expected)
    (root / "InputTemp" / "not-an-image.png").parent.mkdir(parents=True)
    (root / "InputTemp" / "not-an-image.png").write_bytes(b"text, not a picture")

    result = index_temp_images(
        root,
        account_config=None,
        wechat_root=tmp_path,
        max_file_bytes=1024,
        max_files=20,
        max_read_bytes=4096,
    )

    digest = hashlib.md5(expected).hexdigest()
    assert result.complete is True
    assert result.by_md5[digest][0].path == image_path
    assert all(candidate.path.name != "not-an-image.png" for entries in result.by_md5.values() for candidate in entries)


def test_temp_index_resumes_after_file_budget(tmp_path: Path):
    root = tmp_path / "temp"
    expected = []
    for number in range(4):
        data = _png(f"{number}", f"payload-{number}".encode())
        expected.append(hashlib.md5(data).hexdigest())
        path = root / "InputTemp" / f"image-{number}.png"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)

    first = index_temp_images(
        root,
        account_config=None,
        wechat_root=tmp_path,
        max_file_bytes=1024,
        max_files=2,
        max_read_bytes=4096,
    )
    second = index_temp_images(
        root,
        account_config=None,
        wechat_root=tmp_path,
        max_file_bytes=1024,
        max_files=2,
        max_read_bytes=4096,
        cursor=first.cursor,
    )

    discovered = set(first.by_md5) | set(second.by_md5)
    assert first.complete is False
    assert second.complete is True
    assert discovered == set(expected)
    assert second.last_path is not None

    wrapped = index_temp_images(
        root,
        account_config=None,
        wechat_root=tmp_path,
        max_file_bytes=1024,
        max_files=2,
        max_read_bytes=4096,
        cursor=second.last_path,
    )
    assert wrapped.complete is False
    assert set(wrapped.by_md5) == set(expected[:2])


def test_temp_index_skips_oversized_files_and_limits_bytes_read(tmp_path: Path):
    root = tmp_path / "temp"
    oversized = root / "RWTemp" / "large.png"
    oversized.parent.mkdir(parents=True)
    oversized.write_bytes(_png("large", b"x" * 128))

    result = index_temp_images(
        root,
        account_config=None,
        wechat_root=tmp_path,
        max_file_bytes=32,
        max_files=10,
        max_read_bytes=64,
    )

    assert result.by_md5 == {}
    assert result.complete is True
    assert result.bytes_read <= 64


def test_temp_index_reuses_hash_for_unchanged_files(tmp_path: Path):
    root = tmp_path / "temp"
    image = _png("stable", b"payload")
    path = root / "InputTemp" / "image.png"
    path.parent.mkdir(parents=True)
    path.write_bytes(image)
    cache: dict[str, TempImageCacheEntry] = {}
    kwargs = {
        "account_config": None,
        "wechat_root": tmp_path,
        "max_file_bytes": 1024,
        "max_files": 20,
        "max_read_bytes": 4096,
        "cache": cache,
    }

    first = index_temp_images(root, **kwargs)
    second = index_temp_images(root, **kwargs)

    assert first.bytes_read > 0
    assert second.bytes_read == 0
    assert first.by_md5.keys() == second.by_md5.keys()


def test_temp_index_rejects_file_changed_during_decode(tmp_path: Path, monkeypatch):
    root = tmp_path / "temp"
    image = _png("before", b"payload")
    path = root / "RWTemp" / "image.dat"
    path.parent.mkdir(parents=True)
    path.write_bytes(image)

    def change_file_during_decode(candidate_path, **_kwargs):
        candidate_path.write_bytes(_png("after", b"different-payload"))
        return DecodeResult(
            status="available",
            data=image,
            mime_type="image/png",
            width=1,
            height=1,
        )

    monkeypatch.setattr(
        "wechat_mobile_office_archive.archive.temp_media._decode_candidate",
        change_file_during_decode,
    )
    result = index_temp_images(
        root,
        account_config=None,
        wechat_root=tmp_path,
        max_file_bytes=1024,
        max_files=20,
        max_read_bytes=4096,
    )

    assert result.by_md5 == {}


def test_temp_index_skips_symlinked_temp_entries(tmp_path: Path):
    root = tmp_path / "temp"
    outside = tmp_path / "outside"
    outside.mkdir()
    image = _png("outside", b"payload")
    external_image = outside / "image.png"
    external_image.write_bytes(image)
    root.mkdir()
    linked_file = root / "linked-image.png"
    try:
        linked_file.symlink_to(external_image)
    except (OSError, NotImplementedError) as exc:
        pytest.skip(f"symlink creation is unavailable: {exc}")

    result = index_temp_images(
        root,
        account_config=None,
        wechat_root=tmp_path,
        max_file_bytes=1024,
        max_files=20,
        max_read_bytes=4096,
    )

    assert result.by_md5 == {}
