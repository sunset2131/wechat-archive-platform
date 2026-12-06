"""Describe how a channel's read-only API can actually be reached.

The panel must never guess a public address.  This module only combines
administrator-provided configuration (public URL / public host / bind host)
with the listener state of the running Web process.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from ipaddress import ip_address

MAIN_PORT_PATH = "/api/channel/v1"
DEDICATED_PORT_PATH = "/v1"

_WILDCARD_HOSTS = {"0.0.0.0", "::", "*", "[::]", ""}
_HOST_PLACEHOLDER = "<服务器地址>"


@dataclass(frozen=True)
class ChannelApiAccessState:
    share_main_port: bool
    main_port_ready: bool
    main_port_path: str
    main_port_base: str | None
    main_port_uses_current_origin: bool
    dedicated_enabled: bool
    dedicated_port: int | None
    dedicated_state: str
    dedicated_base_url: str | None
    dedicated_host_is_placeholder: bool
    bind_host: str
    loopback_only: bool
    restart_required: bool
    restart_hint: str | None
    error: str | None

    def as_dict(self) -> dict:
        return asdict(self)


def is_loopback_host(host: str | None) -> bool:
    candidate = (host or "").strip().strip("[]").lower()
    if candidate == "localhost":
        return True
    try:
        return ip_address(candidate).is_loopback
    except ValueError:
        return False


def is_wildcard_host(host: str | None) -> bool:
    if host is None:
        return False
    return host.strip().lower() in _WILDCARD_HOSTS


def _url_host(host: str) -> str:
    candidate = host.strip()
    if candidate.startswith("[") or ":" not in candidate:
        return candidate
    return f"[{candidate}]"


def _join_url(scheme: str, host: str, port: int) -> str:
    return f"{scheme}://{_url_host(host)}:{port}"


def _dedicated_state(
    *,
    api_port: int | None,
    api_status: str,
    enable_channel_ports: bool,
    listener_bound: bool,
    listener_error: str | None,
) -> str:
    if api_port is None:
        return "disabled"
    if not enable_channel_ports:
        return "listener_disabled"
    if listener_bound:
        return "bound"
    if listener_error or api_status == "conflict":
        return "conflict"
    return "restart_required"


def describe_channel_access(
    *,
    share_main_port: bool,
    api_port: int | None,
    api_status: str,
    api_error: str | None,
    channel_public_url: str | None,
    channel_public_host: str | None,
    channel_public_scheme: str,
    channel_bind_host: str,
    enable_channel_ports: bool,
    listener_bound: bool = False,
    listener_error: str | None = None,
) -> ChannelApiAccessState:
    state = _dedicated_state(
        api_port=api_port,
        api_status=api_status,
        enable_channel_ports=enable_channel_ports,
        listener_bound=listener_bound,
        listener_error=listener_error,
    )
    public_host = (channel_public_host or "").strip() or None
    effective_host = public_host or (channel_bind_host or "").strip()
    host_placeholder = (
        api_port is not None
        and public_host is None
        and is_wildcard_host(channel_bind_host)
    )
    if api_port is None:
        dedicated_base_url = None
    else:
        dedicated_base_url = _join_url(
            channel_public_scheme if public_host else "http",
            _HOST_PLACEHOLDER if host_placeholder else effective_host,
            api_port,
        )

    error = None
    if state == "conflict":
        error = listener_error or api_error or "端口绑定失败，请检查端口冲突"
    elif api_error and state in {"restart_required", "listener_disabled"}:
        error = api_error

    if api_port is not None:
        restart_required = state in {"restart_required", "conflict"}
        if state == "restart_required":
            restart_hint = "独立端口在 Web 启动时绑定；修改后需重启 Web。"
        elif state == "conflict":
            restart_hint = "端口绑定失败；释放端口后重启 Web。"
        else:
            restart_hint = None
    else:
        # A removed port keeps its listener alive until the next Web start.
        restart_required = bool(api_status == "restart_required" and api_error)
        restart_hint = api_error if restart_required else None

    return ChannelApiAccessState(
        share_main_port=share_main_port,
        main_port_ready=share_main_port,
        main_port_path=MAIN_PORT_PATH,
        main_port_base=channel_public_url,
        main_port_uses_current_origin=share_main_port and not channel_public_url,
        dedicated_enabled=api_port is not None,
        dedicated_port=api_port,
        dedicated_state=state,
        dedicated_base_url=dedicated_base_url,
        dedicated_host_is_placeholder=host_placeholder,
        bind_host=channel_bind_host or "127.0.0.1",
        loopback_only=is_loopback_host(channel_bind_host),
        restart_required=restart_required,
        restart_hint=restart_hint,
        error=error,
    )
