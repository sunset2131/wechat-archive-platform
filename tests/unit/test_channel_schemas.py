from __future__ import annotations

from wechat_mobile_office_archive.api.schemas import (
    ChannelApiAccess,
    ChannelCreate,
    ChannelDbAccess,
    ChannelUpdate,
)


def test_default_create_requests_main_port_sharing_only():
    payload = ChannelCreate(name="Default", account_id=1)

    assert payload.share_main_port is True
    assert payload.api_port is None
    assert payload.api_auto_port is False


def test_create_can_explicitly_opt_into_a_dedicated_port():
    payload = ChannelCreate(
        name="Dedicated", account_id=1, share_main_port=True, api_port=8801
    )
    assert payload.api_port == 8801

    auto = ChannelCreate(name="Auto", account_id=1, api_auto_port=True)
    assert auto.api_port is None
    assert auto.api_auto_port is True


def test_update_distinguishes_omitted_from_explicit_null_port():
    assert ChannelUpdate().model_dump(exclude_unset=True) == {}
    assert ChannelUpdate(api_port=None).model_dump(exclude_unset=True) == {
        "api_port": None
    }
    assert ChannelUpdate(share_main_port=False).model_dump(exclude_unset=True) == {
        "share_main_port": False
    }


def test_access_and_database_descriptors_never_require_secrets():
    access = ChannelApiAccess(
        share_main_port=True,
        main_port_ready=True,
        dedicated_enabled=False,
        dedicated_state="disabled",
    )
    assert access.main_port_path == "/api/channel/v1"
    assert access.dedicated_port is None

    db_access = ChannelDbAccess(role="wa_example_channel_1", schema_name="channel_1")
    assert db_access.views == ["v_messages", "v_sources", "v_message_media"]
    assert "password" not in db_access.model_dump()
