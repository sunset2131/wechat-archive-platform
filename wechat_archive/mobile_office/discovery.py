"""Locate the Mobile Office data directory, SQLCipher library, and init state."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

MESSAGE_DB = Path("sqlite") / "DataBases_msg.db"
DLL_NAME = "e_sqlcipher_x64.dll"
STATE_FILE_NAME = "mobile-office.json"


def state_dir() -> Path:
    configured = os.environ.get("WECHAT_CLI_HOME") or os.environ.get("MOBILE_OFFICE_STATE_DIR")
    if configured:
        return Path(os.path.expandvars(os.path.expanduser(configured))).resolve()
    return Path.home() / ".wechat-cli"


def state_file() -> Path:
    return state_dir() / STATE_FILE_NAME


def read_state() -> dict[str, str]:
    try:
        data = json.loads(state_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    return {str(key): str(value) for key, value in data.items() if isinstance(value, str) and value}


def write_state(data_dir: Path | str | None, dll_path: Path | str | None) -> Path:
    payload = {}
    if data_dir:
        payload["data_dir"] = str(data_dir)
    if dll_path:
        payload["sqlcipher_dll"] = str(dll_path)
    target = state_file()
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return target


def has_accounts(path: Path) -> bool:
    """A data root holds one subdirectory per account, each with a message DB."""

    try:
        if not path.is_dir():
            return False
        return any((child / MESSAGE_DB).is_file() for child in path.iterdir() if child.is_dir())
    except OSError:
        return False


def _drive_roots() -> list[Path]:
    if os.name != "nt":
        return []
    roots = []
    for letter in "ABCDEFGHIJKLMNOPQRSTUVWXYZ":
        candidate = Path(f"{letter}:\\")
        try:
            if candidate.exists():
                roots.append(candidate)
        except OSError:
            continue
    return roots


def data_dir_candidates() -> list[Path]:
    """Bounded candidate list; no recursive drive scans."""

    candidates: list[Path] = []

    def add(path: Path | None) -> None:
        if path is None:
            return
        resolved = Path(os.path.expandvars(os.path.expanduser(str(path))))
        if resolved not in candidates:
            candidates.append(resolved)

    home = Path.home()
    add(home / "Documents" / "yidongbangong")
    for variable in ("LOCALAPPDATA", "APPDATA", "ProgramData"):
        value = os.environ.get(variable)
        if value:
            add(Path(value) / "yidongbangong")
            add(Path(value) / "China Mobile" / "yidongbangong")

    for root in _drive_roots():
        add(root / "yidongbangong")
        add(root / "Documents" / "yidongbangong")
        for pattern in ("*/yidongbangong", "*/Documents/yidongbangong"):
            try:
                for match in sorted(root.glob(pattern)):
                    add(match)
            except OSError:
                continue
    return candidates


def discover_data_dir() -> Path | None:
    for candidate in data_dir_candidates():
        if has_accounts(candidate):
            return candidate.resolve()
    return None


def bundled_dll_candidates() -> list[Path]:
    candidates = [Path(__file__).resolve().parent / "bin" / DLL_NAME]
    if getattr(sys, "frozen", False):
        executable_dir = Path(sys.executable).resolve().parent
        candidates.append(executable_dir / DLL_NAME)
        candidates.append(executable_dir / "bin" / DLL_NAME)
    else:
        candidates.append(Path(__file__).resolve().parents[2] / "vendor" / DLL_NAME)
    return candidates


def is_runtime_temp(path: Path | str) -> bool:
    """True when the path only exists inside a frozen runtime extraction dir."""

    base = getattr(sys, "_MEIPASS", None)
    if not base:
        return False
    try:
        return Path(path).resolve().is_relative_to(Path(base).resolve())
    except (OSError, ValueError):
        return False


def bundled_dll() -> Path | None:
    for candidate in bundled_dll_candidates():
        try:
            if candidate.is_file():
                return candidate
        except OSError:
            continue
    return None


def default_dll() -> Path | None:
    """State file first, then the DLL shipped with the package."""

    configured = read_state().get("sqlcipher_dll")
    if configured:
        candidate = Path(os.path.expandvars(os.path.expanduser(configured)))
        if candidate.is_file():
            return candidate
    return bundled_dll()
