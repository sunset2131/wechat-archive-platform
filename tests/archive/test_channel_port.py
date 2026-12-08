from __future__ import annotations

import json
import socket
import urllib.request
import uuid

from sqlalchemy import update

from wechat_mobile_office_archive.api.channel_ports import ChannelPortManager
from wechat_mobile_office_archive.db.models import Account, Channel
from wechat_mobile_office_archive.security import generate_token, hash_token


def _free_port() -> int:
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    return port


def test_channel_port_health(db):
    suffix = uuid.uuid4().hex[:8]
    account = Account(wxid=f"wxid_port_{suffix}", display_name="Test")
    db.add(account)
    db.flush()
    token = generate_token("wac")
    channel = Channel(
        name=f"Port {suffix}",
        slug=f"port-{suffix}",
        account_id=account.id,
        enabled=True,
        interval_minutes=10,
        api_port=_free_port(),
        api_token_hash=hash_token(token),
        whitelist_version=1,
    )
    db.add(channel)
    db.execute(
        update(Channel).where(Channel.id != channel.id).values(api_port=None)
    )
    db.commit()

    manager = ChannelPortManager()
    manager.start()
    try:
        request = urllib.request.Request(
            f"http://127.0.0.1:{channel.api_port}/v1/health",
            headers={"X-Channel-Token": token},
        )
        with urllib.request.urlopen(request, timeout=3) as response:
            payload = json.loads(response.read())
        assert payload["status"] == "ok"
        assert payload["channel_id"] == channel.id
    finally:
        manager.stop()
