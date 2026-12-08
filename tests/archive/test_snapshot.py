from __future__ import annotations

import shutil
import sqlite3
import struct
from contextlib import closing
from pathlib import Path

import pytest

from wechat_mobile_office_archive.collector.snapshot import (
    SnapshotError,
    Snapshotter,
    apply_wal,
)


def _make_synthetic_wal_db(tmp_path: Path) -> Path:
    """Build a plain DB plus a deterministic two-frame WAL."""
    from wechat_mobile_office_archive.collector.snapshot import _wal_checksum

    db = tmp_path / "data.db"
    conn = sqlite3.connect(db)
    conn.execute("PRAGMA page_size=4096")
    conn.execute("CREATE TABLE t(x TEXT)")
    conn.execute("INSERT INTO t VALUES ('hello')")
    conn.execute("INSERT INTO t VALUES (?)", ("x" * 5000,))
    conn.commit()
    conn.close()

    raw = db.read_bytes()
    page_count = len(raw) // 4096
    if page_count < 2:
        raise AssertionError("synthetic database needs at least two pages")
    page1 = raw[:4096]
    page2 = raw[4096:8192]

    salt1, salt2 = 0x11223344, 0x55667788
    header = struct.pack(">IIIIII", 0x377F0682, 3007000, 4096, 0, salt1, salt2)
    s1, s2 = _wal_checksum(header, 0, 0, False)
    header += struct.pack(">II", s1, s2)
    state = (s1, s2)

    frames = []
    for pgno, page, db_size in ((1, page1, 0), (2, page2, page_count)):
        frame_header = struct.pack(">IIIIII", pgno, db_size, salt1, salt2, 0, 0)
        f1, f2 = _wal_checksum(frame_header[:8] + page, state[0], state[1], False)
        frame_header = struct.pack(
            ">IIIIII", pgno, db_size, salt1, salt2, f1, f2
        )
        frames.append(frame_header + page)
        state = (f1, f2)

    (tmp_path / "data.db-wal").write_bytes(header + b"".join(frames))
    return db


def test_plain_snapshot_applies_committed_wal(tmp_path):
    db = _make_synthetic_wal_db(tmp_path)
    with Snapshotter(encrypted=False) as snapshotter:
        snapshot = snapshotter.create("message/message_0.db", db)
        temp_dir = snapshot.temp_dir
        with closing(sqlite3.connect(snapshot.db_path)) as check:
            assert check.execute("SELECT COUNT(*) FROM t").fetchone()[0] == 2
            assert check.execute("SELECT x FROM t ORDER BY rowid LIMIT 1").fetchone()[0] == "hello"
        assert snapshot.quality == "partial"
        assert snapshot.generation
    assert not temp_dir.exists()


def test_incomplete_wal_tail_is_ignored(tmp_path):
    db = _make_synthetic_wal_db(tmp_path)
    wal = db.with_name(db.name + "-wal")
    wal.write_bytes(wal.read_bytes() + b"\x00" * 7)
    with Snapshotter(encrypted=False) as snapshotter:
        snapshot = snapshotter.create("message/message_0.db", db)
        with closing(sqlite3.connect(snapshot.db_path)) as check:
            assert check.execute("SELECT COUNT(*) FROM t").fetchone()[0] == 2


def test_corrupt_wal_header_is_rejected(tmp_path):
    db = _make_synthetic_wal_db(tmp_path)
    wal = db.with_name(db.name + "-wal")
    data = bytearray(wal.read_bytes())
    data[24] ^= 0xFF
    wal.write_bytes(data)
    with pytest.raises(SnapshotError):
        apply_wal(wal, db, None, encrypted=False)


def test_unverified_wal_is_not_replayed_by_default(tmp_path):
    db = _make_synthetic_wal_db(tmp_path)
    wal = db.with_name(db.name + "-wal")
    data = bytearray(wal.read_bytes())
    data[32 + 16] ^= 0xFF
    wal.write_bytes(data)

    copy1 = tmp_path / "copy1.db"
    copy2 = tmp_path / "copy2.db"
    shutil.copy2(db, copy1)
    shutil.copy2(db, copy2)

    result = apply_wal(wal, copy1, None, encrypted=False)
    assert result.applied is False
    assert result.verified is False
    assert result.coverage_uncertain is True

    result2 = apply_wal(wal, copy2, None, encrypted=False, allow_unverified=True)
    assert result2.applied is True
    assert result2.verified is False
    assert result2.coverage_uncertain is True


def test_corrupt_wal_frame_after_verified_commit_still_has_uncertain_coverage(tmp_path):
    db = _make_synthetic_wal_db(tmp_path)
    wal = db.with_name(db.name + "-wal")
    data = wal.read_bytes()
    extra_frame = bytearray(data[32 + 24 + 4096:])
    extra_frame[16] ^= 1
    wal.write_bytes(data + extra_frame)

    with Snapshotter(encrypted=False, temp_root=tmp_path) as snapshotter:
        snapshot = snapshotter.create("message/message_0.db", db)
        assert snapshot.coverage_uncertain is True


def test_reuses_unchanged_snapshot_and_removes_replaced_copy(tmp_path):
    db = _make_synthetic_wal_db(tmp_path)
    source_wal = db.with_name(db.name + "-wal")
    with Snapshotter(encrypted=False, temp_root=tmp_path, reuse_unchanged=True) as snapshotter:
        with snapshotter.run_scope():
            first = snapshotter.create("message/message_0.db", db)
        with snapshotter.run_scope():
            same = snapshotter.create("message/message_0.db", db)
            assert same.db_path == first.db_path
        source_wal.unlink()
        with snapshotter.run_scope():
            second = snapshotter.create("message/message_0.db", db)
            assert second.db_path != first.db_path
            assert not first.temp_dir.exists()
    assert not second.temp_dir.exists()


def test_workspace_keeps_owned_directories_and_cleans_abandoned_ones(tmp_path, monkeypatch):
    import os
    import time

    from wechat_mobile_office_archive.collector.workspace import snapshot_workspace

    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setattr("tempfile.gettempdir", lambda: str(tmp_path))
    past = time.time() - 120
    with snapshot_workspace() as first:
        orphan = first.parent / "run-orphan"
        orphan.mkdir()
        (orphan / ".active").write_bytes(b"\0")
        os.utime(orphan, (past, past))
        os.utime(first, (past, past))
        with snapshot_workspace():
            assert first.is_dir()
            assert not orphan.exists()
    assert not first.exists()


def test_short_wal_is_rejected(tmp_path):
    wal = tmp_path / "short-wal"
    wal.write_bytes(b"bad")
    db = tmp_path / "db"
    db.write_bytes(b"")
    with pytest.raises(SnapshotError):
        apply_wal(wal, db, None, encrypted=False)


def test_exit_reports_cleanup_failure(tmp_path, monkeypatch):
    from wechat_mobile_office_archive.collector import snapshot as snapshot_module

    temp_dir = tmp_path / "temp"
    temp_dir.mkdir()
    fake = snapshot_module.Snapshot(
        rel_key="message/message_0.db",
        db_path=tmp_path / "db",
        temp_dir=temp_dir,
        generation="gen",
        quality="partial",
    )
    monkeypatch.setattr(
        snapshot_module.Snapshot,
        "cleanup",
        lambda self: (_ for _ in ()).throw(snapshot_module.SnapshotError("cleanup failed")),
    )
    with pytest.raises(snapshot_module.SnapshotError, match="清理"):
        with snapshot_module.Snapshotter(encrypted=False) as snapshotter:
            snapshotter._snapshots.append(fake)
            raise RuntimeError("read failed")


def test_source_change_during_copy_is_rejected(tmp_path, monkeypatch):
    db = tmp_path / "plain.db"
    conn = sqlite3.connect(db)
    conn.execute("CREATE TABLE t(x TEXT)")
    conn.execute("INSERT INTO t VALUES ('hello')")
    conn.commit()
    conn.close()

    import wechat_mobile_office_archive.collector.snapshot as snapshot_module

    original_copy = snapshot_module.shutil.copy2
    calls = {"count": 0}

    def flaky_copy(src, dst, *args, **kwargs):
        result = original_copy(src, dst, *args, **kwargs)
        calls["count"] += 1
        if str(src) == str(db):
            with open(db, "ab") as handle:
                handle.write(b"\x00")
        return result

    monkeypatch.setattr(snapshot_module.shutil, "copy2", flaky_copy)
    with pytest.raises(SnapshotError):
        with Snapshotter(encrypted=False, copy_retries=2) as snapshotter:
            snapshotter.create("message/message_0.db", db)
