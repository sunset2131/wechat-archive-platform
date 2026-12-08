from __future__ import annotations

from wechat_mobile_office_archive.api.channel_access import (
    MAIN_PORT_PATH,
    describe_channel_access,
    is_loopback_host,
    is_wildcard_host,
)


def describe(**overrides):
    values = {
        "share_main_port": True,
        "api_port": None,
        "api_status": "shared",
        "api_error": None,
        "channel_public_url": None,
        "channel_public_host": None,
        "channel_public_scheme": "http",
        "channel_bind_host": "127.0.0.1",
        "enable_channel_ports": True,
        "listener_bound": False,
        "listener_error": None,
    }
    values.update(overrides)
    return describe_channel_access(**values)


def test_default_channel_uses_only_the_main_port():
    access = describe()

    assert access.share_main_port is True
    assert access.main_port_ready is True
    assert access.main_port_path == MAIN_PORT_PATH
    assert access.main_port_uses_current_origin is True
    assert access.dedicated_enabled is False
    assert access.dedicated_state == "disabled"
    assert access.dedicated_base_url is None
    assert access.restart_required is False


def test_configured_public_url_is_used_for_the_main_port():
    access = describe(
        channel_public_url="https://archive.example.test/prefix"
    )

    assert access.main_port_base == "https://archive.example.test/prefix"
    assert access.main_port_uses_current_origin is False


def test_loopback_listener_is_marked_as_local_only():
    access = describe(
        api_port=8801,
        api_status="bound",
        listener_bound=True,
    )

    assert access.dedicated_enabled is True
    assert access.dedicated_port == 8801
    assert access.dedicated_state == "bound"
    assert access.dedicated_base_url == "http://127.0.0.1:8801"
    assert access.loopback_only is True
    assert access.dedicated_host_is_placeholder is False
    assert access.restart_required is False


def test_configured_listener_without_runtime_state_requires_restart():
    access = describe(api_port=8802, api_status="restart_required")

    assert access.dedicated_state == "restart_required"
    assert access.restart_required is True
    assert access.error is None


def test_conflict_keeps_the_bind_error_and_never_claims_bound():
    access = describe(
        api_port=8803,
        api_status="bound",
        listener_bound=False,
        listener_error="address already in use",
    )

    assert access.dedicated_state == "conflict"
    assert access.error == "address already in use"
    assert access.restart_required is True


def test_removed_port_keeps_a_restart_hint_until_the_next_process_start():
    access = describe(
        api_status="restart_required",
        api_error="独立端口 8801 已移除；重启 Web 后释放端口",
        share_main_port=True,
    )

    assert access.dedicated_enabled is False
    assert access.restart_required is True
    assert access.restart_hint == "独立端口 8801 已移除；重启 Web 后释放端口"
    assert access.main_port_ready is True


def test_disabled_listener_reports_instance_configuration():
    access = describe(
        api_port=8804,
        api_status="restart_required",
        enable_channel_ports=False,
    )

    assert access.dedicated_state == "listener_disabled"
    assert access.restart_required is False


def test_wildcard_bind_uses_an_explicit_host_placeholder():
    access = describe(
        api_port=8805,
        api_status="bound",
        listener_bound=True,
        channel_bind_host="0.0.0.0",
    )

    assert access.dedicated_base_url == "http://<服务器地址>:8805"
    assert access.dedicated_host_is_placeholder is True
    assert access.loopback_only is False


def test_public_host_does_not_change_direct_loopback_scope():
    access = describe(
        api_port=8806,
        api_status="bound",
        listener_bound=True,
        channel_public_host="archive.example.test",
        channel_public_scheme="https",
    )

    assert access.dedicated_base_url == "https://archive.example.test:8806"
    assert access.dedicated_host_is_placeholder is False
    assert access.loopback_only is True


def test_direct_listener_uses_http_without_an_explicit_proxy_host():
    access = describe(api_port=8808, listener_bound=True, channel_public_scheme="https")

    assert access.dedicated_base_url == "http://127.0.0.1:8808"


def test_ipv6_hosts_are_bracketed_in_urls():
    access = describe(
        api_port=8807,
        api_status="bound",
        listener_bound=True,
        channel_bind_host="::1",
    )

    assert access.dedicated_base_url == "http://[::1]:8807"
    assert access.loopback_only is True


def test_host_classification_helpers():
    assert is_loopback_host("127.0.0.1")
    assert is_loopback_host("localhost")
    assert is_loopback_host("::1")
    assert not is_loopback_host("0.0.0.0")
    assert is_wildcard_host("0.0.0.0")
    assert is_wildcard_host("::")
    assert is_wildcard_host("*")
    assert not is_wildcard_host("10.0.0.8")
