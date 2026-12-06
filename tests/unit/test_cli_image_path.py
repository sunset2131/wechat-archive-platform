from __future__ import annotations

import hashlib
from pathlib import Path

from wechat_cli.core.messages import _resolve_media_path


def test_cli_image_path_matches_message_md5_and_chat(tmp_path: Path):
    db_dir = tmp_path / "account" / "db_storage"
    chat = "room@chatroom"
    talker_hash = hashlib.md5(chat.encode("utf-8")).hexdigest()
    md5 = "0123456789abcdef0123456789abcdef"
    image_dir = tmp_path / "account" / "msg" / "attach" / talker_hash / "2026-12" / "Img"
    image_dir.mkdir(parents=True)
    expected = image_dir / f"{md5}.dat"
    other = image_dir / "ffffffffffffffffffffffffffffffff.dat"
    expected.write_bytes(b"image")
    other.write_bytes(b"other")
    content = f'<msg><img md5="{md5}"/></msg>'

    path, exists = _resolve_media_path(
        str(db_dir), content, 3, 1796515200, chat_username=chat
    )

    assert exists is True
    assert Path(path) == expected


def test_cli_image_path_never_guesses_a_monthly_dat_file(tmp_path: Path):
    db_dir = tmp_path / "account" / "db_storage"
    image_dir = tmp_path / "account" / "msg" / "attach" / "any" / "2026-12" / "Img"
    image_dir.mkdir(parents=True)
    (image_dir / "unrelated.dat").write_bytes(b"image")

    path, exists = _resolve_media_path(
        str(db_dir), "<msg><img/></msg>", 3, 1796515200, chat_username="room"
    )

    assert path is None
    assert exists is False
