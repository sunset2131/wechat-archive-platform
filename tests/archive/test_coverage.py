from __future__ import annotations

import json
from types import SimpleNamespace
from uuid import uuid4
from zoneinfo import ZoneInfo

from datetime import datetime

from wechat_mobile_office_archive.archive.service import AccountPaths, discover_account_paths, snapshot_sources
from wechat_mobile_office_archive.collector.snapshot import Snapshotter
from wechat_mobile_office_archive.worker.scheduler import _in_window


def test_discover_accounts_uses_configured_home(tmp_path, monkeypatch):
    (tmp_path / "config.json").write_text(json.dumps({"db_dir": str(tmp_path / "account" / "db_storage")}))
    (tmp_path / "all_keys.json").write_text("{}")
    monkeypatch.setattr(
        "wechat_mobile_office_archive.archive.service.get_settings",
        lambda: SimpleNamespace(wechat_cli_home=tmp_path),
    )
    assert [account.wxid for account in discover_account_paths()] == ["account"]


def test_missing_key_and_missing_file_are_reported(tmp_path):
    message_dir = tmp_path / "message"
    message_dir.mkdir()
    (message_dir / "message_0.db").write_bytes(b"")
    keys = tmp_path / "keys.json"
    keys.write_text(
        json.dumps({"message/message_1.db": {"enc_key": "00" * 32}}),
        encoding="utf-8",
    )
    paths = AccountPaths(
        wxid="test",
        db_dir=tmp_path,
        keys_file=keys,
        decrypted_dir=tmp_path,
    )
    with Snapshotter(encrypted=False, temp_root=tmp_path) as snapshotter:
        sources = snapshot_sources(paths, snapshotter)

    assert sources.quality == "partial"
    assert "message/message_0.db" in sources.errors
    assert "message/message_1.db" in sources.errors
    assert sources.shards["message/message_0.db"]["status"] == "missing_key"
    assert sources.shards["message/message_1.db"]["status"] == "missing_file"


def test_overnight_weekday_belongs_to_start_day():
    channel = SimpleNamespace(
        timezone="Asia/Shanghai",
        weekdays=[1],
        window_start=datetime(2026, 1, 1, 22, 0).time(),
        window_end=datetime(2026, 1, 1, 6, 0).time(),
    )
    tz = ZoneInfo("Asia/Shanghai")
    monday_2am = datetime(2026, 12, 7, 2, 0, tzinfo=tz)
    tuesday_2am = datetime(2026, 12, 8, 2, 0, tzinfo=tz)
    assert monday_2am.isoweekday() == 1
    assert tuesday_2am.isoweekday() == 2
    assert _in_window(channel, monday_2am) is False
    assert _in_window(channel, tuesday_2am) is True



def test_registered_shard_disappearing_forces_partial(db, tmp_path):
    from wechat_mobile_office_archive.archive.service import SourceSnapshots, record_source_shards
    from wechat_mobile_office_archive.db.models import Account

    account = Account(wxid=f"coverage-{uuid4().hex[:10]}", display_name="Test")
    db.add(account)
    db.flush()
    record_source_shards(
        db,
        account.id,
        SourceSnapshots(
            message_paths={},
            generation_by_db={},
            session_db=None,
            contact_db=None,
            shards={"message/message_0.db": {"status": "present"}},
        ),
    )
    db.flush()
    keys = tmp_path / "keys.json"
    keys.write_text("{}", encoding="utf-8")
    paths = AccountPaths(
        wxid=account.wxid,
        db_dir=tmp_path,
        keys_file=keys,
        decrypted_dir=tmp_path,
    )
    with Snapshotter(encrypted=False, temp_root=tmp_path) as snapshotter:
        sources = snapshot_sources(paths, snapshotter, db=db, account_id=account.id)
    assert sources.quality == "partial"
    assert "message/message_0.db" in sources.errors
    assert sources.shards["message/message_0.db"]["status"] == "missing"
