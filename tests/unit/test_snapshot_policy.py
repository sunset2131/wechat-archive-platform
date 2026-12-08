from __future__ import annotations

from wechat_mobile_office_archive.db.models import AppSetting
from wechat_mobile_office_archive.services import snapshot_policy


class FakeSession:
    def __init__(self):
        self.rows = {}
        self.added = []
        self.commits = 0

    def get(self, model, key):
        assert model is AppSetting
        return self.rows.get(key)

    def add(self, row):
        self.added.append(row)
        self.rows[row.key] = row

    def commit(self):
        self.commits += 1


def test_snapshot_policy_falls_back_to_environment_until_saved(monkeypatch):
    db = FakeSession()
    monkeypatch.setattr(
        snapshot_policy,
        "get_settings",
        lambda: type("Settings", (), {"allow_partial_snapshot": True})(),
    )

    assert snapshot_policy.allow_partial_snapshot(db) is True


def test_snapshot_policy_persists_and_overrides_environment(monkeypatch):
    db = FakeSession()
    monkeypatch.setattr(
        snapshot_policy,
        "get_settings",
        lambda: type("Settings", (), {"allow_partial_snapshot": True})(),
    )

    assert snapshot_policy.set_allow_partial_snapshot(db, False) is False
    assert db.commits == 1
    assert snapshot_policy.allow_partial_snapshot(db) is False

    snapshot_policy.set_allow_partial_snapshot(db, True)
    assert snapshot_policy.allow_partial_snapshot(db) is True
