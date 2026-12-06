"""Short-lived SQLite/SQLCipher snapshots for the archive reader.

Copy snapshots are explicitly partial. WAL frames are replayed only up to the
last checksum-verified commit; if the checksum chain cannot be verified (e.g.
the SQLCipher WAL frame checksum differs), nothing beyond the last verified
commit is trusted and the caller must freeze its cursor. ``allow_unverified``
is an explicit opt-in escape hatch, never the default.
"""

from __future__ import annotations

import os
import shutil
import sqlite3
import struct
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from wechat_cli.core.crypto import PAGE_SZ, decrypt_page, full_decrypt

WAL_MAGIC = (0x377F0682, 0x377F0683)
WAL_HEADER_SZ = 32
WAL_FRAME_HEADER_SZ = 24
MAX_PAGE = 1_000_000


class SnapshotError(RuntimeError):
    pass


@dataclass(frozen=True)
class FileIdentity:
    size: int
    mtime_ns: int
    device: int
    inode: int
    ctime_ns: int

    @property
    def stable(self) -> str:
        return f"{self.device}:{self.inode}:{self.ctime_ns}"


@dataclass
class WalResult:
    applied: bool
    verified: bool
    committed_pages: int
    warnings: list[str] = field(default_factory=list)


@dataclass
class Snapshot:
    rel_key: str
    db_path: Path
    temp_dir: Path
    generation: str
    quality: str
    warnings: list[str] = field(default_factory=list)

    def cleanup(self) -> None:
        if self.temp_dir.exists():
            shutil.rmtree(self.temp_dir)
        if self.temp_dir.exists():
            raise SnapshotError(f"snapshot cleanup failed: {self.temp_dir}")


def file_identity(path: Path) -> FileIdentity:
    st = os.stat(path, follow_symlinks=False)
    return FileIdentity(
        size=st.st_size,
        mtime_ns=st.st_mtime_ns,
        device=int(getattr(st, "st_dev", 0)),
        inode=int(getattr(st, "st_ino", 0)),
        ctime_ns=int(getattr(st, "st_ctime_ns", 0)),
    )


def _read_exact(file, count: int) -> bytes:
    parts: list[bytes] = []
    remaining = count
    while remaining > 0:
        chunk = file.read(remaining)
        if not chunk:
            break
        parts.append(chunk)
        remaining -= len(chunk)
    return b"".join(parts)


def _wal_checksum(data: bytes, s1: int = 0, s2: int = 0, big: bool = False) -> tuple[int, int]:
    """SQLite WAL checksum: two 32-bit words per round, pair-updated."""
    fmt = ">I" if big else "<I"
    for i in range(0, len(data), 8):
        x1 = struct.unpack(fmt, data[i : i + 4])[0]
        x2 = struct.unpack(fmt, data[i + 4 : i + 8])[0]
        s1 = (s1 + x1 + s2) & 0xFFFFFFFF
        s2 = (s2 + x2 + s1) & 0xFFFFFFFF
    return s1, s2


def _validate_wal_header(header: bytes) -> tuple[int, bytes, bool]:
    if len(header) < WAL_HEADER_SZ:
        raise SnapshotError("incomplete WAL header")
    magic = struct.unpack(">I", header[0:4])[0]
    if magic not in WAL_MAGIC:
        raise SnapshotError(f"unsupported WAL magic: {magic:#x}")
    page_size = struct.unpack(">I", header[8:12])[0]
    if page_size not in (512, 1024, 2048, 4096, 8192, 16384, 32768, 65536):
        raise SnapshotError(f"invalid WAL page size: {page_size}")
    version = struct.unpack(">I", header[4:8])[0]
    if version != 3007000:
        raise SnapshotError(f"unsupported WAL version: {version}")
    big = bool(magic & 1)
    s1, s2 = _wal_checksum(header[:24], 0, 0, big)
    if struct.pack(">II", s1, s2) != header[24:32]:
        raise SnapshotError("WAL header checksum mismatch")
    return page_size, header[16:24], big


def _db_page_size(db_path: Path) -> int:
    conn = sqlite3.connect(db_path)
    try:
        return int(conn.execute("PRAGMA page_size").fetchone()[0])
    finally:
        conn.close()


def _db_page_count(db_path: Path) -> int:
    conn = sqlite3.connect(db_path)
    try:
        return int(conn.execute("PRAGMA page_count").fetchone()[0])
    finally:
        conn.close()


def _db_quick_check(db_path: Path) -> str:
    conn = sqlite3.connect(db_path)
    try:
        return str(conn.execute("PRAGMA quick_check").fetchone()[0])
    finally:
        conn.close()


def apply_wal(
    wal_path: Path,
    db_path: Path,
    enc_key: bytes | None,
    *,
    encrypted: bool = True,
    allow_unverified: bool = False,
) -> WalResult:
    """Apply only the last checksum-verified committed WAL prefix."""
    warnings: list[str] = []
    if not wal_path.exists():
        return WalResult(False, True, 0)
    file_size = wal_path.stat().st_size
    if file_size == 0:
        return WalResult(False, True, 0)
    if file_size < WAL_HEADER_SZ:
        raise SnapshotError("incomplete WAL header")

    wf = open(wal_path, "rb")
    try:
        header = _read_exact(wf, WAL_HEADER_SZ)
        page_size, wal_salts, big = _validate_wal_header(header)
        if encrypted and enc_key is None:
            raise SnapshotError("encrypted WAL requires a key")
        if encrypted and page_size != PAGE_SZ:
            raise SnapshotError(f"unsupported encrypted WAL page size: {page_size}")
        if _db_page_size(db_path) != page_size:
            raise SnapshotError("WAL page size does not match database page size")

        frame_size = WAL_FRAME_HEADER_SZ + page_size
        checksum_state = _wal_checksum(header[:24], 0, 0, big)
        checksum_known = True
        last_commit_offset: int | None = None
        last_commit_pages = 0
        verified_commit_offset: int | None = None
        verified_commit_pages = 0
        offset = WAL_HEADER_SZ

        while offset + frame_size <= file_size:
            wf.seek(offset)
            fh = _read_exact(wf, WAL_FRAME_HEADER_SZ)
            page = _read_exact(wf, page_size)
            if len(fh) < WAL_FRAME_HEADER_SZ or len(page) < page_size:
                break
            pgno, db_size = struct.unpack(">II", fh[:8])
            if fh[8:16] != wal_salts:
                break
            if pgno <= 0 or pgno > MAX_PAGE:
                raise SnapshotError(f"invalid WAL page number: {pgno}")

            valid = False
            if checksum_known:
                s1, s2 = _wal_checksum(
                    fh[:8] + page, checksum_state[0], checksum_state[1], big
                )
                if struct.pack(">II", s1, s2) == fh[16:24]:
                    valid = True
                    checksum_state = (s1, s2)
                elif encrypted:
                    decrypted = decrypt_page(enc_key, page, pgno)
                    s1, s2 = _wal_checksum(
                        fh[:8] + decrypted, checksum_state[0], checksum_state[1], big
                    )
                    if struct.pack(">II", s1, s2) == fh[16:24]:
                        valid = True
                        checksum_state = (s1, s2)
                if not valid:
                    checksum_known = False
                    warnings.append(
                        "WAL frame checksum could not be verified; "
                        "only the last verified commit is trusted"
                    )

            offset += frame_size
            if db_size > 0:
                last_commit_offset = offset
                last_commit_pages = db_size
                if checksum_known:
                    verified_commit_offset = offset
                    verified_commit_pages = db_size

        if last_commit_offset is None:
            warnings.append("WAL has no committed frames")
            return WalResult(False, checksum_known, 0, warnings)

        if verified_commit_offset is None and not allow_unverified:
            warnings.append("WAL has no checksum-verified commit; cursor must freeze")
            return WalResult(False, False, 0, warnings)

        target_offset = verified_commit_offset or last_commit_offset
        target_pages = verified_commit_pages or last_commit_pages
        verified = verified_commit_offset is not None
        if not verified:
            warnings.append("applying unverified WAL commit because allow_unverified=True")

        df = open(db_path, "r+b")
        try:
            offset = WAL_HEADER_SZ
            while offset < target_offset:
                wf.seek(offset)
                fh = _read_exact(wf, WAL_FRAME_HEADER_SZ)
                page = _read_exact(wf, page_size)
                if len(fh) < WAL_FRAME_HEADER_SZ or len(page) < page_size:
                    raise SnapshotError("WAL truncated while applying")
                pgno = struct.unpack(">I", fh[:4])[0]
                if encrypted:
                    page = decrypt_page(enc_key, page, pgno)
                df.seek((pgno - 1) * page_size)
                df.write(page)
                offset += frame_size
        finally:
            df.close()

        os.truncate(db_path, target_pages * page_size)
        page_count = _db_page_count(db_path)
        if page_count != target_pages:
            raise SnapshotError(
                f"snapshot page count {page_count} != committed size {target_pages}"
            )
        quick = _db_quick_check(db_path)
        if quick != "ok":
            raise SnapshotError(f"snapshot quick_check failed: {quick}")
        return WalResult(True, verified, target_pages, warnings)
    finally:
        wf.close()


class Snapshotter:
    """Create short-lived snapshots for one collector run."""

    def __init__(
        self,
        source_root: Path | None = None,
        temp_root: Path | None = None,
        *,
        encrypted: bool = True,
        copy_retries: int = 3,
        allow_unverified_wal: bool = False,
    ) -> None:
        self.source_root = Path(source_root) if source_root else None
        self.temp_root = Path(temp_root) if temp_root else None
        self.encrypted = encrypted
        self.copy_retries = copy_retries
        self.allow_unverified_wal = allow_unverified_wal
        self._snapshots: list[Snapshot] = []

    def create(self, rel_key: str, db_path: Path, enc_key: bytes | None = None) -> Snapshot:
        source = Path(db_path)
        if not source.exists():
            raise SnapshotError(f"source database not found: {source}")
        temp_dir = Path(tempfile.mkdtemp(prefix="wechat_archive_snapshot_", dir=self.temp_root))
        copy_db = temp_dir / "snapshot.db"
        copy_wal = temp_dir / "snapshot.db-wal"
        warnings: list[str] = []

        try:
            identity = self._copy_with_retry(
                source, source.with_name(source.name + "-wal"), copy_db, copy_wal
            )
            wal_input = None
            if copy_wal.exists():
                wal_input = temp_dir / "wal.input"
                copy_wal.rename(wal_input)

            if self.encrypted:
                if enc_key is None:
                    raise SnapshotError(f"missing key for {rel_key}")
                decrypted = temp_dir / "decrypted.db"
                full_decrypt(str(copy_db), str(decrypted), enc_key)
                copy_db = decrypted
                if wal_input is not None:
                    result = apply_wal(
                        wal_input,
                        decrypted,
                        enc_key,
                        encrypted=True,
                        allow_unverified=self.allow_unverified_wal,
                    )
                    warnings.extend(result.warnings)
            else:
                if wal_input is not None:
                    result = apply_wal(
                        wal_input,
                        copy_db,
                        None,
                        encrypted=False,
                        allow_unverified=self.allow_unverified_wal,
                    )
                    warnings.extend(result.warnings)

            quick = _db_quick_check(copy_db)
            if quick != "ok":
                raise SnapshotError(f"snapshot quick_check failed: {quick}")

            snapshot = Snapshot(
                rel_key=rel_key,
                db_path=copy_db,
                temp_dir=temp_dir,
                generation=identity.stable,
                quality="partial",
                warnings=warnings + ["copy snapshot is partial; VSS not configured"],
            )
            self._snapshots.append(snapshot)
            return snapshot
        except Exception as exc:
            try:
                shutil.rmtree(temp_dir)
            except Exception as cleanup_exc:
                raise SnapshotError(
                    f"{exc}; snapshot cleanup failed: {cleanup_exc}"
                ) from exc
            raise

    def _copy_with_retry(
        self,
        source_db: Path,
        source_wal: Path,
        copy_db: Path,
        copy_wal: Path,
    ) -> FileIdentity:
        last_identity = None
        for _ in range(self.copy_retries):
            before = file_identity(source_db)
            before_wal = file_identity(source_wal) if source_wal.exists() else None
            shutil.copy2(source_db, copy_db)
            if source_wal.exists():
                shutil.copy2(source_wal, copy_wal)
            elif copy_wal.exists():
                copy_wal.unlink()
            after = file_identity(source_db)
            after_wal = file_identity(source_wal) if source_wal.exists() else None
            if before == after and before_wal == after_wal:
                return after
            last_identity = after
        raise SnapshotError(
            f"source changed during snapshot copy: "
            f"{last_identity.stable if last_identity else 'unknown'}"
        )

    def cleanup(self) -> None:
        errors: list[str] = []
        for snapshot in self._snapshots:
            try:
                snapshot.cleanup()
            except Exception as exc:
                errors.append(str(exc))
        self._snapshots.clear()
        if errors:
            raise SnapshotError("; ".join(errors))

    def __enter__(self) -> "Snapshotter":
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        try:
            self.cleanup()
        except SnapshotError as cleanup_exc:
            if exc_type is None:
                raise
            raise SnapshotError(
                f"snapshot operation failed and cleanup also failed: {cleanup_exc}"
            ) from exc
