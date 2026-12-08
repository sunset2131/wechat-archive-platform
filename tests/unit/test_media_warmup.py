from __future__ import annotations

import hashlib
from datetime import datetime
from pathlib import Path

from wechat_mobile_office_archive.archive import media as archive_media
from wechat_mobile_office_archive.db.models import Account, Message, MessageMedia
from wechat_mobile_office_archive.media_warmup.plan import WarmupPlan, WarmupTarget, filter_targets
from wechat_mobile_office_archive.media_warmup.runner import WarmupLimits, run_warmup
from wechat_mobile_office_archive.media_warmup.sweep import sweep_missing


def _target(md5: str, *, message_id: int = 1, month: str = "2026-07") -> WarmupTarget:
    return WarmupTarget(
        message_id=message_id,
        md5=md5,
        conversation_username="123@chatroom",
        conversation_name="AI小组",
        created_at=datetime.fromisoformat(f"{month}-24 12:25:00"),
        account_wxid="wxid_test",
    )


class _FakeScalars:
    def __init__(self, rows):
        self._rows = rows

    def __iter__(self):
        return iter(self._rows)

    def all(self):
        return list(self._rows)


class _FakeDb:
    def __init__(self, messages):
        self._messages = messages
        self.committed = 0

    def scalars(self, _statement):
        return _FakeScalars(self._messages)

    def commit(self):
        self.committed += 1


class _FakeSession:
    def __init__(self, item):
        self.item = item
        self.added = []

    def scalar(self, _statement):
        return self.item

    def add(self, item):
        self.added.append(item)

    def flush(self):
        pass


def test_plan_summary_groups_by_conversation_and_month():
    plan = WarmupPlan(
        [
            _target("a" * 32, message_id=1, month="2026-07"),
            _target("b" * 32, message_id=2, month="2026-07"),
            _target("c" * 32, message_id=3, month="2026-08"),
        ]
    )

    summary = plan.summary()

    assert summary[0]["month"] == "2026-07"
    assert summary[0]["count"] == 2
    assert summary[1]["count"] == 1


def test_filter_targets_applies_month_and_limit():
    targets = [
        _target("a" * 32, message_id=3, month="2026-08"),
        _target("b" * 32, message_id=1, month="2026-07"),
        _target("c" * 32, message_id=2, month="2026-07"),
    ]

    selected = filter_targets(targets, month="2026-07", limit=1)

    assert [target.message_id for target in selected] == [1]


def test_upsert_reference_never_downgrades_available():
    item = MessageMedia(message_id=1, variant="original", status="available")
    db = _FakeSession(item)

    archive_media._upsert_reference(db, 1, "original", "decode_failed", error_summary="半写入")

    assert item.status == "available"
    assert item.error_summary is None


def test_upsert_reference_can_downgrade_when_explicit():
    item = MessageMedia(message_id=1, variant="original", status="available")
    db = _FakeSession(item)

    archive_media._upsert_reference(
        db, 1, "original", "not_downloaded", allow_downgrade=True
    )

    assert item.status == "not_downloaded"


def test_sweep_matches_local_file_by_md5(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://u:p@localhost/db")
    monkeypatch.setenv("ARCHIVE_SECRET_KEY", "a-secure-test-secret-key-value-123")
    monkeypatch.setenv("ARCHIVE_ADMIN_PASSWORD", "another-secure-password")
    monkeypatch.setenv("ARCHIVE_MEDIA_DIR", str(tmp_path / "media"))
    monkeypatch.setenv("WECHAT_CLI_HOME", str(tmp_path / "home"))

    jpeg = b"\xff\xd8\xff\xe0a-test-image"
    digest = hashlib.md5(jpeg).hexdigest()
    db_root = tmp_path / "db_storage"
    image_dir = db_root.parent / "msg" / "attach" / "talker" / "2026-07" / "Img"
    image_dir.mkdir(parents=True)
    (image_dir / "random-name.dat").write_bytes(jpeg)
    account = Account(wxid="wxid_test", db_dir=str(db_root))
    message = Message(id=1, account_id=1, conversation_id=1, base_type=3)

    result = sweep_missing(_FakeDb([message]), account, [_target(digest)], apply=False)

    assert result.matched == [digest]
    assert result.decoded_files == 1


def test_sweep_counts_each_message_sharing_a_matched_image(tmp_path: Path, monkeypatch):
    from types import SimpleNamespace

    import wechat_mobile_office_archive.media_warmup.sweep as media_sweep

    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://u:p@localhost/db")
    monkeypatch.setenv("ARCHIVE_SECRET_KEY", "a-secure-test-secret-key-value-123")
    monkeypatch.setenv("ARCHIVE_ADMIN_PASSWORD", "another-secure-password")
    monkeypatch.setenv("ARCHIVE_MEDIA_DIR", str(tmp_path / "media"))
    monkeypatch.setenv("WECHAT_CLI_HOME", str(tmp_path / "home"))

    jpeg = b"\xff\xd8\xff\xe0a-shared-image"
    digest = hashlib.md5(jpeg).hexdigest()
    db_root = tmp_path / "db_storage"
    image_dir = db_root.parent / "msg" / "attach" / "talker" / "2026-07" / "Img"
    image_dir.mkdir(parents=True)
    (image_dir / "shared.dat").write_bytes(jpeg)
    account = Account(wxid="wxid_test", db_dir=str(db_root))
    messages = [
        Message(id=1, account_id=1, conversation_id=1, base_type=3),
        Message(id=2, account_id=1, conversation_id=1, base_type=3),
    ]
    saved_messages = []
    monkeypatch.setattr(
        media_sweep,
        "decode_image",
        lambda *args, **kwargs: SimpleNamespace(status="available", data=jpeg),
    )
    monkeypatch.setattr(
        media_sweep,
        "_save_decoded",
        lambda _db, message, *_args: saved_messages.append(message.id),
    )

    result = sweep_missing(
        _FakeDb(messages),
        account,
        [_target(digest, message_id=1), _target(digest, message_id=2)],
        apply=True,
    )

    assert result.matched == [digest]
    assert result.matched_messages == 2
    assert saved_messages == [1, 2]


def test_sweep_ignores_non_matching_file(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://u:p@localhost/db")
    monkeypatch.setenv("ARCHIVE_SECRET_KEY", "a-secure-test-secret-key-value-123")
    monkeypatch.setenv("ARCHIVE_ADMIN_PASSWORD", "another-secure-password")
    monkeypatch.setenv("ARCHIVE_MEDIA_DIR", str(tmp_path / "media"))
    monkeypatch.setenv("WECHAT_CLI_HOME", str(tmp_path / "home"))

    db_root = tmp_path / "db_storage"
    image_dir = db_root.parent / "msg" / "attach" / "talker" / "2026-07" / "Img"
    image_dir.mkdir(parents=True)
    (image_dir / "other.dat").write_bytes(b"\xff\xd8\xffother")
    account = Account(wxid="wxid_test", db_dir=str(db_root))
    message = Message(id=1, account_id=1, conversation_id=1, base_type=3)

    result = sweep_missing(_FakeDb([message]), account, [_target("a" * 32)], apply=False)

    assert result.matched == []


class _Driver:
    def __init__(self, *, steps: int = 5, attach: bool = True, foreground_after: int = 99):
        self.steps = steps
        self.attach_ok = attach
        self.foreground_after = foreground_after
        self.taken = 0
        self.closed = False

    def attach(self):
        return self.attach_ok

    def open_conversation(self, name):
        return True

    def open_gallery(self):
        return True

    def open_first_image(self):
        return True

    def step(self):
        if self.taken >= self.steps:
            return False
        self.taken += 1
        return True

    def foreground_ok(self):
        return self.taken < self.foreground_after

    def close(self):
        self.closed = True


def _harness(driver, landed_after):
    """Build a clock/sleep/harvest trio; ``landed_after`` maps step -> digests."""
    state = {"t": 0.0, "first": True}

    def clock():
        return state["t"]

    def sleep(seconds):
        state["t"] += seconds

    def harvest():
        if state["first"]:
            state["first"] = False
            return set()
        return set(landed_after.get(driver.taken, ()))

    return clock, sleep, harvest


def test_runner_completes_when_all_targets_land():
    first, second = _target("a" * 32, message_id=1), _target("b" * 32, message_id=2)
    driver = _Driver(steps=5)
    clock, sleep, harvest = _harness(driver, {2: {first.md5}, 3: {second.md5}})

    result = run_warmup(
        [first, second],
        driver,
        harvest,
        "AI小组",
        limits=WarmupLimits(settle_seconds=0.1, step_seconds=0.1),
        clock=clock,
        sleep=sleep,
    )

    assert result.stop_reason == "completed"
    assert sorted(result.harvested) == sorted([first.md5, second.md5])
    assert driver.closed


def test_runner_stops_after_no_progress_steps():
    target = _target("a" * 32)
    driver = _Driver(steps=99)
    clock, sleep, harvest = _harness(driver, {})
    driver.foreground_after = 999

    result = run_warmup(
        [target],
        driver,
        harvest,
        "AI小组",
        limits=WarmupLimits(
            settle_seconds=0.1,
            step_seconds=0.1,
            no_progress_limit=3,
            no_progress_seconds=1000,
        ),
        clock=clock,
        sleep=sleep,
    )

    assert result.stop_reason == "no_progress_steps"
    assert result.attempted == 3


def test_runner_stops_on_foreground_loss():
    target = _target("a" * 32)
    driver = _Driver(steps=99, foreground_after=2)
    clock, sleep, harvest = _harness(driver, {})
    driver.foreground_after = 2

    result = run_warmup(
        [target],
        driver,
        harvest,
        "AI小组",
        limits=WarmupLimits(settle_seconds=0.1, step_seconds=0.1),
        clock=clock,
        sleep=sleep,
    )

    assert result.stop_reason == "foreground_lost"


def test_runner_stops_when_driver_cannot_step():
    target = _target("a" * 32)
    driver = _Driver(steps=1)
    clock, sleep, harvest = _harness(driver, {})
    driver.foreground_after = 999

    result = run_warmup(
        [target],
        driver,
        harvest,
        "AI小组",
        limits=WarmupLimits(settle_seconds=0.1, step_seconds=0.1),
        clock=clock,
        sleep=sleep,
    )

    assert result.stop_reason == "driver_step_failed"


def test_runner_reports_missing_client():
    driver = _Driver(attach=False)
    result = run_warmup([_target("a" * 32)], driver, lambda: [], "AI小组")
    assert result.stop_reason == "client_unavailable"


def test_plaintext_candidates_decodes_v2_with_known_keys():
    import struct

    from Crypto.Cipher import AES

    from wechat_mobile_office_archive.collector.media import V4_HEADER_DYNAMIC
    from wechat_mobile_office_archive.media_warmup.sweep import _plaintext_candidates

    key = b"0123456789abcdef"
    xor_key = 0x42
    plaintext = b"wxgf" + b"\x00" * 28 + b"tail-data" + b"\x00" * 16
    aes_size = 32
    padded = plaintext[:aes_size]
    pad = 16 - len(padded) % 16
    encrypted = AES.new(key, AES.MODE_ECB).encrypt(padded + bytes([pad]) * pad)
    rest = bytes(byte ^ xor_key for byte in plaintext[aes_size:])
    body = encrypted + rest
    data = (
        V4_HEADER_DYNAMIC
        + struct.pack("<I", aes_size)
        + struct.pack("<I", len(rest))
        + b"\x01"
        + body
    )

    candidates = list(_plaintext_candidates(data, [key], xor_key))

    assert plaintext in candidates


def test_plaintext_candidates_falls_back_to_guesses():
    import struct

    from Crypto.Cipher import AES

    from wechat_mobile_office_archive.collector.media import V4_HEADER_DYNAMIC
    from wechat_mobile_office_archive.media_warmup.sweep import _plaintext_candidates

    key = b"0123456789abcdef"
    plaintext = b"\xff\xd8\xff" + b"jpeg-body-payload" + b"\xff\xd9"
    aes_size = 16
    pad = AES.block_size
    encrypted = AES.new(key, AES.MODE_ECB).encrypt(plaintext[:aes_size] + bytes([pad]) * pad)
    rest = bytes(byte ^ 0x5A for byte in plaintext[aes_size:])
    data = (
        V4_HEADER_DYNAMIC
        + struct.pack("<I", aes_size)
        + struct.pack("<I", len(rest))
        + b"\x01"
        + encrypted
        + rest
    )

    candidates = list(_plaintext_candidates(data, [key]))

    assert plaintext in candidates


def test_sweep_ingests_every_message_sharing_the_md5(tmp_path: Path, monkeypatch):
    from wechat_mobile_office_archive.media_warmup import sweep as sweep_module

    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://u:p@localhost/db")
    monkeypatch.setenv("ARCHIVE_SECRET_KEY", "a-secure-test-secret-key-value-123")
    monkeypatch.setenv("ARCHIVE_ADMIN_PASSWORD", "another-secure-password")
    monkeypatch.setenv("ARCHIVE_MEDIA_DIR", str(tmp_path / "media"))
    monkeypatch.setenv("WECHAT_CLI_HOME", str(tmp_path / "home"))

    jpeg = b"\xff\xd8\xff\xe0duplicate-image"
    digest = hashlib.md5(jpeg).hexdigest()
    db_root = tmp_path / "db_storage"
    image_dir = db_root.parent / "msg" / "attach" / "talker" / "2026-07" / "Img"
    image_dir.mkdir(parents=True)
    (image_dir / "one.dat").write_bytes(jpeg)
    account = Account(wxid="wxid_test", db_dir=str(db_root))
    messages = [
        Message(id=1, account_id=1, conversation_id=1, base_type=3),
        Message(id=2, account_id=1, conversation_id=1, base_type=3),
    ]
    saved: list[int] = []
    monkeypatch.setattr(
        sweep_module,
        "_save_decoded",
        lambda _db, message, _variant, _result: saved.append(message.id),
    )
    db = _FakeDb(messages)

    result = sweep_module.sweep_missing(
        db,
        account,
        [_target(digest, message_id=1), _target(digest, message_id=2)],
        apply=True,
    )

    assert result.matched == [digest]
    assert sorted(saved) == [1, 2]


def test_sweep_heartbeat_can_abort_ownership(tmp_path: Path, monkeypatch):
    import pytest

    from wechat_mobile_office_archive.media_warmup.sweep import OwnershipLost

    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://u:p@localhost/db")
    monkeypatch.setenv("ARCHIVE_SECRET_KEY", "a-secure-test-secret-key-value-123")
    monkeypatch.setenv("ARCHIVE_ADMIN_PASSWORD", "another-secure-password")
    monkeypatch.setenv("ARCHIVE_MEDIA_DIR", str(tmp_path / "media"))
    monkeypatch.setenv("WECHAT_CLI_HOME", str(tmp_path / "home"))
    image_dir = tmp_path / "msg" / "attach" / "talker" / "2026-07" / "Img"
    image_dir.mkdir(parents=True)
    for index in range(3):
        (image_dir / f"{index}.dat").write_bytes(b"\xff\xd8\xffheartbeat")
    account = Account(wxid="wxid_test", db_dir=str(tmp_path / "db_storage"))
    message = Message(id=1, account_id=1, conversation_id=1, base_type=3)
    monkeypatch.setattr("wechat_mobile_office_archive.media_warmup.sweep._HEARTBEAT_EVERY", 1)

    with pytest.raises(OwnershipLost):
        sweep_missing(
            _FakeDb([message]),
            account,
            [_target("a" * 32)],
            apply=False,
            heartbeat=lambda: False,
        )
