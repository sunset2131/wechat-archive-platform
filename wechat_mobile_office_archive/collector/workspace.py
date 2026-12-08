"""Private, process-owned directories for decrypted snapshot files."""

from __future__ import annotations

import getpass
import os
import shutil
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path

from ..logging import get_logger

logger = get_logger(__name__)
_PREFIX = "run-"
_MARKER = ".active"


def _lock(marker) -> None:
    if os.name == "nt":
        import msvcrt

        marker.seek(0)
        msvcrt.locking(marker.fileno(), msvcrt.LK_NBLCK, 1)
    else:
        import fcntl

        fcntl.flock(marker, fcntl.LOCK_EX | fcntl.LOCK_NB)


def _is_redirected(path: Path) -> bool:
    return path.is_symlink() or bool(getattr(path.lstat(), "st_file_attributes", 0) & 0x400)


def _remove_abandoned(root: Path) -> None:
    for directory in root.glob(f"{_PREFIX}*"):
        try:
            if _is_redirected(directory) or not directory.is_dir():
                continue
            # A newly created directory may still be setting up its lock file.
            if time.time() - directory.stat().st_mtime < 60:
                continue
            marker = directory / _MARKER
            if marker.exists():
                if _is_redirected(marker):
                    continue
                with marker.open("r+b") as handle:
                    try:
                        _lock(handle)
                    except OSError:
                        continue
            shutil.rmtree(directory)
        except FileNotFoundError:
            continue
        except OSError as exc:
            logger.warning("无法清理遗留的快照目录：%s", exc)


@contextmanager
def snapshot_workspace():
    local_data = os.environ.get("LOCALAPPDATA") if os.name == "nt" else None
    if local_data:
        root = Path(local_data) / "WeChatArchive" / "snapshots"
    else:
        user_id = os.getuid() if hasattr(os, "getuid") else getpass.getuser()
        root = Path(tempfile.gettempdir()) / f"wechat-archive-snapshots-{user_id}"
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    if _is_redirected(root) or _is_redirected(root.parent):
        raise OSError("snapshot directory must be local to the running user")
    if hasattr(os, "getuid") and (root.stat().st_uid != os.getuid() or root.stat().st_mode & 0o077):
        raise OSError("snapshot directory must be accessible only to the running user")
    _remove_abandoned(root)
    with tempfile.TemporaryDirectory(prefix=_PREFIX, dir=root) as path:
        directory = Path(path)
        with (directory / _MARKER).open("x+b") as marker:
            marker.write(b"\0")
            marker.flush()
            _lock(marker)
            yield directory
